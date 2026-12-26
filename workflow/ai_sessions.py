"""Tell NotesGraph that a `wf ai` session is running.

The app's Sessions list shows the agent runs and terminal sessions it
started. A session someone starts in their own terminal is on the same
machines and is the same kind of work, so `wf ai` reports it too: once when
it starts, every HEARTBEAT_SECONDS while it runs, and once when it ends. A
session that stops reporting (a closed laptop) drops off the list by itself.

What is sent: which machine and folder, the wf task, and what the harness
calls its window (Claude Code names it after what it is working on). Never
the conversation.

Nothing here may get in the way of the session: with no NotesGraph
workspace or token configured it does nothing, and a failed report is
dropped. `ai.report_sessions: false` in the wf config turns it off.
"""
from __future__ import annotations

import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Callable, Optional

HEARTBEAT_SECONDS = 30.0
# How often the agent's state (workflow.ai_state) is looked at, to report a change at once.
STATE_POLL_SECONDS = 1.0
# A report must not hold up a session that is starting or ending.
REPORT_TIMEOUT_SECONDS = 5.0
# How much of the transcript's end is read for the window title.
TITLE_TAIL_BYTES = 256 * 1024
MAX_TITLE = 80
# Set in the harness of a terminal session NotesGraph started (see
# deploy.terminal_serve), so a `claude` there that is really `wf ai` knows
# the session is already listed and doesn't report itself as well.
SESSION_ENV = "WF_TERMINAL_SESSION"
# The id this session is reported under, for what runs the harness: the
# session's socket (see ai_attach) is named by it, so that a viewer of the
# Sessions list finds the one it clicked.
ID_ENV = "WF_AI_SESSION_ID"

# What a harness sends with every request to its model, so that the capture
# proxy (workflow.proxy) can tell which of these sessions a conversation is:
# the proxy knows a conversation by the harness's own id, which is not this one.
SESSION_HEADER = "x-wf-session"
CUSTOM_HEADERS_ENV = "ANTHROPIC_CUSTOM_HEADERS"
# OSC 0 (icon and title) and OSC 2 (title), ended by BEL or ESC \.
_TITLE = re.compile(rb"\x1b\](?:0|2);([^\x07\x1b]*)(?:\x07|\x1b\\)")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
# Harnesses lead the title with a status glyph that changes as they work.
_LEADING_GLYPHS = re.compile(r"^[\W_]+", re.UNICODE)


def clean_title(raw: str) -> Optional[str]:
    """A window title as one line of a list: no control characters, no
    leading spinner, no padding."""
    title = _LEADING_GLYPHS.sub("", _CONTROL.sub(" ", raw))
    title = re.sub(r"\s+", " ", title).strip()
    return title[:MAX_TITLE] or None


def transcript_title(path) -> Optional[str]:
    """What the harness last called its window, read from the end of the
    terminal transcript `script` writes. None when it set no title there."""
    if not path:
        return None
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - TITLE_TAIL_BYTES))
            tail = f.read()
    except OSError:
        return None
    title = None
    for match in _TITLE.finditer(tail):
        title = clean_title(match.group(1).decode("utf-8", "replace")) or title
    return title


def local_device_key() -> str:
    """This machine's key in the registry: the machine registered for this
    host (an agent target first), else a key made from the hostname, which
    lists the session under a machine NotesGraph doesn't know yet."""
    from workflow.deploy.registry import get_registry
    from workflow.deploy.registry.base import slugify
    from workflow.deploy.ssh import is_local_host, preferred_local_hostname

    try:
        local = [d for d in get_registry().list(kind="machine") if is_local_host(d.host)]
    except Exception:
        local = []
    local.sort(key=lambda d: not d.agent_target)
    return local[0].id if local else slugify(preferred_local_hostname())


class SessionReport:
    """One session's reports, sent from a background thread."""

    def __init__(self, client, session: dict,
                 title: Optional[Callable[[], Optional[str]]] = None,
                 device_key: Optional[Callable[[], str]] = None,
                 interval: float = HEARTBEAT_SECONDS,
                 state: Optional[Callable[[], Optional[dict]]] = None,
                 state_every: float = STATE_POLL_SECONDS,
                 place: Optional[Callable[[], dict]] = None):
        self.client = client
        self.session = dict(session)
        self.title = title
        self.device_key = device_key or local_device_key
        self.interval = interval
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._reported = False
        # What the agent is doing (see workflow.ai_state), looked at often:
        # a change is reported at once, not at the next heartbeat.
        self.state = state
        self.state_every = state_every
        self._state_sent: Optional[dict] = None
        # Where the agent works now and its conversation (workflow.ai_state.read_place):
        # the folder it went into since, and what to resume should it be started again.
        self.place = place
        self._place_sent: dict = {}

    def _path(self) -> str:
        return f"/api/registry/workspaces/{self.client.workspace}/ai-sessions"

    def report_once(self) -> bool:
        """Send one report; False when it didn't get through."""
        if "deviceKey" not in self.session:
            # Looked up here, on the thread: reading the registry is not
            # something a session's start should wait for.
            self.session["deviceKey"] = self.device_key()
        body = dict(self.session)
        try:
            title = self.title() if self.title else None
        except Exception:
            title = None
        if title:
            body["title"] = title
        state = self._state()
        if state:
            body["state"], body["stateMessage"], body["stateAt"] = state["state"], state["message"], state["at"]
        place = self._place()
        body.update(place)
        try:
            self.client._request("POST", self._path(), body)
        except Exception:
            return False
        self._reported = True
        self._state_sent = state
        self._place_sent = place
        return True

    def _place(self) -> dict:
        try:
            return dict(self.place() or {}) if self.place else {}
        except Exception:
            return {}

    def _state(self) -> Optional[dict]:
        try:
            return self.state() if self.state else None
        except Exception:
            return None

    def _run(self) -> None:
        self.report_once()
        last = time.monotonic()
        looks = self.state is not None or self.place is not None
        while not self._stop.wait(self.state_every if looks else self.interval):
            changed = (self.state is not None and self._state() != self._state_sent) or (
                self.place is not None and self._place() != self._place_sent)
            if changed or time.monotonic() - last >= self.interval:
                # (One that did not get through is tried again at the next look.)
                if self.report_once() or not changed:
                    last = time.monotonic()

    def start(self) -> "SessionReport":
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="wf-ai-session-report")
        self._thread.start()
        return self

    def stop(self) -> None:
        """Say the session is over. Without this it leaves the list anyway,
        a couple of minutes later."""
        self._stop.set()
        from workflow.ai_state import clear_state
        clear_state(self.session.get("id", ""))
        if not self._reported:
            return
        try:
            self.client._request("POST", self._path(),
                                 {"id": self.session["id"], "ended": True})
        except Exception:
            pass


def start_report(harness: str, cwd: str, task_key: Optional[str] = None,
                 task_title: Optional[str] = None,
                 title: Optional[Callable[[], Optional[str]]] = None,
                 project: Optional[str] = None) -> Optional[SessionReport]:
    """Start reporting this process's session; None when there is nowhere
    to report to, reporting is off, or the session is one NotesGraph started
    itself (a terminal session lists itself)."""
    from workflow.config import load_effective_config
    from workflow.deploy.jobs import JobClient

    if os.environ.get(SESSION_ENV):
        return None
    try:
        cfg = load_effective_config(project)
        if (cfg.get("ai") or {}).get("report_sessions", True) is False:
            return None
        ng = (cfg.get("deploy") or {}).get("notesgraph") or {}
        if not ng.get("workspace"):
            return None
        client = JobClient(url=ng.get("url", "https://app.notesgraph.com"),
                           workspace=ng["workspace"], timeout=REPORT_TIMEOUT_SECONDS)
        if not client.token:
            return None
    except Exception:
        return None
    session_id = uuid.uuid4().hex
    os.environ[ID_ENV] = session_id
    session = {
        "id": session_id,
        "harness": harness,
        "cwd": str(Path(cwd)),
        "startedAt": int(time.time() * 1000),
    }
    if task_key:
        session["task"] = task_key
    if task_title:
        session["taskTitle"] = task_title
    from workflow.ai_state import read_place, read_state
    return SessionReport(client, session, title=title, state=lambda: read_state(session_id),
                         place=lambda: read_place(session_id)).start()


def tag_requests(env: dict, session_id: Optional[str]) -> None:
    """Have the harness started with `env` name `session_id` in each request
    to its model, keeping any other headers it is already told to send.
    (Claude Code sends the lines of ANTHROPIC_CUSTOM_HEADERS as headers.)"""
    if not session_id:
        return
    kept = [line for line in (env.get(CUSTOM_HEADERS_ENV) or "").splitlines()
            if line.strip() and not line.lower().startswith(SESSION_HEADER + ":")]
    env[CUSTOM_HEADERS_ENV] = "\n".join([*kept, f"{SESSION_HEADER}: {session_id}"])

"""Device side of NotesGraph's remote terminal (`wf terminal serve`).

Connects to the server's socket.io gateway as this device, starts each
harness a browser asks for (Claude Code, Codex, Gemini CLI, a shell) inside a
pty, streams what it prints and applies keystrokes and resizes. Nothing
listens on this machine: the connection goes out, so it works behind NAT.
Protocol: docs/reference/remote-terminal.md in the NotesGraph repo.

Claude starts as `wf ai` would have it: the project's Claude account and the
capture proxy (session.apply_claude_env), plus NotesGraph's MCP tools as the
runner's own user. A plain shell is a login shell on this machine for anyone
with settings access to the workspace, so it is refused unless the device's
config allows it (terminal.allow_shell).

Output and keystrokes also go straight between a viewer and this machine
when a direct line can be made (terminal_direct.py): a Unix socket for a
viewer on this machine, a WebRTC data channel for a browser. The gateway
still gets its own copy of the output either way.

POSIX only (pty).
"""

import asyncio
import fcntl
import json
import os
import pty
import re
import shlex
import shutil
import signal
import struct
import termios
import time
from dataclasses import dataclass, field
from pathlib import Path
from collections import deque
from typing import Callable, Optional

from workflow.ai_sessions import SESSION_ENV, tag_requests
from workflow.deploy import session_direct, terminal_direct

# The server refuses output frames over 256 KB; stay well under.
CHUNK = 32 * 1024

DEFAULT_HARNESSES = {
    "claude": ["claude"],
    "codex": ["codex"],
    "gemini": ["gemini"],
}
RESUME_ARGS = {
    "claude": ["--resume"],
    "codex": ["resume"],
    "gemini": ["--resume"],
}
# A `resume` led by this starts a new conversation from that one's transcript,
# leaving it as it was (`wf side` in Gale): the gateway passes `resume` on
# as it is, kept to [A-Za-z0-9._-], so the fork is said inside it.
FORK_PREFIX = "fork."
FORK_ARGS = {
    "claude": ["--fork-session"],
}
# Per-session files (Claude's MCP config, which holds the token).
SESSIONS_DIR = Path.home() / ".wf" / "terminal"
# How often an --exit-on-update runner checks for new code.
UPDATE_POLL_SECONDS = 10.0
# Restarting for an update waits for sessions to end, but not for ever (new
# ones still start meanwhile, and hold it up too). One that has neither
# printed nor been typed into for this long counts as left behind and no
# longer holds it up...
DRAIN_IDLE_SECONDS = 15 * 60.0
# ...and after this long the restart goes ahead whatever is still running.
DRAIN_MAX_SECONDS = 2 * 60 * 60.0
# Where the sessions can be kept over the restart (terminal_handover) it waits
# only for a moment when nobody has typed into one for this long: what is
# typed while the service is away from NotesGraph is lost.
QUIET_SECONDS = 5.0
# How often each session is looked at for where it works now (see Device.look_places).
PLACE_POLL_SECONDS = 2.0
# Output kept per session while the socket is down, sent on reconnect.
BACKLOG_LIMIT = 512 * 1024

# A session id names its folder under SESSIONS_DIR, so it may not be a path:
# no separators, and not "." or "..".
SESSION_ID = re.compile(r"^(?!\.+$)[A-Za-z0-9._-]{1,128}$")
# A model as a harness takes it: an alias ("haiku") or a full id.
MODEL = re.compile(r"^[A-Za-z0-9._\[\]-]{1,64}$")


class HarnessRefused(ValueError):
    """A harness this device doesn't run."""


def harness_argv(harness: str, resume: Optional[str] = None,
                 overrides: Optional[dict] = None,
                 allow_shell: bool = False,
                 model: Optional[str] = None) -> list:
    """Command line for a harness. `overrides` maps harness -> command string.

    `model` starts wf's own command for the harness on that model; an
    override is the device owner's command and runs as written."""
    if harness == "shell":
        if not allow_shell:
            raise HarnessRefused(
                "this device doesn't serve a plain shell "
                "(set terminal.allow_shell: true in its ~/.wf/config.yaml)")
        return [os.environ.get("SHELL") or "/bin/sh", "-l"]
    if overrides and overrides.get(harness):
        argv = shlex.split(overrides[harness])
    elif harness in DEFAULT_HARNESSES:
        argv = list(DEFAULT_HARNESSES[harness])
        if model:
            if not isinstance(model, str) or not MODEL.match(model):
                raise HarnessRefused(f"{model!r} is not a model name")
            argv += ["--model", model]
    else:
        raise HarnessRefused(f"unknown harness {harness!r}")
    if resume and resume.startswith(FORK_PREFIX):
        if harness not in FORK_ARGS:
            raise HarnessRefused(f"{harness} can't fork a conversation")
        argv += RESUME_ARGS[harness] + [resume[len(FORK_PREFIX):]] + FORK_ARGS[harness]
    elif resume:
        argv += RESUME_ARGS[harness] + [resume]
    return argv


@dataclass(frozen=True)
class NotesGraphMcp:
    """Where Claude reaches NotesGraph's tools, as the runner's user."""
    url: str
    workspace: str
    token: str

    def config(self) -> dict:
        return {"mcpServers": {"notesgraph": {
            "type": "http",
            "url": f"{self.url}/api/workspaces/{self.workspace}/mcp",
            "headers": {"Authorization": f"Bearer {self.token}"},
        }}}

    def env(self) -> dict:
        """What `wf notes` reads to work on this workspace from the session."""
        return {"NOTESGRAPH_URL": self.url, "NOTESGRAPH_WORKSPACE": self.workspace,
                "NOTESGRAPH_TOKEN": self.token}


# What the service runs with for its own jobs (deploy/supervisor.py's CLAUDE_ENV) and
# sessions do not inherit: each gets its project's, as it would in a terminal.
SERVICE_ONLY_ENV = ("CLAUDE_CONFIG_DIR",)


def claude_launch(argv: list, session_dir: Path,
                  mcp: Optional[NotesGraphMcp], cwd: Optional[str] = None,
                  session_id: Optional[str] = None) -> tuple:
    """Claude with NotesGraph's MCP tools and wf's Claude account: that of
    the project whose repository holds `cwd`, else the current project's.

    With `session_id`, also the hooks of a `wf ai` session (workflow.ai_state),
    which keep what its agent is doing, the folder it works in now and its
    conversation in the session's state file.

    Returns (argv, env). The MCP config carries the token, so it is written
    owner-only into the session's own folder, removed when the session ends.
    """
    from workflow.ai_providers.claude import without_lost_resume
    from workflow.ai_sessions import ID_ENV
    from workflow.ai_state import hook_settings
    from workflow.session import apply_claude_env

    from workflow.projects import project_for_path

    env: dict = {}
    project = project_for_path(cwd) if cwd else None
    apply_claude_env(env, project)
    # (A conversation nobody wrote in has no transcript to resume: a new one, not a refusal.)
    argv, _ = without_lost_resume(argv, env.get("CLAUDE_CONFIG_DIR"))
    if session_id and not any(a == "--settings" or a.startswith("--settings=") for a in argv):
        session_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        hooks = session_dir / "state-hooks.json"
        hooks.write_text(json.dumps(hook_settings()))
        argv = [argv[0], "--settings", str(hooks), *argv[1:]]
        env[ID_ENV] = session_id
    servers = dict(mcp.config()["mcpServers"]) if mcp else {}
    # (And sculta, for building 3D models, as `wf ai` has it.)
    try:
        from workflow.ai_context import SCULTA, sculta_server
        from workflow.config import load_effective_config
        sculta = sculta_server(load_effective_config(project))
    except Exception:
        sculta = None
    if sculta:
        servers[SCULTA] = sculta
    if servers:
        session_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = session_dir / "mcp.json"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"mcpServers": servers}, f)
        argv = [argv[0], "--mcp-config", str(path), *argv[1:]]
    return argv, env


def process_cwd(pid: int) -> Optional[str]:
    """The folder process `pid` is in now; None when that can't be read."""
    if os.path.isdir("/proc"):
        try:
            return os.readlink(f"/proc/{pid}/cwd")
        except OSError:
            return None
    try:
        import ctypes
        libproc = ctypes.CDLL("/usr/lib/libproc.dylib")
        # proc_pidinfo(PROC_PIDVNODEPATHINFO): struct proc_vnodepathinfo, the
        # current folder first: a vnode_info (152 bytes), then its path.
        buf = ctypes.create_string_buffer(2352)
        if libproc.proc_pidinfo(pid, 9, ctypes.c_uint64(0), buf, ctypes.sizeof(buf)) <= 0:
            return None
        path = buf.raw[152:152 + 1024].split(b"\0", 1)[0].decode("utf-8", "replace")
        return path or None
    except (OSError, AttributeError):
        return None


def set_winsize(fd: int, cols: int, rows: int) -> None:
    fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))


@dataclass
class Pty:
    id: str
    pid: int
    fd: int
    reader: Optional[asyncio.Task] = None
    killed: bool = False
    session_dir: Optional[Path] = None
    # When it last printed or was typed into (Device.clock).
    active: float = 0.0
    # wf's own Claude, whose hooks say where it works (else its process's folder does).
    hooked: bool = False
    # When it was last typed into.
    typed: float = 0.0
    # What it printed that is not sent on yet; then KEEP, to stop reading it and leave it running.
    queue: Optional[asyncio.Queue] = None
    # The start of a character whose rest has not been read yet.
    tail: bytes = b""


# Put in a session's queue: stop here, the session goes on (Device.hand_over).
KEEP = object()


@dataclass
class Device:
    """Runs the sessions the gateway hands this machine."""
    workspace_id: str
    device_key: str
    emit: Callable  # async (event, payload) -> None
    cwd: Optional[str] = None
    overrides: dict = field(default_factory=dict)
    allow_shell: bool = False
    mcp: Optional[NotesGraphMcp] = None
    sessions_dir: Path = SESSIONS_DIR
    clock: Callable[[], float] = time.monotonic
    ptys: dict = field(default_factory=dict)
    # Output and exits that couldn't be sent while the socket was down, by
    # session, in order; `flush` sends them on reconnect.
    backlog: dict = field(default_factory=dict)
    # Direct channels to browsers (terminal_direct.Direct), when there are any.
    direct: Optional[object] = None
    # How much each session has printed, in UTF-16 units: where its next
    # output starts. Sent with the output so the gateway and a direct channel
    # number it alike.
    printed: dict = field(default_factory=dict)
    # Where each session was last said to work, and its conversation (look_places).
    places: dict = field(default_factory=dict)
    state_dir: Optional[Path] = None

    def _ref(self, session_id: str) -> dict:
        return {"workspaceId": self.workspace_id, "sessionId": session_id}

    async def _send(self, event: str, payload: dict) -> None:
        """Send, or keep it for `flush` when the socket is down.

        A harness keeps running through a dropped connection: its output and
        exit wait here instead of failing the reader that produced them.
        """
        sid = payload["sessionId"]
        queue = self.backlog.get(sid)
        if not queue:
            try:
                await self.emit(event, payload)
                return
            except Exception:
                queue = self.backlog.setdefault(sid, deque())
        queue.append((event, payload))
        size = sum(len(p.get("data", "")) for _, p in queue)
        # Drop the oldest output past the limit; never an exit.
        while size > BACKLOG_LIMIT and queue[0][0] == "terminal:device:output":
            size -= len(queue.popleft()[1].get("data", ""))

    async def _output(self, sid: str, text: str) -> None:
        """Something a session printed: to its direct channels at once, and
        to the gateway."""
        offset = self.printed.get(sid, 0)
        self.printed[sid] = offset + terminal_direct.units(text)
        if self.direct:
            self.direct.output(sid, offset, text)
        await self._send("terminal:device:output",
                         {**self._ref(sid), "data": text, "offset": offset})

    def _ended(self, sid: str) -> None:
        self.printed.pop(sid, None)
        if self.direct:
            self.direct.end(sid)

    async def flush(self) -> set:
        """Send what waited while disconnected. Returns the sessions whose
        exit went out with it."""
        ended = set()
        for sid in list(self.backlog):
            queue = self.backlog[sid]
            while queue:
                event, payload = queue[0]
                try:
                    await self.emit(event, payload)
                except Exception:
                    return ended
                queue.popleft()
                if event == "terminal:device:exit":
                    ended.add(sid)
            self.backlog.pop(sid, None)
        return ended

    def _launch(self, session: dict, sid: str, cwd: Optional[str] = None) -> tuple:
        """(argv, env, session_dir) for a session; raises if refused."""
        harness = session.get("harness", "shell")
        argv = harness_argv(harness, session.get("resume"), self.overrides,
                            self.allow_shell, session.get("model"))
        own_claude = harness == "claude" and not self.overrides.get("claude")
        # A shell and wf's own Claude can run `wf notes` on the workspace the
        # session was opened from. Not Codex, Gemini or an owner's override:
        # the token would be in the environment of a program wf didn't vet,
        # for it and whatever it runs to log or pass on.
        notes_env = self.mcp.env() if self.mcp and (harness == "shell" or own_claude) else {}
        # Only wf's own Claude gets the MCP config; an override is the
        # device owner's command, run as written.
        if own_claude:
            session_dir = self.sessions_dir / sid
            argv, env = claude_launch(argv, session_dir, self.mcp, cwd, sid)
            return argv, {**notes_env, **env}, session_dir
        if harness == "shell":
            # A `claude` (`wf ai`) run in it keeps its conversation in the session's state file, by this id.
            from workflow.ai_sessions import ID_ENV
            return argv, {**notes_env, ID_ENV: sid}, None
        return argv, notes_env, None

    def _folder(self, session: dict) -> Optional[str]:
        """Where a session's harness starts: the folder the session names
        (one registered on this device, which NotesGraph looked up), else the
        device's own. Raises when the named folder isn't here: starting
        somewhere else would run the harness on the wrong project."""
        named = session.get("cwd")
        if not named:
            return self.cwd
        if not isinstance(named, str) or not os.path.isdir(named):
            raise HarnessRefused(f"the folder {named} is not on this machine")
        return named

    async def spawn(self, session: dict) -> None:
        sid = str(session.get("id") or "")
        if not SESSION_ID.match(sid):
            # Not one the gateway makes; nothing safe to name a folder after.
            return
        if sid in self.ptys:
            return
        cols = int(session.get("cols") or 80)
        rows = int(session.get("rows") or 24)
        session_dir = None
        try:
            cwd = self._folder(session)
            argv, env, session_dir = self._launch(session, sid, cwd)
            pid, fd = pty.fork()
        except Exception as err:  # refused harness, fork failure
            if session_dir:
                shutil.rmtree(session_dir, ignore_errors=True)
            await self._send("terminal:device:started", self._ref(sid))
            await self._output(sid, f"\r\n[wf] cannot start: {err}\r\n")
            self._ended(sid)
            await self._send("terminal:device:exit", {**self._ref(sid), "code": 127})
            return
        if pid == 0:  # child
            try:
                if cwd:
                    os.chdir(cwd)
                # The service's own Claude account (the installing shell's, for its jobs) is not the session's:
                # a session has its project's, as a shell in a terminal would.
                for key in SERVICE_ONLY_ENV:
                    os.environ.pop(key, None)
                os.environ.update(env)
                os.environ["TERM"] = "xterm-256color"
                os.environ[SESSION_ENV] = sid
                tag_requests(os.environ, sid)
                os.execvp(argv[0], argv)
            except Exception as err:
                os.write(2, f"[wf] cannot start {argv[0]}: {err}\r\n".encode())
            os._exit(127)
        set_winsize(fd, cols, rows)
        p = Pty(id=sid, pid=pid, fd=fd, session_dir=session_dir, active=self.clock(),
                hooked=session_dir is not None)
        self.ptys[sid] = p
        await self._send("terminal:device:started", self._ref(sid))
        p.reader = asyncio.create_task(self._pump(p))

    async def _pump(self, p: Pty) -> None:
        loop = asyncio.get_running_loop()
        queue = p.queue = asyncio.Queue()

        def on_readable():
            try:
                data = os.read(p.fd, CHUNK)
            except OSError:
                data = b""
            queue.put_nowait(data)
            if not data:
                loop.remove_reader(p.fd)

        loop.add_reader(p.fd, on_readable)
        decoder_tail = p.tail
        kept = False
        try:
            while True:
                data = await queue.get()
                if data is KEEP:
                    kept, p.tail = True, decoder_tail
                    return
                if not data:
                    break
                p.active = self.clock()
                data = decoder_tail + data
                text = data.decode("utf-8", errors="ignore")
                # Keep an incomplete trailing multi-byte sequence for next read.
                try:
                    data.decode("utf-8")
                    decoder_tail = b""
                except UnicodeDecodeError as err:
                    if err.end == len(data):
                        decoder_tail = data[err.start:]
                        text = data[:err.start].decode("utf-8", errors="ignore")
                    else:
                        decoder_tail = b""
                if text:
                    await self._output(p.id, text)
        finally:
            if not kept:
                await self._over(p)

    async def _over(self, p: Pty) -> None:
        """Session `p` has closed its terminal: wait for it to end, and say so."""
        code = await self._reap(p)
        self.ptys.pop(p.id, None)
        try:
            os.close(p.fd)
        except OSError:
            pass
        if p.session_dir:
            shutil.rmtree(p.session_dir, ignore_errors=True)
        from workflow.ai_state import clear_state
        clear_state(p.id, *([self.state_dir] if self.state_dir else []))
        self.places.pop(p.id, None)
        self._ended(p.id)
        await self._send("terminal:device:exit", {**self._ref(p.id), "code": code})

    async def _reap(self, p: Pty) -> int:
        for _ in range(50):
            try:
                pid, status = os.waitpid(p.pid, os.WNOHANG)
            except ChildProcessError:
                return 0
            if pid:
                return os.waitstatus_to_exitcode(status)
            await asyncio.sleep(0.1)
        self._signal(p, signal.SIGKILL)
        try:
            _, status = os.waitpid(p.pid, 0)
            return os.waitstatus_to_exitcode(status)
        except ChildProcessError:
            return -9

    @staticmethod
    def _signal(p: Pty, sig: int) -> None:
        try:
            os.killpg(os.getpgid(p.pid), sig)
        except (ProcessLookupError, PermissionError):
            try:
                os.kill(p.pid, sig)
            except ProcessLookupError:
                pass

    def place(self, p: Pty) -> dict:
        """Where session `p` works now, and the conversation its agent is in: what its hooks last said (wf's own
        Claude, which can go into another folder without its process doing so), else its process's folder."""
        from workflow.ai_state import read_place
        place = read_place(p.id, *([self.state_dir] if self.state_dir else []))
        # (A shell is where its own process is, whatever a Claude run in it last said.)
        if not p.hooked:
            place.pop("cwd", None)
        if "cwd" not in place:
            cwd = process_cwd(p.pid)
            if cwd:
                place["cwd"] = cwd
        # (A conversation Claude was started on, before its hooks have said where it began: where it was started.)
        if place.get("conversation") and "conversationCwd" not in place and place.get("cwd"):
            place["conversationCwd"] = place["cwd"]
        return place

    async def look_places(self) -> None:
        """Tell the gateway where each session works now, when that changed: a session that ends is started again
        there (a view in Gale does), on the same conversation."""
        for p in list(self.ptys.values()):
            place = self.place(p)
            if place and place != self.places.get(p.id):
                self.places[p.id] = place
                await self._send("terminal:device:place", {**self._ref(p.id), **place})

    def stdin(self, session_id: str, data: str) -> None:
        p = self.ptys.get(str(session_id))
        if p:
            p.active = p.typed = self.clock()
            os.write(p.fd, data.encode("utf-8"))

    def resize(self, session_id: str, cols: int, rows: int) -> None:
        p = self.ptys.get(str(session_id))
        if p:
            set_winsize(p.fd, int(cols), int(rows))

    def kill(self, session_id: str) -> None:
        p = self.ptys.get(str(session_id))
        if p:
            p.killed = True
            self._signal(p, signal.SIGHUP)

    def idle_seconds(self) -> float:
        """How long since any session printed or was typed into."""
        now = self.clock()
        return min((now - p.active for p in self.ptys.values()), default=0.0)

    def quiet_seconds(self) -> float:
        """How long since any session was typed into."""
        now = self.clock()
        return min((now - p.typed for p in self.ptys.values()), default=now)

    async def hand_over(self) -> dict:
        """Stop reading the sessions and say all there is to know of them, for
        another Device to go on with (`take_back`). They run on meanwhile:
        what they print waits in their ptys."""
        loop = asyncio.get_running_loop()
        # (One being started just now is let start.)
        while any(p.reader is None for p in self.ptys.values()):
            await asyncio.sleep(0.01)
        readers = []
        for p in list(self.ptys.values()):
            readers.append(p.reader)
            # (Not begun reading yet: give it its turn.)
            while p.queue is None:
                await asyncio.sleep(0)
            if p.id not in self.ptys:
                continue
            loop.remove_reader(p.fd)
            p.queue.put_nowait(KEEP)
        # (What was read already is sent on, or kept for when NotesGraph is back. One that
        # ended by now ends as ever.)
        await asyncio.gather(*readers, return_exceptions=True)
        rings = self.direct.rings if self.direct else {}
        return {
            "sessions": [{
                "id": p.id, "pid": p.pid, "fd": p.fd, "killed": p.killed, "hooked": p.hooked,
                "active": p.active, "typed": p.typed, "tail": p.tail.hex(),
                "session_dir": str(p.session_dir) if p.session_dir else None,
                "printed": self.printed.get(p.id, 0),
                "recent": [[o, text] for o, text in rings[p.id].since(-1)] if p.id in rings else [],
            } for p in self.ptys.values()],
            "backlog": {sid: list(queue) for sid, queue in self.backlog.items() if queue},
        }

    def take_back(self, state: dict) -> None:
        """Go on with the sessions of `hand_over`, in the process that started them."""
        for s in state["sessions"]:
            p = Pty(id=s["id"], pid=s["pid"], fd=s["fd"], killed=s["killed"], hooked=s["hooked"],
                    active=s["active"], typed=s["typed"], tail=bytes.fromhex(s["tail"]),
                    session_dir=Path(s["session_dir"]) if s["session_dir"] else None)
            self.ptys[p.id] = p
            self.printed[p.id] = s["printed"]
            if self.direct:
                for offset, text in s["recent"]:
                    self.direct.rings.setdefault(p.id, terminal_direct.Ring()).add(offset, text)
            p.reader = asyncio.create_task(self._pump(p))
        for sid, queue in state["backlog"].items():
            self.backlog[sid] = deque((event, payload) for event, payload in queue)

    async def kill_all(self, notice: Optional[str] = None) -> None:
        for p in list(self.ptys.values()):
            if notice:
                await self._output(p.id, f"\r\n[wf] {notice}\r\n")
            self._signal(p, signal.SIGHUP)
        tasks = [p.reader for p in self.ptys.values() if p.reader]
        if tasks:
            await asyncio.wait(tasks, timeout=7)


async def serve(url: str, token: str, workspace_id: str, device_key: str,
                cwd: Optional[str] = None, overrides: Optional[dict] = None,
                allow_shell: bool = False, mcp: Optional[NotesGraphMcp] = None,
                stop_when: Optional[Callable[[], bool]] = None,
                on_event: Callable = lambda *a: None,
                drain_idle: Optional[float] = None,
                drain_max: Optional[float] = None,
                direct: bool = True,
                ice_servers: Optional[list] = None,
                local_socket: Optional[Path] = None,
                can_keep: Optional[Callable[[], bool]] = None,
                taken: Optional[dict] = None) -> Optional[dict]:
    """Stay connected and run sessions until cancelled.

    With `stop_when` (an UpdateWatch), returns once it says so and no session
    is running, so a supervisor can restart this on new code without cutting
    off a session someone is using. It starts no session while it waits, so
    the wait is bounded: sessions all idle for `drain_idle` seconds (default
    DRAIN_IDLE_SECONDS), or still running `drain_max` seconds after the update
    (default DRAIN_MAX_SECONDS), are ended for the restart.

    With `can_keep` (terminal_handover.ready) the sessions need not end for
    it: once `stop_when` says so, `can_keep` does too, and nobody has typed
    for QUIET_SECONDS, returns the running sessions (Device.hand_over), for
    the caller to hand to the new code, which gives them here as `taken`.

    With `direct`, viewers on this machine are taken at `local_socket` (a
    Unix socket; None: nowhere), and (with aiortc installed) a browser that
    asks gets a data channel straight to this machine; `ice_servers` are the STUN/TURN servers
    both ends use to find a path across networks (None: a public STUN
    server; an empty list: none, so same machine or network only).
    """
    import socketio

    sio = socketio.AsyncClient(reconnection=True, reconnection_delay=2,
                               reconnection_delay_max=30)

    async def emit(event: str, payload: dict):
        await sio.emit(event, payload)

    device = Device(workspace_id, device_key, emit, cwd, overrides or {},
                    allow_shell, mcp)
    pipes = watching = None
    if direct:
        async def signal(session_id: str, viewer: str, data: dict):
            await sio.emit("terminal:device:signal",
                           {"workspaceId": workspace_id, "sessionId": session_id,
                            "viewer": viewer, "data": data})

        device.direct = terminal_direct.Direct(
            signal, device.stdin, lambda sid: sid in device.ptys, ice_servers, on_event)

        # The sessions people started on this machine themselves (`wf ai`):
        # a client elsewhere reaches their sockets through here.
        async def ai_signal(session_id: str, viewer: str, data: dict):
            await sio.emit("ai:device:signal",
                           {"workspaceId": workspace_id, "sessionId": session_id,
                            "viewer": viewer, "data": data})

        pipes = session_direct.Pipes(ai_signal, ice_servers, on_event=on_event)
        # What the agents of the sessions run here did, for an editor elsewhere (`watch` channels).
        watching = session_direct.Pipes(signal, ice_servers, on_event=on_event,
                                        here=lambda sid: sid in device.ptys)
    signalling: set = set()
    if taken:
        # (Before connecting: a session not known here is said to be over.)
        device.take_back(taken)
    stopping = False
    # Whether the sessions go on over the restart, as far as is known.
    keeping = can_keep is not None
    kept = None
    # Past waiting: what is asked for now is left for the next process.
    leaving = False
    notice = None
    drain_idle = DRAIN_IDLE_SECONDS if drain_idle is None else drain_idle
    drain_max = DRAIN_MAX_SECONDS if drain_max is None else drain_max

    async def announce():
        ack = await sio.call("terminal:device:attach",
                             {"workspaceId": workspace_id, "deviceKey": device_key},
                             timeout=15)
        if isinstance(ack, dict) and ack.get("error"):
            raise RuntimeError(ack["error"].get("message", "refused"))
        data = (ack or {}).get("data") or {}
        # What sessions printed, and how they ended, while the socket was down.
        ended = await device.flush()
        # (A gateway started again knows no session's place: each is said again.)
        device.places.clear()
        # `live` sessions we no longer have (this process restarted) are gone.
        for s in data.get("live") or []:
            if str(s["id"]) not in device.ptys and str(s["id"]) not in ended \
                    and str(s["id"]) not in device.backlog:
                await emit("terminal:device:exit",
                           {"workspaceId": workspace_id, "sessionId": s["id"], "code": None})
        for s in data.get("pending") or []:
            await device.spawn(s)
        on_event("attached", device_key)

    @sio.event
    async def connect():
        await announce()

    @sio.on("terminal:spawn")
    async def _spawn(session):
        if leaving:
            # Exiting for an update: the next process picks it up as pending.
            return
        on_event("spawn", session)
        await device.spawn(session)
        sid = str(session.get("id") or "")
        if stopping and not keeping and sid in device.ptys:
            # Started on the old code while waiting to restart: said, as the
            # restart may end it once everything here is idle.
            await device._output(sid, "[wf] wf was updated and restarts once the sessions here are "
                                      "idle: this one may be ended then\r\n")

    @sio.on("terminal:stdin")
    async def _stdin(body):
        device.stdin(body["sessionId"], body["data"])

    @sio.on("terminal:resize")
    async def _resize(body):
        device.resize(body["sessionId"], body["cols"], body["rows"])

    @sio.on("terminal:kill")
    async def _kill(body):
        device.kill(body["sessionId"])

    @sio.on("terminal:signal")
    async def _signal(body):
        # Its own task: gathering candidates can take seconds, and must not
        # hold up the keystrokes that arrive on this socket meanwhile.
        if device.direct and isinstance(body, dict):
            data = body.get("data") if isinstance(body.get("data"), dict) else {}
            watch = data.get("kind") == session_direct.WATCH
            task = asyncio.create_task((watching if watch else device.direct).on_signal(body))
            signalling.add(task)
            task.add_done_callback(signalling.discard)

    @sio.on("ai:signal")
    async def _ai_signal(body):
        if pipes and isinstance(body, dict):
            task = asyncio.create_task(pipes.on_signal(body))
            signalling.add(task)
            task.add_done_callback(signalling.discard)

    async def watch_places():
        while True:
            await asyncio.sleep(PLACE_POLL_SECONDS)
            try:
                await device.look_places()
            except Exception as err:  # never the end of serving
                on_event("place-error", str(err))

    # retry: keep trying when NotesGraph (or the network) isn't there yet,
    # as at login, instead of exiting for the supervisor to give up on.
    await sio.connect(url, headers={"Authorization": f"Bearer {token}"},
                      transports=["websocket"], wait_timeout=20, retry=True)
    places = asyncio.create_task(watch_places())
    try:
        if device.direct and local_socket:
            await device.direct.listen(local_socket)
        if stop_when is None:
            await sio.wait()
        else:
            while True:
                if stop_when():
                    if not stopping:
                        stopping = True
                        since = device.clock()
                        on_event("stopping", len(device.ptys))
                    if not device.ptys:
                        leaving = True
                        break
                    def moment():
                        return (device.quiet_seconds() >= QUIET_SECONDS
                                or device.clock() - since >= drain_max)

                    if can_keep and moment():
                        # (Asked each time: code being changed may load a moment later.)
                        keeping = await asyncio.to_thread(can_keep)
                        if keeping and moment() and device.ptys:
                            leaving = True
                            on_event("keeping", len(device.ptys))
                            kept = await device.hand_over()
                            break
                    if keeping:
                        await asyncio.sleep(min(1.0, UPDATE_POLL_SECONDS))
                        continue
                    if (device.idle_seconds() >= drain_idle
                            or device.clock() - since >= drain_max):
                        leaving = True
                        on_event("cutting", len(device.ptys))
                        notice = "wf was updated and is restarting: session ended"
                        break
                await asyncio.sleep(UPDATE_POLL_SECONDS)
    finally:
        places.cancel()
        if kept is None:
            await device.kill_all(notice)
        else:
            try:
                # Answered once all that was sent before it has been taken in.
                await sio.call("terminal:device:attach",
                               {"workspaceId": workspace_id, "deviceKey": device_key}, timeout=5)
            except Exception:  # not connected, say: what was not sent is handed over
                pass
        if device.direct:
            await device.direct.close()
        if pipes:
            await pipes.close()
        if watching:
            await watching.close()
        await sio.disconnect()
    return kept

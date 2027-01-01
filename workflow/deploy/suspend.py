"""Suspending a run that waits for a person, and going on once they answer.

A question can wait for hours, and all that time the run holds a Claude
process, its MCP servers and one of the runner's slots. Past the limit the
server sends with the job (`suspendAfterMs`; null: never), the run is closed
instead: job_exec kills Claude and leaves suspended.json, the runner gives
the job back (POST /jobs/<id>/suspend), and the answer queues it again. The
next claim resumes the same session, in the same directory, with the answer
as its first message. NotesGraph's cloud runner does the same
(tools/agent-runner/src/suspend.ts and claude-process.ts).

    agent_mcp.Questions.ask   leaves waiting-<question id> while it waits
    ClaudeTalk (job_exec)     sees the wait pass the limit, reads the
                              session's spend, kills Claude
    suspended.json            what the next go needs; its presence says the
                              run is suspended
    jobs.run_job              reads it on the next claim, with the answer
    resuming.json             the same with the answer, from there until the
                              run ends: an attempt that is cut off is claimed
                              again with no suspended.json

Claude is killed with SIGKILL: told to stop, the CLI reports the open call as
failed and calls the model once more. The kill also loses what the session
spent, which the CLI saves only on a clean exit, so that is asked for first.
"""

import json
import os
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Optional

SUSPENDED_FILE = "suspended.json"
# What a run that goes on was suspended with, its answer, and the prompts that
# told it; until it ends.
RESUMING_FILE = "resuming.json"
# The one call the person allowed while the run was suspended.
GRANTED_FILE = "granted.json"
VERSION = 1
# How often a running agent is checked for a wait past the limit.
CHECK_SECONDS = 1.0
# How long the CLI gets to say what the session spent.
SPEND_SECONDS = 5.0
# The most of a call's input repeated to the agent.
MAX_INPUT = 20_000


# --- files ----------------------------------------------------------------------

def write_owner_only(path: Path, value: dict) -> None:
    """JSON only this user can read (a tool's input may hold anything), put
    in place whole."""
    tmp = path.with_name(path.name + ".new")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(value, f)
    os.replace(tmp, path)


def _read(path: Path) -> Optional[dict]:
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def read_suspended(job_dir: Path) -> Optional[dict]:
    """What a suspended run left, or None when this one isn't suspended."""
    saved = _read(job_dir / SUSPENDED_FILE)
    if not saved or saved.get("version") != VERSION:
        return None
    return saved if (saved.get("question") or {}).get("id") else None


def read_resuming(job_dir: Path) -> Optional[dict]:
    """{"saved", "answer", "told"} of a run that went on after it was suspended
    and was cut off before its end; None for any other."""
    going = _read(job_dir / RESUMING_FILE)
    if not going or going.get("version") != VERSION or not isinstance(going.get("saved"), dict):
        return None
    return going


def go_on(job_dir: Path, saved: dict, answer: Optional[dict], told: list) -> None:
    """The run is not suspended from here. What it needs should it be cut off
    is written first, so at every moment one of the two files has it."""
    write_owner_only(job_dir / RESUMING_FILE,
                     {"version": VERSION, "saved": saved, "answer": answer, "told": told})
    (job_dir / SUSPENDED_FILE).unlink(missing_ok=True)


def forget(job_dir: Path) -> None:
    for name in (SUSPENDED_FILE, RESUMING_FILE):
        (job_dir / name).unlink(missing_ok=True)


def waiting(job_dir: Path) -> list:
    """The questions the run waits on now, as Questions.ask left them."""
    found = (_read(path) for path in job_dir.glob("waiting-*") if path.suffix != ".new")
    return [q for q in found if q and q.get("id") and isinstance(q.get("askedAt"), (int, float))]


# --- the call allowed while suspended ---------------------------------------------

_granted_lock = threading.Lock()


def same_call(a: Optional[dict], name: str, tool_input: dict) -> bool:
    """Whether this is the call the person allowed. A Bash command's
    description is the model's own words for it and may come out differently."""
    def essence(value):
        if name == "Bash" and isinstance(value, dict):
            return {k: v for k, v in value.items() if k != "description"}
        return value
    return bool(a) and a.get("name") == name and essence(a.get("input")) == essence(tool_input)


def take_granted(job_dir: Optional[Path], name: str, tool_input: dict) -> bool:
    """True, once, for the call the person allowed while the run was suspended."""
    if job_dir is None:
        return False
    path = job_dir / GRANTED_FILE
    with _granted_lock:
        if not same_call(_read(path), name, tool_input):
            return False
        path.unlink(missing_ok=True)
        return True


# --- what the agent is told -------------------------------------------------------

def _long(seconds: float) -> str:
    minutes = max(1, round(seconds / 60))
    if minutes < 60:
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    hours = round(minutes / 60)
    if hours < 48:
        return f"{hours} hour{'s' if hours != 1 else ''}"
    return f"{round(hours / 24)} days"


def approved(question: dict, answer: dict) -> bool:
    """Whether the person let the waiting call go ahead."""
    if question.get("approvals"):
        return (answer.get("answer") or "").strip() == question.get("approveWith")
    return question.get("kind") == "permission" and bool(answer.get("allowed"))


def answer_note(question: dict, answer: dict) -> str:
    """The question and the person's answer, for an agent whose open call
    never got its result."""
    said = (answer.get("answer") or "").strip()
    if question.get("approvals"):
        if approved(question, answer):
            return (f"Your git push waited for the user's approval:\n{question.get('text')}\n"
                    "The user approved it, but the push has not run. If you still need it, make the "
                    "same call with the same input now; it goes through without asking.")
        return (f"Your git push waited for the user's approval:\n{question.get('text')}\n"
                f"The user did not approve it, and the push has not run. Their answer: {said or 'none'}\n"
                "Take those changes out, or do what they say, before pushing again.")
    if question.get("kind") == "permission":
        tool = question.get("tool") or {}
        shown = json.dumps(tool.get("input") or {}, ensure_ascii=False, indent=1)
        if len(shown) > MAX_INPUT:
            shown = shown[:MAX_INPUT] + "\n… (cut)"
        asked = f"You asked for permission to call {tool.get('name') or 'a tool'} with this input:\n{shown}\n"
        if approved(question, answer):
            return (asked + "The user allowed it, but the call has not run. If you still need it, make the "
                    "same call with the same input now; it goes through without asking.")
        return (asked + "The user denied this, and the call has not run."
                + (f" They said: {said}" if said else ""))
    return f"You asked: {question.get('text')}\nThe answer: {said}\nDon't ask it again."


def _note(saved: dict, answer: Optional[dict]) -> str:
    if answer is None:
        return "Your last question is gone from NotesGraph. If you still need the answer, ask again."
    return answer_note(saved["question"], answer)


def resume_prompt(saved: dict, answer: Optional[dict], now: Optional[float] = None) -> str:
    """The first message of a resumed session."""
    waited = (time.time() if now is None else now) - (saved.get("suspendedAt") or 0)
    return (f"This run was closed for {_long(waited)} while your last question waited for an answer. "
            f"It goes on now where it stopped.\n\n{_note(saved, answer)}\n\nGo on with the task.")


def start_over_note(saved: dict, answer: Optional[dict]) -> str:
    """Added to the task's own prompt when the session could not be found."""
    return ("An earlier session worked on this until it asked the user something. Its conversation is "
            "lost, but its work is still in the working directory: look at the files, the git log and "
            f"the notes before redoing anything.\n\n{_note(saved, answer)}")


# --- the process ------------------------------------------------------------------

def descendants(pid: int) -> list:
    """The processes under `pid`: Claude's MCP servers and waiting hooks."""
    try:
        listed = subprocess.run(["ps", "-axo", "pid=,ppid="], capture_output=True, text=True,
                                timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    children: dict = {}
    for line in listed.splitlines():
        child, parent = line.split()
        children.setdefault(int(parent), []).append(int(child))
    found, todo = [], [pid]
    while todo:
        more = children.get(todo.pop(), [])
        found += more
        todo += more
    return found


def kill_tree(proc: subprocess.Popen, still: Callable[[], bool] = lambda: True) -> bool:
    """SIGKILL Claude, then what it had started. Claude goes first, so it
    never sees a server or hook fail. Listing what it started takes a moment,
    so it is paused meanwhile: when `still` is then false, it goes on
    untouched, and False is returned."""
    proc.send_signal(signal.SIGSTOP)
    killed = False
    try:
        under = descendants(proc.pid)
        if not still():
            return False
        proc.kill()
        killed = True
    finally:
        if not killed:
            proc.send_signal(signal.SIGCONT)
    for pid in under:
        try:
            os.kill(pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
    return True


def tokens_of(by_model: Optional[dict]) -> Optional[int]:
    """All the tokens in Claude's usage per model; None when it gave none."""
    usage = [u for u in (by_model or {}).values() if isinstance(u, dict)]
    if not usage:
        return None
    return sum(int(u.get(key) or 0) for u in usage
               for key in ("inputTokens", "outputTokens",
                           "cacheReadInputTokens", "cacheCreationInputTokens"))


def streamed_argv(argv: list) -> list:
    """`argv` (the prompt last) with the prompt left for stdin, which
    ClaudeTalk writes; that keeps a way to ask the CLI things."""
    return [*argv[:-1], "--input-format", "stream-json"]


class ClaudeTalk:
    """Talks to one running Claude over its stdin, and suspends it.

    `feed` takes each line it prints. A thread sends the prompt and watches
    for a question that has waited `after_seconds`. A run is suspended only
    when that question is all that is going on: exactly one open tool call
    (so no other tool or subagent, whose Agent call is open too) and no
    background task.

    The input stays open past the prompt so the spend can be asked for, and
    is closed at the first result. From there the CLI behaves as it does with
    the prompt on its command line: it waits for what still runs in the
    background, takes a turn on it, and exits. Permission calls don't need the
    input here, since they go to an MCP server of their own (agent_mcp).
    """

    def __init__(self, job_dir: Path, after_seconds: float, every: float = CHECK_SECONDS,
                 clock: Callable[[], float] = time.time):
        self.job_dir, self.after, self.every = job_dir, after_seconds, every
        self.clock = clock
        # The agent's own turns so far, by message: one can come in several events.
        self.turns: set = set()
        self.proc: Optional[subprocess.Popen] = None
        # Set by a suspension: the question it was for, and the session's
        # spend just before the kill (None when the CLI didn't say).
        self.question: Optional[dict] = None
        self.spent_at_end: Optional[dict] = None
        self._open: set = set()
        self._background = 0
        self._replies: dict = {}
        self._asked = 0
        self._changed = threading.Condition()
        self._over = threading.Event()
        self._thread: Optional[threading.Thread] = None

    def start(self, proc: subprocess.Popen, prompt: str,
              on_counted: Optional[Callable[[Optional[dict]], None]] = None) -> None:
        """Send the prompt and start watching. With `on_counted`, first tell
        it what the session already counts as spent."""
        self.proc = proc
        self._thread = threading.Thread(target=self._run, args=(prompt, on_counted),
                                        name="claude-talk", daemon=True)
        self._thread.start()

    def end(self) -> None:
        """Claude has exited, or is being stopped: watch no longer."""
        self._over.set()
        with self._changed:
            self._changed.notify_all()
        if self._thread is not None:
            self._thread.join()

    def _run(self, prompt: str, on_counted) -> None:
        if on_counted is not None:
            on_counted(self.spent())
        self._send({"type": "user", "message": {"role": "user", "content": prompt},
                    "parent_tool_use_id": None})
        while not self._over.wait(self.every):
            if self._maybe_suspend():
                return

    # --- what it prints ---

    def feed(self, line: str) -> None:
        try:
            event = json.loads(line)
        except ValueError:
            return
        if not isinstance(event, dict):
            return
        kind = event.get("type")
        with self._changed:
            if kind == "control_response":
                response = event.get("response") or {}
                self._replies[response.get("request_id")] = response
                self._changed.notify_all()
            elif kind == "system" and event.get("subtype") == "background_tasks_changed":
                self._background = len(event.get("tasks") or [])
            elif kind in ("assistant", "user"):
                if kind == "assistant" and not event.get("parent_tool_use_id"):
                    self.turns.add((event.get("message") or {}).get("id"))
                content = (event.get("message") or {}).get("content")
                for part in content if isinstance(content, list) else []:
                    if not isinstance(part, dict):
                        continue
                    if part.get("type") == "tool_use":
                        self._open.add(part.get("id"))
                    elif part.get("type") == "tool_result":
                        self._open.discard(part.get("tool_use_id"))
            elif kind == "result" and not event.get("parent_tool_use_id"):
                self._close()

    # --- its input ---

    def _send(self, message: dict) -> bool:
        try:
            self.proc.stdin.write(json.dumps(message) + "\n")
            self.proc.stdin.flush()
            return True
        except (OSError, ValueError):
            return False  # it exited, or its input is closed

    def _close(self) -> None:
        try:
            self.proc.stdin.close()
        except (OSError, ValueError):
            pass

    def spent(self, timeout: float = SPEND_SECONDS) -> Optional[dict]:
        """{"costUsd", "tokens"} of the session so far, None if the CLI
        doesn't say in time."""
        self._asked += 1
        request = f"spend-{self._asked}"
        if not self._send({"type": "control_request", "request_id": request,
                           "request": {"subtype": "get_usage", "skip_behaviors": True}}):
            return None
        with self._changed:
            self._changed.wait_for(lambda: request in self._replies or self._over.is_set(), timeout)
            reply = self._replies.pop(request, None) or {}
        session = (reply.get("response") or {}).get("session")
        if not isinstance(session, dict) or not isinstance(session.get("total_cost_usd"), (int, float)):
            return None
        return {"costUsd": session["total_cost_usd"],
                "tokens": tokens_of(session.get("model_usage")) or 0}

    # --- suspending ---

    def _waited_out(self) -> Optional[dict]:
        """The question to suspend for now, if there is one."""
        asked = waiting(self.job_dir)
        with self._changed:
            alone = len(self._open) == 1 and not self._background
        if len(asked) != 1 or not alone or self.clock() - asked[0]["askedAt"] < self.after:
            return None
        return asked[0]

    def _maybe_suspend(self) -> bool:
        question = self._waited_out()
        if question is None:
            return False
        spent = self.spent()

        def still() -> bool:
            # Asking took a moment: the answer may have come meanwhile.
            now = self._waited_out()
            return now is not None and now["id"] == question["id"] and not self._over.is_set()
        # Checked again with Claude paused. An answer takes its marker away
        # before it reaches Claude, so with the marker there, Claude has done
        # nothing with one.
        if not still() or not kill_tree(self.proc, still):
            return False
        self.question, self.spent_at_end = question, spent
        return True

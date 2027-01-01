"""Remote terminals from the agent runner.

`wf agent serve` is what a deployed machine runs: it claims the jobs queued
for the machine (agent runs, automations). A machine that has it can be
given work but, on its own, not a prompt: for that `wf terminal serve` had to
be installed beside it. Here the runner serves terminals as well, in the same
process, so a machine NotesGraph can deploy to is also one it can open a
session on: the same sessions, over the same socket, and reached straight
from a viewer over the same WebRTC channel (see terminal_direct).

Only one process on a machine may serve its terminals, or each would start
every session asked for. Whoever holds LOCK does: `wf terminal serve` takes
it too, and waits for it. The runner gives way to a `wf terminal` service:
where one is installed it serves none itself, and when one is installed
while it runs it stops once its own sessions have ended.

What may be started is the machine's own say, as ever: `terminal.*` in its
~/.wf/config.yaml (a plain shell only with terminal.allow_shell: true), and
`agent.terminal: false` keeps the runner from serving any.
"""

import asyncio
import fcntl
import os
import threading
from pathlib import Path
from typing import Callable, Optional

# Held (flock) by the process that serves this machine's terminals.
LOCK = Path.home() / ".wf" / "terminal.lock"
# How often a process waiting for the lock looks again.
LOCK_POLL_SECONDS = 5.0


class Held:
    """The lock on serving this machine's terminals. `take()` says whether it
    is ours now; it stays ours until `release()` or the process ends."""

    def __init__(self, path: Path = LOCK):
        self.path = path
        self._file = None

    def take(self) -> bool:
        if self._file is not None:
            return True
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle = open(self.path, "a+")
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        handle.seek(0)
        handle.truncate()
        handle.write(f"{os.getpid()}\n")
        handle.flush()
        self._file = handle
        return True

    def fileno(self) -> Optional[int]:
        """The open file the lock is on, while it is ours."""
        return self._file.fileno() if self._file is not None else None

    def adopt(self, fd: Optional[int]) -> None:
        """Hold the lock that this process had before it became new code
        (terminal_handover): it is on the open file `fd`."""
        if fd is not None:
            self._file = os.fdopen(fd, "a+")

    def holder(self) -> Optional[int]:
        """The process that wrote itself into the lock last, for saying who has it."""
        try:
            return int(self.path.read_text().strip() or 0) or None
        except (OSError, ValueError):
            return None

    def release(self) -> None:
        if self._file is not None:
            try:
                fcntl.flock(self._file, fcntl.LOCK_UN)
            finally:
                self._file.close()
                self._file = None


def service_installed(paths=None) -> bool:
    """Whether a `wf terminal` service is set up on this machine."""
    from workflow.deploy import supervisor

    paths = paths or supervisor.default_paths()
    return paths.program_file(supervisor.TERMINAL_PROGRAM).exists()


def wanted(config: dict) -> bool:
    """Whether the runner is to serve terminals: unless agent.terminal is false."""
    return (config.get("agent") or {}).get("terminal", True) is not False


class Terminals:
    """The runner's terminals: a thread that serves them while it may.

    `serve` is terminal_serve.serve with everything but `stop_when` and
    `on_event` already given. `stop_when` is the runner's own (an update of
    wf): the sessions are drained as `wf terminal serve` drains them.
    """

    def __init__(self, serve: Callable, stop_when: Optional[Callable[[], bool]] = None,
                 on_event: Callable = lambda *a: None,
                 installed: Callable[[], bool] = service_installed,
                 lock: Optional[Held] = None, poll: float = LOCK_POLL_SECONDS):
        self.serve = serve
        self.stop_when = stop_when or (lambda: False)
        self.on_event = on_event
        self.installed = installed
        self.lock = lock or Held()
        self.poll = poll
        self.stopped = threading.Event()
        self.thread: Optional[threading.Thread] = None

    def start(self) -> None:
        self.thread = threading.Thread(target=self._run, name="wf-agent-terminals", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        """No more terminals from here: the sessions end as for an update."""
        self.stopped.set()

    def join(self, timeout: Optional[float] = None) -> None:
        if self.thread:
            self.thread.join(timeout)

    def _over(self) -> bool:
        return self.stopped.is_set() or self.stop_when()

    def _run(self) -> None:
        said = None
        while not self._over():
            # A service of its own has the terminals; so does whoever holds the lock.
            why = "service" if self.installed() else None if self.lock.take() else "held"
            if why:
                if why != said:
                    self.on_event("yielding", why)
                    said = why
                self.stopped.wait(self.poll)
                continue
            said = None
            try:
                asyncio.run(self.serve(
                    stop_when=lambda: self._over() or self.installed(),
                    on_event=self.on_event))
            except Exception as e:  # the runner's jobs go on whatever happens here
                self.on_event("failed", str(e))
                self.stopped.wait(self.poll)
            finally:
                self.lock.release()


def for_runner(client, device_key: str, config: dict,
               stop_when: Optional[Callable[[], bool]] = None,
               on_event: Callable = lambda *a: None) -> Optional[Terminals]:
    """The terminals `wf agent serve` serves for `device_key`, not yet
    started; None where it is to serve none (agent.terminal: false, or no
    token to connect with)."""
    from workflow.deploy import terminal_direct
    from workflow.deploy.terminal_serve import NotesGraphMcp, serve

    if not wanted(config) or not client.token:
        return None
    settings = config.get("terminal") or {}
    direct = settings.get("direct", True) is not False

    def serving(stop_when, on_event):
        return serve(client.url, client.token, client.workspace, device_key,
                     cwd=settings.get("cwd") or os.getcwd(), overrides=settings.get("harnesses") or {},
                     allow_shell=bool(settings.get("allow_shell")),
                     mcp=NotesGraphMcp(client.url, client.workspace, client.token),
                     stop_when=stop_when, on_event=on_event, direct=direct,
                     ice_servers=settings.get("ice_servers"),
                     local_socket=terminal_direct.LOCAL_SOCKET if direct else None)

    return Terminals(serving, stop_when, on_event)

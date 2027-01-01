"""A terminal service that goes on as new code without ending its sessions.

`wf terminal serve` holds one end of each session's pty: when it exits, every
session is hung up. For an update of wf it need not exit. It replaces itself
with the new code in the same process (exec), which keeps its pid, so the
sessions are still its children, and keeps the files it asks to keep: the
ptys, and the lock on serving this machine's terminals. What else it knows of
the sessions goes along in a file with no name, readable by this user only,
that only the process itself has open.

Used by cli_terminal; what is handed over is made and taken back by
terminal_serve.Device (`hand_over`, `take_back`).
"""

import json
import os
import subprocess
import sys
import tempfile
from typing import Optional

# What is handed over, as both ends write and read it. Raise it when that
# changes: code that says another number is not handed any session.
FORMAT = 1
# The number of the open file that holds it, for the process's next self.
ENV = "WF_TERMINAL_HANDOVER"
CHECK_SECONDS = 60


def command() -> list:
    """This process's own command line, on this interpreter."""
    return [sys.executable, *sys.orig_argv[1:]]


def ready() -> bool:
    """Whether the code there is now loads, and takes what this hands over.
    Asked first: once this process is replaced there is no way back."""
    check = ("import workflow.cli, workflow.deploy.terminal_serve\n"
             "from workflow.deploy.terminal_handover import FORMAT\n"
             "print('handover', FORMAT)")
    try:
        done = subprocess.run([sys.executable, "-c", check], capture_output=True, text=True,
                              timeout=CHECK_SECONDS, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0 and f"handover {FORMAT}" in done.stdout.splitlines()


def restart(state: dict, lock_fd: Optional[int] = None) -> None:
    """Become the new code, with the sessions in `state`. Does not return."""
    keep = [s["fd"] for s in state["sessions"]]
    if lock_fd is not None:
        keep.append(lock_fd)
    file = tempfile.TemporaryFile("w+")
    json.dump({"format": FORMAT, "pid": os.getpid(), "lock": lock_fd, **state}, file)
    file.flush()
    file.seek(0)
    for fd in [*keep, file.fileno()]:
        os.set_inheritable(fd, True)
    sys.stdout.flush()
    sys.stderr.flush()
    argv = command()
    os.execve(argv[0], argv, {**os.environ, ENV: str(file.fileno())})


def taken() -> Optional[dict]:
    """What this process was handed by what it was before; None when it was
    started afresh. To be asked once, before anything is started from here:
    the ptys are not for other programs to inherit."""
    number = os.environ.pop(ENV, None)
    if not number:
        return None
    try:
        with os.fdopen(int(number), "r") as file:
            state = json.load(file)
    except (OSError, ValueError):
        return None
    # (Another process's: the variable came along to a program started from a session.)
    if not isinstance(state, dict) or state.get("pid") != os.getpid() \
            or state.get("format") != FORMAT:
        return None
    for fd in [s["fd"] for s in state["sessions"]] + [state.get("lock")]:
        if fd is not None:
            os.set_inheritable(fd, False)
    return state

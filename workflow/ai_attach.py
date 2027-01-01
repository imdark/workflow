"""Run a `wf ai` session's harness so that it can also be seen from elsewhere
on this machine.

`wf ai` used to run the harness under `script`, for the transcript alone.
This does what `script` did (a pseudo-terminal between this terminal and the
harness, everything shown written to a file) and also listens at a socket
of the session's own, where a viewer (the text editor's Agents list) gets
the same output and may type. Nothing leaves the machine: the socket is a
file only its owner can open.

    python -m workflow.ai_attach --transcript FILE --socket PATH -- command...

A viewer speaks the terminal service's local protocol (see
deploy/terminal_direct.py): frames of a 4-byte big-endian length and UTF-8
text. It sends `a<id>` then `s<since>`, and from then `i<keys>`; it gets
`o<offset>\\n<output>` and, once caught up, `r`. Offsets count UTF-16 units.
One thing more than the service has: `z<cols> <rows>` says how big the
viewer's screen is. The harness is told the size of the screen last used,
as tmux does by default: this terminal's, when it was typed in or resized
last, else the viewer's that last typed or said its size (as one does when
it is brought in front). What it draws then fits the screen being looked
at, and not, with a row or more to spare at the bottom, the smallest of
them all. Until one has been used, it is told the smallest.

It must never get in the session's way: a socket that cannot be made is a
session without one, and a viewer that stops reading is dropped.
"""
from __future__ import annotations

import codecs
import errno
import fcntl
import os
import select
import signal
import socket
import struct
import sys
import termios
import tty
from pathlib import Path
from typing import Optional

from workflow.deploy.terminal_direct import MAX_INPUT, Ring, frame, units

# Where the sessions' sockets are: one file each, named by the session's id.
SOCKET_DIR = Path.home() / ".wf" / "ai-sessions"
MAX_VIEWERS = 8
MAX_FRAME = 1024 * 1024
# A viewer that takes this long to accept output is not reading.
SEND_SECONDS = 2.0
# Who `Shared.latest` is when the screen used last is this terminal's own.
OWN = "own"
# What a session is told when neither this terminal nor a viewer has a size.
DEFAULT_SIZE = (80, 24)


def socket_path(session_id: str) -> Path:
    return SOCKET_DIR / f"{session_id}.sock"


def _write_all(fd: int, data: bytes) -> bool:
    """Write all of `data`; False when the other end is gone."""
    view = memoryview(data)
    while view:
        try:
            view = view[os.write(fd, view):]
        except InterruptedError:
            continue
        except BlockingIOError:
            select.select([], [fd], [], 1.0)
        except OSError:
            return False
    return True


def _tty_size(fd: int) -> Optional[tuple]:
    try:
        rows, cols, _, _ = struct.unpack("HHHH", fcntl.ioctl(fd, termios.TIOCGWINSZ, b"\0" * 8))
    except OSError:
        return None
    return (cols, rows) if cols and rows else None


class Viewer:
    def __init__(self, conn: socket.socket):
        self.conn = conn
        self.inbox = bytearray()
        # Caught up: output goes to it, and its keys are taken.
        self.live = False
        self.size: Optional[tuple] = None

    def send(self, message: str) -> bool:
        try:
            self.conn.sendall(frame(message))
        except OSError:
            return False
        return True

    def messages(self):
        """The whole messages received so far; None once it sent nonsense."""
        out = []
        while len(self.inbox) >= 4:
            size, = struct.unpack(">I", self.inbox[:4])
            if size > MAX_FRAME:
                return None
            if len(self.inbox) < 4 + size:
                break
            try:
                out.append(bytes(self.inbox[4:4 + size]).decode("utf-8"))
            except UnicodeDecodeError:
                return None
            del self.inbox[:4 + size]
        return out


class Shared:
    """The harness's terminal, shared between this one and the viewers."""

    def __init__(self, master: int, transcript, listener: Optional[socket.socket],
                 own_tty: Optional[int]):
        self.master = master
        self.transcript = transcript
        self.listener = listener
        self.own_tty = own_tty
        self.viewers: list = []
        self.ring = Ring()
        self.offset = 0
        self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
        self.size: Optional[tuple] = None
        # The screen used last: a viewer, OWN (this terminal), or None for nobody yet.
        self.latest = None

    # --- size -----------------------------------------------------------------

    def used(self, who) -> None:
        """`who` (a viewer, or OWN) was typed in or resized: the harness is
        to fit its screen from now on."""
        if self.latest is not who:
            self.latest = who
            self.fit()

    def fit(self, nudge: bool = False) -> None:
        """Tell the harness the size of the screen used last (or, until one
        has been, the smallest among those looking). With `nudge`, tell it
        even when that has not changed, so that it draws its screen again
        for someone who has just started looking."""
        own = _tty_size(self.own_tty) if self.own_tty is not None else None
        if self.latest is OWN:
            size = own
        elif self.latest is not None and self.latest.live:
            size = self.latest.size
        else:
            size = None
        if size is None:
            sizes = [v.size for v in self.viewers if v.live and v.size]
            if own:
                sizes.append(own)
            size = (min(s[0] for s in sizes), min(s[1] for s in sizes)) if sizes else DEFAULT_SIZE
        if size == self.size and not nudge:
            return
        if size == self.size and size[1] > 1:
            # The same size is no news to a program: one row fewer, then back.
            self._set((size[0], size[1] - 1))
        self._set(size)
        self.size = size

    def _set(self, size: tuple) -> None:
        try:
            fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", size[1], size[0], 0, 0))
        except OSError:
            pass

    # --- output ---------------------------------------------------------------

    def output(self, data: bytes) -> None:
        if self.transcript:
            try:
                self.transcript.write(data)
                self.transcript.flush()
            except OSError:
                self.transcript = None
        text = self.decoder.decode(data)
        if not text:
            return
        self.ring.add(self.offset, text)
        message = f"o{self.offset}\n{text}"
        self.offset += units(text)
        for viewer in [v for v in self.viewers if v.live]:
            if not viewer.send(message):
                self.drop(viewer)

    # --- viewers --------------------------------------------------------------

    def accept(self) -> None:
        try:
            conn, _ = self.listener.accept()
        except OSError:
            return
        if len(self.viewers) >= MAX_VIEWERS:
            conn.close()
            return
        conn.settimeout(SEND_SECONDS)
        self.viewers.append(Viewer(conn))

    def drop(self, viewer: Viewer) -> None:
        if viewer in self.viewers:
            self.viewers.remove(viewer)
            if self.latest is viewer:
                self.latest = None
            try:
                viewer.conn.close()
            except OSError:
                pass
            self.fit()

    def heard(self, viewer: Viewer) -> None:
        try:
            data = viewer.conn.recv(65536)
        except (BlockingIOError, InterruptedError, socket.timeout):
            return
        except OSError:
            data = b""
        if not data:
            return self.drop(viewer)
        viewer.inbox += data
        messages = viewer.messages()
        if messages is None:
            return self.drop(viewer)
        for message in messages:
            if viewer not in self.viewers:
                return
            self.said(viewer, message)

    def said(self, viewer: Viewer, message: str) -> None:
        kind, rest = message[:1], message[1:]
        if kind == "s":
            try:
                since = max(0, int(rest))
            except ValueError:
                return
            for offset, text in self.ring.since(since):
                if not viewer.send(f"o{offset}\n{text}"):
                    return self.drop(viewer)
            if not viewer.send("r"):
                return self.drop(viewer)
            if not viewer.live:
                viewer.live = True
                # It has only the end of what was shown: have the screen drawn again.
                self.fit(nudge=True)
        elif kind == "z":
            try:
                cols, rows = (int(n) for n in rest.split())
            except ValueError:
                return
            if 2 <= cols <= 1000 and 1 <= rows <= 1000:
                viewer.size = (cols, rows)
                self.latest = viewer
                self.fit()
        elif kind == "i" and viewer.live and len(rest) <= MAX_INPUT:
            if viewer.size:
                self.used(viewer)
            _write_all(self.master, rest.encode("utf-8"))
        # (`a<id>`, the greeting, names the one session this socket has.)

    def close(self) -> None:
        for viewer in list(self.viewers):
            try:
                viewer.conn.close()
            except OSError:
                pass
        self.viewers.clear()


def listen(path: Optional[Path]) -> Optional[socket.socket]:
    """A socket at `path` only its owner can open; None when there cannot be one."""
    if path is None:
        return None
    try:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        mask = os.umask(0o177)
        try:
            listener.bind(str(path))
        finally:
            os.umask(mask)
        listener.listen(MAX_VIEWERS)
        listener.setblocking(False)
        return listener
    except OSError:
        return None


def run(command: list, transcript_path: Optional[Path], path: Optional[Path]) -> int:
    """Run `command` on a pseudo-terminal joined to this terminal; returns
    its exit status."""
    import pty

    stdin, stdout = sys.stdin.fileno(), sys.stdout.fileno()
    own_tty = stdin if os.isatty(stdin) else None
    pid, master = pty.fork()
    if pid == 0:
        try:
            os.execvp(command[0], command)
        finally:
            os._exit(127)

    transcript = None
    if transcript_path is not None:
        try:
            transcript = open(transcript_path, "ab")
        except OSError:
            transcript = None
    listener = listen(path)
    shared = Shared(master, transcript, listener, own_tty)
    shared.fit()

    # A change of this terminal's size is heard as a byte on a pipe. The signal
    # itself writes it: a handler in Python does not run while `select` waits,
    # so a change just before that would go unheard until something else came.
    wake_r, wake_w = os.pipe()
    os.set_blocking(wake_w, False)
    old_wakeup = signal.set_wakeup_fd(wake_w, warn_on_full_buffer=False)
    old_winch = signal.signal(signal.SIGWINCH, lambda *_: None)
    shared.fit()  # (it may have changed before anything listened)
    saved = None
    if own_tty is not None:
        try:
            saved = termios.tcgetattr(own_tty)
            tty.setraw(own_tty)
        except termios.error:
            saved = None
    watch_stdin = True
    try:
        while True:
            reads = [master, wake_r] + [v.conn for v in shared.viewers]
            if listener is not None:
                reads.append(listener)
            if watch_stdin:
                reads.append(stdin)
            try:
                ready, _, _ = select.select(reads, [], [])
            except InterruptedError:
                continue
            if master in ready:
                try:
                    data = os.read(master, 65536)
                except OSError as e:
                    if e.errno == errno.EINTR:
                        continue
                    data = b""  # EIO: the harness has gone
                if not data:
                    break
                _write_all(stdout, data)
                shared.output(data)
            if wake_r in ready:
                # (Each byte is a signal's number, whichever signal it was.)
                if signal.SIGWINCH in os.read(wake_r, 64):
                    # This terminal was resized: it is the one being looked at.
                    shared.latest = OWN
                    shared.fit()
            if stdin in ready and watch_stdin:
                try:
                    typed = os.read(stdin, 65536)
                except OSError:
                    typed = b""
                if typed:
                    if own_tty is not None:
                        shared.used(OWN)
                    _write_all(master, typed)
                else:
                    watch_stdin = False
            if listener is not None and listener in ready:
                shared.accept()
            for viewer in [v for v in shared.viewers if v.conn in ready]:
                shared.heard(viewer)
    finally:
        if saved is not None:
            try:
                termios.tcsetattr(own_tty, termios.TCSADRAIN, saved)
            except termios.error:
                pass
        signal.signal(signal.SIGWINCH, old_winch)
        signal.set_wakeup_fd(old_wakeup)
        shared.close()
        if listener is not None:
            listener.close()
            try:
                path.unlink()
            except OSError:
                pass
        if transcript is not None:
            transcript.close()
        for fd in (master, wake_r, wake_w):
            try:
                os.close(fd)
            except OSError:
                pass
    try:
        _, status = os.waitpid(pid, 0)
    except ChildProcessError:
        return 0
    return os.waitstatus_to_exitcode(status) if hasattr(os, "waitstatus_to_exitcode") else status >> 8


def main(argv: Optional[list] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="python -m workflow.ai_attach")
    parser.add_argument("--transcript", type=Path)
    parser.add_argument("--socket", type=Path)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("a command to run is needed")
    return run(command, args.transcript, args.socket)


if __name__ == "__main__":
    sys.exit(main())

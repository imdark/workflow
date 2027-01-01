"""A `wf ai` session's terminal, shared with viewers on this machine."""
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from workflow.ai_attach import socket_path
from workflow.ai_providers.claude import claude_command
from workflow.deploy.terminal_direct import frame


@pytest.fixture
def short_dir():
    # A socket's path may be no longer than about a hundred bytes.
    path = Path(tempfile.mkdtemp(prefix="wfa", dir="/tmp"))
    yield path
    shutil.rmtree(path, ignore_errors=True)


def start(short_dir, script):
    sock, transcript = short_dir / "s.sock", short_dir / "t.txt"
    proc = subprocess.Popen(
        [sys.executable, "-m", "workflow.ai_attach", "--transcript", str(transcript),
         "--socket", str(sock), "--", "bash", "-c", script],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        cwd=Path(__file__).resolve().parents[1])
    deadline = time.time() + 10
    while not sock.exists():
        assert time.time() < deadline and proc.poll() is None, proc.stderr.read()
        time.sleep(0.02)
    return proc, sock, transcript


class Client:
    def __init__(self, path):
        self.conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.conn.settimeout(10)
        self.conn.connect(str(path))
        self.seen = ""

    def send(self, message):
        self.conn.sendall(frame(message))

    def exactly(self, n):
        data = b""
        while len(data) < n:
            more = self.conn.recv(n - len(data))
            if not more:
                raise EOFError
            data += more
        return data

    def read(self):
        size, = struct.unpack(">I", self.exactly(4))
        return self.exactly(size).decode()

    def until(self, text):
        """Read until the output so far holds `text`; the control messages met on the way."""
        others = []
        while text not in self.seen:
            message = self.read()
            if message.startswith("o"):
                self.seen += message.split("\n", 1)[1]
            else:
                others.append(message)
        return others


def test_a_viewer_catches_up_types_and_sees_what_follows(short_dir):
    proc, sock, transcript = start(short_dir, 'echo "first line"; read word; echo "got $word"; read again')
    try:
        viewer = Client(sock)
        viewer.send("asession")
        viewer.send("s0")
        # What was shown before it came, then the word that it is caught up.
        viewer.until("first line")
        assert viewer.read() == "r" or "r" in [viewer.read()]
        viewer.send("ihello\n")
        viewer.until("got hello")
        # The terminal it shares saw the same, and so did the transcript.
        assert b"got hello" in transcript.read_bytes()
        # A second viewer is brought up to date from the start.
        other = Client(sock)
        other.send("asession")
        other.send("s0")
        other.until("got hello")
        # One that has part of it already asks from there on.
        late = Client(sock)
        late.send("asession")
        late.send("s5")
        first = late.read()
        assert first.startswith("o0\n"), first  # a piece may start before what was asked for
    finally:
        proc.stdin.close()
        proc.kill()
        proc.wait()


def test_keys_are_not_taken_before_the_viewer_is_caught_up(short_dir):
    proc, sock, _ = start(short_dir, 'read word; echo "got $word"; read again')
    try:
        viewer = Client(sock)
        viewer.send("asession")
        viewer.send("itoo-early\n")
        viewer.send("s0")
        assert viewer.read() == "r"
        viewer.send("iin-time\n")
        viewer.until("got in-time")
        assert "got too-early" not in viewer.seen
    finally:
        proc.kill()
        proc.wait()


def test_the_harness_is_told_the_size_of_the_screen_used_last(short_dir):
    proc, sock, _ = start(short_dir, 'trap "stty size" WINCH; stty size; while :; do sleep 0.05; done')
    try:
        viewer = Client(sock)
        viewer.send("asession")
        viewer.send("s0")
        viewer.until("24 80")  # nobody's terminal: the default
        viewer.send("z100 30")
        viewer.until("30 100")
        # Another viewer, brought in front: it says its size, and the harness fits it.
        other = Client(sock)
        other.send("asession")
        other.send("s0")
        other.send("z60 40")
        viewer.until("40 60")
        # The first is typed in: the harness fits it again (and the keys go through).
        viewer.seen = ""
        viewer.send("ix")
        viewer.until("30 100")
        # The one used last leaves: the smallest of those still looking.
        viewer.send("z90 50")
        viewer.until("50 90")
        viewer.conn.close()
        other.seen = ""
        other.until("40 60")
    finally:
        proc.kill()
        proc.wait()


def test_the_socket_is_the_owners_alone_and_goes_with_the_session(short_dir):
    proc, sock, _ = start(short_dir, "read word")
    assert sock.stat().st_mode & 0o077 == 0
    proc.stdin.write(b"done\n")
    proc.stdin.close()
    assert proc.wait(timeout=10) == 0
    assert not sock.exists()


def test_the_exit_status_is_the_commands(short_dir):
    proc, _, _ = start(short_dir, "sleep 0.3; exit 7")
    assert proc.wait(timeout=10) == 7


def test_the_command_line_shares_the_terminal_only_when_given_a_socket():
    plain = claude_command(Path("/t/x.txt"), None, ["-r"])
    assert "-m workflow.ai_attach --transcript /t/x.txt -- bash -c" in plain and "--socket" not in plain
    shared = claude_command(Path("/t/x y.txt"), None, ["-r"], attach_socket=socket_path("abc123"))
    assert "-m workflow.ai_attach" in shared and "--transcript '/t/x y.txt'" in shared
    assert f"--socket {socket_path('abc123')}" in shared and shared.endswith("-- bash -c 'claude -r'")
    assert len(str(socket_path("0" * 32))) < 100


def test_in_a_real_terminal_it_passes_keys_and_size_through_and_leaves_the_terminal_as_it_was(short_dir):
    import fcntl
    import pty
    import select
    import termios

    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 33, 111, 0, 0))
    before = termios.tcgetattr(slave)
    sock = short_dir / "s.sock"
    proc = subprocess.Popen(
        [sys.executable, "-m", "workflow.ai_attach", "--socket", str(sock), "--",
         "bash", "-c", 'stty size; read word; echo "got $word"'],
        stdin=slave, stdout=slave, stderr=subprocess.PIPE, start_new_session=True,
        cwd=Path(__file__).resolve().parents[1])
    seen = b""

    def until(text):
        nonlocal seen
        deadline = time.time() + 10
        while text not in seen:
            assert time.time() < deadline, seen
            if select.select([master], [], [], 0.2)[0]:
                seen += os.read(master, 4096)

    try:
        until(b"33 111")  # the harness has this terminal's size
        os.write(master, b"typed\r")
        until(b"got typed")
        assert proc.wait(timeout=10) == 0
        cooked = termios.ICANON | termios.ECHO | termios.ISIG
        assert termios.tcgetattr(slave)[3] & cooked == before[3] & cooked == cooked  # not left raw
    finally:
        proc.kill()
        proc.wait()
        os.close(master)
        os.close(slave)


def test_without_a_socket_a_later_change_of_size_still_reaches_the_harness(short_dir):
    """As in a shell session NotesGraph started, whose pane is resized while `wf ai` runs in it."""
    import fcntl
    import pty
    import select
    import shlex
    import termios

    def size(fd, rows, cols):
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    fake = short_dir / "claude"
    fake.write_text("#!/bin/bash\ntrap 'stty size' WINCH\nstty size\nwhile :; do sleep 0.1; done\n")
    fake.chmod(0o755)
    command = shlex.split(claude_command(short_dir / "t.txt"))
    env = {**os.environ, "PATH": f"{short_dir}:{os.environ['PATH']}",
           "PYTHONPATH": str(Path(__file__).resolve().parents[1])}
    pid, master = pty.fork()
    if pid == 0:
        os.execvpe(command[0], command, env)
    seen = b""

    def until(text):
        nonlocal seen
        deadline = time.time() + 10
        while text not in seen:
            assert time.time() < deadline, seen
            if select.select([master], [], [], 0.2)[0]:
                seen += os.read(master, 4096)

    try:
        size(master, 43, 161)
        until(b"43 161")
        size(master, 41, 112)
        until(b"41 112")
    finally:
        os.kill(pid, 9)
        os.close(master)
        os.waitpid(pid, 0)

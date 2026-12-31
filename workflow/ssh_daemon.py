"""Shared SSH session daemon behind the `ssh` MCP server (workflow/ssh_mcp.py).

One daemon per user holds every open SSH session, so a session opened by one
Claude session can be used by any other on the machine. Each MCP server
process is a thin client that talks to it over a Unix socket.

A session is one `ssh` process running a remote shell that reads commands from
stdin. Commands run in that shell with `eval`, so `cd` and `export` carry over
to the next command, and the connection is set up once instead of per command.
After each command the shell prints a per-command marker with the exit code
and working directory on stdout and stderr; the reader splits output on it.
Commands in one session run one at a time; open more sessions to run in
parallel.

When a command has finished, a second one over the same connection looks for the
files it made or changed (workflow/ssh_files.py); the result lists them as
`files`, with `remote`, the `user@host` they are on. `fetch` brings one here.

Protocol: one JSON object per line each way, `{"op": ..., ...}` in and
`{"ok": true, ...}` or `{"ok": false, "error": ...}` out, then the connection
closes.
"""

import asyncio
import base64
import fcntl
import json
import os
import secrets
import shlex
import shutil
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Set

from workflow import ssh_files

STATE_DIR = Path.home() / ".wf" / "ssh"
SOCKET_PATH = STATE_DIR / "daemon.sock"
LOCK_PATH = STATE_DIR / "daemon.lock"
LOG_PATH = STATE_DIR / "daemon.log"
# How each `user@host` was reached, never with a password: a file there can be fetched after its session is closed.
HOSTS_PATH = STATE_DIR / "hosts.json"

# The remote login shell runs this, so it is written for any POSIX-ish shell.
REMOTE_SHELL = "command -v bash >/dev/null 2>&1 && exec bash -l; exec sh -l"

CONNECT_TIMEOUT = 30
# Sessions are kept until closed: a dead connection is reopened (in the background by reap, and on the next
# command), so a network blip or a sleep of the laptop does not lose the session. None: never close an idle one.
IDLE_TIMEOUT: Optional[float] = None
RECONNECT_EVERY = 60
MAX_OUTPUT = 30000


class SessionError(Exception):
    pass


class Job:
    """One command's output, filled in by the session's readers."""

    def __init__(self, command: str, token: str):
        self.command = command
        self.token = token
        self.started = time.time()
        self.buf = {"stdout": bytearray(), "stderr": bytearray()}
        self.sent = {"stdout": 0, "stderr": 0}
        self.marker = {"stdout": None, "stderr": None}
        self.found = {"stdout": None, "stderr": None}
        self.done = asyncio.Event()
        # The files the command made or changed, once they have been looked for.
        self.files: Optional[dict] = None

    def feed(self, stream: str, data: bytes):
        if self.marker[stream] is not None:
            return
        buf = self.buf[stream]
        needle = b"\n" + self.token.encode()
        start = self.found[stream]
        if start is None:
            start = max(0, len(buf) - len(needle))
        buf.extend(data)
        idx = buf.find(needle, start)
        if idx < 0:
            return
        self.found[stream] = idx
        end = buf.find(b"\n", idx + len(needle))
        if end < 0:
            return
        self.marker[stream] = buf[idx + len(needle):end].decode(errors="replace").strip()
        del buf[idx:]
        if all(m is not None for m in self.marker.values()):
            self.done.set()

    def visible(self, stream: str) -> int:
        """Bytes safe to hand out: the marker may be arriving at the end."""
        buf = self.buf[stream]
        if self.marker[stream] is not None:
            return len(buf)
        if self.found[stream] is not None:
            return self.found[stream]
        # Hold back only a tail that could be the start of the marker.
        needle = b"\n" + self.token.encode()
        for k in range(min(len(needle), len(buf)), 0, -1):
            if buf.endswith(needle[:k]):
                return max(self.sent[stream], len(buf) - k)
        return len(buf)

    def take(self, max_output: int) -> dict:
        out = {}
        for stream in ("stdout", "stderr"):
            upto = self.visible(stream)
            chunk = bytes(self.buf[stream][self.sent[stream]:upto])
            self.sent[stream] = upto
            text = chunk.decode(errors="replace")
            if len(text) > max_output:
                dropped = len(text) - max_output
                text = f"[... {dropped} characters cut, showing the end ...]\n" + text[-max_output:]
            out[stream] = text
        if self.done.is_set() and self.marker["stdout"] is None:
            out.update(running=False, exit_code=None, cwd=None)
        elif self.done.is_set():
            rc, _, cwd = self.marker["stdout"].partition(" ")
            out.update(running=False, exit_code=int(rc) if rc.lstrip("-").isdigit() else None, cwd=cwd)
        else:
            out.update(running=True, exit_code=None, elapsed=round(time.time() - self.started, 1))
        return out


class Session:
    def __init__(self, session_id: str, host: str, argv: List[str], label: Optional[str],
                 env: Optional[Dict[str, str]] = None):
        self.id = session_id
        self.host = host
        self.argv = argv
        # Extra environment for ssh (SSHPASS); kept out of argv so `ps` never shows it.
        self.env = {**os.environ, **env} if env else None
        self.label = label
        self.created = time.time()
        self.last_used = self.created
        self.proc: Optional[asyncio.subprocess.Process] = None
        self.job: Optional[Job] = None
        self.remote_pid: Optional[str] = None
        self.cwd: Optional[str] = None
        self.closed_reason: Optional[str] = None
        self.lock = asyncio.Lock()
        self.ssh_errors = bytearray()
        self.start_cwd: Optional[str] = None
        self.reconnects = 0
        self.last_reconnect_error: Optional[str] = None
        self.closed_by_user = False
        # `user@host`, once a look for files has told the user.
        self.remote: Optional[str] = None
        # How the session was opened, without its password.
        self.opened: dict = {}
        # When, and where, a command was started that may still be writing files behind later ones.
        self.background: Optional[tuple] = None
        # Folders that take long to go through; and path -> (mtime, size) of the files already told of.
        self.shallow: Set[str] = set()
        self.told: Dict[str, tuple] = {}

    @property
    def alive(self) -> bool:
        return self.proc is not None and self.proc.returncode is None

    def describe(self) -> dict:
        return {
            "session_id": self.id,
            "host": self.host,
            "label": self.label,
            "alive": self.alive,
            "busy": bool(self.job and not self.job.done.is_set()),
            "running_command": self.job.command if self.job and not self.job.done.is_set() else None,
            "cwd": self.cwd,
            "created": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.created)),
            "idle_seconds": int(time.time() - self.last_used),
            "closed_reason": None if self.alive else self.closed_reason,
            "reconnects": self.reconnects,
            "last_reconnect_error": None if self.alive else self.last_reconnect_error,
        }

    async def beside(self, command: str, seconds: float) -> bytes:
        """What `command` prints, run beside the session's shell over the same multiplexed connection."""
        proc = await asyncio.create_subprocess_exec(
            *self.argv[:-1], command,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env=self.env,
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), seconds)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()
        return out

    async def look(self, job: Job, before: Optional[str]) -> dict:
        """The files `job` made or changed, looked for in the folders it had to do with. Never fails: a machine that
        cannot be looked at gives none."""
        if ssh_files.starts_background(job.command) and self.background is None:
            self.background = (job.started, before)
        if self.background is None and ssh_files.only_reads(job.command):
            return {}
        since, behind = self.background or (job.started, None)
        folders = [f for f in dict.fromkeys([before, self.cwd, behind]) if f] or ["/"]
        named = ssh_files.named_paths(job.command)
        token = "__WF_LOOK_" + secrets.token_hex(8) + "__"
        began = time.time()
        script = ssh_files.look_script(token, int((began - since) // 60) + 2, folders, named, self.shallow)
        try:
            out = await self.beside(script, ssh_files.LOOK_SECONDS)
        except (asyncio.TimeoutError, OSError):
            self.shallow.update(folders + named)
            return {}
        ended = time.time()
        if ended - began > ssh_files.SLOW_SECONDS:
            self.shallow.update(folders + named)
        user, files = ssh_files.parse_look(token, out.decode(errors="replace"), ended - since, folders[0])
        if user:
            self.remote = f"{user}@{self.host.rpartition('@')[2]}"
            remember_host(self.remote, self.opened)
        files = [f for f in files if self.told.get(f[0]) != (f[3], f[2])]
        self.told.update({f[0]: (f[3], f[2]) for f in files})
        if not files or not self.remote:
            return {}
        found = {"remote": self.remote, "files": ssh_files.lines_of(files)}
        if len(files) > ssh_files.MAX_FILES:
            found["files_not_listed"] = len(files) - ssh_files.MAX_FILES
        return found

    async def fetch(self, path: str, most: int) -> dict:
        """The file at `path` there: its size and its bytes, at most `most` of them."""
        token = "__WF_FETCH_" + secrets.token_hex(8) + "__"
        try:
            out = await self.beside(ssh_files.fetch_script(token, path, most), ssh_files.FETCH_SECONDS)
        except asyncio.TimeoutError:
            raise SessionError(f"{self.host} did not send it within {ssh_files.FETCH_SECONDS} s")
        said, data = ssh_files.parse_fetch(token, out)
        if not said.isdigit():
            why = {"folder": "it is a folder", "missing": "it is no longer there", "special": "it is not a plain file",
                   "unreadable": "it may not be read there"}.get(said, f"{self.host} cannot be reached")
            raise SessionError(why)
        if len(data) < min(int(said), most):
            raise SessionError("the connection ended before all of it came")
        return {"path": path, "size": int(said), "data": base64.b64encode(data).decode("ascii")}

    async def start(self, cwd: Optional[str]):
        if self.start_cwd is None:
            self.start_cwd = cwd
        self.ssh_errors = bytearray()
        self.job = None
        self.closed_reason = None
        self.proc = await asyncio.create_subprocess_exec(
            *self.argv,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=True,
            env=self.env,
        )
        asyncio.ensure_future(self._read("stdout", self.proc.stdout, self.proc))
        asyncio.ensure_future(self._read("stderr", self.proc.stderr, self.proc))
        setup = "echo $$" + (f"; cd {shlex.quote(cwd)}" if cwd else "")
        try:
            result = await asyncio.wait_for(self._run(setup), CONNECT_TIMEOUT)
        except asyncio.TimeoutError:
            await self.close("connect timed out")
            raise SessionError(f"ssh to {self.host} did not answer within {CONNECT_TIMEOUT}s")
        if result.get("exit_code") is None:
            await self.close("connect failed")
            detail = self.ssh_errors.decode(errors="replace").strip() or result.get("stderr", "")
            raise SessionError(f"ssh to {self.host} failed: {detail or 'connection closed'}")
        if result["exit_code"] != 0:
            await self.close("cd failed")
            raise SessionError(f"cd {cwd} failed: {result['stderr'].strip()}")
        # Login scripts may print first; the pid is the last line.
        lines = result["stdout"].strip().splitlines()
        self.remote_pid = lines[-1].strip() if lines and lines[-1].strip().isdigit() else None

    async def _read(self, stream: str, reader: asyncio.StreamReader, proc):
        while True:
            data = await reader.read(65536)
            if not data:
                break
            if proc is not self.proc:                                  # an older connection's late output
                continue
            if self.job is not None:
                self.job.feed(stream, data)
            elif stream == "stderr":
                # Before the first command: ssh's own errors (auth, host key).
                self.ssh_errors.extend(data[-4096:])
        await proc.wait()
        if proc is not self.proc:                                      # replaced by a reconnect meanwhile
            return
        if not self.closed_reason:
            self.closed_reason = f"ssh exited with code {proc.returncode}"
        if self.job is not None and not self.job.done.is_set():
            self.job.done.set()

    async def reconnect(self) -> None:
        """Open the connection again with the same ssh command, in the last known directory. Shell variables
        and the like are lost; the working directory is kept."""
        old = self.proc
        if old is not None and old.returncode is None:
            old.kill()
            await old.wait()
        try:
            await self.start(self.cwd or self.start_cwd)
        except SessionError as e:
            self.last_reconnect_error = str(e)
            raise
        self.reconnects += 1
        self.last_reconnect_error = None

    async def _run(self, command: str) -> dict:
        """Send a command and wait for it to finish (the caller bounds the wait)."""
        job = self._send(command)
        await job.done.wait()
        return job.take(MAX_OUTPUT)

    def _send(self, command: str) -> Job:
        if not self.alive:
            raise SessionError(f"session {self.id} is closed ({self.closed_reason})")
        token = "__WF_SSH_" + secrets.token_hex(8) + "__"
        self.job = Job(command, token)
        line = (
            f"eval {shlex.quote(command)} </dev/null; __wf_rc=$?; "
            f"printf '\\n%s %d %s\\n' {token} \"$__wf_rc\" \"$PWD\"; "
            f"printf '\\n%s %d\\n' {token} \"$__wf_rc\" >&2\n"
        )
        self.proc.stdin.write(line.encode())
        self.last_used = time.time()
        return self.job

    async def _wait(self, timeout: float, max_output: int) -> dict:
        try:
            await asyncio.wait_for(asyncio.shield(self.job.done.wait()), timeout)
        except asyncio.TimeoutError:
            pass
        self.last_used = time.time()
        job = self.job
        result = job.take(max_output)
        if result["running"] is False and result.get("cwd"):
            before, self.cwd = self.cwd, result["cwd"]
            if job.files is None:
                job.files = {}
                job.files = await self.look(job, before or self.cwd)
            result.update(job.files)
        if job.done.is_set() and result.get("exit_code") is None:
            result["error"] = f"session closed: {self.closed_reason}"
        result["session_id"] = self.id
        return result

    async def exec(self, command: str, timeout: float, max_output: int) -> dict:
        reconnected = None
        if not self.alive and not self.closed_by_user:
            was = self.closed_reason
            async with self.lock:
                if not self.alive:
                    await self.reconnect()
            reconnected = f"the connection had dropped ({was}); reconnected in {self.cwd or self.start_cwd or '~'}: shell variables are reset"
        if self.job and not self.job.done.is_set():
            raise SessionError(
                f"session {self.id} is still running {self.job.command!r}; "
                "call ssh_read to follow it, ssh_interrupt to stop it, or open another session")
        async with self.lock:
            self._send(command)
            await self.proc.stdin.drain()
            result = await self._wait(timeout, max_output)
        if reconnected:
            result["reconnected"] = reconnected
        return result

    async def read(self, timeout: float, max_output: int) -> dict:
        if self.job is None:
            raise SessionError(f"session {self.id} has not run a command yet")
        return await self._wait(timeout, max_output)

    async def interrupt(self) -> dict:
        if not (self.job and not self.job.done.is_set()):
            return {"interrupted": False, "detail": "nothing is running"}
        if not self.remote_pid:
            raise SessionError("remote shell pid unknown; close the session instead")
        # The session's own shell is busy, so signal its children over the
        # same ssh multiplexed connection.
        proc = await asyncio.create_subprocess_exec(
            *self.argv[:-1], f"pkill -INT -P {self.remote_pid}",
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=self.env,
        )
        _, err = await asyncio.wait_for(proc.communicate(), CONNECT_TIMEOUT)
        return {"interrupted": proc.returncode == 0,
                "detail": err.decode(errors="replace").strip() or "sent SIGINT"}

    async def close(self, reason: str = "closed", by_user: bool = False):
        self.closed_by_user = self.closed_by_user or by_user
        self.closed_reason = self.closed_reason or reason
        if self.proc and self.proc.returncode is None:
            try:
                self.proc.stdin.write(b"exit\n")
                await asyncio.wait_for(self.proc.wait(), 3)
            except Exception:
                pass
            if self.proc.returncode is None:
                self.proc.kill()
                await self.proc.wait()


def ssh_argv(host: str, user: Optional[str], port: Optional[int], identity_file: Optional[str],
             options: Optional[List[str]], password: bool = False) -> List[str]:
    """The ssh command line. With `password`, ssh runs under `sshpass -e`, which
    reads the password from $SSHPASS, and BatchMode is off because it disables
    password prompts."""
    prefix = ["sshpass", "-e"] if password else []
    argv = prefix + [
        "ssh", "-T",
        "-o", "NumberOfPasswordPrompts=1" if password else "BatchMode=yes",
        "-o", f"ConnectTimeout={CONNECT_TIMEOUT}",
        "-o", "ServerAliveInterval=30",
        "-o", "ServerAliveCountMax=4",
        # Sessions to the same host share one TCP connection, and
        # ssh_interrupt rides on it instead of a fresh handshake.
        "-o", "ControlMaster=auto",
        "-o", f"ControlPath={STATE_DIR}/cm-%C",
        "-o", "ControlPersist=60",
    ]
    if user:
        argv += ["-l", user]
    if port:
        argv += ["-p", str(port)]
    if identity_file:
        argv += ["-i", str(Path(identity_file).expanduser())]
    for opt in options or []:
        argv += ["-o", opt]
    return argv + [host, REMOTE_SHELL]


def known_hosts() -> dict:
    try:
        known = json.loads(HOSTS_PATH.read_text())
    except (OSError, ValueError):
        return {}
    return known if isinstance(known, dict) else {}


def remember_host(remote: str, opened: dict) -> None:
    known = known_hosts()
    if not opened or known.get(remote) == opened:
        return
    known[remote] = opened
    try:
        HOSTS_PATH.parent.mkdir(parents=True, exist_ok=True)
        beside = HOSTS_PATH.with_suffix(".new")
        beside.write_text(json.dumps(known, indent=2))
        os.chmod(beside, 0o600)
        beside.replace(HOSTS_PATH)
    except OSError:
        pass


class Daemon:
    def __init__(self):
        self.sessions: Dict[str, Session] = {}

    def _get(self, session_id: str) -> Session:
        session = self.sessions.get(session_id)
        if session is None:
            raise SessionError(f"no session {session_id!r}; ssh_list shows the open ones")
        return session

    async def op_open(self, host, user=None, port=None, identity_file=None, options=None,
                      cwd=None, label=None, password=None):
        if not host:
            raise SessionError("host is required")
        if password and not shutil.which("sshpass"):
            raise SessionError("password auth needs sshpass on this machine (brew install sshpass)")
        session_id = "s-" + secrets.token_hex(4)
        argv = ssh_argv(host, user, port, identity_file, options, bool(password))
        session = Session(session_id, host, argv, label,
                          env={"SSHPASS": password} if password else None)
        session.opened = {"host": host, "user": user, "port": port, "identity_file": identity_file,
                          "options": options, "password": bool(password)}
        await session.start(cwd)
        self.sessions[session_id] = session
        return session.describe()

    async def op_exec(self, session_id, command, timeout=120, max_output=MAX_OUTPUT):
        return await self._get(session_id).exec(command, float(timeout), int(max_output))

    async def op_read(self, session_id, timeout=30, max_output=MAX_OUTPUT):
        return await self._get(session_id).read(float(timeout), int(max_output))

    async def op_fetch(self, remote, path, most=ssh_files.MAX_FETCH):
        """The file `path` of `remote` (`user@host`, as a result names it), over a session there that is open, or else
        the way the last one was opened."""
        if not isinstance(path, str) or not path.startswith("/") or "\0" in path:
            raise SessionError("a file to fetch is named by its absolute path")
        most = min(int(most), ssh_files.MAX_FETCH)
        there = [s for s in self.sessions.values() if s.remote == remote]
        for session in sorted(there, key=lambda s: not s.alive):
            return await session.fetch(path, most)
        opened = known_hosts().get(remote)
        if not opened:
            raise SessionError(f"no ssh session to {remote} is open")
        if opened.get("password"):
            raise SessionError(f"the ssh session to {remote} is closed, and it was opened with a password, which is not kept")
        argv = ssh_argv(opened["host"], opened.get("user"), opened.get("port"), opened.get("identity_file"), opened.get("options"))
        return await Session("fetch", opened["host"], argv, None).fetch(path, most)

    async def op_interrupt(self, session_id):
        return await self._get(session_id).interrupt()

    async def op_close(self, session_id):
        session = self._get(session_id)
        await session.close(by_user=True)
        del self.sessions[session_id]
        return {"closed": session_id}

    async def op_list(self):
        return {"sessions": [s.describe() for s in self.sessions.values()]}

    async def op_ping(self):
        return {"pid": os.getpid(), "sessions": len(self.sessions)}

    async def op_shutdown(self):
        for session in list(self.sessions.values()):
            await session.close("daemon stopped", by_user=True)
        self.sessions.clear()
        asyncio.get_event_loop().call_later(0.1, os._exit, 0)
        return {"stopped": True}

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        try:
            request = json.loads(await reader.readline())
            op = getattr(self, "op_" + str(request.pop("op", "")), None)
            if op is None:
                raise SessionError("unknown op")
            response = {"ok": True, **(await op(**request))}
        except SessionError as e:
            response = {"ok": False, "error": str(e)}
        except Exception as e:
            response = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        writer.write((json.dumps(response) + "\n").encode())
        try:
            await writer.drain()
        finally:
            writer.close()

    async def reap(self):
        """Keep sessions up: reopen any whose connection died (a failure is retried on the next round), and
        close ones idle past IDLE_TIMEOUT when one is set."""
        while True:
            await asyncio.sleep(RECONNECT_EVERY)
            await self.maintain()

    async def maintain(self):
        now = time.time()
        for session in list(self.sessions.values()):
            busy = session.job and not session.job.done.is_set()
            if IDLE_TIMEOUT is not None and not busy and now - session.last_used > IDLE_TIMEOUT:
                await session.close("idle timeout", by_user=True)
                self.sessions.pop(session.id, None)
            elif not session.alive and not session.closed_by_user and not session.lock.locked():
                try:
                    async with session.lock:
                        if not session.alive:
                            await session.reconnect()
                except Exception:
                    pass                                            # kept in last_reconnect_error; tried again next round

    async def serve(self):
        if SOCKET_PATH.exists():
            SOCKET_PATH.unlink()
        server = await asyncio.start_unix_server(self.handle, path=str(SOCKET_PATH))
        os.chmod(SOCKET_PATH, 0o600)
        asyncio.ensure_future(self.reap())
        async with server:
            await server.serve_forever()


def main():
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    os.chmod(STATE_DIR, 0o700)
    lock = open(LOCK_PATH, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("ssh daemon already running", file=sys.stderr)
        return
    lock.write(str(os.getpid()))
    lock.flush()
    asyncio.run(Daemon().serve())


if __name__ == "__main__":
    main()

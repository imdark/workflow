"""One agent session, shown by several clients at once, each in its own layout.

An agent that speaks the Agent Client Protocol (agentclientprotocol.com)
talks to one client over its stdin and stdout, and a session belongs to the
connection that made it. A session people look at from an editor and a phone
at the same time needs something in between: this host runs the agent, keeps
what the session has said, and is itself an ACP agent to every client that
connects to its socket.

    client A ─┐
    client B ─┼─ <id>.acp.sock ── host ── stdin/stdout ── agent (ACP)
    client C ─┘

A client speaks plain ACP, one JSON-RPC message a line:

  initialize        answered with what the agent said of itself
  session/load      (or session/new, session/resume: there is one session)
                    replays everything said so far as session/update
                    notifications, then answers; from then on the client
                    hears everything as it happens
  session/prompt    goes to the agent; the other clients are shown what was
                    asked as a user_message_chunk
  _wf/stop          ends the session, for everyone
  anything else     goes to the agent and its answer comes back

What the agent asks of its client (session/request_permission) is asked of
every client; the first answer is the answer, and the others are told the
question is closed ($/cancel_request). A client that comes later is asked
whatever is still open.

Messages are structured (text, tool calls, diffs, plans), so a client lays
them out at whatever width it has. No terminal is shared, and no client's
size matters to another.
"""
import argparse
import json
import os
import queue
import shlex
import signal
import socket
import subprocess
import sys
import threading
import uuid
from pathlib import Path
from typing import Callable, Optional

from workflow.ai_attach import SOCKET_DIR

PROTOCOL_VERSION = 1
MAX_CLIENTS = 16
# The agent to run when the config names none: the Claude Agent SDK behind ACP.
DEFAULT_AGENT = ["npx", "-y", "@agentclientprotocol/claude-agent-acp"]
# One session answers to all of these: there is one session to give.
OPENERS = ("session/new", "session/load", "session/resume")
# A client's word that the session is to end, agent and all.
STOP = "_wf/stop"
# Kept of a session's updates, to replay to a client that comes later.
MAX_LOG = 20_000
# How many messages a client may be behind before it is let go. More than a
# whole replay, which is queued at once.
MAX_BEHIND = MAX_LOG + 5_000


def socket_path(session_id: str) -> Path:
    return SOCKET_DIR / f"{session_id}.acp.sock"


def agent_command(config: Optional[dict] = None) -> list:
    """The ACP agent to run: `ai.acp.command` (a string or a list), or the default."""
    named = ((config or {}).get("ai") or {}).get("acp") or {}
    command = named.get("command") if isinstance(named, dict) else None
    if isinstance(command, str) and command.strip():
        return shlex.split(command)
    if isinstance(command, list) and command:
        return [str(part) for part in command]
    return list(DEFAULT_AGENT)


def _line(message: dict) -> bytes:
    return (json.dumps(message, separators=(",", ":")) + "\n").encode()


def _error(request_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


class Client:
    """One connection to the host's socket.

    What it is sent waits in a queue of its own and is written from a thread
    of its own: a client that reads slowly, or not at all, holds up neither
    the agent nor the other clients. One that falls too far behind is let go;
    it can come back and be shown the session again.
    """

    def __init__(self, conn: socket.socket):
        self.conn = conn
        self.listening = False
        self.gone = False
        self._queue: queue.Queue = queue.Queue(MAX_BEHIND)
        threading.Thread(target=self._write, daemon=True).start()

    def send(self, message: dict) -> bool:
        if self.gone:
            return False
        try:
            self._queue.put_nowait(_line(message))
            return True
        except queue.Full:
            self.close()
            return False

    def _write(self) -> None:
        while True:
            data = self._queue.get()
            if data is None or self.gone:
                return
            try:
                self.conn.sendall(data)
            except OSError:
                self.gone = True
                return

    def close(self) -> None:
        self.gone = True
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        try:
            # shutdown, not only close: it wakes a write that is waiting.
            self.conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.conn.close()
        except OSError:
            pass


class Host:
    """An agent's session and the clients looking at it."""

    def __init__(self, agent_in, cwd: str, on_title: Optional[Callable[[str], None]] = None,
                 on_stop: Optional[Callable[[], None]] = None):
        self.agent_in = agent_in
        self.cwd = cwd
        self.on_title = on_title
        self.on_stop = on_stop
        self.lock = threading.RLock()
        self.clients: list = []
        self.log: list = []
        self.initialized: Optional[dict] = None
        self.session: Optional[dict] = None
        self.session_id: Optional[str] = None
        self.next_id = 0
        # The host's own requests of the agent: id -> what to do with the answer.
        self.waiting: dict = {}
        # What the agent has asked and nobody answered yet: the agent's id -> the request.
        self.asked: dict = {}
        self.ready = threading.Event()
        self.failed: Optional[str] = None

    # To the agent.

    def _to_agent(self, message: dict) -> None:
        try:
            self.agent_in.write(_line(message))
            self.agent_in.flush()
        except (OSError, ValueError):
            pass

    def ask_agent(self, method: str, params, then: Callable[[dict], None]) -> None:
        with self.lock:
            self.next_id += 1
            request_id = self.next_id
            self.waiting[request_id] = then
        self._to_agent({"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})

    def open(self) -> None:
        """Start the agent's session: initialize, then session/new."""
        def made(answer: dict) -> None:
            if "result" not in answer:
                self.failed = json.dumps(answer.get("error"))
            else:
                self.session = answer["result"]
                self.session_id = self.session.get("sessionId")
            self.ready.set()

        def greeted(answer: dict) -> None:
            if "result" not in answer:
                self.failed = json.dumps(answer.get("error"))
                self.ready.set()
                return
            self.initialized = answer["result"]
            self.ask_agent("session/new", {"cwd": self.cwd, "mcpServers": []}, made)

        # The agent reads and writes files and runs commands itself: no
        # client is asked to, since no one client is always there.
        self.ask_agent("initialize", {
            "protocolVersion": PROTOCOL_VERSION,
            "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False},
                                   "terminal": False},
            "clientInfo": {"name": "wf-acp-host", "title": "wf", "version": "1"},
        }, greeted)

    # From the agent.

    def from_agent(self, message: dict) -> None:
        if "method" not in message:
            with self.lock:
                then = self.waiting.pop(message.get("id"), None)
            if then:
                then(message)
            return
        if "id" in message:
            # The agent asks something of its client: every client is asked.
            with self.lock:
                self.asked[message["id"]] = message
                listeners = [c for c in self.clients if c.listening]
            for client in listeners:
                client.send(message)
            return
        if message["method"] == "session/update":
            self.said(message)
        else:
            self.tell(message)

    def said(self, update: dict, but: Optional[Client] = None) -> None:
        """One more thing the session said: kept, and told to whoever listens."""
        with self.lock:
            self.log.append(update)
            if len(self.log) > MAX_LOG:
                del self.log[: len(self.log) - MAX_LOG]
        inner = (update.get("params") or {}).get("update") or {}
        if inner.get("sessionUpdate") == "session_info_update" and inner.get("title") and self.on_title:
            self.on_title(str(inner["title"]))
        self.tell(update, but)

    def tell(self, message: dict, but: Optional[Client] = None) -> None:
        with self.lock:
            listeners = [c for c in self.clients if c.listening and c is not but]
        for client in listeners:
            client.send(message)

    # From a client.

    def from_client(self, client: Client, message: dict) -> None:
        method = message.get("method")
        if method is None:
            self.answered(client, message)
            return
        request_id = message.get("id")
        params = message.get("params") or {}
        if not self.ready.wait(120) or self.failed:
            if request_id is not None:
                client.send(_error(request_id, -32603, self.failed or "the agent did not start"))
            return
        if method == "initialize":
            client.send({"jsonrpc": "2.0", "id": request_id, "result": self.initialized})
        elif method in OPENERS:
            self.join(client, request_id)
        elif method == STOP:
            # Not ACP's: the session is over for everyone looking at it.
            if request_id is not None:
                client.send({"jsonrpc": "2.0", "id": request_id, "result": {}})
            if self.on_stop:
                self.on_stop()
        elif method == "session/prompt":
            params = dict(params, sessionId=self.session_id)
            for block in params.get("prompt") or []:
                # The others see what was asked; the one who asked knows.
                self.said({"jsonrpc": "2.0", "method": "session/update", "params": {
                    "sessionId": self.session_id,
                    "update": {"sessionUpdate": "user_message_chunk", "content": block},
                }}, but=client)
            self.ask_agent(method, params, lambda answer: client.send(dict(answer, id=request_id)))
        elif request_id is None:
            if "sessionId" in params:
                params = dict(params, sessionId=self.session_id)
            self._to_agent({"jsonrpc": "2.0", "method": method, "params": params})
        else:
            if "sessionId" in params:
                params = dict(params, sessionId=self.session_id)
            self.ask_agent(method, params, lambda answer: client.send(dict(answer, id=request_id)))

    def join(self, client: Client, request_id) -> None:
        """Show `client` the session so far, and everything from here on."""
        with self.lock:
            # Under the lock, so nothing said meanwhile is missed or told twice.
            for update in self.log:
                client.send(update)
            client.listening = True
            open_questions = list(self.asked.values())
        client.send({"jsonrpc": "2.0", "id": request_id, "result": self.session})
        for question in open_questions:
            client.send(question)

    def answered(self, client: Client, message: dict) -> None:
        """A client answered something the agent asked: the first answer counts."""
        with self.lock:
            question = self.asked.pop(message.get("id"), None)
            others = [c for c in self.clients if c.listening and c is not client]
        if question is None:
            return
        self._to_agent(message)
        for other in others:
            other.send({"jsonrpc": "2.0", "method": "$/cancel_request",
                        "params": {"requestId": message.get("id")}})

    def serve(self, client: Client) -> None:
        with self.lock:
            self.clients.append(client)
        try:
            for raw in client.conn.makefile("rb"):
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    message = json.loads(raw)
                except ValueError:
                    client.send(_error(None, -32700, "not JSON"))
                    continue
                if isinstance(message, dict):
                    self.from_client(client, message)
        except OSError:
            pass
        finally:
            with self.lock:
                if client in self.clients:
                    self.clients.remove(client)
            client.close()

    def close(self) -> None:
        with self.lock:
            clients, self.clients = self.clients, []
        for client in clients:
            client.close()


def listen(path: Path) -> socket.socket:
    """A socket at `path` only its owner can open."""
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
    listener.listen(MAX_CLIENTS)
    return listener


def run(command: list, cwd: str, path: Path,
        on_title: Optional[Callable[[str], None]] = None) -> int:
    """Run the agent `command` and serve its session at `path` until it ends."""
    listener = listen(path)
    agent = subprocess.Popen(command, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    def stop(*_):
        try:
            agent.terminate()
        except OSError:
            pass

    host = Host(agent.stdin, cwd, on_title, on_stop=stop)

    def accept() -> None:
        while True:
            try:
                conn, _ = listener.accept()
            except OSError:
                return
            threading.Thread(target=host.serve, args=(Client(conn),), daemon=True).start()

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    threading.Thread(target=accept, daemon=True).start()
    host.open()
    try:
        for raw in agent.stdout:
            raw = raw.strip()
            if not raw:
                continue
            try:
                message = json.loads(raw)
            except ValueError:
                continue
            if isinstance(message, dict):
                host.from_agent(message)
    finally:
        if not host.ready.is_set():
            host.failed = "the agent ended before it started a session"
            host.ready.set()
        try:
            listener.close()
        except OSError:
            pass
        host.close()
        try:
            path.unlink()
        except OSError:
            pass
    return agent.wait()


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m workflow.acp_host",
        description="Run an ACP agent and share its session with several clients.")
    parser.add_argument("--cwd", default=os.getcwd())
    parser.add_argument("--socket", help="where to listen (default: ~/.wf/ai-sessions/<id>.acp.sock)")
    parser.add_argument("--project", help="the wf project whose config names the agent")
    parser.add_argument("--no-report", action="store_true", help="do not list the session in NotesGraph")
    parser.add_argument("command", nargs=argparse.REMAINDER,
                        help="the agent to run, after -- (default: ai.acp.command, or Claude)")
    args = parser.parse_args(argv)
    cwd = str(Path(args.cwd).resolve())
    command = [part for part in args.command if part != "--"] if args.command else []
    if not command:
        try:
            from workflow.config import load_effective_config
            command = agent_command(load_effective_config(args.project))
        except Exception:
            command = agent_command(None)

    from workflow import ai_sessions

    title = {"now": None}
    report = None if args.no_report else ai_sessions.start_report(
        "claude-acp", cwd, title=lambda: title["now"], project=args.project)
    session_id = os.environ.get(ai_sessions.ID_ENV) if report else None
    path = Path(args.socket) if args.socket else socket_path(session_id or uuid.uuid4().hex)
    # For whoever started this to find the session by.
    print(json.dumps({"id": session_id, "socket": str(path)}), flush=True)
    try:
        return run(command, cwd, path, on_title=lambda text: title.update(now=text))
    finally:
        if report:
            report.stop()


if __name__ == "__main__":
    sys.exit(main())

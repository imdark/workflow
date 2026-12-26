"""A connection cut while the answer is read counts as the server being unreachable.

urllib wraps only a failure to *send* in URLError. Reading the answer
(getresponse(), response.read()) happens outside that wrapper, so
http.client's own errors come through unwrapped, and two of them,
IncompleteRead and BadStatusLine, are not OSErrors either: an
`except (URLError, OSError)` lets them past. superpro hit this in its retry
loop (github.com/0hq/superpro/pull/1).

Each client below talks to a real local socket that reads the whole request
and then answers with a body cut short of its Content-Length, or with a
status line that isn't HTTP.
"""

import json
import socket
import threading

import pytest

from workflow.deploy.registry.notesgraph import NotesGraphError

# The body stops 94 bytes short and the connection closes: read() raises
# http.client.IncompleteRead.
CUT_BODY = (b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
            b"Content-Length: 100\r\nConnection: close\r\n\r\n{\"job\"")
# Something other than an HTTP server on the port: getresponse() raises
# http.client.BadStatusLine.
NOT_HTTP = b"SSH-2.0-OpenSSH_9.6\r\n"

BROKEN = pytest.mark.parametrize("broken", [CUT_BODY, NOT_HTTP], ids=["cut body", "not http"])


def ok(payload: dict) -> bytes:
    raw = json.dumps(payload).encode()
    return (b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
            b"Content-Length: %d\r\nConnection: close\r\n\r\n" % len(raw)) + raw


def _read_request(conn: socket.socket) -> None:
    """Read the request through its body. Closing with it unread would
    reset the connection, which urllib already reports as URLError."""
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = conn.recv(65536)
        if not chunk:
            return
        data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    length = 0
    for line in head.split(b"\r\n")[1:]:
        name, _, value = line.partition(b":")
        if name.strip().lower() == b"content-length":
            length = int(value.strip())
    while len(body) < length:
        chunk = conn.recv(65536)
        if not chunk:
            return
        body += chunk


class RawServer:
    """Answers connection n with replies[n], raw bytes; the last one repeats."""

    def __init__(self, *replies: bytes):
        self.replies = list(replies)
        self.served = 0
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen()
        self.url = f"http://127.0.0.1:{self.sock.getsockname()[1]}"
        threading.Thread(target=self._serve, daemon=True).start()

    def _serve(self) -> None:
        while True:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            with conn:
                _read_request(conn)
                reply = self.replies[min(self.served, len(self.replies) - 1)]
                # Counted before it is sent: the client may be done before
                # this thread runs again.
                self.served += 1
                conn.sendall(reply)

    def close(self) -> None:
        self.sock.close()


@pytest.fixture
def raw_server():
    servers = []

    def make(*replies: bytes) -> RawServer:
        servers.append(RawServer(*replies))
        return servers[-1]

    yield make
    for server in servers:
        server.close()


@BROKEN
def test_the_job_client_reads_a_cut_answer_as_unreachable(raw_server, broken):
    from workflow.deploy.jobs import JobClient

    server = raw_server(broken)
    with pytest.raises(NotesGraphError, match="unreachable"):
        JobClient(url=server.url, workspace="ws-1", token="pat").claim("laptop", "runner-1")


@BROKEN
def test_a_cut_claim_does_not_end_the_runner(raw_server, broken):
    """The runner treats it as the blip it is, as it does an unreachable server."""
    from workflow.deploy.jobs import JobClient, serve

    server = raw_server(broken)
    events = []
    client = JobClient(url=server.url, workspace="ws-1", token="pat")
    assert serve(client, "laptop", once=True,
                 on_event=lambda kind, detail="", **kw: events.append((kind, detail))) == 0
    assert any(kind == "error" and "claim failed" in detail for kind, detail in events)


@BROKEN
def test_the_notes_reader_reads_a_cut_answer_as_unreachable(raw_server, broken):
    from workflow.deploy.notes import NotesReader

    server = raw_server(broken)
    with pytest.raises(NotesGraphError, match="unreachable"):
        NotesReader(url=server.url, workspace="ws-1", token="pat").call("keyword_search", {"query": "x"})


@BROKEN
def test_the_registry_client_reads_a_cut_answer_as_unreachable(raw_server, broken):
    from workflow.deploy.registry.notesgraph import NotesGraphClient

    server = raw_server(broken)
    with pytest.raises(NotesGraphError, match="unreachable"):
        NotesGraphClient(url=server.url, token="pat").session()


@BROKEN
def test_conversation_publishing_reads_a_cut_answer_as_unreachable(raw_server, broken):
    from workflow.conversation_store.notesgraph import NotesGraphDocClient

    server = raw_server(broken)
    with pytest.raises(NotesGraphError, match="unreachable"):
        NotesGraphDocClient(url=server.url, workspace="ws-1", token="pat").create_doc("t", "body")


@BROKEN
def test_a_cut_poll_keeps_waiting_for_the_answer(raw_server, broken):
    """A server blip while the person is thinking is not an answer."""
    from workflow.deploy.agent_mcp import Questions

    server = raw_server(
        ok({"question": {"id": "q1"}}),
        broken,
        ok({"question": {"id": "q1", "answeredAt": "now", "answer": "Cosmo"},
            "jobStatus": "running"}),
    )
    questions = Questions(server.url, "ws-1", "job-1", "pat", poll_seconds=0.01, notify_after=3600)
    assert questions.ask("question", "Who?")["answer"] == "Cosmo"
    assert server.served == 3


@BROKEN
@pytest.mark.parametrize("tool, args", [
    ("ask_user", {"question": "Who?"}),
    ("approve", {"tool_name": "Bash", "input": {"command": "ls"}}),
    ("set_title", {"title": "A run"}),
])
def test_a_cut_tool_call_answers_with_an_error(raw_server, broken, tool, args):
    """Not an exception: one would end the reply thread without an answer,
    and Claude Code would wait on the call until its idle timeout."""
    from workflow.deploy.agent_mcp import Questions, call_tool

    server = raw_server(broken)
    questions = Questions(server.url, "ws-1", "job-1", "pat", poll_seconds=0.01, notify_after=3600)
    result = call_tool(questions, tool, args)
    assert result["isError"] is True
    assert "Could not reach NotesGraph" in result["content"][0]["text"]


@BROKEN
def test_steers_from_a_cut_answer_are_none(raw_server, broken):
    from workflow.deploy.agent_mcp import Questions

    server = raw_server(broken)
    assert Questions(server.url, "ws-1", "job-1", "pat").take_steers() == []


def test_something_other_than_http_fails_a_deploy_check(raw_server):
    """Only the status counts here, so a body cut after it is no failure."""
    from workflow.deploy.cloud import verify

    server = raw_server(NOT_HTTP)
    healthy, _ = verify(f"{server.url}/healthz", timeout=5)
    assert healthy is False


@BROKEN
def test_a_cut_omniseek_health_check_says_what_to_do(raw_server, broken, monkeypatch, tmp_path):
    from workflow.deploy import jobs

    token = tmp_path / "omniseek_http.json"
    token.write_text(json.dumps({"token": "t"}))
    monkeypatch.setattr(jobs, "OMNISEEK_TOKEN_PATH", token)
    server = raw_server(broken)
    with pytest.raises(RuntimeError, match="isn't running"):
        jobs.omniseek_endpoint({"agent": {"omniseek": {"url": server.url}}})


@BROKEN
def test_a_skill_cut_while_fetching_is_left_out(raw_server, broken, tmp_path):
    from workflow.deploy.jobs import Job, profile_skills_plugin

    server = raw_server(broken)
    job = Job.from_payload({"id": "job-1", "instructions": "x",
                            "profile": {"skills": [{"name": "s", "url": f"{server.url}/SKILL.md"}]}})
    assert profile_skills_plugin(job, tmp_path) is None


def test_a_capture_post_answered_by_something_else_is_counted_not_raised(raw_server, monkeypatch):
    """The answer's body isn't read, so only a broken status line can fail it."""
    import types

    from workflow.conversation_store import http as http_store

    class Inline:
        """Runs the send on the calling thread, so the test sees its end."""

        def __init__(self, target, daemon=None):
            self.target = target

        def start(self):
            self.target()

    server = raw_server(NOT_HTTP)
    # The store's own `threading` only: the server's thread stays a thread.
    monkeypatch.setattr(http_store, "threading", types.SimpleNamespace(Thread=Inline))
    store = http_store.HttpStore(url=f"{server.url}/ingest")
    store._post({"type": "session"})
    assert store._errors == 1

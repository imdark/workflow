"""The proxy that keeps the API key out of a task run
(workflow/deploy/credential_proxy.py). The API is a TLS server on this machine."""

import asyncio
import base64
import http.client
import io
import json
import socket
import ssl
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from workflow.deploy import api_key, credential_proxy, job_exec
from workflow.deploy.credential_proxy import PLACEHOLDER, CredentialProxy, ProxyError

KEY = "sk-ant-the-real-one"


class Api(BaseHTTPRequestHandler):
    """Says what it was sent, a piece at a time as an event stream does."""
    protocol_version = "HTTP/1.1"

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.seen.append({"path": self.path, "host": self.headers.get("Host"),
                                 "key": self.headers.get("x-api-key"), "size": len(body)})
        if self.headers.get("x-api-key") == KEY and self.server.out_of_credit:
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b"Credit balance is too low")
            self.close_connection = True
            return
        self.send_response(200)
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        for piece in (b"one ", b"two"):
            self.wfile.write(b"%x\r\n%s\r\n" % (len(piece), piece))
            self.wfile.flush()
        self.wfile.write(b"0\r\n\r\n")

    def log_message(self, *a):
        pass


def _server(context=None):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Api)
    server.seen, server.out_of_credit = [], False
    if context:
        server.socket = context.wrap_socket(server.socket, server_side=True)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def api(monkeypatch, tmp_path):
    for name in ("HTTPS_PROXY", "https_proxy", "ANTHROPIC_BASE_URL", "ANTHROPIC_API_KEY",
                 "NODE_EXTRA_CA_CERTS"):
        monkeypatch.delenv(name, raising=False)
    context, pem = credential_proxy._certificate("localhost")
    (tmp_path / "api.pem").write_bytes(pem)
    server = _server(context)
    monkeypatch.setattr(credential_proxy, "API_HOST", "localhost")
    monkeypatch.setattr(credential_proxy, "API_PORT", server.server_port)
    monkeypatch.setattr(credential_proxy, "upstream_context",
                        lambda: ssl.create_default_context(cafile=str(tmp_path / "api.pem")))
    yield server
    server.shutdown()


@pytest.fixture
def started(api, tmp_path):
    made = []

    def start(env=None):
        proxy = CredentialProxy(KEY)
        made.append(proxy)
        return proxy, proxy.start(tmp_path, env or {})
    yield start
    for proxy in made:
        proxy.close()


def _post(env, port, headers, host="localhost", ca=None, body=b"{}", auth=None):
    """A request as a client that reads HTTPS_PROXY makes it."""
    proxy = urlsplit(env["HTTPS_PROXY"])
    user = auth or f"{proxy.username}:{proxy.password}"
    conn = http.client.HTTPSConnection(
        proxy.hostname, proxy.port, timeout=10,
        context=ssl.create_default_context(cafile=ca or env["NODE_EXTRA_CA_CERTS"]))
    conn.set_tunnel(host, port, {"Proxy-Authorization": "Basic " + base64.b64encode(user.encode()).decode()})
    try:
        conn.request("POST", "/v1/messages", body, headers)
        answer = conn.getresponse()
        return answer.status, answer.read()
    finally:
        conn.close()


def test_the_placeholder_is_swapped_for_the_key(api, started):
    _, env = started()
    assert KEY not in json.dumps(env) and env["ANTHROPIC_API_KEY"] == PLACEHOLDER
    # A body larger than any one read, as a long conversation is.
    sent = _post(env, api.server_port, {"X-Api-Key": PLACEHOLDER}, body=b"x" * 3_000_000)
    assert sent == (200, b"one two")
    assert api.seen == [{"path": "/v1/messages", "host": f"localhost:{api.server_port}",
                         "key": KEY, "size": 3_000_000}]


def test_only_the_placeholder_gets_the_key(api, started):
    _, env = started()
    _post(env, api.server_port, {"x-api-key": "sk-ant-the-projects-own"})
    _post(env, api.server_port, {})
    assert [s["key"] for s in api.seen] == ["sk-ant-the-projects-own", None]


def test_a_request_without_the_runs_token_is_refused(api, started):
    _, env = started()
    with pytest.raises(OSError, match="407"):
        _post(env, api.server_port, {"x-api-key": PLACEHOLDER}, auth="run:guess")
    assert api.seen == []


def test_any_other_host_is_tunnelled_untouched(api, started, tmp_path):
    """The client sees that host's own certificate, so gh and git go on working."""
    _, env = started()
    context, pem = credential_proxy._certificate("127.0.0.1.example")
    other = _server(context)
    (tmp_path / "other.pem").write_bytes(pem)
    try:
        proxy = urlsplit(env["HTTPS_PROXY"])
        raw = socket.create_connection((proxy.hostname, proxy.port), timeout=10)
        login = base64.b64encode(f"{proxy.username}:{proxy.password}".encode()).decode()
        raw.sendall(f"CONNECT 127.0.0.1:{other.server_port} HTTP/1.1\r\n"
                    f"Proxy-Authorization: Basic {login}\r\n\r\n".encode())
        assert b" 200 " in raw.recv(1000)
        tls = ssl.create_default_context(cafile=str(tmp_path / "other.pem")).wrap_socket(
            raw, server_hostname="127.0.0.1.example")
        tls.sendall(b"POST / HTTP/1.1\r\nHost: x\r\nConnection: close\r\n"
                    b"x-api-key: " + PLACEHOLDER.encode() + b"\r\n\r\n")
        assert b" 200 " in tls.recv(1000)
        tls.close()
    finally:
        other.shutdown()
    assert other.seen[0]["key"] == PLACEHOLDER


def test_a_run_behind_the_capture_proxy_gets_the_key_there(api, started):
    """The capture proxy is plain HTTP here, which HTTPS_PROXY doesn't cover."""
    capture = _server()
    base = f"http://127.0.0.1:{capture.server_port}"
    try:
        _, env = started({"ANTHROPIC_BASE_URL": base})
        address = urlsplit(env["ANTHROPIC_BASE_URL"])
        answers = []
        for path in (f"{address.path}/v1/messages?beta=true", "/guess/v1/messages"):
            conn = http.client.HTTPConnection(address.hostname, address.port, timeout=10)
            conn.request("POST", path, b"{}", {"x-api-key": PLACEHOLDER})
            answers.append(conn.getresponse().status)
            conn.close()
    finally:
        capture.shutdown()
    assert answers == [200, 403]
    assert capture.seen == [{"path": "/v1/messages?beta=true", "key": KEY, "size": 2,
                             "host": f"127.0.0.1:{capture.server_port}"}]


def test_an_answer_given_before_the_body_was_read_still_arrives():
    """The API can refuse a request (its balance, say) and stop reading it."""
    class Writer:
        def __init__(self, gone=False):
            self.gone, self.data = gone, b""

        def write(self, data):
            self.data += data

        async def drain(self):
            if self.gone:
                raise ConnectionResetError()

        def can_write_eof(self):
            return False

        def close(self):
            pass

    async def go():
        body, answer, run = asyncio.StreamReader(), asyncio.StreamReader(), Writer()
        body.feed_data(b"a long body")
        asyncio.get_running_loop().call_later(0.05, answer.feed_data, b"400 too low")
        asyncio.get_running_loop().call_later(0.1, answer.feed_eof)
        await credential_proxy._exchange(body, run, answer, Writer(gone=True))
        return run.data

    assert asyncio.run(go()) == b"400 too low"


def test_the_runs_own_certificates_are_kept(api, started, tmp_path):
    own = tmp_path / "own.pem"
    own.write_text("-----BEGIN CERTIFICATE-----\nmine\n-----END CERTIFICATE-----")
    _, env = started({"NODE_EXTRA_CA_CERTS": str(own)})
    text = Path(env["NODE_EXTRA_CA_CERTS"]).read_text()
    assert text.startswith(own.read_text() + "\n") and text.count("BEGIN CERTIFICATE") == 2


def test_it_stops_with_the_run(api, started):
    proxy, env = started()
    proxy.close()
    with pytest.raises(OSError):
        _post(env, api.server_port, {"x-api-key": PLACEHOLDER}, ca=None)
    assert not Path(env["NODE_EXTRA_CA_CERTS"]).exists()


def test_it_does_not_replace_a_proxy_the_machine_needs(api, started):
    with pytest.raises(ProxyError, match="HTTPS_PROXY"):
        started({"HTTPS_PROXY": "http://proxy.corp:3128"})


def test_a_process_that_outlives_the_run_gets_none_of_it(api, started):
    before = {"PATH": "/bin", "ANTHROPIC_BASE_URL": "http://127.0.0.1:8099"}
    _, env = started(before)
    after = credential_proxy.outside({**before, **env})
    after.pop("NO_PROXY"), after.pop("no_proxy")
    assert after == before
    assert credential_proxy.outside({"HTTPS_PROXY": "http://corp"}) == {"HTTPS_PROXY": "http://corp"}


def test_a_ladder_call_in_the_run_is_not_captured(monkeypatch):
    from workflow.ladder import _env
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:5000/token")
    monkeypatch.setenv(credential_proxy.MARK_BASE_URL, "http://127.0.0.1:8099")
    assert "ANTHROPIC_BASE_URL" not in _env({})


# A stand-in for `claude --print` that calls the API the way Claude Code does:
# through HTTPS_PROXY with the key it was given, or on its own sign-in.
FAKE_CLAUDE = r'''
import base64, http.client, json, os, ssl, sys
from urllib.parse import urlsplit
key, out = os.environ.get("ANTHROPIC_API_KEY"), {"type": "result", "subtype": "success", "num_turns": 1}
print(json.dumps({"type": "system", "subtype": "init", "session_id": "s", "model": "m", "cwd": "."}))
env = json.dumps(dict(os.environ)) + open(os.path.join(os.environ["JOB"], "cmd.json")).read()
text = "leaked" if "the-real-one" in env else "clean"
if key:
    p = urlsplit(os.environ["HTTPS_PROXY"])
    c = http.client.HTTPSConnection(p.hostname, p.port, context=ssl.create_default_context(
        cafile=os.environ["NODE_EXTRA_CA_CERTS"]))
    c.set_tunnel("localhost", int(os.environ["API_PORT"]), {"Proxy-Authorization": "Basic " +
        base64.b64encode(("%s:%s" % (p.username, p.password)).encode()).decode()})
    c.request("POST", "/v1/messages", b"{}", {"x-api-key": key})
    r = c.getresponse()
    body = r.read().decode()
    print(json.dumps({**out, "is_error": r.status != 200, "result": body if r.status != 200 else text + " " + body}))
    sys.exit(r.status != 200)
print(json.dumps({**out, "is_error": False, "result": "%s subscription token=%s proxy=%s" % (
    text, os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"), os.environ.get("HTTPS_PROXY"))}))
'''


def _run(tmp_path, monkeypatch, api):
    (tmp_path / "fake.py").write_text(FAKE_CLAUDE)
    job = tmp_path / "job"
    job.mkdir()
    monkeypatch.setattr(job_exec, "run_base", lambda *a: None)
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "oauth")
    (job / "cmd.json").write_text(json.dumps({
        "argv": [sys.executable, str(tmp_path / "fake.py")], "provider": "claude-code",
        "proxiedKey": KEY, "env": {"JOB": str(job), "API_PORT": str(api.server_port)}}))
    job_exec.run(job, out=io.StringIO())
    return json.loads((job / "result.json").read_text()), (job / "log.txt").read_text()


def test_a_run_works_without_ever_holding_the_key(tmp_path, monkeypatch, api):
    # Where the key came from the runner's environment, it is kept from the run too.
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    outcome, _ = _run(tmp_path, monkeypatch, api)
    assert outcome["error"] is None and outcome["result"] == "clean one two"
    assert [s["key"] for s in api.seen] == [KEY]
    assert not (tmp_path / "job" / credential_proxy.CA_FILE).exists()


def test_out_of_credit_goes_on_with_the_subscription_and_no_proxy(tmp_path, monkeypatch, api):
    monkeypatch.setattr(api_key, "OUT_OF_CREDIT_FILE", tmp_path / "skip")
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    api.out_of_credit = True
    outcome, log = _run(tmp_path, monkeypatch, api)
    assert outcome["error"] is None
    assert outcome["result"] == "clean subscription token=oauth proxy=None"
    assert "out of credit" in log and api_key.skipped_until()


def test_a_proxy_that_cannot_start_never_hands_over_the_key(tmp_path, monkeypatch, api):
    monkeypatch.setenv("ANTHROPIC_API_KEY", KEY)
    monkeypatch.setattr(credential_proxy, "_certificate", lambda host: 1 / 0)
    outcome, log = _run(tmp_path, monkeypatch, api)
    assert outcome["result"] == "clean subscription token=oauth proxy=None"
    assert "could not start (ZeroDivisionError" in log and KEY not in log


def test_it_is_off_unless_the_config_turns_it_on(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(api_key, "stored_key", lambda: KEY)
    on = {"agent": {"credential_proxy": True}}
    assert not credential_proxy.enabled({}) and credential_proxy.enabled(on)
    assert api_key.key_source({}) == "the Keychain"
    assert api_key.key_source(on).startswith("the Keychain, added by a local proxy")

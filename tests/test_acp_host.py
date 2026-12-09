"""One ACP session shown to several clients at once."""
import json
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from workflow.acp_host import agent_command

# An agent that speaks just enough ACP: it says back what it is asked, and
# asks leave first when the prompt says "ask".
AGENT = r'''
import json, sys
def send(m):
    sys.stdout.write(json.dumps(m) + "\n"); sys.stdout.flush()
def update(u):
    send({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "s1", "update": u}})
held = None
for line in sys.stdin:
    m = json.loads(line)
    if m.get("method") == "initialize":
        send({"jsonrpc": "2.0", "id": m["id"], "result": {"protocolVersion": 1, "agentInfo": {"name": "fake"}}})
    elif m.get("method") == "session/new":
        send({"jsonrpc": "2.0", "id": m["id"], "result": {"sessionId": "s1", "cwd": m["params"]["cwd"]}})
    elif m.get("method") == "session/prompt":
        text = m["params"]["prompt"][0]["text"]
        assert m["params"]["sessionId"] == "s1"
        if text == "ask":
            held = m["id"]
            send({"jsonrpc": "2.0", "id": 77, "method": "session/request_permission",
                  "params": {"sessionId": "s1", "toolCall": {"toolCallId": "t1"},
                             "options": [{"optionId": "yes", "name": "Allow", "kind": "allow_once"}]}})
        else:
            update({"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "you said " + text}})
            update({"sessionUpdate": "session_info_update", "title": "About " + text})
            send({"jsonrpc": "2.0", "id": m["id"], "result": {"stopReason": "end_turn"}})
    elif m.get("id") == 77 and "method" not in m:
        update({"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "allowed: " + m["result"]["outcome"]["optionId"]}})
        send({"jsonrpc": "2.0", "id": held, "result": {"stopReason": "end_turn"}})
    elif "id" in m:
        send({"jsonrpc": "2.0", "id": m["id"], "result": {"echo": m["method"], "params": m.get("params")}})
'''


class Talker:
    def __init__(self, path):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.connect(str(path))
        self.sock.settimeout(10)
        self.file = self.sock.makefile("rb")
        self.next = 0

    def send(self, message):
        self.sock.sendall((json.dumps(message) + "\n").encode())

    def ask(self, method, params=None):
        self.next += 1
        self.send({"jsonrpc": "2.0", "id": self.next, "method": method, "params": params or {}})
        return self.next

    def read(self):
        return json.loads(self.file.readline())

    def until(self, wanted):
        """Read until a message `wanted` says yes to; everything read on the way."""
        seen = []
        while True:
            message = self.read()
            seen.append(message)
            if wanted(message):
                return seen

    def answer_to(self, request_id):
        return self.until(lambda m: m.get("id") == request_id and "method" not in m)

    def joined(self):
        self.answer_to(self.ask("initialize"))
        return self.answer_to(self.ask("session/load", {"sessionId": "whatever"}))


@pytest.fixture
def host():
    # A socket's path may be no longer than about a hundred bytes.
    folder = Path(tempfile.mkdtemp(prefix="wfh", dir="/tmp"))
    agent = folder / "agent.py"
    agent.write_text(AGENT)
    path = folder / "s.sock"
    proc = subprocess.Popen(
        [sys.executable, "-m", "workflow.acp_host", "--no-report", "--cwd", str(folder),
         "--socket", str(path), "--", sys.executable, str(agent)],
        stdout=subprocess.PIPE)
    assert json.loads(proc.stdout.readline())["socket"] == str(path)
    end = time.time() + 10
    while not path.exists() and time.time() < end:
        time.sleep(0.02)
    yield path
    proc.terminate()
    proc.wait(10)
    assert not path.exists()
    shutil.rmtree(folder, ignore_errors=True)


def texts(messages):
    return [m["params"]["update"]["content"]["text"] for m in messages
            if m.get("method") == "session/update" and "content" in m["params"]["update"]]


def test_a_client_joins_the_one_session_whatever_it_asks_for(host):
    one = Talker(host)
    assert one.answer_to(one.ask("initialize"))[-1]["result"]["agentInfo"]["name"] == "fake"
    assert one.answer_to(one.ask("session/new", {"cwd": "/elsewhere"}))[-1]["result"]["sessionId"] == "s1"
    assert one.answer_to(one.ask("session/load", {"sessionId": "other"}))[-1]["result"]["sessionId"] == "s1"


def test_what_one_asks_and_hears_the_other_sees_too(host):
    one, two = Talker(host), Talker(host)
    one.joined()
    two.joined()
    asked = one.ask("session/prompt", {"sessionId": "not-its-id", "prompt": [{"type": "text", "text": "hello"}]})
    heard = one.answer_to(asked)
    assert heard[-1]["result"] == {"stopReason": "end_turn"}
    # The one who asked is not told its own words back.
    assert texts(heard) == ["you said hello"]
    seen = two.until(lambda m: m.get("params", {}).get("update", {}).get("sessionUpdate") == "session_info_update")
    kinds = [m["params"]["update"]["sessionUpdate"] for m in seen]
    assert kinds == ["user_message_chunk", "agent_message_chunk", "session_info_update"]
    assert texts(seen) == ["hello", "you said hello"]


def test_a_client_that_does_not_read_holds_nobody_up(host):
    one, deaf = Talker(host), Talker(host)
    one.joined()
    deaf.joined()
    # Far more than a socket holds, and `deaf` reads none of it.
    big = "x" * 200_000
    for _ in range(5):
        heard = one.answer_to(one.ask("session/prompt", {"prompt": [{"type": "text", "text": big}]}))
        assert texts(heard) == ["you said " + big]


def test_a_client_that_comes_later_is_shown_everything_so_far(host):
    one = Talker(host)
    one.joined()
    one.answer_to(one.ask("session/prompt", {"prompt": [{"type": "text", "text": "first"}]}))
    late = Talker(host)
    assert texts(late.joined()) == ["first", "you said first"]


def test_the_first_answer_to_what_the_agent_asks_is_the_answer(host):
    one, two = Talker(host), Talker(host)
    one.joined()
    two.joined()
    asked = one.ask("session/prompt", {"prompt": [{"type": "text", "text": "ask"}]})
    is_question = lambda m: m.get("method") == "session/request_permission"
    assert one.until(is_question)[-1]["id"] == 77
    assert two.until(is_question)[-1]["id"] == 77
    # One who comes while it is open is asked too.
    late = Talker(host)
    late.answer_to(late.ask("initialize"))
    assert late.until(is_question)[-1]["id"] == 77 if late.ask("session/load") else None
    two.send({"jsonrpc": "2.0", "id": 77, "result": {"outcome": {"outcome": "selected", "optionId": "yes"}}})
    heard = one.answer_to(asked)
    assert {"jsonrpc": "2.0", "method": "$/cancel_request", "params": {"requestId": 77}} in heard
    assert texts(heard) == ["allowed: yes"]
    # A second answer changes nothing.
    one.send({"jsonrpc": "2.0", "id": 77, "result": {"outcome": {"outcome": "cancelled"}}})
    assert one.answer_to(one.ask("session/set_mode", {"sessionId": "x", "modeId": "plan"}))[-1]["result"] == {
        "echo": "session/set_mode", "params": {"sessionId": "s1", "modeId": "plan"}}


def test_the_agent_to_run_comes_from_the_config():
    assert agent_command(None)[-1] == "@agentclientprotocol/claude-agent-acp"
    assert agent_command({"ai": {"acp": {"command": "my-agent --acp"}}}) == ["my-agent", "--acp"]
    assert agent_command({"ai": {"acp": {"command": ["a", "b"]}}}) == ["a", "b"]


def test_a_client_can_end_the_session_for_everyone(host):
    one, two = Talker(host), Talker(host)
    one.joined()
    two.joined()
    one.answer_to(one.ask("_wf/stop"))
    assert two.file.readline() == b""
    end = time.time() + 5
    while host.exists() and time.time() < end:
        time.sleep(0.02)
    assert not host.exists()

"""Tests for claude-code agent jobs: asking the user, permissions, and the
Claude Code command line the runner builds.

The questions API is served by a real local HTTP server, so the polling,
the waiting marker and cancellation are exercised over actual requests.
"""

import json
import subprocess
import os
import stat
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from workflow.deploy import agent_mcp
from workflow.backends.base import Issue
from workflow.deploy.jobs import (CLAUDE_CODE_SYSTEM_PROMPT, GH_READ_ALLOWED, READ_SHELL_ALLOWED, read_allowed,
                                  RESEARCH_SYSTEM_PROMPT, Job, JobClient, claude_code_argv, research_argv,
                                  run_job, start_job_task)
from workflow.session import task_branch_name


class FakeInventory:
    """Just enough of the questions API: ask, poll, and an answer to give."""

    def __init__(self, answer=None, allowed=None, answer_after=0.0, job_status="running",
                 allowed_on_ask=False, throttled=0):
        self.answer, self.allowed = answer, allowed
        self.throttled = throttled  # questions posted that get a 429 first
        self.answer_after, self.job_status = answer_after, job_status
        self.allowed_on_ask = allowed_on_ask  # "Allow all", or one of the run's own tools
        self.asked = []
        self.titles = []
        self.answers = []
        self.steers = []  # instructions sent to the run, not yet taken
        self.polls = 0
        inventory = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, payload):
                body = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                assert self.headers["Authorization"] == "Bearer pat"
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path.endswith("/steer/take"):
                    taken, inventory.steers = inventory.steers, []
                    self._send({"steers": taken, "jobStatus": inventory.job_status})
                    return
                if self.path.endswith("/title"):
                    inventory.titles.append((self.path, body))
                    self._send({"job": {"id": "job-1", "title": body["title"]}})
                    return
                if self.path.endswith("/answer"):
                    # Answered from the Mac's notification.
                    inventory.answers.append((self.path, body))
                    inventory.answer, inventory.allowed = body.get("answer"), body.get("allowed")
                    inventory.answer_after = 0
                    self._send({"question": {"id": "q1", "answeredAt": 1.0, **body}})
                    return
                if inventory.throttled:
                    inventory.throttled -= 1
                    self.send_response(429)
                    self.send_header("Retry-After", "0")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                inventory.asked.append(body)
                inventory.asked_at = time.monotonic()
                if inventory.allowed_on_ask and body["kind"] == "permission":
                    self._send({"question": {"id": "q1", "answeredAt": 1.0, "allowed": True, **body}})
                    return
                self._send({"question": {"id": "q1", "answeredAt": None, **body}})

            def do_GET(self):
                inventory.polls += 1
                answered = time.monotonic() - inventory.asked_at >= inventory.answer_after
                question = {"id": "q1", "answeredAt": 1.0 if answered else None,
                            "answer": inventory.answer if answered else None,
                            "allowed": inventory.allowed if answered else None}
                self._send({"question": question, "jobStatus": inventory.job_status})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def questions(self, job_dir=None, notify_after=0.0):
        return agent_mcp.Questions(self.url, "ws-1", "job-1", "pat", job_dir,
                                   poll_seconds=0.05, notify_after=notify_after)

    def close(self):
        self.server.shutdown()


@pytest.fixture
def inventory():
    made = []

    def make(**kw):
        made.append(FakeInventory(**kw))
        return made[-1]
    yield make
    for inv in made:
        inv.close()


REAL_NOTIFY = agent_mcp.notify
REAL_SHOW_QUESTION = agent_mcp.show_question


@pytest.fixture(autouse=True)
def no_agent_rules(monkeypatch):
    """run_job reads the "Agent rules" note from NotesGraph; these tests have
    no server for it. Its own tests are in test_notes_reader.py."""
    monkeypatch.setattr("workflow.deploy.jobs.load_agent_rules", lambda client, scope=None: "")


@pytest.fixture(autouse=True)
def notified(monkeypatch):
    """Keep tests from popping real notifications; record what would show."""
    shown = []
    monkeypatch.setattr(agent_mcp, "notify", lambda *a: shown.append(a))
    monkeypatch.setattr(agent_mcp, "show_question",
                        lambda qid, kind, heading, title, text, *rest: shown.append((heading, title, text)))
    return shown


class FakeNotifier:
    """Stands in for MacQuestion: gives its reply, or waits to be taken away."""

    def __init__(self, reply=None):
        self.reply = reply
        self.gone = threading.Event()

    def answer(self):
        if self.reply is None:
            self.gone.wait()
        return self.reply

    def take_away(self):
        self.gone.set()


def result_text(result):
    return result["content"][0]["text"]


# --- the MCP server -------------------------------------------------------

def test_it_speaks_enough_mcp_to_be_loaded():
    q = agent_mcp.Questions("http://x", "ws", "job", "pat")
    init = agent_mcp.handle(q, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                "params": {"protocolVersion": "2025-06-18"}})
    assert init["result"]["capabilities"] == {"tools": {}}
    assert init["result"]["protocolVersion"] == "2025-06-18"

    assert agent_mcp.handle(q, {"jsonrpc": "2.0", "method": "notifications/initialized"}) is None

    tools = agent_mcp.handle(q, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert {t["name"] for t in tools["result"]["tools"]} == {"ask_user", "approve", "set_title", "upload_artifact"}


def test_a_waiting_question_sends_progress_so_claude_code_does_not_give_up(inventory):
    # Claude Code aborts a tool call silent for its idle timeout; progress
    # on the call's token resets that, so a person can take hours.
    inv = inventory(answer="My son, 7", answer_after=0.4)
    sent = []
    message = {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
               "params": {"name": "ask_user", "arguments": {"question": "Who is Cosmo?"},
                          "_meta": {"progressToken": "tok-1"}}}
    real = agent_mcp.progress_heartbeat
    try:
        agent_mcp.progress_heartbeat = lambda params, send: real(params, send, every=0.1)
        response = agent_mcp.handle(inv.questions(), message, sent.append)
    finally:
        agent_mcp.progress_heartbeat = real
    assert result_text(response["result"]) == "My son, 7"
    assert len(sent) >= 2, "it keeps sending while the question waits"
    assert all(m["method"] == "notifications/progress" and m["params"]["progressToken"] == "tok-1"
               for m in sent)
    counts = [m["params"]["progress"] for m in sent]
    assert counts == sorted(counts) and len(set(counts)) == len(counts), "progress only goes up"
    assert len(sent) < inv.polls, "throttled, not one per poll"


def test_no_progress_without_a_token_to_send_it_on():
    assert agent_mcp.progress_heartbeat({}, lambda m: None) is None
    assert agent_mcp.progress_heartbeat({"_meta": {"progressToken": 0}}, None) is None
    assert agent_mcp.progress_heartbeat({"_meta": {"progressToken": 0}}, lambda m: None) is not None


def test_set_title_renames_the_job_without_waiting(inventory):
    inv = inventory()
    result = agent_mcp.call_tool(inv.questions(), "set_title",
                                 {"title": "  Pick a show\nto watch with Cosmo "})
    assert result["isError"] is False
    assert result_text(result) == "Run renamed to: Pick a show to watch with Cosmo"
    assert inv.titles == [("/api/registry/workspaces/ws-1/jobs/job-1/title",
                           {"title": "Pick a show to watch with Cosmo"})]
    assert inv.asked == [], "naming the run is not a question"


def test_the_runs_tools_hand_over_instructions_sent_meanwhile(inventory):
    inv = inventory(answer="My son, 7")
    inv.steers = [{"id": "s1", "text": "Use the staging DB", "createdAt": 1}]
    result = agent_mcp.call_tool(inv.questions(), "ask_user", {"question": "Who is Cosmo?"})
    assert result_text(result) == (
        "My son, 7\n\nThe user sent a new instruction while you were working: "
        "Use the staging DB\nTake it into account from here on.")
    # Each goes once.
    result = agent_mcp.call_tool(inv.questions(), "set_title", {"title": "Shows"})
    assert result_text(result) == "Run renamed to: Shows"


def test_steer_hook_puts_instructions_to_the_model(inventory, tmp_path):
    from io import StringIO

    from workflow.deploy import steer_hook

    inv = inventory()
    mcp = tmp_path / "mcp.json"
    mcp.write_text(json.dumps({"mcpServers": {"run": {"env": {
        "NG_URL": inv.url, "NG_WORKSPACE": "ws-1", "NG_JOB": "job-1", "NG_TOKEN": "pat"}}}}))

    def run(event, steers):
        inv.steers = steers
        out = StringIO()
        assert steer_hook.main([str(mcp)], StringIO(json.dumps({"hook_event_name": event})), out) == 0
        return json.loads(out.getvalue()) if out.getvalue() else None

    assert run("PostToolUse", []) is None
    after_tool = run("PostToolUse", [{"text": "Skip tests"}, {"text": "Open a draft PR"}])
    context = after_tool["hookSpecificOutput"]
    assert context["hookEventName"] == "PostToolUse"
    assert "- Skip tests\n- Open a draft PR" in context["additionalContext"]
    # Sent as it wraps up: back to work rather than stopping.
    assert run("Stop", [{"text": "Also update the README"}])["decision"] == "block"
    assert run("Stop", []) is None


def test_steer_hook_never_fails_the_run(tmp_path):
    from io import StringIO

    from workflow.deploy import steer_hook

    out = StringIO()
    # No config, then one pointing at nothing listening.
    assert steer_hook.main([str(tmp_path / "missing.json")], StringIO(""), out) == 0
    mcp = tmp_path / "mcp.json"
    mcp.write_text(json.dumps({"mcpServers": {"run": {"env": {
        "NG_URL": "http://127.0.0.1:1", "NG_WORKSPACE": "w", "NG_JOB": "j", "NG_TOKEN": "t"}}}}))
    assert steer_hook.main([str(mcp)], StringIO("not json"), out) == 0
    assert out.getvalue() == ""


def test_set_title_needs_a_title(inventory):
    inv = inventory()
    result = agent_mcp.call_tool(inv.questions(), "set_title", {"title": "  "})
    assert result["isError"] is True
    assert inv.titles == []


def test_ask_user_waits_for_the_answer_and_returns_it(inventory, tmp_path):
    inv = inventory(answer="My son, 7 years old", answer_after=0.3)
    seen_marker = []

    def watch():
        # While the question is open the runner must be able to see it.
        for _ in range(40):
            seen_marker.extend(p.name for p in tmp_path.glob("waiting-*"))
            time.sleep(0.02)
    threading.Thread(target=watch, daemon=True).start()

    result = agent_mcp.call_tool(inv.questions(tmp_path), "ask_user",
                                 {"question": "Who is Cosmo, and how old?"})

    assert result_text(result) == "My son, 7 years old"
    assert result["isError"] is False
    assert inv.asked == [{"kind": "question", "text": "Who is Cosmo, and how old?",
                          "detail": None, "options": []}]
    assert inv.polls >= 2
    assert "waiting-q1" in seen_marker
    assert not list(tmp_path.glob("waiting-*")), "marker must go once answered"


def test_a_cancelled_run_stops_waiting(inventory, tmp_path):
    inv = inventory(answer_after=60, job_status="cancelled")
    result = agent_mcp.call_tool(inv.questions(tmp_path), "ask_user", {"question": "hello?"})
    assert result["isError"] is True
    assert "Do not continue" in result_text(result)
    assert not list(tmp_path.glob("waiting-*"))


def test_asking_shows_a_notification_named_after_the_run(inventory, notified):
    inv = inventory(answer="yes", allowed=True)
    q = inv.questions()
    agent_mcp.call_tool(q, "set_title", {"title": "Pick a show"})
    agent_mcp.call_tool(q, "ask_user", {"question": "Who is Cosmo?"})
    agent_mcp.call_tool(q, "approve", {"tool_name": "Bash", "input": {"command": "ls"}})
    assert notified == [("Agent has a question", "Pick a show", "Who is Cosmo?"),
                        ("Agent needs permission", "Pick a show", "Allow Bash?")]


def test_a_permission_allowed_as_it_is_asked_shows_nothing(inventory, notified, tmp_path):
    # The server allows it on the spot; a notification would flash and vanish.
    inv = inventory(allowed_on_ask=True)
    result = agent_mcp.call_tool(inv.questions(tmp_path), "approve",
                                 {"tool_name": "mcp__run__set_title", "input": {"title": "x"}})
    assert json.loads(result_text(result))["behavior"] == "allow"
    assert notified == []
    assert inv.polls == 0
    assert not list(tmp_path.glob("waiting-*"))


def test_a_rate_limited_permission_is_asked_again_not_denied(inventory, monkeypatch):
    # Every run on the machine shares the server's rate limit; with "Allow
    # all" on, a 429 used to come back as a denied tool.
    monkeypatch.setattr(agent_mcp, "retry_after", lambda header: 0.01)
    inv = inventory(allowed_on_ask=True, throttled=2)
    result = agent_mcp.call_tool(inv.questions(), "approve",
                                 {"tool_name": "Bash", "input": {"command": "ls"}})
    assert json.loads(result_text(result))["behavior"] == "allow"
    assert len(inv.asked) == 1


def test_a_rate_limit_that_lasts_still_fails_the_call(inventory, monkeypatch):
    monkeypatch.setattr(agent_mcp, "retry_after", lambda header: 0.01)
    inv = inventory(allowed_on_ask=True, throttled=1000)
    q = agent_mcp.Questions(inv.url, "ws-1", "job-1", "pat", retry_for=0.1)
    result = agent_mcp.call_tool(q, "approve", {"tool_name": "Bash", "input": {"command": "ls"}})
    assert result["isError"] is True
    assert "429" in result_text(result)


def test_retry_after_is_kept_within_bounds():
    assert agent_mcp.retry_after("0") == 1.0
    assert agent_mcp.retry_after("7") == 7.0
    assert agent_mcp.retry_after("3600") == 30.0
    assert agent_mcp.retry_after(None) == agent_mcp.RETRY_PAUSE_SECONDS
    assert agent_mcp.retry_after("Wed, 21 Oct 2026 07:28:00 GMT") == agent_mcp.RETRY_PAUSE_SECONDS


def test_a_question_answered_quickly_shows_nothing(inventory, notified):
    # Answered in an open NotesGraph tab, or swept up by "Allow all": a
    # notification would flash and vanish.
    inv = inventory(answer="yes", allowed=True, answer_after=0.1)
    q = inv.questions(notify_after=0.5)
    agent_mcp.call_tool(q, "ask_user", {"question": "Go on?"})
    agent_mcp.call_tool(q, "approve", {"tool_name": "Bash", "input": {"command": "ls"}})
    assert notified == []


def test_a_question_still_open_after_the_wait_notifies(inventory, notified):
    inv = inventory(answer="yes", answer_after=0.5)
    agent_mcp.call_tool(inv.questions(notify_after=0.2), "ask_user", {"question": "Go on?"})
    assert notified == [("Agent has a question", "", "Go on?")]


def test_notify_passes_text_as_arguments_and_does_not_wait(monkeypatch):
    real = REAL_NOTIFY
    started = []
    monkeypatch.setattr(agent_mcp.sys, "platform", "darwin")
    monkeypatch.delenv("NG_NOTIFY", raising=False)
    monkeypatch.setattr(agent_mcp.subprocess, "Popen", lambda argv, **kw: started.append((argv, kw)))

    real("Agent has a question", "", 'Say "hi" \\ bye')
    argv, kw = started[0]
    assert argv[0] == "osascript"
    assert argv[-3:] == ["Agent has a question", "", 'Say "hi" \\ bye']
    assert kw["stdout"] is agent_mcp.subprocess.DEVNULL, "stdout is the MCP protocol"

    monkeypatch.setenv("NG_NOTIFY", "0")
    real("t", "", "m")
    monkeypatch.setattr(agent_mcp.sys, "platform", "linux")
    monkeypatch.delenv("NG_NOTIFY")
    real("t", "", "m")
    assert len(started) == 1


# --- answering from the Mac's notification ---------------------------------

def test_an_answer_given_on_the_mac_is_sent_to_notesgraph(inventory, monkeypatch):
    inv = inventory(answer_after=60)  # nobody answers in NotesGraph
    monkeypatch.setattr(agent_mcp, "show_question",
                        lambda *a: FakeNotifier({"answer": "Breaking Bad"}))
    result = agent_mcp.call_tool(inv.questions(), "ask_user",
                                 {"question": "Which show?", "options": ["Breaking Bad", "Bluey"]})
    assert result_text(result) == "Breaking Bad"
    assert inv.answers == [("/api/registry/workspaces/ws-1/jobs/job-1/questions/q1/answer",
                            {"answer": "Breaking Bad"})]


def test_a_permission_allowed_on_the_mac_is_sent_as_allowed(inventory, monkeypatch):
    inv = inventory(answer_after=60)
    monkeypatch.setattr(agent_mcp, "show_question",
                        lambda *a: FakeNotifier({"allowed": True}))
    result = agent_mcp.call_tool(inv.questions(), "approve",
                                 {"tool_name": "Bash", "input": {"command": "ls"}})
    assert json.loads(result_text(result))["behavior"] == "allow"
    assert inv.answers[0][1] == {"allowed": True}


def test_answered_in_notesgraph_takes_the_mac_notification_away(inventory, monkeypatch):
    inv = inventory(answer="yes", answer_after=0.1)
    notifier = FakeNotifier()
    monkeypatch.setattr(agent_mcp, "show_question", lambda *a: notifier)
    result = agent_mcp.call_tool(inv.questions(), "ask_user", {"question": "Go on?"})
    assert result_text(result) == "yes"
    assert notifier.gone.is_set()
    assert inv.answers == []


def test_notifications_off_for_the_app_falls_back_to_a_plain_one(inventory, monkeypatch, notified):
    inv = inventory(answer="yes", answer_after=0.3)
    monkeypatch.setattr(agent_mcp, "show_question",
                        lambda *a: FakeNotifier({"shown": False, "error": "denied"}))
    agent_mcp.call_tool(inv.questions(), "ask_user", {"question": "Go on?"})
    assert notified == [("Agent has a question", "", "Go on?")]
    assert inv.answers == []


class FakeOpen:
    """`open -W` of the notifier app: writes what the app would say, on exit."""

    def __init__(self, argv, **kw):
        self.argv, self.kw = argv, kw
        self.out = argv[argv.index("--stdout") + 1]
        self.ask = json.loads(argv[-1])
        self.code = None

    def say(self, line):
        with open(self.out, "w") as f:
            f.write(line)
        self.code = 0

    def poll(self):
        return self.code

    def wait(self):
        while self.code is None:
            cancel = os.path.join(self.ask["dir"], self.ask["id"] + ".cancel")
            if os.path.exists(cancel):
                self.code = 0
            time.sleep(0.01)
        return self.code


@pytest.fixture
def mac(monkeypatch, tmp_path):
    started = []
    monkeypatch.setattr(agent_mcp.sys, "platform", "darwin")
    monkeypatch.delenv("NG_NOTIFY", raising=False)
    monkeypatch.setattr(agent_mcp, "NOTIFIER_HOME", tmp_path)
    monkeypatch.setattr(agent_mcp, "notifier_app", lambda: tmp_path / "NotesGraph Agent.app")
    monkeypatch.setattr(agent_mcp.subprocess, "Popen",
                        lambda argv, **kw: started.append(FakeOpen(argv, **kw)) or started[-1])
    return started


def test_show_question_opens_the_app_with_the_whole_question(mac, tmp_path):
    shown = REAL_SHOW_QUESTION("q/1", "permission", "Agent needs permission", "Pick a show",
                               "Allow Bash?", '{"command":"ls"}', [])
    proc = mac[0]
    assert proc.argv[:3] == ["open", "-n", "-W"], "LaunchServices, or macOS won't let it notify"
    assert proc.argv[-3:-1] == [str(tmp_path / "NotesGraph Agent.app"), "--args"]
    assert proc.ask["id"] == "q_1", "the id names files"
    assert proc.ask["kind"] == "permission" and proc.ask["title"] == "Pick a show"
    assert proc.ask["detail"] == '{"command":"ls"}'
    assert proc.ask["parentPid"] == os.getpid()
    assert proc.kw["stdout"] is agent_mcp.subprocess.DEVNULL, "stdout is the MCP protocol"

    proc.say('{"allowed": true}\n')
    assert shown.answer() == {"allowed": True}
    assert not os.path.exists(proc.out)


def test_taking_a_mac_question_away_closes_the_app(mac):
    shown = REAL_SHOW_QUESTION("q1", "question", "Agent has a question", "", "Hi?", None, [])
    shown.take_away()
    assert shown.answer() is None
    assert not list((agent_mcp.NOTIFIER_HOME / "questions").iterdir()), "nothing left behind"


def test_show_question_without_swiftc_shows_a_plain_notification(monkeypatch, notified):
    monkeypatch.setattr(agent_mcp.sys, "platform", "darwin")
    monkeypatch.delenv("NG_NOTIFY", raising=False)
    monkeypatch.setattr(agent_mcp, "notifier_app", lambda: None)
    assert REAL_SHOW_QUESTION("q1", "question", "Agent has a question", "", "Hi?", None, []) is None
    assert notified == [("Agent has a question", "", "Hi?")]


def test_an_allowed_permission_returns_claude_codes_allow_shape(inventory):
    inv = inventory(allowed=True)
    result = agent_mcp.call_tool(inv.questions(), "approve",
                                 {"tool_name": "Bash", "input": {"command": "ls"}})
    assert json.loads(result_text(result)) == {"behavior": "allow",
                                               "updatedInput": {"command": "ls"}}
    assert inv.asked[0]["kind"] == "permission"
    assert inv.asked[0]["text"] == "Allow Bash?"
    assert '"command": "ls"' in inv.asked[0]["detail"]


def test_a_denied_permission_passes_on_what_the_user_said(inventory):
    inv = inventory(allowed=False, answer="not on my laptop")
    result = agent_mcp.call_tool(inv.questions(), "approve",
                                 {"tool_name": "Bash", "input": {"command": "rm -rf build"}})
    decision = json.loads(result_text(result))
    assert decision["behavior"] == "deny"
    assert "not on my laptop" in decision["message"]


def test_the_server_answers_over_stdio(inventory, tmp_path):
    """Run the module as Claude Code would, and ask through it."""
    import subprocess

    inv = inventory(answer="Cosmo is my son", answer_after=0.5)
    env = {**os.environ, "NG_URL": inv.url, "NG_WORKSPACE": "ws-1",
           "NG_JOB": "job-1", "NG_TOKEN": "pat", "NG_JOB_DIR": str(tmp_path),
           "NG_NOTIFY": "0"}
    proc = subprocess.Popen([sys.executable, "-m", "workflow.deploy.agent_mcp"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            text=True, env=env)
    def send(message):
        proc.stdin.write(json.dumps(message) + "\n")
        proc.stdin.flush()

    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
        assert json.loads(proc.stdout.readline())["id"] == 1
        send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        send({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
              "params": {"name": "ask_user", "arguments": {"question": "Who is Cosmo?"}}})
        # A ping sent while the question is open is answered straight away.
        send({"jsonrpc": "2.0", "id": 3, "method": "ping"})
        replies = {}
        while 2 not in replies:
            reply = json.loads(proc.stdout.readline())
            replies[reply["id"]] = reply
        assert replies[2]["result"]["content"][0]["text"] == "Cosmo is my son"
        assert 3 in replies
    finally:
        proc.stdin.close()
        proc.wait(timeout=10)


# --- the command line -----------------------------------------------------

def job(**kw):
    return Job.from_payload({"id": "job-1234abcd", "agentId": "a", "agentName": "shows",
                             "instructions": "Find a show to watch with Cosmo",
                             "context": "", "model": "claude-code", **kw})


def client():
    return JobClient(url="https://app.notesgraph.com", workspace="ws-1", token="pat")


def test_claude_code_gets_notesgraph_and_a_way_to_ask(tmp_path):
    argv, env = claude_code_argv(job(), "Find a show to watch with Cosmo", tmp_path, client())

    assert argv[0] == "claude" and "--print" in argv
    assert argv[-1] == "Find a show to watch with Cosmo"
    assert argv[argv.index("--permission-prompt-tool") + 1] == "mcp__run__approve"
    assert argv[argv.index("--append-system-prompt") + 1] == CLAUDE_CODE_SYSTEM_PROMPT
    allowed = next(a for a in argv if a.startswith("--allowedTools="))
    assert "mcp__notesgraph" in allowed and "mcp__run__ask_user" in allowed
    shell = [t for t in allowed.split("=", 1)[1].split(",") if t.startswith("Bash")]
    assert shell == [*GH_READ_ALLOWED, *READ_SHELL_ALLOWED], \
        "beyond PR lookups and read-only parsing, the shell goes through the permission prompt"
    assert int(env["MCP_TOOL_TIMEOUT"]) >= 60 * 60 * 1000

    config = json.loads((tmp_path / "mcp.json").read_text())["mcpServers"]
    assert config["notesgraph"]["url"] == "https://app.notesgraph.com/api/workspaces/ws-1/mcp"
    assert config["notesgraph"]["headers"]["Authorization"] == "Bearer pat"
    assert config["run"]["env"]["NG_JOB"] == "job-1234abcd"
    # ask_user and approve wait as long as the person takes: the longest
    # timeout Claude Code allows, on the run server alone.
    assert config["run"]["timeout"] == 2**31 - 1
    assert "timeout" not in config["notesgraph"]
    # It holds the token: owner-only.
    assert stat.S_IMODE((tmp_path / "mcp.json").stat().st_mode) == 0o600

    # Steering: hooks that read the run's connection from that file, so the
    # token stays off the command line.
    hooks = json.loads(argv[argv.index("--settings") + 1])["hooks"]
    assert set(hooks) == {"PostToolUse", "PostToolUseFailure", "Stop", "PreToolUse",
                          "SubagentStart", "SessionStart"}
    command = hooks["PostToolUse"][0]["hooks"][0]["command"]
    assert "workflow.deploy.steer_hook" in command and str(tmp_path / "mcp.json") in command
    assert "Bearer" not in argv[argv.index("--settings") + 1]


def test_the_agent_knows_its_run_and_notesgraph_hears_which_run_is_calling(tmp_path):
    """What it files can link back to this run (PERSONAL-499), and its edits' stamps do too."""
    argv, env = claude_code_argv(job(title="Find a show"), "Do it", tmp_path, client())

    assert env["NOTESGRAPH_RUN"] == "job-1234abcd"
    assert env["NOTESGRAPH_RUN_URL"] == "https://app.notesgraph.com/workspace/ws-1/agents?job=job-1234abcd"
    assert env["NOTESGRAPH_RUN_TITLE"] == "Find a show"
    config = json.loads((tmp_path / "mcp.json").read_text())["mcpServers"]
    assert config["notesgraph"]["headers"]["x-notesgraph-run"] == "job-1234abcd"


def notesgraph_header(config):
    """The Authorization header Claude Code would send, as its helper gives it."""
    out = subprocess.run(config["notesgraph"]["headersHelper"], shell=True,
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)["Authorization"]


def test_the_agent_calls_notesgraph_with_the_runs_own_token(tmp_path):
    job_dir = tmp_path / "a job's folder"
    job_dir.mkdir()
    run = job(runToken="ut_run")
    argv, env = claude_code_argv(run, "Do it", job_dir, client())

    config = json.loads((job_dir / "mcp.json").read_text())["mcpServers"]
    assert notesgraph_header(config) == "Bearer ut_run"
    # A fixed header beside the helper would stop the retry after a 401.
    assert config["notesgraph"]["headers"] == {"x-notesgraph-run": "job-1234abcd"}
    assert "pat" not in json.dumps(config["notesgraph"]).replace(str(job_dir), "")
    # The runner's side of the run stays on the runner's token.
    assert config["run"]["env"]["NG_TOKEN"] == "pat"
    assert stat.S_IMODE((job_dir / "notesgraph-auth.json").stat().st_mode) == 0o600
    assert "ut_run" not in json.dumps([argv, env]) and "ut_run" not in repr(run)


def test_without_a_run_token_the_agent_has_the_runners(tmp_path):
    """An older server, or one that could not make the token."""
    claude_code_argv(job(runToken=None), "Do it", tmp_path, client())

    config = json.loads((tmp_path / "mcp.json").read_text())["mcpServers"]
    assert config["notesgraph"]["headers"]["Authorization"] == "Bearer pat"
    assert "headersHelper" not in config["notesgraph"]
    assert not (tmp_path / "notesgraph-auth.json").exists()


def test_rules_reach_subagents_and_the_code_map_reaches_the_session(tmp_path):
    argv, _ = claude_code_argv(job(), "Do it", tmp_path, client(),
                               rules="Tag tasks #work.", session_context="workflow/x.py: f")

    hooks = json.loads(argv[argv.index("--settings") + 1])["hooks"]
    assert set(hooks) == {"PostToolUse", "PostToolUseFailure", "Stop", "PreToolUse",
                          "SubagentStart", "SessionStart"}
    for event, text in (("SubagentStart", "Tag tasks #work."), ("SessionStart", "workflow/x.py: f")):
        command = hooks[event][0]["hooks"][0]["command"]
        out = json.loads(subprocess.run(command, shell=True, capture_output=True, text=True).stdout)
        assert out["hookSpecificOutput"]["hookEventName"] == event
        assert text in out["hookSpecificOutput"]["additionalContext"]


def subagent_context(argv):
    hooks = json.loads(argv[argv.index("--settings") + 1])["hooks"]
    command = hooks["SubagentStart"][0]["hooks"][0]["command"]
    out = json.loads(subprocess.run(command, shell=True, capture_output=True, text=True).stdout)
    return out["hookSpecificOutput"]["additionalContext"]


def test_subagents_are_told_to_commit_as_they_go_with_or_without_rules(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    bare = subagent_context(claude_code_argv(job(), "Do it", tmp_path / "a", client())[0])
    assert "commit as you go" in bare and "Agent rules" not in bare

    ruled = subagent_context(claude_code_argv(job(), "Do it", tmp_path / "b", client(),
                                              rules="Tag tasks #work.")[0])
    assert "commit as you go" in ruled and "Tag tasks #work." in ruled


def test_the_run_and_its_subagents_are_told_to_lint_before_committing(tmp_path):
    argv = claude_code_argv(job(), "Do it", tmp_path, client())[0]
    system_prompt = argv[argv.index("--append-system-prompt") + 1]

    assert "wf lint --fix" in system_prompt
    assert "wf lint --fix" in subagent_context(argv)


def test_the_run_and_its_subagents_stage_files_by_name(tmp_path):
    """`git add -A` also commits whatever else sits in the checkout."""
    argv = claude_code_argv(job(), "Do it", tmp_path, client())[0]
    system_prompt = argv[argv.index("--append-system-prompt") + 1]

    for prompt in (system_prompt, subagent_context(argv)):
        assert "(`git add <files>`), never `git add -A` or `git add .`" in " ".join(prompt.split())


def test_subagents_get_a_contract_with_the_run_that_started_them(tmp_path):
    """The run owns the user and the notes: a subagent keeps to its brief,
    proves its findings, doesn't ask the user and doesn't write outside."""
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    bare = subagent_context(claude_code_argv(job(), "Do it", tmp_path / "a", client())[0])
    ruled = subagent_context(claude_code_argv(job(), "Do it", tmp_path / "b", client(),
                                              rules="Tag tasks #work.")[0])

    for context in (bare, ruled):
        flat = " ".join(context.split())
        assert flat.startswith("The agent that started you wrote your brief")
        assert "Don't ask the user" in flat
        assert "leave out what you didn't check" in flat
        assert "writing outside the checkout (notes, tasks, pull requests, messages)" in flat
        assert "commit as you go" in flat


class FakeOmniSeek:
    """OmniSeek's open liveness route, on a real local port."""

    def __enter__(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200 if self.path == "/healthz" else 404)
                self.end_headers()
                self.wfile.write(b'{"ok":true}')

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        return self

    def __exit__(self, *a):
        self.server.shutdown()


@pytest.fixture
def omniseek_token(tmp_path, monkeypatch):
    path = tmp_path / "omniseek_http.json"
    path.write_text(json.dumps({"token": "seek-token"}))
    monkeypatch.setattr("workflow.deploy.jobs.OMNISEEK_TOKEN_PATH", path)
    return path


def test_research_gets_omniseek_on_top_of_claude_code(tmp_path, omniseek_token):
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    with FakeOmniSeek() as seek:
        argv, env = research_argv(job(model="research"), "Survey X", job_dir, client(),
                                  {"agent": {"omniseek": {"url": seek.url}}})

    prompt = argv[argv.index("--append-system-prompt") + 1]
    assert prompt.startswith(CLAUDE_CODE_SYSTEM_PROMPT) and RESEARCH_SYSTEM_PROMPT in prompt
    allowed = next(a for a in argv if a.startswith("--allowedTools="))
    assert "mcp__omniseek" in allowed and "mcp__notesgraph" in allowed
    assert [t for t in allowed.split("=", 1)[1].split(",") if t.startswith("Bash")] == [*GH_READ_ALLOWED, *READ_SHELL_ALLOWED]
    assert argv[-1] == "Survey X"

    servers = json.loads((job_dir / "mcp.json").read_text())["mcpServers"]
    assert servers["omniseek"] == {"type": "http", "url": f"{seek.url}/mcp",
                                   "headers": {"Authorization": "Bearer seek-token"}}
    assert {"notesgraph", "run"} <= servers.keys()
    assert stat.S_IMODE((job_dir / "mcp.json").stat().st_mode) == 0o600


def test_research_says_how_to_fix_a_missing_omniseek(tmp_path, monkeypatch):
    monkeypatch.setattr("workflow.deploy.jobs.OMNISEEK_TOKEN_PATH", tmp_path / "none.json")
    with pytest.raises(RuntimeError, match="isn't set up"):
        research_argv(job(model="research"), "Survey X", tmp_path, client(), {})


def test_research_says_how_to_fix_a_stopped_omniseek(tmp_path, omniseek_token):
    with FakeOmniSeek() as seek:
        stopped = seek.url
    with pytest.raises(RuntimeError, match="isn't running"):
        research_argv(job(model="research"), "Survey X", tmp_path, client(),
                      {"agent": {"omniseek": {"url": stopped}}})


def test_the_system_prompt_asks_before_guessing_and_saves_answers():
    prompt = CLAUDE_CODE_SYSTEM_PROMPT
    assert "Who is Cosmo" in prompt
    assert "mcp__run__ask_user" in prompt
    assert "Agent memory" in prompt
    assert "keyword_search" in prompt


class FakeBackend:
    """A task backend that records what `wf start` would do to a ticket."""

    def __init__(self):
        self.issues, self.created, self.in_progress = {}, [], []

    def create_issue(self, summary, description, issue_type="Task", project_key=None):
        issue = Issue(f"NG-{len(self.issues) + 1}", summary, description)
        self.issues[issue.key] = issue
        self.created.append(issue)
        return issue

    def get(self, key):
        return self.issues[key]

    def move_to_in_progress(self, issue, custom_fields=None):
        self.in_progress.append(issue.key)


@pytest.fixture
def started(tmp_path, monkeypatch):
    """Stand in for the wf task setup, so run_job tests run just the job."""
    monkeypatch.setattr("workflow.deploy.jobs.JOB_ROOT", tmp_path)
    issue = Issue("NG-1", "Find a show", "")
    calls = {"saved": 0}
    monkeypatch.setattr("workflow.deploy.jobs.start_job_task",
                        lambda j, d, c: (issue, d, None))
    monkeypatch.setattr("workflow.deploy.jobs._job_context", lambda i, j, w, wf_tools=False: "go")
    monkeypatch.setattr("workflow.deploy.jobs._save_session",
                        lambda i, d, w: calls.__setitem__("saved", calls["saved"] + 1))
    monkeypatch.setattr("workflow.ai_providers.claude.skills_plugin_dir", lambda *a: None)
    monkeypatch.setattr("workflow.session.apply_claude_env", lambda env=None, project=None: {})
    return calls


def test_a_claude_code_job_needs_a_connection(tmp_path, monkeypatch):
    monkeypatch.setattr("workflow.deploy.jobs.JOB_ROOT", tmp_path)
    with pytest.raises(RuntimeError, match="NotesGraph connection"):
        run_job(job(), config={}, use_tmux=False)


def test_the_token_file_is_removed_after_the_run(tmp_path, monkeypatch, started):
    def fake_argv(j, prompt, job_dir, c, plugin_dir=None, **kw):
        (job_dir / "mcp.json").write_text("{}")
        (job_dir / "notesgraph-auth.json").write_text("{}")
        return [sys.executable, "-c", "print('done')"], {}
    monkeypatch.setattr("workflow.deploy.jobs.claude_code_argv", fake_argv)

    out = run_job(job(model="workflow"), config={}, use_tmux=False, client=client(), tick_seconds=0.05)
    assert out["result"] == "done"
    assert not (tmp_path / "job-1234abcd" / "mcp.json").exists()
    assert not (tmp_path / "job-1234abcd" / "notesgraph-auth.json").exists()
    assert started["saved"] == 1, "the run is filed in the task's memory"


def test_time_spent_waiting_for_the_user_does_not_count(tmp_path, monkeypatch, started):
    """A 1s limit, a run that spends 2s waiting on a question: it finishes."""
    marker = tmp_path / "job-1234abcd" / "waiting-q1"
    script = (f"import pathlib, time; m = pathlib.Path({str(marker)!r}); "
              "m.write_text('q'); time.sleep(2); m.unlink(); print('answered')")
    monkeypatch.setattr("workflow.deploy.jobs.claude_code_argv",
                        lambda *a, **kw: ([sys.executable, "-c", script], {}))

    out = run_job(job(model="workflow"), config={}, timeout=1, use_tmux=False, client=client(),
                  tick_seconds=0.1)
    assert out["result"] == "answered"


def test_without_a_question_the_limit_still_applies(tmp_path, monkeypatch, started):
    monkeypatch.setattr("workflow.deploy.jobs.claude_code_argv",
                        lambda *a, **kw: ([sys.executable, "-c", "import time; time.sleep(5)"], {}))
    with pytest.raises(RuntimeError, match="exceeded 1s"):
        run_job(job(model="workflow"), config={}, timeout=1, use_tmux=False, client=client(),
                tick_seconds=0.1)


def test_a_workflow_job_loads_wf_tools_and_its_prompt_says_so(tmp_path, monkeypatch, started):
    seen = {}
    monkeypatch.setattr("workflow.deploy.jobs._job_context",
                        lambda i, j, w, wf_tools=False: seen.setdefault("prompt_tools", wf_tools) and "go")
    def fake_argv(j, prompt, job_dir, c, plugin_dir=None, **kw):
        seen["argv"] = claude_code_argv(j, prompt or "go", job_dir, c, plugin_dir, **kw)[0]
        return [sys.executable, "-c", "print('done')"], {}
    monkeypatch.setattr("workflow.deploy.jobs.claude_code_argv", fake_argv)

    run_job(job(model="workflow"), config={}, use_tmux=False, client=client(), tick_seconds=0.05)

    assert seen["prompt_tools"] is True
    allowed = next(a for a in seen["argv"] if a.startswith("--allowedTools="))
    assert "mcp__wf-tools__search_task_facts" in allowed
    assert "mcp__wf-tools__search_past_conversations" in allowed


def test_without_wf_tools_the_job_prompt_leaves_them_out(tmp_path, monkeypatch, started):
    seen = {}
    monkeypatch.setattr("workflow.ai_context.wf_tools_server", lambda: None)
    monkeypatch.setattr("workflow.deploy.jobs._job_context",
                        lambda i, j, w, wf_tools=False: seen.setdefault("prompt_tools", wf_tools) or "go")
    monkeypatch.setattr("workflow.deploy.jobs.claude_code_argv",
                        lambda *a, **kw: seen.setdefault("mcp", kw.get("extra_mcp"))
                        or ([sys.executable, "-c", "print('done')"], {}))

    run_job(job(model="workflow"), config={}, use_tmux=False, client=client(), tick_seconds=0.05)

    assert seen == {"prompt_tools": False, "mcp": None}


def test_claude_code_has_no_turn_limit(tmp_path):
    """The step limit is for the in-tab loop; Claude Code counts each tool call."""
    argv, _ = claude_code_argv(job(maxSteps=8), "go", tmp_path, client())
    assert not any(a.startswith("--max-turns") for a in argv)


def test_the_tasks_skills_go_in_as_a_plugin(tmp_path):
    argv, _ = claude_code_argv(job(), "go", tmp_path, client(), tmp_path / "plugin")
    assert argv[argv.index("--plugin-dir") + 1] == str(tmp_path / "plugin")
    assert argv[-1] == "go"


# --- starting it as a wf task ---------------------------------------------

def git(cwd, *args):
    import subprocess
    return subprocess.run(["git", "-C", str(cwd), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "code" / "notes"
    root.mkdir(parents=True)
    git(root, "init", "-q", "-b", "main")
    git(root, "-c", "user.email=t@t", "-c", "user.name=t",
        "commit", "-q", "--allow-empty", "-m", "start")
    return root


@pytest.fixture
def wf(repo, monkeypatch):
    """wf configured with one repo and the fake backend."""
    backend = FakeBackend()
    monkeypatch.setattr("workflow.backends.get_backend", lambda cfg, force_type=None: backend)
    monkeypatch.setattr("workflow.config.load_effective_config", lambda project=None: {})
    monkeypatch.setattr("workflow.config.is_git_enabled", lambda: True)
    monkeypatch.setattr("workflow.session.configured_repos",
                        lambda project=None: {str(repo): {"base_branch": "main"}})
    monkeypatch.setattr("workflow.projects.get_current_project_repositories",
                        lambda: {str(repo): {}})
    monkeypatch.setattr("workflow.projects.get_default_repo", lambda project_name=None: None)
    monkeypatch.setattr("workflow.git_utils.add_claude_trust", lambda path: None)
    return backend


def test_a_job_becomes_a_task_in_progress_on_its_own_branch(repo, wf, tmp_path):
    job_dir = tmp_path / "jobs" / "j1"
    job_dir.mkdir(parents=True)

    issue, workdir, repo_path = start_job_task(job(), job_dir, repo)

    assert [i.title for i in wf.created] == ["Find a show to watch with Cosmo"]
    assert wf.in_progress == [issue.key]
    # wf start's branch and worktree: beside the repo, never in it.
    assert git(workdir, "branch", "--show-current") == "ng-1-Find-a-show-to-watch-with-Cosmo"
    assert workdir.parent == repo.parent and workdir.name.startswith("notes-ng-1-")
    assert repo_path == str(workdir)
    assert git(workdir, "config", "commit.template") == "[NG-1]"
    # The checkout the runner started in has not moved.
    assert git(repo, "branch", "--show-current") == "main"


def test_a_reclaimed_job_keeps_its_ticket_and_worktree(repo, wf, tmp_path):
    job_dir = tmp_path / "jobs" / "j1"
    job_dir.mkdir(parents=True)

    first = start_job_task(job(), job_dir, repo)
    again = start_job_task(job(), job_dir, repo)

    assert len(wf.created) == 1
    assert again[0].key == first[0].key and again[1] == first[1]


def test_a_job_on_a_keyed_item_works_under_that_key(repo, wf, tmp_path):
    """A journal to-do filed by `wf task create --journal` starts with its
    key; the run must take that task, not open a twin (PERSONAL-520)."""
    filed = Issue("NG-7", "Fix the board", "")
    wf.issues[filed.key] = filed
    job_dir = tmp_path / "jobs" / "j1"
    job_dir.mkdir(parents=True)

    issue, workdir, _ = start_job_task(job(title="NG-7 Fix the board #repo:notes"), job_dir, repo)

    assert issue.key == "NG-7" and wf.created == []
    assert wf.in_progress == ["NG-7"]
    assert json.loads((job_dir / "task.json").read_text()) == {"key": "NG-7"}
    assert git(workdir, "branch", "--show-current").startswith("ng-7-")


@pytest.mark.parametrize("title", [
    "NG-99 Fix the board",       # a key this backend doesn't have
    "OPS-7 Fix the board",       # another project's key
    "Fix NG-7 on the board",     # a key, but not leading the item
])
def test_a_job_whose_item_names_no_task_here_gets_a_new_one(repo, wf, tmp_path, title):
    wf.issues["NG-7"] = Issue("NG-7", "Fix the board", "")
    job_dir = tmp_path / "jobs" / "j1"
    job_dir.mkdir(parents=True)

    issue, _, _ = start_job_task(job(title=title), job_dir, repo)

    assert [i.title for i in wf.created] == [title]
    assert issue.key == "NG-2"


def test_a_backend_answering_with_another_task_is_not_reused(repo, wf, tmp_path, monkeypatch):
    """A backend that resolves a key to some other task (a moved Jira issue)
    is not taken as having the one the item names."""
    monkeypatch.setattr(wf, "get", lambda key: Issue("NG-1", "Something else", ""))
    job_dir = tmp_path / "jobs" / "j1"
    job_dir.mkdir(parents=True)

    issue, _, _ = start_job_task(job(title="NG-7 Fix the board"), job_dir, repo)

    assert len(wf.created) == 1 and issue is wf.created[0]


def test_a_keyed_item_whose_task_is_blocked_is_refused(repo, wf, tmp_path):
    from workflow.session import TaskBlocked
    blocked = Issue("NG-7", "Fix the board", "")
    blocked.status = "BLOCKED"
    wf.issues["NG-7"] = blocked
    job_dir = tmp_path / "jobs" / "j1"
    job_dir.mkdir(parents=True)

    with pytest.raises(TaskBlocked, match="NG-7"):
        start_job_task(job(title="NG-7 Fix the board"), job_dir, repo)
    assert wf.created == [] and wf.in_progress == []


def test_outside_a_configured_repo_it_runs_in_the_job_directory(wf, tmp_path, monkeypatch):
    monkeypatch.setattr("workflow.session.configured_repos", lambda project=None: {})
    job_dir = tmp_path / "jobs" / "j1"
    job_dir.mkdir(parents=True)
    issue, workdir, repo_path = start_job_task(job(), job_dir, tmp_path)
    assert workdir == job_dir and repo_path is None
    assert wf.in_progress == [issue.key]


def test_a_job_runs_in_the_repo_of_its_notesgraph_project(repo, wf, tmp_path, monkeypatch):
    """Started from another checkout, a "notes" item still lands in the notes repo."""
    seen = []
    monkeypatch.setattr("workflow.projects.repo_for_notesgraph_project",
                        lambda name, pid: seen.append((name, pid)) or ("personal", str(repo)))
    monkeypatch.setattr("workflow.session.configured_repos",
                        lambda project=None: {str(repo): {"base_branch": "main"}})
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    job_dir = tmp_path / "jobs" / "j1"
    job_dir.mkdir(parents=True)

    item = "Under: notes\nProject: notes (projectId: p-1)\n\nFix the board"
    issue, workdir, repo_path = start_job_task(job(context=item), job_dir, elsewhere)

    assert seen == [("notes", "p-1")]
    assert workdir.parent == repo.parent and workdir.name.startswith("notes-ng-1-")


def test_branch_names_drop_what_git_refuses():
    issue = Issue("NG-7", "Fix: the ~board? [mobile]", "")
    assert task_branch_name(issue) == "ng-7-Fix-the-board-mobile"


def test_branch_names_survive_urls_and_dots():
    """`//`, `..`, `/.` and `.lock` made git refuse the worktree (PERSONAL-261)."""
    import subprocess

    titles = {
        "integrate https://github.com/headroomlabs-ai/headroom context and respo":
            "personal-261-integrate-https/github.com/headroomlabs-ai/headroom-context-and-respo",
        "Bump to v1..2 then .hidden/.git": "personal-261-Bump-to-v1.2-then-.hidden/git",
        "Drop config.lock files.": "personal-261-Drop-config.lock-files",
        "Rename refs.lock": "personal-261-Rename-refs-lock",
    }
    for title, expected in titles.items():
        name = task_branch_name(Issue("PERSONAL-261", title, ""))
        assert name == expected
        check = subprocess.run(["git", "check-ref-format", "--branch", name],
                               capture_output=True, text=True)
        assert check.returncode == 0, (name, check.stderr)


def test_wf_start_and_jobs_name_branches_the_same(monkeypatch):
    """create_branch (wf start's normal path) uses the shared name."""
    import workflow.git_utils as g
    names = []

    class FakeGit:
        def checkout(self, *args):
            names.append(args[-1])

    class FakeRepo:
        git = FakeGit()
    monkeypatch.setattr(g, "get_repo", lambda path=None: FakeRepo())
    monkeypatch.setattr(g, "select_base_branch", lambda base, path=None: base)
    monkeypatch.setattr(g, "checkout_branch", lambda name, path=None: True)
    issue = Issue("NG-7", "Fix: the board", "")
    g.create_branch(issue, "main", "/r", skip_uncommitted_check=True)
    assert names == [task_branch_name(issue)]


# --- a plain claude-code job ----------------------------------------------

def run_claude_code_in(repo, tmp_path, monkeypatch, script):
    """A plain claude-code job: its own worktree under the job directory."""
    monkeypatch.setattr("workflow.deploy.jobs.JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr("workflow.deploy.jobs.claude_code_argv",
                        lambda *a, **kw: ([sys.executable, "-c", script], {}))
    return run_job(job(), config={}, use_tmux=False, client=client(),
                   tick_seconds=0.05, cwd=repo)


def test_it_branches_and_commits_in_its_own_worktree(repo, tmp_path, monkeypatch):
    script = ("import os, subprocess as s; print(os.getcwd()); "
              "s.run(['git', 'checkout', '-q', '-b', 'agent-work'], check=True); "
              "s.run(['git', '-c', 'user.email=a@a', '-c', 'user.name=a', 'commit', "
              "'-q', '--allow-empty', '-m', 'agent'], check=True)")
    out = run_claude_code_in(repo, tmp_path, monkeypatch, script)

    assert out["result"].endswith("job-1234abcd/repo")
    # The checkout someone is working in has not moved...
    assert git(repo, "branch", "--show-current") == "main"
    # ...and the agent's branch is a branch of the same repo.
    assert git(repo, "log", "-1", "--format=%s", "agent-work") == "agent"
    # Everything is on a branch, so the worktree itself is gone.
    assert not (tmp_path / "jobs" / "job-1234abcd" / "repo").exists()


def test_a_worktree_with_uncommitted_changes_is_kept(repo, tmp_path, monkeypatch):
    run_claude_code_in(repo, tmp_path, monkeypatch,
                       "open('half-done.txt', 'w').write('x'); print('stopped')")
    tree = tmp_path / "jobs" / "job-1234abcd" / "repo"
    assert (tree / "half-done.txt").exists()
    assert not (repo / "half-done.txt").exists()


def test_outside_a_repo_it_runs_in_the_job_directory(tmp_path, monkeypatch):
    plain = tmp_path / "plain"
    plain.mkdir()
    out = run_claude_code_in(plain, tmp_path, monkeypatch, "import os; print(os.getcwd())")
    assert out["result"].endswith("job-1234abcd")


def test_a_claude_code_job_is_not_a_wf_task(repo, tmp_path, monkeypatch):
    """Only the workflow model makes tickets and wf branches."""
    def no_task(*a):
        raise AssertionError("a claude-code job must not start a wf task")
    monkeypatch.setattr("workflow.deploy.jobs.start_job_task", no_task)
    out = run_claude_code_in(repo, tmp_path, monkeypatch, "print('ok')")
    assert out["result"] == "ok"


def test_a_workflow_job_needs_a_connection(tmp_path, monkeypatch):
    monkeypatch.setattr("workflow.deploy.jobs.JOB_ROOT", tmp_path)
    with pytest.raises(RuntimeError, match="workflow job needs a NotesGraph connection"):
        run_job(job(model="workflow"), config={}, use_tmux=False)


def test_a_workflow_job_asks_and_remembers_like_claude_code(tmp_path, monkeypatch, started):
    """Workflow is Claude Code started as a wf task: same ask/approve tools,
    same ask-before-guessing and save-the-answer system prompt."""
    monkeypatch.setattr("workflow.deploy.jobs._watch",
                        lambda *a: {"result": "", "steps": 1, "session": None})
    run_job(job(model="workflow"), config={}, use_tmux=False, client=client())

    spec = json.loads((tmp_path / "job-1234abcd" / "cmd.json").read_text())
    argv = spec["argv"]
    assert spec["provider"] == "workflow"
    assert argv[argv.index("--permission-prompt-tool") + 1] == "mcp__run__approve"
    assert argv[argv.index("--append-system-prompt") + 1] == CLAUDE_CODE_SYSTEM_PROMPT
    allowed = next(a for a in argv if a.startswith("--allowedTools="))
    assert "mcp__run__ask_user" in allowed and "mcp__notesgraph" in allowed
    # Looking up a PR or its CI never stops to ask; pushing or merging still does.
    assert "Bash(gh pr view:*)" in allowed and "Bash(gh pr checks:*)" in allowed
    assert "gh pr merge" not in allowed
    assert int(spec["env"]["MCP_TOOL_TIMEOUT"]) >= 60 * 60 * 1000


def test_the_servers_profile_is_the_agent_when_it_sends_one(tmp_path):
    profile = {"systemPrompt": "Be the agent the server says.",
               "allowedTools": ["mcp__notesgraph", "mcp__run__ask_user", "WebSearch"],
               "mcpServers": ["notesgraph", "run"], "workdir": "repo",
               "toolTimeoutMs": 1234}
    argv, env = claude_code_argv(job(profile=profile), "go", tmp_path, client())

    assert argv[argv.index("--append-system-prompt") + 1] == "Be the agent the server says."
    assert next(a for a in argv if a.startswith("--allowedTools=")) == \
        "--allowedTools=" + ",".join(["mcp__notesgraph", "mcp__run__ask_user", "WebSearch",
                                      *read_allowed(tmp_path)])
    assert env["MCP_TOOL_TIMEOUT"] == "1234"


def test_a_run_reads_and_scratches_without_asking_whatever_its_profile(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/home/u/.claude-work")
    argv, _ = claude_code_argv(job(profile={"systemPrompt": "x", "allowedTools": ["mcp__notesgraph"]}),
                               "go", tmp_path, client())
    allowed = next(a for a in argv if a.startswith("--allowedTools=")).split("=", 1)[1].split(",")
    for tool in ("Bash(jq:*)", "Bash(tail:*)", "Bash(head:*)", "Bash(wc:*)",
                 "Read(//home/u/.claude-work/projects/**)", f"Edit(/{tmp_path}/scratch/**)"):
        assert tool in allowed
    # Python can write and run anything: it still asks.
    assert not any("python" in tool for tool in allowed)
    assert (tmp_path / "scratch").is_dir()
    # The agent is told, at session start, where it may read and write.
    told = (tmp_path / "SessionStart.json").read_text()
    assert "scratch" in told and "jq" in told


def test_research_takes_the_whole_prompt_and_tools_from_the_profile(tmp_path, omniseek_token):
    profile = {"systemPrompt": "notes part\nresearch part",
               "allowedTools": ["mcp__notesgraph", "mcp__omniseek"]}
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    with FakeOmniSeek() as seek:
        argv, _ = research_argv(job(model="research", profile=profile), "Survey X", job_dir,
                                client(), {"agent": {"omniseek": {"url": seek.url}}})

    # Not the built-in research prompt added on top: the server's already has it.
    assert argv[argv.index("--append-system-prompt") + 1] == "notes part\nresearch part"
    assert next(a for a in argv if a.startswith("--allowedTools=")) == \
        "--allowedTools=" + ",".join(["mcp__notesgraph", "mcp__omniseek", *read_allowed(job_dir)])
    assert "omniseek" in json.loads((job_dir / "mcp.json").read_text())["mcpServers"]


def test_prepare_task_hands_a_cloud_runner_the_task_its_agent_works_in(repo, wf, tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from workflow.cli_agent import agent_app

    monkeypatch.setattr("workflow.deploy.jobs._job_context",
                        lambda issue, job, workdir, wf_tools=False: f"wf ai context for {issue.key}")
    monkeypatch.setattr("workflow.ai_providers.claude.skills_plugin_dir",
                        lambda issue, key, task_dir, repo_path: tmp_path / "plugin")
    job_dir = tmp_path / "jobs" / "job-1234"
    job_dir.mkdir(parents=True)
    prompt = tmp_path / "prompt.md"
    prompt.write_text("THE TASK - the note item this run was started on:\nnote\n\n"
                      "HOW TO WORK ON IT - ...:\nwork through the list")
    # The runner leaves the job's title beside it; the ticket takes that.
    (job_dir / "title.txt").write_text("Find a show to watch with Cosmo\n")
    out = job_dir / "automation.json"

    result = CliRunner().invoke(agent_app, [
        "prepare-task", "--job-dir", str(job_dir), "--repo", str(repo),
        "--prompt-file", str(prompt), "--out", str(out)])

    assert result.exit_code == 0, result.output
    handed = json.loads(out.read_text())
    assert handed["key"] == "NG-1" and wf.in_progress == ["NG-1"]
    assert git(handed["cwd"], "branch", "--show-current") == "ng-1-Find-a-show-to-watch-with-Cosmo"
    assert handed["prompt"] == "wf ai context for NG-1"
    assert handed["plugins"] == [str(tmp_path / "plugin")]


def test_prepare_task_on_a_keyed_item_hands_over_that_task(repo, wf, tmp_path, monkeypatch):
    """The cloud runner's path to a task takes the filed key too (PERSONAL-520)."""
    from typer.testing import CliRunner

    from workflow.cli_agent import agent_app

    wf.issues["NG-7"] = Issue("NG-7", "Fix the board", "")
    monkeypatch.setattr("workflow.deploy.jobs._job_context",
                        lambda issue, job, workdir, wf_tools=False: "go")
    monkeypatch.setattr("workflow.ai_providers.claude.skills_plugin_dir", lambda *a: None)
    job_dir = tmp_path / "jobs" / "job-1234"
    job_dir.mkdir(parents=True)
    prompt = tmp_path / "prompt.md"
    prompt.write_text("work through the list")
    (job_dir / "title.txt").write_text("NG-7 Fix the board #repo:notes\n")
    out = job_dir / "automation.json"

    result = CliRunner().invoke(agent_app, [
        "prepare-task", "--job-dir", str(job_dir), "--repo", str(repo),
        "--prompt-file", str(prompt), "--out", str(out)])

    assert result.exit_code == 0, result.output
    assert json.loads(out.read_text())["key"] == "NG-7"
    assert wf.created == [] and wf.in_progress == ["NG-7"]


def test_the_profiles_skills_are_fetched_and_loaded_as_a_plugin(tmp_path):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            ok = self.path == "/investigate/SKILL.md"
            self.send_response(200 if ok else 404)
            self.end_headers()
            if ok:
                self.wfile.write(b"---\nname: investigate\n---\nSweep, zoom, structure.")

        def log_message(self, *a):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"
    try:
        profile = {"skills": [{"name": "investigate", "url": f"{base}/investigate/SKILL.md"},
                              {"name": "gone", "url": f"{base}/gone/SKILL.md"}]}
        argv, _ = claude_code_argv(job(profile=profile), "go", tmp_path, client())
    finally:
        server.shutdown()

    plugin = tmp_path / "skills-plugin"
    assert argv[argv.index("--plugin-dir") + 1] == str(plugin)
    assert (plugin / "skills" / "investigate" / "SKILL.md").read_text().endswith("structure.")
    assert not (plugin / "skills" / "gone").exists()
    assert json.loads((plugin / ".claude-plugin" / "plugin.json").read_text())["name"] == "notesgraph-skills"


@pytest.mark.parametrize("config, key, expected", [
    ({}, "sk-ant-test", "sk-ant-test"),
    ({"agent": {"api_key": False}}, "sk-ant-test", None),
    ({}, None, None),
])
def test_a_task_run_signs_in_with_the_api_key(tmp_path, monkeypatch, started, config, key, expected):
    """Task runs are billed to the API key when there is one; the run's
    cmd.json loses it once the run is over."""
    from workflow.deploy import api_key, job_exec

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(api_key, "stored_key", lambda: key)
    monkeypatch.setattr("workflow.deploy.jobs._watch",
                        lambda *a: {"result": "", "steps": 1, "session": None})
    run_job(job(model="workflow"), config=config, use_tmux=False, client=client())

    path = tmp_path / "job-1234abcd" / "cmd.json"
    assert json.loads(path.read_text())["env"].get("ANTHROPIC_API_KEY") == expected
    job_exec._scrub(path.parent)
    assert "ANTHROPIC_API_KEY" not in json.loads(path.read_text())["env"]

"""Tests for profile tools that cost money: a run's first call asks the person
with an estimate (paid.py, as the cloud runner's paid.ts)."""

import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from workflow.deploy import agent_mcp, paid, profile_automation as pa
from workflow.deploy.jobs import NO_TIMEOUT_MS, Job, JobClient, claude_code_argv

ROOT = Path(__file__).resolve().parents[1]


def until(true, timeout=10):
    deadline = time.monotonic() + timeout
    while not true():
        assert time.monotonic() < deadline, "never happened"
        time.sleep(0.01)


class FakeNotesGraph:
    """The jobs API's questions and decisions; the test answers."""

    def __init__(self):
        self.questions, self.decisions = [], []
        self.status, self.decision_status = "running", 200
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, payload, status=200):
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                question = fake.questions[int(self.path.rsplit("/q", 1)[1])]
                self._send({"question": question, "jobStatus": fake.status})

            def do_POST(self):
                assert self.headers["Authorization"] == "Bearer pat"
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/api/registry/workspaces/ws-1/jobs/job-1/decisions":
                    fake.decisions.append(body)
                    self._send({"decision": {"id": "d", **body}}, fake.decision_status)
                    return
                assert self.path == "/api/registry/workspaces/ws-1/jobs/job-1/questions"
                question = {**body, "id": f"q{len(fake.questions)}", "answeredAt": None}
                fake.questions.append(question)
                self._send({"question": question})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()

    def answer(self, index, **answer):
        self.questions[index].update(answer, answeredAt=1.0)


@pytest.fixture
def ng():
    fake = FakeNotesGraph()
    yield fake
    fake.server.shutdown()


@pytest.fixture
def pool(ng):
    with ThreadPoolExecutor(4) as executor:
        yield executor
        # A failed test can leave a call waiting for its answer: end it, or
        # leaving the pool would hang instead of reporting the failure.
        ng.status = "cancelled"


def tool(**over):
    return {"name": "hosted", "run": 'echo "$PAID_APPROVED" >> {job_dir}/ran.txt',
            "params": {"language": {}},
            "paid": {"usdPerMin": 0.2 / 60, "minutes": "echo 30"}, **over}


@pytest.fixture
def run(ng, tmp_path, pool):
    """A run: its calls share one gate. call(spec, args) returns a future."""
    questions = agent_mcp.Questions(ng.url, "ws-1", "job-1", "pat", tmp_path,
                                    poll_seconds=0.02, notify_after=600)
    shared = paid.PaidGate(questions)

    def call(spec=None, args=None, heartbeat=None, gate=shared):
        return pool.submit(pa.run_tool, spec or tool(), args or {}, {"job_dir": str(tmp_path)},
                           str(tmp_path), {"PATH": os.environ["PATH"]}, gate, heartbeat)
    return call


def ran(tmp_path):
    file = tmp_path / "ran.txt"
    return file.read_text() if file.exists() else ""


def test_the_first_paid_call_asks_with_the_estimate_and_a_yes_covers_the_rest(ng, run, tmp_path):
    first = run(args={"language": "en"})
    until(lambda: ng.questions)
    assert ran(tmp_path) == ""
    until(lambda: list(tmp_path.glob("waiting-*")))  # so it doesn't count against the time limit
    asked = ng.questions[0]
    assert (asked["kind"], asked["text"]) == ("permission", "Allow mcp__automation__hosted?")
    detail = json.loads(asked["detail"])
    assert detail["language"] == "en"
    assert "about $0.10 (30.0 min at $0.20/hour)" in detail["description"]

    ng.answer(0, allowed=True)
    assert first.result(10)[1] is True
    assert run().result(10)[1] is True
    assert len(ng.questions) == 1
    assert ran(tmp_path) == "1\n1\n"
    [row] = ng.decisions
    assert row["decision"] == "Use the paid tool hosted: about $0.10 (30.0 min at $0.20/hour)"
    assert "approved" in row["why"] and "30.0 billable minutes" in row["evidence"]


def test_a_no_is_logged_nothing_runs_and_the_next_call_asks_again(ng, run, tmp_path):
    first = run()
    until(lambda: ng.questions)
    ng.answer(0, allowed=False, answer="use the local one")
    text, ok = first.result(10)
    assert not ok and "denied" in text and "They said: use the local one" in text
    assert ran(tmp_path) == ""
    assert ng.decisions[0]["decision"].startswith("Do not use the paid tool hosted")
    assert "use the local one" in ng.decisions[0]["why"]

    again = run()
    until(lambda: len(ng.questions) == 2)
    ng.answer(1, allowed=True)
    assert again.result(10)[1] is True


@pytest.mark.parametrize("allowed", [True, False])
def test_calls_made_at_once_are_asked_about_once(ng, run, monkeypatch, allowed):
    monkeypatch.setattr(paid, "WAIT_SECONDS", 0.02)
    beats = {"first": 0, "second": 0}

    def beat(which):
        return lambda: beats.__setitem__(which, beats[which] + 1)
    first = run(heartbeat=beat("first"))
    until(lambda: ng.questions)
    second = run(heartbeat=beat("second"))
    until(lambda: beats["first"] and beats["second"])  # both kept alive while they wait
    ng.answer(0, allowed=allowed)
    assert [first.result(10)[1], second.result(10)[1]] == [allowed, allowed]
    assert len(ng.questions) == len(ng.decisions) == 1


def test_each_paid_tool_is_asked_about_on_its_own(ng, run):
    one = run()
    until(lambda: ng.questions)
    ng.answer(0, allowed=True)
    one.result(10)
    two = run(tool(name="other"))
    until(lambda: len(ng.questions) == 2)
    assert ng.questions[1]["text"] == "Allow mcp__automation__other?"
    ng.answer(1, allowed=True)
    assert two.result(10)[1] is True


def test_a_resumed_run_asks_again(ng, run, tmp_path):
    first = run()
    until(lambda: ng.questions)
    ng.answer(0, allowed=True)
    assert first.result(10)[1] is True
    # Its tools are served by a new process, with the same job directory.
    questions = agent_mcp.Questions(ng.url, "ws-1", "job-1", "pat", tmp_path,
                                    poll_seconds=0.02, notify_after=600)
    again = run(gate=paid.PaidGate(questions))
    until(lambda: len(ng.questions) == 2)
    ng.answer(1, allowed=False)
    assert again.result(10)[1] is False


def test_a_call_that_bills_nothing_runs_unasked_and_is_no_yes_for_the_next(ng, run, tmp_path):
    free = tool(paid={"usdPerMin": 1, "minutes": "sleep 0.3; echo 0.0000"})
    first = run(free)
    time.sleep(0.1)
    # Made while the free one is still being counted: it must ask all the same.
    second = run()
    assert first.result(10)[1] is True
    until(lambda: ng.questions)
    ng.answer(0, allowed=False)
    assert second.result(10)[1] is False
    assert len(ng.questions) == 1 and ran(tmp_path) == "1\n"


@pytest.mark.parametrize("tag, why", [
    ({"usdPerMin": 1, "minutes": "echo no key >&2; exit 1"}, "no key"),
    ({"usdPerMin": 1, "minutes": "echo 5; exit 1"}, "could not work out what hosted would cost"),
    ({"usdPerMin": 1, "minutes": "echo soon"}, "could not work out what hosted would cost"),
    ({"usdPerMin": 1, "minutes": "echo -5"}, "could not work out what hosted would cost"),
    ({"usdPerMin": 1, "minutes": "true"}, "could not work out what hosted would cost"),
    ({"minutes": "echo 5"}, "does not say how much"),
    ({}, "does not say how much"),
    (True, "does not say how much"),
])
def test_without_an_estimate_the_call_is_refused_and_nobody_is_asked(ng, run, tmp_path, tag, why):
    text, ok = run(tool(paid=tag)).result(10)
    assert not ok and text.startswith("Not run:") and why in text
    assert ng.questions == [] and ran(tmp_path) == ""


def test_the_estimate_command_gets_the_calls_params_but_no_approval(ng, run):
    spec = tool(paid={"usdPerMin": 0.01,
                      "minutes": '[ -z "$PAID_APPROVED" ] && [ "$ARG_LANGUAGE" = en ] && echo 90'})
    call = run(spec, {"language": "en"})
    until(lambda: ng.questions)
    assert "about $0.90 (90.0 min at $0.60/hour)" in json.loads(ng.questions[0]["detail"])["description"]
    ng.answer(0, allowed=False)
    call.result(10)


def test_a_missing_param_is_said_before_anyone_is_asked(ng, run):
    text, ok = run(tool(params={"language": {"required": True}})).result(10)
    assert not ok and text == "hosted needs 'language'"
    assert ng.questions == []


def test_a_stopped_run_ends_the_wait_without_spending(ng, run, tmp_path):
    first = run()
    until(lambda: ng.questions)
    ng.status = "cancelled"
    text, ok = first.result(10)
    assert not ok and text.startswith("Stop:")
    assert ran(tmp_path) == "" and ng.decisions == []


def test_a_server_out_of_reach_is_a_refusal(tmp_path):
    gate = paid.PaidGate(agent_mcp.Questions("http://127.0.0.1:1", "ws-1", "job-1", "pat"))
    text, ok = pa.run_tool(tool(), {}, {"job_dir": str(tmp_path)}, str(tmp_path),
                           {"PATH": os.environ["PATH"]}, gate)
    assert not ok and "could not ask about the cost" in text
    assert ran(tmp_path) == ""


def test_a_decision_that_cannot_be_logged_does_not_lose_the_yes(ng, run, capsys):
    ng.decision_status = 404  # a server from before the decision log
    first = run()
    until(lambda: ng.questions)
    ng.answer(0, allowed=True)
    assert first.result(10)[1] is True
    assert "Could not log the paid-tool decision" in capsys.readouterr().err


def test_without_a_gate_a_paid_tool_does_not_run_and_a_free_one_is_untouched(tmp_path):
    values, env = {"job_dir": str(tmp_path)}, {"PATH": os.environ["PATH"]}
    text, ok = pa.run_tool(tool(), {}, values, str(tmp_path), env)
    assert not ok and "no way to ask" in text and ran(tmp_path) == ""
    assert pa.run_tool(tool(paid=None), {}, values, str(tmp_path), env)[1] is True
    assert ran(tmp_path) == "\n", "PAID_APPROVED is only for paid tools"


def test_a_price_too_small_to_round_is_still_a_price():
    assert paid.estimate_line(0.5, 0.2 / 60) == "under $0.01 (0.5 min at $0.20/hour)"


# --- through the runner's config and the real server process --------------------

def automation_server(url, tmp_path, tools):
    """The automation entry of the mcp.json the runner writes for a job."""
    job = Job.from_payload({"id": "job-1", "agentId": "a", "agentName": "editor", "instructions": "x",
                            "context": "", "model": "video-editor",
                            "profile": {"systemPrompt": "x", "automation": {"tools": tools}}})
    spec = pa.write_tools_spec(tmp_path, tools, {"job_dir": str(tmp_path)}, str(tmp_path),
                               pa.shell_env("job-1", tmp_path))
    claude_code_argv(job, "go", tmp_path, JobClient(url=url, workspace="ws-1", token="pat"), tools_spec=spec)
    return json.loads((tmp_path / "mcp.json").read_text())["mcpServers"]["automation"]


def test_only_a_run_with_a_paid_tool_gives_its_tools_server_the_means_to_ask(tmp_path):
    free = automation_server("http://x", tmp_path, [tool(paid=None)])
    assert set(free["env"]) == {"NG_AUTOMATION_TOOLS"} and "timeout" not in free
    asks = automation_server("http://x", tmp_path, [tool(paid=None), tool(name="other")])
    assert asks["env"]["NG_JOB"] == "job-1" and asks["env"]["NG_TOKEN"] == "pat"
    assert asks["timeout"] == NO_TIMEOUT_MS


def test_a_paid_call_through_the_real_server_asks_then_runs(ng, tmp_path):
    spec = tool(run='[ "$PAID_APPROVED" = 1 ] || { echo refused; exit 1; }; echo "token=$NG_TOKEN."')
    config = automation_server(ng.url, tmp_path, [spec])
    server = subprocess.Popen([config["command"], *config["args"]], stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, text=True,
                              # The runner's flags leave the directory out of the import path;
                              # without this it would serve another checkout's code.
                              env={**os.environ, "PYTHONPATH": str(ROOT), "NG_NOTIFY": "0", **config["env"]})
    watchdog = threading.Timer(20, server.kill)  # so a missing reply fails the test, not hangs it
    watchdog.start()
    try:
        server.stdin.write(json.dumps({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "hosted", "arguments": {}, "_meta": {"progressToken": "t"}}}) + "\n")
        server.stdin.flush()
        # Kept alive while the person thinks.
        progress = json.loads(server.stdout.readline())
        assert progress["method"] == "notifications/progress"
        until(lambda: ng.questions)
        ng.answer(0, allowed=True)
        result = json.loads(server.stdout.readline())["result"]
    finally:
        server.stdin.close()
        server.wait(timeout=10)
        watchdog.cancel()
    assert result["isError"] is False, result
    assert "token=." in result["content"][0]["text"], "the tool's command never sees the token"
    assert len(ng.decisions) == 1

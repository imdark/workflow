"""Suspending a run that waits for a person, and going on with the answer.

Real processes, files and git, with a scripted stand-in for Claude that
speaks its stream-json; NotesGraph is a fake client. The real CLI is driven
by tests/integration/measure_suspended_run.py, by hand.
"""

import io
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from workflow.deploy import agent_mcp, approval_gate, checkpoint, job_exec, jobs, push_guard, suspend
from workflow.deploy.jobs import Job, JobCancelled, JobClient, RunSuspended, run_job, serve
from workflow.deploy.registry.notesgraph import NotesGraphError

QUESTION = {"id": "q1", "kind": "question", "text": "Who is Cosmo?", "askedAt": 0}
PERMISSION = {"id": "q1", "kind": "permission", "text": "Allow Bash?", "askedAt": 0,
              "tool": {"name": "Bash", "input": {"command": "make x", "description": "Make it"}}}
PUSH = {"id": "q1", "kind": "question", "text": "This push changes CI\nPush it?", "askedAt": 0,
        "approveWith": push_guard.APPROVE, "approvals": ["ci.yml abc"]}


def ask_file(job_dir, question=QUESTION, asked_at=0.0):
    suspend.write_owner_only(job_dir / f"waiting-{question['id']}", {**question, "askedAt": asked_at})


# --- when a run is suspended ------------------------------------------------------

class Proc:
    """A process that only has an input; `answers` replies to spend requests."""

    def __init__(self):
        self.stdin, self.pid, self.killed = io.StringIO(), 0, False


@pytest.fixture
def talk(tmp_path, monkeypatch):
    made = suspend.ClaudeTalk(tmp_path, 60, clock=lambda: 100.0)
    made.proc = Proc()

    def kill_tree(proc, still):
        proc.killed = still()
        return proc.killed
    monkeypatch.setattr(suspend, "kill_tree", kill_tree)
    monkeypatch.setattr(made, "spent", lambda: {"costUsd": 0.5, "tokens": 9})
    return made


def feed(talk, *events):
    for event in events:
        talk.feed(json.dumps(event))


def calls(*ids, parent=None):
    return {"type": "assistant", "parent_tool_use_id": parent,
            "message": {"id": f"m-{ids[0]}", "content": [{"type": "tool_use", "id": i} for i in ids]}}


def returned(id):
    return {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": id}]}}


def test_a_question_past_the_limit_suspends_with_the_spend_read_first(talk, tmp_path):
    ask_file(tmp_path)
    feed(talk, calls("ask"))
    assert talk._maybe_suspend()
    assert talk.proc.killed and talk.question["id"] == "q1"
    assert talk.spent_at_end == {"costUsd": 0.5, "tokens": 9}


def test_a_question_within_the_limit_is_left_waiting(talk, tmp_path):
    ask_file(tmp_path, asked_at=41.0)
    feed(talk, calls("ask"))
    assert not talk._maybe_suspend() and not talk.proc.killed


def test_a_run_with_no_question_is_never_suspended(talk):
    feed(talk, calls("a long build"))
    assert not talk._maybe_suspend()


def test_another_open_call_puts_it_off(talk, tmp_path):
    ask_file(tmp_path)
    feed(talk, calls("ask", "build"))
    assert not talk._maybe_suspend()
    feed(talk, returned("build"))
    assert talk._maybe_suspend()


def test_a_subagents_question_puts_it_off(talk, tmp_path):
    # Its own call is open, and so is the Agent call that started it.
    ask_file(tmp_path)
    feed(talk, calls("agent"), calls("ask", parent="agent"))
    assert not talk._maybe_suspend()


def test_a_background_task_puts_it_off_until_it_ends(talk, tmp_path):
    ask_file(tmp_path)
    changed = {"type": "system", "subtype": "background_tasks_changed"}
    feed(talk, calls("ask"), {**changed, "tasks": [{"id": "b1"}]})
    assert not talk._maybe_suspend()
    feed(talk, {**changed, "tasks": []})
    assert talk._maybe_suspend()


def test_two_questions_at_once_put_it_off(talk, tmp_path):
    ask_file(tmp_path)
    ask_file(tmp_path, {**QUESTION, "id": "q2"})
    feed(talk, calls("ask"))
    assert not talk._maybe_suspend()


def test_an_answer_while_the_spend_is_read_calls_it_off(talk, tmp_path, monkeypatch):
    ask_file(tmp_path)
    feed(talk, calls("ask"))
    monkeypatch.setattr(talk, "spent", lambda: (tmp_path / "waiting-q1").unlink())
    assert not talk._maybe_suspend() and not talk.proc.killed and talk.question is None


def test_an_answer_while_its_processes_are_listed_leaves_it_running(tmp_path, monkeypatch):
    proc = subprocess.Popen([sys.executable, "-c", "import sys; print(sys.stdin.readline())"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    talk = suspend.ClaudeTalk(tmp_path, 60)
    talk.proc = proc
    monkeypatch.setattr(talk, "spent", lambda: None)
    ask_file(tmp_path)
    feed(talk, calls("ask"))
    monkeypatch.setattr(suspend, "descendants",
                        lambda pid: (tmp_path / "waiting-q1").unlink() or [])
    try:
        assert not talk._maybe_suspend() and talk.question is None
        assert proc.communicate("the answer\n", timeout=10)[0].strip() == "the answer"
        assert proc.returncode == 0
    finally:
        proc.kill()


def test_the_input_closes_at_the_runs_own_result(talk):
    feed(talk, {"type": "result", "parent_tool_use_id": "agent"})
    assert not talk.proc.stdin.closed
    feed(talk, {"type": "result"})
    assert talk.proc.stdin.closed


def test_a_cli_that_never_says_its_spend_does_not_hold_the_run(tmp_path):
    talk = suspend.ClaudeTalk(tmp_path, 60)
    talk.proc = Proc()
    assert talk.spent(timeout=0.05) is None
    request = json.loads(talk.proc.stdin.getvalue())
    assert request["request"] == {"subtype": "get_usage", "skip_behaviors": True}


def test_killing_takes_what_claude_started_with_it(tmp_path):
    pid_file = tmp_path / "pid"
    proc = subprocess.Popen(["sh", "-c", f"sleep 60 & echo $! > {pid_file}; wait"])
    deadline = time.time() + 10
    while not (pid_file.exists() and pid_file.read_text().strip()) and time.time() < deadline:
        time.sleep(0.02)
    child = int(pid_file.read_text())
    suspend.kill_tree(proc)
    assert proc.wait(5) == -9
    while time.time() < deadline:
        try:
            os.kill(child, 0)
        except ProcessLookupError:
            return
        time.sleep(0.02)
    pytest.fail("its child is still running")


# --- what the agent is told ---------------------------------------------------------

def test_the_answer_comes_with_its_question():
    note = suspend.resume_prompt({"question": QUESTION, "suspendedAt": 0},
                                 {"answer": "My son, 7"}, now=2 * 3600)
    assert "2 hours" in note and "Who is Cosmo?" in note and "My son, 7" in note


def test_an_allowed_call_is_to_be_made_again_and_a_denied_one_is_not():
    allowed = suspend.answer_note(PERMISSION, {"allowed": True})
    assert "make x" in allowed and "has not run" in allowed and "make the same call" in allowed
    denied = suspend.answer_note(PERMISSION, {"allowed": False, "answer": "use make y"})
    assert "denied" in denied and "use make y" in denied and "same call" not in denied


def test_a_push_goes_ahead_only_on_the_approving_answer():
    assert "make the same call" in suspend.answer_note(PUSH, {"answer": push_guard.APPROVE})
    refused = suspend.answer_note(PUSH, {"answer": "Drop the CI change"})
    assert "did not approve" in refused and "Drop the CI change" in refused
    assert not suspend.approved(PUSH, {"answer": "Drop the CI change", "allowed": True})


def test_a_question_that_is_gone_is_said_to_be():
    assert "ask again" in suspend.resume_prompt({"question": QUESTION, "suspendedAt": 0}, None)


# --- the call allowed meanwhile -------------------------------------------------------

class Asks(agent_mcp.Questions):
    """Questions that deny whatever really gets asked, and count it."""

    def __init__(self, job_dir):
        super().__init__("http://ng", "ws", "job1", "t", job_dir)
        self.asked = []

    def ask(self, kind, text, *args, **kw):
        self.asked.append(kw.get("waiting"))
        return {"allowed": False}


def approve(questions, name, tool_input):
    out = agent_mcp.call_tool(questions, "approve", {"tool_name": name, "input": tool_input})
    return json.loads(out["content"][0]["text"])["behavior"]


def test_the_allowed_call_goes_through_once(tmp_path):
    questions = Asks(tmp_path)
    suspend.write_owner_only(tmp_path / suspend.GRANTED_FILE, PERMISSION["tool"])
    # Another command is asked about, and does not use the permission up.
    assert approve(questions, "Bash", {"command": "rm -rf x"}) == "deny"
    assert approve(questions, "Write", {"command": "make x"}) == "deny"
    # The model may describe the same command in other words.
    assert approve(questions, "Bash", {"command": "make x", "description": "Again"}) == "allow"
    assert approve(questions, "Bash", {"command": "make x"}) == "deny"
    assert len(questions.asked) == 3
    assert questions.asked[0] == {"tool": {"name": "Bash", "input": {"command": "rm -rf x"}}}


def test_a_waiting_question_leaves_what_a_suspension_needs(tmp_path, monkeypatch):
    questions = agent_mcp.Questions("http://ng", "ws", "job1", "t", tmp_path, poll_seconds=0.01)
    seen = []

    def request(method, url, payload=None, retry=True):
        if method == "POST":
            return {"question": {"id": "q1"}}
        path = tmp_path / "waiting-q1"
        seen.append((suspend.waiting(tmp_path), path.stat().st_mode & 0o777))
        return {"question": {"id": "q1", "answeredAt": "now", "allowed": True}, "jobStatus": "running"}
    monkeypatch.setattr(questions, "_request", request)
    monkeypatch.setenv("NG_NOTIFY", "0")
    questions.ask("permission", "Allow Bash?", waiting={"tool": PERMISSION["tool"]})
    (left,), mode = seen[0]
    assert left["id"] == "q1" and left["tool"] == PERMISSION["tool"]
    assert abs(left["askedAt"] - time.time()) < 30
    assert mode == 0o600, "a call's input can hold anything"
    assert suspend.waiting(tmp_path) == []


def test_an_approved_push_is_added_to_what_was_approved_before(tmp_path):
    push_guard.approve(tmp_path, ["a.yml 1"])
    jobs._let_through(tmp_path, {"question": PUSH}, {"answer": push_guard.APPROVE})
    assert json.loads((tmp_path / push_guard.APPROVED_FILE).read_text()) == ["a.yml 1", "ci.yml abc"]


@pytest.mark.parametrize("question, answer", [
    (PUSH, {"answer": "no"}), (PERMISSION, {"allowed": False}), (PERMISSION, None),
    (QUESTION, {"answer": "yes", "allowed": True})])
def test_nothing_is_let_through_that_was_not_allowed(tmp_path, question, answer):
    jobs._let_through(tmp_path, {"question": question}, answer)
    assert not (tmp_path / suspend.GRANTED_FILE).exists()
    assert not (tmp_path / push_guard.APPROVED_FILE).exists()


GATES = [{"tool": "mcp__automation__render", "answer": "Approve"}]


@pytest.mark.parametrize("question, opens", [
    (QUESTION, True), ({**QUESTION, "to": "user"}, True),
    # Another agent's answer is not the person's approval.
    ({**QUESTION, "to": "critic"}, False),
    (PERMISSION, False), (PUSH, False)])
def test_an_approval_given_meanwhile_opens_the_profiles_gate(tmp_path, question, opens):
    jobs._let_through(tmp_path, {"question": question}, {"answer": "Approve"})
    assert (approval_gate.refusal(GATES[0]["tool"], GATES, tmp_path) is None) == opens


def test_ask_user_leaves_whom_it_asked_for_the_gate(tmp_path, monkeypatch):
    questions, seen = agent_mcp.Questions("http://ng", "ws", "job1", "t", job_dir=tmp_path), []
    monkeypatch.setattr(questions, "ask", lambda *a, **kw: seen.append(kw["waiting"]) or {"answer": "x"})
    for to in ({}, {"to": "critic"}):
        agent_mcp.call_tool(questions, "ask_user", {"question": "Go?", **to})
    assert seen == [None, {"to": "critic"}]


# --- what it spent ------------------------------------------------------------------

def result(cost, turns, tokens):
    return json.dumps({"type": "result", "subtype": "success", "result": "ok", "num_turns": turns,
                       "total_cost_usd": cost, "modelUsage": {"m": {"inputTokens": tokens}}})


def test_steps_and_spend_go_on_from_before():
    run = job_exec.Narrator(io.StringIO(), io.StringIO(),
                            before={"steps": 4, "costUsd": 0.5, "tokens": 100})
    run.counted({"costUsd": 0, "tokens": 0})
    run.feed(result(0.25, 2, 30))
    assert (run.steps, run.cost, run.tokens) == (6, 0.75, 130)


def test_what_the_resumed_session_already_counts_is_not_counted_twice():
    run = job_exec.Narrator(io.StringIO(), io.StringIO(),
                            before={"steps": 4, "costUsd": 0.5, "tokens": 100})
    run.counted({"costUsd": 0.5, "tokens": 100})
    run.feed(result(0.75, 2, 130))
    assert (run.cost, run.tokens) == (0.75, 130)


# --- the whole of it, with a stand-in for Claude ---------------------------------------

CLAUDE = r"""
import json, os, sys, time
from pathlib import Path
job_dir = Path(sys.argv[1])
def emit(e): print(json.dumps(e), flush=True)
def read(): return json.loads(sys.stdin.readline())
def usage(request, cost):
    emit({"type": "control_response", "response": {"subtype": "success",
          "request_id": request["request_id"], "response": {"session": {
              "total_cost_usd": cost, "model_usage": {"m": {"inputTokens": int(cost * 100)}}}}}})
resumed = "--resume" in sys.argv
message = read()
while message["type"] == "control_request":
    usage(message, 0)
    message = read()
emit({"type": "system", "subtype": "init", "model": "m", "cwd": os.getcwd(), "session_id": "s-1"})
transcript = Path(os.environ["CLAUDE_CONFIG_DIR"]) / "projects" / "slug" / "s-1.jsonl"
transcript.parent.mkdir(parents=True, exist_ok=True)
with open(transcript, "a") as f:
    f.write(json.dumps({"type": "user", "message": message["message"]}) + "\n")
def answer():
    emit({"type": "assistant", "message": {"id": "m9", "content": [{"type": "text", "text": "done"}]}})
    granted = job_dir / "granted.json"
    emit({"type": "result", "subtype": "success", "num_turns": 1, "total_cost_usd": 0.25,
          "modelUsage": {"m": {"inputTokens": 25}}, "result": json.dumps({
              "told": message["message"]["content"], "cwd": os.getcwd(), "resumed": resumed,
              "granted": json.loads(granted.read_text()) if granted.exists() else None})})
    sys.stdin.read()  # until its input is closed, as the CLI does
if resumed or "closed for" in message["message"]["content"] or "lost" in message["message"]["content"]:
    answer()
    sys.exit()
Path("work.txt").write_text("half")
emit({"type": "assistant", "message": {"id": "m1", "content": [{"type": "text", "text": "hm"}]}})
emit({"type": "assistant", "message": {"id": "m1", "content": [
    {"type": "tool_use", "id": "t1", "name": "ask", "input": {}}]}})
(job_dir / "waiting-q1").write_text(json.dumps(
    {**json.loads((job_dir / "question").read_text()), "askedAt": time.time()}))
usage(read(), 0.5)
time.sleep(60)
"""


class Server(JobClient):
    """The jobs API as one suspended run meets it."""

    def __init__(self, answer=None):
        super().__init__("http://ng", "ws", token="t")
        self.answer, self.queue = answer, []
        self.calls, self.status, self.suspended = [], "running", None
        self.question_error = None

    def report(self, job_id, **fields):
        self.calls.append(("report", fields))
        return {"status": self.status}

    def claim(self, device_key, runner_id):
        return Job.from_payload(self.queue.pop(0)) if self.queue else None

    def suspend(self, job_id, question_id):
        self.calls.append(("suspend", question_id))
        return self.suspended or {"suspended": True, "jobStatus": "running"}

    def question(self, job_id, question_id):
        if self.question_error:
            raise self.question_error
        return {"id": question_id, **(self.answer or {})}

    def get_job(self, job_id):
        return {"id": job_id, "status": self.status}

    def upload_checkpoint(self, *args, **kw):
        return {}


def refusal(status, said=""):
    error = NotesGraphError(f"GET /api/registry/x failed: {status} {said}")
    error.status = status
    return error


def job_payload(**fields):
    return {"id": "job1", "model": "claude-code", "instructions": "Do it", "agentName": "a",
            "suspendAfterMs": 0, **fields}


@pytest.fixture
def device(tmp_path, monkeypatch):
    """This device, its agent a stand-in that asks `question` and waits;
    returns (run, job_dir, argvs)."""
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    for args in (["init", "-q", "-b", "main"],
                 ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "--allow-empty",
                  "-m", "start"]):
        subprocess.run(["git", "-C", str(checkout), *args], check=True)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setattr(jobs, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(jobs, "load_agent_rules", lambda client, scope=None: "")
    script, job_dir, argvs = tmp_path / "claude.py", tmp_path / "jobs" / "job1", []
    script.write_text(CLAUDE)
    job_dir.mkdir(parents=True)
    (job_dir / "question").write_text(json.dumps(QUESTION))

    def argv(job, prompt, job_dir, client, **kw):
        argvs.append({"cap": job.max_cost_usd, "resume": kw.get("resume")})
        resume = ["--resume", kw["resume"]] if kw.get("resume") else []
        return [sys.executable, str(script), str(job_dir), *resume, prompt], {}
    monkeypatch.setattr(jobs, "claude_code_argv", argv)

    def run(server, on_tick=None, **fields):
        return run_job(Job.from_payload(job_payload(**fields)), config={}, use_tmux=False,
                       client=server, cwd=checkout, on_tick=on_tick, tick_seconds=0.05)

    started, launch = [], jobs._launch

    def launch_noted(job_dir, session):
        started.append(launch(job_dir, session))
        return started[-1]
    monkeypatch.setattr(jobs, "_launch", launch_noted)
    yield run, job_dir, argvs
    # A test that failed or was broken off can leave its run going for good.
    for proc in started:
        if proc.poll() is None:
            suspend.kill_tree(proc)
            proc.wait()


def suspended_once(run, **fields):
    with pytest.raises(RunSuspended) as waiting:
        run(Server(), **fields)
    assert waiting.value.question_id == "q1"


def test_a_waiting_run_is_suspended_and_goes_on_where_it_was(device):
    run, job_dir, argvs = device
    suspended_once(run, maxCostUsd=2)
    saved = json.loads((job_dir / suspend.SUSPENDED_FILE).read_text())
    # One message in two events is one turn; the spend is the CLI's own count.
    assert {k: saved["before"][k] for k in ("steps", "costUsd", "tokens")} == {
        "steps": 1, "costUsd": 0.5, "tokens": 50}
    assert not (job_dir / "exit_code").exists() and not list(job_dir.glob("waiting-*"))
    assert not (job_dir / "mcp.json").exists(), "it holds the token"
    assert (job_dir / "repo" / "work.txt").exists()

    out = run(Server({"answeredAt": "now", "answer": "My son, 7"}), maxCostUsd=2)
    said = json.loads(out["result"])
    assert said["resumed"] and "My son, 7" in said["told"]
    assert said["cwd"] == str((job_dir / "repo").resolve())
    assert argvs[1]["resume"] == "s-1"
    assert argvs[1]["cap"] == 1.5, "what is left of the run's cap"
    assert (out["steps"], out["usage"]) == (2, {"costUsd": 0.75, "tokens": 75})
    assert "work.txt" in [s["path"] for s in out["changes"]["git"]["stat"]]
    assert not (job_dir / suspend.SUSPENDED_FILE).exists()


def test_a_call_allowed_meanwhile_is_there_for_the_resumed_run_and_gone_after(device):
    run, job_dir, _ = device
    (job_dir / "question").write_text(json.dumps(PERMISSION))
    suspended_once(run)
    out = run(Server({"answeredAt": "now", "allowed": True}))
    assert json.loads(out["result"])["granted"] == PERMISSION["tool"]
    assert not (job_dir / suspend.GRANTED_FILE).exists()


def test_a_run_claimed_before_its_answer_is_given_back_untouched(device):
    run, job_dir, argvs = device
    suspended_once(run)
    kept = (job_dir / suspend.SUSPENDED_FILE).read_text()
    for error in (None, refusal(500), refusal(404, '{"error":"Registry API is not enabled"}')):
        server = Server()
        server.question_error = error
        with pytest.raises(RunSuspended):
            run(server)
    assert len(argvs) == 1, "Claude was not started again"
    assert (job_dir / suspend.SUSPENDED_FILE).read_text() == kept


def test_a_run_whose_question_is_gone_goes_on_without_an_answer(device):
    run, _, _ = device
    suspended_once(run)
    server = Server()
    server.question_error = refusal(404, """{"error":"No question 'q1' on job 'job1'"}""")
    assert "ask again" in json.loads(run(server)["result"])["told"]


def test_a_lost_session_starts_over_with_the_answer(device, tmp_path):
    run, job_dir, argvs = device
    suspended_once(run)
    (tmp_path / "claude" / "projects" / "slug" / "s-1.jsonl").unlink()
    for copy in (job_dir / "checkpoint").glob("session.jsonl"):
        copy.unlink()
    out = run(Server({"answeredAt": "now", "answer": "My son, 7"}))
    told = json.loads(out["result"])["told"]
    assert argvs[1]["resume"] is None
    assert "Do it" in told and "My son, 7" in told
    assert out["usage"]["costUsd"] == 0.75, "the first go still counts"


def cut_off(run, job_dir, server, heard, **fields):
    """A go that the runner dies in, as its daemon threads do: nothing after
    the launch runs. Returns its cmd.json. `heard`: Claude had read its prompt."""
    seen, launched = [], threading.Event()

    def watch(job, job_dir, *args):
        seen.append(json.loads((job_dir / "cmd.json").read_text()))
        launched.set()
        threading.Event().wait()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(jobs, "_watch", watch)
        threading.Thread(target=run, args=(server,), kwargs=fields, daemon=True).start()
        assert launched.wait(10)
    (cmd,) = seen
    if heard:
        info = json.loads((job_dir / "session.json").read_text())
        with open(info["file"], "a") as f:
            f.write(json.dumps({"type": "user", "message": {
                "role": "user", "content": [{"type": "text", "text": cmd["argv"][-1]}]}}) + "\n")
    return cmd


ANSWERED = {"answeredAt": "now", "answer": "My son, 7"}


def unasked():
    """A server that can no longer say what the answer was."""
    server = Server()
    server.question_error = refusal(500)
    return server


@pytest.mark.parametrize("heard", [False, True])
def test_a_go_cut_off_after_the_answer_keeps_it_and_the_spend(device, heard):
    run, job_dir, argvs = device
    suspended_once(run, maxCostUsd=2)
    first = cut_off(run, job_dir, Server(ANSWERED), heard, maxCostUsd=2)
    assert "My son, 7" in first["argv"][-1]
    out = run(unasked(), maxCostUsd=2)
    said = json.loads(out["result"])
    assert said["resumed"]
    assert ("My son, 7" in said["told"]) == (not heard), "told once"
    assert ("interrupted" in said["told"]) == heard
    assert [a["cap"] for a in argvs] == [2, 1.5, 1.5]
    assert (out["steps"], out["usage"]) == (2, {"costUsd": 0.75, "tokens": 75})
    assert "resuming the interrupted attempt" in (job_dir / "log.txt").read_text()
    assert not (job_dir / suspend.RESUMING_FILE).exists()


def test_the_answer_is_not_told_again_however_often_a_run_is_cut_off(device):
    run, job_dir, _ = device
    suspended_once(run)
    cut_off(run, job_dir, Server(ANSWERED), heard=True)
    second = cut_off(run, job_dir, unasked(), heard=True)
    assert "My son, 7" not in second["argv"][-1]
    assert "My son, 7" not in json.loads(run(unasked())["result"])["told"]


def test_a_call_allowed_meanwhile_outlives_a_cut_until_it_is_made(device):
    run, job_dir, _ = device
    (job_dir / "question").write_text(json.dumps(PERMISSION))
    suspended_once(run)
    cut_off(run, job_dir, Server({"answeredAt": "now", "allowed": True}), heard=True)
    cut_off(run, job_dir, unasked(), heard=True)
    assert suspend.take_granted(job_dir, "Bash", PERMISSION["tool"]["input"])
    # Made: no later go may make it a second time unasked.
    assert json.loads(run(unasked())["result"])["granted"] is None


def test_a_cut_before_the_go_is_recorded_leaves_the_run_suspended(device):
    run, job_dir, _ = device
    suspended_once(run)

    def die(*args):
        raise KeyboardInterrupt()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(suspend, "go_on", die)
        with pytest.raises(KeyboardInterrupt):
            run(Server(ANSWERED))
    assert suspend.read_suspended(job_dir)
    assert "My son, 7" in json.loads(run(Server(ANSWERED))["result"])["told"]


def test_a_cut_off_go_with_its_session_lost_starts_over_with_the_answer(device, tmp_path):
    run, job_dir, argvs = device
    suspended_once(run, maxCostUsd=2)
    cut_off(run, job_dir, Server(ANSWERED), heard=True, maxCostUsd=2)
    for copy in (tmp_path / "claude" / "projects" / "slug" / "s-1.jsonl",
                 job_dir / "checkpoint" / "session.jsonl"):
        copy.unlink()
    told = json.loads(run(unasked(), maxCostUsd=2)["result"])["told"]
    assert "Do it" in told and "My son, 7" in told
    assert argvs[-1] == {"cap": 1.5, "resume": None}


def test_what_an_older_go_leaves_as_it_is_replaced_does_not_suspend_this_one(
        device, monkeypatch):
    run, job_dir, _ = device
    suspended_once(run)
    older = (job_dir / suspend.SUSPENDED_FILE).read_text()
    launch = jobs._launch

    def launch_over(job_dir, session):
        (job_dir / suspend.SUSPENDED_FILE).write_text(older)
        return launch(job_dir, session)
    monkeypatch.setattr(jobs, "_launch", launch_over)
    assert "My son, 7" in json.loads(run(Server(ANSWERED))["result"])["told"]
    assert not (job_dir / suspend.SUSPENDED_FILE).exists()


def test_a_run_without_a_limit_is_started_as_before(device, monkeypatch):
    run, job_dir, _ = device
    monkeypatch.setattr(jobs, "claude_code_argv", lambda job, prompt, job_dir, client, **kw: (
        [sys.executable, "-c", "import sys; print(sys.argv[1:])", prompt], {}))
    out = run(Server(), suspendAfterMs=None)
    assert "Do it" in out["result"] and "stream-json" not in out["result"]
    assert "suspend" not in json.loads((job_dir / "cmd.json").read_text())


def test_a_run_stopped_as_it_is_suspended_is_cancelled(device):
    run, job_dir, _ = device
    with pytest.raises(JobCancelled):
        run(Server(), on_tick=lambda text: (job_dir / suspend.SUSPENDED_FILE).exists())
    assert not (job_dir / suspend.SUSPENDED_FILE).exists()


# --- the runner -----------------------------------------------------------------------

class Stop(Exception):
    pass


def serving(server, done, **kw):
    """serve on a thread until `done`; its events."""
    claim, events = server.claim, []

    def claim_or_stop(device_key, runner_id):
        if done.is_set():
            raise Stop()
        return claim(device_key, runner_id)
    server.claim = claim_or_stop

    def go():
        try:
            serve(server, "mac", poll_seconds=0.01, max_jobs=1, config={},
                  on_event=lambda kind, job=None, detail="": events.append(
                      (kind, getattr(job, "id", None))), **kw)
        except Stop:
            pass
    thread = threading.Thread(target=go, daemon=True)
    thread.start()
    assert done.wait(10), events
    thread.join(10)
    return events


def test_a_suspended_run_frees_its_slot_and_is_run_again_when_answered(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "JOB_ROOT", tmp_path)
    server, ran, done = Server(), [], threading.Event()
    server.queue = [job_payload(), job_payload(id="job2")]

    def run(job, cfg=None, **kw):
        ran.append(job.id)
        if ran == ["job1"]:
            raise RunSuspended("q1")
        if job.id == "job2":
            server.queue.append(job_payload())  # job1's question is answered
        else:
            done.set()
        return {"result": "ok", "steps": 1, "session": None}
    monkeypatch.setattr(jobs, "run_job", run)
    events = serving(server, done)
    assert ran == ["job1", "job2", "job1"]
    assert ("suspend", "q1") in server.calls
    assert ("suspended", "job1") in events and ("duplicate", "job1") not in events
    assert [c[1]["status"] for c in server.calls if c[0] == "report"].count("done") == 2


def test_a_run_answered_as_it_is_suspended_goes_on_at_once(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "JOB_ROOT", tmp_path)
    server, ran, done = Server(), [], threading.Event()
    server.queue = [job_payload()]
    server.suspended = {"suspended": False, "jobStatus": "running"}

    def run(job, cfg=None, **kw):
        ran.append(job.id)
        if len(ran) == 1:
            raise RunSuspended("q1")
        done.set()
        return {"result": "ok", "steps": 1, "session": None}
    monkeypatch.setattr(jobs, "run_job", run)
    events = serving(server, done)
    assert ran == ["job1", "job1"] and ("suspended", "job1") not in events


def test_a_run_stopped_before_it_is_given_back_is_cleaned_up(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "JOB_ROOT", tmp_path)
    server, done = Server(), threading.Event()
    server.queue = [job_payload()]
    server.suspended = {"suspended": False, "jobStatus": "cancelled"}
    cleaned = []

    def run(job, cfg=None, **kw):
        raise RunSuspended("q1")
    monkeypatch.setattr(jobs, "run_job", run)
    monkeypatch.setattr(jobs, "discard_suspended",
                        lambda job_dir, status: (cleaned.append((job_dir.name, status)), done.set()))
    serving(server, done)
    assert cleaned == [("job1", "cancelled")]


def test_giving_back_sends_the_rest_of_the_transcript_and_keeps_trying():
    server, waiting = Server(), RunSuspended("q1")
    waiting.pending = "last words"
    tries = []

    def flaky(job_id, question_id):
        tries.append(question_id)
        if len(tries) < 3:
            raise NotesGraphError("out of reach")
        return {"suspended": True, "jobStatus": "running"}
    server.suspend = flaky
    assert jobs._give_back(server, Job.from_payload(job_payload()), waiting, pause=0) == "suspended"
    assert len(tries) == 3
    assert server.calls == [("report", {"status": "running", "logAppend": "last words"})]


def test_giving_back_reports_first_even_with_nothing_left_to_send():
    # The report is what carries the claim.
    server = Server()
    jobs._give_back(server, Job.from_payload(job_payload()), RunSuspended("q1"), pause=0)
    assert server.calls == [("report", {"status": "running"}), ("suspend", "q1")]


def test_a_run_lost_to_another_runner_keeps_what_it_goes_on_with(device, tmp_path):
    run, job_dir, _ = device
    (job_dir / "question").write_text(json.dumps(PERMISSION))
    suspended_once(run)

    def lost(text):
        return True
    lost.stop_reason = "lost"
    with pytest.raises(JobCancelled):
        run(Server({"answeredAt": "now", "allowed": True}), on_tick=lost)
    assert suspend.read_resuming(job_dir)["answer"]["allowed"]
    assert (job_dir / suspend.GRANTED_FILE).exists()
    assert list(job_dir.glob(f"{jobs.IN_USE}*")) and (job_dir / "repo").exists()
    assert not (job_dir / "mcp.json").exists()


def test_a_runner_leaves_the_suspension_of_the_one_that_took_over(device, monkeypatch):
    run, job_dir, _ = device
    theirs = {"version": suspend.VERSION, "attempt": "theirs", "question": QUESTION}

    def launch(job_dir, session):
        jobs._write_runner(job_dir, {"token": "another runner's"})
        suspend.write_owner_only(job_dir / suspend.SUSPENDED_FILE, theirs)
    monkeypatch.setattr(jobs, "_launch", launch)
    with pytest.raises(JobCancelled) as stopped:
        run(Server())
    assert stopped.value.reason == "lost"
    assert suspend.read_suspended(job_dir) == theirs


def test_the_query_log_waits_for_the_end_of_a_suspended_run(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "JOB_ROOT", tmp_path)
    sent, goes = [], []
    monkeypatch.setattr(jobs, "_send_query_log", lambda client, job, reporter: sent.append(len(goes)))

    def run(job, cfg=None, **kw):
        goes.append(job.id)
        if len(goes) == 1:
            raise RunSuspended("q1")
        return {"result": "ok", "steps": 1, "session": None}
    monkeypatch.setattr(jobs, "run_job", run)
    job = Job.from_payload(job_payload())
    with pytest.raises(RunSuspended):
        jobs._run_claimed(Server(), job, {}, lambda *a: None)
    assert jobs._run_claimed(Server(), job, {}, lambda *a: None)
    assert sent == [2]


# --- runs that never go on ---------------------------------------------------------------

def leave_suspended(root, job_id, workspace="ws"):
    job_dir = root / job_id
    job_dir.mkdir(parents=True)
    suspend.write_owner_only(job_dir / suspend.SUSPENDED_FILE, {
        "version": suspend.VERSION, "url": "http://ng", "workspace": workspace,
        "question": QUESTION, "suspendedAt": 0, "before": {}})
    return job_dir


def test_stopped_runs_are_swept_and_the_rest_left(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "JOB_ROOT", tmp_path)
    status = {"stopped": "cancelled", "waits": "running", "answered": "queued", "here": "cancelled"}
    left = {name: leave_suspended(tmp_path, name) for name in status}
    left["other"] = leave_suspended(tmp_path, "other", workspace="another")
    server = Server()
    server.get_job = lambda job_id: {"status": status[job_id]}
    assert jobs.sweep_suspended(server, lambda job_id: job_id == "here") == 1
    assert {n for n, d in left.items() if suspend.read_suspended(d)} == {
        "waits", "answered", "here", "other"}


def test_a_run_another_runner_went_on_with_is_not_swept(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "JOB_ROOT", tmp_path)
    job_dir, server = leave_suspended(tmp_path, "job1"), Server()
    saved = suspend.read_suspended(job_dir)

    def get_job(job_id):
        suspend.go_on(job_dir, saved, {}, [])  # by the other runner, just now
        return {"status": "cancelled"}
    server.get_job = get_job
    assert jobs.sweep_suspended(server, lambda job_id: False) == 0
    assert suspend.read_resuming(job_dir)


# --- a worktree several runs use -----------------------------------------------------------

def worktree_of(tmp_path, job_id):
    """A clean worktree that `job_id` left, off the checkout `device` made."""
    tree = tmp_path / "jobs" / job_id / "repo"
    tree.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "-C", str(tmp_path / "checkout"), "worktree", "add", "-q", "--detach",
                    str(tree), "HEAD"], check=True)
    return tree


def suspended_follow_up(tmp_path, job_id, of):
    job_dir = leave_suspended(tmp_path / "jobs", job_id)
    (job_dir / "cmd.json").write_text(json.dumps({
        "provider": "claude-code", "followsUp": of, "cwd": str(tmp_path / "jobs" / of / "repo")}))
    jobs._use_worktree(tmp_path / "jobs" / of, job_dir)
    return job_dir


def test_a_dropped_run_leaves_the_worktree_to_the_follow_up_at_work_in_it(
        device, tmp_path, monkeypatch):
    run, _, _ = device
    tree = worktree_of(tmp_path, "first")
    suspended_follow_up(tmp_path, "waits", of="first")
    swept, after = [], []

    def watch(job, job_dir, *args):
        server = Server()
        server.get_job = lambda job_id: {"status": "cancelled"}
        swept.append(jobs.sweep_suspended(server, lambda job_id: job_id == "job1"))
        after.append(tree.exists())
        return {"result": "ok", "steps": 1, "session": None}
    monkeypatch.setattr(jobs, "_watch", watch)
    run(Server(), continues="first")
    assert (swept, after) == ([1], [True])
    assert not tree.exists(), "the last one out takes it away"


def test_a_follow_up_that_ends_leaves_the_worktree_to_a_suspended_one(
        device, tmp_path, monkeypatch):
    run, _, _ = device
    tree = worktree_of(tmp_path, "first")
    waits = suspended_follow_up(tmp_path, "waits", of="first")
    monkeypatch.setattr(jobs, "_watch", lambda *a: {"result": "ok", "steps": 1, "session": None})
    run(Server(), continues="first")
    assert tree.exists()
    jobs.discard_suspended(waits, "cancelled")
    assert not tree.exists()


def test_a_run_that_moved_away_no_longer_holds_the_worktree(device, tmp_path):
    tree = worktree_of(tmp_path, "first")
    moved, waits = (suspended_follow_up(tmp_path, name, of="first") for name in ("moved", "waits"))
    jobs.discard_suspended(moved, "moved")
    assert tree.exists()
    jobs.discard_suspended(waits, "cancelled")
    assert not tree.exists()


@pytest.mark.parametrize("error, swept", [
    (NotesGraphError("out of reach"), 0),
    (refusal(404, '{"error":"Registry API is not enabled on this server"}'), 0),
    (refusal(404, "<html>Not Found</html>"), 0),
    (refusal(404, """{"error":"No job 'job1' in this workspace"}"""), 1)])
def test_only_a_job_the_server_says_is_gone_is_swept(tmp_path, monkeypatch, error, swept):
    monkeypatch.setattr(jobs, "JOB_ROOT", tmp_path)
    job_dir = leave_suspended(tmp_path, "job1")
    server = Server()

    def fail(job_id):
        raise error
    server.get_job = fail
    assert jobs.sweep_suspended(server, lambda job_id: False) == swept
    assert bool(suspend.read_suspended(job_dir)) == (not swept)


def test_the_teardown_put_off_runs_when_the_run_is_dropped(tmp_path, monkeypatch):
    monkeypatch.setattr(jobs, "JOB_ROOT", tmp_path)
    job_dir = leave_suspended(tmp_path, "job1")
    (job_dir / "cmd.json").write_text(json.dumps({
        "provider": "video", "cwd": str(job_dir),
        "automation": {"env": dict(os.environ), "values": {},
                       "teardown": [{"name": "clean", "run": "touch torn-down"}]}}))
    jobs.discard_suspended(job_dir, "cancelled")
    assert (job_dir / "torn-down").exists()


def test_a_suspended_runs_checkpoint_outlives_the_others(tmp_path):
    old = leave_suspended(tmp_path, "waits"), tmp_path / "ended"
    for job_dir in old:
        (job_dir / "checkpoint").mkdir(parents=True)
        (job_dir / "checkpoint" / "manifest.json").write_text("{}")
    assert checkpoint.prune(tmp_path, days=1, now=time.time() + 10 * 86400) == 1
    assert (old[0] / "checkpoint" / "manifest.json").exists()
    assert not Path(old[1] / "checkpoint" / "manifest.json").exists()


def test_a_cut_off_go_keeps_its_checkpoint_for_as_long_as_a_failed_run(tmp_path):
    job_dir = leave_suspended(tmp_path, "job1")
    marker = job_dir / "checkpoint" / "manifest.json"
    marker.parent.mkdir()
    marker.write_text("{}")
    long_ago = time.time() - 30 * 86400
    os.utime(marker, (long_ago, long_ago))  # it waited a month
    suspend.go_on(job_dir, suspend.read_suspended(job_dir), {}, [])
    assert checkpoint.prune(tmp_path) == 0
    assert checkpoint.prune(tmp_path, now=time.time() + 15 * 86400) == 1

"""A runner reports with the claim it holds, and stops when that claim is lost.

The registry here keeps the server's rule (notes-graph,
agents/agent-run-lifecycle): each claim gives the job a new `claimSeq`, and a
report whose `claim` is not the current one is answered 409. Only the HTTP
layer is replaced, so what is checked is what goes over the wire.
"""

import sys
import threading

import pytest

from workflow.deploy import jobs
from workflow.deploy.jobs import JobClient, serve
from workflow.deploy.registry.notesgraph import NotesGraphError


def http_error(status):
    error = NotesGraphError(f"failed: {status}")
    error.status = status
    return error


class Registry(JobClient):
    """One job on a server that checks claims (`old` for one that has none)."""

    def __init__(self, old=False, **job):
        super().__init__("http://ng", "ws-1", token="t")
        self.take_automations = False
        self.old = old
        self.job = {"id": "job1", "agentId": "a1", "agentName": "shows",
                    "instructions": "x", "context": "", "status": "queued", **job}
        self.seq = 0
        self.holder = None
        self.queue = ["job1"]
        self.reports, self.refused, self.reads = [], [], 0
        self.read_error = None

    def give_to(self, runner):
        """The lease lapsed and `runner` claimed the job."""
        self.seq += 1
        self.holder = runner
        self.job["status"] = "running"

    def as_sent(self):
        sent = {**self.job, "claimedBy": self.holder}
        return sent if self.old else {**sent, "claimSeq": self.seq}

    def _request(self, method, path, payload=None, raw=None, raw_size=None):
        if path.endswith("/jobs/claim"):
            if not self.queue:
                return {"job": None}
            self.queue.pop(0)
            self.give_to(payload["runnerId"])
            return {"job": self.as_sent()}
        if path.endswith("/report"):
            if "claim" in payload and payload["claim"] != self.seq:
                self.refused.append(payload)
                raise http_error(409)
            self.reports.append(payload)
            self.job["status"] = payload.get("status", self.job["status"])
            return {"job": self.as_sent()}
        if method == "GET" and "/jobs/job1" in path:
            self.reads += 1
            if self.read_error is not None:
                raise self.read_error
            return {"job": self.as_sent()}
        raise AssertionError(f"unexpected call: {method} {path}")


@pytest.fixture
def events():
    seen = []

    def emit(kind, job=None, detail=""):
        seen.append(kind)
    emit.seen = seen
    return emit


@pytest.fixture(autouse=True)
def job_root(tmp_path, monkeypatch):
    root = tmp_path / "jobs"
    monkeypatch.setattr(jobs, "JOB_ROOT", root)
    monkeypatch.setattr(jobs.shutil, "which", lambda name: None)
    return root


@pytest.fixture
def discarded(monkeypatch):
    gone = []
    monkeypatch.setattr(jobs.checkpoint, "discard", gone.append)
    return gone


def runs(monkeypatch, body):
    """Stand `body(on_tick)` in for the run itself; it returns the result."""
    def run_job(job, config=None, on_tick=None, **kw):
        return {"result": body(on_tick), "steps": 1, "session": None}
    monkeypatch.setattr(jobs, "run_job", run_job)


def tick_or_stop(on_tick, text):
    """One tick as `_watch` makes it."""
    if on_tick(text):
        raise jobs.JobCancelled(on_tick.stop_reason)


# --- the claim goes with every report ---------------------------------------


def test_every_report_carries_the_claim(monkeypatch, events, discarded):
    def body(on_tick):
        tick_or_stop(on_tick, "one\n")
        tick_or_stop(on_tick, "two\n")
        return "ok"
    runs(monkeypatch, body)
    server = Registry()
    server.seq = 6
    assert serve(server, "laptop", once=True, on_event=events) == 1
    assert [(r["status"], r["claim"]) for r in server.reports] == [
        ("running", 7), ("running", 7), ("done", 7)]


def test_the_error_report_carries_the_claim(monkeypatch, events):
    def body(on_tick):
        raise RuntimeError("boom")
    runs(monkeypatch, body)
    server = Registry()
    serve(server, "laptop", once=True, on_event=events)
    assert [(r["status"], r["claim"]) for r in server.reports] == [("error", 1)]


def test_the_moved_report_carries_the_claim(monkeypatch, events):
    def body(on_tick):
        on_tick.move_to = "cloud"
        raise jobs.JobCancelled("move")
    runs(monkeypatch, body)
    server = Registry()
    serve(server, "laptop", once=True, on_event=events)
    assert [(r["status"], r["claim"]) for r in server.reports] == [("moved", 1)]


def test_an_automations_reports_carry_the_claim(monkeypatch, events):
    monkeypatch.setattr(jobs.automations, "run_automation",
                        lambda payload, secrets, on_tick, caffeinate:
                        on_tick("log\n") or "42")
    server = Registry(kind="automation", payload={"code": "return 42"})
    serve(server, "laptop", once=True, on_event=events)
    assert [(r["status"], r["claim"]) for r in server.reports] == [
        ("running", 1), ("done", 1)]


def test_a_server_without_claims_is_sent_none(monkeypatch, events, discarded):
    runs(monkeypatch, lambda on_tick: "ok")
    server = Registry(old=True)
    assert serve(server, "laptop", once=True, on_event=events) == 1
    assert "claim" not in server.reports[0]


# --- the claim is lost to another runner --------------------------------------


def test_a_run_claimed_by_another_runner_stops_and_reports_nothing(
        monkeypatch, events, discarded):
    def body(on_tick):
        tick_or_stop(on_tick, "mine\n")
        server.give_to("other")
        tick_or_stop(on_tick, "stale\n")
        pytest.fail("the run went on")
    runs(monkeypatch, body)
    server = Registry()
    assert serve(server, "laptop", once=True, on_event=events) == 0
    assert [r["status"] for r in server.reports] == ["running"]
    assert [r["status"] for r in server.refused] == ["running"], "told once, then silent"
    assert events.seen == ["claimed", "lost"]
    assert discarded == [], "its checkpoint is not thrown away"


@pytest.mark.parametrize("fails", [False, True])
def test_a_refused_last_report_is_not_turned_into_a_failure(
        monkeypatch, events, discarded, fails):
    def body(on_tick):
        server.give_to("other")
        if fails:
            raise RuntimeError("boom")
        return "ok"
    runs(monkeypatch, body)
    server = Registry()
    assert serve(server, "laptop", once=True, on_event=events) == 0
    assert server.reports == []
    assert [r["status"] for r in server.refused] == ["error" if fails else "done"]
    assert events.seen == ["claimed", "lost"]
    assert discarded == []


def test_a_run_that_fails_as_its_claim_is_lost_reports_no_error(monkeypatch, events):
    def body(on_tick):
        server.give_to("other")
        # The tick that finds the run over does not stop it (see _watch).
        assert on_tick("last words\n")
        raise RuntimeError("boom")
    runs(monkeypatch, body)
    server = Registry()
    serve(server, "laptop", once=True, on_event=events)
    assert [r["status"] for r in server.refused] == ["running"]
    assert events.seen == ["claimed", "lost"]


def test_a_move_refused_for_a_lost_claim_is_not_called_moved(monkeypatch, events):
    def body(on_tick):
        server.give_to("other")
        raise jobs.JobCancelled("move")
    runs(monkeypatch, body)
    server = Registry()
    serve(server, "laptop", once=True, on_event=events)
    assert events.seen == ["claimed", "lost"]


@pytest.mark.parametrize("how", ["tick", "done", "error"])
def test_an_automation_whose_claim_is_lost_stops(monkeypatch, events, how):
    def run_automation(payload, secrets, on_tick, caffeinate):
        server.give_to("other")
        if how == "tick":
            assert on_tick("stale\n")
            raise jobs.automations.AutomationCancelled()
        if how == "error":
            raise RuntimeError("boom")
        return "42"
    monkeypatch.setattr(jobs.automations, "run_automation", run_automation)
    server = Registry(kind="automation", payload={"code": "return 42"})
    assert serve(server, "laptop", once=True, on_event=events) == 0
    assert server.reports == [] and len(server.refused) == 1
    assert events.seen == ["claimed", "lost"]


def test_a_lost_run_keeps_its_worktree():
    assert jobs.JobCancelled("lost").keeps_work
    assert not jobs.JobCancelled("cancelled").keeps_work


# --- this runner is handed its own running job again ---------------------------


def test_a_job_handed_back_to_its_own_runner_goes_on(monkeypatch, events, discarded):
    """The lease lapsed while the run was alive, and serve claimed it again:
    the copy running here reports with the new claim and is not stopped."""
    again, reclaimed = threading.Event(), threading.Event()

    def body(on_tick):
        tick_or_stop(on_tick, "before\n")
        server.queue.append("job1")
        again.set()
        assert reclaimed.wait(5)
        tick_or_stop(on_tick, "after\n")
        return "ok"
    runs(monkeypatch, body)
    server = Registry()

    def on_event(kind, job=None, detail=""):
        events(kind, job, detail)
        if kind == "error" and "claimed again" in str(job):
            reclaimed.set()
    # Ends once the job was claimed twice; serve then waits for it to finish.
    serve(server, "laptop", poll_seconds=0.01, on_event=on_event,
          stop_when=reclaimed.is_set)
    assert again.is_set()
    assert [(r["status"], r["claim"]) for r in server.reports] == [
        ("running", 1), ("running", 2), ("done", 2)]
    assert server.refused == [] and "lost" not in events.seen
    assert events.seen.count("claimed") == 1


def test_a_report_that_beats_the_answer_to_the_new_claim_is_sent_again(
        monkeypatch, events, discarded):
    """The server gave this runner the job again, but the answer has not
    arrived (or never does): the 409 is checked against who holds the job."""
    def body(on_tick):
        server.give_to(server.holder)
        tick_or_stop(on_tick, "still me\n")
        return "ok"
    runs(monkeypatch, body)
    server = Registry()
    assert serve(server, "laptop", once=True, on_event=events) == 1
    assert [(r["status"], r["claim"]) for r in server.reports] == [
        ("running", 2), ("done", 2)]
    assert server.reports[0]["logAppend"] == "still me\n"
    assert server.reads == 1, "read once, not for each report"


def test_a_refusal_that_cannot_be_checked_is_a_failed_report(
        monkeypatch, events, discarded):
    """Not known to be lost: the run goes on and its text is kept."""
    def body(on_tick):
        server.give_to(server.holder)
        server.read_error = NotesGraphError("registry unreachable")
        tick_or_stop(on_tick, "one\n")
        server.read_error = None
        tick_or_stop(on_tick, "two\n")
        return "ok"
    runs(monkeypatch, body)
    server = Registry()
    assert serve(server, "laptop", once=True, on_event=events) == 1
    assert server.reports[0]["logAppend"] == "one\ntwo\n"


# --- a real process is stopped, and its work stays -------------------------------


def test_the_agent_is_stopped_and_its_files_stay(
        monkeypatch, tmp_path, events, discarded, job_root):
    script = tmp_path / "agent.py"
    script.write_text(
        "import json, time\nfrom pathlib import Path\n"
        "print(json.dumps({'type': 'system', 'subtype': 'init', 'model': 'm'}), flush=True)\n"
        "Path('work.txt').write_text('half')\n"
        "print(json.dumps({'type': 'assistant', 'message': {'content': "
        "[{'type': 'text', 'text': 'working'}]}}), flush=True)\n"
        "time.sleep(8)\nPath('finished.txt').write_text('ran to the end')\n")
    workdir = tmp_path / "work"
    workdir.mkdir()
    real = jobs.run_job
    monkeypatch.setattr(jobs, "run_job",
                        lambda *a, **kw: real(*a, tick_seconds=0.05, **kw))
    monkeypatch.setattr(jobs, "load_agent_rules", lambda client, scope=None: "")
    monkeypatch.setattr(jobs, "job_home", lambda job, strict=False: None)
    monkeypatch.setattr(jobs, "job_workdir", lambda *a, **kw: workdir)
    monkeypatch.setattr(jobs, "claude_code_argv",
                        lambda *a, **kw: ([sys.executable, str(script)], {}))
    server = Registry(model="claude-code")
    report = server.report

    def lose_it_once_working(job_id, **fields):
        if (workdir / "work.txt").exists():
            server.give_to("other") if server.holder != "other" else None
        return report(job_id, **fields)
    server.report = lose_it_once_working

    assert serve(server, "laptop", once=True, config={}, on_event=events) == 0
    assert events.seen == ["claimed", "lost"]
    assert (job_root / "job1" / "stopped").exists(), "the agent's process was ended"
    assert (workdir / "work.txt").read_text() == "half"
    assert not (workdir / "finished.txt").exists()
    assert {r["status"] for r in server.reports + server.refused} == {"running"}

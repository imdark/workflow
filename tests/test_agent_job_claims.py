"""A runner reports with the claim it holds, and stops when that claim is lost.

The registry here keeps the server's rule (notes-graph,
agents/agent-run-lifecycle): each claim gives the job a new `claimSeq`, and a
report whose `claim` is not the current one is answered 409. Only the HTTP
layer is replaced, so what is checked is what goes over the wire.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

import pytest

from workflow.deploy import jobs
from workflow.deploy.jobs import JobClient, serve
from workflow.deploy.registry.notesgraph import NotesGraphError


# `job_root` hides tmux from the runner.
REAL_WHICH = shutil.which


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


@pytest.mark.parametrize("lost", [False, True])
def test_the_query_log_is_sent_unless_the_claim_is_lost(monkeypatch, events, discarded, lost):
    sent = []
    monkeypatch.setattr(jobs, "_send_query_log", lambda client, job, reporter: sent.append(job.id))

    def body(on_tick):
        if lost:
            server.give_to("other")
        tick_or_stop(on_tick, "a line\n")
        return "ok"
    runs(monkeypatch, body)
    server = Registry()
    serve(server, "laptop", once=True, on_event=events)
    assert events.seen == ["claimed", "lost" if lost else "done"]
    assert sent == ([] if lost else ["job1"]), "the log in the folder is the other runner's"


def test_a_claim_lost_as_the_run_is_suspended_leaves_the_job_to_the_other(
        monkeypatch, events, discarded):
    def body(on_tick):
        server.give_to("other")
        raise jobs.RunSuspended("q1")
    runs(monkeypatch, body)
    monkeypatch.setattr(jobs, "discard_suspended", lambda *a: pytest.fail("it is the other's"))
    # The server would suspend the other runner's run: /suspend has no claim.
    server = Registry()
    server.suspend = lambda *a: pytest.fail("suspended the other runner's run")
    assert serve(server, "laptop", once=True, on_event=events) == 0
    assert events.seen == ["claimed", "lost"]
    assert server.reports == [] and len(server.refused) == 1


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


@pytest.mark.parametrize("renewed, sent", [("ut_2", "Bearer ut_2"), (None, "Bearer t")])
def test_a_job_handed_back_gets_the_token_of_its_new_claim(
        monkeypatch, events, discarded, job_root, renewed, sent):
    """Claiming the job again revoked the token its agent works with."""
    reclaimed = threading.Event()
    seen = []

    def run_job(job, config=None, on_tick=None, **kw):
        folder = job_root / job.id
        folder.mkdir(parents=True)
        path = jobs.write_run_token(folder, job.run_token)
        seen.append(json.loads(path.read_text())["Authorization"])
        server.job["runToken"] = renewed
        server.queue.append("job1")
        assert reclaimed.wait(5)
        seen.append(json.loads(path.read_text())["Authorization"])
        assert path.stat().st_mode & 0o777 == 0o600
        return {"result": "ok", "steps": 1, "session": None}
    monkeypatch.setattr(jobs, "run_job", run_job)
    server = Registry(runToken="ut_1")

    def on_event(kind, job=None, detail=""):
        events(kind, job, detail)
        if kind == "error" and "claimed again" in str(job):
            reclaimed.set()
    serve(server, "laptop", poll_seconds=0.01, on_event=on_event,
          stop_when=reclaimed.is_set)
    assert seen == ["Bearer ut_1", sent]


def test_a_run_on_the_runners_token_is_left_on_it(job_root):
    (job_root / "job1").mkdir(parents=True)
    jobs.renew_run_token(jobs.Job.from_payload({"id": "job1", "runToken": "ut_2"}), Registry())
    assert list((job_root / "job1").iterdir()) == []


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


# --- the last report of a finished run --------------------------------------------


@pytest.fixture
def waits(monkeypatch):
    seen = []
    monkeypatch.setattr(jobs.time, "sleep", seen.append)
    return seen


def test_a_finished_run_is_done_though_its_claim_could_not_be_read(
        monkeypatch, events, discarded, waits):
    def body(on_tick):
        server.give_to(server.holder)
        server.read_error = NotesGraphError("registry unreachable")
        return "ok"
    runs(monkeypatch, body)
    server = Registry()
    monkeypatch.setattr(jobs.time, "sleep", lambda s: (
        waits.append(s), setattr(server, "read_error", None)))
    assert serve(server, "laptop", once=True, on_event=events) == 1
    assert [(r["status"], r["claim"]) for r in server.reports] == [("done", 2)]
    assert waits == [2]
    assert events.seen == ["claimed", "done"]


@pytest.mark.parametrize("error, tries", [
    (NotesGraphError("registry unreachable"), 5), (http_error(502), 5), (http_error(413), 1)])
def test_reporting_a_finished_run_is_given_up_in_the_end(
        monkeypatch, events, discarded, waits, error, tries):
    runs(monkeypatch, lambda on_tick: "ok")
    server = Registry()
    sent = []

    def report(job_id, **fields):
        sent.append(fields["status"])
        raise error
    server.report = report
    assert serve(server, "laptop", once=True, on_event=events) == 0
    assert sent == ["done"] * tries + ["error"]
    assert events.seen == ["claimed", "failed"]


# --- a real process is stopped, and its work stays -------------------------------


@pytest.fixture
def real_run(monkeypatch, tmp_path):
    """Jobs run for real, `script` standing in for the agent; returns the
    function that sets it, and the folder it works in."""
    workdir = tmp_path / "work"
    workdir.mkdir()
    real = jobs.run_job
    monkeypatch.setattr(jobs, "run_job",
                        lambda *a, **kw: real(*a, tick_seconds=0.05, **kw))
    monkeypatch.setattr(jobs, "load_agent_rules", lambda client, scope=None: "")
    monkeypatch.setattr(jobs, "job_home", lambda job, strict=False: None)
    monkeypatch.setattr(jobs, "job_workdir", lambda *a, **kw: workdir)

    def agent(script):
        path = tmp_path / "agent.py"
        path.write_text(script)

        def argv(job, prompt, job_dir, *a, **kw):
            (job_dir / "mcp.json").write_text("token")
            return [sys.executable, str(path)], {}
        monkeypatch.setattr(jobs, "claude_code_argv", argv)
        return workdir
    return agent


def test_the_agent_is_stopped_and_its_files_stay(events, discarded, job_root, real_run):
    workdir = real_run(
        "import json, time\nfrom pathlib import Path\n"
        "print(json.dumps({'type': 'system', 'subtype': 'init', 'model': 'm'}), flush=True)\n"
        "Path('work.txt').write_text('half')\n"
        "print(json.dumps({'type': 'assistant', 'message': {'content': "
        "[{'type': 'text', 'text': 'working'}]}}), flush=True)\n"
        "time.sleep(8)\nPath('finished.txt').write_text('ran to the end')\n")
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


# --- two runners on one machine ---------------------------------------------------

# The first attempt's agent is there to be stopped; the second's waits for `go`.
TWO_ATTEMPTS = """
import json, os, time
from pathlib import Path
print(json.dumps({'type': 'system', 'subtype': 'init', 'model': 'm'}), flush=True)
me = 'second' if Path('first').exists() else 'first'
Path(me).write_text(str(os.getpid()))
for _ in range(1500):
    if me == 'second' and Path('go').exists():
        break
    time.sleep(0.02)
print(json.dumps({'type': 'result', 'subtype': 'success', 'result': 'GOOD',
                  'is_error': False}), flush=True)
"""


def wait_for(what, seconds=15):
    deadline = time.monotonic() + seconds
    while not what():
        assert time.monotonic() < deadline, "waited too long"
        time.sleep(0.02)


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class Runner:
    """A `wf agent serve` of its own against the one `server`."""

    def __init__(self, server, name):
        self.seen, self.name = [], name
        self.client = JobClient("http://ng", "ws-1", token="t")
        self.client.take_automations = False
        # Set to hold back this runner's reports, as a machine asleep does.
        self.online = threading.Event()
        self.online.set()

        def request(method, path, *a, **kw):
            if path.endswith("/report"):
                assert self.online.wait(20)
            return server._request(method, path, *a, **kw)
        self.client._request = request
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        serve(self.client, "laptop", runner_id=self.name, once=True, config={},
              on_event=lambda kind, job=None, detail="": self.seen.append(kind))

    def ended(self):
        self.thread.join(15)
        assert not self.thread.is_alive(), f"{self.name} hangs: {self.seen}"
        return self.seen


def end_all(started):
    """In tmux a finished run's process would stay for 10 minutes."""
    for pid, job_dir in started:
        if jobs._runs_job(pid, job_dir):
            os.kill(pid, signal.SIGKILL)


@pytest.fixture(params=["tmux", "no tmux"])
def machine(request, monkeypatch, job_root):
    """Both ways a job is launched; tmux on a socket of its own."""
    monkeypatch.setattr(jobs, "HEARTBEAT_SECONDS", 0.2)
    launch, started = jobs._launch, []

    def noted(job_dir, session):
        proc = launch(job_dir, session)
        started.append((jobs._read_runner(job_dir)["pid"], job_dir))
        return proc
    monkeypatch.setattr(jobs, "_launch", noted)
    if request.param == "no tmux":
        yield request.param
        end_all(started)
        return
    tmux = REAL_WHICH("tmux")
    if not tmux:
        pytest.skip("tmux not installed")
    # Short: a socket's path has a limit that tmp_path can exceed.
    with tempfile.TemporaryDirectory(prefix="wf", dir="/tmp") as sockets:
        monkeypatch.setenv("TMUX_TMPDIR", sockets)
        monkeypatch.delenv("TMUX", raising=False)
        monkeypatch.setattr(jobs.shutil, "which", lambda name: tmux)
        yield request.param
        end_all(started)
        subprocess.run([tmux, "kill-server"], capture_output=True)


def taken_from_a(server, workdir):
    """A runs the job, and it is there to be claimed again."""
    a = Runner(server, "A")
    wait_for(lambda: (workdir / "first").exists() and (workdir / "first").read_text())
    server.queue.append("job1")
    return a


@pytest.mark.parametrize("a_notices", [
    "before B starts", "before B launches", "once B runs"])
def test_the_runner_that_took_the_job_finishes_it(
        machine, job_root, real_run, monkeypatch, a_notices):
    workdir = real_run(TWO_ATTEMPTS)
    server = Registry(model="claude-code")
    a = taken_from_a(server, workdir)
    first = int((workdir / "first").read_text())
    # B is held where it has claimed the job ("starts": and not touched its
    # folder; "launches": and prepared everything there).
    held, go_on = threading.Event(), threading.Event()
    step = {"before B starts": "run_job", "before B launches": "_watch"}.get(a_notices)
    if step:
        real = getattr(jobs, step)

        def hold(*args, **kw):
            held.set()
            assert go_on.wait(15)
            return real(*args, **kw)
        monkeypatch.setattr(jobs, step, hold)
    if a_notices != "before B starts":
        a.online.clear()
    b = Runner(server, "B")
    if step:
        assert held.wait(15)
        a.online.set()
        assert a.ended() == ["claimed", "lost"]
        go_on.set()
    wait_for(lambda: (workdir / "second").exists())
    assert not alive(first), "two agents in one worktree"
    a.online.set()
    assert a.ended() == ["claimed", "lost"]
    assert (job_root / "job1" / "mcp.json").exists(), "the second run's token"
    (workdir / "go").touch()
    assert b.ended() == ["claimed", "done"]
    assert server.reports[-1]["status"] == "done"
    assert server.reports[-1]["result"] == "GOOD"
    assert "error" not in [r["status"] for r in server.reports + server.refused]
    assert not (job_root / "job1" / "mcp.json").exists()


@pytest.mark.parametrize("reason", ["cancelled", "moved", "move"])
def test_a_stop_that_comes_late_leaves_the_second_run_alone(
        machine, job_root, real_run, discarded, reason):
    """The first runner is told to stop by an answer sent before the job was
    claimed again, and reads it once the second one runs."""
    workdir = real_run(TWO_ATTEMPTS)
    server = Registry(model="claude-code")
    a = taken_from_a(server, workdir)
    told, go_on = threading.Event(), threading.Event()

    def late(job_id, **fields):
        told.set()
        assert go_on.wait(15)
        return {"moveTo": "cloud"} if reason == "move" else {"status": reason}
    a.client.report = late
    assert told.wait(5)
    b = Runner(server, "B")
    wait_for(lambda: (workdir / "second").exists())
    go_on.set()
    a.ended()
    assert discarded == []
    assert (job_root / "job1" / "mcp.json").exists()
    assert alive(int((workdir / "second").read_text() or 0))
    (workdir / "go").touch()
    assert b.ended() == ["claimed", "done"]


def test_a_runner_still_setting_up_does_not_launch_over_the_second(
        machine, real_run, monkeypatch):
    """The first runner's setup outlasted its lease."""
    workdir = real_run(TWO_ATTEMPTS)
    (workdir / "first").write_text("0")  # so the one agent started can finish
    ready, go_on, watch = threading.Event(), threading.Event(), jobs._watch

    def slow(*args, **kw):
        if not ready.is_set():
            ready.set()
            assert go_on.wait(15)
        return watch(*args, **kw)
    monkeypatch.setattr(jobs, "_watch", slow)
    server = Registry(model="claude-code")
    a = Runner(server, "A")
    assert ready.wait(10)
    server.queue.append("job1")
    b = Runner(server, "B")
    wait_for(lambda: (workdir / "second").exists())
    second = (workdir / "second").read_text()
    go_on.set()
    assert a.ended() == ["claimed", "lost"]
    (workdir / "go").touch()
    assert b.ended() == ["claimed", "done"]
    assert (workdir / "second").read_text() == second, "launched once"


def test_a_process_with_a_reused_number_is_left_alone(tmp_path):
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        jobs._write_runner(tmp_path, {"token": "earlier", "pid": other.pid})
        folder = jobs._JobFolder(tmp_path)
        with folder.locked():
            folder.take()
        assert other.poll() is None
        assert not folder.taken_over()
    finally:
        other.kill()
        other.wait()

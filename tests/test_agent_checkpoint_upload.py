"""Checkpoints a run sends up, and a run handed over when it is moved
(docs/MOBILE_AGENTS.md, phase 2).

Real git repos in tmp_path; the server is a stub client.
"""

import io
import json
import subprocess
import sys
import tarfile

import pytest

from workflow.deploy import jobs
from workflow.deploy.checkpoint import (
    REF_PREFIX,
    UPLOAD_FILE,
    Checkpointer,
    pack,
    run_base,
    take_last,
)
from workflow.deploy.job_exec import Narrator
from workflow.deploy.jobs import (
    Job,
    JobClient,
    _CheckpointUploader,
    _Reporter,
    _run_claimed,
)
from workflow.deploy.registry.notesgraph import NotesGraphError


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def commit(cwd, message):
    git(cwd, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q",
        "--allow-empty", "-m", message)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    (root / "kept.txt").write_text("one\n")
    git(root, "add", "-A")
    commit(root, "start")
    return root


@pytest.fixture
def origin(tmp_path, repo):
    """A remote with `repo`'s history so far."""
    bare = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", str(bare))
    git(repo, "remote", "add", "origin", str(bare))
    git(repo, "push", "-q", "origin", "main")
    return bare


def narrator_with(session_id=None, steps=0):
    run = Narrator(io.StringIO(), io.StringIO())
    run.session_id, run.steps = session_id, steps
    return run


def manifest_of(job_dir):
    return json.loads((job_dir / "checkpoint" / "manifest.json").read_text())


# --- what the manifest says ---------------------------------------------------------

def test_the_manifest_says_where_the_agent_worked(repo, tmp_path):
    sub = repo / "pkg"
    sub.mkdir()
    (sub / "a.txt").write_text("a")
    job_dir = tmp_path / "job1"
    job_dir.mkdir()
    Checkpointer(job_dir, str(sub), run_base(job_dir, str(sub))).take(narrator_with(), "periodic")
    manifest = manifest_of(job_dir)
    assert manifest["cwd"] == str(sub)
    assert manifest["repo"]["top"] == str(repo.resolve())
    assert manifest["repo"]["headBranch"] == "main"
    for key in ("base", "head", "checkpoint"):
        assert manifest["repo"][key]


def test_a_detached_head_has_no_head_branch(repo, tmp_path):
    git(repo, "checkout", "-q", "--detach")
    job_dir = tmp_path / "job1"
    job_dir.mkdir()
    Checkpointer(job_dir, str(repo), run_base(job_dir, str(repo))).take(narrator_with(), "periodic")
    assert "headBranch" not in manifest_of(job_dir)["repo"]


# --- a bundle another machine can open ------------------------------------------------

def test_the_bundle_opens_in_a_clone_of_origin_without_the_local_base(
        repo, origin, tmp_path):
    # The run starts on a commit origin never got.
    commit(repo, "local only")
    job_dir = tmp_path / "job1"
    job_dir.mkdir()
    start = run_base(job_dir, str(repo))
    commit(repo, "agent commit")
    (repo / "half.txt").write_text("half done\n")
    Checkpointer(job_dir, str(repo), start).take(narrator_with(), "periodic")

    cloud = tmp_path / "cloud"
    git(tmp_path, "clone", "-q", str(origin), str(cloud))
    bundle = job_dir / "checkpoint" / "work.bundle"
    git(cloud, "bundle", "verify", str(bundle))
    git(cloud, "fetch", "-q", str(bundle), f"{REF_PREFIX}job1")
    git(cloud, "checkout", "-q", "FETCH_HEAD")
    git(cloud, "reset", "-q", "HEAD~1")
    assert (cloud / "half.txt").read_text() == "half done\n"
    assert git(cloud, "log", "--format=%s", "-3").split("\n") == [
        "agent commit", "local only", "start"]


def test_without_a_remote_the_bundle_counts_from_the_base(repo, tmp_path):
    job_dir = tmp_path / "job1"
    job_dir.mkdir()
    start = run_base(job_dir, str(repo))
    (repo / "a.txt").write_text("a")
    Checkpointer(job_dir, str(repo), start).take(narrator_with(), "periodic")
    heads = git(repo, "bundle", "list-heads", str(job_dir / "checkpoint" / "work.bundle"))
    assert heads.endswith(REF_PREFIX + "job1")
    # Its one prerequisite is the base.
    verify = subprocess.run(["git", "-C", str(repo), "bundle", "verify",
                             str(job_dir / "checkpoint" / "work.bundle")],
                            capture_output=True, text=True, check=False)
    assert start["base"] in verify.stdout + verify.stderr


# --- packing and sending ------------------------------------------------------------

class Server(JobClient):
    """The registry as the runner sees it: answers set by the test, calls kept."""

    def __init__(self):
        super().__init__("http://ng", "ws", token="t")
        self.calls = []
        self.answer = {"status": "running"}
        self.upload_error = None

    def report(self, job_id, **fields):
        self.calls.append(("report", fields))
        return dict(self.answer)

    def upload_checkpoint(self, job_id, seq, path):
        if self.upload_error is not None:
            self.calls.append(("upload failed", seq))
            raise self.upload_error
        with tarfile.open(path) as tar:
            members = sorted(tar.getnames())
            manifest = json.load(tar.extractfile("manifest.json"))
        self.calls.append(("upload", seq, members, manifest))
        return {"seq": seq, "at": 0, "size": path.stat().st_size}

    def uploads(self):
        return [c for c in self.calls if c[0] == "upload"]


def failure(status=None):
    error = NotesGraphError(f"failed: {status}")
    if status is not None:
        error.status = status
    return error


def checkpointed(repo, tmp_path, name="job1"):
    """A job directory with one checkpoint, and the taker for more."""
    job_dir = tmp_path / "jobs" / name
    job_dir.mkdir(parents=True)
    taker = Checkpointer(job_dir, str(repo), run_base(job_dir, str(repo)))
    (repo / "a.txt").write_text("a")
    assert taker.take(narrator_with(), "periodic")
    return job_dir, taker


def another(repo, taker, text):
    (repo / "a.txt").write_text(text)
    assert taker.take(narrator_with(), "periodic")


def test_a_packed_checkpoint_holds_only_what_the_cloud_reads(repo, tmp_path):
    job_dir, _ = checkpointed(repo, tmp_path)
    ckpt = job_dir / "checkpoint"
    (ckpt / "handoff.md").write_text("where I am")
    (ckpt / "stray.txt").write_text("not for the cloud")
    (ckpt / "sub").mkdir()
    dest = tmp_path / "out.tar.gz"
    assert pack(job_dir, dest) == 1
    with tarfile.open(dest) as tar:
        assert sorted(tar.getnames()) == ["handoff.md", "manifest.json", "work.bundle"]


def test_a_newer_checkpoint_is_sent_once(repo, tmp_path):
    job_dir, taker = checkpointed(repo, tmp_path)
    server = Server()
    uploader = _CheckpointUploader(server, "job1", job_dir)
    assert uploader.tick()
    uploader.wait()
    assert not uploader.tick(), "already sent"
    another(repo, taker, "b")
    assert uploader.tick()
    uploader.wait()
    assert [c[1] for c in server.uploads()] == [1, 2]
    assert not (job_dir / UPLOAD_FILE).exists()


def test_a_network_failure_is_tried_again_with_the_newest(repo, tmp_path):
    job_dir, taker = checkpointed(repo, tmp_path)
    server = Server()
    server.upload_error = failure()
    uploader = _CheckpointUploader(server, "job1", job_dir)
    uploader.tick()
    uploader.wait()
    # Two more while the network is down; only the newest goes once it is back.
    another(repo, taker, "b")
    another(repo, taker, "c")
    server.upload_error = None
    uploader.tick()
    uploader.wait()
    assert [c[1] for c in server.uploads()] == [3]


@pytest.mark.parametrize("error", [failure(404), "web page"])
def test_a_server_without_checkpoints_is_not_asked_again(repo, tmp_path, error):
    job_dir, taker = checkpointed(repo, tmp_path)
    server = Server()
    if error == "web page":
        error = failure()
        error.no_api = True
    server.upload_error = error
    uploader = _CheckpointUploader(server, "job1", job_dir)
    uploader.tick()
    uploader.wait()
    another(repo, taker, "b")
    assert not uploader.tick()
    assert not uploader.flush()
    assert server.calls == [("upload failed", 1)]


def test_a_refused_checkpoint_is_not_sent_again_but_the_next_is(repo, tmp_path):
    job_dir, taker = checkpointed(repo, tmp_path)
    server = Server()
    server.upload_error = failure(400)
    uploader = _CheckpointUploader(server, "job1", job_dir)
    uploader.tick()
    uploader.wait()
    assert not uploader.tick()
    server.upload_error = None
    another(repo, taker, "b")
    assert uploader.tick()
    uploader.wait()
    assert [c[1] for c in server.uploads()] == [2]


def test_a_checkpoint_too_big_to_keep_is_not_sent(repo, tmp_path, monkeypatch):
    job_dir, _ = checkpointed(repo, tmp_path)
    monkeypatch.setattr(jobs, "MAX_UPLOAD_BYTES", 10)
    server = Server()
    uploader = _CheckpointUploader(server, "job1", job_dir)
    uploader.tick()
    uploader.wait()
    assert server.calls == [] and uploader.sent == 1


def test_the_reporter_sends_checkpoints_however_quiet_the_run(repo, tmp_path):
    job_dir, _ = checkpointed(repo, tmp_path)
    server = Server()
    reporter = _Reporter(server, "job1", None, _CheckpointUploader(server, "job1", job_dir))
    reporter("")
    reporter("")
    reporter.uploader.wait()
    assert len(server.uploads()) == 1


def test_the_client_posts_the_checkpoint_as_bytes(tmp_path, monkeypatch):
    sent = []

    def fake_request(self, method, path, payload=None, raw=None, raw_size=None):
        sent.append((method, path, raw.read(), raw_size))
        return {"checkpoint": {"seq": 3}}
    monkeypatch.setattr(JobClient, "_request", fake_request)
    body = tmp_path / "c.tar.gz"
    body.write_bytes(b"tarball")
    answer = JobClient("http://ng", "ws", token="t").upload_checkpoint("j1", 3, body)
    assert answer == {"seq": 3}
    assert sent == [("POST", "/api/registry/workspaces/ws/jobs/j1/checkpoint?seq=3",
                     b"tarball", 7)]


# --- what a report's answer asks for ---------------------------------------------------

@pytest.mark.parametrize("answer, reason", [
    ({"status": "running"}, None),
    ({"status": "cancelled"}, "cancelled"),
    ({"status": "moved", "movedTo": "job2"}, "moved"),
    ({"status": "running", "moveTo": "cloud"}, "move"),
])
def test_the_reporter_says_why_a_run_stops(answer, reason):
    server = Server()
    server.answer = answer
    reporter = _Reporter(server, "job1", None)
    assert reporter("text\n") is (reason is not None)
    assert reporter.stop_reason == reason
    if reason == "move":
        assert reporter.move_to == "cloud"
    if reason == "moved":
        assert reporter.moved_to == "job2"


# --- the last checkpoint, from outside the run -------------------------------------------

def test_the_last_checkpoint_is_taken_from_what_the_run_left(repo, tmp_path, config_dir):
    job_dir, _ = checkpointed(repo, tmp_path)
    path = config_dir / "projects" / "slug" / "s-1.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text('{"turn": 1}\n')
    (job_dir / "session.json").write_text(json.dumps(
        {"id": "s-1", "cwd": str(repo), "file": str(path)}))
    manifest = json.loads((job_dir / "checkpoint" / "manifest.json").read_text())
    manifest.update(spent={"costUsd": 0.75, "tokens": 9, "steps": 4}, outside=["/etc/x"])
    (job_dir / "checkpoint" / "manifest.json").write_text(json.dumps(manifest))
    (repo / "late.txt").write_text("written after the last periodic one")

    assert take_last(job_dir, "move")
    last = manifest_of(job_dir)
    assert last["seq"] == 2 and last["why"] == "move"
    assert last["spent"] == {"costUsd": 0.75, "tokens": 9, "steps": 4}
    assert last["outside"] == ["/etc/x"] and last["cwd"] == str(repo)
    assert last["session"] == {"id": "s-1", "copied": True}
    files = git(repo, "ls-tree", "-r", "--name-only", last["repo"]["checkpoint"]).split()
    assert "late.txt" in files


def test_no_last_checkpoint_without_a_job_directory(tmp_path):
    assert not take_last(tmp_path / "gone", "move")


# --- end to end: a run moved, a run failed -----------------------------------------------

@pytest.fixture
def config_dir(tmp_path, monkeypatch):
    path = tmp_path / "claude"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(path))
    return path


AGENT = r"""
import json, os, sys, time
from pathlib import Path
def emit(e): print(json.dumps(e), flush=True)
emit({"type": "system", "subtype": "init", "model": "m", "cwd": os.getcwd(),
      "session_id": "s-1"})
t = Path(os.environ["CLAUDE_CONFIG_DIR"]) / "projects" / "slug" / "s-1.jsonl"
t.parent.mkdir(parents=True, exist_ok=True)
t.write_text("{}\n")
Path("work.txt").write_text("half")
emit({"type": "assistant", "message": {"content": [{"type": "text", "text": "working"}]}})
if sys.argv[1] == "fail":
    emit({"type": "result", "subtype": "error_during_execution", "is_error": True,
          "result": "the API fell over", "num_turns": 2})
    sys.exit(1)
time.sleep(30)
"""


@pytest.fixture
def runner(repo, tmp_path, config_dir, monkeypatch):
    """_run_claimed on a stand-in agent, in `repo`, without tmux; returns
    (run, events, job_dir)."""
    script = tmp_path / "agent.py"
    script.write_text(AGENT)
    root = tmp_path / "jobs"
    monkeypatch.setattr(jobs, "JOB_ROOT", root)
    real_run_job = jobs.run_job
    monkeypatch.setattr(jobs, "run_job",
                        lambda *a, **kw: real_run_job(*a, tick_seconds=0.05, **kw))
    monkeypatch.setattr(jobs, "load_agent_rules", lambda client, scope=None: "")
    monkeypatch.setattr(jobs, "job_home", lambda job, strict=False: None)
    monkeypatch.setattr(jobs.shutil, "which", lambda name: None)
    monkeypatch.chdir(repo)
    events = []

    def run(server, how="wait"):
        monkeypatch.setattr(jobs, "claude_code_argv", lambda job, prompt, job_dir, client, **kw:
                            ([sys.executable, str(script), how], {}))
        job = Job.from_payload({"id": "job1", "model": "claude-code", "instructions": "x"})
        return _run_claimed(server, job, {}, lambda kind, job=None, detail="":
                            events.append((kind, detail)))
    return run, events, root / "job1"


class MovedWhenWorking(Server):
    """Answers reports with `then` once the agent has written its work."""

    def __init__(self, job_dir, then):
        super().__init__()
        self.job_dir, self.then = job_dir, then

    def report(self, job_id, **fields):
        self.calls.append(("report", fields))
        if (self.job_dir / "repo" / "work.txt").exists() and (
                self.job_dir / "session.json").exists():
            return dict(self.then)
        return {"status": "running"}


def test_a_run_asked_to_move_hands_over_its_last_checkpoint(runner):
    run, events, job_dir = runner
    server = MovedWhenWorking(job_dir, {"status": "running", "moveTo": "cloud"})
    assert run(server) is False

    upload = server.uploads()[-1]
    assert upload[3]["why"] == "move"
    assert "work.bundle" in upload[2] and "session.jsonl" in upload[2]
    # Reported moved after the last checkpoint went up, and nothing after.
    kinds = [c[0] if c[0] != "report" else c[1]["status"] for c in server.calls]
    assert kinds[-2:] == ["upload", "moved"]
    assert events[-1] == ("moved", "cloud")
    # The worktree and the checkpoint stay.
    assert (job_dir / "repo" / "work.txt").read_text() == "half"
    assert (job_dir / "checkpoint" / "manifest.json").exists()
    assert git(job_dir / "repo", "rev-parse", REF_PREFIX + "job1")


def test_a_move_whose_checkpoint_cannot_go_up_is_reported_moved_anyway(runner):
    run, events, job_dir = runner
    server = MovedWhenWorking(job_dir, {"status": "running", "moveTo": "cloud"})
    server.upload_error = failure(404)
    run(server)
    assert server.calls[-1][0] == "report" and server.calls[-1][1]["status"] == "moved"
    assert events[-1] == ("moved", "cloud")


def test_a_run_the_server_already_moved_stops_and_keeps_its_work(runner):
    run, events, job_dir = runner
    server = MovedWhenWorking(job_dir, {"status": "moved", "movedTo": "job2"})
    run(server)
    assert events[-1] == ("moved", "job2")
    reports = [c[1]["status"] for c in server.calls if c[0] == "report"]
    assert "moved" not in reports, "nothing more to hand over"
    assert (job_dir / "repo" / "work.txt").read_text() == "half"
    assert (job_dir / "session.json").exists(), "not discarded"


def test_a_failed_run_sends_its_error_checkpoint_before_the_error(runner):
    run, events, _ = runner
    server = Server()
    assert run(server, how="fail") is False
    upload = server.uploads()[-1]
    assert upload[3]["why"] == "error"
    assert server.calls[-1][0] == "report" and server.calls[-1][1]["status"] == "error"
    assert server.calls.index(upload) < len(server.calls) - 1
    assert events[-1][0] == "failed"


def test_a_failed_run_on_an_older_server_still_reports_its_error(runner):
    run, _, _ = runner
    server = Server()
    server.upload_error = failure(404)
    run(server, how="fail")
    assert server.calls[-1][1]["status"] == "error"

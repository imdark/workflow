"""Checkpoints a run sends up, and a run handed over when it is moved
(docs/MOBILE_AGENTS.md, phase 2).

Real git repos in tmp_path; the server is a stub client.
"""

import io
import json
import subprocess

import pytest

from workflow.deploy.checkpoint import REF_PREFIX, Checkpointer, run_base
from workflow.deploy.job_exec import Narrator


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
                            capture_output=True, text=True)
    assert start["base"] in verify.stdout + verify.stderr

"""`wf agent worktrees`: what agent jobs left in their own worktrees, and
which can go (see workflow/deploy/job_worktrees.py). Real git repos."""

import json
import os
import subprocess
import sys

import pytest
from typer.testing import CliRunner

from workflow.deploy import job_worktrees


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def main(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    root = tmp_path / "main"
    subprocess.run(["git", "clone", "-q", str(origin), str(root)], check=True, capture_output=True)
    git(root, "commit", "-q", "--allow-empty", "-m", "start")
    git(root, "push", "-q", "origin", "HEAD:main")
    git(root, "fetch", "-q")
    return root


@pytest.fixture
def jobs(tmp_path):
    return tmp_path / "agent-jobs"


@pytest.fixture
def job(main, jobs):
    """A finished job's worktree on a branch of its own, with `commits` on it."""
    def make(name, commits=1, push=False, merge=False, dirty=False, ended=True):
        tree = jobs / name / "repo"
        tree.parent.mkdir(parents=True)
        git(main, "worktree", "add", "-q", "-b", name, str(tree), "origin/main")
        for i in range(commits):
            git(tree, "commit", "-q", "--allow-empty", "-m", f"{name} {i}")
        if push:
            git(tree, "push", "-q", "origin", name)
        if merge:
            git(tree, "push", "-q", "origin", "HEAD:main")
        if dirty:
            (tree / "draft.txt").write_text("not saved")
        if ended:
            (tree.parent / "exit_code").write_text("0")
        return tree
    return make


def look(jobs, status=lambda job_id: "done", merged_head=lambda repo, branch: None, processes=lambda: {}):
    return {tree.job_id: tree for tree in job_worktrees.find(jobs, status, merged_head, processes)}


def test_each_worktree_says_what_removing_it_would_lose(job, jobs):
    job("dirty", push=True, dirty=True)
    job("unpushed")
    job("pushed", push=True)
    job("merged", push=True, merge=True)
    job("untouched", commits=0)
    found = look(jobs)
    assert {name: tree.state for name, tree in found.items()} == {
        "dirty": "dirty", "unpushed": "unpushed", "pushed": "pushed", "merged": "merged", "untouched": "merged"}
    assert found["pushed"].branch == "pushed"


def test_a_squashed_pull_request_counts_as_merged_only_for_what_it_had(job, jobs):
    tree = job("squashed", push=True)
    at_merge = git(tree, "rev-parse", "HEAD")
    assert look(jobs, merged_head=lambda repo, branch: at_merge)["squashed"].state == "merged"
    git(tree, "commit", "-q", "--allow-empty", "-m", "after the merge")
    assert look(jobs, merged_head=lambda repo, branch: at_merge)["squashed"].state == "unpushed"


def test_only_merged_idle_ones_can_go(job, jobs):
    for name in ("running", "busy", "idle"):
        job(name, push=True, merge=True)
    job("open", push=True)
    found = look(jobs, status=lambda job_id: "running" if job_id == "running" else "done",
                 processes=lambda: {(jobs / "busy" / "repo" / "web").resolve(): ["node (41)"]})
    assert found["busy"].processes == ["node (41)"]
    assert [name for name, tree in found.items() if tree.can_go] == ["idle"]


def test_what_cannot_be_checked_stays(job, jobs):
    job("gone", push=True, merge=True)
    job("cut-off", push=True, merge=True, ended=False)
    # No server: a job that wrote its exit code has ended, the other may not have.
    found = look(jobs, status=lambda job_id: None)
    assert found["gone"].can_go and not found["cut-off"].can_go
    assert not look(jobs, processes=lambda: None)["gone"].can_go


def test_clean_removes_them_and_keeps_the_branch(job, jobs, main):
    merged, open_pr = job("merged", push=True, merge=True), job("open", push=True)
    for tree in look(jobs).values():
        if tree.can_go:
            assert job_worktrees.remove(tree)
    assert not merged.exists() and open_pr.exists()
    assert "merged" in git(main, "branch", "--list", "merged")
    # So a follow-up of the run gets its worktree back.
    assert json.loads((merged.parent / "worktree.json").read_text()) == {"branch": "merged"}


def test_a_change_since_the_look_stops_the_removal(job, jobs):
    tree = job("merged", push=True, merge=True)
    found = look(jobs)["merged"]
    (tree / "new.txt").write_text("just now")
    assert not job_worktrees.remove(found) and tree.exists()


def test_the_real_process_list_finds_one_working_inside(job, jobs):
    tree = job("merged", push=True, merge=True)
    child = subprocess.Popen([sys.executable, "-c", "print('up', flush=True); input()"], cwd=tree,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        child.stdout.readline()
        folders = job_worktrees.working_folders()
        if folders is None:
            pytest.skip("no lsof here")
        assert any(f"({child.pid})" in name for name in look(jobs, processes=lambda: folders)["merged"].processes)
    finally:
        child.communicate()


def test_the_command_lists_and_cleans(job, jobs, monkeypatch):
    from workflow import cli_agent
    from workflow.deploy import jobs as jobs_module

    merged, dirty = job("merged-job", push=True, merge=True), job("dirty-job", dirty=True)
    monkeypatch.setattr(jobs_module, "JOB_ROOT", jobs)
    monkeypatch.setattr(job_worktrees, "status_of", lambda: lambda job_id: "done")
    monkeypatch.setattr(job_worktrees, "merged_pr_head", lambda repo, branch: None)
    monkeypatch.setattr(job_worktrees, "working_folders", dict)
    listed = CliRunner().invoke(cli_agent.agent_app, ["worktrees"])
    assert listed.exit_code == 0 and "dirty" in listed.output and "merged" in listed.output
    assert merged.exists(), "listing removes nothing"
    cleaned = CliRunner().invoke(cli_agent.agent_app, ["worktrees", "--clean"])
    assert "Removed 1" in cleaned.output
    assert not merged.exists() and dirty.exists()


def test_the_command_with_nothing_there(jobs, monkeypatch):
    from workflow import cli_agent
    from workflow.deploy import jobs as jobs_module
    monkeypatch.setattr(jobs_module, "JOB_ROOT", jobs)
    assert "No agent job has a worktree" in CliRunner().invoke(cli_agent.agent_app, ["worktrees"]).output

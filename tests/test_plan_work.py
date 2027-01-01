"""A plan step's code on the device runner: its branch, its merges, its lane."""
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from workflow.deploy import plan_work
from workflow.deploy.jobs import Job, run_settings
from workflow.deploy.plan_work import Work, WorkError

ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
       "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
       "GIT_CONFIG_GLOBAL": os.devnull}


def sh(cwd, *args) -> str:
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True,
                          text=True, env=ENV).stdout.strip()


@pytest.fixture(autouse=True)
def git_env(monkeypatch):
    for key in ("GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME",
                "GIT_COMMITTER_EMAIL", "GIT_CONFIG_GLOBAL"):
        monkeypatch.setenv(key, ENV[key])


@pytest.fixture
def origin(tmp_path):
    origin = tmp_path / "origin.git"
    sh(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    seed = tmp_path / "seed"
    sh(tmp_path, "init", "-q", "-b", "main", str(seed))
    (seed / "README.md").write_text("base\n")
    sh(seed, "add", "-A")
    sh(seed, "commit", "-q", "-m", "base")
    sh(seed, "remote", "add", "origin", str(origin))
    sh(seed, "push", "-q", "origin", "main")
    return origin


def checkout(tmp_path, origin, name) -> Path:
    path = tmp_path / name
    sh(tmp_path, "clone", "-q", str(origin), str(path))
    return path


def say(_line):
    pass


def done(path: Path, work: Work, file: str, text: str) -> None:
    """A step that wrote a file and ended well."""
    plan_work.prepare(str(path), work, say)
    (path / file).parent.mkdir(parents=True, exist_ok=True)
    (path / file).write_text(text)
    plan_work.commit_leftovers(str(path), work, say)
    plan_work.push(str(path), work, say)


def test_work_is_read_from_a_job_and_a_bad_branch_is_refused():
    assert plan_work.work_of(None) is None
    assert Job.from_payload({"id": "j"}).work is None
    job = Job.from_payload({"id": "j", "work": {"branch": "plan/a/b", "merge": ["plan/a/c"],
                                                "writablePaths": ["server/**"], "fresh": True}})
    assert plan_work.work_of(job.work) == Work("plan/a/b", ["plan/a/c"], ["server/**"], True)
    assert plan_work.work_of({"branch": None, "merge": []}) == Work()
    for bad in ({"branch": "--upload-pack=x"}, {"branch": None, "merge": ["a..b"]},
                {"branch": None, "merge": ["a b"]}, {"branch": None, "writablePaths": "server"},
                "plan/a/b"):
        with pytest.raises(WorkError):
            plan_work.work_of(bad)


def test_globs_match_as_the_server_matches_them():
    assert plan_work.in_lane("server/src/a.ts", ["server/**"])
    assert not plan_work.in_lane("serverX/a.ts", ["server/**"])
    assert plan_work.in_lane("docs/a.md", ["docs/*.md"])
    assert not plan_work.in_lane("docs/deep/a.md", ["docs/*.md"])
    assert plan_work.in_lane("tools/x.spec.ts", ["tools/**/*.spec.ts"])
    assert plan_work.in_lane("tools/a/b/x.spec.ts", ["tools/**/*.spec.ts"])
    assert not plan_work.in_lane("aXb", ["a.b"])


def test_an_edit_outside_the_paths_is_refused_and_files_outside_the_repo_are_let_be(tmp_path):
    top = str(tmp_path)
    paths = ["server/**"]
    assert plan_work.refusal("server/a.ts", top, top, paths) is None
    assert plan_work.refusal(str(tmp_path / "server" / "a.ts"), top, top, paths) is None
    assert "outside the paths" in plan_work.refusal("web/a.ts", top, top, paths)
    assert "a.ts" in plan_work.refusal("../a.ts", str(tmp_path / "server"), top, paths)
    assert plan_work.refusal("/elsewhere/scratch.txt", top, top, paths) is None
    assert plan_work.refusal("web/a.ts", top, top, None) is None
    assert "only reads" in plan_work.refusal("server/a.ts", top, top, [])


def test_a_steps_work_reaches_the_next_step_through_its_branch(tmp_path, origin):
    first = checkout(tmp_path, origin, "first")
    done(first, Work(branch="plan/abc/backend"), "server.ts", "api\n")
    assert sh(first, "status", "--porcelain") == ""

    second = checkout(tmp_path, origin, "second")
    plan_work.prepare(str(second), Work(branch="plan/abc/web", merge=["plan/abc/backend"]), say)
    assert (second / "server.ts").read_text() == "api\n"
    assert sh(second, "rev-parse", "--abbrev-ref", "HEAD") == "plan/abc/web"


def test_a_later_attempt_goes_on_from_the_branch_or_starts_it_again(tmp_path, origin):
    work = Work(branch="plan/abc/backend")
    done(checkout(tmp_path, origin, "first"), work, "one.ts", "1\n")

    again = checkout(tmp_path, origin, "again")
    plan_work.prepare(str(again), work, say)
    assert (again / "one.ts").read_text() == "1\n"

    fresh = checkout(tmp_path, origin, "fresh")
    done(fresh, Work(branch="plan/abc/backend", fresh=True), "two.ts", "2\n")
    # Its push replaces the rejected attempt's branch.
    assert sh(origin, "ls-tree", "--name-only", "plan/abc/backend") == "README.md\ntwo.ts"


def test_the_branch_is_taken_even_when_an_earlier_worktree_still_holds_it(tmp_path, origin):
    repo = checkout(tmp_path, origin, "repo")
    work = Work(branch="plan/abc/backend")
    one = tmp_path / "one"
    sh(repo, "worktree", "add", "-q", "--detach", str(one), "HEAD")
    plan_work.prepare(str(one), work, say)
    two = tmp_path / "two"
    sh(repo, "worktree", "add", "-q", "--detach", str(two), "HEAD")
    plan_work.prepare(str(two), work, say)
    assert sh(two, "rev-parse", "--abbrev-ref", "HEAD") == "plan/abc/backend"


def test_a_reading_step_gets_the_code_and_no_branch(tmp_path, origin):
    done(checkout(tmp_path, origin, "first"), Work(branch="plan/abc/backend"), "one.ts", "1\n")
    reader = checkout(tmp_path, origin, "reader")
    work = Work(merge=["plan/abc/backend"], writable_paths=[])
    plan_work.prepare(str(reader), work, say)
    assert (reader / "one.ts").read_text() == "1\n"
    assert sh(reader, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    (reader / "stray.txt").write_text("x")
    plan_work.commit_leftovers(str(reader), work, say)
    plan_work.push(str(reader), work, say)
    # Left for the run's changes to report, and the server to reject.
    assert "stray.txt" in sh(reader, "status", "--porcelain")


def test_whether_merged_work_changed_code_and_when_it_cannot_tell_it_did(tmp_path, origin):
    done(checkout(tmp_path, origin, "a"), Work(branch="plan/abc/docs"), "docs/guía.md", "hola\n")
    done(checkout(tmp_path, origin, "b"), Work(branch="plan/abc/backend"), "server.ts", "api\n")
    reader = checkout(tmp_path, origin, "reader")
    start = plan_work.head(str(reader))
    plan_work.prepare(str(reader), Work(merge=["plan/abc/docs"]), say)
    assert plan_work.merged_code(str(reader), start) is False
    plan_work.prepare(str(reader), Work(merge=["plan/abc/backend"]), say)
    assert plan_work.merged_code(str(reader), start) is True
    assert plan_work.merged_code(str(reader), "gone") is True
    assert plan_work.merged_code(str(reader), None) is True
    assert plan_work.head(str(tmp_path)) is None


def test_where_merging_began_is_kept_while_the_worktree_is(tmp_path, origin):
    done(checkout(tmp_path, origin, "a"), Work(branch="plan/abc/backend"), "server.ts", "api\n")
    job, reader = tmp_path / "job", checkout(tmp_path, origin, "reader")
    job.mkdir()
    begin = plan_work.head(str(reader))
    assert plan_work.merge_start(job, str(reader)) == begin
    plan_work.prepare(str(reader), Work(merge=["plan/abc/backend"]), say)
    # Ended between the merge and the note of it, then after both.
    assert plan_work.merge_start(job, str(reader)) == begin
    plan_work.merges_done(job, str(reader), begin)
    assert plan_work.merge_start(job, str(reader)) == begin
    # Made again without the merged work: it begins where it stands now.
    again = checkout(tmp_path, origin, "again")
    commit = plan_work.head(str(again))
    plan_work.merges_done(job, str(reader), "0" * 40)
    assert plan_work.merge_start(job, str(again)) == commit
    (job / plan_work.MERGED_FILE).write_text("[]")
    assert plan_work.merge_start(job, str(reader)) == plan_work.head(str(reader))


def test_branches_that_do_not_merge_are_named_and_no_merge_is_left_half_done(tmp_path, origin):
    for name in ("a", "b"):
        done(checkout(tmp_path, origin, name), Work(branch=f"plan/abc/{name}"), "README.md", f"from {name}\n")
    both = checkout(tmp_path, origin, "both")
    with pytest.raises(WorkError, match="plan/abc/b conflicts"):
        plan_work.prepare(str(both), Work(merge=["plan/abc/a", "plan/abc/b"]), say)
    assert sh(both, "status", "--porcelain") == ""


def test_it_fails_in_words_outside_a_checkout_and_for_a_branch_that_is_not_there(tmp_path, origin):
    with pytest.raises(WorkError, match="no checkout"):
        plan_work.prepare(str(tmp_path), Work(branch="plan/a/b"), say)
    repo = checkout(tmp_path, origin, "repo")
    with pytest.raises(WorkError, match="Couldn't fetch plan/abc/gone"):
        plan_work.prepare(str(repo), Work(branch="plan/a/b", merge=["plan/abc/gone"]), say)


def hook(work_file, tool_input, cwd) -> dict:
    out = io.StringIO()
    stdin = io.StringIO(json.dumps({"tool_name": "Edit", "tool_input": tool_input, "cwd": str(cwd)}))
    assert plan_work.main([str(work_file)], stdin, out) == 0
    return json.loads(out.getvalue() or "{}")


def test_the_hook_refuses_an_edit_outside_the_paths(tmp_path, origin):
    repo = checkout(tmp_path, origin, "repo")
    work_file = tmp_path / "work.json"
    work_file.write_text(json.dumps({"branch": "plan/a/b", "merge": [], "writablePaths": ["server/**"]}))
    assert hook(work_file, {"file_path": "server/a.ts"}, repo) == {}
    refused = hook(work_file, {"file_path": str(repo / "web" / "a.ts")}, repo)
    assert refused["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert "web/a.ts is outside" in refused["hookSpecificOutput"]["permissionDecisionReason"]
    assert hook(work_file, {"notebook_path": "web/n.ipynb"}, repo)["hookSpecificOutput"]
    # No limit: nothing is refused.
    work_file.write_text(json.dumps({"branch": "plan/a/b", "merge": [], "writablePaths": None}))
    assert hook(work_file, {"file_path": "web/a.ts"}, repo) == {}
    # A lane that cannot be read lets nothing by.
    work_file.write_text("not json")
    assert hook(work_file, {"file_path": "server/a.ts"}, repo)["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_the_hook_runs_as_a_module(tmp_path, origin):
    repo = checkout(tmp_path, origin, "repo")
    work_file = tmp_path / "work.json"
    work_file.write_text(json.dumps({"branch": None, "merge": [], "writablePaths": []}))
    proc = subprocess.run(
        [sys.executable, "-m", "workflow.deploy.plan_work", str(work_file)],
        input=json.dumps({"tool_name": "Write", "tool_input": {"file_path": "a.ts"}, "cwd": str(repo)}),
        capture_output=True, text=True)
    assert proc.returncode == 0
    assert "only reads" in json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecisionReason"]


def test_a_run_with_work_gets_the_hook_and_one_without_does_not(tmp_path):
    plain = json.loads(run_settings(tmp_path / "mcp.json"))
    assert [h["matcher"] for h in plain["hooks"]["PreToolUse"]] == ["WebFetch", "Bash"]
    assert not (tmp_path / "work.json").exists()

    work = {"branch": "plan/a/b", "merge": [], "writablePaths": ["server/**"], "fresh": False}
    with_work = json.loads(run_settings(tmp_path / "mcp.json", work=work))
    lane, = [h for h in with_work["hooks"]["PreToolUse"] if h["matcher"] == plan_work.EDIT_TOOLS]
    assert "workflow.deploy.plan_work" in lane["hooks"][0]["command"]
    assert json.loads((tmp_path / "work.json").read_text()) == work


def run_job_process(job_dir: Path, cwd: Path, code: str, work: dict) -> dict:
    """The job process (job_exec) on a stand-in agent that runs `code` in the checkout."""
    from workflow.deploy import job_exec

    job_dir.mkdir()
    (job_dir / "cmd.json").write_text(json.dumps(
        {"argv": [sys.executable, "-c", code], "provider": "x", "cwd": str(cwd), "work": work}))
    job_exec.run(job_dir, out=io.StringIO())
    return json.loads((job_dir / "result.json").read_text())


def test_the_job_process_puts_a_steps_work_on_its_branch_and_reports_only_its_own(tmp_path, origin):
    backend = checkout(tmp_path, origin, "backend")
    outcome = run_job_process(
        tmp_path / "job1", backend, "open('server.ts', 'w').write('api')",
        {"branch": "plan/abc/backend", "merge": [], "writablePaths": ["server.ts"], "fresh": False})
    assert outcome["error"] is None
    assert [s["path"] for s in outcome["changes"]["git"]["stat"]] == ["server.ts"]
    assert len(outcome["changes"]["git"]["commits"]) == 1
    assert sh(origin, "ls-tree", "--name-only", "plan/abc/backend") == "README.md\nserver.ts"

    # The next step starts with that work merged, and its changes are its own.
    web = checkout(tmp_path, origin, "web")
    outcome = run_job_process(
        tmp_path / "job2", web, "open('web.ts', 'w').write(open('server.ts').read() + ' ui')",
        {"branch": "plan/abc/web", "merge": ["plan/abc/backend"], "writablePaths": None, "fresh": False})
    assert outcome["error"] is None
    assert [s["path"] for s in outcome["changes"]["git"]["stat"]] == ["web.ts"]
    assert (web / "web.ts").read_text() == "api ui"


def test_a_step_whose_earlier_work_is_missing_fails_before_the_agent_starts(tmp_path, origin):
    repo = checkout(tmp_path, origin, "repo")
    outcome = run_job_process(
        tmp_path / "job", repo, "open('ran.txt', 'w').write('x')",
        {"branch": None, "merge": ["plan/abc/gone"], "writablePaths": [], "fresh": False})
    assert "Couldn't fetch plan/abc/gone" in outcome["error"]
    assert not (repo / "ran.txt").exists()


@pytest.mark.parametrize("answer, pushed", [("Push it", True), ("Don't push", False)])
def test_a_step_that_adds_a_ci_workflow_is_pushed_only_with_a_yes(tmp_path, origin, monkeypatch, answer, pushed):
    from workflow.deploy import push_guard

    asked = []

    class Person:
        def ask(self, kind, text, **kw):
            asked.append(text)
            return {"answer": answer}
    monkeypatch.setattr(push_guard, "questions_for", lambda path: Person())
    outcome = run_job_process(
        tmp_path / "job", checkout(tmp_path, origin, "repo"),
        "import os; os.makedirs('.github/workflows'); open('.github/workflows/ci.yml', 'w').write('on: push')",
        {"branch": "plan/abc/ci", "merge": [], "writablePaths": None, "fresh": False})
    assert len(asked) == 1 and ".github/workflows/ci.yml" in asked[0]
    assert (outcome["error"] is None) is pushed
    assert ("plan/abc/ci" in sh(origin, "branch", "--list")) is pushed


def test_a_failed_run_keeps_its_work_off_the_remote(tmp_path, origin):
    repo = checkout(tmp_path, origin, "repo")
    outcome = run_job_process(
        tmp_path / "job", repo, "open('half.ts', 'w').write('x'); raise SystemExit(3)",
        {"branch": "plan/abc/backend", "merge": [], "writablePaths": None, "fresh": False})
    assert outcome["error"]
    assert "plan/abc/backend" not in sh(origin, "branch", "--list")

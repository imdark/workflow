"""Tests for learning facts from merged pull requests and commits."""

import json
import re
import subprocess

import pytest
from typer.testing import CliRunner

from workflow import git_facts, recall
from workflow.conversation_store import build_store
from workflow.conversation_store.base import Summary

KEY = "repo:someone/web"


@pytest.fixture
def store(tmp_path):
    s = build_store("sqlite", {"path": str(tmp_path / "conv.db")})
    yield s
    s.close()


@pytest.fixture(autouse=True)
def own_state(tmp_path, monkeypatch):
    monkeypatch.setattr(git_facts, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(recall, "USAGE_FILE", tmp_path / "usage.json")


class Repo:
    def __init__(self, path):
        self.path, self.clock = path, 1_760_000_000
        path.mkdir()
        self.git("init", "-q", "-b", "main")
        self.git("remote", "add", "origin", "git@github.com:Someone/web.git")

    def git(self, *args):
        self.clock += 60
        env = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
               "GIT_COMMITTER_EMAIL": "t@t", "GIT_AUTHOR_DATE": f"{self.clock} +0000",
               "GIT_COMMITTER_DATE": f"{self.clock} +0000", "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
               "GIT_CONFIG_GLOBAL": "/dev/null"}
        return subprocess.run(["git", "-C", str(self.path), *args], check=True, env=env,
                              capture_output=True, text=True).stdout.strip()

    def commit(self, message, name="a.txt", text=None):
        (self.path / name).write_text(text or f"{message}\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def merge_pr(self, number, title, *messages):
        self.git("checkout", "-q", "-b", f"pr-{number}")
        for i, message in enumerate(messages):
            self.commit(message, name=f"pr{number}-{i}.txt")
        self.git("checkout", "-q", "main")
        self.git("merge", "-q", "--no-ff", f"pr-{number}", "-m",
                 f"Merge pull request #{number} from someone/pr-{number}\n\n{title}")
        return self.git("rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path / "web")


@pytest.fixture
def llm(monkeypatch):
    """Answers with one fact per change, and keeps the prompts."""
    prompts = []

    def run(prompt, config=None, timeout=0):
        prompts.append(prompt)
        sources = re.findall(r"^=== (\S+) ", prompt, re.MULTILINE)
        return json.dumps([{"type": "decision", "content": f"Chose {s} because of a crash",
                            "source": s, "confidence": 0.9} for s in sources])
    monkeypatch.setattr("workflow.ladder._run_llm", run)
    return prompts


def _import(store, repo, **kw):
    return git_facts.import_history(store, str(repo.path), {}, prs=kw.pop("prs", {}), **kw)


def test_repo_key_is_the_same_from_every_worktree(repo, tmp_path):
    repo.commit("one")
    repo.git("worktree", "add", "-q", str(tmp_path / "other"))
    assert git_facts.repo_key(str(repo.path)) == git_facts.repo_key(str(tmp_path / "other")) == KEY

    repo.git("remote", "set-url", "origin", "https://github.com/Someone/web.git")
    assert git_facts.repo_key(str(repo.path)) == KEY

    repo.git("remote", "remove", "origin")
    assert git_facts.repo_key(str(tmp_path / "other")) == "repo:web"
    assert git_facts.repo_key(None) is None
    (tmp_path / "plain").mkdir()
    assert git_facts.repo_key(str(tmp_path / "plain")) is None


def test_a_pull_request_is_one_change_and_its_commits_are_not_listed_again(repo):
    direct = repo.commit("Direct commit\n\nwhy it was made")
    merge = repo.merge_pr(7, "Use a queue", "queue: first", "queue: second")
    squash = repo.commit("Retry uploads (#8)", name="b.txt")
    prs = {merge: {"number": 7, "title": "Use a queue", "body": "Uploads were lost."}}

    changes = git_facts.history(str(repo.path), "main", prs)

    assert [(c.sha, c.source) for c in changes] == [(squash, "#8"), (merge, "#7"), (direct, direct[:9])]
    assert changes[1].body == "Uploads were lost."
    assert sorted(changes[1].commits) == ["queue: first", "queue: second"]
    assert changes[2].body == "why it was made"


def test_a_release_pull_request_does_not_hide_the_ones_inside_it(repo):
    repo.commit("base")
    repo.git("checkout", "-q", "-b", "stage")
    repo.git("branch", "-q", "-f", "main")
    repo.git("checkout", "-q", "-b", "feature")
    repo.commit("queue: first", name="q.txt")
    repo.git("checkout", "-q", "stage")
    repo.git("merge", "-q", "--no-ff", "feature", "-m", "Merge pull request #7 from someone/feature\n\nUse a queue")
    repo.commit("Retry uploads (#8)", name="r.txt")
    repo.commit("fix the release", name="f.txt")
    repo.git("checkout", "-q", "main")
    repo.git("merge", "-q", "--no-ff", "stage", "-m", "Merge pull request #9 from someone/stage\n\nRelease")

    changes = git_facts.history(str(repo.path), "main", {})

    assert [c.source for c in changes[:3]] == ["#9", "#8", "#7"]
    assert [c.commits for c in changes[:3]] == [["fix the release"], [], ["queue: first"]]
    assert [c.title for c in changes[3:]] == ["base"]


def test_without_gh_the_merge_commit_names_the_pull_request(repo):
    repo.commit("one")
    repo.merge_pr(7, "Use a queue", "queue: first")

    change = git_facts.history(str(repo.path), "main", {})[0]

    assert (change.pr, change.title) == (7, "Use a queue")


def test_a_branch_sync_is_skipped_but_its_commits_are_kept(repo):
    repo.commit("base")
    repo.git("checkout", "-q", "-b", "side")
    repo.commit("on the side", name="side.txt")
    repo.git("checkout", "-q", "main")
    repo.commit("on main", name="main.txt")
    repo.git("merge", "-q", "side", "-m", "Merge branch 'side'")

    titles = {c.title for c in git_facts.history(str(repo.path), "main", {})}

    assert titles == {"base", "on the side", "on main"}


def test_a_change_is_rendered_with_its_diff_and_without_noise(repo):
    repo.commit("one")
    repo.commit("Pin the parser\n\n2.0 drops comments.\n\nCo-Authored-By: Bot <b@b>", name="parser.txt")
    repo.commit("lock", name="yarn.lock", text="resolved-thing\n")
    lock, pin, _ = git_facts.history(str(repo.path), "main", {})

    text = git_facts.render_change(str(repo.path), pin)

    assert "2.0 drops comments." in text and "+Pin the parser" in text
    assert "Bot" not in text.split("--- diff")[0]
    assert "resolved-thing" not in git_facts.render_change(str(repo.path), lock)


def test_the_diff_of_a_merge_is_what_the_pull_request_brought_in(repo):
    repo.commit("one")
    merge = repo.merge_pr(7, "Use a queue", "queue: first", "queue: second")

    diff = git_facts._diff(str(repo.path), merge)

    assert "+queue: first" in diff and "+queue: second" in diff


def test_passes_go_deeper_then_pick_up_what_is_new(repo, store, llm):
    for i in range(5):
        repo.commit(f"change {i}")

    first = _import(store, repo, size=2)
    second = _import(store, repo, size=2)
    assert (first.changes, first.remaining, second.changes, second.remaining) == (2, 3, 2, 1)
    assert ") change 4" in llm[0] and ") change 2" not in llm[0]
    assert ") change 2" in llm[1] and ") change 4" not in llm[1]

    repo.commit("brand new")
    assert _import(store, repo, size=1).remaining == 1
    assert "brand new" in llm[2]
    assert _import(store, repo, size=50).remaining == 0
    assert _import(store, repo, size=50).changes == 0
    assert len(llm) == 4


def test_history_stops_at_the_maximum(repo):
    for i in range(4):
        repo.commit(f"change {i}")

    changes = git_facts.history(str(repo.path), "main", {}, limit=3)

    assert [c.title for c in changes] == ["change 3", "change 2", "change 1"]


@pytest.mark.parametrize("reply", [None, "Sorry, I can't do that."])
def test_changes_stay_unread_when_the_provider_gives_no_answer(repo, store, monkeypatch, reply):
    repo.commit("one")
    monkeypatch.setattr("workflow.ladder._run_llm", lambda *a, **kw: reply)

    result = _import(store, repo)

    assert (result.failed, result.changes, result.remaining) == (True, 0, 1)
    assert git_facts._load_seen(KEY) == set()


def test_no_facts_is_an_answer(repo, store, monkeypatch):
    repo.commit("one")
    monkeypatch.setattr("workflow.ladder._run_llm", lambda *a, **kw: "```json\n[]\n```")

    result = _import(store, repo)

    assert (result.failed, result.changes, result.remaining, result.facts) == (False, 1, 0, [])


def test_a_fact_that_names_no_change_of_the_batch_is_dropped(repo, store, monkeypatch):
    sha = repo.commit("one")
    monkeypatch.setattr("workflow.ladder._run_llm", lambda *a, **kw: json.dumps([
        {"type": "decision", "content": "made up", "source": "#999"},
        {"type": "decision", "content": "no source"},
        {"type": "decision", "content": "real", "source": sha[:9]}]))

    assert [f["content"] for f in _import(store, repo).facts] == ["real"]


def test_batches_fit_one_argument_and_know_earlier_facts(repo, store, llm, monkeypatch):
    for i in range(4):
        repo.commit(f"change {i}\n\n" + "é" * 500)
    monkeypatch.setattr(git_facts, "MAX_BATCH_BYTES", 2600)

    result = _import(store, repo)

    assert result.changes == 4 and len(llm) > 1
    assert "Already known" not in llm[0]
    assert result.facts[0]["content"] in llm[1].split("CHANGES:")[0]


def test_search_finds_repo_facts_next_to_the_tasks_own(repo, store, llm):
    repo.commit("one")
    repo.merge_pr(7, "Use a queue", "queue: first")
    _import(store, repo)
    store.save_summary(Summary(level="facts", task_key="T-1", session_id="s1", content=json.dumps(
        [{"type": "decision", "content": "The crash is in the uploader", "confidence": 1}])))

    hits = recall.search_facts("crash", "T-1", store=store, repo=KEY)

    assert hits[0]["content"] == "The crash is in the uploader"
    # Newest change first.
    assert (hits[1]["task_key"], hits[1]["source"]) == (KEY, "#7") and hits[1]["date"].startswith("2025-")
    assert len(hits) == 3
    # The PR number finds its facts, and other repositories' stay out.
    assert [h["source"] for h in recall.search_facts("#7", "T-1", store=store, repo=KEY)] == ["#7"]
    assert len(recall.search_facts("crash", "T-1", store=store, repo="repo:someone/else")) == 1
    # Listing a task's facts, and its prompt block, stay the task's own.
    assert len(recall.search_facts("", "T-1", store=store, repo=KEY)) == 1
    assert "because of a crash" not in recall.memory_block("T-1", store=store)


def test_the_mcp_tool_searches_the_repository_it_runs_in(repo, store, llm, monkeypatch):
    import asyncio
    from workflow import mcp

    repo.commit("one")
    _import(store, repo)
    monkeypatch.setattr(recall, "_store", lambda: store)
    monkeypatch.chdir(repo.path)

    tool = asyncio.run(mcp.mcp.get_tool("search_task_facts"))
    reply = tool.fn(query="crash", task_key="T-1")

    assert json.loads(reply)[0]["task_key"] == KEY


def test_the_command_runs_passes_and_guards_its_options(repo, store, llm, monkeypatch):
    from workflow import cli_proxy

    for i in range(3):
        repo.commit(f"change {i}")
    monkeypatch.setattr(cli_proxy, "_store", lambda: store)
    monkeypatch.setattr(cli_proxy, "_config", lambda: {})
    monkeypatch.setattr(git_facts, "merged_prs", lambda path: {})
    monkeypatch.setattr(git_facts.import_history, "__defaults__", (None, None, 1, None))
    run = CliRunner().invoke

    result = run(cli_proxy.mem_app, ["import", "--git", "--repo", str(repo.path), "--passes", "2"])
    assert result.exit_code == 0, result.output
    assert len(llm) == 2 and "1 older change(s) left" in result.output

    result = run(cli_proxy.mem_app, ["import", "--git", "--repo", str(repo.path), "--passes", "9"])
    assert len(llm) == 3 and "all read" in result.output

    assert run(cli_proxy.mem_app, ["import", "--git", "--task", "T-1"]).exit_code == 2
    assert run(cli_proxy.mem_app, ["import", "--repo", "x"]).exit_code == 2


def test_merged_prs_survives_a_missing_gh():
    from workflow.pr import PrError

    def broken(args, cwd=None):
        raise PrError("gh (the GitHub CLI) is not installed")

    assert git_facts.merged_prs(".", run=broken) == {}
    listed = json.dumps([{"number": 7, "title": "t", "body": "", "mergeCommit": {"oid": "abc"}},
                         {"number": 6, "title": "t", "body": "", "mergeCommit": None}])
    assert list(git_facts.merged_prs(".", run=lambda args, cwd=None: listed)) == ["abc"]

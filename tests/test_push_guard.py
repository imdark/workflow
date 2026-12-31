"""A push that changes what runs by itself waits for a person (see
workflow/deploy/push_guard.py). Real git repos, a fake person."""

import json
import os
import subprocess
from io import StringIO

import pytest

from workflow.deploy import push_guard
from workflow.deploy.agent_mcp import JobCancelled


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                          check=True, capture_output=True, text=True).stdout.strip()


def write(root, name, text="x"):
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A clone on a task branch, level with the remote's main."""
    # Not this machine's git settings: a global ignore file hides .claude files.
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "no-config"))
    origin = tmp_path / "origin"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    write(origin, "app.py")
    write(origin, ".github/workflows/ci.yml", "on: push")
    git(origin, "add", "-A")
    git(origin, "commit", "-q", "-m", "start")
    root = tmp_path / "repo"
    subprocess.run(["git", "clone", "-q", str(origin), str(root)], check=True)
    git(root, "checkout", "-q", "-b", "task")
    return root


class Person:
    def __init__(self, answer="Push it"):
        self.answer, self.asked = answer, []

    def ask(self, kind, text, options=None, **kw):
        if isinstance(self.answer, Exception):
            raise self.answer
        self.asked.append((kind, text, options))
        return {"answer": self.answer}


@pytest.fixture
def push(repo, tmp_path, monkeypatch):
    """Run a command past the guard; the reason it was refused, or None."""
    job_dir = tmp_path / "job"
    job_dir.mkdir()

    def make(command="git push origin task", person=None, cwd=repo):
        monkeypatch.setattr(push_guard, "questions_for", lambda path: person)
        out = StringIO()
        hook_input = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(cwd)}
        assert push_guard.main([str(job_dir / "mcp.json")], StringIO(json.dumps(hook_input)), out) == 0
        if not out.getvalue():
            return None
        decision = json.loads(out.getvalue())["hookSpecificOutput"]
        assert decision["permissionDecision"] == "deny"
        return decision["permissionDecisionReason"]
    return make


def commit(repo, name, text="x"):
    write(repo, name, text)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", name)


def test_an_ordinary_push_goes_ahead_unasked(repo, push):
    commit(repo, "app.py", "y")
    person = Person()
    assert push(person=person) is None and person.asked == []


@pytest.mark.parametrize("name", [
    ".github/workflows/release.yml", ".claude/settings.json", ".claude/hooks/start.sh",
    ".claude/agents/audit.md", ".mcp.json", ".vscode/tasks.json", "plugin/hooks/hooks.json",
    "packages/app/.claude/settings.local.json",
])
def test_a_push_that_changes_what_runs_by_itself_asks_first(repo, push, name):
    commit(repo, name)
    person = Person()
    assert push(person=person) is None
    (kind, text, options), = person.asked
    # A question, which "Allow all" doesn't answer; a permission it would.
    assert kind == "question" and name in text and "Push it" in options


def test_a_no_stops_the_push_and_says_why(repo, push):
    commit(repo, ".mcp.json")
    reason = push(person=Person("Don't push"))
    assert ".mcp.json" in reason and "Don't push" in reason


def test_what_was_approved_is_not_asked_about_again_until_it_changes(repo, push):
    commit(repo, ".mcp.json", "one")
    person = Person()
    push(person=person)
    commit(repo, "app.py", "y")
    push(person=person)
    assert len(person.asked) == 1
    commit(repo, ".mcp.json", "two")
    push(person=person)
    assert len(person.asked) == 2


def test_a_refused_push_is_asked_about_again(repo, push):
    commit(repo, ".mcp.json")
    push(person=Person("Don't push"))
    person = Person()
    push(person=person)
    assert len(person.asked) == 1


def test_work_committed_by_the_same_command_counts(repo, push):
    write(repo, ".github/workflows/new.yml")
    person = Person()
    push("git add -A && git commit -m x && git push", person)
    assert ".github/workflows/new.yml" in person.asked[0][1]


def test_a_change_that_came_in_with_the_base_branch_is_not_the_runs(repo, push, tmp_path):
    commit(tmp_path / "origin", ".github/workflows/ci.yml", "on: [push, pull_request]")
    git(repo, "fetch", "-q")
    commit(repo, "app.py", "y")
    git(repo, "merge", "-q", "-m", "merge", "origin/main")
    person = Person()
    assert push(person=person) is None and person.asked == []


def test_a_skills_text_is_not_held_but_one_that_grants_itself_tools_is(repo, push):
    commit(repo, ".claude/skills/verify/features/agents.md", "How to reach the agents page")
    commit(repo, ".claude/skills/verify/SKILL.md", "---\nname: verify\n---\nLook at it.")
    person = Person()
    assert push(person=person) is None and person.asked == []
    commit(repo, ".claude/skills/verify/SKILL.md", "---\nname: verify\nallowed-tools: Bash\n---\nLook at it.")
    push(person=person)
    assert ".claude/skills/verify/SKILL.md" in person.asked[0][1]


@pytest.mark.parametrize("command, pushes", [
    ("git push", True), ("git -C /r push -u origin x", True), ("git -c a=b push", True),
    ("cd /r && git push --force", True), ("bash -c 'git push'", True), ("/usr/bin/git push", True),
    ("wf done --task X-1", True), ("scripts/task-git.sh push", True), ("gh pr create --fill", True),
    ("echo $(git push)", True), ("git push origin $(git branch --show-current)", True),
    ("git commit -F - <<EOF\ndon't\nEOF\ngit push", True), ("git log $(git merge-base a b)", False),
    ("git status", False),("git log --grep push", False), ("git commit -m 'push the button'", False),
    ("git stash push -m x", False), ("echo git", False), ("wf task show X-1", False),
])
def test_which_commands_push(command, pushes):
    assert push_guard.is_push(command) is pushes


def test_the_repo_is_the_one_the_command_names(repo, push, tmp_path):
    commit(repo, ".mcp.json")
    person = Person()
    push(f"git -C {repo} push", person, cwd=tmp_path)
    push(f"cd {repo} && git push", person, cwd=tmp_path)
    assert len(person.asked) == 1, "found both times, approved the first"


def test_a_branch_named_in_the_push_is_looked_at_too(repo, push):
    git(repo, "checkout", "-q", "-b", "other")
    commit(repo, ".mcp.json")
    git(repo, "checkout", "-q", "task")
    person = Person()
    push("git push origin other", person)
    assert ".mcp.json" in person.asked[0][1]


def test_a_file_left_out_of_a_plain_push_is_not_asked_about(repo, push):
    write(repo, ".mcp.json")
    person = Person()
    assert push("git push 2>&1 | tail -5", person) is None and person.asked == []
    push("wf done --task X-1", person)
    assert len(person.asked) == 1, "wf done commits what is there"


def test_the_person_sees_what_changed(repo, push):
    seen = []

    class Reader(Person):
        def ask(self, kind, text, detail=None, options=None, **kw):
            seen.append(detail)
            return {"answer": "Push it"}
    commit(repo, ".github/workflows/ci.yml", "on: pull_request_target")
    push(person=Reader())
    write(repo, ".mcp.json", "{}")
    push("git add -A && git commit -m x && git push", person=Reader())
    assert "+on: pull_request_target" in seen[0] and "-on: push" in seen[0]
    assert ".mcp.json" in seen[1]


def test_a_repo_with_no_remote_branch_yet_counts_everything(repo, push):
    git(repo, "remote", "remove", "origin")
    person = Person()
    push("git push -u new task", person)
    assert ".github/workflows/ci.yml" in person.asked[0][1]


def test_a_first_commit_in_a_new_repo_is_looked_at(push, tmp_path):
    new = tmp_path / "new"
    new.mkdir()
    git(new, "init", "-q", "-b", "main")
    write(new, ".mcp.json")
    person = Person()
    push("git add -A && git commit -m first && git push -u origin main", person, cwd=new)
    assert ".mcp.json" in person.asked[0][1]


def test_when_the_person_cannot_be_asked_the_push_waits(repo, push):
    commit(repo, ".mcp.json")
    assert "could not be asked" in push(person=Person(OSError("offline")))
    assert "could not be asked" in push(person=None)
    assert "cancelled" in push(person=Person(JobCancelled("the run is cancelled")))


def test_a_folder_it_cannot_make_out_is_no_way_around_it(repo, push, tmp_path):
    commit(repo, ".mcp.json")
    person = Person()
    for command in ('cd "$REPO" && git push', "git -C $(pwd)/repo push", "cd /no/such/folder; git push"):
        assert "folder" in push(command, person, cwd=tmp_path)
    assert person.asked == []


def test_a_git_error_holds_the_push(repo, push, monkeypatch):
    commit(repo, ".mcp.json")
    real = push_guard._git
    monkeypatch.setattr(push_guard, "_git", lambda folder, *args: None if args[0] == "diff" else real(folder, *args))
    person = Person()
    assert "could not be checked" in push(person=person) and person.asked == []


def test_names_a_mac_reads_the_same_way_count(repo, push):
    # core.ignoreCase and the disk decide what git records, so ask it nothing.
    assert push_guard.runs_by_itself(".Claude/settings.json") and push_guard.runs_by_itself(".MCP.json")
    (repo / "elsewhere").mkdir()
    (repo / ".claude").symlink_to("elsewhere")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "link")
    person = Person()
    push(person=person)
    assert "- .claude" in person.asked[0][1]


def test_outside_a_repo_the_guard_has_nothing_to_say(push, tmp_path):
    assert push(cwd=tmp_path) is None


def test_every_run_has_the_guard(tmp_path):
    from workflow.deploy.jobs import run_settings
    hooks = json.loads(run_settings(tmp_path / "mcp.json"))["hooks"]["PreToolUse"]
    guard, = [h for h in hooks if h["matcher"] == "Bash"]
    hook, = guard["hooks"]
    assert "workflow.deploy.push_guard" in hook["command"]
    # Waits for a person; and a guard that dies must not wave the push through.
    assert hook["timeout"] >= 24 * 60 * 60 and hook["onFailure"] == "block"

"""`wf ai` in a folder no project has: which project it is in is asked, and the folder added."""

import subprocess

import pytest
import yaml

from workflow import project_ask
from workflow.projects import project_for_path


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    """Two projects, in a config of their own (the path patched, as in test_claude_accounts)."""
    config = {"current_project": "personal", "projects": {
        "personal": {"name": "PERSONAL", "claude_config_dir": "/c/personal",
                     "repositories": {str(tmp_path / "notes"): {"base_branch": "main"}}},
        "work": {"name": "PAN", "claude_config_dir": "/c/work", "repositories": {}},
    }}
    path = tmp_path / "config.yaml"
    path.write_text(yaml.dump(config))
    monkeypatch.setattr("workflow.config.CFG", path)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    return path


def saved(path):
    return yaml.safe_load(path.read_text())["projects"]


def answers(*given):
    it = iter(given)
    return lambda prompt: next(it)


def repo(path, branch="trunk"):
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", branch, str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                    "--allow-empty", "-m", "first"], check=True)
    return path


def test_a_folder_is_added_to_the_project_chosen_by_its_repository(cfg, tmp_path):
    folder = repo(tmp_path / "security")
    (folder / "deep").mkdir()
    said = []
    got = project_ask.ask_project(str(folder / "deep"), "personal", ask=answers("2"), say=said.append)
    assert got == "work"
    assert saved(cfg)["work"]["repositories"] == {str(folder.resolve()): {"base_branch": "trunk"}}
    assert saved(cfg)["work"]["default_repo"] == str(folder.resolve())
    assert project_for_path(str(folder / "deep")) == "work"
    assert any("1. personal" in s for s in said) and any("2. work" in s for s in said)


def test_enter_leaves_it_as_it_was(cfg, tmp_path):
    folder = tmp_path / "scratch"
    folder.mkdir()
    before = cfg.read_text()
    assert project_ask.ask_project(str(folder), "personal", ask=answers(""), say=lambda s: None) is None
    assert cfg.read_text() == before


def test_a_new_project_is_named_tracked_and_given_a_login(cfg, tmp_path):
    folder = tmp_path / "robots"
    folder.mkdir()
    # A new one; a name taken first; Linear team pan; the work login (2nd known).
    got = project_ask.ask_project(str(folder), "personal",
                                  ask=answers("x", "n", "work", "robots", "pan", "2"), say=lambda s: None)
    assert got == "robots"
    new = saved(cfg)["robots"]
    assert new["task_backend"] == "linear" and new["linear"] == {"team": "PAN"}
    assert new["claude_config_dir"] == "/c/work"
    # (No repository: nothing to branch from.)
    assert new["repositories"] == {str(folder.resolve()): {}}


def test_a_new_project_with_markdown_tasks_and_a_login_of_its_own(cfg, tmp_path):
    folder = tmp_path / "garden"
    folder.mkdir()
    got = project_ask.ask_project(str(folder), None, ask=answers("n", "Garden", "", "n"), say=lambda s: None)
    new = saved(cfg)[got]
    assert new["task_backend"] == "markdown" and new["name"] == "GARDEN"
    assert new["claude_config_dir"].endswith(".claude-garden")


def test_folders_that_would_take_in_too_much_are_not_asked_about(cfg, tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    never = answers()
    # The home folder, and one holding a project's repository.
    assert project_ask.ask_project(str(home), "personal", ask=never, say=lambda s: None) is None
    assert project_ask.ask_project(str(tmp_path), "personal", ask=never, say=lambda s: None) is None


def test_only_a_session_at_a_terminal_asks(monkeypatch):
    from workflow.cli import asks_project
    monkeypatch.delenv("WF_PROJECT", raising=False)
    tty = type("T", (), {"isatty": lambda self: True})()
    for stream in ("stdin", "stdout", "stderr"):
        monkeypatch.setattr(f"sys.{stream}", tty)
    assert asks_project([]) and asks_project(["-r"])
    assert not any(asks_project(a) for a in (["-p", "hi"], ["--version"], ["mcp", "list"]))
    monkeypatch.setattr("sys.stdin", type("P", (), {"isatty": lambda self: False})())
    assert not asks_project([])

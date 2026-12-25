"""The Anthropic API key task runs sign in with (workflow/deploy/api_key.py)."""

import pytest

from workflow.deploy import api_key


@pytest.fixture
def stored(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    box = {"key": None}
    monkeypatch.setattr(api_key, "stored_key", lambda: box["key"])
    return box


def test_the_runners_environment_comes_before_the_keychain(stored, monkeypatch):
    stored["key"] = "sk-ant-keychain"
    assert api_key.task_api_key({}) == "sk-ant-keychain"
    assert api_key.key_source({}) == "the Keychain"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-env")
    assert api_key.task_api_key({}) == "sk-ant-env"
    assert api_key.key_source({}).startswith("ANTHROPIC_API_KEY")


def test_the_config_can_turn_it_off(stored):
    stored["key"] = "sk-ant-keychain"
    off = {"agent": {"api_key": False}}
    assert api_key.task_api_key(off) is None
    assert api_key.key_source(off).startswith("off")


def test_no_key_means_the_subscription(stored):
    assert api_key.task_api_key({}) is None
    assert "subscription" in api_key.key_source({})


def test_the_key_wins_over_the_other_logins():
    base = {"PATH": "/bin", "CLAUDE_CODE_OAUTH_TOKEN": "oauth", "ANTHROPIC_AUTH_TOKEN": "tok"}
    env = api_key.agent_env(base, {"ANTHROPIC_API_KEY": "sk-ant-x"})
    assert env == {"PATH": "/bin", "ANTHROPIC_API_KEY": "sk-ant-x"}
    # Without a key the runner's own login stays.
    assert api_key.agent_env(base, {"X": "1"}) == {**base, "X": "1"}


def test_the_agent_starts_on_the_key(tmp_path, monkeypatch):
    import json
    import sys

    from workflow.deploy import job_exec

    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "oauth")
    probe = "import os; print(os.environ.get('ANTHROPIC_API_KEY'), os.environ.get('CLAUDE_CODE_OAUTH_TOKEN'))"
    (tmp_path / "cmd.json").write_text(json.dumps(
        {"argv": [sys.executable, "-c", probe], "provider": "x", "env": {"ANTHROPIC_API_KEY": "sk-ant-x"}}))
    monkeypatch.setattr(job_exec, "run_base", lambda *a: None)
    job_exec.run(tmp_path, out=__import__("io").StringIO())
    assert "sk-ant-x None" in (tmp_path / "log.txt").read_text()

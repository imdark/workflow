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


# A stand-in for `claude --print`: refuses the API key for its balance the way
# the API does, and answers on the subscription login. Says what it was given.
FAKE_CLAUDE = r'''
import json, os, sys
args = sys.argv[1:]
resume = args[args.index("--resume") + 1] if "--resume" in args else None
print(json.dumps({"type": "system", "subtype": "init", "session_id": "sess-1", "model": "m", "cwd": "."}))
if os.environ.get("ANTHROPIC_API_KEY"):
    turns = int(os.environ.get("FAKE_TURNS", "1"))
    print(json.dumps({"type": "result", "subtype": "success", "is_error": True,
                      "result": "Credit balance is too low", "num_turns": turns, "total_cost_usd": 0}))
    sys.exit(1)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "num_turns": 2,
                  "result": "done resume=%s prompt=%s token=%s" % (
                      resume, args[-1], os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"))}))
'''


def _run_fake_claude(tmp_path, monkeypatch, env):
    import io
    import json
    import sys

    from workflow.deploy import job_exec

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / "fake_claude.py").write_text(FAKE_CLAUDE)
    claude = bin_dir / "claude"
    claude.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{tmp_path / "fake_claude.py"}" "$@"\n')
    claude.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:{__import__('os').environ['PATH']}")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "oauth")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    (job_dir / "cmd.json").write_text(json.dumps(
        {"argv": ["claude", "--print", "the task"], "provider": "claude-code", "claude": True, "env": env}))
    monkeypatch.setattr(job_exec, "run_base", lambda *a: None)
    code = job_exec.run(job_dir, out=io.StringIO())
    return code, json.loads((job_dir / "result.json").read_text()), (job_dir / "log.txt").read_text()


def test_a_key_out_of_credit_hands_the_run_to_the_subscription(tmp_path, monkeypatch, stored):
    stored["key"] = "sk-ant-x"
    code, outcome, log = _run_fake_claude(tmp_path, monkeypatch, {"ANTHROPIC_API_KEY": "sk-ant-x"})
    assert code == 0 and outcome["error"] is None
    # Refused on its first turn: nothing to resume, so the task is given again.
    assert outcome["result"] == "done resume=None prompt=the task token=oauth"
    assert "out of credit" in log
    # The runs after it start on the subscription, then the key is tried again.
    assert api_key.task_api_key({}) is None
    assert "out of credit" in api_key.key_source({})
    later = __import__("time").time() + api_key.CREDIT_RETRY_SECONDS + 1
    assert api_key.skipped_until(later) is None


def test_a_run_cut_off_mid_way_goes_on_in_its_session(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_TURNS", "12")
    code, outcome, _ = _run_fake_claude(tmp_path, monkeypatch, {"ANTHROPIC_API_KEY": "sk-ant-x"})
    assert code == 0
    assert outcome["result"].startswith("done resume=sess-1 prompt=The run was cut off by a billing error")


def test_any_other_failure_is_left_as_it_is(tmp_path, monkeypatch):
    # No key in the run: the same refusal is the run's error, with nothing to fall back to.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-from-the-runner")
    code, outcome, log = _run_fake_claude(tmp_path, monkeypatch, {})
    assert code == 1 and outcome["error"] == "Credit balance is too low"
    assert "goes on with" not in log
    assert api_key.skipped_until() is None


def test_setting_a_key_tries_it_at_once(stored, monkeypatch):
    stored["key"] = "sk-ant-x"
    api_key.mark_out_of_credit()
    assert api_key.task_api_key({}) is None
    monkeypatch.setitem(__import__("sys").modules, "keyring", type("K", (), {
        "set_password": staticmethod(lambda *a: None)}))
    api_key.store_key("sk-ant-new")
    assert api_key.task_api_key({}) == "sk-ant-x"

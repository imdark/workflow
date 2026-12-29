"""The ladder's own model calls stay cheap and are never summarized themselves."""

import subprocess
import time

import pytest

from workflow import ladder
from workflow.conversation_store import build_store
from workflow.conversation_store.base import SessionMeta, Turn
from workflow.proxy import daemon
from workflow.proxy.sanitize import render_transcript

PROXY = "http://127.0.0.1:8099"
CONFIG = {"ai": {"provider": "claude"}}


@pytest.fixture
def calls(monkeypatch):
    seen = []

    def run(cmd, **kw):
        seen.append({"cmd": cmd, **kw})
        return subprocess.CompletedProcess(cmd, 0, stdout="a summary", stderr="")

    monkeypatch.setattr(ladder.subprocess, "run", run)
    monkeypatch.setattr(ladder, "_mirror_to_task_memory", lambda *a: None)
    monkeypatch.setattr(ladder, "_publish", lambda *a: None)
    return seen


@pytest.fixture
def store(tmp_path):
    s = build_store("sqlite", {"path": str(tmp_path / "c.db")})
    yield s
    s.close()


def add(store, sid, *turns):
    now = time.time()
    store.ensure_session(SessionMeta(session_id=sid, started_at=now, updated_at=now))
    store.append_turns(sid, [Turn(session_id=sid, seq=i, role=r, content=c, ts=now)
                             for i, (r, c) in enumerate(turns)])


def test_a_ladder_call_does_not_go_through_the_proxy(monkeypatch, calls):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", PROXY)
    monkeypatch.setenv("OPENAI_BASE_URL", PROXY + "/v1")
    monkeypatch.setenv("ANTHROPIC_CUSTOM_HEADERS", "x-wf-session: s1")
    assert ladder._run_llm("p", CONFIG) == "a summary"
    env = calls[0]["env"]
    assert not {"ANTHROPIC_BASE_URL", "OPENAI_BASE_URL", "ANTHROPIC_CUSTOM_HEADERS"} & set(env)
    assert env["DISABLE_PROMPT_CACHING"] == "1"


def test_someone_elses_gateway_is_kept(monkeypatch, calls):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://gateway.example.com")
    ladder._run_llm("p", CONFIG)
    assert calls[0]["env"]["ANTHROPIC_BASE_URL"] == "https://gateway.example.com"


def test_a_session_is_summarized_on_the_small_model_without_tools(calls, store):
    add(store, "s", ("user", "fix it"), ("assistant", "ok"), ("user", "more"), ("assistant", "done"))
    assert ladder.summarize_session("s", store, CONFIG) == "a summary"
    for call in calls:
        cmd = call["cmd"]
        assert cmd[cmd.index("--model") + 1] == "haiku"
        assert cmd[cmd.index("--tools") + 1] == ""
        assert "fix it" in call["input"] and not any("fix it" in a for a in cmd)
    assert store.get_summaries(session_id="s", level="session")[0].model == "claude:haiku"


def test_the_model_can_be_set(calls, store):
    add(store, "s", ("user", "a"), ("assistant", "b"), ("user", "c"), ("assistant", "d"))
    ladder.summarize_session("s", store, {**CONFIG, "proxy": {"ladder": {"model": "sonnet"}}})
    assert calls[0]["cmd"][-1] == "sonnet"


@pytest.mark.parametrize("prompt", [
    ladder.SESSION_PROMPT.format(transcript="x"),
    ladder.FACTS_PROMPT.format(known_block="", transcript="x"),
    ladder.ROLLUP_PROMPT.format(task_key="T-1", body="x"),
])
def test_a_captured_ladder_call_is_never_summarized(calls, store, prompt):
    add(store, "own", ("system", "You are a Claude agent"),
        ("user", "<system-reminder>context</system-reminder>\n" + prompt),
        ("assistant", "a summary"), ("user", "x"), ("assistant", "y"))
    assert ladder.summarize_session("own", store, CONFIG, force=True) is None
    assert calls == []


def test_a_session_that_quotes_a_ladder_prompt_is_still_summarized(calls, store):
    add(store, "s", ("user", "Why does it say: " + ladder.SESSION_PROMPT), ("assistant", "b"),
        ("user", "c"), ("assistant", "d"))
    assert ladder.summarize_session("s", store, CONFIG) == "a summary"


def test_the_system_prompt_is_left_out_of_the_transcript():
    turns = [Turn(session_id="s", seq=0, role="system", content="HARNESS"),
             Turn(session_id="s", seq=1, role="user", content="hello")]
    assert render_transcript(turns) == "USER: hello"


def test_the_daemon_does_not_inherit_its_own_address(monkeypatch, tmp_path):
    seen = {}

    class Process:
        pid = 1

        def poll(self):
            return 1

        returncode = 1

    monkeypatch.setenv("ANTHROPIC_BASE_URL", PROXY)
    monkeypatch.setattr(daemon, "STATE_DIR", tmp_path)
    monkeypatch.setattr(daemon, "PID_FILE", tmp_path / "proxy.pid")
    monkeypatch.setattr(daemon, "LOG_FILE", tmp_path / "proxy.log")
    monkeypatch.setattr(daemon, "status", lambda: {"running": False})
    monkeypatch.setattr(daemon.subprocess, "Popen", lambda *a, **kw: seen.update(kw) or Process())
    daemon.start({})
    assert "ANTHROPIC_BASE_URL" not in seen["env"]
    assert "PATH" in seen["env"]

"""The summarizer survives an expired Claude sign-in and catches up afterwards.

PERSONAL-498: the proxy ran `claude --print` under the daemon's default
~/.claude, whose sign-in expired; Claude Code printed "Not logged in" to
stdout, the log showed an empty "Summarizer exited 1:", and every session
after that went unsummarized and unpublished.
"""

import subprocess
import time

import pytest

from workflow import ladder
from workflow.conversation_store import build_store
from workflow.conversation_store.base import SessionMeta, Summary, Turn

SIGNED_OUT = "Not logged in · Please run /login"
CONFIG = {
    "ai": {"provider": "claude"},
    "projects": {"personal": {"claude_config_dir": "/acct/personal"},
                 "work": {"claude_config_dir": "/acct/work"}},
}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(ladder, "STATUS_FILE", str(tmp_path / "status.json"))
    monkeypatch.setattr(ladder, "last_failure", None)
    monkeypatch.setattr(ladder, "_mirror_to_task_memory", lambda *a: None)
    monkeypatch.setattr(ladder, "_publish", lambda *a: None)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR", raising=False)


def fake_claude(monkeypatch, signed_in):
    """`claude --print` that answers only for the accounts in `signed_in`."""
    calls = []

    def run(cmd, capture_output, text, timeout, input=None, env=None):
        account = (env or {}).get("CLAUDE_CONFIG_DIR")
        calls.append(account)
        if account in signed_in:
            return subprocess.CompletedProcess(cmd, 0, stdout="a summary\n", stderr="")
        return subprocess.CompletedProcess(cmd, 1, stdout=SIGNED_OUT + "\n",
                                           stderr="Warning: this sign-in ends soon\n")

    monkeypatch.setattr(ladder.subprocess, "run", run)
    return calls


def test_runs_under_the_sessions_project_account(monkeypatch):
    calls = fake_claude(monkeypatch, signed_in={"/acct/personal"})
    assert ladder._run_llm("p", CONFIG, project="personal") == "a summary"
    assert calls == ["/acct/personal"]
    assert ladder.read_status()["ok"] is True


def test_a_signed_out_account_falls_through_to_the_next(monkeypatch):
    calls = fake_claude(monkeypatch, signed_in={None})
    assert ladder._run_llm("p", CONFIG, project="work") == "a summary"
    assert calls == ["/acct/work", None]


def test_explicit_ladder_account_is_tried_first(monkeypatch):
    calls = fake_claude(monkeypatch, signed_in={"/acct/bot"})
    config = {**CONFIG, "proxy": {"ladder": {"claude_config_dir": "/acct/bot"}}}
    assert ladder._run_llm("p", config, project="personal") == "a summary"
    assert calls == ["/acct/bot"]


def test_signed_out_everywhere_says_so_and_how_to_fix_it(monkeypatch, capsys):
    fake_claude(monkeypatch, signed_in=set())
    assert ladder._run_llm("p", CONFIG, project="personal") is None
    out = capsys.readouterr().out
    assert "signed out of Claude (/acct/personal, ~/.claude)" in out
    assert "CLAUDE_CONFIG_DIR=/acct/personal claude auth login" in out
    assert ladder.last_failure["kind"] == "signed_out"
    status = ladder.read_status()
    assert status["ok"] is False and "signed out" in status["message"]


def test_an_error_printed_on_stdout_reaches_the_log(monkeypatch, capsys):
    """The old log line read only stderr, so this showed as 'exited 1:'."""
    monkeypatch.setattr(ladder.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(
        cmd, 1, stdout="API Error: prompt is too long\n", stderr=""))
    assert ladder._run_llm("p", CONFIG, project="personal") is None
    assert "Summarizer exited 1: API Error: prompt is too long" in capsys.readouterr().out
    assert ladder.last_failure == {"kind": "error", "message": "API Error: prompt is too long"}


# ── catching up on missed sessions ───────────────────────────────────────────

@pytest.fixture
def store(tmp_path):
    path = tmp_path / "c.db"
    s = build_store("sqlite", {"path": str(path)})
    assert path.exists()  # never the real ~/.wf/conversations.db
    yield s
    s.close()


def add_session(store, sid, age_days=0.0, turns=4, project="personal"):
    when = time.time() - age_days * 86400
    store.ensure_session(SessionMeta(session_id=sid, project=project,
                                     started_at=when, updated_at=when))
    store.append_turns(sid, [
        Turn(session_id=sid, seq=i, role="user" if i % 2 == 0 else "assistant",
             content=f"message {i} of {sid}", ts=when)
        for i in range(turns)
    ])
    # The store stamps updated_at with the time of the write.
    store._db.execute("UPDATE sessions SET updated_at = ? WHERE session_id = ?", (when, sid))
    store._db.commit()


def test_missed_sessions_lists_recent_unsummarized_ones(store):
    add_session(store, "fresh")
    add_session(store, "summarized")
    store.save_summary(Summary(level="session", content="done", session_id="summarized"))
    add_session(store, "too-short", turns=2)
    add_session(store, "too-old", age_days=40)
    assert ladder.missed_sessions(store, {}) == ["fresh"]


def test_missed_sessions_leaves_out_the_summarizers_own_calls(store):
    """They never get a summary, so they would hold the front of the queue for good."""
    add_session(store, "real")
    now = time.time()
    store.ensure_session(SessionMeta(session_id="own", started_at=now, updated_at=now))
    store.append_turns("own", [
        Turn(session_id="own", seq=i, role="user", content=ladder.SESSION_PROMPT.format(transcript="x"), ts=now)
        for i in range(4)
    ])
    assert ladder.missed_sessions(store, {}) == ["real"]


def test_summarize_missed_catches_up(store, monkeypatch):
    add_session(store, "a")
    add_session(store, "b")
    fake_claude(monkeypatch, signed_in={"/acct/personal"})
    config = {**CONFIG, "proxy": {"ladder": {"facts": False, "rollup": False}}}
    result = ladder.summarize_missed(store, config, limit=10)
    assert sorted(result["done"]) == ["a", "b"] and result["stopped"] is None
    assert ladder.missed_sessions(store, config) == []


def test_summarize_missed_stops_at_the_first_signed_out_session(store, monkeypatch):
    add_session(store, "a")
    add_session(store, "b")
    calls = fake_claude(monkeypatch, signed_in=set())
    result = ladder.summarize_missed(store, CONFIG, limit=10)
    assert len(result["failed"]) == 1 and result["left"] == 2
    assert "signed out" in result["stopped"]
    assert calls == ["/acct/personal", None]  # one session's two accounts, then stop

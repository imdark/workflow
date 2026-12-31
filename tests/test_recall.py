"""Tests for feeding ladder output back into agent prompts."""

import json
from types import SimpleNamespace

import pytest

from workflow import recall
from workflow.conversation_store import build_store
from workflow.conversation_store.base import SessionMeta, Summary, Turn
from workflow.proxy.sanitize import clean_text


@pytest.fixture
def store(tmp_path):
    s = build_store("sqlite", {"path": str(tmp_path / "conv.db")})
    yield s
    s.close()


@pytest.fixture(autouse=True)
def no_legacy_memory(tmp_path, monkeypatch):
    monkeypatch.setattr("workflow.memory.ROOT", tmp_path / "memory")
    monkeypatch.setattr(recall, "USAGE_FILE", tmp_path / "usage.json")


def _facts(store, task, *contents):
    store.save_summary(Summary(
        level="facts", task_key=task, session_id="s1",
        content=json.dumps([{"type": "decision", "content": c, "confidence": 0.9} for c in contents]),
    ))


def test_block_injects_rollup_and_facts(store):
    store.save_summary(Summary(level="rollup", task_key="T-1", content="Goal: ship it"))
    _facts(store, "T-1", "Use sqlite, not redis")

    block = recall.memory_block("T-1", store=store)

    assert block.startswith('<wf-memory task="T-1">')
    assert "Goal: ship it" in block
    assert "(decision) Use sqlite, not redis" in block
    # The proxy strips the block, so the ladder never re-learns it.
    assert clean_text(block) == ""


def test_block_is_stable_and_scoped_to_its_task(store):
    _facts(store, "T-1", "mine")
    _facts(store, "T-2", "someone else's")

    first = recall.memory_block("T-1", store=store)
    assert first == recall.memory_block("T-1", store=store)
    assert "someone else's" not in first


def test_block_dedupes_and_caps_facts(store):
    _facts(store, "T-1", *[f"fact number {i}" for i in range(recall.MAX_FACTS + 5)])
    _facts(store, "T-1", "Fact number 0!")

    block = recall.memory_block("T-1", store=store)

    assert block.count("- (decision)") == recall.MAX_FACTS
    assert "5 more: call search_task_facts" in block


def test_block_falls_back_to_mirrored_summaries(store, tmp_path):
    d = tmp_path / "memory" / "T-1"
    d.mkdir(parents=True)
    (d / "summary.md").write_text("--- earlier ---\nfixed the login bug")

    assert "fixed the login bug" in recall.memory_block("T-1", store=store)


def test_fallback_keeps_whole_sessions(store, tmp_path):
    d = tmp_path / "memory" / "T-1"
    d.mkdir(parents=True)
    old = "--- 1 ---\n" + "old " * recall.MAX_FALLBACK_CHARS
    (d / "summary.md").write_text(old + "\n--- 2 ---\nlatest work")

    block = recall.memory_block("T-1", store=store)

    assert "PREVIOUS SESSIONS:\n--- 2 ---\nlatest work" in block


def test_long_facts_respect_the_char_budget(store):
    _facts(store, "T-1", *[f"{i} " + "z" * 1000 for i in range(10)])

    block = recall.memory_block("T-1", store=store)

    assert block.count("- (decision)") < 10
    assert "more: call search_task_facts" in block


def test_block_is_empty_without_memory_or_task(store):
    assert recall.memory_block("T-1", store=store) == ""
    assert recall.memory_block(None, store=store) == ""


def test_broken_store_never_blocks_the_prompt():
    class Broken:
        def get_summaries(self, **_):
            raise RuntimeError("db locked")

    assert recall.memory_block("T-1", store=Broken()) == ""


def test_search_facts_matches_every_term(store):
    _facts(store, "T-1", "Deploy runs on the Mac agent", "Tests use a fake upstream")

    assert [f["content"] for f in recall.search_facts("mac deploy", "T-1", store=store)] == [
        "Deploy runs on the Mac agent"
    ]
    assert len(recall.search_facts("", "T-1", store=store)) == 2


def test_search_conversations_returns_snippets(store):
    store.ensure_session(SessionMeta(session_id="s1", task_key="T-1"))
    store.append_turns("s1", [Turn(session_id="s1", seq=0, role="user",
                                   content="x " * 400 + "the hostname changed under DHCP " + "y " * 400)])

    hits = recall.search_conversations("hostname", "T-1", store=store, snippet_chars=80)

    assert len(hits) == 1
    assert "hostname" in hits[0]["snippet"]
    assert len(hits[0]["snippet"]) <= 82


def test_build_context_uses_memory_block_not_dead_rag_text(monkeypatch):
    from workflow import ai_context

    monkeypatch.setattr(ai_context, "memory_block", lambda key, project=None, **kw: f'<wf-memory task="{key}">x</wf-memory>')
    monkeypatch.setattr(ai_context, "get_rag", lambda: None)
    monkeypatch.setattr(ai_context, "get_ai_instructions", lambda issue, repo: [])
    issue = SimpleNamespace(key="T-1", title="t", description="d")

    context = ai_context.build_context(issue, wf_tools=True)

    assert '<wf-memory task="T-1">x</wf-memory>' in context
    assert "RAG system" not in context
    assert "search_past_conversations" in context
    assert 'task_key="T-1"' in context
    # A question-only task has nothing for `wf done` to ship.
    assert "T-1 needs no PR: close it by hand." in context
    # A BLOCKED task is still owed, so it doesn't end with "close it".
    assert "T-1 is blocked: do not close it." in context


def test_build_context_names_wf_tools_only_when_loaded(monkeypatch):
    from workflow import ai_context

    seen = {}
    def block(key, project=None, wf_tools=True):
        seen["wf_tools"] = wf_tools
        return ""
    monkeypatch.setattr(ai_context, "memory_block", block)
    monkeypatch.setattr(ai_context, "get_rag", lambda: None)
    monkeypatch.setattr(ai_context, "get_ai_instructions", lambda issue, repo: [])
    issue = SimpleNamespace(key="T-1", title="t", description="d")

    context = ai_context.build_context(issue)

    assert "wf-tools" not in context
    assert "search_task_facts" not in context
    assert seen["wf_tools"] is False


def test_memory_block_without_wf_tools_does_not_point_at_them(store):
    _facts(store, "T-1", *[f"fact number {i}" for i in range(recall.MAX_FACTS + 5)])

    block = recall.memory_block("T-1", store=store, wf_tools=False)

    assert "search_task_facts" not in block
    assert "more not shown" in block


def test_wf_tools_server_runs_on_this_python():
    import sys
    from workflow import ai_context

    server = ai_context.wf_tools_server()

    assert (server["type"], server["command"]) == ("stdio", sys.executable)
    assert server["args"][1:] == ["-m", "workflow.mcp"]


def test_build_context_asks_to_check_the_repo_first(monkeypatch, tmp_path):
    import subprocess
    from workflow import ai_context

    monkeypatch.setattr(ai_context, "memory_block", lambda key, project=None, **kw: "")
    monkeypatch.setattr(ai_context, "get_rag", lambda: None)
    monkeypatch.setattr(ai_context, "get_ai_instructions", lambda issue, repo: [])
    repo = tmp_path / "workflow-personal-9-x"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin",
                    "git@github.com:someone/notes-graph.git"], check=True)
    issue = SimpleNamespace(key="T-1", title="t", description="d")

    context = ai_context.build_context(issue, repo_path=str(repo))

    assert "checkout of the notes-graph repo" in context
    # Work for another repo or project is filed there via the skill, after asking the user.
    assert "file-task-elsewhere skill" in context and "wf task create --repo" in context
    # Without a remote the folder name stands in.
    subprocess.run(["git", "-C", str(repo), "remote", "remove", "origin"], check=True)
    assert ai_context.repo_name(str(repo)) == "workflow-personal-9-x"
    assert ai_context.repo_name(None) is None


@pytest.mark.parametrize("description, blocked", [
    ("", True),
    (None, True),
    ("  \n\t", True),
    ("## Description\n\n## Notes\n", True),
    ("Add a ratchet so the no-copy check can't regress.", False),
])
def test_build_context_blocks_tasks_without_a_description(monkeypatch, description, blocked):
    from workflow import ai_context

    monkeypatch.setattr(ai_context, "memory_block", lambda key, project=None, **_: "")
    monkeypatch.setattr(ai_context, "get_rag", lambda: None)
    monkeypatch.setattr(ai_context, "get_ai_instructions", lambda issue, repo: [])
    issue = SimpleNamespace(key="PAN-1", title="no-copy check ratchet", description=description)

    context = ai_context.build_context(issue)

    assert ("THIS TASK HAS NO DESCRIPTION" in context) is blocked
    if blocked:
        assert "wf task transition PAN-1 Blocked" in context


def test_injected_and_searched_facts_are_counted(store):
    _facts(store, "T-1", "Deploy runs on the Mac agent", "Tests use a fake upstream")

    recall.memory_block("T-1", store=store)
    recall.search_facts("mac", "T-1", store=store)

    counts = recall.load_usage()["fact"]
    assert counts[recall.fact_id("Deploy runs on the Mac agent")]["count"] == 2
    assert counts[recall.fact_id("Tests use a fake upstream")]["count"] == 1


def test_most_read_facts_rank_first(store):
    _facts(store, "T-1", "rarely read", "often read")
    recall.record_usage("fact", [recall.fact_id("often read")])

    hits = recall.search_facts("", "T-1", store=store)

    assert [f["content"] for f in hits] == ["often read", "rarely read"]


def test_block_carries_project_decisions_from_other_tasks(store):
    for sid, task, project in (("a", "T-2", "web"), ("b", "T-3", "other")):
        store.ensure_session(SessionMeta(session_id=sid, task_key=task, project=project))
    _facts(store, "T-1", "mine")
    _facts(store, "T-2", "Use sqlite, not redis")
    _facts(store, "T-3", "unrelated project decision")

    block = recall.memory_block("T-1", store=store, project="web")

    assert "FROM OTHER TASKS IN web:\n- (decision, T-2) Use sqlite, not redis" in block
    assert "unrelated project decision" not in block


def test_build_context_asks_for_measurements_before_done(monkeypatch, tmp_path):
    """An unmeasured speed-up PR was merged and treated as done; every session is told to measure first."""
    from workflow import ai_context

    monkeypatch.setattr(ai_context, "memory_block", lambda key, project=None, **kw: "")
    monkeypatch.setattr(ai_context, "get_rag", lambda: None)
    monkeypatch.setattr(ai_context, "get_ai_instructions", lambda issue, repo: [])
    issue = SimpleNamespace(key="T-1", title="Speed up the build", description="d")

    context = ai_context.build_context(issue, repo_path=str(tmp_path))

    assert "MEASURE BEFORE CALLING IT DONE" in context
    assert "set the task to BLOCKED" in context
    # It comes before the shipping steps, so it is read before `wf done`.
    assert context.index("MEASURE BEFORE CALLING IT DONE") < context.index("WHEN YOU ARE DONE")


def test_build_context_asks_to_see_each_check_fail_and_never_pass_inconclusive(monkeypatch, tmp_path):
    """Runs called UI work done that they never saw work; every session is told a
    check counts only once seen red, and that inconclusive is not a pass."""
    from workflow import ai_context

    monkeypatch.setattr(ai_context, "memory_block", lambda key, project=None, **kw: "")
    monkeypatch.setattr(ai_context, "get_rag", lambda: None)
    monkeypatch.setattr(ai_context, "get_ai_instructions", lambda issue, repo: [])
    issue = SimpleNamespace(key="T-1", title="Add a filter", description="d")

    context = " ".join(ai_context.build_context(issue, repo_path=str(tmp_path)).split())

    assert "VERIFY BEFORE CALLING IT DONE" in context
    assert "break the code it covers on a scratch change, watch the check go red" in context
    assert "see the wrong one happen before you fix it" in context
    assert "Inconclusive is not a pass." in context
    assert "a skipped or disabled test, a raised limit or a new allowlist entry" in context
    assert context.index("VERIFY BEFORE CALLING IT DONE") < context.index("WHEN YOU ARE DONE")

"""The warnings a run gets about itself: the same call over and over, and a
context that is nearly full (see workflow/deploy/run_watch.py)."""

import json
from io import StringIO

import pytest

from workflow.deploy import run_watch, steer_hook


@pytest.fixture
def call(tmp_path, monkeypatch):
    """One tool call through the hook, as Claude Code makes it; what the model is told."""
    monkeypatch.setattr(steer_hook, "questions_for", lambda path: None)

    def make(tool="Bash", tool_input=None, event="PostToolUse", **more):
        hook_input = {"hook_event_name": event, "tool_name": tool,
                      "tool_input": {"command": "npm test"} if tool_input is None else tool_input, **more}
        out = StringIO()
        assert steer_hook.main([str(tmp_path / "mcp.json")], StringIO(json.dumps(hook_input)), out) == 0
        return json.loads(out.getvalue())["hookSpecificOutput"]["additionalContext"] if out.getvalue() else ""
    return make


def transcript(tmp_path, *used, sidechain=None):
    path = tmp_path / "transcript.jsonl"
    entries = [{"type": "assistant", "message": {"usage": {
        "input_tokens": 10, "cache_read_input_tokens": tokens - 30,
        "cache_creation_input_tokens": 15, "output_tokens": 5}}} for tokens in used]
    if sidechain:
        entries.append({"type": "assistant", "isSidechain": True,
                        "message": {"usage": {"input_tokens": sidechain}}})
    entries.append({"type": "user", "message": {"content": [{"type": "tool_result", "content": "x" * 300_000}]}})
    path.write_text("\n".join(json.dumps(e) for e in entries) + "\n")
    return str(path)


# --- the same call over and over ----------------------------------------------

def test_the_fifth_identical_call_in_a_row_is_pointed_out(call):
    told = [call() for _ in range(6)]
    assert told[:4] == ["", "", "", ""] and told[5] == ""
    assert "5 times in a row" in told[4] and "Bash" in told[4]


def test_it_is_pointed_out_again_if_it_goes_on(call):
    told = [call() for _ in range(10)]
    assert [i + 1 for i, note in enumerate(told) if note] == [5, 10]


def test_a_different_call_in_between_starts_the_count_again(call):
    for _ in range(4):
        call()
    call(tool="Edit", tool_input={"file_path": "a.py"})
    assert [call() for _ in range(4)] == [""] * 4


def test_a_reworded_description_is_still_the_same_call(call):
    told = [call(tool_input={"command": "npm test", "description": f"Try {i}"}) for i in range(5)]
    assert "5 times in a row" in told[4]


def test_a_subagents_calls_are_counted_on_their_own(call):
    for _ in range(4):
        call()
        call(agent_id="sub-1")
    assert "5 times in a row" in call()
    assert "5 times in a row" in call(agent_id="sub-1")


# --- a context that is nearly full --------------------------------------------

@pytest.mark.parametrize("window, below, above", [
    # A 200k model compacts at its window; a 1M one near 400k, not 1M.
    (200_000, 159_000, 161_000),
    (1_000_000, 319_000, 321_000),
])
def test_it_is_told_to_save_its_progress_before_compaction(call, tmp_path, window, below, above):
    size = {"context_window": {"context_window_size": window}}
    assert call(transcript_path=transcript(tmp_path, below), **size) == ""
    told = call(tool="Read", transcript_path=transcript(tmp_path, below, above), **size)
    assert "161k" in told or "321k" in told
    assert "task's note" in told


def test_it_is_told_once_and_again_after_a_compaction(call, tmp_path):
    size = {"context_window": {"context_window_size": 200_000}}
    full, compacted = 170_000, 20_000
    seen = []
    for i, used in enumerate([full, full + 1000, compacted, full]):
        seen.append(bool(call(tool_input={"command": str(i)}, transcript_path=transcript(tmp_path, used), **size)))
    assert seen == [True, False, False, True]


def test_a_window_the_person_set_is_the_one_that_counts(call, tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CODE_AUTO_COMPACT_WINDOW", "100k")
    size = {"context_window": {"context_window_size": 1_000_000}}
    assert "task's note" in call(transcript_path=transcript(tmp_path, 85_000), **size)


def test_a_subagent_is_not_told_about_the_main_context(call, tmp_path):
    size = {"context_window": {"context_window_size": 200_000}}
    assert call(agent_id="sub-1", transcript_path=transcript(tmp_path, 190_000), **size) == ""


def test_a_subagents_usage_is_not_the_runs(tmp_path):
    assert run_watch.context_used(transcript(tmp_path, 50_000, sidechain=190_000)) == 50_000


# --- with the person's instructions, and when things go wrong -----------------

def test_a_warning_comes_with_what_the_person_sent(tmp_path, monkeypatch):
    class Sent:
        def take_steers(self):
            return [{"text": "Skip the tests"}]
    monkeypatch.setattr(steer_hook, "questions_for", lambda path: Sent())
    out = StringIO()
    for _ in range(5):
        out = StringIO()
        steer_hook.main([str(tmp_path / "mcp.json")], StringIO(json.dumps(
            {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {}})), out)
    told = json.loads(out.getvalue())["hookSpecificOutput"]["additionalContext"]
    assert "Skip the tests" in told and "5 times in a row" in told


def test_a_run_about_to_stop_is_not_sent_back_by_a_warning(call):
    for _ in range(4):
        call()
    assert call(event="Stop") == ""


def test_it_never_fails_the_run(call, tmp_path):
    (tmp_path / "watch.json").write_text("not json")
    assert call(transcript_path=str(tmp_path / "gone.jsonl")) == ""
    broken = tmp_path / "broken.jsonl"
    broken.write_text('{"message": {"usage": "?"}}\nhalf a li')
    assert call(tool="Read", transcript_path=str(broken), context_window="?") == ""

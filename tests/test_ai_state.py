"""What a `wf ai` session's agent is doing, as its harness's hooks say, reaches NotesGraph."""
import io
import json
import threading
import time

from workflow import ai_state
from workflow.ai_sessions import SessionReport
from workflow.ai_state import DONE, NEEDS_INPUT, WORKING, hook_settings, main, read_state, state_of


def run_hook(tmp_path, event, session="abc123"):
    return main(stdin=io.StringIO(json.dumps(event)), environ={"WF_AI_SESSION_ID": session}, folder=tmp_path)


def test_each_moment_says_what_the_agent_does(tmp_path):
    transcript = tmp_path / "t.jsonl"
    transcript.write_text("\n".join(json.dumps(e) for e in [
        {"message": {"role": "assistant", "content": [{"type": "text", "text": "first"}]}},
        {"message": {"role": "user", "content": "ok"}},
        {"message": {"role": "assistant", "content": [{"type": "tool_use", "name": "Bash"}]}},
        {"message": {"role": "assistant", "content": [{"type": "text", "text": "All  tests\\npass."}]}},
        "not json",
    ]))
    assert state_of({"hook_event_name": "UserPromptSubmit"}) == (WORKING, "")
    assert state_of({"hook_event_name": "PostToolUse", "tool_name": "Bash"}) == (WORKING, "")
    assert state_of({"hook_event_name": "PreToolUse", "tool_name": "Bash"}) is None
    asked = {"questions": [{"question": "Which one?"}, {"question": "And then?"}]}
    assert state_of({"hook_event_name": "PreToolUse", "tool_name": "AskUserQuestion", "tool_input": asked}) == (NEEDS_INPUT, "Which one? / And then?")
    leave = {"hook_event_name": "Notification", "notification_type": "permission_prompt", "message": "Claude needs your permission to use Bash"}
    assert state_of(leave) == (NEEDS_INPUT, "Claude needs your permission to use Bash")
    assert state_of({"hook_event_name": "Notification", "message": "Claude needs your permission to use Edit"})[0] == NEEDS_INPUT
    assert state_of({"hook_event_name": "Notification", "notification_type": "idle_prompt", "message": "Claude is waiting for your input"}) is None
    assert state_of({"hook_event_name": "Stop", "transcript_path": str(transcript)}) == (DONE, "All tests\\npass.")
    assert state_of({"hook_event_name": "Stop", "transcript_path": str(tmp_path / "missing")}) == (DONE, "")
    assert state_of({"hook_event_name": "SubagentStop"}) is None


def test_the_hook_writes_the_sessions_state_and_never_fails(tmp_path):
    assert read_state("abc123", tmp_path) is None
    assert run_hook(tmp_path, {"hook_event_name": "Notification", "notification_type": "permission_prompt", "message": "may I?"}) == 0
    assert read_state("abc123", tmp_path)["state"] == NEEDS_INPUT
    assert read_state("abc123", tmp_path)["message"] == "may I?"
    run_hook(tmp_path, {"hook_event_name": "PostToolUse"})
    assert read_state("abc123", tmp_path)["state"] == WORKING
    # Nothing that changes nothing, and nothing outside a wf session or for a name that is no file's.
    run_hook(tmp_path, {"hook_event_name": "PreToolUse", "tool_name": "Read"})
    assert read_state("abc123", tmp_path)["state"] == WORKING
    assert run_hook(tmp_path, {"hook_event_name": "Stop"}, session="") == 0
    assert run_hook(tmp_path, {"hook_event_name": "Stop"}, session="../x") == 0
    assert main(stdin=io.StringIO("nonsense"), environ={"WF_AI_SESSION_ID": "abc123"}, folder=tmp_path) == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == ["abc123.state"]


def test_the_settings_run_the_hook_at_those_moments():
    hooks = hook_settings("/py")["hooks"]
    assert set(hooks) == {"UserPromptSubmit", "PreToolUse", "PostToolUse", "Notification", "Stop", "SessionStart"}
    assert hooks["PreToolUse"][0]["matcher"] == "AskUserQuestion"
    command = hooks["Stop"][0]["hooks"][0]["command"]
    assert command.startswith("/py -") and command.endswith(" -m workflow.ai_state")


def test_the_file_keeps_where_the_agent_works_now_and_its_conversation(tmp_path):
    from workflow.ai_state import read_place
    assert read_place("abc123", tmp_path) == {}
    # Where it starts, before it has a state.
    run_hook(tmp_path, {"hook_event_name": "SessionStart", "cwd": "/code/app", "session_id": "conv-1"})
    assert read_place("abc123", tmp_path) == {"cwd": "/code/app", "conversation": "conv-1", "conversationCwd": "/code/app"}
    assert read_state("abc123", tmp_path) is None
    run_hook(tmp_path, {"hook_event_name": "UserPromptSubmit", "cwd": "/code/app", "session_id": "conv-1"})
    # It went into a worktree: a moment that changes no state still says so.
    run_hook(tmp_path, {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": "/code/app-wt", "session_id": "conv-1"})
    assert read_place("abc123", tmp_path)["cwd"] == "/code/app-wt"
    assert read_state("abc123", tmp_path)["state"] == WORKING
    # A state written later keeps it, and an input that says none takes nothing away.
    run_hook(tmp_path, {"hook_event_name": "Stop"})
    assert read_state("abc123", tmp_path)["state"] == DONE
    assert read_place("abc123", tmp_path) == {"cwd": "/code/app-wt", "conversation": "conv-1", "conversationCwd": "/code/app"}
    # A new conversation (a /clear) begins where the agent is then.
    run_hook(tmp_path, {"hook_event_name": "SessionStart", "cwd": "/code/app-wt", "session_id": "conv-2"})
    assert read_place("abc123", tmp_path)["conversationCwd"] == "/code/app-wt"


def test_the_report_says_where_the_agent_works_now():
    client = FakeClient()
    place = {"now": {}}
    report = SessionReport(client, {"id": "abc12345", "harness": "claude", "deviceKey": "m", "cwd": "/code/app"},
                           interval=60, place=lambda: place["now"], state_every=0.02).start()
    try:
        deadline = time.time() + 2
        while not client.sent and time.time() < deadline:
            time.sleep(0.01)
        assert client.sent[0]["cwd"] == "/code/app"
        place["now"] = {"cwd": "/code/app-wt", "conversation": "conv-1"}
        while len(client.sent) < 2 and time.time() < deadline:
            time.sleep(0.01)
        assert client.sent[1]["cwd"] == "/code/app-wt" and client.sent[1]["conversation"] == "conv-1"
    finally:
        report._stop.set()


class FakeClient:
    workspace = "ws"
    token = "t"

    def __init__(self):
        self.sent = []

    def _request(self, method, path, payload=None):
        self.sent.append(payload)
        return {}


def test_a_change_of_state_is_reported_at_once_not_at_the_heartbeat():
    client = FakeClient()
    state = {"now": None}
    report = SessionReport(client, {"id": "abc12345", "harness": "claude", "deviceKey": "m"}, interval=60,
                           state=lambda: state["now"], state_every=0.02).start()
    try:
        deadline = time.time() + 2
        while not client.sent and time.time() < deadline:
            time.sleep(0.01)
        assert "state" not in client.sent[0]
        state["now"] = {"state": NEEDS_INPUT, "message": "may I?", "at": 5}
        while len(client.sent) < 2 and time.time() < deadline:
            time.sleep(0.01)
        assert client.sent[1]["state"] == NEEDS_INPUT
        assert client.sent[1]["stateMessage"] == "may I?" and client.sent[1]["stateAt"] == 5
        time.sleep(0.1)
        # The same state is not sent again before the heartbeat.
        assert len(client.sent) == 2
    finally:
        report._stop.set()


def test_a_conversation_is_told_once_claude_has_a_transcript_of_it(tmp_path):
    """Resuming one nobody wrote in is refused: "No conversation found with session ID"."""
    from workflow.ai_state import read_place
    transcript = tmp_path / "conv-1.jsonl"
    states = tmp_path / "states"
    said = {"cwd": "/code/app", "session_id": "conv-1", "transcript_path": str(transcript)}
    run_hook(states, {"hook_event_name": "SessionStart", **said})
    assert read_place("abc123", states) == {"cwd": "/code/app"}
    transcript.write_text("{}\n")
    assert read_place("abc123", states) == {"cwd": "/code/app", "conversation": "conv-1", "conversationCwd": "/code/app"}

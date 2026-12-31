"""What a `wf ai` session's agent is doing, as its harness's hooks say.

    python -m workflow.ai_state        (a Claude Code hook: its JSON on stdin)

The harness runs this on the moments that matter to someone not looking at
it: it is working again (a prompt was sent, a tool ran), it waits on the
person (it asks leave to use a tool, or asks a question), or it is done (its
turn is over). Each is written to the session's state file next to its
socket, `~/.wf/ai-sessions/<id>.state`, which the session's report to
NotesGraph (workflow.ai_sessions) carries, so the person is told wherever
they are.

Every moment also says where the agent is working now (it may have gone into
another folder, a worktree say) and which conversation it is in: the file
keeps both, so that a session that has been killed can be started again
there, on that conversation (a view in Gale does).

The session is the one `wf ai` started (WF_AI_SESSION_ID, inherited by the
harness and its hooks). Never fails and prints nothing: a hook that errors
puts noise in front of the model, and one that answers changes what it does.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Optional

ID_ENV = "WF_AI_SESSION_ID"
STATE_DIR = Path.home() / ".wf" / "ai-sessions"

WORKING = "working"
NEEDS_INPUT = "needs-input"
DONE = "done"
STATES = (WORKING, NEEDS_INPUT, DONE)

MAX_MESSAGE = 300
# How much of the end of a transcript is read for what the agent said last.
TRANSCRIPT_TAIL = 256 * 1024
# The tool by which Claude Code asks the person a question of its own.
ASKS = {"AskUserQuestion"}


def state_path(session_id: str, folder: Path = STATE_DIR) -> Optional[Path]:
    if not session_id or not all(c.isalnum() or c in "-_" for c in session_id):
        return None
    return folder / f"{session_id}.state"


def _clip(text: str) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= MAX_MESSAGE else text[:MAX_MESSAGE - 1] + "\u2026"


def last_said(transcript: Optional[str]) -> str:
    """The text of the agent's last message in a Claude Code transcript; empty when there is none."""
    if not transcript:
        return ""
    try:
        with open(transcript, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - TRANSCRIPT_TAIL))
            lines = f.read().splitlines()
    except OSError:
        return ""
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        message = entry.get("message") if isinstance(entry, dict) else None
        if not isinstance(message, dict) or message.get("role") != "assistant":
            continue
        content = message.get("content")
        parts = [content] if isinstance(content, str) else [
            b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text"]
        said = " ".join(p for p in parts if p).strip()
        if said:
            return _clip(said)
    return ""


def question_of(tool_input) -> str:
    """The question an AskUserQuestion call puts, as one line."""
    questions = tool_input.get("questions") if isinstance(tool_input, dict) else None
    if isinstance(questions, list):
        asked = [q.get("question", "") for q in questions if isinstance(q, dict)]
        return _clip(" / ".join(a for a in asked if a))
    return ""


def state_of(event: dict) -> Optional[tuple]:
    """(state, message) for a hook's input; None for a moment that changes nothing."""
    name = event.get("hook_event_name")
    if name in ("UserPromptSubmit", "PostToolUse"):
        return WORKING, ""
    if name == "PreToolUse":
        if event.get("tool_name") in ASKS:
            return NEEDS_INPUT, question_of(event.get("tool_input")) or "It asks you a question"
        return None
    if name == "Notification":
        kind = event.get("notification_type")
        message = _clip(event.get("message") or "")
        # (An older harness says no kind: its asking leave is told by what it says.)
        if kind in ("permission_prompt", "elicitation_dialog") or (not kind and "permission" in message.lower()):
            return NEEDS_INPUT, message or "It asks for permission"
        # Idle reminders and the like: it was done already, and was said to be.
        return None
    if name == "Stop":
        return DONE, last_said(event.get("transcript_path"))
    return None


def place_of(event: dict) -> dict:
    """Where the agent of a hook's input works now, and in which conversation: those of its keys it says."""
    place = {}
    for key, field in (("cwd", "cwd"), ("conversation", "session_id"), ("transcript", "transcript_path")):
        value = event.get(field)
        if isinstance(value, str) and value and len(value) <= 1024:
            place[key] = value
    return place


def _record(path: Path) -> dict:
    try:
        record = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return record if isinstance(record, dict) else {}


def _write(path: Path, record: dict) -> None:
    """The file, whole: a reader never sees half of one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    partial.write_text(json.dumps(record))
    os.replace(partial, path)


def write_state(path: Path, state: str, message: str, now_ms: Optional[int] = None, place: Optional[dict] = None) -> None:
    """Put the state in its file, keeping where the agent is (or taking `place` for it)."""
    record = _placed(_record(path), place or {})
    record.update({"state": state, "message": message, "at": now_ms if now_ms is not None else int(time.time() * 1000)})
    _write(path, record)


def _placed(record: dict, place: dict) -> dict:
    """`record` with `place` in it. A conversation is resumed only from the folder it began in (Claude keeps it
    under that folder), which is where its agent was first said to be in it: "conversation_cwd"."""
    new = {**record, **place}
    if place.get("conversation") and place["conversation"] != record.get("conversation"):
        new["conversation_cwd"] = place.get("cwd") or record.get("cwd") or ""
    return new


def write_place(path: Path, place: dict) -> bool:
    """Put where the agent is in its file, keeping its state; False when that is what it had."""
    record = _record(path)
    if not place or all(record.get(k) == v for k, v in place.items()):
        return False
    _write(path, _placed(record, place))
    return True


def read_state(session_id: str, folder: Path = STATE_DIR) -> Optional[dict]:
    """The session's state as last written; None when there is none, or it is unreadable."""
    path = state_path(session_id, folder)
    try:
        record = json.loads(path.read_text()) if path else None
    except (OSError, ValueError):
        return None
    if not isinstance(record, dict) or record.get("state") not in STATES:
        return None
    return {"state": record["state"], "message": str(record.get("message") or ""), "at": int(record.get("at") or 0)}


def read_place(session_id: str, folder: Path = STATE_DIR) -> dict:
    """Where the session's agent was last said to work ("cwd"), its conversation ("conversation") and the folder
    that began in ("conversationCwd"), as NotesGraph is told them: those it has been said. A conversation nobody
    has written in yet is not told: Claude has no transcript of it, and so could not resume it."""
    path = state_path(session_id, folder)
    record = _record(path) if path else {}
    transcript = record.get("transcript")
    if isinstance(transcript, str) and transcript and not os.path.exists(transcript):
        record = {k: v for k, v in record.items() if k not in ("conversation", "conversation_cwd")}
    keys = (("cwd", "cwd"), ("conversation", "conversation"), ("conversationCwd", "conversation_cwd"))
    return {out: record[k] for out, k in keys if isinstance(record.get(k), str) and record[k]}


def clear_state(session_id: str, folder: Path = STATE_DIR) -> None:
    path = state_path(session_id, folder)
    if path:
        try:
            path.unlink()
        except OSError:
            pass


def hook_settings(python: str = sys.executable) -> dict:
    """Claude Code settings that run this hook at those moments (for `claude --settings`)."""
    import shlex

    from workflow.own_module import module_args
    run = [{"type": "command", "command": shlex.join([python, *module_args("workflow.ai_state")]), "timeout": 10}]
    return {"hooks": {
        "UserPromptSubmit": [{"hooks": run}],
        "PreToolUse": [{"matcher": "|".join(sorted(ASKS)), "hooks": run}],
        "PostToolUse": [{"matcher": "*", "hooks": run}],
        "Notification": [{"hooks": run}],
        "Stop": [{"hooks": run}],
        # (Says nothing of its state: where it starts, and its conversation.)
        "SessionStart": [{"hooks": run}],
    }}


def main(stdin=None, environ=None, folder: Path = STATE_DIR) -> int:
    stdin = stdin or sys.stdin
    environ = os.environ if environ is None else environ
    try:
        event = json.loads(stdin.read() or "{}")
        path = state_path(environ.get(ID_ENV, ""), folder)
        if not isinstance(event, dict) or not path:
            return 0
        found = state_of(event)
        if found:
            write_state(path, *found, place=place_of(event))
        else:
            write_place(path, place_of(event))
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

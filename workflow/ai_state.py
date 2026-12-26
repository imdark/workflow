"""What a `wf ai` session's agent is doing, as its harness's hooks say.

    python -m workflow.ai_state        (a Claude Code hook: its JSON on stdin)

The harness runs this on the moments that matter to someone not looking at
it: it is working again (a prompt was sent, a tool ran), it waits on the
person (it asks leave to use a tool, or asks a question), or it is done (its
turn is over). Each is written to the session's state file next to its
socket, `~/.wf/ai-sessions/<id>.state`, which the session's report to
NotesGraph (workflow.ai_sessions) carries, so the person is told wherever
they are.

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


def write_state(path: Path, state: str, message: str, now_ms: Optional[int] = None) -> None:
    """Put the state in its file, whole: a reader never sees half of one."""
    record = {"state": state, "message": message, "at": now_ms if now_ms is not None else int(time.time() * 1000)}
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".part")
    partial.write_text(json.dumps(record))
    os.replace(partial, path)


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
    }}


def main(stdin=None, environ=None, folder: Path = STATE_DIR) -> int:
    stdin = stdin or sys.stdin
    environ = os.environ if environ is None else environ
    try:
        event = json.loads(stdin.read() or "{}")
        path = state_path(environ.get(ID_ENV, ""), folder)
        found = state_of(event) if isinstance(event, dict) and path else None
        if found:
            write_state(path, *found)
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())

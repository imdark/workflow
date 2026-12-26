"""Tell a run when it goes in circles or is about to lose its context.

Called by steer_hook after every tool call. Two things a run can't see
about itself:

- It makes the same call again and again. After `REPEATS` identical ones in
  a row it is told so, and again after each further `REPEATS`.
- Its context is nearly full. Claude Code then compacts the conversation
  into a summary, and what wasn't written down is gone. At `WARN_SHARE` of
  the point where that happens it is told, once, to save its progress. On
  this machine sessions on 1M-token models compacted near 367k tokens, not
  near 1M, so the model's window alone is the wrong measure.

What it has seen is kept in `watch.json` in the job directory. Tool calls
made side by side can lose each other's count; the warning then comes a
call later, which is fine for advice.
"""

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Optional

REPEATS = 5
WARN_SHARE = 0.8
DEFAULT_WINDOW = 200_000
# Where Claude Code compacts a 1M-token model unless told otherwise.
AUTO_COMPACT_WINDOW = 400_000
# Read back from the end of the transcript this much at a time.
CHUNK = 256 * 1024

REPEAT_NOTE = (
    "You have made this exact {tool} call {count} times in a row. If you are waiting for "
    "something, wait longer between checks. Otherwise the next one will most likely give the "
    "same result: read what the last one said and try something else, or say what is blocking you.")
CONTEXT_NOTE = (
    "This conversation is at about {used}k tokens and will be compacted into a summary near "
    "{limit}k. Before you go on, save your progress where it outlasts that: commit the work that "
    "is ready, and add to the task's note what is done, what is left, decisions and why, and any "
    "ids you still need (branch, pull request, run ids).")


def _tokens(value: object) -> Optional[int]:
    """A token count as Claude Code takes one ("200000", "200k", "1M")."""
    found = re.fullmatch(r"\s*(\d+)\s*([km]?)\s*", str(value or ""), re.I)
    if not found:
        return None
    return int(found.group(1)) * {"": 1, "k": 1000, "m": 1_000_000}[found.group(2).lower()] or None


def compacts_at(hook_input: dict) -> int:
    """About how many tokens this session holds before it is compacted."""
    window = hook_input.get("context_window")
    size = _tokens(window.get("context_window_size")) if isinstance(window, dict) else None
    chosen = _tokens(os.environ.get("CLAUDE_CODE_AUTO_COMPACT_WINDOW"))
    return min(size or DEFAULT_WINDOW, chosen or AUTO_COMPACT_WINDOW)


def _lines_from_the_end(path: Path):
    """The file's lines, last first, without reading all of it."""
    with open(path, "rb") as f:
        position = f.seek(0, os.SEEK_END)
        rest = b""
        while position > 0:
            start = max(0, position - CHUNK)
            f.seek(start)
            lines = (f.read(position - start) + rest).split(b"\n")
            position, rest = start, lines[0]
            yield from reversed(lines[1:])
        yield rest


def context_used(transcript: str) -> Optional[int]:
    """Tokens in the conversation at the model's last reply, from the session's transcript."""
    for line in _lines_from_the_end(Path(transcript)):
        if b'"usage"' not in line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue  # half written
        message = entry.get("message") if isinstance(entry, dict) else None
        usage = message.get("usage") if isinstance(message, dict) else None
        if not isinstance(usage, dict) or entry.get("isSidechain"):
            continue
        return sum(usage.get(key) or 0 for key in (
            "input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens", "output_tokens"))
    return None


def _repeat_note(hook_input: dict, state: dict) -> str:
    tool, given = hook_input.get("tool_name"), hook_input.get("tool_input")
    if not tool:
        return ""
    if isinstance(given, dict):
        # Says why the call is made, not what it does.
        given = {key: value for key, value in given.items() if key != "description"}
    call = hashlib.sha256(json.dumps([tool, given], sort_keys=True, default=str).encode()).hexdigest()
    calls = state.setdefault("calls", {})
    who = str(hook_input.get("agent_id") or "main")
    last, count = calls.get(who) or (None, 0)
    count = count + 1 if call == last else 1
    calls[who] = [call, count]
    return REPEAT_NOTE.format(tool=tool, count=count) if count % REPEATS == 0 else ""


def _context_note(hook_input: dict, state: dict) -> str:
    # In a subagent the transcript named here is still the main one's.
    transcript = hook_input.get("transcript_path")
    if not transcript or hook_input.get("agent_id"):
        return ""
    used, limit = context_used(transcript), compacts_at(hook_input)
    if used is None:
        return ""
    if used < limit * WARN_SHARE:
        state["context_told"] = False  # room again, after a compaction
        return ""
    if state.get("context_told"):
        return ""
    state["context_told"] = True
    return CONTEXT_NOTE.format(used=round(used / 1000), limit=round(limit / 1000))


def _load(path: Path) -> dict:
    try:
        state = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return state if isinstance(state, dict) else {}


def notes(hook_input: dict, job_dir: Path) -> str:
    """What to tell the run after this tool call; "" for nothing. Never raises."""
    path = job_dir / "watch.json"
    state, told = _load(path), []
    for note in (_repeat_note, _context_note):
        try:
            told.append(note(hook_input, state))
        except Exception:  # noqa: BLE001 - advice; no reason to disturb the run
            pass
    try:
        # Written whole and swapped in: another call's hook may be reading it.
        draft = path.with_name(f"watch.{os.getpid()}.tmp")
        draft.write_text(json.dumps(state))
        draft.replace(path)
    except OSError:
        pass
    return "\n\n".join(note for note in told if note)

"""Hold a tool back until the person has approved: the agent profile's `gates`.

    python -m workflow.deploy.approval_gate <job_dir>/mcp.json '<gates JSON>'
                                              (Claude Code PreToolUse hook)

A prompt that says "wait for approval" is a request; a run can still render
before anyone answered. A gate is {"tool": "mcp__automation__render",
"answer": "Approve"}: the tool is refused until an ask_user question was
answered with that option. agent_mcp records the answers as the server gives
them (record_answer), so nothing the model writes in between counts.

The record lasts as long as the run, through a resume on this machine too; a
run moved here from another device asks again. The cloud runner's
tools/agent-runner/src/approval-gate.ts does the same; keep them alike.

The record is a file in the job directory, so this stops a run that got ahead
of its person, not one with a shell that sets out to forge an approval.

Prints the refusal as the hook's JSON output, or nothing to let the call go
ahead. A gate that can't be checked refuses.
"""

import json
import re
import shlex
import sys
import threading
from pathlib import Path
from typing import List, Optional

from workflow.own_module import module_args

ANSWERS_FILE = "answers.json"
_lock = threading.Lock()  # agent_mcp answers each tool call on a thread of its own


def plain(answer: str) -> str:
    """An option as compared: any case, without "(Recommended)" or end punctuation."""
    text = re.sub(r"\(recommended\)\s*$", "", answer, flags=re.IGNORECASE).strip()
    return re.sub(r"[.!]+$", "", text).lower()


def gates_of(profile: Optional[dict]) -> List[dict]:
    """The profile's gates; [] when it has none (an older server). Raises
    ValueError on one it can't read, as running the tool ungated is worse."""
    gates = (profile or {}).get("gates") or []
    if not isinstance(gates, list):
        raise ValueError(f"the agent profile's gates are not a list: {gates!r}")
    for gate in gates:
        if not (isinstance(gate, dict) and all(isinstance(gate.get(key), str) and gate[key].strip()
                                               for key in ("tool", "answer"))):
            raise ValueError(f"the agent profile has a gate without a tool and an answer: {gate!r}")
    return [{"tool": gate["tool"].strip(), "answer": gate["answer"].strip()} for gate in gates]


def hook_settings(mcp_path: Path, gates: List[dict]) -> list:
    """The PreToolUse entry (for run_settings) that holds the gated tools."""
    if not gates:
        return []
    command = shlex.join([sys.executable, *module_args(
        "workflow.deploy.approval_gate", str(mcp_path), json.dumps(gates))])
    return [{"matcher": "|".join(sorted({gate["tool"] for gate in gates})),
             "hooks": [{"type": "command", "command": command, "timeout": 10, "onFailure": "block"}]}]


def _answers(job_dir: Path) -> set:
    try:
        return set(json.loads((job_dir / ANSWERS_FILE).read_text()))
    except (OSError, ValueError, TypeError):
        return set()


def record_answer(job_dir: Optional[Path], answer: Optional[str], to: Optional[str] = None) -> None:
    """Record an answer to ask_user. `to` is whom it was put to: in a plan
    another agent may answer, and that is not the person's approval."""
    if job_dir is None or not answer or (to or "user").strip().lower() not in ("", "user"):
        return
    with _lock:
        answers = _answers(job_dir) | {plain(answer)}
        # Replaced whole: the hook may be reading it.
        new = job_dir / f"{ANSWERS_FILE}.new"
        new.write_text(json.dumps(sorted(answers)))
        new.replace(job_dir / ANSWERS_FILE)


def forget_answers(job_dir: Path) -> None:
    """For a run that starts over in the same job directory."""
    (job_dir / ANSWERS_FILE).unlink(missing_ok=True)


def refusal(tool: str, gates: List[dict], job_dir: Path) -> Optional[str]:
    """Why this tool may not run yet, None when it may."""
    answers = _answers(job_dir)
    for gate in gates:
        if gate["tool"] == tool and plain(gate["answer"]) not in answers:
            return (f"{tool} waits for the person's approval, and none is on record in this run. "
                    "Say what you will do and ask with mcp__run__ask_user, with "
                    f"\"{gate['answer']}\" as one of the options, worded exactly so. Call the tool "
                    "again once they have picked it; do not look for a way around it.")
    return None


def main(argv: Optional[list] = None, stdin=None, stdout=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    try:
        tool = json.loads(stdin.read())["tool_name"]
        reason = refusal(tool, json.loads(argv[1]), Path(argv[0]).parent)
    except Exception as e:  # noqa: BLE001 - a gate that can't be read stays shut
        reason = f"Couldn't check whether the person approved this ({e!r}), so it was not run."
    if reason:
        stdout.write(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": reason}}))
        stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())

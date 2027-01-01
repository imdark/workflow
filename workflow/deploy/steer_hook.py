"""Hand a running agent what the person sent it from NotesGraph.

    python -m workflow.deploy.steer_hook <job_dir>/mcp.json   (Claude Code hook)

`claude --print` reads no input once started, so a run is steered through
its hooks instead (see `jobs.claude_code_argv`): after every tool call
(PostToolUse) the instructions sent since the last one go to the model as
context alongside the tool's result, and one sent as the agent wraps up
(Stop) sends it back to work. The server hands each instruction out once and
writes it into the run's transcript as it does. After a tool call the run is
also told when it repeats itself or its context is nearly full (run_watch).
A run that stops with a failing check or an unanswered search is sent back
too, up to three times (loop_gate); for that, every tool call is noted,
failed ones (PostToolUseFailure) as well.

Connection details come from the run's own MCP config, the `run` server's
environment, so the token is in one owner-only file rather than on a
command line. Reads the hook's JSON input on stdin and prints its JSON
output on stdout; prints nothing when there is nothing to say. Never fails:
a hook that errors would put noise in front of the model for no gain.
"""

import json
import sys
from pathlib import Path
from typing import Callable, Optional

from workflow.deploy import loop_gate, run_watch
from workflow.deploy.agent_mcp import Questions, steer_note


def questions_for(mcp_config: Path) -> Optional[Questions]:
    """The run's connection to NotesGraph, from its MCP config; None if unreadable."""
    try:
        env = json.loads(mcp_config.read_text())["mcpServers"]["run"]["env"]
        return Questions(env["NG_URL"], env["NG_WORKSPACE"], env["NG_JOB"], env["NG_TOKEN"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def hook_output(event: str, note: str) -> Optional[dict]:
    """What to print for `event` to put `note` to the model; None for nothing."""
    if not note:
        return None
    if event == "Stop":
        return {"decision": "block", "reason": note}
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": note}}


def _gate(step: Callable, job_dir: Path, hook_input: dict) -> str:
    """One step of the loop gate; "" when it can't be taken."""
    try:
        return step(job_dir, hook_input) or ""
    except Exception as e:
        print(f"loop gate: {type(e).__name__}: {e}", file=sys.stderr)
        return ""


def main(argv: Optional[list] = None, stdin=None, stdout=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    if not argv:
        return 0
    mcp_config = Path(argv[0])
    try:
        hook_input = json.loads(stdin.read() or "{}")
    except ValueError:
        hook_input = {}
    if not isinstance(hook_input, dict):
        hook_input = {}
    event = str(hook_input.get("hook_event_name") or "PostToolUse")
    job_dir = mcp_config.parent
    if event != "Stop":
        # Before NotesGraph is asked: a hook killed while waiting has it noted.
        _gate(loop_gate.record, job_dir, hook_input)
    if event == "PostToolUseFailure":
        return 0
    questions = questions_for(mcp_config)
    told = [steer_note(questions.take_steers()) if questions else ""]
    if event == "PostToolUse":
        # Not on Stop: a warning is no reason to send it back to work.
        told.append(run_watch.notes(hook_input, job_dir))
    elif event == "Stop" and not told[0]:
        # The person's message goes first; the next stop is judged again.
        told.append(_gate(loop_gate.sent_back, job_dir, hook_input))
    output = hook_output(event, "\n\n".join(note for note in told if note))
    if output:
        stdout.write(json.dumps(output))
        stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())

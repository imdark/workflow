"""Hand a running agent what the person sent it from NotesGraph.

    python -m workflow.deploy.steer_hook <job_dir>/mcp.json   (Claude Code hook)

`claude --print` reads no input once started, so a run is steered through
its hooks instead (see `jobs.claude_code_argv`): after every tool call
(PostToolUse) the instructions sent since the last one go to the model as
context alongside the tool's result, and one sent as the agent wraps up
(Stop) sends it back to work. The server hands each instruction out once and
writes it into the run's transcript as it does. After a tool call the run is
also told when it repeats itself or its context is nearly full (run_watch).
Once another runner has claimed the job, the hook ends the agent instead.

Connection details come from the run's own MCP config, the `run` server's
environment, so the token is in one owner-only file rather than on a
command line. Reads the hook's JSON input on stdin and prints its JSON
output on stdout; prints nothing when there is nothing to say. Never fails:
a hook that errors would put noise in front of the model for no gain.
"""

import json
import sys
from pathlib import Path
from typing import Optional

from workflow.deploy import run_watch
from workflow.deploy.agent_mcp import JobCancelled, Questions, steer_note


def questions_for(mcp_config: Path) -> Optional[Questions]:
    """The run's connection to NotesGraph, from its MCP config; None if unreadable."""
    try:
        env = json.loads(mcp_config.read_text())["mcpServers"]["run"]["env"]
        return Questions(env["NG_URL"], env["NG_WORKSPACE"], env["NG_JOB"], env["NG_TOKEN"],
                         claim_file=Path(env["NG_CLAIM_FILE"]) if env.get("NG_CLAIM_FILE") else None)
    except (OSError, ValueError, KeyError, TypeError):
        return None


def hook_output(event: str, note: str) -> Optional[dict]:
    """What to print for `event` to put `note` to the model; None for nothing."""
    if not note:
        return None
    if event == "Stop":
        return {"decision": "block", "reason": note}
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": note}}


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
    questions = questions_for(mcp_config)
    try:
        told = [steer_note(questions.take_steers()) if questions else ""]
    except JobCancelled as e:
        # Another runner's run now: end this agent, if it isn't ending already.
        if event != "Stop":
            stdout.write(json.dumps({"continue": False, "stopReason": f"Stopped: {e}."}))
            stdout.flush()
        return 0
    if event == "PostToolUse":
        # Not on Stop: a warning is no reason to send it back to work.
        told.append(run_watch.notes(hook_input, mcp_config.parent))
    output = hook_output(event, "\n\n".join(note for note in told if note))
    if output:
        stdout.write(json.dumps(output))
        stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())

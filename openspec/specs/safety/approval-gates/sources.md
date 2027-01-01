# approval-gates: sources

## Code

- `workflow/deploy/approval_gate.py`: reading the gates (`gates_of`), the hook and its settings (`main`, `hook_settings`, `refusal`), comparing answers (`plain`), the record (`record_answer`, `forget_answers`).
- `workflow/deploy/agent_mcp.py`: `call_tool` records each answer to `ask_user`.
- `workflow/deploy/jobs.py`: `claude_code_argv` reads the profile's gates and forgets the answers of a run that starts over; `run_settings` attaches the hook.

## Tests

- `tests/test_approval_gate.py`: the hook run as Claude Code runs it, with answers given through `ask_user`: before and after the approval, how an answer is compared, resume and fresh start, a gate that cannot be read, an answer that cannot be recorded.
- `tests/test_own_module.py`: the hook starts with the current folder off the import path.

## Related specs

- `runner/agent-run-interaction`: `ask_user`, and instructions added to its result.
- `runner/agent-job-runner`: the run's settings and `mcp.json`, and the profile a job carries.
- `runner/agent-run-checkpoints`: when a run is resumed.
- `runner/device-automations`: a profile's tools, served as `mcp__automation__<name>`.
- `safety/push-guard`, `safety/run-hardening`: the other `PreToolUse` hooks of a run.
- `notes-graph: agents/video-agents`: the profile that gates `render` and `render_clips`.
- `notes-graph: runners/cloud-agent-runner`: the cloud runner, which holds gated tools the same way.

## Requirements with no test

- A gate that cannot be checked stays shut: the 10 second limit, and that Claude Code blocks the call when the hook fails (only the setting is tested).
- A gate wf cannot read stops the run: that the job is then reported as failed.

## Open questions

- Any `ask_user` question answered with the option opens the gate, whatever it asked about, and for every later call. The cloud runner does the same. Should an approval belong to one question or one render?
- A run moved here from another device asks again, as `answers.json` is not part of a checkpoint. Should the approval move with the run?

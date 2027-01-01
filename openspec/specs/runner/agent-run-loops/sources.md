# agent-run-loops: sources

## Code

- `workflow/deploy/loop_gate.py`: the rules for sending a run back (`record`, `sent_back`), what is left open (`left_over`), and `gate.json` with its lock.
- `workflow/deploy/check_command.py`: which commands are checks (`checks_in`) and when one makes up for another (`covers`).
- `workflow/deploy/shell_line.py`: a shell line as its simple commands, each with its directory and whether the line's exit code is its own.
- `workflow/deploy/check_output.py`: how a check went, by its exit code or by its summary (`verdicts`).
- `workflow/deploy/job_exec.py`: tells the gate of the directory setup handed over (`loop_gate.works_in`), and that a run is a review of code.
- `workflow/deploy/query_log.py`: the query log: a row per lookup (`lookups_of`), what is taken out of its URLs (`_without_secrets`), the gaps (`open_gaps`), closing them (`close`), the text (`render`) and the upload (`save`).
- `workflow/deploy/steer_hook.py`: the hook that calls the gate after each tool call and at the stop.
- `workflow/deploy/agent_mcp.py`: the `query_log` tool.
- `workflow/deploy/plan_work.py`: whether the work merged in for a plan step changed code (`merged_code`), and where the merging began when the step starts over (`merge_start`).
- `workflow/deploy/jobs.py`: fails a review that passed code unchecked (`_run_claimed`), sets the hooks up (`run_settings`), readies the state (`run_job`), adds what is left open to the result (`_with_left_over`), sends the log (`_send_query_log`), and the research prompt.

## Tests

- `tests/test_loop_gate.py`: what a check is, both loops, the shared rounds, closing gaps, the state between hooks and broken state.
- `tests/test_query_log.py`: the rows of each tool, the log's text and upload, and whole runs: a red test, a green test, a fixed test, open gaps and answered gaps, and plan steps that review code.
- `tests/test_plan_work.py`: whether merged work changed code.
- `tests/test_agent_profile_automations.py`: edits in a directory setup handed over.
- `tests/test_agent_claude_code.py`: the exact set of hooks a run gets.

## Related specs

- `runner/agent-run-interaction`: the steering hook that carries the gate, and what the person sends a run.
- `runner/agent-run-records`: the warnings about repeated calls and context, which never send a run back.
- `runner/agent-run-checkpoints`: resuming a run, which keeps `gate.json` and the query log, and moving one, which does not.
- `runner/agent-job-runner`: the settings, the job's folder and the final report.
- `runner/multi-agent-plans`: the check step whose answer holds a verdict.
- `notes-graph: runners/cloud-agent-runner`: the same rules in the cloud runner.

## Requirements with no test

- Only edits to code in the run's checkout need a check: each extension in the list, and `MultiEdit` and `NotebookEdit`.
- A failed last write is sent back once: a failed file edit.

## Open questions

- The cloud runner still reads a check from any command that names one and trusts the exit code of a pipe. Its `check-command.ts` and `verify-gate.ts` need the same rules.
- The cloud runner counts 3 rounds for each loop, so a run with both open can go 6 rounds there and 3 here. Should the cloud share them too?
- A send-back costs another turn. A run close to its cost limit could end with a budget error in place of its answer. Should the gate stand down near the limit?
- A run moved to another device starts there with no failing checks and no used rounds. Should `gate.json` move with it?

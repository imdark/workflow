# agent-run-suspension: sources

## Code

- `workflow/deploy/suspend.py`: when to suspend and how (`ClaudeTalk`, `kill_tree`), the files (`suspended.json`, `resuming.json`, `granted.json`), the call let through once (`take_granted`), what the agent is told (`resume_prompt`, `start_over_note`, `answer_note`).
- `workflow/deploy/job_exec.py`: the prompt over stdin, counting on from before (`Narrator`), what a suspended run leaves (`_leave_suspended`), the opening lines left out.
- `workflow/deploy/jobs.py`: reading the answer (`_answer_to`), going on and after a cut (`run_job`), this attempt's own suspension (`_watch`), giving the job back (`_give_back`, `serve`), cleaning up (`discard_suspended`, `sweep_suspended`, `_says_gone`).
- `workflow/deploy/agent_mcp.py`: the `waiting-<id>` file (`Questions.ask`) and the allowed call in `approve`.
- `workflow/deploy/approval_gate.py`: `record_answer`, which `_let_through` in `jobs.py` calls with the answer.
- `workflow/deploy/checkpoint.py`: whether the session had the answer (`session_heard`), and how long a suspended run's checkpoint is kept (`prune`).
- `workflow/deploy/run_changes.py`: the changes carried over (`ChangeRecorder.dump`, `load`).
- `workflow/cli_agent.py`: the line `wf agent serve` prints for a suspended run.
- `docs/MOBILE_AGENTS.md`: "Suspended while it waits".

## Tests

- `tests/test_agent_suspend.py`: all of it, with a stand-in for Claude Code and for the server.
- `tests/test_agent_job_claims.py`: a claim lost as the run is suspended.
- `tests/integration/measure_suspended_run.py`: measures what a waiting run holds, with the real Claude Code and a stand-in model. Not part of the test suite.

## Related specs

- `runner/agent-job-runner`: claiming, slots, the job's folder, and when a worktree is removed.
- `runner/agent-run-interaction`: how a question is asked and waited on.
- `runner/agent-run-checkpoints`: resuming an interrupted attempt, and how long checkpoints are kept.
- `runner/agent-run-loops`: the query log, sent when the run ends.
- `safety/approval-gates`: the tools an answer given while suspended opens.
- `safety/push-guard`: a push approved while the run is suspended.
- `notes-graph: agents/agent-run-lifecycle`: suspending a run on the server's side, and queueing it again when it is answered.
- `notes-graph: runners/runner-protocol`: `suspendAfterMs` in a claim, and the `suspend` and `questions/<id>` routes.

## Requirements with no test

- A run with a limit gets its prompt over stdin: the command line of the real Claude Code (the stand-in takes its prompt the same way).
- A suspended run leaves what it needs to go on: that a plan step's branch is not handed on.
- A suspended run gives its slot up and the job back: all 5 tries failing, and the printed line.
- A run answered or stopped as it is given back is not left suspended: `queued`.
- The transcript goes on without a new start.
- A suspended run that never goes on is cleaned up: the 600 seconds.

## Open questions

- A run whose question is answered by nobody stays suspended, with its worktree and checkpoint, for as long as the job does on the server. Is a limit wanted?

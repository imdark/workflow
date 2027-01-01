# agent-run-records: sources

## Code

- `workflow/deploy/run_changes.py`: the record of what a run changed: notes and files from tool calls (`ChangeRecorder`), which tool names are NotesGraph's (`_note_tool`), the git part (`git_base`, `git_changes`), the caps and the size limit (`fit`).
- `workflow/deploy/job_exec.py`: feeds the run's tool calls to the recorder (`Narrator`), writes `changes` into `result.json` (`run`), and writes `stopped` and no result for a run that was stopped.
- `workflow/deploy/jobs.py`: reads `changes` from `result.json` (`_watch`), reports it with `done` or `error` (`_run_claimed`), and removes a job's worktree at its end unless work would be lost (`_drop_worktree_if_empty`, `LEFT_BRANCH`).
- `workflow/deploy/run_watch.py`: the repeated-call and context warnings, and `watch.json`, which is written without a lock.
- `workflow/deploy/steer_hook.py`: the hook that hands the warnings to the model after a tool call, with what the person sent.
- `workflow/deploy/job_worktrees.py`: finding job worktrees, their state, their job's status, the processes inside, which can go, and removing one.
- `workflow/cli_agent.py`: the `wf agent worktrees` command and what it prints.

## Tests

- `tests/test_run_changes.py`: notes, file tools, failed calls, the caps, the size limit, the git part, subagents, and `changes` in `result.json`.
- `tests/test_agent_jobs.py`: `changes` reported with `done` and with `error`, and read from `result.json`.
- `tests/test_agent_checkpoint.py`: a resumed job's changes counted from the first attempt's start.
- `tests/test_agent_checkpoint_upload.py`: a moved run's worktree left in place.
- `tests/test_run_watch.py`: the fifth identical call, the count per agent, the context warning and its thresholds, delivery with a steer, nothing on `Stop`, broken state.
- `tests/test_agent_claude_code.py`: a job's worktree removed when its work is on a branch, and kept with uncommitted changes.
- `tests/test_agent_profile_automations.py`: a stopped run writing `stopped` and no `exit_code`.
- `tests/test_job_worktrees.py`: the states, squash merges, which worktrees can go, `--clean`, the real process list, the command's output.

## Related specs

- `runner/agent-job-runner`: the job's folder, its worktree, how a run is stopped and how it is reported.
- `runner/agent-run-interaction`: the steering hooks that carry the warnings, and what the person sends a run.
- `runner/agent-run-checkpoints`: the saved starting point the git part counts from, and a follow-up getting its worktree back from `worktree.json`.
- `runner/multi-agent-plans`: a plan step's changes, counted after the earlier steps' work is merged.
- `branches/worktree-prune`: `wf prune`, which removes task worktrees beside a repo.
- `notes-graph: runners/runner-protocol`: the report that takes `changes`.
- `notes-graph: agents/agent-run-lifecycle`: the job statuses `wf agent worktrees` reads.
- `notes-graph: agents/plans`: the lane check, which reads the paths in `changes.git.stat`.
- `notes-graph: agents/run-review`: where a run's changes are shown.
- `gale: terminals/agent-runs`: the editor's board, which shows `changes` as files and diffs.

## Requirements with no test

- A run that was stopped leaves no record: that `result.json` is not written, and a run past its time limit.
- A NotesGraph note tool is told by its name: a tool on another server, a bare name, and a server name in another case.
- Each part of the record is capped: the caps of 100 on created notes and links, and the limit of 200 untracked files.
- The whole record stays under 200,000 bytes: emptying `git.stat` as the last step.
- Git is best effort: a git command that fails or runs out of time.
- The compaction point is the smaller of the model's window and 400,000 tokens: the default of 200,000 when the hook gives no window.
- A job's worktree stays when removing it would lose work: commits on a detached HEAD that no branch holds.
- wf agent worktrees lists what jobs left and what removing each would lose: the order of the lines, the ` · ` between the parts, and the processes left out when there are none.
- A worktree's state says what removing it would lose: the `broken` state.
- Each worktree shows how its job ended and what runs inside: the line "can't tell what runs inside".
- Only a merged, ended, idle worktree can go: the closing line `<count> can go: wf agent worktrees --clean`.
- --clean removes the ones that can go and keeps their branches: the line `→ kept: it changed just now`.

## Open questions

- A run stopped from NotesGraph (cancelled or moved) reports no `changes`: the record is only made when the run ends on its own. Should a cancelled run still say what it changed?
- A job whose status is `moved` is not among the statuses that let a worktree go, so `wf agent worktrees --clean` never removes a moved run's worktree. Is that meant?
- The context warning takes the session's window from `context_window.context_window_size` in the hook's input. Nothing in this repo shows that Claude Code sends that field to a `PostToolUse` hook; the tests pass it in by hand. Without it the compaction point is 200,000 tokens for every model, so a 1M-token session would be told at 160,000. Does the hook get the field?
- The 400,000 default comes from a note in the module that sessions on 1M-token models compacted near 367k tokens on one machine, not from a documented Claude Code value. Is it still right?
- `runner/agent-job-runner` also states when a `claude-code` job's worktree is removed at its end. Which of the two capabilities should hold that rule?

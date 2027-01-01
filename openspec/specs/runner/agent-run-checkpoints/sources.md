# agent-run-checkpoints: sources

## Code

- `workflow/deploy/checkpoint.py`: the starting point (`run_base`), the session record (`save_session`, `find_session_file`), whether a session can be resumed (`interrupted_session`, `resumable`), the snapshot and its ref (`stage`, `commit`), the bundle (`bundle_range`, `write_bundle`), the manifest (`Checkpointer`), packing an upload (`pack`), the last checkpoint of a moved run (`take_last`), dropping and pruning (`discard`, `prune`), the resume and follow-up prompts (`RESUME_PROMPT`, `follow_up_prompt`), and the limits (`CHECKPOINT_EVERY_SECONDS`, `MAX_FILE_BYTES`, `MAX_BUNDLE_BYTES`, `MAX_SKIPPED_FILES`, `GIT_TIMEOUT`, `KEEP_DAYS`).
- `workflow/deploy/job_exec.py`: where checkpoints are taken as the agent prints (`run`), the `error` checkpoint, the log lines for a resumed run and a follow-up, setup and the plan step's branch skipped on resume.
- `workflow/deploy/jobs.py`: whether a job resumes (`run_job`, `first_turn`, `_resume_workdir`), `--resume` on the command line (`claude_code_argv`), follow-ups (`follow_up`, `_follow_up_prompt`, `job_workdir`, `_left_branch`), what `cmd.json` carries (`resumed`, `followsUp`, `job`), the upload route (`JobClient.upload_checkpoint`), uploads and their failures (`_CheckpointUploader`, `MAX_UPLOAD_BYTES`), what a report's answer asks for (`_Reporter`), a stop that comes after the run ended (`_watch`), the hand-over (`_hand_over`), dropping on done and cancel (`_run_claimed`), pruning at start (`serve`).
- `workflow/deploy/run_changes.py`: the repository's top, commit and branch at the start (`git_base`), and the file edits the manifest's `outside` is taken from (`ChangeRecorder`).
- `workflow/cli_agent.py`: the line `wf agent serve` prints when a run moved.
- `workflow/deploy/profile_automation.py`: `handed_over`, the folder a setup step gave the agent.
- `docs/MOBILE_AGENTS.md`: the design, and "Phase 2 as built" for the runner's side of a move.

## Tests

- `tests/test_agent_checkpoint.py`: the snapshot, what moves a checkpoint, the 120 seconds, big files, a repo holding the job's folder, pruning, the base across attempts, resuming an interrupted attempt end to end, follow-ups.
- `tests/test_agent_checkpoint_upload.py`: the manifest's `cwd`, `top` and `headBranch`, the bundle against origin, what an upload holds, upload failures, the report's answers, the last checkpoint of a moved run, a move and a failure end to end.
- `tests/test_agent_suspend.py`: how long a suspended run's checkpoint is kept.
- `tests/test_agent_profile_automations.py`: setup skipped on resume, resume decided where setup moved the agent, and a stopped run leaving no `exit_code`.

## Related specs

- `runner/agent-job-runner`: claiming and reporting, the job's folder and worktree, how a run is stopped and cancelled, how Claude Code is started.
- `runner/agent-run-suspension`: a run closed while its question waits, its checkpoint, and what it is told when it goes on.
- `runner/agent-run-records`: the record of what a run changed, which counts from the same starting point; when a job's worktree is removed and `worktree.json`.
- `runner/device-automations`: a profile's setup steps and `automation.json`.
- `runner/multi-agent-plans`: putting a plan step on its branch, which a resumed run skips.
- `notes-graph: runners/runner-protocol`: the report route and its answers (`moveTo`, status `moved`), and the checkpoint upload route.
- `notes-graph: agents/run-move-and-checkpoint`: moving a run, keeping its checkpoint, and queueing the run that continues it.
- `notes-graph: agents/agent-run-lifecycle`: follow-up jobs (`continues`), leases, and a job claimed again after its runner died.
- `notes-graph: runners/cloud-agent-runner`: restoring a checkpoint on the cloud runner.

## Requirements with no test

- The newest checkpoint replaces the one before it, whole: that `checkpoint.new/` and `checkpoint.old/` are gone afterwards.
- The work is snapshotted without touching the agent's checkout: the stash.
- The snapshot commit is made as wf: the message, the author, and the ref holding one commit.
- Big untracked files are left out of the snapshot: the limit of 200 files.
- A snapshot git cannot make leaves the checkpoint without the work.
- The manifest lists the files changed outside the working folder: how the list is made from the run's tool calls (only its carry-over into a move's checkpoint is tested).
- The bundle opens in a clone of origin: a bundle over 50 MB, and git failing to bundle.
- The provider's session is recorded as soon as it starts: the order `CLAUDE_CONFIG_DIR` is read in.
- A failed upload is retried, skipped or given up on by its cause: the 413 answer, and a status other than 400, 404 and 413.
- An upload holds only four named files: a checkpoint replaced while it was being packed.
- A run asked to move is handed over with a last checkpoint: the line `wf agent serve` prints.
- A report's answer is read as cancelled, then moved, then asked to move: an answer that holds more than one of the three, and a report that fails.
- A move that comes after the agent ended is not acted on.
- A run that finished or was cancelled drops its checkpoint: that the runner does it on cancel, and the removal of `ckpt.index` and the packed upload.
- A resumed run does not prepare its working folder again: the plan step's branch.
- A follow-up run carries on the ended run's session: the job's own interrupted attempt going first, follow-ups of `workflow`, `research` and profile jobs, and other jobs ignoring `continues`.
- A claude-code follow-up works in the earlier run's worktree: the worktree made detached when the branch cannot be checked out.
- A workflow follow-up keeps the earlier run's task.
- A follow-up's log says which run it follows.

## Open questions

- `docs/MOBILE_AGENTS.md` describes a destination `wf agent serve` restoring a moved run: downloading the checkpoint, fetching the bundle, placing the session. No code here downloads or restores a checkpoint, so a device runner can hand a run over but cannot take one in. Is the device side of a restore still planned?
- The design's manifest lists the agent recipe, access level, skills, task ids, original prompt and `needs`, and a separate `outside.json`. The manifest as built has `job` (six fields) and an `outside` list inside it, and no `needs`. Which of the missing fields does a destination need?
- The design names the snapshot commit "wf checkpoint <job> #<seq>"; the code writes "wf checkpoint <job>". Is the `seq` wanted in the message?
- The design takes a checkpoint after each top-level turn. The code takes one only when the agent prints a line and 120 seconds have passed, so a run that is silent through a long tool call takes none meanwhile. Is a timer wanted?
- `handoff.md` is uploaded when present, but nothing writes it (the design's handoff turn is not built). Is the handoff turn still planned?
- A run that the server moved keeps its worktree, checkpoint ref and `session.json` here. Nothing removes the worktree later, and the checkpoint goes after 14 days. The design's orphan checkpoint from the old device is not built. Who cleans up after a moved run?
- A follow-up of a `research` job, or of a profile job that works in its job folder, never resumes the earlier session: it works in its own new folder, and a session resumes only in the folder it ran in. Should such follow-ups run in the earlier run's folder?
- An attempt whose agent finished on its own after the runner died (it wrote `exit_code`) is not resumed and its result is not used: the job starts over when claimed again. Should the finished attempt's result be reported instead?
- A job that follows up a run and also has an interrupted attempt of its own resumes its own session with the interrupted-run note, yet its log says "following up run <id>: its session resumed". Is that line meant for this case?
- The 14 days are counted from when `manifest.json` was last written, and checkpoints are pruned only when `wf agent serve` starts, so a runner that stays up for weeks keeps older ones. Is a prune while it runs wanted?
- Mismatch with `notes-graph: agents/run-move-and-checkpoint`: the server lets a run be moved to a wf device and writes that it goes on "from checkpoint #<n>", but `movedFrom` is ignored here. The run starts over from the task and is not told what the first one did.

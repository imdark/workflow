# agent-job-runner: sources

## Code

- `workflow/deploy/jobs.py`: the runner. `JobClient` (claim, report with the claim held, read a job), `ClaimLost`, `serve` (the claim loop and its slots), `run_job` and `_watch` (prepare a job by its model, launch it, follow it), `_Reporter` (transcript and lease), `_run_claimed` (the final report), `claude_code_argv`, `run_settings`, `research_argv`, `command_argv`, `_provider_argv`, `start_job_task`, `job_workdir`, `job_home`, `_prompt`, `model_route`, `profile_skills_plugin`, `keep_awake`, `follow_log`, and the built-in prompts.
- `workflow/deploy/job_exec.py`: the process inside the tmux session. `Narrator` (the transcript and the outcome), `run` (the opening lines, setup, the agent, stop handling, `result.json`, `exit_code`), `_record_crash`, `keep_awake`, the 10 minute linger in `main`.
- `workflow/deploy/available.py`: the "Available here" block: what `run_job` puts in `cmd.json` for it (`facts`), and what `job_exec` checks and adds after setup (`look`, `block`, `missing_line`, `with_block`). The cloud runner's is notes-graph `tools/agent-runner/src/available.ts`.
- `workflow/cli_agent.py`: `wf agent serve`, `attach`, `logs` and `jobs`, the lines `serve` prints for each event, and `_client_and_device`, which finds the workspace and the device.
- `workflow/deploy/prereqs.py`: the tmux check and its install message.
- `workflow/session.py`: `task_home`, `RepoNotHere`, `is_blocked`, `TaskBlocked`, `start_in_worktree`, `apply_claude_env`, used to route and start a job.
- `workflow/run_origin.py`: the `NOTESGRAPH_RUN*` environment and the `x-notesgraph-run` header.
- `workflow/deploy/automations.py`: `can_run`, which decides whether automation jobs are asked for.
- `workflow/deploy/profile_automation.py`: `write_private`, which writes `cmd.json` for its owner only.
- `workflow/pid_manager.py`: the AI session mark a workflow job leaves on its task worktree while it runs.
- `workflow/worktree_prune.py`: `prune_task_worktree`, called when a workflow run ends.
- `workflow/net.py`: the errors that count as "the server cannot be reached".

## Tests

- `tests/test_agent_jobs.py`: claiming, slots, the reporter, the prompt, narration, command jobs, routing of the model choice, cost and changes in reports, keeping a Mac awake.
- `tests/test_agent_job_claims.py`: the claim sent with each report, a run whose claim is lost, a job given to its own runner again, two runners on one machine (with tmux and without), the tries at a finished run's report.
- `tests/test_agent_claude_code.py`: the Claude Code command line, `mcp.json`, allowed tools, profiles and their skills, research and OmniSeek, workflow jobs as tasks, the claude-code worktree, the time limit and waiting markers.
- `tests/test_agent_available.py`: the "Available here" block, from the job's profile to the prompt the agent starts with.
- `tests/test_agent_logs.py`: `wf agent logs` and following a job.
- `tests/test_agent_prereqs.py`: `wf agent serve` refuses to start without tmux.
- `tests/test_automations.py`: the claim's `kinds` and the fall back on a 403.
- `tests/test_dropped_connection.py`: a cut answer to a claim, to the OmniSeek health check and to a skill fetch.
- `tests/test_task_repo_routing.py`: a job for a repository this machine lacks.
- `tests/test_blocked_tasks.py`: a job on a blocked item or task.
- `tests/test_agent_profile_automations.py`: stopping the job's process, a crash, a profile's tools in `mcp.json`, models run on a server profile.
- `tests/test_agent_checkpoint.py`: `worktree.json` and the worktree a later run gets back.
- `tests/test_agent_suspend.py`: a worktree that several runs use.
- `tests/test_worktree_prune.py`: when a task worktree may be removed.

## Related specs

- `runner/agent-run-interaction`: the `run` MCP server (`ask_user`, `approve`, `set_title`, `upload_artifact`), the `waiting-*` files and the steering hooks.
- `runner/agent-rules`: the "Agent rules" note added to the system prompt and to each subagent.
- `runner/agent-run-loops`: when a run is sent back before it may end, what is added to its result, and a research run's query log.
- `runner/agent-run-checkpoints`: `base.json`, `session.json`, checkpoints and their upload, resuming an interrupted attempt, follow-up jobs (`continues`), and a run that is moved (`moved`, `moveTo`).
- `runner/agent-run-suspension`: a run closed while its question waits: `suspendAfterMs`, its slot, and how it goes on.
- `runner/agent-run-records`: the `changes` a run reports, the loop and context warnings, and `wf agent worktrees`.
- `runner/agent-service`: `wf agent install`, `--exit-on-update`, the API key a run signs in with and the fall back to the subscription when it is out of credit.
- `runner/device-automations`: jobs of kind `automation`, and a profile's setup steps, teardown steps and tools, and the connection and timeout its `automation` server gets for a paid tool.
- `runner/multi-agent-plans`: a plan step's `work`, its branch and its path guard.
- `runner/cloud-runner-contract`: `wf agent prepare-task`.
- `runner/device-registry`: the registered targets `wf agent serve` picks its device from.
- `terminals/remote-terminal`: the terminals `wf agent serve` also serves.
- `safety/approval-gates`: a profile's `gates`, and the `PreToolUse` hook that holds those tools.
- `safety/push-guard`: the `PreToolUse` hook on `Bash`.
- `safety/run-hardening`: the `PreToolUse` hook on `WebFetch`.
- `safety/repo-trust-limits`: the repository's CLAUDE.md, skills and settings, and the deny rules for secret files.
- `tasks/project-resolution`: how an item's `#repo:` field or NotesGraph project is matched to a configured repository.
- `branches/worktree-prune`: when a task worktree may be removed.
- `tools/wf-tools-mcp`: the `wf-tools` server a workflow job is given, and `wf agent runs` and `templates`.
- `sessions/claude-accounts`: the Claude login a workflow job runs with.
- `notes-graph: runners/runner-protocol`: the routes the runner calls (`devices/<device>/jobs/claim`, `jobs/<job>/report`, `jobs`, `jobs/<job>`, `devices/<device>`) and what their answers hold.
- `notes-graph: agents/agent-run-lifecycle`: queueing, leases, cancelling and the statuses a job goes through.
- `notes-graph: agents/agent-definitions`: the `profile` a job carries.
- `notes-graph: agents/agent-spend-and-routing`: `maxCostUsd` and the profile's `routing`.
- `notes-graph: agents/run-questions-and-approvals`: the questions `wf agent logs` prints.
- `notes-graph: agents/task-claims`: a job's tasks, which the server moves as this runner claims and ends it.
- `notes-graph: runners/device-registry`: the health check, a `command` job this runner runs or refuses.
- `notes-graph: agents/skill-library`: the library skills and skill notes in a job's profile, served by the NotesGraph server.
- `gale: terminals/agent-runs`: reads the transcript this runner writes.

## Requirements with no test

- The runner checks tmux, the workspace and the device before it starts: only the tmux check is tested.
- Jobs are claimed by polling the registry: the runner id, the wait between polls and the "Ran N job(s)" line.
- A failed claim does not stop the runner: the wait before the next claim, the 30 second limit and the web-page message.
- A full runner notices a raised limit without claiming: the message when the read fails.
- A job already running here is not started twice: the printed line.
- A run whose claim is lost stops and reports nothing more: the printed line.
- A runner that starts a job ends the attempt still running here: the SIGKILL.
- A runner leaves a job folder that was taken over alone: the AI session mark.
- Each job has its own folder: that a new attempt deletes the earlier attempt's files.
- A job runs in a tmux session a person can attach to: the size, killing a leftover session, the failure message and the 10 minutes it stays open.
- Any other job runs through the configured provider: `opencode`, `flow`, an unknown value, and the folder it runs in.
- A claude-code job works in its own worktree: the failure message.
- A claude-code job's worktree is removed only when nothing is lost: commits on a detached `HEAD` that no branch holds.
- A workflow job is started as a wf task: that the machine's current task does not change.
- A workflow job gets what a wf ai session gets: the Claude environment and the AI session mark on the worktree.
- A workflow job's task worktree is pruned when the run ends: that the runner calls it (the rules are tested).
- A research job has the device's OmniSeek attached: the default port.
- A research job needs OmniSeek running on the device: the 5 second limit.
- Command jobs run only with the device owner's opt-in: the empty command and the 60 second limit.
- The runner says which job it took and where to watch it: no test.
- The transcript opens by saying what runs: no test.
- A run that cannot start or crashes still reports why: "the run ended without writing a result" and "<program> exited <code>".
- A cancel from NotesGraph stops the run: the 60 second wait, the kill after 10 seconds and the printed line.
- wf agent attach opens a job's tmux session: no test.
- wf agent logs says what a job waits on and how it failed: the two question lines and a device with no jobs.
- wf agent jobs lists a device's recent jobs: no test.

## Open questions

- A follow-up that is cut off and never claimed again stays marked as using the worktree of the run it follows (`in-use-by-<job id>` in that run's folder), so that worktree is never removed. Nothing is lost by it. Who clears such marks?
- Ctrl-C. The help of `wf agent serve` (`workflow/cli_agent.py`) and `docs/CONVERSATION_CAPTURE.md` say a job already running "is left to finish". `serve` in `workflow/deploy/jobs.py` runs jobs on daemon threads and says Ctrl-C ends the runner without waiting. With tmux the job's process does go on in its session, but nothing reports its result, and the job is claimed again when its lease lapses. Which is meant is not written down, so no requirement covers Ctrl-C.
- `docs/MOBILE_AGENTS.md` ("Devices say what they can run") says the runner reports its providers, MCP servers, repositories and `allow_commands` with each claim. The claim sends only `runnerId`, `leaseSeconds` and `kinds`. Is the report still planned?
- A comment in `claude_code_argv` says a run's time limit bounds it in place of a turn limit, and `_watch` leaves time spent on an open question out of that limit (tested in `tests/test_agent_claude_code.py`). `wf agent serve` gives a time limit only to command jobs, which cannot ask. Is a time limit for Claude Code jobs meant to be set?
- A job's `tools` and `maxSteps` are read from the claim and never used. Are they meant to limit a device run, or only the in-tab loop?
- After a cancel the runner does not read the transcript again, so lines written while the run stops ("✗ stopped", teardown output) stay in `log.txt` and are not sent to the server. Is that wanted?
- Mismatch with `notes-graph: runners/runner-protocol`: the server answers 413 to a report over 2 MB. `_Reporter` keeps the whole unsent transcript and sends it again with each report, so every later report, the last one included, is refused too, the lease runs out and the run is claimed again. Should a long transcript be sent in parts?
- Mismatch with `notes-graph: runners/runner-protocol`: `headroom` in a job's profile is not read.
- Mismatch with `notes-graph: runners/runner-protocol`: a library skill or a skill note comes in the profile as a server path (`/api/registry/...`), which needs the runner's token. `profile_skills_plugin` opens it as a full URL with no token, so it is left out and nothing says so. A skill's `files` are not fetched either.
- Mismatch with `notes-graph: runners/runner-protocol`: a claim carries no `version`, so NotesGraph shows no version for a wf runner.
- Mismatch with `notes-graph: agents/run-questions-and-approvals`: `wf agent logs` prints an open question of kind `handoff` as "? is asking you", though another role's run answers it.

# device-automations: sources

## Code

- `workflow/deploy/automations.py`: runs one automation job: runtime choice, the child process and its environment, time limit, cancel, result and failure messages (`run_automation`, `can_run`, `SHELL_ENV_KEYS`).
- `workflow/deploy/automation_runner.js`: the node side: what the code is given, `sh`, console lines, the result line.
- `workflow/deploy/automation_actions.py`: the `actions` runtime: YAML shape, placeholders, `custom_command`, wf's other actions, optional actions, log lines (`parse`, `render`, `run`).
- `workflow/deploy/profile_automation.py`: a profile's steps and tools: placeholders, timeouts, transcript lines, step and tool environment, the tools file, the handover file (`run_steps`, `run_tool`, `shell_env`, `seconds`, `handed_over`).
- `workflow/deploy/automation_mcp.py`: the `automation` MCP server that serves a profile's tools (`handle`, `Tools`).
- `workflow/deploy/paid.py`: paid tools: the estimate, the question, the yeses of a run and the decision (`PaidGate`, `is_paid`, `estimate_line`, `parse_minutes`).
- `workflow/deploy/agent_mcp.py`: asking the question and posting the decision (`Questions.ask`, `Questions.log_decision`).
- `workflow/deploy/jobs.py`: running and reporting an automation job (`_run_automation`, `_Reporter`), preparing a profile's automation and where the agent works (`prepare_automation`, `_runner_repo`, `_resume_workdir`), adding the `automation` server and `mcp__automation` to the agent (`claude_code_argv`).
- `workflow/deploy/job_exec.py`: setup before the agent, teardown after it and where each runs (`_automation_steps`), the resumed run, a stop during setup, removing the tools file and tokens when the run ends (`_scrub`).

## Tests

- `tests/test_automations.py`: automation jobs in all three runtimes: result, log, `sh`, environment, time limit, cancel, actions YAML, reporting, claimed kinds.
- `tests/test_agent_profile_automations.py`: profile steps and tools: placeholders, argument variables, step order and failure, the MCP server, setup and teardown around the agent, handover, resume, stop, private files.
- `tests/test_agent_paid_tools.py`: paid tools: the estimate, a yes and a no, calls made together, a free call, no estimate, a stopped run, the decision log, a resume, and the real server asking.

## Related specs

- `runner/agent-job-runner`: claiming jobs and the kinds asked for (the 403 answer included), a job's folder and process, the agent's command line, keeping a Mac awake while a job runs, running a profile whose model the runner does not know.
- `runner/agent-run-interaction`: how a question waits for its answer, its `waiting-*` file and its progress notifications, which a paid tool's question shares.
- `runner/agent-run-records`: the files a run leaves (`result.json`, `log.txt`, `exit_code`, `stopped`, `cmd.json`).
- `runner/agent-run-checkpoints`: resuming an interrupted run.
- `runner/agent-service`: removing the API key from `cmd.json` when a run ends.
- `runner/cloud-runner-contract`: `wf agent prepare-task`, a setup step that writes `automation.json`.
- `setup/monitors-and-actions`: the action language and the action types an `actions` automation can use.
- `notes-graph: automations/automations`: automation jobs, their payload, and what the server does with the result and the log.
- `notes-graph: automations/workspace-secrets`: the secrets a job carries.
- `notes-graph: agents/agent-definitions`: agent profiles and their `automation`.
- `notes-graph: runners/runner-protocol`: the claim and report calls.
- `notes-graph: runners/cloud-agent-runner`: the cloud runner, which runs the same automations and profile steps.

## Requirements with no test

- An automation job carries its code, input, time limit and runtime: the 60-second default, a `runtime` wf does not know, and the "node is not installed" failure.
- JavaScript code runs as an async function body in its own process: the 256 MB heap limit and the given names other than `input` and `secrets`.
- The return value is the result and the console is the log: the "not JSON" failure, the 10,000-character cut, the `warn: ` and `error: ` prefixes, and the stack in the log.
- A shell automation can run commands with sh: the 100,000-character cap.
- Automation code sees little of the runner's environment: a `node` job getting only `PATH`, and `PYTHONPATH` for an `actions` job.
- A time limit or a cancel stops the code and its commands: a job the server says was moved, and that nothing more is reported after a cancel.
- The log is sent while the job runs.
- An automation job is reported done or error: the `error` report, its 2,000-character cut, and "exited without a result".
- An actions automation is a YAML list of actions run in order: a list at the top of the YAML, and "failed" as the reason.
- Actions YAML that cannot be run says why: code that is not YAML, and a missing or empty list.
- An actions run logs each action: the `✓` and `✗` lines, and what an action other than `custom_command` prints.
- Placeholders in actions are filled from the input and earlier results: a value that is not text.
- custom_command runs a shell command, and other types are wf's actions: `working_dir`, `environment`, the 20,000-character cap, and every type other than `custom_command`.
- The agent of a profile job starts where the profile says: a `research` job, and making the folder.
- Setup runs in the job's folder and teardown where the agent worked: teardown falling back to the job's folder.
- Profile steps and tools can use the job's placeholders: where `{repo}` and `{base_branch}` come from.
- Each profile step is written to the run's transcript: the timed-out line and the output under a failing step.
- A failing setup ends the run without the agent, and teardown still runs: the "teardown did not finish" line.
- Steps and tools get a small environment of their own: the `C.UTF-8` default.
- A tool's arguments reach its command as variables: the 20,000-character cap.
- A tool's command is a step's command with a time limit: placeholders in a tool's command.
- The automation server answers every request: `ping`, error -32601, a message with no `id`, and a long call not holding up others.
- A tool call that cannot be run is still answered: an unknown tool.
- A paid tool asks before its first call: the 120 second limit.
- A stop kills the running step or tool: the server being stopped by a signal (only its input closing is tested).

## Open questions

- A yes to a paid tool covers later calls that cost more than the estimate the person saw. The cloud runner does the same. Should a much larger call ask again?
- The top of `workflow/deploy/profile_automation.py` says tools and teardown get `$AGENT_CWD`. Setup steps get it too, because all three share one environment. Which is meant?
- `workflow/deploy/jobs.py` says a profile with `workdir: repo` gets no setup or teardown because wf makes the checkout. A `claude-code` or `workflow` job whose profile says another `workdir`, or none, still runs the profile's setup and teardown beside wf's own checkout. Is that meant?
- `workflow/deploy/automation_runner.js` says it must be kept in step with the cloud runner's code runner in notes-graph. Nothing here checks that the two give code the same names.
- Mismatch with `notes-graph: automations/automations`: automation code here gets no `notesgraph` helper and no `crypto`, though the server sends `NOTESGRAPH_TOKEN` and `NOTESGRAPH_WORKSPACE` in `secrets` for them. The server's Discover, living answers, interview and nightly templates call `notesgraph.fetch` and fail here with "notesgraph is not defined".

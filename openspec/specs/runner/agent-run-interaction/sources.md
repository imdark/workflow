# agent-run-interaction: sources

## Code

- `workflow/deploy/agent_mcp.py`: the `run` MCP server. `TOOLS` (the four tools and their input schemas), `handle` and `main` (the protocol), `call_tool` (each tool's result), `Questions` (ask, poll, title, artifacts, steers, retries), `progress_heartbeat`, `steer_note`, `local_only_reason`, `post_bytes`, `notify`, `notifier_app`, `MacQuestion` and `show_question` (the Mac notification).
- `workflow/deploy/steer_hook.py`: the `PostToolUse` and `Stop` hook that hands instructions to the model; `questions_for` reads the connection from `mcp.json`.
- `workflow/deploy/ask_notifier.swift`: the Mac app: the notification, its buttons, the dialog, the cancel and click files.
- `workflow/deploy/jobs.py`: `claude_code_argv` writes the `run` server into `mcp.json` with its environment and timeout; `run_settings` attaches the steering hook with a 30 second limit, 60 at the stop.
- `workflow/deploy/suspend.py`: `write_owner_only`, which writes the `waiting-*` file, and `take_granted`, the call `approve` lets through.
- `workflow/net.py`: the errors that count as a network failure. An HTTP error status is one of them.

## Tests

- `tests/test_agent_claude_code.py`: the protocol, `ask_user`, `approve`, `set_title`, the waiting file, progress, a cancelled run, rate limits, steering through tools and through the hook, the Mac notification and answering from it.
- `tests/test_agent_profile_automations.py`: `upload_artifact`, its limits and refusals, the `.verify` rule, attachments on a question, and what the tools advertise.
- `tests/test_agent_suspend.py`: what the waiting file holds, and the call allowed while the run was suspended.
- `tests/test_dropped_connection.py`: a reply cut during a poll, a tool call and a take of instructions.

## Related specs

- `runner/agent-job-runner`: starts the server for every Claude Code run, names `mcp__run__approve` as the permission prompt tool, sets the tool timeouts, reads the `waiting-*` files, and prints "? asking you" in the transcript and in `wf agent logs`.
- `runner/agent-run-loops`: what else the hook sends a run back over at the stop, and the `query_log` tool a research run's server has.
- `runner/device-automations`: asks about a paid tool's cost over the same connection.
- `runner/agent-run-records`: the loop and context warnings the same `PostToolUse` hook adds after the instructions.
- `runner/agent-run-suspension`: closes a run whose question waits past the job's limit, and the one call `approve` then allows without asking.
- `safety/approval-gates`: records each answer to `ask_user`, for the tools that wait for one.
- `safety/push-guard`: asks its "Push it?" question over the same connection.
- `notes-graph: runners/runner-protocol`: the routes used here (`questions`, `questions/<id>`, `questions/<id>/answer`, `title`, `artifacts`, `steer/take`) and their limits.
- `notes-graph: agents/run-questions-and-approvals`: what a question, a permission, "Allow all" and a steering instruction are, and that each instruction is handed out once.
- `notes-graph: agents/agent-run-lifecycle`: suspending a run that waits on a question.
- `notes-graph: agents/plans`: whom a plan step may ask.
- `notes-graph: runners/cloud-agent-runner`: the cloud runner's own run tools, which word the instructions and apply the `.verify` rule the same way.

## Requirements with no test

- The run server speaks MCP over stdio: the -32601 error and a line that is not JSON.
- approve puts a permission to the person: the cut at 200,000 characters.
- A waiting question leaves a marker in the job folder: a server started without `NG_JOB_DIR`.
- A run that is no longer running stops waiting: a reply with no `jobStatus`.
- A failed poll is not an answer: an error status (the test cuts the reply), and the 30 second limit.
- NotesGraph out of reach is an error result, not a crash: the "unknown tool" error, an error status on the post, and a reply that is not the JSON expected.
- set_title renames the run: the "Could not rename the run" message.
- upload_artifact sends a file the run made: the 600 second limit.
- A file that is missing or too big is not sent: the "path is required" error.
- A refused upload says what the server said: the "Could not send" message.
- Instructions sent meanwhile come back with a tool's result: after `upload_artifact`, and that `approve` takes none.
- The steering hook never fails the run: a hook given no config path.
- The notification can be answered on the Mac when Swift is installed: the build itself, the cache folder and the rebuild when the source changes.
- An answer given on the Mac is sent to NotesGraph: the "Could not send your answer" notification, and `allowAll`.
- A question answered elsewhere leaves the Mac: that the app quits when the server's process is gone.
- The Mac app offers every way to answer: no test; the Swift app is not run by the test suite.

## Open questions

- A poll that gets 401 (a token that stopped working) or 404 (a question the server no longer has) is polled again without limit, like any blip, so the call waits until the run itself is stopped. Should those two end the wait?
- A poll whose reply has no `jobStatus` stops the question with "Stop: the run is None". A server that does not send the field would stop every question. Is a missing status meant to count as not running?
- The module text at the top of `workflow/deploy/agent_mcp.py` lists three tools and says the server is started for a "claude-code" job. The code has four tools (`upload_artifact` is missing from the list) and starts the server for workflow, research and profiled jobs too.
- The `options` schema of `ask_user` says "At most 10". The server sends every option it is given and cuts only `attachments` (at 6). Is the limit left to NotesGraph?
- `approve` returns an error result, not a deny decision, when NotesGraph cannot be reached or the run is no longer running. What Claude Code does with an error from its permission prompt tool is not checked here.
- A line of input that is JSON but not an object (a list, a number) is not caught in `main` and would end the server. No client is known to send one.
- Mismatch with `notes-graph: agents/plans` and `notes-graph: agents/run-questions-and-approvals`: a plan step is told to ask another role by passing `to` to `ask_user`, but the tool here has no `to` and does not send one. The question goes to the person, or is refused when the role may not ask the user.
- Mismatch with `notes-graph: runners/runner-protocol`: the server's 404 to an upload means the job is not in the workspace. It is reported as "This NotesGraph server does not take artifacts yet".
- The tests in `tests/test_agent_profile_automations.py` use artifact keys with slashes and a limit of 20 files. The server's keys have none (`agent-<start of the job id>-<random>-<name>`) and its limit is 40; the spec's examples follow the server.

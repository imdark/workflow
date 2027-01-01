# remote-terminal: sources

## Code

- `workflow/deploy/terminal_serve.py`: the device side: the connection and its events (`serve`), a harness's command (`harness_argv`), wf's own Claude (`claude_launch`, `NotesGraphMcp`), sessions in a pseudo-terminal, output, exits, the backlog and places (`Device`), and the limits (`CHUNK`, `BACKLOG_LIMIT`, `DRAIN_IDLE_SECONDS`, `DRAIN_MAX_SECONDS`, `UPDATE_POLL_SECONDS`, `PLACE_POLL_SECONDS`, `SESSION_ID`, `MODEL`).
- `workflow/deploy/terminal_handover.py`: becoming the new code with the sessions still running (`ready`, `restart`, `taken`, `FORMAT`); what is handed over is made and taken back in `terminal_serve.py` (`Device.hand_over`, `Device.take_back`, `QUIET_SECONDS`).
- `workflow/cli_terminal.py`: `wf terminal serve`, `install`, `uninstall` and `status`, and what `serve` prints.
- `workflow/deploy/agent_terminal.py`: the lock (`Held`, `LOCK`), whether the runner serves terminals (`wanted`, `for_runner`), and how it gives way (`Terminals`, `service_installed`).
- `workflow/cli_agent.py`: where `wf agent serve` starts its terminals and waits for them on an update (`agent_serve`), and how the workspace, target and token are found (`_client_and_device`).
- `workflow/deploy/supervisor.py`: the `wf-terminal` program (`TERMINAL_PROGRAM`, `terminal_command`, `install_program`, `uninstall`, `status`).
- `workflow/ai_providers/claude.py`: dropping a resume that has no transcript (`without_lost_resume`).
- `workflow/session.py`: the project's Claude account and capture proxy for a launch (`apply_claude_env`).
- `workflow/projects.py`: the project whose repository holds a folder (`project_for_path`).
- `workflow/deploy/updates.py`: how an update of wf is seen (`UpdateWatch`).
- `workflow/ai_sessions.py`: the session variables and the request header (`SESSION_ENV`, `ID_ENV`, `tag_requests`).
- `workflow/ai_state.py`: the state hooks, and reading and clearing a session's place (`hook_settings`, `read_place`, `clear_state`).

## Tests

- `tests/test_terminal_serve.py`: commands, the shell switch, sessions, folders, wf's own Claude, the environment, a fake gateway, updates, an update that keeps the sessions, the service, session ids, a dropped connection, places.
- `tests/test_agent_terminal.py`: the lock, the runner's terminals, giving way, a failure to serve.
- `tests/test_terminal_direct.py`: output offsets (`test_output_is_numbered_where_it_starts`).

## Related specs

- `terminals/direct-terminal-channel`: the Unix socket and WebRTC lines to a session, the `terminal:signal` and `ai:signal` events, and the `terminal.direct` and `terminal.ice_servers` settings.
- `notes-graph: runners/remote-terminal`: the gateway that serves the `terminal:*` events, who may open a session, and the sessions themselves.
- `gale: terminals/remote-sessions`: an editor that opens and shows these sessions, and names `wf terminal serve` in its messages.
- `runner/cloud-runner-contract`: the cloud runner's use of the same server function.
- `runner/agent-service`: supervisord, the login item, and how an update of wf is seen.
- `runner/agent-job-runner`: `wf agent serve` and its jobs.
- `sessions/ai-session-sharing`: the session state hooks and state file, and `wf ai` sessions that list themselves.
- `sessions/claude-accounts`: which Claude account a project uses.
- `sessions/side-session`: the fork of a conversation asked for with `fork.<id>`.
- `memory/conversation-capture`: the capture proxy and the `x-wf-session` header.
- `notes/notes-cli`: `wf notes`, which reads the `NOTESGRAPH_*` variables.
- `setup/install-and-config`: `~/.wf/config.yaml` and the `terminal.*` and `agent.terminal` keys.
- `branches/task-start`: the Terminal tabs opened for a task's repositories (`workflow/terminal.py`), which are not remote terminals and are not specified here.

## Requirements with no test

- The device connects out and announces itself: the header, the gateway's address, the 15 second wait, and `--device`.
- The connection is retried and restored.
- The command refuses to start without a workspace, a target or a token.
- Attaching settles what the gateway and the device each know: the order, and reporting a `live` session that is gone.
- A session is a harness in a pseudo-terminal: the default size, and a second `terminal:spawn` for a running id.
- A session's model goes to wf's own command only: the 64 character limit, `codex` and `gemini`, and a shell.
- A session can resume or fork a conversation: `gemini`, a resume added to a command from `terminal.harnesses`, and a shell.
- A plain shell is served only where the device allows it: a session with no harness, and `/bin/sh` when `SHELL` is not set.
- A harness whose program cannot be run ends with code 127.
- A harness starts in the folder the session names: `--cwd`.
- wf's own Claude gets the project's account and NotesGraph's tools: the capture proxy.
- A conversation with no transcript is started afresh: a fork, and a `resume` that is not a full id.
- The NotesGraph token reaches only a shell and wf's own Claude.
- Every harness gets the session's environment: `TERM`, `WF_TERMINAL_SESSION`, the header line, and `WF_AI_SESSION_ID` in a shell.
- Output is sent as it is printed, numbered by where it starts: the 32 KiB read, a character cut in two, and bytes that are not UTF-8.
- Keystrokes, resizes and kills are applied to the named session: `terminal:resize` after the start, and a session not running here.
- The end of a session is reported with how it ended: the kill after 5 seconds and the negative signal number.
- A dropped connection does not stop a harness or lose its exit: the 512 × 1024 character limit.
- The gateway is told where each session works: the 2 second interval, `conversationCwd`, and saying places again after an attach.
- An update of wf keeps the sessions running: the 2 hour limit on waiting for a pause in typing.
- Nothing a session prints during an update is lost: who can read what is handed over.
- An update of wf waits for sessions, within limits: the 10 second check and the default limits of 15 minutes and 2 hours.
- Sessions asked for while waiting to restart still start: ignoring `terminal:spawn` once the process has decided to exit.
- Stopping ends the sessions.
- One process serves a machine's terminals: `wf terminal serve` waiting, its message, and exiting for an update while it waits.
- The agent runner serves terminals too: `--once`, and `terminal.cwd`.
- The runner waits for its sessions before it restarts for an update.
- wf terminal serve says what it serves.
- wf terminal install runs the server as a service: `--cwd`, the log file, and refusing when unconfigured.
- wf terminal uninstall removes only the terminal service: what happens when no program is left.
- wf terminal status says whether the service is installed and running.

## Open questions

- The server function's own description says it "starts no session while it waits" for a restart. The code starts them and warns in the session, and a test holds it to that. The description is out of date.
- While it waits for the lock, `wf terminal serve` prints that the agent runner "hands them over once its sessions end". The runner gives way only when a `wf-terminal` service is installed, so a `wf terminal serve` run by hand waits for as long as the runner serves. Whether it should give way to a hand-run server too is undecided.
- `terminal.cwd` is read by the agent runner only. `wf terminal serve` takes its folder from `--cwd` and ignores the setting, and its own list of settings leaves `terminal.cwd` out. Whether both should read it is undecided.
- The header comment of the device code names `docs/reference/remote-terminal.md` in the NotesGraph repository as the protocol. This spec was written from the device's code alone.
- When the gateway answers `terminal:device:attach` with an `error`, the device raises inside its connect handler with the error's message and nothing in wf catches it: what waited is not sent and no pending session is started on that connection. Whether it should disconnect, retry or exit is undecided.
- A `terminal.harnesses` entry under a name other than `claude`, `codex` or `gemini` starts, but a session of it that names `resume` fails with "[wf] cannot start: '<name>'", because there are no resume arguments for that name. Whether such a harness should ignore `resume` or refuse it in words is undecided.
- Mismatch with `notes-graph: runners/remote-terminal`: the gateway keeps sessions in memory and forgets them when it restarts. The device then still runs their harnesses and sends their output, which the gateway refuses with "No such terminal session"; the device reads no answer to those events, and the attach answer names only sessions the gateway knows, so the harnesses run on unseen until they exit or the serving process stops.
- Mismatch with `notes-graph: runners/remote-terminal`: a `live` session the device no longer has is reported with `code` null, for "no code known". The gateway stores and sends that as exit code 0.
- Mismatch with `gale: terminals/remote-sessions`: the editor's messages about a machine that serves no terminals name `wf serve`, a command wf does not have; terminals are served by `wf terminal serve` or `wf agent serve`.
- A session id may hold `.`, but a session's state file is named only for ids of letters, digits, `-` and `_`. A session with a dot in its id has no state file, so wf's own Claude there is placed by its process's folder and no conversation is told. Whether the two id rules should match is undecided.

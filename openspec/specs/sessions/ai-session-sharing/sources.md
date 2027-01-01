# ai-session-sharing: sources

## Code

- `workflow/ai_sessions.py`: the report to NotesGraph (`start_report`, `SessionReport`), its timings (`HEARTBEAT_SECONDS`, `STATE_POLL_SECONDS`, `REPORT_TIMEOUT_SECONDS`), the window title (`transcript_title`, `clean_title`, `TITLE_TAIL_BYTES`, `MAX_TITLE`), the machine's key (`local_device_key`) and the variables (`ID_ENV`, `SESSION_ENV`).
- `workflow/ai_state.py`: the state hook (`main`, `state_of`, `place_of`), the state file (`state_path`, `write_state`, `write_place`, `read_state`, `read_place`, `clear_state`), the messages (`last_said`, `question_of`, `MAX_MESSAGE`) and the hook settings (`hook_settings`).
- `workflow/ai_attach.py`: the sharing program (`main`, `run`), the socket (`listen`, `socket_path`, `SOCKET_DIR`), the viewers and the size rule (`Shared`, `Viewer`), and its limits (`MAX_VIEWERS`, `MAX_FRAME`, `SEND_SECONDS`, `DEFAULT_SIZE`).
- `workflow/agent_watch.py`: what a watcher bound to one session may be answered (`Watch.scope`, `_allowed`, `_answer`).
- `workflow/ai_providers/claude.py`: when a session gets the state hooks and the socket (`state_hooks_file`, `attach_socket_for`), and the command line that shares the terminal (`claude_command`).
- `workflow/cli.py`: where `wf ai` starts and stops the report (`ai`).
- `workflow/deploy/terminal_direct.py`: the frame, the kept output and its limit, how offsets count and the input limit that the socket reuses (`frame`, `Ring`, `RING_LIMIT`, `units`, `MAX_INPUT`).
- `workflow/deploy/session_direct.py`: binds a watch channel to one session (`_watch_of`).
- `workflow/deploy/jobs.py`: the client the report is sent with, and its token (`JobClient`, `load_token`).

## Tests

- `tests/test_ai_sessions.py`: the title, what a report holds, the end report, a failed report, the reporting thread, when nothing is reported.
- `tests/test_ai_state.py`: events and states, the state file, the hook settings, the place and the conversation, a change reported at once, a conversation with no transcript yet.
- `tests/test_ai_attach.py`: catching up and typing, keys sent too early, the size rule, the socket's mode and removal, the exit status, the command line, a real terminal.
- `tests/test_agent_watch.py`: a watcher bound to one session (`test_a_session_is_answered_about_its_own_conversations_only`).

## Related specs

- `sessions/ai-session-launch`: `wf ai`, the session's folder, the order of the arguments wf adds, and the `x-wf-session` line that names the session in each model request.
- `terminals/direct-terminal-channel`: the framed socket protocol reused here, the data channels that reach a session's socket from another machine, and the `watch` channel that binds a watcher to one session.
- `memory/conversation-capture`: the watch requests and their answers (`sessions`, `transcript`, `changes`, `file`, `log`, `peek`, `pasted`, `fetch`), `/_wf/watch`, and the file that pairs a wf session with its conversations.
- `terminals/remote-terminal`: terminal sessions NotesGraph starts, which set `WF_TERMINAL_SESSION`, use the same state hooks and state file, and report their own place.
- `runner/device-registry`: the registry the machine's key is read from.
- `setup/install-and-config`: `deploy.notesgraph.*` and the `ai.*` keys in `~/.wf/config.yaml`.
- `safety/run-hardening`: the flag wf's Python gets when it runs the hook and the sharing program.
- `notes-graph: runners/remote-terminal`: the Sessions list the reported sessions show in, and the gateway that relays a viewer to a session.
- `notes-graph: runners/device-registry`: the `/api/registry/...` routes, of which `ai-sessions` is one.
- `gale: terminals/remote-sessions`: the editor's side of the socket, including the `z` message.
- `gale: terminals/agent-watch-board`: the editor's use of the watch requests.

## Requirements with no test

- A wf ai session is reported to NotesGraph while it runs: the bearer token, `deploy.notesgraph.url`, the 30 second interval, and leaving out print-mode runs and claude verbs.
- Nothing is reported without a workspace, a token, or when turned off: a missing token.
- A report names the session, its machine and its task, and never the conversation: `startedAt`, and `WF_AI_SESSION_ID` being set.
- The machine is named by its key in the device registry.
- Reporting never gets in the session's way: the 5 second limit, and an error while reading the title, state or place.
- The end of a session is said once, and its state file removed: removing the state file.
- A reported Claude session runs wf's state hook: writing `wf-state-hooks.json`, the 10 second limit, a caller's own `--settings`, and `ai.report_state: false`.
- Hook events are turned into three states: `elicitation_dialog`.
- A state says what the agent asked or said last: the fallback messages and the cut at 300 characters.
- The state is kept in one file per session: the `.part` file.
- Every event also says where the agent works and in which conversation: the 1,024 character limit.
- A report carries the state and the place, and a change is reported at once: the retry of a failed report, and the one second interval.
- A reported session at a terminal shares its terminal through a socket: the conditions (`ai.attach`, a terminal on standard input, `WF_TERMINAL_SESSION`); only the two command lines are tested.
- The sharing program stands in for script: the message for a missing command, and status 127 for a command that cannot be started.
- The socket is the owner's alone and lasts as long as the session: the folder's mode, replacing a file at the path, and running without a socket.
- A viewer catches up, then gets output and may type: the 48 × 1,024 character limit, and a frame that is too long or not UTF-8.
- A session keeps its most recent output for viewers that come later: the 256 × 1,024 unit limit, and an offset that is not a whole number.
- A session has at most 8 viewers and drops one that does not read.
- A viewer can say how big its screen is: sizes out of range, and a size said before the viewer has caught up.
- The harness is told the size of the screen used last: wf's own terminal being typed in or resized after a viewer was used.
- The screen is drawn again for a viewer that has just caught up.
- A viewer that came in through one session is answered about that session only: `peek`, `pasted` and `fetch` for another `wf`.

## Open questions

- `terminals/direct-terminal-channel` names this capability for "the watch requests and their answers", but they are written in `memory/conversation-capture`, which serves them at `/_wf/watch`. Only the binding to one session is specified here. The two references should be made to agree.
- The route `ai-sessions` and what NotesGraph does with a report (how long a silent session stays listed, who may see it) are the server's. This spec was written from the sender's code alone: which NotesGraph capability specifies the route was not looked up, and the module's note that a silent session "leaves the list a couple of minutes later" is not checked here.
- A print-mode run started inside a `wf ai` session inherits `WF_AI_SESSION_ID`. It is not reported, but it still gets the state hooks, so its events are written to the outer session's state file. Whether a nested run should drop the id is undecided.
- Unlike the terminal service's socket, a session's socket does not require the greeting `a<id>` first and never answers `x`: a ninth viewer is closed without a word. Whether the two should behave alike is undecided.
- The session's state file also holds the place. It is deleted when the session ends, so nothing on disk says afterwards which conversation a finished `wf ai` session was in. Should the place be kept for a session that ended?
- A window title that is empty once cleaned (a spinner alone) does not replace the title before it, so the list can show a title the harness has since taken away. Is that wanted?

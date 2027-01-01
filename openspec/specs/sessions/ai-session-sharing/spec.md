# ai-session-sharing Specification

## Purpose
Lets a session someone started in their own terminal with `wf ai` be seen from elsewhere. wf reports the session to NotesGraph while it runs, so it shows in the Sessions list beside the runs NotesGraph started. Claude Code hooks say what the agent is doing (working, waiting on the person, done) and where it works. The session's terminal is shared through a socket of its own, where a viewer on the machine gets the same output and may type. A viewer that came in through one session is answered only about that session. Nothing of the conversation is sent in a report.

## Requirements

### Requirement: A wf ai session is reported to NotesGraph while it runs

`wf ai` SHALL report its session with `POST /api/registry/workspaces/<workspace>/ai-sessions` to the server at `deploy.notesgraph.url`, sent with the NotesGraph token as a bearer token: once when the session starts, then at least every 30 seconds while it runs. It SHALL NOT report a print-mode run (`-p`, `--print`, `--print=...`) or a claude verb.

#### Scenario: reports keep coming until the session ends

- **WHEN** a session is reported every 0.01 seconds and then stopped
- **THEN** at least two reports are sent while it runs and the last one is the end report

### Requirement: Nothing is reported without a workspace, a token, or when turned off

No report SHALL be sent, and the session SHALL run as usual, when `deploy.notesgraph.workspace` is not set, when there is no NotesGraph token, when `ai.report_sessions` is false, or when `WF_TERMINAL_SESSION` is set (a terminal session NotesGraph started is listed already).

#### Scenario: no workspace, or switched off

- **WHEN** the config has no `deploy.notesgraph.workspace`, or has one with `ai.report_sessions: false`
- **THEN** no report is started

#### Scenario: inside a terminal session from NotesGraph

- **WHEN** a workspace is configured and `WF_TERMINAL_SESSION` is `some-session`
- **THEN** no report is started

### Requirement: A report names the session, its machine and its task, and never the conversation

A report SHALL hold `id` (32 hex characters, new for each session), `harness` (the provider's name), `cwd`, `startedAt` in milliseconds and `deviceKey`, and when known `task`, `taskTitle` and `title`. It SHALL hold nothing of the conversation. wf SHALL put the id in `WF_AI_SESSION_ID`, which the harness and its hooks inherit.

#### Scenario: a session on a task

- **WHEN** a report is started for harness `claude` in `/r` on task `P-1`, titled "Fix it", in workspace `ws`
- **THEN** the session holds `harness: claude`, `cwd: /r`, `task: P-1`, `taskTitle: Fix it` and an `id` of 32 characters

#### Scenario: a title appears later

- **WHEN** the session has no window title at its first report and "Fix the flaky test" at its second
- **THEN** the first report has `id`, `harness`, `cwd` and `deviceKey`, and the second has `title: Fix the flaky test` as well

### Requirement: The machine is named by its key in the device registry

`deviceKey` SHALL be the id of the machine registered for this host in wf's device registry, a machine that is an agent target before any other, else a key made from the host's name. It SHALL be looked up when the first report is sent, not before the session starts.

#### Scenario: a host the registry does not know

- **WHEN** no registered machine is this host
- **THEN** `deviceKey` is a key made from the host's name

### Requirement: The session's title is the window title its harness set last

`title` SHALL be the last window title (an OSC 0 or OSC 2 sequence ended by BEL or ESC `\`) in the last 256 KiB of the session's terminal transcript that is not empty once cleaned. Cleaning: control characters become spaces, leading punctuation, symbols and underscores are removed, runs of white space become one space, and the title is cut to 80 characters. With no such title there, a report SHALL carry none.

#### Scenario: two titles and one cut off

- **WHEN** the transcript sets the title "✳ Claude Code", then "◐ Fix the flaky test", then starts a title that never ends
- **THEN** the title is "Fix the flaky test"

#### Scenario: a transcript with no title

- **WHEN** the transcript file is missing, or holds "no titles here"
- **THEN** there is no title

#### Scenario: cleaning

- **WHEN** the raw title is "✳  REA agent", a tab and "setup ", or a spinner alone, or 200 letters
- **THEN** the title is "REA agent setup", or none, or 80 letters long

### Requirement: Reporting never gets in the session's way

Reports SHALL be sent from a background thread, each with a 5 second limit. A report that fails SHALL be dropped without a message. An error while reading the title, state or place SHALL be treated as there being none.

#### Scenario: NotesGraph cannot be reached

- **WHEN** a report is sent and the server cannot be reached
- **THEN** the report is dropped and the session goes on

### Requirement: The end of a session is said once, and its state file removed

When `wf ai` ends, it SHALL delete the session's state file and send `{"id": <id>, "ended": true}` to the same route. When no report of the session ever got through, it SHALL send nothing.

#### Scenario: a session that was listed

- **WHEN** a session that was reported twice ends
- **THEN** a third request holds only `id` and `ended: true`

#### Scenario: a session that was never listed

- **WHEN** every report of a session failed and it ends
- **THEN** no end report is sent

### Requirement: A reported Claude session runs wf's state hook

For a Claude session that has a wf session id, wf SHALL write `wf-state-hooks.json` in the session's folder and pass it with `--settings`. It SHALL run wf's own Python on the `workflow.ai_state` module, with a 10 second limit, on `UserPromptSubmit`, `PreToolUse` of `AskUserQuestion`, `PostToolUse` of every tool, `Notification`, `Stop` and `SessionStart`. The file SHALL NOT be added when the caller passes `--settings`, or when `ai.report_state` is false.

#### Scenario: the hooks in the settings

- **WHEN** the settings are made for the Python at `/py`
- **THEN** they hold exactly those six events, the `PreToolUse` matcher is `AskUserQuestion`, and each command starts with `/py` and ends with `-m workflow.ai_state`

### Requirement: Hook events are turned into three states

The hook SHALL set the state `working` on `UserPromptSubmit` and `PostToolUse`; `needs-input` on `PreToolUse` of `AskUserQuestion` and on a `Notification` whose type is `permission_prompt` or `elicitation_dialog`, or that has no type and mentions "permission"; and `done` on `Stop`. Any other event SHALL leave the state as it was.

#### Scenario: moments that change the state

- **WHEN** the events are a prompt sent, a `Bash` call finished, an `AskUserQuestion` call, a permission prompt, and a stop
- **THEN** the states are `working`, `working`, `needs-input`, `needs-input` and `done`

#### Scenario: moments that change nothing

- **WHEN** the event is `PreToolUse` of `Bash`, a `Notification` of type `idle_prompt`, or `SubagentStop`
- **THEN** the state is not changed

### Requirement: A state says what the agent asked or said last

A `needs-input` state SHALL carry the questions asked, joined by " / " (else "It asks you a question"), or the notification's message (else "It asks for permission"). A `done` state SHALL carry the agent's last text message, read from the last 256 KiB of the Claude transcript the event names, or nothing when it cannot be read. A message SHALL be one line of at most 300 characters, ending in `…` when cut.

#### Scenario: two questions

- **WHEN** `AskUserQuestion` asks "Which one?" and "And then?"
- **THEN** the message is "Which one? / And then?"

#### Scenario: the last thing said

- **WHEN** the transcript holds an assistant text "first", a user message, an assistant tool call, and last an assistant text with two spaces in a row
- **THEN** the `done` message is the last text with the two spaces made one

#### Scenario: a transcript that is not there

- **WHEN** `Stop` names a transcript file that does not exist
- **THEN** the state is `done` with an empty message

### Requirement: The state is kept in one file per session

The state SHALL be kept in `~/.wf/ai-sessions/<id>.state` for the id in `WF_AI_SESSION_ID`: a JSON object with `state`, `message` and `at` (milliseconds). The file SHALL be replaced whole, written first as `<id>.state.part`. With no id, or an id with characters other than letters, digits, `-` and `_`, nothing SHALL be written.

#### Scenario: a permission prompt, then a tool call

- **WHEN** the hook gets a permission prompt saying "may I?" and then a `PostToolUse` for session `abc123`
- **THEN** the state read is `needs-input` with "may I?", then `working`

#### Scenario: no session, or an id that is no file name

- **WHEN** the hook runs with an empty id or the id `../x`
- **THEN** no file is written

### Requirement: The hook never fails and prints nothing

The hook SHALL exit 0 and print nothing whatever it is given, including input that is not JSON.

#### Scenario: nonsense on standard input

- **WHEN** the hook's input is the word `nonsense`
- **THEN** it exits 0 and the folder holds no new file

### Requirement: Every event also says where the agent works and in which conversation

Each event SHALL record `cwd`, `conversation` (the event's `session_id`) and `transcript` (its `transcript_path`) in the state file, each only when it is a string of at most 1,024 characters, and SHALL keep the values an event does not give. An event that changes no state SHALL still record them. When the conversation changes, `conversation_cwd` SHALL be set to the folder of that event.

#### Scenario: the agent goes into a worktree

- **WHEN** a session starts in `/code/app` with conversation `conv-1`, and a later `PreToolUse` of `Bash` says `cwd` `/code/app-wt`
- **THEN** the place is `cwd` `/code/app-wt`, conversation `conv-1`, begun in `/code/app`, and the state is unchanged

#### Scenario: a new conversation

- **WHEN** `SessionStart` then names conversation `conv-2` in `/code/app-wt`
- **THEN** the folder the conversation began in is `/code/app-wt`

### Requirement: A report carries the state and the place, and a change is reported at once

Once the session has a state, a report SHALL carry `state`, `stateMessage` and `stateAt`. It SHALL carry `cwd`, `conversation` and `conversationCwd` from the state file, that `cwd` replacing the folder the session started in. wf SHALL look at the state file every second and report a change at once; a change whose report failed SHALL be tried again at the next look. An unchanged state SHALL NOT be sent again before the 30 second report.

#### Scenario: the agent asks for permission

- **WHEN** a reported session's state becomes `needs-input` with "may I?" at time 5
- **THEN** a report with `state: needs-input`, `stateMessage: may I?` and `stateAt: 5` follows at once, and no further report follows within a tenth of a second

#### Scenario: the agent changes folder

- **WHEN** the place becomes `cwd` `/code/app-wt` with conversation `conv-1`
- **THEN** the next report has `cwd: /code/app-wt` and `conversation: conv-1`

### Requirement: A conversation is told only once Claude has a transcript of it

A report SHALL leave out `conversation` and `conversationCwd` while the transcript file recorded for the conversation does not exist, because Claude cannot resume a conversation nobody wrote in.

#### Scenario: before and after the first message

- **WHEN** `SessionStart` names conversation `conv-1` and a transcript path that does not exist yet, and the file is then written
- **THEN** the place is `cwd` alone at first, and holds `conversation: conv-1` and `conversationCwd` afterwards

### Requirement: A reported session at a terminal shares its terminal through a socket

When the session has a wf session id, its standard input is a terminal, `ai.attach` is not false and `WF_TERMINAL_SESSION` is not set, wf SHALL run the harness through its own Python and the `workflow.ai_attach` module, with `--transcript <file> --socket ~/.wf/ai-sessions/<id>.sock -- bash -c <claude command>`. Otherwise it SHALL run it the same way without `--socket`.

#### Scenario: with and without a socket

- **WHEN** the command line is built for the argument `-r`, first for transcript `/t/x.txt` with no socket, then for transcript `/t/x y.txt` with the socket of session `abc123`
- **THEN** the first runs `-m workflow.ai_attach --transcript /t/x.txt -- bash -c` with no `--socket`, and the second runs `-m workflow.ai_attach` with `--transcript '/t/x y.txt'`, `--socket <that socket>` and ends `-- bash -c 'claude -r'`

### Requirement: The sharing program stands in for script

`workflow.ai_attach` SHALL run its command on a pseudo-terminal joined to its own terminal: keys typed go to the command, its output is shown and appended to the transcript file, the terminal is put in raw mode and restored at the end, and the exit status is the command's (127 for a command that cannot be started). With no command it SHALL fail with "a command to run is needed".

#### Scenario: a real terminal

- **WHEN** it runs a command in a terminal of 111 columns and 33 rows, and "typed" and Enter are typed
- **THEN** the command sees a 33 by 111 screen and reads "typed", the program exits 0, and the terminal is not left in raw mode

#### Scenario: the terminal is resized with no socket

- **WHEN** a session without a socket runs in a terminal of 161 columns and 43 rows, which then becomes 112 by 41
- **THEN** the harness is told 41 rows and 112 columns

#### Scenario: the exit status

- **WHEN** the command exits 7
- **THEN** the program exits 7

### Requirement: The socket is the owner's alone and lasts as long as the session

The socket SHALL be a Unix socket with mode 600, in a folder made with mode 700 when missing, replacing a file already at its path. It SHALL be removed when the command ends. When the socket cannot be made, the session SHALL run without one.

#### Scenario: mode and removal

- **WHEN** a session is running, and then its command ends
- **THEN** the socket gives no access to group or others, and is gone afterwards

### Requirement: A viewer catches up, then gets output and may type

On the socket a viewer SHALL send `s<since>` and get the kept output from that offset as `o<offset>`, a line feed and the text, then `r`, then new output as it is printed. `i<keys>` SHALL be typed into the session only after the viewer's `r` and only when at most 48 × 1,024 characters. Messages are frames of a 4-byte big-endian length and UTF-8 text; a frame over 1 MiB or not UTF-8 SHALL drop the viewer. The greeting `a<id>` SHALL be accepted and ignored.

#### Scenario: catching up, typing, a second and a late viewer

- **WHEN** a session has printed "first line", a viewer sends `asession` and `s0`, then `ihello` and a line feed, and a later viewer sends `s5`
- **THEN** the first gets "first line", then `r`, then "got hello", which the transcript holds too; the later one's first message starts `o0`

#### Scenario: keys sent too early

- **WHEN** a viewer sends `itoo-early` before `s0` and `iin-time` after its `r`
- **THEN** the session reads "in-time" and never "too-early"

### Requirement: A session keeps its most recent output for viewers that come later

A session SHALL keep its output in the pieces it was printed in, up to 256 × 1,024 UTF-16 units; older pieces SHALL be let go first, and the newest piece is always kept. Offsets count UTF-16 units from the session's start. A viewer's `s<since>` SHALL be answered with every kept piece that holds anything at or after `<since>`, so the first piece sent may start before it. An `s` whose offset is not a whole number SHALL be ignored.

#### Scenario: a viewer that has the first five units

- **WHEN** a session has printed "first line" and a viewer sends `s5`
- **THEN** the first message it gets starts `o0`

### Requirement: A session has at most 8 viewers and drops one that does not read

A session SHALL have at most 8 viewers at once; a further connection SHALL be closed at once, with no message. A viewer that does not take output within 2 seconds SHALL be dropped.

#### Scenario: a ninth viewer

- **WHEN** 8 viewers are connected and another connects
- **THEN** its connection is closed

### Requirement: A viewer can say how big its screen is

A viewer MAY send `z<cols> <rows>` with 2 to 1,000 columns and 1 to 1,000 rows. Any other `z` message SHALL be ignored. A `z` sent before the viewer has caught up SHALL be kept, and its size SHALL be used only once the viewer has caught up.

#### Scenario: a viewer says its size

- **WHEN** a caught-up viewer of a session nobody else looks at sends `z100 30`
- **THEN** the harness is told 30 rows and 100 columns

### Requirement: The harness is told the size of the screen used last

The harness SHALL be told the size of the screen used last: wf's own terminal when it was typed in or resized, else the viewer that last typed (having said a size) or last said its size. Until a screen has been used, and after the viewer used last leaves, it SHALL be told the fewest columns and the fewest rows among wf's terminal and the caught-up viewers that said a size, or 80 by 24 when there are none.

#### Scenario: two viewers take turns

- **WHEN** a session with no terminal of its own gets a viewer that catches up and sends `z100 30`, a second viewer catches up and sends `z60 40`, the first sends the key `x`, then `z90 50`, and then leaves
- **THEN** the harness is told 80 by 24 at the start, then 100 by 30, 60 by 40, 100 by 30, 90 by 50 and 60 by 40

### Requirement: The screen is drawn again for a viewer that has just caught up

When a viewer is first sent `r`, wf SHALL make the harness draw its screen again by telling it the size once more: when the size is unchanged and has more than one row, one row fewer and then the size itself.

#### Scenario: a second viewer of the same size

- **WHEN** a viewer catches up on a session whose size does not change
- **THEN** the harness gets a size change to one row fewer and one back

### Requirement: A viewer that came in through one session is answered about that session only

A watcher bound to one wf session SHALL be answered only about that session. Its `sessions` request lists that session's conversations whatever `wf` it names. A `transcript`, `changes`, `file` or `log` request about another conversation SHALL get the error `not a conversation of this session`, and a `peek`, `pasted` or `fetch` request that names another `wf` SHALL get `not a session that can be asked about here`. A watcher bound to no session MAY ask about any session on the machine.

#### Scenario: two sessions on one machine

- **WHEN** conversation A belongs to session `wf-1` and conversation B to `wf-2`, and a watcher bound to `wf-1` asks for `sessions` and then for B's transcript
- **THEN** it is given A alone, and then `{"ok": false, "error": "not a conversation of this session"}`; a watcher bound to no session is given B's transcript

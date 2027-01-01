# remote-terminal Specification

## Purpose
Lets NotesGraph open a live terminal on a machine: Claude Code, Codex, Gemini CLI or, where the machine's owner allows it, a login shell. The machine connects out to NotesGraph's terminal gateway, starts each harness asked for in a pseudo-terminal, sends what it prints and applies keystrokes and resizes. Nothing listens for the network on the machine, so it works from behind NAT. Either `wf terminal serve` or the agent runner serves a machine's terminals, never both. POSIX only.

## Requirements

### Requirement: The device connects out and announces itself

`wf terminal serve` SHALL connect to the socket.io gateway at `deploy.notesgraph.url` over a websocket with the header `Authorization: Bearer <token>`, and on every connect SHALL call `terminal:device:attach` with `workspaceId` and `deviceKey` (the target's id), waiting up to 15 seconds for the answer. `--device` (`-d`) names the target; the default is this machine's registered agent target.

#### Scenario: a gateway asks for a shell

- **WHEN** the device `dev` attaches and the gateway sends `terminal:spawn` for a shell, then `terminal:stdin` with `echo wire-ok; exit`
- **THEN** the gateway saw `deviceKey` `dev`, receives output holding `wire-ok`, and an exit with code 0

### Requirement: The connection is retried and restored

The device SHALL keep trying when its first connection to the gateway fails, instead of exiting, and SHALL reconnect after a drop, waiting 2 to 30 seconds between tries.

#### Scenario: NotesGraph is not up yet

- **WHEN** `wf terminal serve` starts while the gateway cannot be reached
- **THEN** it keeps trying, and attaches once the gateway answers

### Requirement: The command refuses to start without a workspace, a target or a token

`wf terminal serve` SHALL exit 1 with a message when no NotesGraph workspace is configured (`deploy.notesgraph.workspace`), when `--device` names no registered target, when without `--device` this machine is not a registered agent target or is several of them, or when there is no NotesGraph token ("No NotesGraph token; run 'wf deploy notes-login <token>'").

#### Scenario: no token

- **WHEN** `wf terminal serve` runs with a workspace and a target configured but no token
- **THEN** it prints the token message and exits 1

#### Scenario: no workspace or no target

- **WHEN** no workspace is configured, or `--device nope` names no target, or this machine is no agent target, or it is two of them
- **THEN** it prints "No NotesGraph workspace configured.", "No target 'nope' registered", "This machine is not registered as an agent target." or "Several local agent targets: <ids>. Name one with --device.", and exits 1

### Requirement: Attaching settles what the gateway and the device each know

After the gateway answers `terminal:device:attach`, the device SHALL first send what waited while it was disconnected, then SHALL report each session in the answer's `data.live` list that it neither runs nor still holds messages for as `terminal:device:exit` with `code` null, then SHALL start each session in the answer's `data.pending` list.

#### Scenario: a session waiting when the device connects

- **WHEN** the answer is `{data: {pending: [{id: "s", harness: "claude"}], live: []}}`
- **THEN** the device starts `s` without a `terminal:spawn`

### Requirement: A session is a harness in a pseudo-terminal

On `terminal:spawn` the device SHALL start the harness named by the session's `harness` in a new pseudo-terminal sized to the session's `cols` and `rows` (80 by 24 when not given), and SHALL send `terminal:device:started` with `workspaceId` and `sessionId` (the session's `id`). The harness SHALL run until it exits, is killed with `terminal:kill`, or the serving process stops; no viewer needs to be watching. A `terminal:spawn` for an id that already runs SHALL be ignored.

#### Scenario: size and first event

- **WHEN** a session is started with `cols` 100 and `rows` 30 and its command prints the terminal's size
- **THEN** the first event is `terminal:device:started` and the output holds `30 100`

### Requirement: A session id that could name a path is ignored

The device SHALL ignore a session whose `id` is not 1 to 128 characters of letters, digits, `.`, `_` and `-`, or is made of dots only. It SHALL send no event for it and SHALL create or remove no folder.

#### Scenario: ids that are paths

- **WHEN** a session is asked for with the id `..`, `.`, `...`, `/tmp/x`, `a/../..`, an empty id or none
- **THEN** no event is sent and files beside the sessions folder are untouched

### Requirement: Each harness has a default command the device's owner can replace

The device SHALL run `claude`, `codex` or `gemini` for the harnesses of those names. A command under `terminal.harnesses.<name>` in the device's `~/.wf/config.yaml` SHALL replace it and SHALL be run as written, split as a shell would split it. A harness with neither SHALL be refused as "unknown harness".

#### Scenario: defaults, an override and an unknown harness

- **WHEN** the harness is `claude` with no override, then `claude` with the override `wf ai --x`, then `vim`
- **THEN** the commands are `claude` and `wf ai --x`, and `vim` is refused

### Requirement: A session's model goes to wf's own command only

When a session names a `model`, the device SHALL add `--model <model>` to its own command for `claude`, `codex` or `gemini`, before any resume arguments. A model that is not 1 to 64 characters of letters, digits, `.`, `_`, `-`, `[` and `]` SHALL be refused as "not a model name". A command from `terminal.harnesses` and a shell SHALL NOT get the model, and SHALL NOT have it checked.

#### Scenario: a model, an override and a bad model

- **WHEN** the harness is `claude` with the model `haiku` and the conversation `abc` to resume, then `claude` with the model `haiku`, no conversation and the override `wf ai --x`, then `claude` with the model `haiku; rm -rf /`
- **THEN** the commands are `claude --model haiku --resume abc` and `wf ai --x`, and the third is refused

### Requirement: A session can resume or fork a conversation

When a session names `resume`, the device SHALL add `--resume <id>` for `claude` and `gemini` and `resume <id>` for `codex`, to its own command and to one from `terminal.harnesses` alike. A `resume` that starts with `fork.` SHALL start a new conversation from that one: `--resume <id> --fork-session` for `claude`. Any other harness SHALL refuse a fork with "<harness> can't fork a conversation". A shell SHALL ignore `resume`.

#### Scenario: resume and fork

- **WHEN** `resume` is `abc` for `claude` and for `codex`, then `fork.abc` for `claude` and for `codex`
- **THEN** the commands are `claude --resume abc`, `codex resume abc` and `claude --resume abc --fork-session`, and the `codex` fork is refused

### Requirement: A plain shell is served only where the device allows it

The device SHALL refuse the harness `shell`, which is also what a session with no harness asks for, unless `terminal.allow_shell` is `true` in its `~/.wf/config.yaml`. The refusal SHALL read "this device doesn't serve a plain shell (set terminal.allow_shell: true in its ~/.wf/config.yaml)". When allowed, the shell SHALL be `$SHELL -l`, or `/bin/sh -l` when `SHELL` is not set.

#### Scenario: shell off and on

- **WHEN** `SHELL` is `/bin/zsh` and a shell is asked for with `terminal.allow_shell` unset, then set
- **THEN** the first is refused with a message naming `allow_shell`, and the second runs `/bin/zsh -l`

### Requirement: A session that cannot start ends with the reason

When a harness or its folder is refused, or the pseudo-terminal cannot be made, the device SHALL send `terminal:device:started`, then output reading `[wf] cannot start: <reason>` at `offset` 0, then `terminal:device:exit` with `code` 127, and SHALL remove any folder it made for the session.

#### Scenario: a refused shell

- **WHEN** a shell is asked for on a device that does not allow one
- **THEN** the output names `allow_shell` and the session exits with code 127

#### Scenario: no pseudo-terminal to be had

- **WHEN** wf's own Claude is asked for with a NotesGraph token and the pseudo-terminal cannot be made
- **THEN** the session exits with code 127 and its folder, which held the token, is gone

### Requirement: A harness whose program cannot be run ends with code 127

When the pseudo-terminal was made but the harness's program cannot be run, for instance because it is not installed, the session SHALL print `[wf] cannot start <program>: <error>` and SHALL end with `terminal:device:exit` with `code` 127.

#### Scenario: a harness that is not installed

- **WHEN** `terminal.harnesses.claude` is `no-such-program` and a `claude` session is asked for
- **THEN** the session's output holds `[wf] cannot start no-such-program` and it exits with code 127

### Requirement: A harness starts in the folder the session names

The device SHALL start the harness in the session's `cwd` when it names one, else in the device's own folder: `--cwd` of `wf terminal serve`, or the folder it was started in. A named folder that is not a directory on the machine SHALL refuse the session with "the folder <path> is not on this machine"; the harness SHALL NOT be started elsewhere.

#### Scenario: the device's folder, a named one, and one that is not there

- **WHEN** a session names no folder, then one that exists, then one that does not
- **THEN** the harness starts in the device's folder, then in the named one, and the third session ends with "is not on this machine" and code 127

### Requirement: wf's own Claude gets the project's account and NotesGraph's tools

When the harness is `claude` with no override, the device SHALL start it with the Claude account and capture proxy of the project whose repository holds the session's folder (else the current project), with `--mcp-config <~/.wf/terminal/<session id>/mcp.json>` naming the `notesgraph` MCP server as the runner's user (and `sculta` when configured), and with `--settings` holding wf's session state hooks. The config file SHALL be owner-only and its folder SHALL be removed when the session ends.

#### Scenario: Claude with a NotesGraph connection

- **WHEN** wf's own Claude is started for session `s1`, resuming `abc`
- **THEN** its arguments are `--mcp-config <sessions folder>/s1/mcp.json --settings <sessions folder>/s1/state-hooks.json --resume abc`, the config's mode is 600, it names `<url>/api/workspaces/<workspace>/mcp` with a bearer token, and the `s1` folder is gone once the session ends

#### Scenario: the project of the folder

- **WHEN** wf's own Claude is started in a folder that belongs to the project `work`
- **THEN** it gets that project's `CLAUDE_CONFIG_DIR`

### Requirement: A conversation with no transcript is started afresh

When wf's own Claude is asked to resume or fork a conversation by its full id (a UUID) and the project's Claude account holds no `<id>.jsonl` under its `projects` folder, the device SHALL start Claude without `--resume <id>` and without `--fork-session` instead of refusing. A `resume` that is not a full id SHALL be passed on unchecked.

#### Scenario: a conversation nobody wrote in

- **WHEN** `--resume` names a conversation id with no `<id>.jsonl` under the account's `projects` folder, and then the file is created
- **THEN** the first start has no `--resume` and the second ends `--resume <id>`

### Requirement: An overridden Claude runs as written

A `claude` command from `terminal.harnesses` SHALL get no `--mcp-config`, no `--settings` and no session folder.

#### Scenario: an override with a NotesGraph connection

- **WHEN** `claude` is overridden on a device that has a NotesGraph connection
- **THEN** the command's arguments hold no `mcp-config` and the sessions folder stays empty

### Requirement: The NotesGraph token reaches only a shell and wf's own Claude

The device SHALL set `NOTESGRAPH_URL`, `NOTESGRAPH_WORKSPACE` and `NOTESGRAPH_TOKEN` in the environment of a shell and of wf's own Claude, and SHALL NOT set them for Codex, Gemini or a command from `terminal.harnesses`.

#### Scenario: Codex is started

- **WHEN** a `codex` session starts on a device that has a NotesGraph connection
- **THEN** its environment gets none of the three variables

### Requirement: Every harness gets the session's environment

The device SHALL start every harness with `TERM=xterm-256color`, `WF_TERMINAL_SESSION=<session id>` and a line `x-wf-session: <session id>` in `ANTHROPIC_CUSTOM_HEADERS`, and SHALL remove the serving process's own `CLAUDE_CONFIG_DIR` before applying the session's. A shell and wf's own Claude SHALL also get `WF_AI_SESSION_ID=<session id>`.

#### Scenario: the service's Claude account

- **WHEN** the serving process has `CLAUDE_CONFIG_DIR` set and a session's command prints that variable
- **THEN** it prints it as empty

### Requirement: Output is sent as it is printed, numbered by where it starts

The device SHALL read the harness's output at most 32 KiB at a time and send each piece as `terminal:device:output` with `workspaceId`, `sessionId`, `data` and `offset`, where `offset` counts the UTF-16 code units the session printed before it. A character cut in two by a read SHALL be sent whole with the next piece, and bytes that are not UTF-8 SHALL be left out.

#### Scenario: offsets across an emoji

- **WHEN** a session prints `h`, an emoji and a new line
- **THEN** the first piece has `offset` 0, each piece starts where the one before ended, and the total is the length of `h😀\r\n` in UTF-16 units

### Requirement: Keystrokes, resizes and kills are applied to the named session

The device SHALL write the `data` of `terminal:stdin` to the session's terminal, SHALL set the size from `terminal:resize` (`cols`, `rows`), and on `terminal:kill` SHALL send SIGHUP to the harness's process group. Each names its session by `sessionId`; one that names a session not running here SHALL be ignored.

#### Scenario: typing reaches the harness

- **WHEN** a session's command reads a line and `ping` and a new line are sent as `terminal:stdin`
- **THEN** its output holds `got:ping`

### Requirement: The end of a session is reported with how it ended

When a harness's terminal closes, the device SHALL send `terminal:device:exit` with `workspaceId`, `sessionId` and `code`: the exit status, or the negative of the number of the signal that ended it. A harness still alive 5 seconds after its terminal closed SHALL be killed with SIGKILL. The session's state file and its folder under `~/.wf/terminal` SHALL be removed.

#### Scenario: an exit status

- **WHEN** a session's command exits with status 3
- **THEN** the last event is `terminal:device:exit` with `code` 3

### Requirement: A dropped connection does not stop a harness or lose its exit

While the gateway cannot be reached, the device SHALL keep each harness running and keep its messages per session, in order, and SHALL send them on reconnect. When a session's kept output passes 512 × 1024 characters it SHALL drop the oldest kept output, for as long as the oldest kept message is output. An exit SHALL never be dropped.

#### Scenario: a harness prints and exits while disconnected

- **WHEN** a session prints `during` and exits with status 5 while sends fail, and the connection then returns
- **THEN** the gateway gets the output holding `during` and then `terminal:device:exit` with `code` 5

### Requirement: The gateway is told where each session works

Every 2 seconds the device SHALL look at where each session works and send `terminal:device:place` when that changed, with `workspaceId`, `sessionId`, `cwd` and, when the session's state file names them, `conversation` and `conversationCwd` (`cwd` when the file names none). For wf's own Claude `cwd` SHALL be what its state hooks last wrote, else the folder the harness's process is in; for any other harness, the process's folder. After each attach it SHALL say every session's place again.

#### Scenario: a session that changes folder, then a hooked Claude

- **WHEN** a session started in folder `a` changes to folder `b`, is looked at twice, and then its hooks write the folder `/code/wt` and the conversation `conv-9`
- **THEN** two places are sent: `cwd` `b`, then `cwd` `/code/wt` with `conversation` `conv-9`

### Requirement: An update of wf keeps the sessions running

With `--exit-on-update`, once wf's code has changed, the process SHALL become the new code with its sessions still running, keeping its process id and its lock. It SHALL do so once nobody has typed into a session for 5 seconds, or 2 hours after it saw the update, and only when the new code loads and takes sessions in the form they are handed over in.

#### Scenario: a shell with a variable set

- **WHEN** an update is seen while a shell runs in which a variable was set
- **THEN** the process attaches again under the same process id, the shell still has the variable, and `exit 7` in it is reported with code 7

### Requirement: Nothing a session prints during an update is lost

When the process becomes the new code it SHALL keep each session's output offset, its output not sent yet and its recent output, and SHALL send afterwards what the session printed meanwhile. What is handed over SHALL be readable by the user only and SHALL NOT be left on disk.

#### Scenario: a shell with a job printing

- **WHEN** an update is seen while a job in a shell prints a numbered line every tenth of a second
- **THEN** every line arrives once and in order, with offsets that follow on each other

### Requirement: An update of wf waits for sessions, within limits

With `--exit-on-update`, once wf's code has changed the process SHALL check every 10 seconds and exit when no session runs. When the sessions cannot be kept, because the new code does not load or takes them in another form, it SHALL end the sessions and exit once every session has neither printed nor been typed into for 15 minutes, or 2 hours after it saw the update. Sessions it ends SHALL first be told "[wf] wf was updated and is restarting: session ended".

#### Scenario: nothing running

- **WHEN** an update is seen and no session runs
- **THEN** the process returns

#### Scenario: a session that finishes by itself

- **WHEN** an update is seen while a session runs a command that takes 0.6 seconds
- **THEN** the session exits with code 0 before the process returns

#### Scenario: an idle session and a busy one

- **WHEN** the idle limit is 0.3 seconds and a session sleeps, or the limits are 0.5 and 1.5 seconds and a session keeps printing
- **THEN** each is ended with a non-zero code, the idle one after output holding "wf was updated", the busy one only at the longer limit

#### Scenario: the new code does not load

- **WHEN** an update is seen, the new code does not load, and a session is idle past the limit
- **THEN** the session is ended after output holding "wf was updated"

### Requirement: Sessions asked for while waiting to restart still start

While the process waits for sessions before a restart, it SHALL still start a session asked for and, when the sessions are not expected to be kept, SHALL print in it "[wf] wf was updated and restarts once the sessions here are idle: this one may be ended then". Once it has decided to exit it SHALL ignore `terminal:spawn`, leaving the session for the next process to find as pending.

#### Scenario: a shell asked for during the wait

- **WHEN** an update is seen while session `s` runs, sessions cannot be kept, and the gateway then asks for a shell `t`
- **THEN** both `s` and `t` are started and `t`'s output holds "may be ended"

### Requirement: Stopping ends the sessions

When the serving process stops, it SHALL send SIGHUP to every session's process group and wait up to 7 seconds for them to end before it disconnects.

#### Scenario: Ctrl-C with a session open

- **WHEN** `wf terminal serve` is stopped while a session runs
- **THEN** the session's harness is sent SIGHUP

### Requirement: One process serves a machine's terminals

The process that serves terminals SHALL hold an exclusive lock on `~/.wf/terminal.lock`, in which it writes its process id. `wf terminal serve` SHALL wait for the lock, looking every 5 seconds, after printing once that another process (with its pid) serves this machine's terminals. With `--exit-on-update` it SHALL exit when an update is seen while it waits.

#### Scenario: two holders

- **WHEN** one process holds the lock and another tries to take it
- **THEN** the second fails and can read the holder's pid, and succeeds once the first lets go

### Requirement: The agent runner serves terminals too

`wf agent serve` SHALL serve this device's terminals in the same process, over the same gateway events, unless it runs with `--once`, `agent.terminal` is `false`, or there is no NotesGraph token. It SHALL read the same `terminal.*` settings, and harnesses SHALL start in `terminal.cwd`, else the folder the runner works from. A failure to serve SHALL NOT stop the runner's jobs: it SHALL try again after 5 seconds.

#### Scenario: on by default, off by config or without a token

- **WHEN** the config is empty, then has `agent.terminal: false`, then the client has no token
- **THEN** the runner serves terminals in the first case only

#### Scenario: a shell through the runner

- **WHEN** the runner serves with `terminal.allow_shell` on and the gateway asks for a shell and types `echo from-the-runner; exit`
- **THEN** the output holds `from-the-runner`, the exit code is 0, and nobody else can take the lock meanwhile

#### Scenario: the gateway cannot be reached

- **WHEN** serving fails with "no gateway"
- **THEN** the runner reports the failure and tries again

### Requirement: The runner gives way to a terminal service

The runner SHALL NOT serve terminals while a `wf-terminal` service is installed on the machine or another process holds the lock, looking again every 5 seconds. When a `wf-terminal` service is installed while the runner serves, the runner SHALL stop serving as for an update of wf, waiting for its sessions within the same limits, and SHALL release the lock.

#### Scenario: a service, then a lock holder, then neither

- **WHEN** a service is installed, then removed while another process holds the lock, then the lock is released, then a service is installed again
- **THEN** the runner serves nothing in the first two cases, serves in the third, and stops and lets go of the lock in the fourth

### Requirement: The runner waits for its sessions before it restarts for an update

When `wf agent serve --exit-on-update` has finished its jobs for an update of wf, it SHALL wait for the terminals it serves to end, within the same limits as `wf terminal serve`, before it exits.

#### Scenario: an update with a session open

- **WHEN** wf is updated while the runner serves a session that is in use
- **THEN** the runner exits only once the session has ended or the limits have passed

### Requirement: wf terminal serve says what it serves

`wf terminal serve` SHALL print the target it serves, with "(shell allowed)" when `terminal.allow_shell` is on, "connected to <url>" after each attach, a line with the harness and the first 8 characters of the id for each `terminal:spawn`, a line when it sees an update with sessions running, one when it restarts with them going on or stops waiting for them, "Exiting for the update" when it exits for one, and "Stopped" on Ctrl-C.

#### Scenario: a shell is allowed

- **WHEN** `wf terminal serve` starts for the target `laptop` with `terminal.allow_shell: true`
- **THEN** it prints "Serving terminals for laptop (shell allowed) (Ctrl-C to stop)"

### Requirement: wf terminal install runs the server as a service

`wf terminal install` SHALL add a program `wf-terminal` to wf's per-user supervisord that runs `wf terminal serve --exit-on-update` (with `--device <id>` when given) in the folder named by `--cwd`, by default the current folder, logging to `~/.wf/logs/wf-terminal.log`. A supervisord that already runs SHALL NOT be restarted. It SHALL first exit 1, installing nothing, when `wf terminal serve` would refuse to start for want of a workspace or a target.

#### Scenario: beside the agent runner

- **WHEN** the runner service and then the terminal service are installed for the device `laptop`
- **THEN** the program file holds `[program:wf-terminal]` and `-m workflow.cli terminal serve --exit-on-update --device laptop`, and the runner's program file is still there

#### Scenario: supervisord already runs

- **WHEN** `wf terminal install` runs while supervisord answers on its socket
- **THEN** supervisord is not started again; it is told `reread` and `update`

### Requirement: wf terminal uninstall removes only the terminal service

`wf terminal uninstall` SHALL stop the `wf-terminal` program and remove its program file. When another program is still installed it SHALL leave supervisord and that program running; when none is left it SHALL also remove supervisord's login item, or shut supervisord down where there is none.

#### Scenario: removing the terminal service

- **WHEN** `wf terminal uninstall` runs while the runner service is installed
- **THEN** supervisord is told `stop wf-terminal`, `reread` and `update`, and the runner's program stays

### Requirement: wf terminal status says whether the service is installed and running

`wf terminal status` SHALL print "not installed (run: wf terminal install)" when there is no `wf-terminal` program file, "installed, but supervisord isn't running" when supervisord's socket is missing, and otherwise supervisord's own status line for `wf-terminal`.

#### Scenario: never installed

- **WHEN** `wf terminal status` runs on a machine where the service was never installed
- **THEN** it prints "not installed (run: wf terminal install)"

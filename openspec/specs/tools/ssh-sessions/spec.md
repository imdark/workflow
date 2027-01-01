# ssh-sessions Specification

## Purpose
Gives Claude sessions SSH connections that stay open. Instead of running `ssh host cmd` for every remote command, an agent opens a session once and sends it any number of commands; they run in one remote shell, so the working directory and exported variables carry over. One daemon per user holds the sessions, so a session opened by one Claude session can be used from any other on the machine, and it survives a dropped connection. The tools are the `ssh` MCP server; `wf ssh` installs it and looks after the daemon.

## Requirements

### Requirement: One daemon per user holds every session

All sessions SHALL be held by one daemon process that listens on the Unix socket `~/.wf/ssh/daemon.sock`. Each `ssh` MCP server SHALL only pass its tool calls to that daemon, so a session id works from every Claude session of the same user. The daemon SHALL set `~/.wf/ssh` to mode 0700 and the socket to mode 0600. Sessions live in the daemon's memory only.

#### Scenario: two sessions listed together

- **WHEN** two sessions are open, whoever opened them
- **THEN** a listing shows both

### Requirement: The daemon starts on first use

When a request to the daemon (a tool call, or `wf ssh close`) finds the socket missing or refusing connections, the caller SHALL start the daemon detached, in `~/.wf/ssh`, with its output appended to `~/.wf/ssh/daemon.log`, and send the request again once the daemon answers a ping. When the daemon does not answer within 5 seconds the call SHALL fail with `ssh daemon did not start; see <log path>`.

#### Scenario: the first tool call after a reboot

- **WHEN** `ssh_open` is called and no daemon is running
- **THEN** a daemon is started and the session is opened by it

### Requirement: Only one daemon runs at a time

A daemon SHALL take an exclusive lock on `~/.wf/ssh/daemon.lock` and write its process id there. A second daemon that finds the lock held SHALL print `ssh daemon already running` on standard error and exit without touching the socket.

#### Scenario: a second daemon is started

- **WHEN** a daemon is started while another holds the lock
- **THEN** it prints `ssh daemon already running` and exits

### Requirement: The daemon answers one JSON request per connection

A client SHALL send one line holding a JSON object with `op` (`open`, `exec`, `read`, `interrupt`, `close`, `list`, `fetch`, `ping` or `shutdown`) and that operation's arguments. The daemon SHALL answer with one line, `{"ok": true, ...}` with the result or `{"ok": false, "error": "<message>"}`, and close the connection. An unknown or missing `op` SHALL be answered with the error `unknown op`.

#### Scenario: an unknown operation

- **WHEN** the request is `{"op": "bogus"}`
- **THEN** the answer is `{"ok": false, "error": "unknown op"}`

### Requirement: A request the daemon cannot handle is answered with the error's type

A failure that is not one of the session errors in this spec, such as a line that is not JSON or an argument the operation does not take, SHALL be answered with `{"ok": false, "error": "<error type>: <message>"}`. The daemon SHALL go on serving.

#### Scenario: an argument the operation does not take

- **WHEN** the request is `{"op": "list", "bogus": 1}`
- **THEN** the answer has `ok: false` and an `error` starting `TypeError:`

### Requirement: ping and shutdown report on the daemon itself

`ping` SHALL answer with the daemon's process id as `pid` and the number of sessions it holds as `sessions`. `shutdown` SHALL close every session, answer `stopped: true`, and end the daemon's process a tenth of a second later.

#### Scenario: a ping

- **WHEN** the request is `{"op": "ping"}` and the daemon holds two sessions
- **THEN** the answer has `ok: true`, the daemon's `pid` and `sessions: 2`

### Requirement: A request sent straight to the socket gets the daemon's defaults

For a request that leaves them out, the daemon SHALL wait 120 seconds on `exec` and 30 seconds on `read`, and keep 30,000 characters of each stream. The daemon SHALL apply no upper limit of its own to `timeout`; the 100-second limit is the MCP tools'.

#### Scenario: an exec request with no timeout

- **WHEN** a client sends `{"op": "exec", "session_id": "<id>", "command": "sleep 200"}` to the socket
- **THEN** the daemon answers after 120 seconds with `running: true`

### Requirement: The server is named ssh and offers six tools

`wf ssh mcp` SHALL serve, on standard input and output, an MCP server named `ssh` with the tools `ssh_open`, `ssh_exec`, `ssh_read`, `ssh_interrupt`, `ssh_list` and `ssh_close`. Its instructions SHALL tell the agent to open one session per host and reuse its `session_id` instead of running `ssh host cmd` in a shell, and that one call waits at most 100 s.

#### Scenario: the tools are listed

- **WHEN** a client asks the server for its tools
- **THEN** it gets those six names

### Requirement: ssh_open connects without prompts and returns a session id

`ssh_open` SHALL take `host` and optional `user`, `port`, `identity_file`, `options` (extra `ssh -o` settings), `cwd`, `label` and `password`. It SHALL run `ssh -T` with `BatchMode=yes`, `ConnectTimeout=30`, `ServerAliveInterval=30` and `ServerAliveCountMax=4`, start a login `bash` on the host (`sh` where there is no bash), change to `cwd` when given, and return the session's description with a `session_id` of the form `s-` and 8 hexadecimal digits.

#### Scenario: connection settings are passed on

- **WHEN** a session is opened to `box` as user `me` on port `2222` with the key `~/.ssh/k` and the option `ProxyJump=bastion`
- **THEN** the command starts `ssh -T`, holds `BatchMode=yes`, `-l me`, `-p 2222`, the key's path with `~` expanded and `ProxyJump=bastion`, and ends with `box` and the remote shell command

### Requirement: Sessions to one host share a connection

Every session's `ssh` SHALL use `ControlMaster=auto` with the control socket `~/.wf/ssh/cm-%C` and `ControlPersist=60`, so sessions to the same host share one TCP connection.

#### Scenario: a second session to the same host

- **WHEN** a second session is opened to a host that already has one
- **THEN** its `ssh` is given the same control path, under `~/.wf/ssh`

### Requirement: A connection that cannot be made says why

`ssh_open` SHALL fail with `host is required` when no host is given, with `ssh to <host> did not answer within 30s` when the remote shell does not answer in 30 seconds, with `ssh to <host> failed: <what ssh printed, or "connection closed">` when the connection ends before the shell answers, and with `cd <cwd> failed: <error>` when the start directory cannot be entered. A failed open SHALL leave no session behind.

#### Scenario: a start directory that does not exist

- **WHEN** `ssh_open` is called with a `cwd` the host does not have
- **THEN** the answer is an error starting `cd <cwd> failed:` and no session is listed

### Requirement: A password is given to ssh out of sight

With `password`, the daemon SHALL run ssh under `sshpass -e` with the password in the `SSHPASS` environment variable, never on a command line, and with `NumberOfPasswordPrompts=1` in place of `BatchMode=yes`. The password SHALL NOT appear in the answer of `ssh_open` or `ssh_list`. When `sshpass` is not installed the open SHALL fail with `password auth needs sshpass on this machine (brew install sshpass)`.

#### Scenario: a session opened with a password

- **WHEN** a session is opened with the password `s3cret`
- **THEN** the ssh process sees `s3cret` in `SSHPASS`, its command starts `sshpass -e ssh -T` without `BatchMode=yes`, and neither the open answer nor the listing holds `s3cret`

### Requirement: A session's shell keeps its state between commands

Commands of one session SHALL run in the same remote shell, so a `cd` or `export` in one command holds for the next. A command's standard input SHALL be `/dev/null`.

#### Scenario: a directory and a variable carry over

- **WHEN** a session opened in `/tmp` runs `export FOO=bar; cd /` and then `echo $FOO; pwd`
- **THEN** the second command prints `bar` and `/`, with exit code 0 and `cwd` `/`

### Requirement: ssh_exec returns output, exit code and directory

`ssh_exec` SHALL take `session_id`, `command`, `timeout` and `max_output`, and return JSON with `stdout`, `stderr`, `running`, `exit_code`, `cwd` (the shell's directory after the command) and `session_id`. Standard output and standard error SHALL be returned apart, exactly as printed.

#### Scenario: output on both streams and a failure

- **WHEN** the command is `printf 'no newline'; echo oops >&2; false`
- **THEN** `stdout` is `no newline`, `stderr` is `oops` and a newline, and `exit_code` is 1

### Requirement: A finished command's answer lists the files it made and changed

When a command of `ssh_exec` has made or changed files on the host, the answer that reports its end SHALL add `remote`, the `user@host` they are on, and `files`, one line each: `A` (made) or `M` (changed), the size in bytes and the absolute path. Where the host does not tell when a file was made, a new file SHALL be `M`. With no such file the answer SHALL have neither.

#### Scenario: a file is made

- **WHEN** a command writes 17 bytes to the new file `/srv/app/new.txt` on `build-box`, as `root`
- **THEN** the answer has `remote: "root@build-box"` and `files: ["A 17 /srv/app/new.txt"]`

### Requirement: An answer lists at most 40 files, each once

At most 40 files SHALL be listed, the last changed; `files_not_listed` SHALL count the others. A file already listed in the session SHALL NOT be listed again until it changes again.

#### Scenario: a file that is let be

- **WHEN** a command makes a file and the session's next command makes another
- **THEN** the second answer lists only the second file

### Requirement: Files are looked for where the command had to do with

The daemon SHALL look in the directory the command started in, the one it ended in, and at the paths the command names: 8 folders deep, 2 in a home folder and 1 in `/`. It SHALL NOT go into version control, dependency and cache folders such as `.git` and `node_modules`.

#### Scenario: a file outside the directory

- **WHEN** a command run in `/srv` writes to a path in another folder, which it names
- **THEN** that file is listed

### Requirement: Looking for files never fails a command

The daemon SHALL look with a second command over the shared connection, and SHALL NOT look after a command made only of commands that change no file, such as `ls` and `cat`. A look that fails or takes more than 6 seconds SHALL leave the answer without files.

#### Scenario: a command that only reads

- **WHEN** the command is `cat a.txt | wc -l`
- **THEN** no look is made and the answer has no `files`

### Requirement: Files written in the background are listed later

Once a command has started something in the background, the files that it writes SHALL be listed with later commands of the session.

#### Scenario: a file written after the command ended

- **WHEN** a command leaves a job running that writes a file a second later, and another command is run after that
- **THEN** the second answer lists the file

### Requirement: The daemon fetches a file from a host

The operation `fetch` SHALL take `remote` (`user@host`) and an absolute `path`, and answer with `path`, `size` and the first 32 MiB of the file as base64 `data`, within 25 seconds. A folder, a missing file and one that may not be read SHALL each be answered with an error saying so.

#### Scenario: a file that was deleted

- **WHEN** a file is fetched that is not on the host any more
- **THEN** the answer is the error `it is no longer there`

### Requirement: A file can be fetched after its session is closed

`fetch` SHALL use a session to the host, or, with none, the settings the last one was opened with, which the daemon keeps in `~/.wf/ssh/hosts.json` (mode 0600). A password SHALL NOT be kept there, so without a session such a host's files cannot be fetched.

#### Scenario: a session opened with a key has been closed

- **WHEN** a file is fetched from its host
- **THEN** the answer holds the file

#### Scenario: a session opened with a password has been closed

- **WHEN** a file is fetched from its host
- **THEN** the answer is an error saying that the password is not kept

### Requirement: One call waits at most 100 seconds

`ssh_exec` SHALL wait `timeout` seconds (default 90) and `ssh_read` `timeout` seconds (default 30), and neither SHALL wait more than 100 seconds whatever is asked. A command still running when the wait ends SHALL keep running; the answer then has `running: true`, `exit_code: null`, `elapsed` in seconds and the output so far.

#### Scenario: a timeout of 600 seconds is asked for

- **WHEN** `ssh_exec` and `ssh_read` are each called with `timeout: 600`
- **THEN** the daemon is asked to wait 100 seconds for each

### Requirement: ssh_read follows a command that is still running

`ssh_read` SHALL take `session_id`, `timeout` and `max_output`, and return the output the session's last command produced since the previous answer, with its `exit_code` and `cwd` once it has finished. Output already returned SHALL NOT be returned again.

#### Scenario: a command that outlives its wait

- **WHEN** `echo start; sleep 1; echo end` is run with a wait of 0.3 seconds and then read with a wait of 5 seconds
- **THEN** the first answer has `running: true`, the second `running: false` and `exit_code: 0`, and their `stdout` joined is `start`, a newline, `end`, a newline

### Requirement: A session runs one command at a time

While a session's command is still running, `ssh_exec` on that session SHALL fail with `session <id> is still running '<command>'; call ssh_read to follow it, ssh_interrupt to stop it, or open another session`. Commands in different sessions SHALL run at the same time.

#### Scenario: a second command on a busy session

- **WHEN** `true` is sent to a session whose earlier command is still running
- **THEN** the call fails with a message containing `still running`

#### Scenario: two sessions

- **WHEN** `sleep 1; echo a` and `sleep 1; echo b` are run together in two sessions
- **THEN** both finish in under 1.8 seconds

### Requirement: Long output keeps its end

Each answer SHALL carry at most `max_output` characters (default 30,000) of each stream. When a stream holds more, the answer SHALL keep its last `max_output` characters under a first line `[... <n> characters cut, showing the end ...]`.

#### Scenario: twenty thousand lines with a limit of 100

- **WHEN** `seq 1 20000` is run with `max_output: 100`
- **THEN** `stdout` starts with `[... ` and ends with `19999`, `20000` and a newline

### Requirement: ssh_interrupt stops the running command and keeps the session

`ssh_interrupt` SHALL send SIGINT to the processes started by the session's shell (`pkill -INT -P <shell pid>`), over a second ssh command on the shared connection, and return `interrupted` (whether that command exited 0) and `detail` (what it printed as an error, else `sent SIGINT`). The session SHALL stay open.

#### Scenario: a sleep is interrupted

- **WHEN** `sleep 30` is running and `ssh_interrupt` is called
- **THEN** `interrupted` is true, the command ends with a non-zero exit code, and `echo alive` then runs in the same session

### Requirement: ssh_interrupt says when there is nothing it can stop

With no command running, `ssh_interrupt` SHALL return `interrupted: false` and `detail: "nothing is running"` and send no signal. When a command is running but the remote shell's process id is not known, it SHALL fail with `remote shell pid unknown; close the session instead`.

#### Scenario: an idle session

- **WHEN** `ssh_interrupt` is called on a session whose last command has finished
- **THEN** the answer is `interrupted: false` with `detail: "nothing is running"`

### Requirement: A dropped connection is reopened on the next command

When a session's connection has ended and the session was not closed by a user, the next `ssh_exec` SHALL first reconnect with the same ssh command in the last directory known, then run the command, and add a `reconnected` note saying that shell variables are reset. The command during which the connection ended SHALL be answered with `exit_code: null` and `error: "session closed: <reason>"`.

#### Scenario: the shell exits and the session is used again

- **WHEN** a session that ran `cd <dir>; export X=1` runs `exit 3` and then `pwd; echo "x=$X"`
- **THEN** the `exit 3` answer has `exit_code: null` and an `error` containing `session closed`, the next answer prints `<dir>` and `x=`, carries `reconnected`, and the listing shows the session alive with `reconnects: 1`

### Requirement: A reconnect that fails leaves the session to be tried again

When the reconnect before a command fails, `ssh_exec` SHALL fail with the connection's error (as a failed `ssh_open` words it) and SHALL NOT run the command. The session SHALL stay held, listed as not alive with the error as its `last_reconnect_error`, and SHALL be tried again on the next command and on the daemon's next upkeep round.

#### Scenario: the host is still down

- **WHEN** a session's connection has ended, the host cannot be reached, and `ssh_exec` is called
- **THEN** the call fails with an error starting `ssh to <host>`, and `ssh_list` still shows the session with `alive: false` and a `last_reconnect_error`

### Requirement: The daemon reopens dead sessions in the background and never closes idle ones

Every 60 seconds the daemon SHALL try to reconnect each session whose connection has ended and that was not closed by a user; a failure SHALL be kept as the session's `last_reconnect_error` and tried again on the next round. A session SHALL NOT be closed for being idle.

#### Scenario: a killed connection

- **WHEN** a session's ssh process is killed and the daemon's upkeep runs
- **THEN** the session is alive again, and its next command answers without a `reconnected` note

#### Scenario: a session unused for 30 days

- **WHEN** the upkeep runs on a session last used 30 days ago
- **THEN** the session is still open

### Requirement: ssh_list describes every open session

`ssh_list` SHALL return `sessions`, one entry per session held by the daemon, each with `session_id`, `host`, `label`, `alive`, `busy`, `running_command`, `cwd`, `created` (local time, `YYYY-MM-DD HH:MM:SS`), `idle_seconds`, `closed_reason`, `reconnects` and `last_reconnect_error`. `closed_reason` and `last_reconnect_error` SHALL be null while the session is alive.

#### Scenario: a busy session

- **WHEN** a session is running `sleep 30`
- **THEN** its entry has `busy: true` and `running_command: "sleep 30"`

### Requirement: ssh_close ends a session for good

`ssh_close` SHALL end the session's connection, forget the session and return `closed` with its id. A closed session SHALL NOT be reopened. A tool call that names a session the daemon does not hold SHALL fail with `no session '<id>'; ssh_list shows the open ones`.

#### Scenario: a closed session is left closed

- **WHEN** a session is closed and the daemon's upkeep runs
- **THEN** the session is not alive and is not listed

#### Scenario: an unknown session id

- **WHEN** `ssh_exec` is called with the session id `s-nope`
- **THEN** it fails with a message containing `no session`

### Requirement: The tools answer with JSON or an error line

Each `ssh_*` tool SHALL return the daemon's result as indented JSON, or `Error: <message>` when the daemon reports a failure, or `Error: the ssh daemon did not answer in time` when the daemon does not answer within the tool's own limit: 60 seconds for `ssh_open`, the wait plus 15 seconds for `ssh_exec` and `ssh_read`, 45 for `ssh_interrupt`, 10 for `ssh_list` and 15 for `ssh_close`.

#### Scenario: a session that does not exist

- **WHEN** `ssh_read` is called with an unknown session id
- **THEN** the tool's text starts with `Error: no session`

### Requirement: A cancelled tool call ends at once

When the client cancels a tool call, the server SHALL end the call immediately and SHALL NOT send an answer for it later. The daemon SHALL keep running the command, which `ssh_read` can follow.

#### Scenario: a call cancelled after 0.2 seconds

- **WHEN** a call whose daemon request would take 3 seconds is cancelled after 0.2 seconds
- **THEN** the call returns in under 1 second

### Requirement: wf ssh install registers the server for every Claude config directory

`wf ssh install` SHALL register an MCP server named `ssh` at user scope, run on stdio by wf's own Python, in the default Claude config directory, in each project's `claude_config_dir`, and in every `~/.claude-*` folder that holds a `.claude.json`. For each it SHALL run `claude mcp remove -s user ssh` and then `claude mcp add-json -s user ssh <entry>` with `CLAUDE_CONFIG_DIR` set to that directory.

#### Scenario: the directories found

- **WHEN** one project sets `claude_config_dir` to `~/.claude-personal`, `~/.claude-work` holds a `.claude.json`, and `~/.claude-empty` does not
- **THEN** the directories are the default one, `~/.claude-personal` and `~/.claude-work`

### Requirement: wf ssh install reports each directory and fails when any did

`wf ssh install` SHALL print `✅ <directory>` for each registration that worked and `❌ <directory>: <what claude printed>` for each that did not, naming the default directory `~/.claude (default)`, then `New Claude sessions get the ssh_* tools; running ones need a restart.` It SHALL exit 1 when any registration failed. When `claude` is not on `PATH` it SHALL print ``❌ `claude` is not on PATH`` and exit 1 without registering anything.

#### Scenario: claude is not installed

- **WHEN** `wf ssh install` is run and `claude` is not on `PATH`
- **THEN** it prints ``❌ `claude` is not on PATH`` and exits 1

#### Scenario: one directory refuses

- **WHEN** the registration works in the default directory and fails in `~/.claude-work`
- **THEN** it prints `✅ ~/.claude (default)`, a `❌` line for `~/.claude-work` with what `claude` printed, and exits 1

### Requirement: wf ssh uninstall removes the registration everywhere

`wf ssh uninstall` SHALL remove the `ssh` server's user-scope registration from the same Claude config directories that `wf ssh install` writes to, and print each directory with `removed` or `not registered`.

#### Scenario: a directory that never had it

- **WHEN** `wf ssh uninstall` reaches a config directory where the server is not registered
- **THEN** it prints that directory with `not registered` and goes on to the next

### Requirement: wf ssh status shows the daemon's sessions

`wf ssh status` SHALL print `Daemon not running (it starts on the first ssh_* tool call).`, or `Daemon running, no open sessions.`, or a table of each session's id, host, label, state (`idle`, `running: <command>` or `closed`), directory and idle seconds. It SHALL NOT start the daemon.

#### Scenario: status with no daemon

- **WHEN** `wf ssh status` is run and no daemon is running
- **THEN** it prints that the daemon is not running and starts none

### Requirement: wf ssh close closes one session

`wf ssh close <id>` SHALL close one session and print `Closed <id>`, or print `❌ <error>` and exit 1. Like a tool call, it SHALL start the daemon when none is running.

#### Scenario: an id the daemon does not hold

- **WHEN** `wf ssh close s-nope` is run
- **THEN** it prints `❌ no session 's-nope'; ssh_list shows the open ones` and exits 1

### Requirement: wf ssh stop closes every session and stops the daemon

`wf ssh stop` SHALL close every session, stop the daemon and print `Daemon stopped.`, or print `Daemon not running.` when there is none. It SHALL NOT start a daemon.

#### Scenario: stop with sessions open

- **WHEN** `wf ssh stop` is run while the daemon holds sessions
- **THEN** every session is closed, the daemon exits, and `Daemon stopped.` is printed

#### Scenario: stop with no daemon

- **WHEN** `wf ssh stop` is run and no daemon is running
- **THEN** it prints `Daemon not running.`

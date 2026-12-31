# ssh-sessions: sources

## Code

- `workflow/ssh_daemon.py`: the daemon, its socket, lock and protocol; a session's ssh command line, command framing, output splitting, waits, interrupt, reconnect and upkeep (`Daemon`, `Session`, `Job`, `ssh_argv`, `main`).
- `workflow/ssh_files.py`: which files a command made or changed (the remote look and what is read from it), and the remote command that sends a file.
- `workflow/ssh_mcp.py`: the `ssh` MCP server and its six tools, starting the daemon, the 100-second cap, the per-tool limits, ending a cancelled call (`build_server`, `call`, `start_daemon`, `_atool`).
- `workflow/cli_ssh.py`: `wf ssh install`, `uninstall`, `status`, `close`, `stop`, `mcp`, and the list of Claude config directories (`claude_config_dirs`).
- `workflow/own_module.py`: the arguments the registered server is started with (`module_args`).
- `workflow/cli.py`: mounts the commands as `wf ssh`.
- `docs/SSH_MCP.md`: the user's guide; partly out of date, see Open questions.

## Tests

- `tests/test_ssh_daemon.py`: the ssh command line, passwords, state between commands, output and exit codes, long commands, interrupt, parallel sessions, reconnect, upkeep, idle sessions, output cuts, unknown session and operation, and the Claude config directories. `ssh` is played by a local shell.
- `tests/test_ssh_files.py`: the files listed in an answer, where they are looked for, and `fetch`.
- `tests/test_ssh_mcp_cancel.py`: a cancelled call returns at once; `ssh_exec` and `ssh_read` wait at most the cap.
- `tests/test_own_module.py`: the SSH daemon is one of the three modules wf starts with a plain `-m`.

## Related specs

- `memory/conversation-capture`: the `fetch` watch op, which asks the daemon for a file a session was told of.
- `safety/run-hardening`: how the server and the daemon are started so that they do not import from the folder they run in.
- `runner/device-registry`: wf's own SSH to registered machines (`wf deploy`), which does not use these sessions.
- `sessions/claude-accounts`: a project's `claude_config_dir`.

## Requirements with no test

- One daemon per user holds every session: the socket's and folder's modes.
- The daemon starts on first use.
- Only one daemon runs at a time.
- A request the daemon cannot handle is answered with the error's type.
- ping and shutdown report on the daemon itself.
- A request sent straight to the socket gets the daemon's defaults.
- The server is named ssh and offers six tools: only `ssh_exec` and `ssh_read` are called through the server.
- Sessions to one host share a connection.
- A connection that cannot be made says why.
- A reconnect that fails leaves the session to be tried again.
- ssh_interrupt says when there is nothing it can stop.
- ssh_list describes every open session: the `busy` and `running_command` fields, and the form of `created`.
- The tools answer with JSON or an error line.
- wf ssh install registers the server for every Claude config directory: the registration itself; the list of directories is tested.
- wf ssh install reports each directory and fails when any did.
- wf ssh uninstall removes the registration everywhere.
- wf ssh status shows the daemon's sessions.
- wf ssh close closes one session.
- wf ssh stop closes every session and stops the daemon.

## Open questions

- `docs/SSH_MCP.md` says sessions idle for 8 hours are closed. The code never closes an idle session and reopens dead ones every 60 seconds. The doc needs the same change.
- `docs/SSH_MCP.md` gives `ssh_exec` a default `timeout` of 120. The tool's default is 90 and no call waits more than 100 seconds.
- `docs/SSH_MCP.md` says password prompts do not work and lists no `password` argument. `ssh_open` takes `password` and uses `sshpass`.
- `ssh_interrupt` signals the direct children of the session's shell (`pkill -INT -P <pid>`). A command whose work runs in grandchildren that ignore the signal may keep running; nothing reports that. Should the tool say when the command is still running afterwards?
- A second daemon opens `~/.wf/ssh/daemon.lock` for writing before it asks for the lock, which empties the file, so the running daemon's process id is lost from it. Does anything need that id?
- `wf ssh close` starts a daemon when none is running, only to be told the session does not exist, while `wf ssh status` and `wf ssh stop` do not. Is that wanted?
- `wf ssh uninstall` does not check that `claude` is on `PATH`, as `wf ssh install` does.

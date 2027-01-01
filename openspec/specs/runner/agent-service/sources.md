# agent-service: sources

## Code

- `workflow/deploy/supervisor.py`: the supervisord config, the `wf-agent` program file, the launchd agent and systemd unit, the captured environment, install, uninstall and status (`install_program`, `uninstall`, `status`, `service_env`, `Paths`).
- `workflow/deploy/updates.py`: noticing that wf's code changed (`code_fingerprint`, `UpdateWatch`).
- `workflow/deploy/api_key.py`: where the API key comes from, the off switch, leaving out other logins, the out-of-credit skip, the status texts (`task_api_key`, `key_source`, `agent_env`, `mark_out_of_credit`).
- `workflow/deploy/credential_proxy.py`: the proxy that holds the key for one run: its setting (`enabled`), certificate, token, what it reads and what it passes through (`CredentialProxy`), and the variables a process that outlives the run must lose (`outside`).
- `workflow/deploy/prereqs.py`: the tmux check and its messages (`check_tmux`, `tmux_missing_message`, `INSTALL_COMMANDS`).
- `workflow/cli_agent.py`: `wf agent install`, `uninstall`, `status`, `api-key`, and the tmux check and `--exit-on-update` of `wf agent serve`.
- `workflow/cli_deploy.py`: the tmux check `wf deploy run` makes on agent targets (`_agent_prereqs_ok`).
- `workflow/deploy/jobs.py`: the serve loop stopping its claims when told to (`serve`), and giving a task run the key (`run_job`).
- `workflow/deploy/job_exec.py`: going on with the subscription after "Credit balance is too low" (`_after_credit_argv`), removing the key from `cmd.json` (`_scrub`), and starting and ending the run's credential proxy (`run`).

## Tests

- `tests/test_agent_supervisor.py`: the update watch, stopping with a job running, the program file, the supervisord config, the launchd agent, install, the socket path, the captured Claude variables.
- `tests/test_agent_api_key.py`: key sources, the off switch, other logins left out, the out-of-credit fallback and skip.
- `tests/test_agent_prereqs.py`: the tmux check, its install commands and messages, `wf deploy run` and `wf agent serve` stopping without tmux.
- `tests/test_terminal_serve.py`: a second program under the same supervisord, removing one program while another stays, a running supervisord left alone.
- `tests/test_agent_claude_code.py`: a task run's `cmd.json` getting the key and losing it when the run is over, and the key kept apart from the run's environment with the credential proxy on.
- `tests/test_credential_proxy.py`: the credential proxy against a local stand-in for the API: the placeholder, the token, other hosts, a base URL the run had, running out of credit, a proxy that cannot start, the setting.

## Related specs

- `runner/agent-job-runner`: `wf agent serve` itself: claiming and running jobs, tmux sessions, how many run at once.
- `runner/device-registry`: registering this machine as an agent target, and `wf deploy run`.
- `runner/device-automations`: the other tokens removed from `cmd.json` when a run ends.
- `runner/agent-run-records`: a run's files, `cmd.json` and the transcript among them.
- `terminals/remote-terminal`: `wf terminal install` and the `wf-terminal` program, which runs under the same supervisord, and the terminals the runner serves.
- `sessions/claude-accounts`: Claude config folders and which account a session uses.
- `setup/install-and-config`: `~/.wf/config.yaml` and its keys.

## Requirements with no test

- wf agent install sets the runner up as a service: the command itself, its defaults, and installing supervisord with pip.
- The service's files live under the user's wf folder: the log file names and sizes.
- supervisord runs in the foreground with a private socket: the socket's mode, the pid file, and error output going to the log.
- The service always restarts the runner: `autostart`, `startsecs`, `startretries` and `stopwaitsecs`.
- The service keeps the environment of the shell that installed it: `PATH`, `HOME`, `LANG`, `LC_ALL`, `USER`, the login item's variables, and the printed Claude config folder.
- supervisord starts at login: loading the launchd agent, the systemd unit, and the background start on other systems.
- Install fails when supervisord does not come up.
- Install fails first when the device is not set up.
- wf agent uninstall removes the service: removing the last program with its login item, the command itself and its printed line.
- wf agent status says whether the service is installed and running.
- The runner notices when wf's code changes: what counts as a change (the commit and the newest file time).
- On an update the runner finishes its jobs, then exits: the printed lines and the exit of the command.
- Task runs sign in with an Anthropic API key when there is one: the keychain's service and account names.
- An out-of-credit key is skipped for 30 minutes: clearing the key ending the skip, and the time in the status text.
- wf agent api-key sets and clears the key.
- A deploy stops before any change when an agent target has no tmux: `--plan`, and a check that cannot run.
- The tmux check names the install command for the machine: the 30-second limit, and the `yum` and `zypper` commands.
- A check that cannot run says why: "exit <code>" as the reason.

## Open questions

- `agent.api_key: false` and the 30-minute skip keep wf from adding the key to a run. An `ANTHROPIC_API_KEY` in the runner's own environment still reaches the agent, because the agent starts with that environment (`agent_env` in `workflow/deploy/api_key.py`, `run` in `workflow/deploy/job_exec.py`). Is the off switch meant to remove it too?
- `wf agent install` looks for other runners by the text "agent serve" in the process list and leaves out any started with `--exit-on-update`, so a second runner started by hand with that flag gets no warning. Is that meant?

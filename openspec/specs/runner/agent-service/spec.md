# agent-service Specification

## Purpose
`wf agent serve` can run as a service that starts at login, restarts when it stops, and comes back on new code after wf is updated. This spec covers installing and removing that service, how the runner stops for an update, the Anthropic API key that task runs sign in with, and the check that a device has tmux before it takes jobs.

## Requirements

### Requirement: wf agent install sets the runner up as a service

`wf agent install` SHALL write a supervisord program named `wf-agent` that runs `wf agent serve --exit-on-update --max-jobs <n>` on wf's own Python, adding `--device <id>` when `--device`/`-d` is given, and SHALL load it. `--max-jobs`/`-j` defaults to 4 and is at least 1. The program works in the `--cwd` folder, by default the folder the command was run in. Running the command again SHALL replace these settings. A missing supervisord SHALL be installed with pip into wf's own environment.

#### Scenario: the program's command

- **WHEN** the service is set up for device `laptop` with 3 jobs at once and the folder `repo`
- **THEN** the program file has `[program:wf-agent]`, a command holding `-m workflow.cli agent serve --exit-on-update --max-jobs 3 --device laptop`, and `directory` set to `repo`

#### Scenario: install loads the program

- **WHEN** the service is installed for device `laptop`
- **THEN** the supervisord config and the program file exist, the program file holds `--device laptop`, and supervisord is told `reread` and then `update`

### Requirement: The service's files live under the user's wf folder

The service SHALL keep its supervisord config at `~/.wf/supervisor/supervisord.conf`, one file per program in `~/.wf/supervisor/programs/`, its control socket at `~/.wf/supervisor/supervisor.sock`, and its logs in `~/.wf/logs/` (`wf-agent.log`, kept to 10 MB with 3 older copies, and `supervisord.log`). When the socket's path would be longer than 100 characters, the socket SHALL be `wf-supervisor-<user id>.sock` in the system's temp folder instead.

#### Scenario: the config points at the user's folder

- **WHEN** the supervisord config is written for a home folder
- **THEN** it holds the socket under `.wf/supervisor`, includes `.wf/supervisor/programs/*.ini`, and has `nodaemon=true`

#### Scenario: a deep home folder

- **WHEN** the home folder's path is so long that the socket's path passes 100 characters
- **THEN** the socket's path is at most 100 characters and its name starts `wf-supervisor-`

### Requirement: supervisord runs in the foreground with a private socket

The supervisord config SHALL give the control socket mode 0700, keep the pid file at `~/.wf/supervisor/supervisord.pid`, run supervisord in the foreground (`nodaemon=true`) so the login item can keep it alive, and include every `*.ini` file in the programs folder. Every install SHALL write the config again. A program's error output SHALL go to the same log file as its output.

#### Scenario: the written config

- **WHEN** the supervisord config is written
- **THEN** it holds `chmod=0700`, `nodaemon=true` and an include of `programs/*.ini`

### Requirement: The service always restarts the runner

The `wf-agent` program SHALL start with supervisord and be started again after every exit (`autostart=true`, `autorestart=true`, `startsecs=5`, `startretries=10`). To stop it, supervisord SHALL send an interrupt signal and wait up to 60 seconds (`stopsignal=INT`, `stopwaitsecs=60`).

#### Scenario: restart settings

- **WHEN** the program file is written
- **THEN** it holds `autorestart=true` and `stopsignal=INT`

### Requirement: The service keeps the environment of the shell that installed it

The program SHALL run with `PATH` and `HOME` as they were in the shell that ran `wf agent install`, with `PYTHONUNBUFFERED=1`, and with `LANG`, `LC_ALL`, `USER`, `CLAUDE_CONFIG_DIR` and `CLAUDE_CODE_OAUTH_TOKEN` when that shell had them. The login item SHALL carry the same variables. `wf agent install` SHALL print which Claude config folder jobs will use (`CLAUDE_CONFIG_DIR`, else `~/.claude`) and that a reinstall from another shell changes it.

#### Scenario: the Claude config folder

- **WHEN** the installing shell has `CLAUDE_CONFIG_DIR` set
- **THEN** the service's environment has the same value, and without the variable the service's environment has none

#### Scenario: a Claude token

- **WHEN** the installing shell has `CLAUDE_CODE_OAUTH_TOKEN` set to `sk-ant-oat-test`
- **THEN** the service's environment has `CLAUDE_CODE_OAUTH_TOKEN` set to `sk-ant-oat-test`

### Requirement: supervisord starts at login

On macOS, install SHALL write and load a launchd agent `dev.wf.supervisord` in `~/Library/LaunchAgents/` that runs supervisord at login and keeps it alive. On Linux with `systemctl`, it SHALL write the user unit `wf-supervisord.service` in `~/.config/systemd/user/` with `Restart=always`, and enable and start it. Elsewhere it SHALL start supervisord in the background and say it is not started at login.

#### Scenario: the launchd agent

- **WHEN** the launchd agent's file is written
- **THEN** it holds the label `dev.wf.supervisord`, `RunAtLoad` set to true, and the path of the supervisord config

### Requirement: Install fails when supervisord does not come up

After starting supervisord, install SHALL wait up to 20 seconds for its control socket, and SHALL fail with "supervisord didn't come up; see <log file>" when the socket has not appeared.

#### Scenario: supervisord never answers

- **WHEN** the control socket has not appeared 20 seconds after install started supervisord
- **THEN** install fails with a message that names `supervisord.log`

### Requirement: Installing a program leaves a running supervisord alone

When supervisord already answers on its socket, install SHALL NOT restart it or rewrite its login item. It SHALL only ask supervisord to re-read its program files and apply the change, so other programs under it keep running.

#### Scenario: a second program is installed

- **WHEN** a program is installed while supervisord is running
- **THEN** supervisord is asked for its `pid`, then `reread`, then `update`, and it is not started again

### Requirement: Install fails first when the device is not set up

Before it writes anything, `wf agent install` SHALL exit 1 when no NotesGraph workspace is configured (`deploy.notesgraph.workspace`), when `--device` names a target that is not registered, when no registered agent machine is this machine, or when several are and `--device` was not given. It SHALL print a warning, and carry on, when another `wf agent serve` that was not started with `--exit-on-update` is running.

#### Scenario: this machine is not an agent target

- **WHEN** `wf agent install` is run and no registered agent machine has this machine's host name
- **THEN** it prints "This machine is not registered as an agent target." with the `wf deploy add ... --agent` command, and exits 1

### Requirement: wf agent uninstall removes the service

`wf agent uninstall` SHALL stop the `wf-agent` program and delete its program file. When another program's file is left, it SHALL only ask supervisord to re-read and apply. When none is left, it SHALL also remove the login item (the launchd agent or the systemd unit), or shut supervisord down where there is no login item. It SHALL print "Removed wf-agent" whether or not the service was installed.

#### Scenario: one of two programs is removed

- **WHEN** the programs `wf-agent` and `wf-terminal` are installed and `wf-terminal` is removed
- **THEN** its program file is deleted, the `wf-agent` file stays, and supervisord is told `stop wf-terminal`, then `reread`, then `update`

### Requirement: wf agent status says whether the service is installed and running

`wf agent status` SHALL print "not installed (run: wf agent install)" when there is no `wf-agent` program file, "installed, but supervisord isn't running" when the control socket's file is missing, and otherwise supervisord's own status line for the program, or its error text when supervisord does not answer on a socket file that was left behind.

#### Scenario: not installed

- **WHEN** `wf agent status` is run on a machine with no `wf-agent` program file
- **THEN** it prints "not installed (run: wf agent install)"

### Requirement: The runner notices when wf's code changes

With `--exit-on-update`, `wf agent serve` SHALL compare wf's code with what it was at start, at most once every 30 seconds. The code counts as changed when the commit of wf's checkout, or the newest change time (in whole seconds) of any `.py` file in the wf package, differs. A change to a file of another kind with no new commit SHALL NOT count. Once a change has been seen it SHALL stay seen.

#### Scenario: the code changes

- **WHEN** the code changes 10 seconds after a check, and the runner asks again at 10 seconds and at 31 seconds
- **THEN** the answer is no at 10 seconds and yes at 31 seconds, and it stays yes when the code changes back

### Requirement: On an update the runner finishes its jobs, then exits

Once a change has been seen, `wf agent serve --exit-on-update` SHALL claim no more jobs, print "wf was updated: taking no new jobs (<n> job(s) still running), then exiting to restart on the new code", wait for the running jobs to finish, print "Exiting for the update" and exit 0, so the service starts it again on the new code. The change is looked for before each claim.

#### Scenario: told to stop with a job running

- **WHEN** two jobs are queued and the runner is told to stop as soon as it has claimed the first
- **THEN** it returns only after that job has finished, it has claimed one job, and the second job is still queued

### Requirement: Task runs sign in with an Anthropic API key when there is one

A task run the runner starts (a job of model `claude-code`, `workflow` or `research`, or one that runs on its profile) SHALL run Claude Code with `ANTHROPIC_API_KEY` set when a key is found: `ANTHROPIC_API_KEY` in the runner's environment first, then the key in the system keychain (service `workflow.anthropic`, account `api_key`). `agent.api_key: false` in the wf config SHALL turn this off. With no key, runs use the runner's own Claude sign-in. `wf ai` sessions are not changed by the key.

#### Scenario: the environment comes before the keychain

- **WHEN** the keychain holds `sk-ant-keychain` and the runner's environment has `ANTHROPIC_API_KEY` set to `sk-ant-env`
- **THEN** task runs use `sk-ant-env`

#### Scenario: turned off in the config

- **WHEN** the keychain holds a key and the config has `agent.api_key: false`
- **THEN** task runs get no key, and the status text starts "off"

#### Scenario: no key

- **WHEN** there is no key in the environment or the keychain
- **THEN** task runs get no key, and the status text mentions the subscription

### Requirement: The key replaces the runner's other Claude logins for the run

When a run is given the API key, `CLAUDE_CODE_OAUTH_TOKEN` and `ANTHROPIC_AUTH_TOKEN` from the runner's environment SHALL be left out of the agent's environment. A run with no key SHALL keep them.

#### Scenario: a run with the key

- **WHEN** the runner's environment has `PATH`, `CLAUDE_CODE_OAUTH_TOKEN` and `ANTHROPIC_AUTH_TOKEN`, and the run carries `ANTHROPIC_API_KEY`
- **THEN** the agent's environment has `PATH` and `ANTHROPIC_API_KEY` only

#### Scenario: a run without the key

- **WHEN** the same runner starts a run that carries no key
- **THEN** the agent's environment still has both logins

### Requirement: agent.credential_proxy gives the run a placeholder for the key

With `agent.credential_proxy: true` in the wf config, a run that would get the key SHALL get `ANTHROPIC_API_KEY=credential-proxy-placeholder`, `HTTPS_PROXY` set to a proxy on 127.0.0.1 that wf starts for that run, and `NODE_EXTRA_CA_CERTS` set to a file with that proxy's certificate after any certificates the run already had. The proxy SHALL end with the run. Any value but `true` SHALL leave it off, which is the default.

#### Scenario: a run with the proxy

- **WHEN** a run is started with the setting on
- **THEN** its agent's environment holds the placeholder and not the key

#### Scenario: not set

- **WHEN** the config has no `agent.credential_proxy`
- **THEN** the run gets the key itself in `ANTHROPIC_API_KEY`

### Requirement: The run's proxy puts the key only where the placeholder was

The proxy SHALL put the key in the `x-api-key` header of a request to `api.anthropic.com:443` that holds the placeholder there, and SHALL pass on a request with another key, or none, without adding the key. It SHALL pass connections to any other host through unread.

#### Scenario: the placeholder

- **WHEN** the agent sends the placeholder to api.anthropic.com
- **THEN** the API receives the key

#### Scenario: another key

- **WHEN** the agent sends `x-api-key: sk-ant-other`
- **THEN** the API receives `sk-ant-other`

#### Scenario: another host

- **WHEN** a client in the run connects to another host through the proxy
- **THEN** it sees that host's own certificate

### Requirement: Only the run can use its proxy

The proxy SHALL answer 407 to a proxied connection that does not carry the run's own random token, and 403 to a direct request that does not.

#### Scenario: no token

- **WHEN** a program connects to the proxy without the token
- **THEN** it is refused and nothing reaches the API

### Requirement: The key is added in front of a base URL the run already had

When the run's `ANTHROPIC_BASE_URL` names a host other than api.anthropic.com (the capture proxy's address, for one), the run SHALL get an address on its own proxy in its place, and the proxy SHALL put the key in the request and send it on to the original address and path.

#### Scenario: a run that goes through the capture proxy

- **WHEN** the run's `ANTHROPIC_BASE_URL` was the capture proxy and the agent sends the placeholder
- **THEN** the capture proxy receives the request with the key

### Requirement: A run whose proxy cannot start does not get the key

With the setting on, when the proxy cannot start or the run's environment already has an `HTTPS_PROXY`, wf SHALL say in the transcript why the proxy could not start, and run the agent without the key or the placeholder, on the runner's own Claude sign-in.

#### Scenario: the proxy fails

- **WHEN** the proxy cannot start
- **THEN** the agent runs with no `ANTHROPIC_API_KEY`, and the transcript says the run uses the Claude subscription

### Requirement: A key that is out of credit hands the run to the subscription

When a run on the API key ends with "Credit balance is too low", wf SHALL say so in the transcript and run the agent again without the key, on the runner's own Claude sign-in. A run that had gone past its first turn SHALL continue in the same session with a prompt saying it was cut off by a billing error; one refused on its first turn SHALL be given its task again. The same error in a run that carried no key SHALL stay the run's error.

#### Scenario: refused on the first turn

- **WHEN** a run on the key is refused for its balance on its first turn, and the runner has a Claude token
- **THEN** the run ends without error, having been given its task again with the token and no session to resume, and the transcript holds "out of credit"

#### Scenario: cut off after 12 turns

- **WHEN** a run on the key is refused for its balance after 12 turns in session `sess-1`
- **THEN** it goes on with session `sess-1` and a prompt that starts "The run was cut off by a billing error"

#### Scenario: no key in the run

- **WHEN** a run that carries no key ends with "Credit balance is too low"
- **THEN** the run fails with that error and the key is not skipped

### Requirement: Going on with the subscription ends the run's proxy

When a run behind a credential proxy is handed to the subscription, wf SHALL end the proxy and start the agent again without the placeholder and without the variables that point at the proxy.

#### Scenario: out of credit behind the proxy

- **WHEN** a run with `agent.credential_proxy: true` is refused for its balance
- **THEN** the agent is started again with no `ANTHROPIC_API_KEY` and no `HTTPS_PROXY`

### Requirement: An out-of-credit key is skipped for 30 minutes

After a run finds the key out of credit, later task runs SHALL start without the key for 30 minutes, after which the key is tried again. The time the skip ends is kept in `~/.wf/agent-api-key-out-of-credit`. Setting or clearing the key with `wf agent api-key` SHALL end the skip at once. While the key is skipped, the status text SHALL be "the Claude subscription until <HH:MM>: the key (<where it comes from>) was out of credit".

#### Scenario: the runs after it

- **WHEN** a run has just found the key out of credit
- **THEN** task runs get no key, the status text holds "out of credit", and 30 minutes and one second later the key is no longer skipped

#### Scenario: a new key

- **WHEN** the key is being skipped and a key is set
- **THEN** task runs get the key again

### Requirement: wf agent api-key sets and clears the key

`wf agent api-key set` SHALL ask for the key without showing it, exit 1 with "That doesn't look like an Anthropic API key (sk-ant-...)." when it does not start with `sk-ant-`, and otherwise store it in the system keychain. `clear` SHALL remove it and print "Removed from the Keychain.", or "No key in the Keychain." when there was none or the keychain could not be used. Any word other than `set`, `clear` and `status` SHALL exit 2.

#### Scenario: an unknown action

- **WHEN** `wf agent api-key rotate` is run
- **THEN** it prints "Use set, clear or status." and exits 2

#### Scenario: a key of another kind

- **WHEN** `wf agent api-key set` is given `abc123`
- **THEN** it exits 1 and stores nothing

### Requirement: wf agent api-key status says where the key comes from

`wf agent api-key`, alone or with `status`, SHALL print "Task runs sign in with: " and one of: "off (agent.api_key: false)", "ANTHROPIC_API_KEY in this environment", "the Keychain", "none: task runs use the Claude subscription", or the text for a skipped key. The off switch SHALL be named even when a key is stored, and the environment even when the keychain holds a key too.

#### Scenario: where the key comes from

- **WHEN** only the keychain holds a key
- **THEN** the status text is "the Keychain"

#### Scenario: both places hold a key

- **WHEN** the keychain holds a key and the environment has `ANTHROPIC_API_KEY`
- **THEN** the status text starts "ANTHROPIC_API_KEY"

### Requirement: wf agent api-key status says when a local proxy adds the key

With `agent.credential_proxy: true`, the status text of a key in use SHALL end with ", added by a local proxy (agent.credential_proxy: true)".

#### Scenario: a key in the keychain and the proxy on

- **WHEN** only the keychain holds a key and the config has `agent.credential_proxy: true`
- **THEN** the status text is "the Keychain, added by a local proxy (agent.credential_proxy: true)"

### Requirement: The key is not left in the run's files

When a run ends, wf SHALL remove `ANTHROPIC_API_KEY` from the run's stored command file (`cmd.json`). A key meant for the run's credential proxy SHALL be taken out of that file before the run's setup steps or its agent start.

#### Scenario: a finished run

- **WHEN** a run that was started with the API key has ended
- **THEN** its `cmd.json` no longer holds the key

### Requirement: The runner does not start without tmux

`wf agent serve` SHALL check for tmux on this machine before it connects or claims anything, and SHALL exit 1 with "tmux is not installed on this machine", the reason jobs need it, and the commands that install it, when tmux is missing.

#### Scenario: a Mac with Homebrew and no tmux

- **WHEN** `wf agent serve` is run where tmux is missing and `brew` is present
- **THEN** it prints "tmux is not installed on this machine" and `brew install tmux`, exits 1, and has not connected to anything

### Requirement: A deploy stops before any change when an agent target has no tmux

`wf deploy run` SHALL check every agent target among the chosen targets for tmux before it runs any step, and SHALL NOT check targets where agents are not allowed. When tmux is missing on any of them, or the check itself cannot run, it SHALL print what is missing for each, then "Deployment stopped; nothing was changed.", and exit 1 without deploying to any target. With `--plan` it SHALL go on to print the steps.

#### Scenario: one agent target without tmux

- **WHEN** `wf deploy run --all --yes` is run with a plain target `web-1` and an agent target `rig-1` that has `apt-get` and no tmux
- **THEN** it exits 1, prints "tmux is not installed on rig-1" and `sudo apt-get update && sudo apt-get install -y tmux`, says nothing was changed, deploys to neither target, and has checked only `rig-1`

### Requirement: The tmux check names the install command for the machine

The check SHALL run one command on the machine, with a 30-second limit, that also looks for tmux in `/opt/homebrew/bin`, `/usr/local/bin` and `/home/linuxbrew/.linuxbrew/bin`. When tmux is missing, the message SHALL give the install command of the first package manager found, in the order brew, apt-get, dnf, yum, pacman, apk, zypper. A Mac with no Homebrew SHALL be told to install Homebrew, then `brew install tmux`. A system with none of them SHALL be told its name and that none was found.

#### Scenario: package managers

- **WHEN** the machine has `dnf` and `yum`
- **THEN** the command is `sudo dnf install -y tmux`

#### Scenario: a Mac without Homebrew

- **WHEN** the machine is a Mac with no package manager found
- **THEN** the first command installs Homebrew and the second is `brew install tmux`

#### Scenario: an unknown system

- **WHEN** the machine reports the system `SunOS` and no package manager
- **THEN** the message holds "tmux is not installed on box" and "SunOS"

#### Scenario: tmux is installed

- **WHEN** the machine answers that tmux is at `/opt/homebrew/bin/tmux`
- **THEN** the check passes

### Requirement: A check that cannot run says why

When the check's command fails and writes nothing to its output, the check SHALL count as failed and the message SHALL be "Couldn't check for tmux on <where>: <reason>", where the reason is what the command wrote to its error output, or "exit <code>".

#### Scenario: a device that cannot be reached

- **WHEN** the check on `rig-1` fails with "ssh: connect timed out"
- **THEN** the message holds "Couldn't check" and "timed out"

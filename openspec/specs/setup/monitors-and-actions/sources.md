# monitors-and-actions: sources

## Code

- `workflow/monitor.py`: the kinds of monitor and their checks (`FileMonitor`, `GitHubPRMonitor`, `GitHubPRCommentMonitor`, `APIMonitor`, `CLIActionMonitor`, `ActionBasedMonitor`, `SlackChannelMonitor`), and `WorkflowMonitor`: the saved file, adding and removing, `start_monitoring`, the printed and logged lines (`_display_changes`, `_log_action_result`), running a shell command or actions for a change (`_execute_legacy_action`, `_execute_new_actions`), one-off monitors (`_run_ephemeral_monitor`) and reloading (`load_saved_monitors`).
- `workflow/cli.py`: the `wf monitor` commands (`add file|github|github-comment|api|github-comments|action`, `remove`, `list`, `logs`, `env-vars`, `start`, `status`, `watchdog-status`, `action add-github|list|test`), `wf action list|test`, `wf desktop-notify` and `wf github-comments`.
- `workflow/actions/base.py`: the action types (`ActionType`) and what every action has (`Action`).
- `workflow/actions/registry.py`: the actions made in a process (`ActionRegistry`) and making one from settings (`create_action_from_config`).
- `workflow/actions/command.py`: `custom_command` and `alias`.
- `workflow/actions/github.py`: `github_comment_lookup`.
- `workflow/actions/keep_awake.py`: `keep_awake`.
- `workflow/actions/ai.py`: `open_ai_console`.
- `workflow/actions/notification.py`: `notification`.
- `workflow/actions/task.py`: `start_task` and `finish_task`.
- `workflow/actions/terminal.py`: `open_terminal`.
- `workflow/actions/browser.py`: `browser_open`, `browser_click` and `browser_type`.
- `workflow/actions/deploy.py`: `cloud_deploy`, specified in `shipping/cloud-deploy`.
- `workflow/actions/__init__.py`: what the package offers to its callers.
- `workflow/notifications.py`: what a `notification` action calls.
- `workflow/ai.py`: the AI session `open_ai_console` starts, and its message when there is no current task (`launch_ai_session`).
- `workflow/deploy/jobs.py`: where an agent job's folder is (`JOB_ROOT`), which `keep_awake` writes into.
- `workflow/monitor_service.py`: a script meant to run saved monitors as a service (`start`, `status`, `reload`).
- `workflow_service_monitor.py`: a wrapper that calls the service script.
- `workflow/com.workflow.monitor.plist`: a launchd job for the service script.
- `workflow/workflow-monitor.service`: a systemd unit for the service script.
- `workflow/actions.py`: an older single-file copy of the actions; the package of the same name is what Python imports.
- `workflow/deploy/automation_actions.py`: the automation runtime that makes and runs these action types.
- `workflow/mcp.py`: the wf-tools tools that list actions and action types.

## Tests

- `tests/test_agent_jobs.py`: `keep_awake` marks the job of a prestart automation, and refuses a missing or unsafe job id. This also makes an action from an `id` and a `type`.

## Related specs

- `runner/device-automations`: automations written as actions: the YAML, placeholders, order, optional actions, and its own `custom_command`.
- `shipping/cloud-deploy`: the `cloud_deploy` action type.
- `runner/agent-job-runner`: what a run does when its job folder holds the `keep-awake` mark.
- `sessions/ai-session-launch`: the AI session `open_ai_console` starts.
- `tools/wf-tools-mcp`: the tools `list_actions`, `get_action_types` and `test_notification`.
- `tools/browser-control`: driving a browser; the browser action types here do not.
- `setup/aliases-hooks-variables`: command aliases and hooks, which are not the `alias` action type.
- `setup/install-and-config`: `github.token` in `~/.wf/config.yaml`.
- `shipping/pull-requests-and-ci`: reading pull requests and their checks for a person.

## Requirements with no test

- Named monitors are saved in ~/.wf_monitor_config.json: no test.
- A named file monitor needs a path that exists: no test.
- The monitor file's interval stands in for an interval of 0: no test.
- A named PR monitor with a shell command saves the GitHub token: no test.
- A monitor with no name is not saved: no test.
- A file monitor reports files created, modified and deleted: no test.
- Only a named file monitor starts from a quiet baseline: no test.
- A pull request is named as owner/repo#number: no test.
- A GitHub PR monitor reports a new commit: no test.
- A GitHub comment monitor reports a new comment: no test.
- A GitHub comment monitor needs something to run: no test.
- An API monitor reports changed JSON: no test.
- An action monitor reports changed output of a wf command: no test.
- A one-off action monitor prints the new output: no test.
- A failed check is a change of type error: no test.
- A named monitor's shell command gets the change in its environment: no test.
- A changed wf command gives the shell command its output: no test.
- A one-off monitor's shell command gets only the general variables: no test.
- A named monitor prints and logs each change: no test.
- The log notes every change of a named monitor: no test.
- A named monitor prints and logs how its command or action went: no test.
- A monitor can run a list of actions for each change: no test.
- An action run by a monitor is given the change: no test.
- --action on a one-off action monitor can name an action type: no test.
- wf monitor action add-github saves a PR monitor that runs actions: no test.
- wf monitor start checks every loaded monitor: no test.
- Later commands load the saved monitors they can read: no test.
- wf monitor list and remove show and delete monitors: no test.
- wf monitor logs shows, follows or clears the log: no test.
- wf monitor env-vars lists the variables a shell command can use: no test.
- wf monitor status runs a status script from wf's checkout: no test.
- wf knows a fixed set of action types: no test.
- An action is made from settings that have an id and a type: the refusals (no id, unknown type, a missing required field), and a refused action that runs at the next change.
- wf action test runs one action type by hand: no test.
- custom_command runs a shell command: no test of the action type (the automation tests run the automation runtime's own command step).
- alias runs a list of actions in order: no test.
- An alias fails only when a step cannot be found or made: no test.
- github_comment_lookup reads a pull request's comments through gh: no test.
- open_ai_console starts an AI session for the current task: no test.

## Open questions

- A named `file`, `github`, `api` or `github-comment --action` monitor is saved with its settings under `config`, but loading reads `path`, `owner` or `url` beside `type`. After one is saved, every `wf monitor` command that loads monitors (`add`, `list`, `remove`, `start`, `action add-github`) stops with a KeyError, `remove` included, until the entry is taken out of the file by hand. Which layout is meant, and should an entry that cannot be read be skipped?
- A `github_comment` entry (from `wf monitor add github-comment --name` with `--notify`, `--ai-console` or `--terminal`) is never loaded again, so no command can start or remove it. Is it meant to be loaded like a `github_pr_comment` entry?
- `wf monitor add github-comments` and `wf github-comments` import `workflow/github_comment_action.py`, which is not in the repository, so both stop with an import error. Are they to be restored or removed? Until then a monitor of `github-comments ...` only reports errors, and nothing sets the `MONITOR_GITHUB_COMMENTS` and `MONITOR_COMMENT_COUNT` variables that the code and `wf monitor env-vars` name. They are not specified here.
- `--background` on a one-off monitor prints "Ephemeral monitor started in background (PID: <n>)" and returns, but the child's code names things it never imports, so the child dies at once, and wf ends the child when the command exits. Is `--background` meant to work? A named monitor ignores it. It is not specified here.
- The commit and comment monitors ask for the newest first (`sort`, `direction`) and compare the first item of the answer. Does GitHub honour those for a pull request's commits and comments? If it lists them oldest first, a new commit or comment does not change the first item and is not reported.
- A one-off file monitor reports every file already in the folder as `created` at its first check, and runs its command once per file. The spec states this as built. Was a quiet baseline, as for named monitors, meant?
- `wf monitor env-vars` lists the file, commit, API and error variables, but a one-off monitor's command gets none of them. Should it get them, or should the list say so?
- A one-off monitor's shell command that runs past its 30 second limit is not caught: the monitor stops with a Python error. Should it report a timeout and go on, as a named monitor does?
- `wf monitor start --interval` defaults to 30 seconds while the `add` commands start named monitors with 2. Is the difference meant?
- `notification`: the service it calls sends a notification whose title and message are the fixed words "title" and "message", then waits for a signal, so the action does not return and a monitor stops checking at its first change. The `${name}` placeholders the action fills in, and the `{{name}}` templates the monitor commands pass as defaults, never reach the screen. Which placeholder form is meant, and should the action return at once?
- `wf desktop-notify` calls a name that `workflow/cli.py` never imports, so it stops with a NameError. Is the command to be kept?
- `start_task`, `finish_task` and `open_terminal` import names that do not exist (`save_current_task` in the state module, `get_config` in the config module), so they always fail with an import error. Are these types to be repaired or removed?
- `browser_open`, `browser_click` and `browser_type` always fail with "Unknown browser action subtype"; the code handles only `connect` and `check`, which no type maps to. Are these types to be repaired or removed?
- `wf monitor status` and `watchdog-status` run `wf_watchdog_status.py`, which is not in the repository, so today they always print "Watchdog status script not found". Is the script to be added or the commands removed?
- The service script loads the saved monitors but never marks them running, and its loop checks only running monitors, so it checks nothing; its `status` always says Stopped. The wrapper script calls a `stop` command the service script does not have, and the launchd and systemd files point at `/opt/workflow`; nothing installs them. Is the service meant to be offered? It is not specified here.
- A Slack channel monitor exists in the code but no command makes one, and it records the newest message before looking for new ones, so it would report nothing. Is it meant to be offered?
- The wf-tools `get_action_types` tool and the descriptions in `wf action list` cover 7 of the 13 types. Should the other six be described?
- The top-level `README.md` and `INTEGRATION_SUCCESS.md` describe monitors configured through a `background_workflow.py` script with script, webhook and command hooks. That script is not in the repository, and nothing here is taken from it. Are those documents to be brought up to date?

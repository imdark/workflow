# monitors-and-actions Specification

## Purpose
A monitor checks something again and again (a folder, a pull request, a URL, the output of a wf command) and, when what it sees changes, runs something: a shell command, or one or more actions. An action is a named, typed step wf knows how to run, such as a shell command, a deploy, or a mark that keeps the machine awake. Monitors are run from `wf monitor`; the same action types are what an automation written as actions runs. This spec covers the monitor commands, what counts as a change, what an action is given, and the action types.

## Requirements

### Requirement: Named monitors are saved in ~/.wf_monitor_config.json

A monitor added with `--name` SHALL be saved in `~/.wf_monitor_config.json` under `monitors.<name>` with a `type` (`file`, `github_pr`, `github_pr_comment`, `github_comment`, `api` or `cli_action`) and its settings: under `config`, or beside `type` when the monitor runs actions. Unless `--no-start` is given, the command SHALL then start every loaded monitor; with `--no-start` it prints "Monitor '<name>' added. Use 'wf monitor start' to begin monitoring."

#### Scenario: a named monitor of a wf command

- **WHEN** `wf monitor add action "status" --name st --no-start` is run
- **THEN** it prints "Added CLI action monitor 'st' for command 'wf status'", the file's `monitors.st` has `type: cli_action` and `config.action_command: status`, and nothing is checked yet

#### Scenario: a named monitor that runs actions

- **WHEN** `wf monitor add github-comment acme/app#12 --name c12 --notify --no-start` is run
- **THEN** the file's `monitors.c12` has `type: github_comment` and, beside it, `name`, `owner`, `repo`, `pr_number` and `actions`

### Requirement: A named file monitor needs a path that exists

`wf monitor add file <path> --name <name>` SHALL refuse a path that does not exist: it prints "Path '<path>' does not exist", saves nothing and starts nothing. Without `--name` the path is not checked: a folder that does not exist is watched and nothing is reported for it.

#### Scenario: a folder that is not there

- **WHEN** `wf monitor add file ./nope --name n` is run and `./nope` does not exist
- **THEN** it prints "Path './nope' does not exist" and the monitor file is unchanged

### Requirement: The monitor file's interval stands in for an interval of 0

The monitor file SHALL hold `interval`, 30 when wf first writes the file. When named monitors are started with `--interval 0`, wf SHALL check every `interval` seconds of the file, or every 2 seconds when the file has no `interval`. Any other `--interval` is used as given, and a monitor with no name never reads the file's value.

#### Scenario: an interval of 0

- **WHEN** the file holds one monitor that can be loaded and `interval: 30`, and `wf monitor start --interval 0` is run
- **THEN** it prints "Starting monitoring (interval: 30s)" and checks every 30 seconds

### Requirement: A named PR monitor with a shell command saves the GitHub token

`wf monitor add github --name` and `wf monitor add github-comment --name --action` SHALL copy `github.token` from wf's config, when there is one, into the saved entry as `config.github_token` in plain text, and print "Using GitHub token from workflow config". A monitor saved with actions SHALL NOT hold the token: it is read from wf's config each time the monitor is made.

#### Scenario: a token in wf's config

- **WHEN** wf's config has `github.token` and `wf monitor add github acme/app#12 --name pr12 --no-start` is run
- **THEN** the file's `monitors.pr12.config` has `owner`, `repo`, `pr_number`, `action` and `github_token`

### Requirement: A monitor with no name is not saved

`wf monitor add file|github|github-comment|api|action` without `--name` SHALL save nothing. It SHALL check every `--interval` seconds (default 2; 30 for `action`) until `--duration` seconds have passed ("Ephemeral monitor stopped after <n> seconds") or Ctrl-C ("Ephemeral monitor stopped by user"), and print "[<label>] Change detected: <type>" for each change. The label is `ephemeral-` and `file`, `github`, `github-comment`, `api` or `action`. With `--no-start` it checks nothing.

#### Scenario: a folder watched for ten seconds

- **WHEN** `wf monitor add file ./build --duration 10 --action "echo changed"` is run
- **THEN** it prints "Starting ephemeral monitor (interval: 2s)" and "Will run for 10 seconds", the folder is checked every 2 seconds, the output ends with "Ephemeral monitor stopped after 10 seconds", and the monitor file is unchanged

### Requirement: A file monitor reports files created, modified and deleted

A file monitor SHALL walk its folder and every folder below it, leaving out folders whose name starts with `.` or is `node_modules`, `__pycache__`, `venv` or `env`, and files whose name starts with `.`. Against what it saw at the check before, it SHALL report `created` for a new path, `modified` for a path whose modification time or size differs, and `deleted` for a path that is gone, each with the path, and the size in bytes except for a deleted file.

#### Scenario: a file grows

- **WHEN** a file the monitor has seen is appended to between two checks
- **THEN** the second check reports one `modified` change with the file's path and new size

#### Scenario: a hidden folder

- **WHEN** a file is added under `.git` inside the watched folder
- **THEN** no change is reported

### Requirement: Only a named file monitor starts from a quiet baseline

When named monitors start, a file monitor SHALL first record the files present without reporting them. Every other kind of monitor, and every monitor with no name, SHALL report what it sees at its first check as a change.

#### Scenario: a named folder with files in it

- **WHEN** a named file monitor starts on a folder that holds 3 files and nothing changes
- **THEN** nothing is reported

#### Scenario: a one-off folder with files in it

- **WHEN** `wf monitor add file ./build` starts on a folder that holds 3 files
- **THEN** the first check prints "[ephemeral-file] Change detected: created" three times

#### Scenario: a one-off API monitor

- **WHEN** `wf monitor add api <url>` starts and the URL answers with JSON
- **THEN** the first check reports a `data_change`

### Requirement: A pull request is named as owner/repo#number

The monitor commands that take a pull request SHALL accept it as `<owner>/<repo>#<number>`. Text without both `/` and `#` SHALL print "Invalid PR identifier format. Use: owner/repo#123". A number that is not a whole number SHALL print "Invalid PR number: <text>" from `wf monitor add github` and `wf monitor add github-comment`, and "Invalid PR number" from `wf monitor action add-github`. In each case nothing is added or run.

#### Scenario: a missing number sign

- **WHEN** `wf monitor add github acme/app` is run
- **THEN** it prints "Invalid PR identifier format. Use: owner/repo#123" and no monitor is added

#### Scenario: a number that is a word

- **WHEN** `wf monitor add github acme/app#twelve` is run
- **THEN** it prints "Invalid PR number: twelve" and no monitor is added

### Requirement: A GitHub PR monitor reports a new commit

`wf monitor add github <pr>` SHALL make a monitor that requests the GitHub API's `/repos/<owner>/<repo>/pulls/<number>/commits` with `per_page=5&sort=created&direction=desc`, a 10 second limit, and wf's `github.token` as an `Authorization: token` header when set. When the answer's first commit is not the one seen before, it SHALL report `new_commit` with the 7-character hash, author name and message. A status other than 200 SHALL be reported as the error "GitHub API error: <status>".

#### Scenario: the API refuses

- **WHEN** the API answers 404
- **THEN** the check reports an error change with the message "GitHub API error: 404"

### Requirement: A GitHub comment monitor reports a new comment

`wf monitor add github-comment <pr>` SHALL make a monitor that requests `/repos/<owner>/<repo>/issues/<number>/comments` from the GitHub API with `per_page=10&sort=created&direction=desc`, and the same token header and limit as the commit monitor. When the answer's first comment is not the one seen before, it SHALL report `new_comment` with the comment's id, its author's login, its body and its URL. A status other than 200 SHALL be reported as an error "GitHub API error: <status>".

#### Scenario: the first check

- **WHEN** the monitor starts and the pull request has comments
- **THEN** the first check reports one `new_comment`, for the first comment of the answer

### Requirement: A GitHub comment monitor needs something to run

`wf monitor add github-comment` SHALL need at least one of `--notify`, `--ai-console`, `--terminal` or `--action`; with none it SHALL print "No actions specified. Use --notify, --ai-console, --terminal, or --action" and add nothing. The first three attach actions of type `notification` (with `--notification-title` and `--notification-message` as its `title` and `message`), `open_ai_console` and `open_terminal`; `--action` is a shell command, used only when none of the three is given.

#### Scenario: nothing to run

- **WHEN** `wf monitor add github-comment acme/app#12` is run with no action option
- **THEN** it prints "No actions specified" and nothing is added or run

### Requirement: An API monitor reports changed JSON

`wf monitor add api <url>` SHALL make a monitor that requests the URL with GET and a 10 second limit, reads the answer as JSON, and reports `data_change` with the data when it differs from the data of the check before. A status other than 200 SHALL be reported as an error "API error: <status>".

#### Scenario: the same answer twice

- **WHEN** the URL answers with the same JSON at two checks in a row
- **THEN** the second check reports nothing

### Requirement: An action monitor reports changed output of a wf command

`wf monitor add action "<words>"` SHALL make a monitor that runs `wf` with the words, split at spaces, at each check with a 30 second limit, and reports `cli_action_change` with the old and new output when the output differs from the check before. An exit code other than 0 SHALL be reported as the error "CLI action error: <error output>", or "CLI action error: Command failed with return code <n>" with no error output, and a run past the limit as "CLI action timeout: <words>".

#### Scenario: a status that changes

- **WHEN** a monitor of `status` has seen one output of `wf status` and the next check gets another
- **THEN** that check reports one `cli_action_change` with the old output and the new one

#### Scenario: a command that fails without a word

- **WHEN** the watched command exits 2 and writes nothing to its error output
- **THEN** the check reports an error change with the message "CLI action error: Command failed with return code 2"

### Requirement: A one-off action monitor prints the new output

For each `cli_action_change`, a monitor with no name SHALL print "CLI output changed:" and the first 10 lines of the new output, then "... (<n> more lines)" when there are more. When the new output is empty it SHALL print "No output available".

#### Scenario: a long status

- **WHEN** `wf monitor add action "status"` runs and `wf status` prints 14 lines that differ from the check before
- **THEN** it prints "[ephemeral-action] Change detected: cli_action_change", "CLI output changed:", the first 10 lines and "... (4 more lines)"

### Requirement: A failed check is a change of type error

When a check fails (the request fails or its answer is not JSON, the wf command fails), the monitor SHALL NOT stop. It SHALL report a change of type `error` with a message, and run the monitor's shell command or actions for it as for any other change. A monitor with no name and nothing to run SHALL print "[<label>] Error: <message>". A file monitor's folder that is gone or cannot be read is not an error: the files it held are reported as `deleted`.

#### Scenario: the network is down

- **WHEN** an API monitor's request cannot connect
- **THEN** an error change is reported, and the monitor checks again at the next interval

#### Scenario: the watched folder is removed

- **WHEN** a file monitor has seen 2 files and its folder is deleted
- **THEN** the next check reports 2 `deleted` changes and no error

### Requirement: A named monitor's shell command gets the change in its environment

For each change of a named monitor that has a shell command (`--action`), wf SHALL run the command through the shell with a 30 second limit and `MONITOR_CHANGE_TYPE`, `MONITOR_NAME`, `MONITOR_TIMESTAMP` and `MONITOR_LOG_MESSAGE` set; for a file change also `MONITOR_FILE_PATH` and `MONITOR_FILE_SIZE`; for a commit `MONITOR_COMMIT_AUTHOR`, `MONITOR_COMMIT_MESSAGE` and `MONITOR_COMMIT_SHA`; for an API change `MONITOR_API_NAME` and `MONITOR_API_DATA`; for an error `MONITOR_ERROR_MESSAGE`.

#### Scenario: a created file

- **WHEN** the named monitor `docs` has the command `echo $MONITOR_CHANGE_TYPE $MONITOR_FILE_PATH` and the file `a.md` is created
- **THEN** the command runs with `MONITOR_NAME` "docs", and the log gets "[docs] Action output: created" followed by the file's path

### Requirement: A changed wf command gives the shell command its output

For a `cli_action_change`, the shell command of a monitor, named or not, SHALL get `MONITOR_CLI_COMMAND` (the watched words), `MONITOR_CLI_OUTPUT` and `MONITOR_CLI_TIMESTAMP`. When the watched words hold `status`, it SHALL also get `MONITOR_STATUS_OUTPUT` and, from the first output line that holds "Task Key:", `MONITOR_TASK_KEY` (the text after it).

#### Scenario: the status command

- **WHEN** a monitor of `status` has the command `echo "$MONITOR_CLI_COMMAND $MONITOR_TASK_KEY"` and the status output changes to one that holds "Task Key: APP-7"
- **THEN** the command prints "status APP-7"

### Requirement: A one-off monitor's shell command gets only the general variables

For a monitor with no name, the shell command SHALL get `MONITOR_CHANGE_TYPE`, `MONITOR_NAME` (the label), `MONITOR_TIMESTAMP` and `MONITOR_LOG_MESSAGE` ("CLI action change detected: <type>" for every kind), and the variables of a changed wf command, and no file, commit, API or error variable. wf SHALL print "Action output: <output>" when the command exits 0 with output, "Action executed: <command>" when it has none, and "Action failed: <command>" otherwise.

#### Scenario: a one-off folder monitor

- **WHEN** `wf monitor add file ./build --action 'echo "$MONITOR_CHANGE_TYPE:$MONITOR_FILE_PATH"'` sees a new file
- **THEN** the output holds "[ephemeral-file] Action output: created:" with no path after it

### Requirement: A named monitor prints and logs each change

For a named monitor wf SHALL print, and append to `~/.wf/logs/monitor.log`, one line per change: "[<name>] Created: <path> (<size>)", "[<name>] Modified: <path> (<size>)", "[<name>] Deleted: <path>", "[<name>] New commit by <author>: <message> (<hash>)", "[<name>] API data changed for <name>" or "[<name>] Error: <message>". On screen the commit message is its first 50 characters and then "...". A new comment and a changed wf command get no such line.

#### Scenario: a new file

- **WHEN** the named monitor `docs` sees a new 12-byte file `a.md`
- **THEN** it prints "[docs] Created: <path of a.md> (12.0B)" and the log file gets the same line

#### Scenario: a short commit message

- **WHEN** the named monitor `pr12` sees a commit by "dev" with the message "Fix build" and the hash `abc1234`
- **THEN** it prints "[pr12] New commit by dev: Fix build... (abc1234)" and the log gets "[pr12] New commit by dev: Fix build (abc1234)"

### Requirement: The log notes every change of a named monitor

For every change of a named monitor, of any type and with or without something to run, wf SHALL append "[<name>] Change detected: <type> - executing action" to `~/.wf/logs/monitor.log`. Each log line starts with the time, the logger name `workflow_monitor` and the level, joined by " - ".

#### Scenario: a comment with nothing printed

- **WHEN** a named comment monitor reports a `new_comment`
- **THEN** nothing is printed for the change itself, and the log gets "[<name>] Change detected: new_comment - executing action"

### Requirement: A named monitor prints and logs how its command or action went

After each shell command or action of a named monitor, wf SHALL print "[<name>] Action executed: <command or action id>" on success, or "[<name>] Action failed: <command or action id>" with "Error: <error>" under it when there is one. The log gets "[<name>] Action executed successfully: <id>" (with "[<name>] Action output: <output>" after it) or "[<name>] Action failed: <id> - <error>". A shell command stopped at its 30 second limit SHALL be printed as "[<name>] Action timeout: <command>".

#### Scenario: a command that fails

- **WHEN** the named monitor `docs` has the command `exit 1` and a file changes
- **THEN** it prints "[docs] Action failed: exit 1" with no "Error:" line, as the command wrote no error output

### Requirement: A monitor can run a list of actions for each change

A monitor whose settings have an `actions` list SHALL run its entries in order for each change, in place of a shell command. A text entry is the id of an action already made in this process; an unknown id is skipped with the warning "Action '<id>' not found" in the log. A mapping with `id` and `type` SHALL be made into an action on first use and run with the change's values and the mapping's own fields, the mapping's fields winning. A mapping without `id` or `type` is skipped.

#### Scenario: a command action on each commit

- **WHEN** a saved `github_pr` monitor has `actions: [{id: note, type: custom_command, command: "echo seen"}]` and a new commit is reported
- **THEN** the action `note` runs `echo seen`, and "Action executed: note" is printed

### Requirement: An action run by a monitor is given the change

An action run for a change SHALL be given `monitor_change_type`, `monitor_name`, `monitor_timestamp`, `monitor_log_message` and `change_data` (the whole change). It SHALL also get, for a file change, `file_path` and `file_size`; for a commit, `commit_author`, `commit_message` and `commit_sha`; for an API change, `api_name` and `api_data`; for a comment, `comment_author`, `comment_body`, `comment_url`, `comment_id`, `comment_created_at` and `url`; for an error, `error_message`.

#### Scenario: a new commit

- **WHEN** a commit by the author "dev" with the message "Fix build" and the hash `abc1234` is reported
- **THEN** the action gets `monitor_change_type` "new_commit", `commit_author` "dev", `commit_message` "Fix build" and `commit_sha` "abc1234"

### Requirement: --action on a one-off action monitor can name an action type

For `wf monitor add action "<words>"` with no name, an `--action` value that is the name of an action type SHALL make the monitor run one action of that type, with the id `ephemeral_<type>`, the `title` "CLI Action Change Detected" and the `message` "Command: <words>", and print "Created action config". Any other value SHALL be run as a shell command, after "Created legacy action config". With `--name`, the `--action` value is always a shell command.

#### Scenario: a shell command

- **WHEN** `wf monitor add action "status" --action "say changed"` is run
- **THEN** it prints "Created legacy action config" and `say changed` runs for each change

#### Scenario: an action type

- **WHEN** `wf monitor add action "status" --action custom_command` is run
- **THEN** it prints "Created action config" with one action whose id is `ephemeral_custom_command` and whose message is "Command: status"

### Requirement: wf monitor action add-github saves a PR monitor that runs actions

`wf monitor action add-github <pr> --name <name>` SHALL save a `github_pr` monitor with `owner`, `repo`, `pr_number` and `actions`: `<name>_notification` (type `notification`) for `--notify`, `<name>_ai_console` (`open_ai_console`) for `--ai-console`, `<name>_terminal` (`open_terminal`) for `--terminal`. With none of the three it SHALL print "No actions specified. Use --notify, --ai-console, or --terminal" and save nothing. Unless `--no-start` is given it then starts monitoring.

#### Scenario: an AI console on each push

- **WHEN** `wf monitor action add-github acme/app#12 --name pr12 --ai-console --no-start` is run
- **THEN** the file's `monitors.pr12` has `type: github_pr`, `pr_number: 12` and one action `pr12_ai_console` of type `open_ai_console`

### Requirement: wf monitor start checks every loaded monitor

`wf monitor start` SHALL check every monitor it loaded, each `--interval` seconds (default 30), until `--duration` seconds have passed (then "Monitoring stopped after <n> seconds") or Ctrl-C ("Monitoring stopped by user"). With no monitor it SHALL print "No monitors configured. Use 'wf monitor add-*' commands to add monitors." With `--list-only` it SHALL only list the monitors.

#### Scenario: nothing saved

- **WHEN** `wf monitor start` is run and no monitor is saved
- **THEN** it prints "No monitors configured" and returns

### Requirement: Later commands load the saved monitors they can read

`wf monitor add`, `list`, `remove`, `start` and `action add-github` SHALL first load the saved monitors: `cli_action` entries whose settings are under `config`, and `github_pr`, `github_pr_comment`, `api` and `file` entries whose settings are beside `type` (a `file` entry only when its path exists). They print "Loaded <n> saved monitors" when at least one is loaded. A `github_comment` entry SHALL NOT be loaded: it runs only in the command that added it, and no later command knows it.

#### Scenario: a monitor from an earlier command

- **WHEN** `wf monitor add action "status" --name st --no-start` was run earlier and `wf monitor list` is run
- **THEN** it prints "Loaded 1 saved monitors" and the table has a row for `st`

#### Scenario: a comment monitor from an earlier command

- **WHEN** `wf monitor add github-comment acme/app#12 --name c12 --notify --no-start` was run earlier and `wf monitor remove c12` is run
- **THEN** it prints "Monitor 'c12' not found" and the entry stays in the file

### Requirement: wf monitor list and remove show and delete monitors

`wf monitor list` SHALL print a table "Configured Monitors" with each loaded monitor's name, kind ("File", "GitHubPR", "GitHubPRComment", "API" or "CLIAction"), target (a file monitor's folder, a commit monitor's pull request, an API monitor's URL; empty for the other kinds) and status ("Active" or "Inactive"), or "No monitors configured". `wf monitor remove <name>` SHALL delete a loaded monitor from the file and print "Removed monitor '<name>'", or print "Monitor '<name>' not found".

#### Scenario: an unknown name

- **WHEN** `wf monitor remove nope` is run and no monitor has that name
- **THEN** it prints "Monitor 'nope' not found" and the file is unchanged

### Requirement: wf monitor logs shows, follows or clears the log

`wf monitor logs` SHALL print the last `--lines` lines (default 50) of `~/.wf/logs/monitor.log` under "Monitor logs (<shown> of <all> lines):", without the time and logger name on info and error lines. `--follow` (`-f`) SHALL follow the file until Ctrl-C. `--clear` SHALL delete the file and print "Monitor logs cleared", or "No monitor logs to clear". With no file it SHALL print "No monitor logs found. Start monitoring first."

#### Scenario: no log yet

- **WHEN** `wf monitor logs` is run and the log file does not exist
- **THEN** it prints "No monitor logs found. Start monitoring first."

### Requirement: wf monitor env-vars lists the variables a shell command can use

`wf monitor env-vars` SHALL print the names of the environment variables a monitor's shell command can get, grouped as general, file, GitHub, API, CLI action and error variables, each with a one-line meaning, and three example commands.

#### Scenario: the list

- **WHEN** `wf monitor env-vars` is run
- **THEN** the output holds `MONITOR_NAME`, `MONITOR_FILE_PATH`, `MONITOR_COMMIT_SHA`, `MONITOR_API_DATA`, `MONITOR_CLI_OUTPUT` and `MONITOR_ERROR_MESSAGE`

### Requirement: wf monitor status runs a status script from wf's checkout

`wf monitor status` and `wf monitor watchdog-status` SHALL run the script `wf_watchdog_status.py` at the top of wf's own checkout and let it print. When that file is not there they SHALL print "Watchdog status script not found" and "Expected at: <path>" and change nothing.

#### Scenario: no script

- **WHEN** `wf monitor status` is run and wf's checkout has no `wf_watchdog_status.py`
- **THEN** it prints "Watchdog status script not found" and the path it looked at

### Requirement: wf knows a fixed set of action types

The action types SHALL be `notification`, `start_task`, `finish_task`, `open_ai_console`, `open_terminal`, `custom_command`, `alias`, `browser_open`, `browser_click`, `browser_type`, `github_comment_lookup`, `cloud_deploy` and `keep_awake`. `wf action list` and `wf monitor action list` SHALL print these names and then the actions made so far in this process, or that none is registered.

#### Scenario: the list of types

- **WHEN** `wf action list` is run
- **THEN** the output holds all thirteen names, among them `custom_command`, `cloud_deploy` and `keep_awake`

### Requirement: An action is made from settings that have an id and a type

wf SHALL make an action from a mapping only when it has `id` and `type`, the type is one wf knows, and the type's required fields are present: `title` for `notification`, `task_key` for `start_task`, `command` for `custom_command`, a non-empty `alias_config.actions` for `alias`, and `owner`, `repo` and `pr_number` for `github_comment_lookup`. The other types need no field. Otherwise wf SHALL refuse. An action refused for a missing field stays known by its id, and a later change runs it.

#### Scenario: a command with no command

- **WHEN** a monitor's `actions` entry is `{id: x, type: custom_command}` and a change is reported
- **THEN** no action runs for the entry, and the log holds "Could not create action 'x'"

#### Scenario: the same entry at the next change

- **WHEN** the same monitor reports a second change in the same run
- **THEN** the action `x` runs and fails, and "Action failed: x" and "Error: command is required" are printed

### Requirement: wf action test runs one action type by hand

`wf action test <type>` and `wf monitor action test <type>` SHALL run an action of the type with the JSON object given by `--context` (default `{}`) and print "Action executed successfully", with "Output: <output>" when the result has one, or "Action failed" with the error. An unknown type SHALL print "Unknown action type: <type>" and the known types, and text that is not JSON "Invalid JSON context"; neither runs anything. For `notification`, `wf action test` takes `--title` and `--message`.

#### Scenario: a command

- **WHEN** `wf action test custom_command --context '{"command": "echo hi"}'` is run
- **THEN** it prints "Action executed successfully" and "Output: hi"

#### Scenario: a type that does not exist

- **WHEN** `wf action test nope` is run
- **THEN** it prints "Unknown action type: nope" and runs nothing

### Requirement: custom_command runs a shell command

An action of type `custom_command` SHALL run its `command` through the shell with no time limit, in `working_dir` when given, with the `environment` mapping added to the environment. Its result SHALL hold `success` (exit code 0), `return_code`, `stdout`, `stderr` and `command`. With no `command` it SHALL fail with the error "command is required".

#### Scenario: a failing command

- **WHEN** the action runs with `command: "echo oops >&2; exit 3"`
- **THEN** the result has `success` false, `return_code` 3 and a `stderr` that holds "oops"

### Requirement: alias runs a list of actions in order

An action of type `alias` SHALL run the entries of `alias_config.actions` in order: a text entry is the id of an action already made; a mapping is made into an action when no action has its `id`, and runs with its fields laid over the alias's. It SHALL stop after a step that fails unless `alias_config.stop_on_failure` is false. With no `alias_config` or no actions it SHALL fail.

#### Scenario: nothing to run

- **WHEN** the alias runs with no `alias_config`, or with one whose `actions` is empty
- **THEN** it fails with "alias_config is required", or with "alias must have actions"

#### Scenario: two commands

- **WHEN** the alias's actions are two `custom_command` mappings, `a` running `echo one` and `b` running `echo two`
- **THEN** the result has `steps_executed` 2, and `results` holds step 1 for `a` and step 2 for `b`

### Requirement: An alias fails only when a step cannot be found or made

The result of an `alias` action SHALL hold `alias`, `steps_executed`, `results` (one entry for each step tried, with `step` and, when the entry names an id, `action_id`) and `success`. `success` SHALL be false only when a step's action could not be found or made; a step that runs and fails leaves it true.

#### Scenario: an id nobody made

- **WHEN** the alias's actions are the text `missing`
- **THEN** the result has `success` false and a step with the error "Action 'missing' not found"

#### Scenario: a step that runs and fails

- **WHEN** the alias's only action is a `custom_command` mapping that runs `exit 1`
- **THEN** the result has `steps_executed` 1, the step has `success` false, and the alias's own `success` is true

### Requirement: github_comment_lookup reads a pull request's comments through gh

An action of type `github_comment_lookup` SHALL run `gh pr view <pr_number> --repo <owner>/<repo> --json comments` and give a result with `success` true, `comments` and `count`. When `gh` exits with an error or its output is not JSON, `success` stays true and the comments SHALL be an empty list; when `gh` cannot be started the action fails. Without `owner`, `repo` or `pr_number` it SHALL fail with "owner, repo, and pr_number are required".

#### Scenario: no repository given

- **WHEN** the action runs with only `pr_number: 12`
- **THEN** the result has `success` false and the error "owner, repo, and pr_number are required"

### Requirement: keep_awake marks an agent job so its run keeps the machine awake

An action of type `keep_awake` SHALL take the agent job from `job`, an object with an `id` or the id as text, create an empty file `keep-awake` in the job's folder `~/.wf/agent-jobs/<id>`, print "This Mac stays awake while job <id> runs here" and give the result `success` true and `job` (the id). With no job, or an id that is empty, holds `/` or starts with `.`, it SHALL create nothing and fail with "no agent job to keep awake for (run it from a prestart hook, or give job: <id>)".

#### Scenario: a prestart automation

- **WHEN** an automation whose code is one `keep_awake` action with the id `awake` runs with the input `hook: prestart` and `job: {id: job-1, title: x}`
- **THEN** the step `awake` has the result `{success: true, job: job-1}` and the folder of `job-1` holds a file `keep-awake`

#### Scenario: no usable job

- **WHEN** the action runs with `job` missing, empty, `../etc`, or an object with no `id`
- **THEN** the result has `success` false and no folder is created

### Requirement: open_ai_console starts an AI session for the current task

An action of type `open_ai_console` SHALL start wf's AI session for the current task in the process that runs the action, and when the session ends give the result `success` true, `task_key` and `action` "ai_console_opened". With no current task it SHALL start nothing, and the result's `task_key` is "no-task".

#### Scenario: no current task

- **WHEN** the action runs and wf has no current task
- **THEN** it prints "No current task set. Use 'wf start' to begin a task." and the result has `success` true and `task_key` "no-task"

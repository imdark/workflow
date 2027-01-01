# aliases-hooks-variables Specification

## Purpose
Three small ways a person shapes wf to their own habits. An alias is a named shell command that wf runs, optionally a different one per repository. A hook is a shell action that runs after a command wf was asked to run, and can chain to another hook on success or failure. A variable is a `{name}` placeholder that wf fills in from a command, a fixed value, the task tracker or a built-in, with a cache. Aliases live in `~/.wf/aliases.yaml`, hooks in `~/.wf/hooks.yaml`, and variables under `variables` in `~/.wf/config.yaml`.

## Requirements

### Requirement: Aliases are saved by name in ~/.wf/aliases.yaml

`wf alias add <name> <command>` SHALL save the alias in `~/.wf/aliases.yaml` as `<name>: {command, context}`, replacing an alias of the same name, and print "Added alias '<name>': <command>". `wf alias remove-alias <name>` SHALL delete it, or print "Alias '<name>' not found".

#### Scenario: a plain alias

- **WHEN** `wf alias add t "pytest -q"` is run
- **THEN** the file holds `t` with `command: pytest -q` and an empty `context`

### Requirement: An alias can have another command for one repository or file pattern

With `--repo <path>`, `wf alias add` SHALL save the given command under `context.repositories.<path>.command`; with `--file <pattern>`, under `context.files.<pattern>.command`. In both cases it SHALL ask "Base command for other contexts", offering the given command as the default, and save the answer as the alias's `command`.

#### Scenario: a command for one repository

- **WHEN** `wf alias add t "make test" --repo /code/app` is run and the question is answered "pytest -q"
- **THEN** the alias has `command: pytest -q` and `context.repositories` maps `/code/app` to `command: make test`

### Requirement: wf alias add-complex saves several lines as one alias

`wf alias add-complex <name>` SHALL read lines until a line that is `EOF`, and save them, joined by newlines, as the alias's command. When `EOF` is the first line it SHALL save nothing and print "No command provided. Alias creation cancelled." When the input ends before a line `EOF` (Ctrl+D), the command SHALL be aborted and nothing saved.

#### Scenario: two lines

- **WHEN** `wf alias add-complex up` is given the lines `cd api`, `make run` and `EOF`
- **THEN** the alias `up` has the two lines as its command

#### Scenario: the input ends early

- **WHEN** `wf alias add-complex up` is given the line `cd api` and then the input ends
- **THEN** the command is aborted and no alias `up` is saved

### Requirement: wf alias list-aliases and edit show and open the file

`wf alias list-aliases` SHALL print each alias as `<name>: <command>`, with its per-repository and per-file commands under it, or "No aliases configured." `wf alias edit` SHALL create the file when it is missing and open it in the program named by `EDITOR`, else the first of `code`, `vim`, `nano` and `vi` that is installed; with none, or when the editor fails, it SHALL exit 1.

#### Scenario: no editor

- **WHEN** `wf alias edit` is run with `EDITOR` unset on a machine with none of the four editors
- **THEN** it prints "No editor found. Please set the EDITOR environment variable." and exits 1

### Requirement: The repository's command wins in that repository

When an alias with no per-file command is run in a folder whose path starts with a path listed under the alias's `context.repositories`, wf SHALL run that entry's command in place of the alias's own; the first entry that matches is used. The path is compared as text, so `/code/app` also matches `/code/app2`.

#### Scenario: inside and outside the repository

- **WHEN** the alias `t` has `command: pytest -q` and `make test` for `/code/app`
- **THEN** in `/code/app/src` it runs `make test`, and in `/code/other` it runs `pytest -q`

### Requirement: A per-file command runs in every folder

When an alias has entries under `context.files`, wf SHALL run the first entry's command in every folder, whether or not a file there matches the pattern, and in place of both the alias's own command and a repository's command.

#### Scenario: a pattern that matches nothing

- **WHEN** the alias `t` has `command: pytest -q` and `npm test` for the file pattern `package.json`, and it is run in a folder with no `package.json`
- **THEN** it runs `npm test`

### Requirement: Placeholders in an alias are filled in before it runs

Before it runs an alias's command, wf SHALL replace `{REPO_ROOT}` (the git repository of the current folder), `{PWD}` (the current folder), `{HOME}` (the user's home folder) and every other `{name}` that is a wf variable. A placeholder with no value SHALL be left as written. Only when wf's config cannot be read, it SHALL replace `%REPO_ROOT%`, `%PWD%` and `%HOME%` and nothing else.

#### Scenario: the home folder

- **WHEN** the alias's command is `ls {HOME}/notes {unknown_name}` and wf's config can be read
- **THEN** wf runs `ls <the home folder>/notes {unknown_name}`

### Requirement: An alias runs through the shell in the current folder, with the arguments added

wf SHALL add the arguments given after the alias's name to the end of its command, separated by spaces, run the result through the shell in the current folder with the terminal attached, and print "Running: <command>" before and "Command completed successfully" or "Command failed with exit code <n>" after. A command that holds `cd `, `&&` or `;` SHALL run as a bash script that starts in the current folder and stops at the first failing line.

#### Scenario: arguments

- **WHEN** the alias `t` is `pytest -q` and it is run with the arguments `tests/unit -x`
- **THEN** wf runs `pytest -q tests/unit -x` in the current folder

#### Scenario: a failing step in a multi-step alias

- **WHEN** the alias is `cd api && false && echo done`
- **THEN** wf prints "Running complex command", nothing is echoed, and "Command failed with exit code 1" is printed

### Requirement: wf alias run-alias runs an alias and exits with its code

`wf alias run-alias <name> [arguments]` and `wf default-command-handler <name> [arguments]` SHALL run the alias and exit with the command's exit code. An unknown name SHALL exit 1, printing "Alias '<name>' not found" or, for the second command, "Unknown command: <name>".

#### Scenario: an alias that fails

- **WHEN** the alias `x` is `exit 4` and `wf alias run-alias x` is run
- **THEN** the command exits 4

### Requirement: Through the launcher, an alias's name works as a wf command

When wf is started by its launcher and the first argument is the name of an alias, wf SHALL run the alias with the remaining arguments and exit with its code, without looking at its own commands; an alias named like a built-in command therefore takes its place.

#### Scenario: an alias as a command

- **WHEN** the alias `t` exists and `wf t tests/unit` is run through the launcher
- **THEN** the alias runs with the argument `tests/unit`

### Requirement: wf exec-cmd runs an alias or a shell command and then its hooks

`wf exec-cmd <name> [arguments]` SHALL run the alias of that name, or, when there is none, `<name> <arguments>` as a shell command whose output it captures and does not print. Unless `--no-trigger-hooks` is given it SHALL then run every hook the command triggers and print "<n> hook chain(s) executed:" with one line per chain. It SHALL exit with the command's exit code when that is not 0. For an alias, the text hooks are matched against is `alias: <name>`, and hooks get no output.

#### Scenario: a command with one hook

- **WHEN** a hook `note` has the trigger `git status` and `wf exec-cmd git status` is run
- **THEN** `git status` runs, then the hook's action, and the output holds "1 hook chain(s) executed:"

#### Scenario: hooks turned off

- **WHEN** the same command is run with `--no-trigger-hooks`
- **THEN** no hook runs

### Requirement: Hooks are saved by name in ~/.wf/hooks.yaml

`wf hook add-hook <name> <trigger> <action>` SHALL save the hook in `~/.wf/hooks.yaml` with `trigger`, `action`, `pass_output` (true unless `--no-pass-output`) and `output_var` (`--output-var`, else the name in upper case followed by `_OUTPUT`), and `success_hook`, `fail_hook` and `condition` when `--success`, `--fail` and `--condition` are given. A name already in use SHALL be refused with "Hook '<name>' already exists. Use 'wf hook remove' first."

#### Scenario: a new hook

- **WHEN** `wf hook add-hook notify "make build" "say done" --fail alarm` is run
- **THEN** the file holds `notify` with that trigger and action, `pass_output: true`, `output_var: NOTIFY_OUTPUT` and `fail_hook: alarm`

#### Scenario: the same name again

- **WHEN** a hook named `notify` exists and `add-hook notify` is run again
- **THEN** the file is unchanged and the output holds "already exists"

### Requirement: wf hook lists, removes and tests hooks

`wf hook list-hooks` SHALL print each hook with its trigger, action, and its condition, success hook, fail hook and output variable when set, or "No hooks configured." `wf hook remove-hook <name>` SHALL delete the hook or print "Hook '<name>' not found". `wf hook test-trigger <command>` SHALL print the hooks the command would trigger with their actions, running none, or "No hooks would be triggered by: <command>".

#### Scenario: a dry look

- **WHEN** `notify` has the trigger `make build` and `wf hook test-trigger "make build"` is run
- **THEN** the output holds "notify: say done" and the action does not run

### Requirement: A hook is triggered when its trigger and the command contain one another

A hook SHALL be triggered by a command when the hook's `trigger` text is part of the command text, or the command text is part of the trigger. Every hook that matches SHALL run, in the file's order.

#### Scenario: a longer command, and a shorter one

- **WHEN** a hook's trigger is `git push`
- **THEN** it is triggered by `git push origin main` and also by `git`, and not by `git pull`

### Requirement: A hook's action runs through the shell with the command's output

wf SHALL run a hook's `action` through the shell in the current folder, with the hook's `environment` added to the environment, and capture its output. When `pass_output` is true and the hook was triggered by a command, the command's output SHALL be in the environment variable named by `output_var` and on the action's standard input. The action succeeds when it exits 0. An action that holds `cd `, `&&` or `;` runs as a bash script, as an alias does.

#### Scenario: the output variable

- **WHEN** `wf exec-cmd echo hello` triggers the hook `note`, whose trigger is `echo` and whose action is `echo got:$NOTE_OUTPUT`
- **THEN** the action prints "got:hello"

### Requirement: A hook with an unmet condition is skipped

When a hook has a `condition`, wf SHALL first replace `$name` and `${name}` in it with the text values it has for the triggering command (`stdout`, `stderr`, `command`, and the output variable), then read it as `<a> == <b>`, `<a> != <b>` or `<a> contains <b>`, and else as true only when it is `true`, `success` or `1`. When it is not met the action SHALL NOT run, and the hook counts as successful with the message "Hook skipped due to condition".

#### Scenario: a condition on the output

- **WHEN** the hook's condition is `$stdout contains error` and the command printed "all good"
- **THEN** the action does not run and the hook's result is successful

### Requirement: A hook hands over to its success or fail hook

After its action, a hook with a `success_hook` (when the action succeeded) or a `fail_hook` (when it failed) SHALL run that hook next, with the action's output as that hook's command output. The result SHALL hold `success` (of the first hook's action), `hook_chain` (each step's hook, command, success, exit code and output), `main_hook`, and `chained_to` when another hook ran.

#### Scenario: a failing action

- **WHEN** the hook `build` has the action `false` and `fail_hook: alarm`, and `alarm`'s action is `echo failed`
- **THEN** the chain has two steps, `build` then `alarm`, `chained_to` is `alarm`, and `success` is false

### Requirement: wf hook run-hook runs one hook by hand

`wf hook run-hook <name>` SHALL run the hook with no command output, print "Hook Chain Results:" and one line per step as `✅` or `❌`, the hook and its command, with the first line of its output or error cut to 80 characters, and exit 1 when the hook's action failed or no hook has that name.

#### Scenario: an unknown hook

- **WHEN** `wf hook run-hook nope` is run and there is no hook `nope`
- **THEN** it exits 1

### Requirement: A hook's shell command replaces what wf cd runs after changing folder

A hook that has `shell_cmd` (set by editing the file) and whose trigger matches `wf cd` SHALL add that command to what `wf cd` runs in the person's shell after it changes folder, in place of wf's own screen clear and "Changed to" line. `$repo_path`, `$repo_name` and `$project` (also as `${...}`) in it SHALL be replaced. A hook with `folder` SHALL apply only when that text is part of the repository folder's name.

#### Scenario: one repository only

- **WHEN** a hook has `trigger: wf cd`, `shell_cmd: nvm use` and `folder: web`, and `wf cd` goes to a repository folder named `web-app`, then to one named `api`
- **THEN** the first shell command holds `nvm use` and no `clear`; the second holds `clear`

### Requirement: Text can hold {name} placeholders that wf fills in

Where wf resolves variables in a text, it SHALL replace each `{name}` that has a value with that value and leave every other `{...}` as written. A value given by the caller for that name SHALL win over a cached value, a cached value over a configured variable, and a configured variable over a built-in of the same name.

#### Scenario: one known, one unknown

- **WHEN** `wf variables resolve "by {username} on {no_such}"` is run with no variable configured
- **THEN** the resolved text has the user's name and still holds `{no_such}`

### Requirement: A configured variable takes its value from a command, a fixed value or a type

A variable under `variables.<name>` in the config SHALL get its value from `command` when it has one (run through the shell, its output trimmed), else from `value`, else from `type`. A command that exits with a code other than 0, or runs longer than 30 seconds, SHALL give no value and print a warning.

#### Scenario: a command variable

- **WHEN** the variable `branch` has `command: git branch --show-current` and the text is `on {branch}`
- **THEN** the text becomes `on <the current branch>`

#### Scenario: a failing command

- **WHEN** the variable's command exits 1
- **THEN** wf prints "Command failed: <command>" and the placeholder is left as written

### Requirement: Typed variables read the active sprint from the task backend

A variable with `type: jira_sprint` SHALL be the active sprint's `name`, `id` or `state`, by its `field` (default `name`). One with `type: jira_field` SHALL be the sprint's name, id or state by its `field_name`: `sprint_name`, `sprint_id` or `sprint_state`. The sprint is asked from the configured task backend for `project_key`, else for the configured Linear team or Jira project. With no active sprint, or an error, the variable SHALL have no value.

#### Scenario: the sprint's name

- **WHEN** `active_sprint` has `type: jira_sprint` and `field: name`, and the backend's active sprint is "Sprint 12"
- **THEN** `{active_sprint}` becomes "Sprint 12"

### Requirement: Four names are built in

When no variable of that name is configured, wf SHALL resolve `current_time` to the time in whole seconds since 1970, `current_date` to the date as `YYYY-MM-DD`, `current_datetime` to `YYYY-MM-DD HH:MM:SS`, and `username` to the value of `USER`, else `USERNAME`, else "unknown".

#### Scenario: today

- **WHEN** the text `{current_date}` is resolved on 30 December 2026 with no variable of that name configured
- **THEN** it becomes `2026-12-30`

### Requirement: Values of configured variables are cached

wf SHALL keep the value of a configured variable in `~/.wf/state.yaml` under `cached_variables.<name>` with the time it was read, and use it again until `cache.ttl` seconds have passed (default 300). A variable with `cache.enabled: false`, and a built-in, SHALL NOT be cached.

#### Scenario: a second read within five minutes

- **WHEN** a command variable with the default cache is resolved twice within 300 seconds
- **THEN** its command runs once

### Requirement: wf variables add and remove manage the top-level variables

`wf variables add <name>` SHALL save `variables.<name>` at the top level of the config with `command`, `value` and `type` from `--command`, `--value` and `--var-type`, and `cache` as `enabled` (false with `--no-cache-enabled`) and `ttl` (`--cache-ttl`, default 300). `wf variables remove <name>` SHALL delete it and its cached value, or print "Variable '<name>' not found".

#### Scenario: a fixed value

- **WHEN** `wf variables add team --value platform --no-cache-enabled` is run
- **THEN** the config has `variables.team` with `value: platform` and `cache: {enabled: false, ttl: 300}`

### Requirement: wf variables list shows each variable with its current value

`wf variables list` SHALL print a table titled "Configured Variables" with each top-level variable's name, its kind (`Command`, its `type`, or `Static`), its command, type or value with its cache setting, and its current value (`null` when it has none). With no variable it SHALL print "No variables configured".

#### Scenario: nothing configured

- **WHEN** `wf variables list` is run and the config has no `variables`
- **THEN** it prints "No variables configured"

### Requirement: wf variables test, resolve and cache try variables out

`wf variables test <name>` SHALL print the variable's value as "Result: <value>", after dropping its cached value when `--clear-cache` is given. `wf variables resolve <text>` SHALL print the text as given and as resolved. `wf variables cache clear [<name>]` SHALL drop one cached value or all of them; any other action SHALL print "Unknown action: <action>" and exit 1.

#### Scenario: an action that does not exist

- **WHEN** `wf variables cache drop` is run
- **THEN** it prints "Unknown action: drop" and exits 1

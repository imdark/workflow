# wf-tools-mcp Specification

## Purpose
`wf-tools` is the MCP server wf gives to the AI sessions and agent runs it starts. Through it an agent reads the current task, searches what earlier sessions learned, files a task, asks where a pull request or a CI run stands, lists NotesGraph runs, and reads or changes wf's config and hooks, each in one tool call instead of several shell commands. The same run listings are also `wf agent runs` and `wf agent templates`. Every tool answers with text: JSON when there is data, a short line when there is none, and, for the failures a tool expects, a line starting `Error:`.

## Requirements

### Requirement: The server is named wf-tools and speaks MCP on stdio

Running the module `workflow.mcp` with no argument SHALL serve an MCP server named `wf-tools` on standard input and output. It SHALL offer the tools in this spec, the `gale_*` tools, `find_references` and `find_definition`.

#### Scenario: the server is started in a repository folder

- **WHEN** the server's command is run with nothing on standard input
- **THEN** it starts as `wf-tools` and exits without running any file from the folder it was started in

### Requirement: The install argument prints a config entry and serves nothing

Starting the server's module with `install` as its first argument SHALL print `Installing wf-tools MCP server...`, `Add this to your MCP config:` and a JSON object whose `mcpServers.wf-tools` has `command: "python"` and the path of the server's own file as its one argument. It SHALL NOT start the server and SHALL NOT write any config file.

#### Scenario: install is asked for

- **WHEN** the server's module is run with `install`
- **THEN** it prints the two lines and the JSON entry, and exits

### Requirement: wf offers the server run by its own Python

When wf adds the server to a session or a run, the entry SHALL be `type: stdio`, with the Python interpreter wf itself runs on as `command` and arguments that end `-m workflow.mcp`. When the server's module cannot be loaded by that interpreter (its MCP library is missing, for instance), wf SHALL offer no entry.

#### Scenario: the entry for a session

- **WHEN** wf builds the server entry
- **THEN** its `type` is `stdio`, its `command` is the running interpreter, and its arguments after the first are `-m`, `workflow.mcp`

#### Scenario: the server cannot load

- **WHEN** the server's module fails to import
- **THEN** wf has no entry to offer and the session is treated as one without wf-tools

### Requirement: An agent run may call the read-only tools without asking

In an agent run that has the server, wf SHALL allow these tools without asking a person: `mcp__wf-tools__search_task_facts`, `search_past_conversations`, `pr_status`, `pr_list`, `pr_checks`, `ci_runs`, `ci_run`, `pr_review_context`, `ci_workflows`, `agent_runs` and `agent_templates` (each with the `mcp__wf-tools__` prefix). wf SHALL NOT add the server's other tools to that list.

#### Scenario: the pull request readers

- **WHEN** the list of tools allowed without asking is read
- **THEN** it holds `mcp__wf-tools__pr_status`, `pr_list`, `pr_checks`, `ci_runs`, `ci_run` and `pr_review_context`

#### Scenario: runs and workflows

- **WHEN** the list of tools allowed without asking is read
- **THEN** it holds `mcp__wf-tools__ci_workflows`, `agent_runs` and `agent_templates`

### Requirement: get_current_task_info returns the current task

`get_current_task_info` SHALL return JSON with the `key`, `title` and `description` of the task wf has recorded as current in `~/.wf/state.yaml`, or the text `No current task set` when there is none.

#### Scenario: no task is current

- **WHEN** wf has no current task
- **THEN** the tool answers `No current task set`

### Requirement: search_task_facts searches a task's facts from the folder it runs in

`search_task_facts` SHALL take `query` (default empty, which lists every fact of the task), `task_key` (default: the current task; `repo:owner/name` for a repository's facts only) and `limit` (default 20). With a query, it SHALL also search the facts learned from the history of the repository the server's working folder is in. It SHALL return the matching facts as JSON, `No matching facts` when there are none, or `Error: <message>`.

#### Scenario: a fact learned from the repository's history

- **WHEN** the server runs inside a repository whose history was imported, and the tool is called with `query: "crash"` and `task_key: "T-1"`
- **THEN** the first fact returned carries the repository's own key as its `task_key`

### Requirement: search_past_conversations searches captured sessions

`search_past_conversations` SHALL take `query`, `task_key` (optional; without it every task is searched, not only the current one) and `limit` (default 10). It SHALL return JSON hits, each with `session_id`, `role`, `when` and `snippet`, or `No matches for '<query>'` when there are none, or `Error: <message>`.

#### Scenario: nothing matches

- **WHEN** no captured turn matches `query: "uploader"`
- **THEN** the tool answers `No matches for 'uploader'`

### Requirement: Projects and custom fields are listed from the config

`list_configured_projects` SHALL return the `projects` map of `~/.wf/config.yaml` as JSON, or `No projects configured` when it is empty. `get_custom_fields_list` SHALL return the `custom_fields` map as JSON, or `No custom fields configured`.

#### Scenario: no projects

- **WHEN** the config has no `projects`
- **THEN** `list_configured_projects` answers `No projects configured`

### Requirement: Branch tools read a repository's local branches

`list_git_branches` SHALL return the sorted names of the local branches of the repository at `repo_path` (default: the server's working folder) as a JSON list, or `Error: <message>`. `get_current_git_branch` SHALL return the name of the branch checked out there, or `Not in a git repository` when git cannot tell.

#### Scenario: outside a repository

- **WHEN** `get_current_git_branch` is called for a folder that is not in a git repository
- **THEN** it answers `Not in a git repository`

### Requirement: list_assigned_tasks lists at most 20 tasks from the task backend

`list_assigned_tasks` SHALL ask the task backend named by the top-level `task_backend` key of `~/.wf/config.yaml` (default `jira`) for the tasks assigned to the user and return the first 20 as a JSON list of `key`, `title` and `status`, with `Unknown` for a task that carries no status. It reads the global config, not the current project's. A failure SHALL be returned as `Error: <message>`.

#### Scenario: more than 20 tasks are assigned

- **WHEN** the backend returns 25 assigned tasks
- **THEN** the tool returns the first 20

### Requirement: create_task files a task through wf task create

`create_task` SHALL run `wf task create <title> --description <description>`, adding `--project <project>` when a project is given and `--start` when `start` is true, with the `wf` on `PATH` or, without one, wf's own command module. It SHALL wait at most 120 seconds and return the command's output; when the command fails or cannot be run it SHALL return `Error:` and the output or the reason.

#### Scenario: the command fails

- **WHEN** `wf task create` exits with a non-zero code
- **THEN** the tool's answer starts with `Error:` and holds what the command printed

### Requirement: Hook tools read and change the hooks file

`list_hooks` SHALL return the hooks in `~/.wf/hooks.yaml` as JSON, or `No hooks configured`. `add_hook` (`name`, `trigger`, `action`, optional `success_hook`, `fail_hook`, `condition`) SHALL save a new hook and answer `✅ Hook '<name>' added successfully`, or `❌ Hook '<name>' already exists` and change nothing. `remove_hook` SHALL delete a hook and answer `✅ Hook '<name>' removed successfully`, or `❌ Hook '<name>' not found`.

#### Scenario: a name that is taken

- **WHEN** `add_hook` is called with the name of a hook that exists
- **THEN** it answers `❌ Hook '<name>' already exists` and the file is unchanged

### Requirement: execute_hook runs a hook and returns what happened

`execute_hook` SHALL run the named hook's action and the hook it chains to, and return JSON with `success` (whether the first action exited 0), `hook_chain` (one entry per command run), `main_hook`, and `chained_to` when another hook followed. For a name that does not exist it SHALL return JSON with `success: false`, `error: "Hook '<name>' not found"` and an empty `hook_chain`.

#### Scenario: an unknown hook

- **WHEN** `execute_hook` is called with a name that has no hook
- **THEN** the JSON has `success: false` and `error: "Hook '<name>' not found"`

### Requirement: execute_hook skips a hook whose condition is not met

When the named hook has a `condition` that does not hold, `execute_hook` SHALL run nothing and return JSON with `success: true`, `message: "Hook skipped due to condition"` and a `hook_chain` of one entry whose `output` is `Condition not met, skipping hook`. The tool passes no earlier command's output, so the condition is judged on its own text.

#### Scenario: a condition that is false

- **WHEN** `execute_hook` is called for a hook whose condition is `a == b`
- **THEN** the hook's action does not run and the JSON has `success: true` and `message: "Hook skipped due to condition"`

### Requirement: Action tools report the server's own actions and a fixed list of types

`list_actions` SHALL return the actions registered in the server's own process as a JSON list of `action_id` and `type`, or `No actions registered`. `get_action_types` SHALL return a fixed JSON map describing `notification`, `start_task`, `finish_task`, `open_ai_console`, `open_terminal`, `custom_command` and `alias`.

#### Scenario: a server that was just started

- **WHEN** `list_actions` is the first tool called
- **THEN** it answers `No actions registered`

### Requirement: test_notification sends a desktop notification

`test_notification` SHALL send a desktop notification with `title` (default `Test`) and `message` (default `This is a test`) and answer `✅ Notification sent`, or `❌ Failed: <error>` when the notification reports a failure, or `Error: <message>`.

#### Scenario: defaults

- **WHEN** the tool is called with no arguments and the notification is sent
- **THEN** a notification titled `Test` reading `This is a test` is sent and the answer is `✅ Notification sent`

### Requirement: get_wf_commands returns a fixed command list

`get_wf_commands` SHALL return a fixed JSON map of ten commands and a one-line description each: `wf start <task>`, `wf status`, `wf switch <task>`, `wf ai`, `wf config`, `wf project`, `wf action`, `wf hook`, `wf variables` and `wf repo`.

#### Scenario: the list is asked for

- **WHEN** `get_wf_commands` is called
- **THEN** the JSON has those ten keys

### Requirement: get_config_value reads one top-level config key

`get_config_value` SHALL return the value of the top-level key `key` of `~/.wf/config.yaml` as JSON. It SHALL answer `Key '<key>' not found` when the key is missing or null, and `Error: <message>` when the config cannot be read.

#### Scenario: a missing key

- **WHEN** the config has no key `nope`
- **THEN** the tool answers `Key 'nope' not found`

### Requirement: set_config_value writes one top-level config key

`set_config_value` SHALL set the top-level key `key` of `~/.wf/config.yaml` to `value`, read as JSON when it parses as JSON and kept as a string otherwise, save the file, and answer `✅ Set <key> = <value>`. A failure SHALL be returned as `Error: <message>`.

#### Scenario: a JSON value

- **WHEN** the tool is called with `key: "git_enabled"` and `value: "false"`
- **THEN** the config holds the boolean false under `git_enabled`

### Requirement: lint runs the repository's lint and reports each step

`lint` SHALL take `repo_path`, `all_files` (default false: only the files the branch changed), `fix` (default false) and `base` (default: the remote's default branch). It SHALL return JSON with `ok`, true only when every step is ok, and `steps`. When the lint cannot run (no repository, nothing configured) it SHALL return `Error: <message>`.

#### Scenario: a failing step

- **WHEN** the repository's `wf.yaml` has one lint step named `ts` whose command exits 1, and a `.ts` file changed
- **THEN** the answer has `ok: false` and one step named `ts`

#### Scenario: nothing configured

- **WHEN** the repository has no lint configured
- **THEN** the answer starts with `Error: No lint configured`

### Requirement: Pull request tools answer in JSON or with the error

`pr_status`, `pr_checks`, `pr_review_context` and `pr_list` SHALL each take `repo_path` and an optional `repo` (`owner/name`), and return their answer as JSON or `Error: <message>`. The first three SHALL take `pr` (a number, URL, branch or task key; default: the current branch's pull request), and `pr_checks` also `logs` (default true). `pr_list` SHALL take `state` (`open`, `closed`, `merged` or `all`; default `open`), `mine` (default false), `search` and `limit` (default 30).

#### Scenario: a pull request that is ready

- **WHEN** `pr_status` is called with `repo_path: "/repo"` and `pr: "12"` for a pull request that is ready
- **THEN** the JSON has `number: 12` and `verdict: "ready to merge"`

#### Scenario: no pull request

- **WHEN** `pr_checks` is called and the lookup fails with "no pull requests found"
- **THEN** the answer is `Error: no pull requests found`

### Requirement: CI tools answer in JSON or with the error

`ci_runs`, `ci_run` and `ci_workflows` SHALL each take `repo_path` and an optional `repo` (`owner/name`), and return their answer as JSON or `Error: <message>`. `ci_runs` SHALL take `branch`, `workflow` (a name or file), `commit` and `limit` (default 10). `ci_run` SHALL take `run_id` (a number, as `ci_runs` lists it) and `logs` (default true).

#### Scenario: a lookup that fails

- **WHEN** one of these tools is called and the lookup behind it fails with a message
- **THEN** the answer is `Error: ` followed by that message

### Requirement: Runs are listed with how they went and nothing they were told

`agent_runs` and `wf agent runs` SHALL list the runs of the configured NotesGraph workspace on every device, in the server's order (newest first). Each run SHALL carry `id`, `kind` (`agent` when the server names none), `agent`, `title`, `status`, `device`, `model`, `created_at`, `started_at`, `finished_at`, `seconds`, `steps`, `cost_usd`, `error`, `note` and `continues`. A run's instructions, context, result and an automation's code and secrets SHALL NOT be included.

#### Scenario: a finished run and a failed automation

- **WHEN** the workspace has a run that started at T+5 and finished at T+125 on a note item, and a failed automation with no finish time and no note
- **THEN** the first has `seconds: 120` and its `note` names the document and block, the second has `seconds: null`, `note: null` and `kind: "automation"`, and neither carries its instructions, context or result

### Requirement: Runs are narrowed by status, device, kind, age and agent

`agent_runs` SHALL take `status`, `device`, `kind`, `since`, `agent` and `limit` (default 20); `wf agent runs` SHALL take them as `--status/-s`, `--device/-d`, `--kind/-k`, `--since`, `--agent/-a` and `--limit/-l`. All but `agent` SHALL be sent to the server. For `agent`, wf SHALL read the 200 newest matching runs and keep those whose agent name or title contains the text, ignoring case, up to `limit`.

#### Scenario: filters the server applies

- **WHEN** runs are asked for with device `prod`, status `error`, kind `agent`, since `2026-11-01` and limit 5
- **THEN** the request's query is `device=prod&status=error&kind=agent&since=2026-11-01&limit=5`

#### Scenario: a filter by agent

- **WHEN** runs are asked for with agent `health` and limit 5
- **THEN** wf asks the server for 200 runs and returns only the run whose agent is `Health check`

### Requirement: since takes an age or a date

`since` SHALL accept a whole number followed by `m`, `h`, `d` or `w` (minutes, hours, days, weeks; either case), which wf turns into a UTC time that long ago written as `YYYY-MM-DDTHH:MM:SSZ`, or any other text, sent as given (an ISO date). It counts from when a run ended, so runs still going are left out.

#### Scenario: ages and a date

- **WHEN** `since` is `24h` two days after the epoch, or `2w` fifteen days after it, or `2026-11-01`
- **THEN** the first two become `1970-01-02T00:00:00Z` and the third stays `2026-11-01`

### Requirement: Templates and saved automations are listed together

`agent_templates` and `wf agent templates` SHALL return `templates`, each with `id`, `name`, `description`, `triggers`, `timeout_seconds` and `saved` (true when a saved automation has the same name), and `automations`, each with `id`, `name`, `runtime`, `enabled`, `triggers`, `webhook`, `deployed_to`, `last_run_at`, `next_run_at` and `note`. No code or secrets SHALL be included.

#### Scenario: one saved template, one not

- **WHEN** the server has the templates `nightly` (named like a saved automation) and `fail`, and one automation deployed to `cloud`
- **THEN** the templates read `saved: true` and `saved: false`, the automation reads `deployed_to: ["cloud"]`, and nothing holds a template's code or an automation's secrets

### Requirement: The agents in use are counted from recent runs

The same answer SHALL hold `agents`: one entry for each agent named by the 200 newest agent runs, with `name` (`(unnamed)` for a run with no agent name), `id`, `runs`, `last_run_at` and `last_status` (those of its newest run) and `devices`, the entry with the most runs first. `agents_from_runs` SHALL be the number of runs that were read.

#### Scenario: two agents

- **WHEN** the workspace has three agent runs, two by `do the work` on `laptop` and one by `Health check` on `prod`
- **THEN** `agents` lists `do the work` with `runs: 2` and `devices: ["laptop"]` first, then `Health check` with `runs: 1` and `devices: ["prod"]`

### Requirement: A trigger is shown as one short phrase

In the templates and automations listing, `triggers` SHALL be a list of phrases: `cron <expression>` followed by its time zone when it has one, `every <n> min` for an interval, `on <event>` for an event, and otherwise the trigger's type. A template or automation with no triggers SHALL read `["manual"]`.

#### Scenario: cron, interval and another type

- **WHEN** a template has a cron trigger `0 3 * * *` in `UTC`, an automation has an interval of 30 minutes, and another template has a trigger of type `hook`
- **THEN** they read `cron 0 3 * * * UTC`, `every 30 min` and `hook`

### Requirement: wf agent runs prints one line per run, or JSON

`wf agent runs` SHALL print JSON with `--json`. Without it, a run's line SHALL be a mark (`✓` done, `✗` error, `…` running, `·` queued, `–` cancelled, `?` otherwise), the first 8 characters of its id, its title or agent, then status, device, creation time (`MM-DD HH:MM`, local), duration (seconds below 90, else whole minutes), cost to the cent and `automation`, where they apply, joined by ` · `. No runs SHALL print `No runs.`

#### Scenario: a finished run with a cost

- **WHEN** a done run titled `Fix the sidebar` by the agent `do the work` took 120 seconds on `laptop` and cost 0.456
- **THEN** its line starts `✓ a1b2c3d4 Fix the sidebar · done · laptop · ` and holds ` · 2m · $0.46`

#### Scenario: JSON

- **WHEN** `wf agent runs --json --device laptop` is run
- **THEN** the output is a JSON list and the server was asked for `device=laptop`

#### Scenario: nothing to list

- **WHEN** there are no runs to print
- **THEN** the text is `No runs.`

### Requirement: A run's agent and error follow its line

In the text of `wf agent runs`, a line `    agent: <name>` SHALL follow a run that has both a title and an agent name that differ. A run with an error SHALL be followed by the first line of the error, indented four spaces and cut at 160 characters.

#### Scenario: a titled run and a failed one

- **WHEN** a run titled `Fix the sidebar` was made by the agent `do the work`, and another failed with the error `Claude exited 1` followed by a second line
- **THEN** the first is followed by `    agent: do the work` and the second by `    Claude exited 1`

### Requirement: wf agent templates prints three sections, or JSON

`wf agent templates` SHALL print JSON with `--json`. Without it, it SHALL print `Automation templates` (a line per template: `✓` or `·`, name, id in brackets, triggers, and ` · not saved` when it is not), `Saved automations` (`✓` enabled or `–` off, name, runtime, triggers, ` · off`, ` · on <targets>`, then a line with the last and next run and the id) and `Agents (from the last <n> agent runs)`. An empty automations or agents section SHALL read `  none`.

#### Scenario: a saved template, an unsaved one, and an automation that is off

- **WHEN** the listing has the template `Title notes` (`nightly`, saved), the template `Mark tasks FAILED` (`fail`, not saved) and the automation `Title notes` turned off and deployed to `cloud`
- **THEN** the text holds `  ✓ Title notes (nightly) · cron 0 3 * * * UTC`, `  · Mark tasks FAILED (fail) · hook · not saved`, `  – Title notes · node · every 30 min · off · on cloud` and `next never · au-1`

### Requirement: A run listing that cannot be read says why

When no NotesGraph workspace is configured (`deploy.notesgraph.workspace`; the message starts `No NotesGraph workspace configured.`), no NotesGraph token is stored, or NotesGraph refuses, answers with something that is not JSON, or cannot be reached, `agent_runs` and `agent_templates` SHALL return `Error: <message>`, and `wf agent runs` and `wf agent templates` SHALL print `❌ <message>` on standard error and exit with code 2.

#### Scenario: no workspace

- **WHEN** `wf agent runs` is run with no workspace configured
- **THEN** it exits with code 2

### Requirement: wf ai-mcp-config prints a config entry for the server

`wf ai-mcp-config` SHALL print a JSON `mcpServers` entry named `wf-tools` with `command: "python"` and one file path as its argument, where Claude Desktop's config file is on Linux and macOS, and a list of 17 tool names with a line each. It SHALL NOT write any file.

#### Scenario: the config is asked for

- **WHEN** `wf ai-mcp-config` is run
- **THEN** it prints the JSON entry for `wf-tools` and 17 lines that each start `  • ` and name a tool

### Requirement: wf ai-mcp-status says whether the server loads

`wf ai-mcp-status` SHALL try to import the server with the `python` on `PATH`, waiting at most 10 seconds. It SHALL print `✅ MCP server module is installed and working` and `   Server name: wf-tools` when that works, `❌ MCP server module has issues` and `   Error: <what the import printed>` when it fails, and `❌ Error: <reason>` when the check could not be run or ran out of time.

#### Scenario: the server imports

- **WHEN** `wf ai-mcp-status` is run where the server's module loads
- **THEN** it prints `✅ MCP server module is installed and working` and `   Server name: wf-tools`

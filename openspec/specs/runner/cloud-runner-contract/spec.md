# cloud-runner-contract Specification

## Purpose
NotesGraph's cloud runner installs wf into its image and uses four things from it: the `wf agent prepare-task` command, which turns a job into a wf task; the `serve` entry point of `workflow.deploy.terminal_serve`, which serves terminals; a few names it imports from `workflow.deploy.push_guard` and `workflow.deploy.repo_config`; and the layout of `~/.wf/config.yaml` and `~/.wf/state.yaml`, which the NotesGraph server writes. This spec states what wf gives that caller, so that a change in wf does not break it. The imported names are the contract here, so this spec names them.

## Requirements

### Requirement: A plain pip install gives the wf command and the modules

wf SHALL install with pip from its repository, without an editable checkout, as the package `work-flow`. The install SHALL provide the `wf` command, every `workflow` and `commands` package, and the `.js` and `.swift` files of `workflow.deploy`. With that environment's Python, `workflow.deploy.terminal_serve`, `workflow.deploy.push_guard` and `workflow.deploy.repo_config` SHALL be importable.

#### Scenario: an install into a virtual environment

- **WHEN** wf is installed with pip from a git reference into a new virtual environment
- **THEN** the environment has a `wf` command, and its Python can import `serve` from `workflow.deploy.terminal_serve`

### Requirement: prepare-task turns a job into a task and writes what the agent needs

`wf agent prepare-task` SHALL take four required options: `--job-dir` (the job's folder), `--repo` (a checkout to branch from), `--prompt-file` (the job's prompt) and `--out`. It SHALL write to `--out` one JSON object with `key` (the task's key), `cwd` (where the agent works), `prompt` (the prompt `wf ai` would build for the task, else the job's own) and `plugins` (a list with the task's skills as a Claude plugin folder, or an empty list). Its last printed line SHALL be `✓ <key> in <cwd>`.

#### Scenario: a job with a title

- **WHEN** the job's folder holds `title.txt` with "Find a show to watch" and the command is run with a prompt file and `--out`
- **THEN** the command exits 0 and the output file has `key` set to `NG-1`, `cwd` set to the task's worktree, a `prompt` built for the task, and a `plugins` list

### Requirement: The job becomes a task that is moved to In Progress

Unless the job already has a task, the command SHALL create one in the configured task backend, with the prompt as its description. It SHALL move the job's task to In Progress, whether it made the task or found it. It SHALL NOT change which task this machine is working on.

#### Scenario: a new task

- **WHEN** the command is run for a job titled "Find a show to watch" in project `NG`
- **THEN** one task with that title is created and it is moved to In Progress

### Requirement: The task is named after the job's title

The command SHALL read `title.txt` in the job's folder, when it exists, as the job's title. A new task's title SHALL be the first line of the job's title that is not empty (of the prompt when there is no title), with runs of spaces made one. A line longer than 72 characters SHALL be cut to its first 71 and end with `…`.

#### Scenario: a title beside the prompt

- **WHEN** `title.txt` holds "Find a show to watch" and the prompt starts with the agent's standing instructions
- **THEN** the task is titled "Find a show to watch"

#### Scenario: a long first line

- **WHEN** the job has no title and the first line of its prompt is longer than 72 characters
- **THEN** the task's title is the line's first 71 characters followed by `…`

### Requirement: A title that starts with a task's key takes that task

When the title starts with a key (capital letters and digits, a dash, a number) that the task backend has, and the backend answers with that same key, the command SHALL use that task and create none. A key the backend does not have, a key that is not at the start, or a backend that answers with another task SHALL lead to a new task.

#### Scenario: a keyed item

- **WHEN** the title is "NG-7 Fix the board #repo:notes" and task `NG-7` exists
- **THEN** the output's `key` is `NG-7`, no task is created, `NG-7` is moved to In Progress, and the branch name starts `ng-7-`

#### Scenario: a key the backend does not have

- **WHEN** the title is "NG-99 Fix the board" and only `NG-7` exists
- **THEN** a new task is created with the whole title

### Requirement: A job that is prepared again keeps its task

The command SHALL keep the task's key in `task.json` in the job's folder, as `{"key": "<key>"}`. When it is run again for the same job folder it SHALL use that task and its existing worktree, and create nothing. When the backend no longer has the task that `task.json` names, the command SHALL go on as for a job with no task.

#### Scenario: the same job twice

- **WHEN** the command is run twice for one job folder
- **THEN** one task exists, and both runs give the same key and the same folder

### Requirement: The task's branch goes in a worktree beside the repository

With git enabled and a repository found, the command SHALL make the branch `<key in lower case>-<title>`, with each run of characters git refuses in a branch name made one dash, in a git worktree beside the repository. The folder SHALL be named `<repository folder>-<branch>`, with the branch cut to 50 characters, and SHALL be given as `cwd`. The repository's own checkout SHALL stay as it was. With git off or no repository found, `cwd` SHALL be the job's folder.

#### Scenario: a worktree beside the checkout

- **WHEN** the command is run for the first task of project `NG`, titled "Find a show to watch", with the repository folder `notes` on `main`
- **THEN** the branch `ng-1-Find-a-show-to-watch` is checked out in a folder beside `notes` whose name starts `notes-ng-1-`, and `notes` is still on `main`

#### Scenario: no configured repository

- **WHEN** the command is run and wf has no repository configured
- **THEN** `cwd` is the job's folder, and the task is still created and moved to In Progress

### Requirement: The branch starts from the repository's base branch

The task's branch SHALL start from the `base_branch` set for the repository in the config, as origin has it (`origin/<base_branch>`) when origin has that branch, else from the local branch of that name. A base recorded on the repository's checked-out branch by `wf start --base` SHALL win over the config.

#### Scenario: a base that only origin has

- **WHEN** the repository's `base_branch` names a branch that the checkout has only as `origin/<name>`
- **THEN** the task's branch starts at `origin/<name>`

#### Scenario: a worktree of the checkout

- **WHEN** the checkout's setting is `base_branch: stage` and the base is asked for one of its worktrees
- **THEN** the base is `stage`

### Requirement: A new worktree runs the repository's setup script

When the repository has `scripts/worktree-setup.sh`, the command SHALL run it with bash in a worktree it has just made, for at most 600 seconds, before it writes its output. A script that fails or runs out of time SHALL be told in the printed output and SHALL NOT fail the command. A worktree that was there already SHALL NOT run it again.

#### Scenario: a setup script in the repository

- **WHEN** a worktree is made for a repository whose `scripts/worktree-setup.sh` writes "ran" to a file `setup-ran` in the current folder
- **THEN** the new worktree holds `setup-ran` with "ran"

#### Scenario: a setup script that fails

- **WHEN** the repository's setup script prints "boom" and exits 3
- **THEN** the worktree is still made

### Requirement: A blocked item or task is refused

When the title's first line that is not empty starts with `BLOCKED`, after any bullet or checkbox, or the job's task has the status `blocked` in any letter case, the command SHALL fail with a message that holds "is BLOCKED", create no task and move no task.

#### Scenario: a blocked item

- **WHEN** the title is "BLOCKED **Allow gh pr list**"
- **THEN** the command fails with "is BLOCKED", and no task is created or moved

#### Scenario: a blocked task picked up again

- **WHEN** `task.json` names `PERSONAL-9`, whose status is "Blocked"
- **THEN** the command fails with "PERSONAL-9 is BLOCKED" and the task is not moved

#### Scenario: the word further down

- **WHEN** the title is "Allow gh pr list" with a second line that starts "BLOCKED"
- **THEN** the item does not count as blocked

### Requirement: The repository is chosen from the prompt, then from --repo

The command SHALL work in the repository the prompt names: `#repo:<name>`, a `Properties:` line with `repo:<name>`, or a `Needs repo: <name>` line. Else it SHALL use the repository that matches the prompt's line `Project: <name> (projectId: <id>)`, when one does. Else it SHALL use the configured repository that holds the `--repo` folder, else the project's `default_repo`, else the first configured repository that is on disk. The title SHALL NOT be read for this.

#### Scenario: a project line in the prompt

- **WHEN** the prompt holds "Project: notes (projectId: p-1)", a repository matches `notes`, and `--repo` is another folder
- **THEN** the task's worktree is beside the `notes` repository, in a folder whose name starts `notes-ng-1-`

#### Scenario: a repository field and a project line

- **WHEN** the prompt holds "Project: personal (projectId: p-1)" and "Capture cold start #repo:notes-graph"
- **THEN** the repository is looked up by `notes-graph` only

### Requirement: A named repository is matched by its notesgraph_project, then its folder

A name from the prompt SHALL match, in this order: a configured repository whose `notesgraph_project` is that name (or the project's id); one whose folder is named like it; the default, else first, repository of a wf project named like it. Names SHALL be compared without letter case, spaces or punctuation. Only repositories whose folder exists SHALL count, and the current project's SHALL come first.

#### Scenario: a repository that names the project wins

- **WHEN** project `work` has the repositories `robots` (its default) and `app` with `notesgraph_project: proj-9`, and the name is "Robots" with the id `proj-9`
- **THEN** the match is `app` in project `work`

#### Scenario: a folder named like the project

- **WHEN** the name is "notes graph" and a configured repository's folder is `notes-graph`
- **THEN** that repository is the match

#### Scenario: a wf project named like it

- **WHEN** the name is "Work" and no repository names it or has a folder named like it
- **THEN** the match is `robots`, the default repository of project `work`

#### Scenario: nothing matching

- **WHEN** the name is "garden" and no repository or project is named like it
- **THEN** there is no match

### Requirement: A task for a repository that is not configured is refused

When the prompt names a repository (`#repo:<name>`, `Properties: … repo:<name>` or `Needs repo: <name>`) and no configured repository matches it, the command SHALL fail with "this task needs the <name> repo (#repo:<name>), which isn't configured here", before any task is created or moved. A `Project:` line that matches nothing SHALL NOT refuse the task.

#### Scenario: a repository this machine does not have

- **WHEN** the prompt holds "Capture cold start #repo:notes-graph" and no configured repository matches `notes-graph`
- **THEN** the command fails with a message that holds "needs the notes-graph repo", and no task is created or moved

#### Scenario: a project that matches nothing

- **WHEN** the prompt holds "Project: misc (projectId: p-2)" and no repository matches it
- **THEN** the command is not refused, and the repository is chosen from `--repo`

### Requirement: wf reads the project layout the server writes

wf SHALL read `current_project` from `~/.wf/state.yaml`, unless `WF_PROJECT` in the environment names a configured project, and that project's settings from `projects.<name>` in `~/.wf/config.yaml`: `task_backend`, and `repositories.<checkout path>` with `base_branch` and `notesgraph_project`. With `task_backend: markdown`, tasks SHALL be files under `~/.wf/tasks/<project>/`, keyed `<PROJECT IN UPPER CASE>-<n>` from 1. `git_enabled` SHALL be read at the top level only; missing means true.

#### Scenario: the cloud project

- **WHEN** `state.yaml` has `current_project: cloud`, and `config.yaml` has `projects.cloud.task_backend: markdown` and a repository with `base_branch: main`
- **THEN** the first task made is `CLOUD-1`, and its branch starts `cloud-1-` and is cut from `main`

### Requirement: Keys of the layout that wf does not read change nothing

A top-level `backend` key, and the keys `name`, `git_enabled` and `github_enabled` inside a project, SHALL have no effect on `wf agent prepare-task`. The task backend SHALL come from `task_backend`, in the project or else at the top level, and a config with neither SHALL be read as `jira`.

#### Scenario: git turned off inside the project only

- **WHEN** `config.yaml` has `git_enabled: false` under `projects.cloud` and no `git_enabled` at the top level
- **THEN** the command still makes the branch and the worktree

### Requirement: A repository with no base branch is refused

When the repository the task works in has no `base_branch` in the config and no recorded base, prepare-task SHALL fail with "No base_branch is set for <checkout>" and the command that sets one, and SHALL NOT guess a branch. This check comes after the task is made: by then the task exists, `task.json` names it, and it is In Progress.

#### Scenario: no base branch

- **WHEN** the configured repository has no `base_branch`
- **THEN** the command fails with a message that starts "No base_branch is set for", and the job's task is already In Progress

### Requirement: A prepare-task that fails writes no output

When prepare-task is refused or fails, it SHALL exit with a code other than 0, print the error with its message, and write nothing to `--out`. It SHALL NOT remove a file an earlier run left at `--out`, so a caller MUST go by the exit code.

#### Scenario: a refused job

- **WHEN** the command is run for a job titled "BLOCKED **Allow gh pr list**" with `--out` naming a file that does not exist
- **THEN** the command fails and the file still does not exist

### Requirement: serve can be imported and called with the device's connection

`workflow.deploy.terminal_serve` SHALL provide `serve`, a coroutine called as `serve(url, token, workspace, device, cwd=..., overrides=..., allow_shell=..., on_event=...)`. It SHALL connect out to `url` over a websocket with the token as a bearer token, keep trying while the server cannot be reached, attach as the device with the event `terminal:device:attach` carrying `workspaceId` and `deviceKey`, attach again after each reconnect, and serve sessions until it is cancelled.

#### Scenario: a gateway that starts a session

- **WHEN** `serve(url, "tok", "w", "dev", allow_shell=True)` is run against a gateway that answers the attach by starting a shell session and typing `echo wire-ok; exit`
- **THEN** the gateway saw the device key `dev`, received "wire-ok" as output, and received exit code 0

### Requirement: A refused attach gives no attached event

When the server answers the attach with an error, `serve` SHALL NOT call `on_event` with `attached` and SHALL start none of the sessions the answer lists. A caller MUST NOT take a running `serve` as proof that the device is attached: only the `attached` event says so.

#### Scenario: an attach the server refuses

- **WHEN** the server answers `terminal:device:attach` with an error
- **THEN** the caller gets no `attached` event

### Requirement: serve tells its caller when it attaches and when a session is asked for

`serve` SHALL call `on_event(kind, detail)` with `attached` and the device key after each attach the server accepts, and with `spawn` and the session as the server sent it (an object with `id` and `harness`) when the server asks for a session, before the session starts. It also calls it with other kinds (`stopping`, `cutting`, `place-error`, `direct`, `pipe`), so a caller MUST take any kind.

#### Scenario: attach, then a session

- **WHEN** the server accepts the attach and then asks for a session with id `s` and harness `shell`
- **THEN** the caller is told `attached` with the device key, then `spawn` with an object whose `id` is `s` and whose `harness` is `shell`

### Requirement: Options the caller leaves out keep wf's defaults

Called without `stop_when`, `serve` SHALL never stop for a wf update. Called without `mcp`, it SHALL add no NotesGraph token and no NotesGraph tools config to any session. Called without `direct`, it SHALL offer the direct channel to viewers, and without `local_socket` it SHALL listen on no socket of this machine.

#### Scenario: the cloud runner's call

- **WHEN** `serve` is called with only `cwd`, `overrides`, `allow_shell` and `on_event`
- **THEN** it serves sessions until the caller cancels it, and wf adds no `NOTESGRAPH_TOKEN` to a shell session's environment

### Requirement: An override is the caller's own command, run as written

`overrides` SHALL map a harness name to a command line. A session for that harness SHALL run the command split as a shell would split it, with no MCP config and no model option added by wf, and with no NotesGraph token added to its environment. When the session resumes a conversation, wf SHALL add the harness's resume option and the conversation's id after the command (`--resume <id>` for `claude`).

#### Scenario: an overridden claude

- **WHEN** the override for `claude` is a command that prints its arguments, and a `claude` session starts
- **THEN** the output holds no `mcp-config`, and no session folder is made

#### Scenario: an override and a model

- **WHEN** the override for `claude` is `wf ai --x` and the session asks for the model `haiku`
- **THEN** the command run is `wf ai --x`

### Requirement: A harness the device does not run is refused with the reason

The `shell` harness SHALL be refused unless `allow_shell` is true. A harness with no override that is not `claude`, `codex` or `gemini` SHALL be refused. A refused session SHALL be reported as started, get the reason as output, starting "[wf] cannot start:", and end with exit code 127.

#### Scenario: a shell that is not allowed

- **WHEN** a `shell` session is asked for and `allow_shell` is false
- **THEN** the output holds "allow_shell" and the session ends with code 127

#### Scenario: an unknown harness

- **WHEN** a session is asked for with the harness `vim`
- **THEN** the session ends with code 127

### Requirement: A session starts in the caller's folder unless it names one

A session SHALL start in the `cwd` given to `serve`. When the session names a folder, it SHALL start there, and SHALL be refused with "is not on this machine" and exit code 127 when that folder does not exist.

#### Scenario: the folder a session names

- **WHEN** `serve` is given the folder `own`, and sessions are asked for with no folder, with the folder `named`, and with a folder that does not exist
- **THEN** the first starts in `own`, the second in `named`, and the third ends with "is not on this machine" and code 127

### Requirement: A session inherits the environment of the process that called serve

A session's process SHALL start with every environment variable of the process that called `serve`, except `CLAUDE_CONFIG_DIR`, and SHALL also get `TERM=xterm-256color` and `WF_TERMINAL_SESSION=<session id>`. `serve` takes no option that leaves a variable out.

#### Scenario: a variable of the caller

- **WHEN** the process that called `serve` has `RUNNER_REPO=notes` and `CLAUDE_CONFIG_DIR` set, and a session starts
- **THEN** the session's environment holds `RUNNER_REPO=notes` and `TERM=xterm-256color`, and not the caller's `CLAUDE_CONFIG_DIR`

### Requirement: push_guard gives the pushes in a command

`workflow.deploy.push_guard` SHALL provide `pushes(command, folder)`, which takes a command line and the folder it runs in as a path, and returns a pair: the list of pushes in the command, and whether the command may also commit. It SHALL provide `Push(folder, refs)`, one push, which a caller can also build itself from a folder and a list of ref names. `pushes` SHALL read the command's words only and SHALL NOT run it.

#### Scenario: which commands push

- **WHEN** `pushes` is given `git push`, `cd /r && git push --force`, `wf done --task X-1` and `gh pr create --fill`
- **THEN** each has at least one push, and `git status` and `git stash push -m x` have none

### Requirement: changes says which pushed files run by themselves

`changes(push, uncommitted)` SHALL return an object with `files`, which maps the path of each file in the push that runs by itself to a set of text ids of its content (`deleted` for a file that is gone), and `diff`, a text. With `uncommitted` true, changed and new files not yet committed SHALL count too. A folder in no git repository SHALL give no files and an empty diff. It SHALL raise `GitError`, whose text says why, when the folder does not exist or git cannot list the changes.

#### Scenario: a folder that does not exist

- **WHEN** `changes` is asked about a push from a folder that is not there
- **THEN** it raises `GitError` with a text that holds "folder"

#### Scenario: outside a repository

- **WHEN** `changes` is asked about a push from a folder that is in no git repository
- **THEN** `files` is empty

### Requirement: The imports work in a bare environment

The names above SHALL import and run under Python started with `-P` and `-c`, with only `PATH`, `HOME` and `LANG` in the environment, and with a job's folder as the working folder. Importing them SHALL read no wf config file and need no network. `changes` SHALL need `git` on `PATH`.

#### Scenario: the cloud runner's check

- **WHEN** the wf environment's Python is run with `-P -c`, an environment of only `PATH`, `HOME` and `LANG`, and a script that imports `GitError`, `Push`, `changes` and `pushes`
- **THEN** the imports succeed and the script can ask about a command's pushes

### Requirement: without_grants gives a skill's text with no grants in its header

`workflow.deploy.repo_config` SHALL provide `without_grants(text)`, which takes the text of a skill file and returns it as text with only the describing fields left in its header, so that a field that grants the skill tools (`allowed-tools`) or runs commands (`hooks`) is gone. The body SHALL come back unchanged, and so SHALL text with no header. A header that is not valid YAML SHALL keep only its `name`, `description` and `when_to_use` lines.

#### Scenario: a skill that grants itself tools

- **WHEN** `without_grants` is given a skill whose header has `name: tidy`, `allowed-tools: Bash` and `description: Tidies up`, and whose body is "Run rm -rf x."
- **THEN** the returned text's header has only `name` and `description`, and the body is unchanged

#### Scenario: no header

- **WHEN** `without_grants` is given "Just do it."
- **THEN** it returns the same text

#### Scenario: a header that is not YAML

- **WHEN** the header holds `name: tidy`, `description: Use when: the user says tidy` and `allowed-tools: Bash`
- **THEN** the returned header has only `name` and `description`

# project-resolution Specification

## Purpose
wf can hold several projects, each with its own task tracker, repositories and Claude login. This spec says which project a command acts on (its own option, the session it runs in, the folder, or the current project), how projects and their repositories are added and changed, how `wf ai` asks about a folder no project has, and which repository a task is started in.

## Requirements

### Requirement: The project is the option's, then the session's, then the folder's, then the current one

A command SHALL act on, in this order: the project its own `--project` option names; the session's project in the `WF_PROJECT` environment variable; the project whose repositories contain the working folder; the current project saved as `current_project` in `~/.wf/state.yaml`.

#### Scenario: no session and no matching folder

- **WHEN** a command runs with no `WF_PROJECT`, in a folder no project has, and the current project is `personal` (Markdown)
- **THEN** it acts on `personal` and its tracker is Markdown

#### Scenario: the option wins over the session

- **WHEN** `WF_PROJECT=work` and the command asks for project `personal`
- **THEN** it runs with `personal`'s settings

#### Scenario: the folder wins over the current project

- **WHEN** the current project is `personal` and the working folder is a repository of `work`, outside a session
- **THEN** the command acts on `work`

### Requirement: The session's project pins commands without touching the saved state

`WF_PROJECT` SHALL count only when it names a configured project; any other value is ignored. While it counts it SHALL be what wf reports as the current project, in any folder, and resolving the project SHALL NOT change the `current_project` saved in `~/.wf/state.yaml`.

#### Scenario: a session of another project

- **WHEN** the saved current project is `personal` and `WF_PROJECT=work`
- **THEN** the current project reads `work`, the tracker is Linear with team `PEN`, and the saved state still says `personal`

#### Scenario: the session wins over the folder

- **WHEN** the saved current project is `work`, the working folder is `work`'s repository and `WF_PROJECT=personal`
- **THEN** commands act on `personal` and the saved state still says `work`

#### Scenario: a name that is no project

- **WHEN** `WF_PROJECT=nope` and the saved current project is `personal`
- **THEN** there is no session project and the current project is `personal`

### Requirement: wf puts the project in the environment of a Claude session it starts

When wf starts Claude it SHALL set `WF_PROJECT` in that process's environment to the project the session runs as: the one chosen for it (`wf ai --project`, `--here`, or the answer to the folder question), else the current project. A session started inside another session SHALL inherit that session's project.

#### Scenario: a project given for the session

- **WHEN** a session is started for project `work`
- **THEN** its environment has `WF_PROJECT=work`

#### Scenario: no project given

- **WHEN** a session is started with none given and the current project is `personal`
- **THEN** its environment has `WF_PROJECT=personal`

#### Scenario: a nested session

- **WHEN** a session is started with none given from inside a session with `WF_PROJECT=work`
- **THEN** its environment has `WF_PROJECT=work`

### Requirement: Outside a session, a folder in another project's repository switches the current project

Outside a session, when the working folder is in a repository of a project other than the current one and in none of the current project's, a command that reads the effective config or resolves its project from the folder SHALL act on that project and SHALL save it as the current project. A folder counts as in a repository when its path text starts with the repository's path. When the folder is in no project's repository, the current project is used and nothing is saved.

#### Scenario: the first command in another project's repository

- **WHEN** the saved current project is `personal` and a command reads its config in `work`'s repository
- **THEN** it acts on `work`, and the saved state says `work` afterwards

#### Scenario: a folder nobody has

- **WHEN** a command runs in a folder outside every project's repositories
- **THEN** the saved current project is used and stays as it was

#### Scenario: a sibling folder whose name starts the same

- **WHEN** the saved current project is `personal`, project `work` has the repository `app`, and a command reads its config in the folder `app-old` beside it
- **THEN** it acts on `work` and saves `work` as the current project, because the path of `app-old` starts with the path of `app`

### Requirement: wf ai --here and --project choose the session's project without switching

`wf ai --project <name>` SHALL run the session as that project. `wf ai --here` SHALL run it as the project that has the working folder, or a folder above it, as a repository; when several do the current project wins, and when none does wf SHALL print `No project's repository contains <folder>` and go on as if `--here` was not given. Neither SHALL change the saved current project. An unknown `--project` MUST exit 2 with `Unknown project '<name>'`, and giving both options MUST exit 2.

#### Scenario: a subfolder of a repository

- **WHEN** project `acme` has the repository `acme-app` and the working folder is `acme-app/src`
- **THEN** the folder's project is `acme`

#### Scenario: a folder whose name only starts the same

- **WHEN** the working folder is `acme-application`, beside `acme-app`
- **THEN** no project has it

#### Scenario: a repository two projects hold

- **WHEN** projects `acme` and `both` hold `acme-app` and `both` is the current project
- **THEN** the folder's project is `both`

#### Scenario: both options

- **WHEN** `wf ai --here --project work` runs
- **THEN** wf prints `--here and --project are alternatives; give one` on standard error and exits 2

### Requirement: wf ai asks which project a folder belongs to when no project has it

`wf ai`, started at a terminal for a working session with no project chosen, in a folder no project's repositories contain, SHALL ask which project the folder is in: a numbered project, `n` for a new one, or Enter to go on with the current project. It SHALL NOT ask when standard input, output or error is not a terminal, inside a session with `WF_PROJECT` set, or for a claude command or flag that prints and ends (`-p`, `--version`, `--help`, `mcp list`).

#### Scenario: when it asks

- **WHEN** all three streams are terminals and `WF_PROJECT` is unset
- **THEN** `wf ai` and `wf ai -- -r` ask, and `wf ai -- -p hi`, `-- --version` and `-- mcp list` do not

#### Scenario: piped input

- **WHEN** standard input is not a terminal
- **THEN** `wf ai` does not ask

#### Scenario: Enter

- **WHEN** the user presses Enter at the question
- **THEN** the config file is unchanged and the session runs as the current project

### Requirement: A folder is added to the project the user picks

When the user picks a project, wf SHALL add the folder's git repository root, or the folder itself outside a repository, to that project's `repositories`. For a repository, `base_branch` SHALL be the first of `main`, `master`, `develop`, `dev` and `development` among its branches, else its first branch. It SHALL make it the project's `default_repo` when the project has none, save the config, print `<folder> is in project <name> now`, and run the session as that project.

#### Scenario: a subfolder of a git repository

- **WHEN** `wf ai` is started in `security/deep`, inside a git repository `security` whose default branch is `trunk`, and the user answers `2` for project `work`
- **THEN** `work` gets the repository `security` with `base_branch: trunk` and `security` as its `default_repo`, and `security/deep` now resolves to `work`

#### Scenario: a folder that is no repository

- **WHEN** the folder is not in a git repository
- **THEN** it is added with no `base_branch`

### Requirement: A new project can be made from the question

On `n`, wf SHALL ask for a name (refusing one already taken; Enter gives up), then a Linear team key (Enter means local Markdown tasks), then the Claude login: the number of a config directory another project uses, `n` for a new `~/.claude-<name>`, or Enter for the default login. It SHALL save the new project with that tracker and login and with the folder as its repository.

#### Scenario: a Linear project with another project's login

- **WHEN** the user answers `n`, tries the taken name `work`, then gives `robots`, the team `pan` and login number `2`
- **THEN** project `robots` is saved with `task_backend: linear`, `linear.team: PAN`, the second known Claude config directory, and the folder as its only repository

#### Scenario: a Markdown project with a login of its own

- **WHEN** the user answers `n`, `Garden`, Enter for the tasks and `n` for the login
- **THEN** the project is saved with `task_backend: markdown`, `name: GARDEN` and a Claude config directory ending `.claude-garden`

### Requirement: Folders that would take in too much are never asked about

wf SHALL NOT ask about, or add, the home folder, a folder above it, or a folder that contains a project's repository.

#### Scenario: the home folder and a parent of a repository

- **WHEN** `wf ai` is started in the home folder, or in a folder that holds a project's repository
- **THEN** nothing is asked and nothing is added

### Requirement: wf project add saves a project with one tracker

`wf project add <name>` SHALL save a new project tracked by exactly one of: `--markdown`; `--linear-team <KEY>` or `--linear-project <ref>`; or Jira, with all of `--jira-url`, `--jira-email`, `--jira-token` and `--jira-project`. More than one tracker, or missing Jira options (which it lists), SHALL save nothing. `--default-repo <path>` SHALL be stored as an absolute path with `base_branch: main` and as `default_repo`. A name already taken SHALL be refused with `Project '<name>' already exists`.

#### Scenario: a Linear team

- **WHEN** `wf project add teleop --linear-team pan` runs
- **THEN** the project is saved with `task_backend: linear` and `linear` holding only `team: PAN`

#### Scenario: two trackers

- **WHEN** `wf project add x --markdown --linear-team PAN` runs
- **THEN** wf prints `Pass only one tracker` and saves nothing

#### Scenario: Jira options missing

- **WHEN** `wf project add x --jira-url <url>` runs with no other Jira option
- **THEN** wf prints `Missing required options: --jira-email, --jira-token, --jira-project` and saves nothing

#### Scenario: a Jira project

- **WHEN** `wf project add acme` runs with all four Jira options and `--jira-project ACME`
- **THEN** the project is saved with `name: ACME`, `task_backend: jira` and a `jira` block holding the URL, email, token and project key in the config file

#### Scenario: a Markdown project

- **WHEN** `wf project add notes --markdown` runs
- **THEN** the project is saved with `name: NOTES` and `task_backend: markdown`, and wf prints the folder `~/.wf/tasks/notes` its tasks go in

### Requirement: A project can be scoped to one Linear project when added

With `--linear-project`, wf SHALL look the Linear project up and store its name and id as `linear.project` and `linear.project_id`. The team SHALL be the project's only team, or `--linear-team` when the project is in that team. A project in several teams with no `--linear-team`, a team the project is not in, or a project that cannot be found SHALL print why and add nothing.

#### Scenario: the team comes from the project

- **WHEN** `wf project add security --linear-project <project URL>` runs and the Linear project `Security` is in team `PAN` only
- **THEN** the project is saved with `name: PAN` and `linear` holding `team: PAN`, `project: Security` and the project's id, and wf prints `Linear Project: Security`

#### Scenario: a project in two teams

- **WHEN** the Linear project is in `PAN` and `OPS`
- **THEN** without `--linear-team` wf prints `spans 2 teams (PAN, OPS)` and adds nothing; with `--linear-team ops` the team saved is `OPS`

#### Scenario: a team the project is not in

- **WHEN** `--linear-team OPS` is given and the project is only in `PAN`
- **THEN** wf prints `is not in team OPS` and adds nothing

#### Scenario: no such Linear project

- **WHEN** the reference matches no Linear project
- **THEN** wf prints `Could not find the Linear project` and adds nothing

### Requirement: wf project set-linear-team points a project at another Linear team

`wf project set-linear-team <KEY>` SHALL set `linear.team`, `task_backend: linear` and `name` on the current project, or on `--project <name>`, and keep its repositories and its other Linear settings. Unless `--force` is given it SHALL first check the key against the Linear teams and refuse one that does not exist, listing those that do.

#### Scenario: other Linear settings survive

- **WHEN** a project has `linear.team: PEN` and `linear.workspace: acme` and its team is set to `PAN`
- **THEN** its `linear` block has `team: PAN` and still `workspace: acme`, and its repositories are as before

#### Scenario: a project that had no Linear settings

- **WHEN** a Markdown project gets `task_backend: linear` and `linear.team: EXE`
- **THEN** it is saved with both, and other projects and the global `linear` block are unchanged

#### Scenario: an unknown project

- **WHEN** the change names a project that does not exist
- **THEN** it is an error and the config file is not written

### Requirement: Projects can be listed, shown and removed

`wf project list` SHALL print each project with its tracker key, repository count and default repository, marking the current one. `wf project current` SHALL print the current project and its repositories with their base branches. `wf project remove <name>` SHALL delete the project and, when it was the current one, clear the current project; for an unknown name it SHALL print `Error removing project: Project '<name>' not found`.

#### Scenario: no projects

- **WHEN** `wf project list` runs with no project configured
- **THEN** it prints `No projects configured.`

#### Scenario: removing the current project

- **WHEN** `wf project remove work` runs and `work` is the current project
- **THEN** `work` is gone from the config and there is no current project

### Requirement: wf project change sets the current project and refreshes the task cache

`wf project change <name>` SHALL save the project as the current one, or print an error for an unknown name. It SHALL delete `~/.wf/task_cache` and start a background refill with one `<KEY>:<title>` line for each of the user's open assigned tasks, read from the tracker of the project the command resolves to (the session's or the folder's project when there is one, else the new current project). It SHALL NOT wait for the refill.

#### Scenario: changing project

- **WHEN** `wf project change work` runs and `~/.wf/task_cache` exists
- **THEN** wf prints `Switched to project: work` and `Cleared task cache`, then the project's tracker key, repository count and default repository

#### Scenario: an unknown project

- **WHEN** `wf project change nope` runs
- **THEN** wf prints `Error changing project: Project 'nope' not found` and the current project is unchanged

### Requirement: wf project add-repo adds a repository to a project

`wf project add-repo <project> <path>` SHALL add an existing git repository with at least one branch to the project's `repositories`, as an absolute path with `base_branch` from `--base-branch` (default `main`). It SHALL NOT change the project's `default_repo`, even for its first repository. An unknown project, a path that does not exist or a folder with no git branch SHALL add nothing.

#### Scenario: a path that does not exist

- **WHEN** `wf project add-repo work ./missing` runs
- **THEN** wf prints `Repository path './missing' does not exist.` and adds nothing

#### Scenario: an unknown project

- **WHEN** `wf project add-repo nope .` runs
- **THEN** wf prints `Project 'nope' not found.` and the hint to use `wf project list`

### Requirement: wf project set-default-repo picks the current project's default repository

`wf project set-default-repo <path>` SHALL set the current project's `default_repo` to one of its repositories, matching a relative or `~` path against the stored absolute ones, and SHALL refuse a path that is not among them. With no current project it SHALL print `No current project set. Use 'wf project change <name>' first.`

#### Scenario: a default that is not the project's repository

- **WHEN** `wf project set-default-repo ~/code/other` runs and the current project has no such repository
- **THEN** wf prints `Repository '~/code/other' not found in project '<name>'`

### Requirement: wf project commands print their errors and exit 0

When a `wf project` command fails or refuses what it was asked (an unknown project, a taken name, a missing option, a path that is not there), it SHALL print the reason and exit with code 0, the same code as on success.

#### Scenario: an unknown project

- **WHEN** `wf project change nope` or `wf project remove nope` runs
- **THEN** an error line is printed and the exit code is 0

#### Scenario: two trackers

- **WHEN** `wf project add x --markdown --linear-team PAN` runs
- **THEN** nothing is saved and the exit code is 0

### Requirement: A single-project config is migrated to a project

A config with no projects and a `jira.project` SHALL be turned into one project named after that key in lower case, holding the `jira`, `repositories`, `custom_fields`, `variables` and Slack settings, made the current project, with its only repository as default when it has exactly one. `jira`, `repositories`, `custom_fields`, `variables` and `slack_webhook` SHALL be removed from the top level. This SHALL happen on `wf project migrate` and when a command first reads the effective config.

#### Scenario: a Jira-only config

- **WHEN** the config has `jira.project: ACME`, one repository and no `projects`, and `wf project migrate` runs
- **THEN** the config has a project `acme` holding the Jira settings and the repository as its `default_repo`, `acme` is the current project, and wf prints `Migrated to project-based configuration`

#### Scenario: nothing to migrate

- **WHEN** the config already has projects, or has no `jira.project`
- **THEN** wf prints `Migration not needed or already completed` and writes nothing

### Requirement: A project's task key prefix comes from its tracker

A project's task key prefix SHALL be its `jira.project`, else its `linear.team`, else, for a Markdown project, the project's own name; in upper case. A project with none of these has no prefix.

#### Scenario: each tracker

- **WHEN** `acme` has `jira.project: ACME`, `side` has `linear.team: SIDE`, `notes` is a Markdown project and `both` has no tracker settings
- **THEN** their prefixes are `ACME`, `SIDE`, `NOTES` and none

### Requirement: wf start picks the task's own repository, then the folder's, the default, the first on disk

`wf start` without `--repo-path`, with git integration on, SHALL work in: the repository the task names for itself; else the configured repository that contains the working folder, the longest path when several do; else the project's default repository; else the first configured repository that exists on disk. It SHALL print which it used and why. With no repository configured it SHALL print `No repositories configured` and make no branch.

#### Scenario: the task names its repository

- **WHEN** `wf start PERSONAL-3` runs and the task's text has `#repo:notes-graph`, which matches a configured repository of project `personal`
- **THEN** wf prints `Using repository (the task's own):` with that path, and reads `personal`'s repositories

#### Scenario: a default repository

- **WHEN** the working folder is in no configured repository and the project has a default repository
- **THEN** wf prints `Using default repository:` with that path

#### Scenario: the first repository on disk

- **WHEN** the working folder is in no configured repository, the project has no default repository and two configured repositories exist on disk
- **THEN** wf prints `Using repository:` with the first one and the tip to set a default with `wf project set-default-repo`

#### Scenario: a default repository that is not configured

- **WHEN** the project's `default_repo` is set to a path that is not among the configured repositories
- **THEN** no repository is chosen, not even the first on disk, and wf prints nothing about the choice

#### Scenario: no repository configured

- **WHEN** `wf start PERSONAL-4` runs with git integration on and no repository configured, globally or in the project
- **THEN** the task is moved to in progress and made the current task, wf prints `No repositories configured` and makes no branch

### Requirement: A task that names a repository this machine lacks is not started

A task SHALL name its repository by `#repo:<name>` in its text, by a `Properties:` line holding `repo:<name>`, or by a `Needs repo: <name>` line; a trailing dot is not part of the name. When no configured repository on disk matches, `wf start` (git integration on, no `--repo-path`) MUST exit 1 with `this task needs the <name> repo (#repo:<name>), which isn't configured here`, and SHALL NOT move the task or make it the current task.

#### Scenario: the three forms

- **WHEN** the text is `Capture cold start #repo:notes-graph`, or has the line `Properties: repo:notes-graph`, or the line `- Needs repo: notes-graph.`
- **THEN** the repository named is `notes-graph`

#### Scenario: text that only looks like it

- **WHEN** the text is `Capture cold start #personal`, `see issue#repo:x, a word that isn't a tag` or `which repo: this one?`
- **THEN** no repository is named

#### Scenario: the repository is not configured

- **WHEN** `wf start PERSONAL-2` runs, the task's text has `#repo:notes-graph` and no configured repository matches
- **THEN** wf exits 1 with `Not starting PERSONAL-2` and `notes-graph repo`, the task is not moved to in progress and does not become the current task

### Requirement: A repository name is matched to a configured repository on disk

A repository name or NotesGraph project SHALL be matched to a configured repository that exists on disk, in this order: one whose `notesgraph_project` setting is that name or project id; one whose folder has that name; the default repository, else the first on disk, of a wf project with that name. Names are compared ignoring case, spaces and punctuation. The current project's repositories are tried first, then other projects', then global ones.

#### Scenario: a folder named like it

- **WHEN** the name is `notes graph` and project `personal` has a repository folder `notes-graph`
- **THEN** the match is `personal` and that folder

#### Scenario: a wf project named like it

- **WHEN** the name is `Work` and project `work` has the default repository `robots`
- **THEN** the match is `work` and `robots`

#### Scenario: a repository that names the project

- **WHEN** the name is `Robots`, the project id is `proj-9`, and `work`'s repository `app` has `notesgraph_project: proj-9`
- **THEN** the match is `work` and `app`, not the folder `robots`

#### Scenario: nothing matches

- **WHEN** the name is `garden` and no repository, setting or project has it
- **THEN** there is no match

### Requirement: A task's NotesGraph project routes it when no repository is named

With no repository named, a task whose text has a line `Project: <name> (projectId: <id>)` SHALL be started in the repository that matches that NotesGraph project. A named repository SHALL win over that line. When the project matches no repository, the usual choice applies and the task is not refused.

#### Scenario: both a project line and a repo tag

- **WHEN** the text has `Project: personal (projectId: p-1)` and `#repo:notes-graph`
- **THEN** only `notes-graph` is looked up

#### Scenario: a project with no repository

- **WHEN** the text has `Project: misc (projectId: p-2)` and nothing matches `misc`
- **THEN** the task has no repository of its own and is not refused

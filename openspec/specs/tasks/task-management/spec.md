# task-management Specification

## Purpose
The `wf task` commands and `wf create`: file a task in the tracker its project uses (Jira, Linear or local Markdown files), then list, show, update, move, close, reject and comment on it from a shell. For Markdown tasks it also covers templates, the status workflow table, deleting and editing. Agents file follow-up work with `wf task create`, so its output and its links back to the run that filed a task are part of the contract.

## Requirements

### Requirement: Task commands act in one project's tracker

`wf task create`, `show`, `update`, `transition`, `done`, `reject` and `comment` SHALL act in the tracker of one project: the one `--project` names, else the project resolved for the command (`tasks/project-resolution`). With no project at all they SHALL use the local Markdown store. A `--project` that names no configured project MUST fail with exit code 1 and `No project named '<name>'` followed by the configured projects, before anything is created or changed.

#### Scenario: a Linear project's task is shown from Linear

- **WHEN** `wf task show PEN-7 --project work` runs and project `work` tracks its tasks in Linear
- **THEN** Linear is asked, and the output has `Task: PEN-7` and a `URL:` line and no `File:` line

#### Scenario: the session, then the folder, then the current project decide

- **WHEN** `wf task show PEN-7` runs with no `--project`, first with current project `personal` (Markdown) in a folder no project has, then with `WF_PROJECT=work`, then inside a repository of `work`
- **THEN** the first prints `not found in personal (markdown)`, and the second and third find the task in Linear

#### Scenario: an unknown project

- **WHEN** `wf task show PEN-7 --project nope` or `wf task create "E2E harness" --project nope` runs
- **THEN** it exits 1 with `No project named 'nope'` and no tracker is asked

#### Scenario: no project at all

- **WHEN** `wf task create "E2E harness"` runs with no project configured
- **THEN** the task is created in the Markdown store's `default` folder as `TASK-<n>` and the output has `Project: (none) (markdown)`

#### Scenario: the project's tracker is not set up

- **WHEN** a task command runs for a Linear project and no Linear API key is found
- **THEN** the setup hints of `tasks/task-backends` are printed and the command exits 1

### Requirement: A task is created under its project's key

`wf task create <title>` SHALL create the task in the target project's tracker with `--description/-d`, `--type/-t` (default `Task`) and the project's key prefix: the Linear team or Jira project key, or the project's own name for a Markdown project. It SHALL print `Created task: <KEY>` and the project, title, type and priority. When the tracker returns no task it MUST print `The task was not created in <backend>` and exit 1.

#### Scenario: a Linear project

- **WHEN** `wf task create "E2E harness" -d why --project work` runs and `work` is a Linear project with team `PEN`
- **THEN** one task is created with summary `E2E harness`, description `why`, type `Task` and key prefix `PEN`, and the output has `Created task: PEN-7` and `Project: work (linear)`

#### Scenario: a Markdown project

- **WHEN** the same command runs with `--project personal`, a Markdown project
- **THEN** the task is created with the project's name as key prefix, as `PERSONAL-7`

### Requirement: Labels and priority are set after creation where the tracker allows

`--labels/-l` (comma-separated) and a `--priority/-p` other than `Medium` SHALL be applied to the new task right after it is created, on a tracker that can update a task from wf: Markdown and Linear. On one that cannot (Jira) wf SHALL print `labels and priority are set on markdown tasks only; set them on <KEY> in <backend> by hand`, and the task SHALL still be created with exit code 0.

#### Scenario: a Markdown task with labels and a priority

- **WHEN** `wf task create "E2E harness" --project personal --labels "a, b" --priority High` runs
- **THEN** `PERSONAL-7` is created and then updated with labels `a` and `b` and priority `High`

#### Scenario: a tracker that cannot update

- **WHEN** `--labels x` is given and the project's tracker has no update from wf
- **THEN** the command exits 0 and prints `labels and priority are set on markdown tasks only`

#### Scenario: a Linear task with labels

- **WHEN** `--labels "a, b"` is given and the project tracks its tasks in Linear
- **THEN** the new issue is updated with those of `a` and `b` that exist as Linear labels, and the notice is not printed

### Requirement: The key is the last line, and the only one under --quiet

`wf task create` SHALL print `Key: <KEY>` as the last line of its standard output. With `--quiet/-q` the key alone SHALL be the only text on standard output, and every other line (the tracker's own notices, errors, journal warnings) SHALL go to standard error. When creation fails under `--quiet`, standard output MUST stay empty.

#### Scenario: the key closes the output

- **WHEN** a task is created inside a `wf ai` session and a journal line is printed
- **THEN** the `Journal:` line comes before the last line, which is `Key: PERSONAL-7`

#### Scenario: quiet prints the key alone

- **WHEN** `wf task create "E2E harness" -d why --project work -q` runs and the tracker prints `Assigned ticket PEN-7 to current user` while creating
- **THEN** standard output is exactly `PEN-7` and a newline, and the tracker's notice is on standard error

#### Scenario: quiet and a failed creation

- **WHEN** the tracker fails to create the task under `-q`
- **THEN** the exit code is 1, standard output is empty and standard error has `was not created in linear`

### Requirement: --repo files a task for another repository

`--repo <name>` SHALL name the repository the task's work belongs in, by its folder or NotesGraph project name. wf SHALL create the task in the project that owns that repository and SHALL append `#repo:<name>` to the description unless it is already there. It MUST exit 1 without creating anything when no configured repository matches (`No configured repo named '<name>'`) or when `--project` names a project other than the owner.

#### Scenario: a task for the workflow repo, filed from another repo

- **WHEN** `wf task create "E2E harness" -d why --repo workflow` runs in a session of project `personal`, which owns `workflow`
- **THEN** the task's description is `why`, a blank line, then `#repo:workflow`

#### Scenario: the repo picks the project

- **WHEN** `--repo workflow` is given in a folder of project `work`, with no `--project`
- **THEN** the task is created in `personal`, the project that owns `workflow`

#### Scenario: a repo that is not configured, or not the project's

- **WHEN** `--repo nope` is given, or `--repo workflow --project work`
- **THEN** it exits 1 with `No configured repo named 'nope'`, or `'workflow' belongs to project 'personal', not 'work'`, and nothing is created

### Requirement: A task filed in an agent run links the run

Inside a NotesGraph agent run, when `NOTESGRAPH_RUN` and `NOTESGRAPH_RUN_URL` are set, `wf task create` SHALL add a line to the description: `Filed by agent run "<title>": <url>`, or `Filed by agent run: <url>` when `NOTESGRAPH_RUN_TITLE` is empty. The line SHALL come after the given description and before any `#repo:` tag. Outside a run nothing SHALL be added.

#### Scenario: filed by a run

- **WHEN** a task is created with `-d why` inside a run whose title and URL are set
- **THEN** the description starts with `why`, a blank line, and holds `Filed by agent run "<title>": <url>`

#### Scenario: with a repo tag

- **WHEN** the same run passes `--repo workflow`
- **THEN** the description ends with a blank line and `#repo:workflow`, after the run's line

#### Scenario: outside a run

- **WHEN** a task is created with `-d why` and no run variables are set
- **THEN** the description is `why`

### Requirement: A new task is listed in today's journal inside a session

`wf task create` SHALL also list the new task in today's NotesGraph journal when `--journal` is given, or by default inside a `wf ai` session (`WF_PROJECT` is set); `--no-journal` SHALL turn it off. When the journal cannot be written the task SHALL still be created with exit code 0, and `Not added to today's journal: <reason>` SHALL go to standard error. The line's form and heading are specified in `notes/journal-tasks`.

#### Scenario: outside a session the journal is left alone unless asked

- **WHEN** `wf task create "E2E harness" --project personal` runs outside a session, then again with `--journal`
- **THEN** the first makes no NotesGraph call, and the second adds `- [ ] PERSONAL-7 E2E harness` to today's note

#### Scenario: NotesGraph cannot be reached

- **WHEN** a task is created inside a session and NotesGraph is not reachable
- **THEN** the exit code is 0, `Created task: PERSONAL-7` is printed and so is `Not added to today's journal`

### Requirement: --start marks a filed task in progress

With `--start`, `wf task create` SHALL move the new task to in progress in its tracker and mark its journal line in progress, with a note linking the agent run when there is one, and print `In progress: <KEY>`. It SHALL NOT create a branch or worktree. A step that fails SHALL be a warning on standard error. Without `--start`, inside an agent run or a `wf ai` session, it SHALL print that the task is left as a to-do.

#### Scenario: a run takes on the task it files

- **WHEN** `wf task create "E2E harness" --start` runs inside an agent run
- **THEN** the tracker moves `PERSONAL-7` to in progress, the journal line gets status `in-progress` with a note holding the run's URL, and the output has `In progress: PERSONAL-7` with `Key: PERSONAL-7` last

#### Scenario: without --start

- **WHEN** a run creates a task without `--start`
- **THEN** the output has `Left as a to-do` and names `--start`, and the journal line's status is not changed

### Requirement: A task can be created from a template in a Markdown project

`wf task create --template <name>` SHALL create the task from a template of the target project: its type, priority, labels and description text. Templates exist for Markdown projects only: on another tracker the command MUST exit 1 with `Templates exist for markdown projects only`. An unknown template name MUST exit 1 with `Template '<name>' not found`.

#### Scenario: a template on a Linear project

- **WHEN** `wf task create "E2E harness" --project work --template bug` runs
- **THEN** it exits 1 with `Templates exist for markdown projects only`

#### Scenario: a template on a Markdown project

- **WHEN** the same command runs with `--project personal`
- **THEN** it exits 0 and prints `Created task: <KEY> (from template: bug)`, the title and `Key: <KEY>`; with `-q` the key is the only output

#### Scenario: an unknown template

- **WHEN** `wf task create "E2E harness" --project personal --template nope` runs
- **THEN** it exits 1 with `Template 'nope' not found` and no task is created

### Requirement: Templates are kept per Markdown project

Templates SHALL be kept per project in `~/.wf/tasks/<project>/templates.yaml`; the `wf task template` commands act on the session's or current project's file. While that file does not exist, three built-in templates SHALL be offered: `bug` (Bug, High, label `bug`), `feature` (Story, Medium, label `feature`) and `task` (Task, Medium). Adding a template SHALL write the file with what it held before plus the new one, so the first template added replaces the built-in three.

#### Scenario: a project with no templates file

- **WHEN** `wf task template list` runs in a project that has no `templates.yaml`
- **THEN** it lists `bug`, `feature` and `task`

#### Scenario: the first template added

- **WHEN** `wf task template add spike --type Story` runs in that project
- **THEN** `templates.yaml` is written holding `spike` only, and `list` then shows `spike` and no built-in template

### Requirement: wf task template lists, shows and adds templates

`wf task template list` SHALL list the templates with their type, priority and labels, and `show <name>` SHALL print one with its description text. `add <name>` SHALL save a template with `--type` (default `Task`), `--priority` (default `Medium`), `--labels` (comma-separated) and `--description/-d` (default: a `## Description` and a `## Notes` heading), and print `Added template: <name>`.

#### Scenario: a template added and shown

- **WHEN** `wf task template add spike --type Story --labels "research, timebox"` runs, then `wf task template show spike`
- **THEN** the second prints `Template: spike`, `Type: Story`, `Priority: Medium`, `Labels: research, timebox` and the default description text

#### Scenario: an unknown template

- **WHEN** `wf task template show nope` runs
- **THEN** it prints `Template 'nope' not found`

#### Scenario: no name, or another action

- **WHEN** `wf task template add` runs with no name, or `wf task template remove bug` runs
- **THEN** the first prints `Template name required`, and the second `Unknown action: remove` and `Available actions: list, add, show`

### Requirement: Jira and Linear tasks are listed grouped by key prefix

`wf task list` SHALL read the tracker named by `task_backend` in the effective config (default `jira`), or by `--on jira|linear|markdown`. For Jira and Linear it SHALL pass `--project/-p` and `--status/-s` to the tracker as filters and print the tasks grouped by key prefix: for each, key, title, link when known, status, type, priority and labels. With no task it SHALL print `No tasks found.`, or the variant naming the project or the status.

#### Scenario: a Linear listing

- **WHEN** `wf task list --on linear` runs and Linear returns `ENG-123` in state `In Progress`
- **THEN** the output has a `Project: ENG` group with `ENG-123: <title>`, a `Link:` line and `Status: In Progress | Type: ... | Priority: ...`

#### Scenario: nothing matches a status

- **WHEN** `wf task list --status "In Review"` runs and the tracker returns no task
- **THEN** it prints `No tasks found with status 'In Review'.`

#### Scenario: nothing in a project

- **WHEN** `wf task list -p ENG -s Done` runs and the tracker returns no task
- **THEN** it prints `No tasks found in project 'ENG'.`

#### Scenario: the tracker is not set up

- **WHEN** `wf task list --on linear` runs with current project `work` and no Linear API key is found
- **THEN** it prints `Pulling tasks from Linear based on current project: work`, the setup hints, and `Failed to connect to Linear. Please check your configuration.`, and exits 0

#### Scenario: a key with no dash

- **WHEN** a listed task's key has no dash
- **THEN** it is printed under `Project: Unknown`

### Requirement: Listed tasks are ordered by status

Within a group, `wf task list` SHALL order tasks by status and then by key as text. The status order is: Triage, Backlog, To Do, Todo and Open; then In Progress; In Review; Verification; Blocked; then Done, Closed and Resolved; then Canceled, Cancelled and Rejected; any other status last. Groups SHALL be in alphabetical order.

#### Scenario: open work before finished work

- **WHEN** a group holds `PEN-3` (Done), `PEN-1` (In Review) and `PEN-2` (To Do)
- **THEN** they are printed as `PEN-2`, `PEN-1`, `PEN-3`

### Requirement: Markdown tasks are listed by project folder

For the Markdown store, `wf task list` SHALL list one project folder: `--project/-p`, else the current project's, else `default`; `--status/-s` keeps the tasks whose status matches, ignoring case. `--all/-a` SHALL list the tasks of every project folder that holds task files. Tasks SHALL be grouped by project folder.

#### Scenario: one project, one status

- **WHEN** `wf task list --on markdown -p personal -s "to do"` runs
- **THEN** only tasks under `~/.wf/tasks/personal/` whose status is `To Do` are printed, under `Project: personal`

#### Scenario: every project

- **WHEN** `wf task list --on markdown --all` runs and no folder holds a task
- **THEN** it prints `No tasks found in any project.`

#### Scenario: every project with a status

- **WHEN** `wf task list --on markdown --all -s Done` runs
- **THEN** the tasks of every project folder are printed whatever their status; `--status` is not applied with `--all`

### Requirement: A task is shown with its fields and next statuses

`wf task show <KEY>` SHALL print the task's key, title, status, type, priority, created and updated dates and, when present, assignee, reporter, labels, components, fix versions, due date, web URL (`URL:`), file path (`File:`), description and the statuses it can move to (`Available Transitions:`).

#### Scenario: a Markdown task

- **WHEN** `wf task show PERSONAL-1 --project personal` runs
- **THEN** the output has `Task: PERSONAL-1` and a `File:` line with the task file's path

### Requirement: wf task show reports a missing task or an error and exits 0

When no task has the key, `wf task show` SHALL print `Task '<KEY>' not found in <project> (<backend>)`, with `the markdown store` as the project when there is none, and exit 0. An error while reading SHALL print `Error: <reason>` and exit 0. Only Linear fetches the one issue: a Markdown task SHALL be looked for in the folder of the session's or current project, and a Jira issue among up to 100 issues assigned to the user.

#### Scenario: a missing task

- **WHEN** `wf task show PEN-7` runs in project `personal`, which has no such task
- **THEN** it prints `Task 'PEN-7' not found in personal (markdown)` and exits 0

#### Scenario: a Markdown task in another project's folder

- **WHEN** `wf task show NOTES-1 --project notes` runs while the current project is `personal`, both Markdown projects
- **THEN** it prints `Task 'NOTES-1' not found in notes (markdown)`, because the folder searched is `personal`

#### Scenario: a Jira issue

- **WHEN** `wf task show ACME-5` runs in a Jira project and the issue is among the user's assigned issues
- **THEN** the output ends with an `Error:` line, because the Jira tracker cannot list the statuses a task can move to

### Requirement: A task's title, description, priority and labels can be updated

`wf task update <KEY>` SHALL change the title (`--title`), description (`--description/-d`) and priority (`--priority/-p`), and SHALL add (`--add-labels`) or remove (`--remove-labels`) comma-separated labels from the task's current ones. With no option it SHALL print `No updates specified` and change nothing. It MUST exit 1 when the task is not found, or when the tracker refuses, printing `<KEY>: <the tracker's message>`.

#### Scenario: a title reaches Linear

- **WHEN** `wf task update PEN-7 --title "Fleet e2e: policy execution, rig launcher" --project work` runs
- **THEN** Linear receives that title for `PEN-7` and the command prints `Updated task: PEN-7`

#### Scenario: labels are added to the current ones

- **WHEN** `wf task update PEN-7 --add-labels "unneeded, review" --project work` runs on a task with no labels
- **THEN** the tracker receives the labels `review` and `unneeded`

#### Scenario: the tracker refuses

- **WHEN** `wf task update BOOM-1 --title x --project work` runs and the tracker says the issue does not exist
- **THEN** it exits 1 and prints the tracker's message

#### Scenario: labels for a task that is not found

- **WHEN** `wf task update PEN-99 --add-labels x --project work` runs and there is no `PEN-99`
- **THEN** it prints `No updates specified` and exits 0, because the labels are worked out from the task's current ones

### Requirement: A move to a status the task cannot reach is refused

`wf task transition <KEY> <status>` SHALL move the task to that status. When the tracker lists the statuses the task can move to, a status that is not among them, compared ignoring case, MUST be refused with `Invalid transition. Available: <list>` and exit code 1, and nothing is changed. It MUST also exit 1 when the task is not found or the tracker reports an error.

#### Scenario: the status in any case

- **WHEN** `wf task transition PEN-7 done --project work` runs and the task can move to `Todo`, `In Progress` and `Done`
- **THEN** the task is moved, the command prints `Transitioned PEN-7 to: done` and exits 0

#### Scenario: a status that is not offered

- **WHEN** `wf task transition PEN-7 Shipped --project work` runs
- **THEN** it prints `Invalid transition. Available: Todo, In Progress, Done`, exits 1 and moves nothing

### Requirement: A task can be closed as done from any status

`wf task done <KEY>` (also `wf task close`) SHALL close the task as done from any status, skipping the workflow's steps in between and shipping nothing, and print `Closed <KEY> (status: <status>)`. `--note/-n` SHALL be saved as a comment on the task. It MUST exit 1 when the task is not found, and exit 1 with `<KEY> is closed, but the note wasn't saved` when saving the comment raises an error.

#### Scenario: closed with a note

- **WHEN** `wf task done PEN-7 --note "merged in #106" --project work` runs
- **THEN** it prints `Closed PEN-7 (status: Done)` and the task gets the comment `merged in #106`

#### Scenario: no such task

- **WHEN** `wf task done PEN-8 --note x --project work` runs and there is no `PEN-8`
- **THEN** it exits 1 and no comment is added

### Requirement: A task that will not be done can be rejected

`wf task reject <KEY>` SHALL close a task that will not be done: status `Rejected` for a Markdown task, the team's rejected or canceled state for a Linear issue. It SHALL print `Rejected <KEY> (status: <status>)`, and `--reason/-r` SHALL be saved as the comment `Rejected: <reason>`. It MUST exit 1 with `not found in <project> (<backend>), or it has no rejected state` when there is no such task or no such state.

#### Scenario: rejected with a reason

- **WHEN** `wf task reject PEN-7 --reason "one memory note is enough" --project work` runs
- **THEN** it prints `Rejected PEN-7 (status: Canceled)` and the task gets the comment `Rejected: one memory note is enough`

#### Scenario: no such task or state

- **WHEN** `wf task reject PEN-8 --reason x --project work` runs and there is no `PEN-8`
- **THEN** it exits 1 and no comment is added

### Requirement: A tracker that cannot do an operation says so

When the project's tracker has no way to update, move, close or reject a task from wf, the command MUST exit 1 with `<backend> tasks cannot be updated from wf yet` (or `transitioned`, `closed`, `rejected`). Today the Jira tracker has none of the four.

#### Scenario: closing where the tracker cannot

- **WHEN** `wf task done PERSONAL-1 --project personal` runs against a tracker with no close operation
- **THEN** it exits 1 with `cannot be closed from wf yet`

#### Scenario: rejecting where the tracker cannot

- **WHEN** `wf task reject PERSONAL-1 --project personal` runs against a tracker with no reject operation
- **THEN** it exits 1 with `cannot be rejected from wf yet`

### Requirement: Comments can be listed and added

`wf task comment list <KEY>` SHALL print each comment as `#<id> - <author> (<date>)` and its text, or `No comments found on task <KEY>`. `wf task comment add <KEY> <text>` SHALL add a comment, on Markdown with `$USER` as its author, and print `Added comment #<id> to task <KEY>`. A tracker error on `add` MUST exit 1 with `<KEY>: <message>`; when the tracker gives back no comment it SHALL print `Failed to add comment to task <KEY>` and exit 0. Both take `--project`.

#### Scenario: a comment reaches Linear

- **WHEN** `wf task comment add PEN-7 "Split 2026-11-12" --project work` runs, then `wf task comment list PEN-7 --project work`
- **THEN** the first prints `Added comment #c-1 to task PEN-7` and only Linear gets the comment, and the second shows `Split 2026-11-12`

#### Scenario: a comment on a task that is not there

- **WHEN** `wf task comment add PERSONAL-99 "note" --project personal` runs and the Markdown store has no `PERSONAL-99`
- **THEN** it prints `Failed to add comment to task PERSONAL-99` and exits 0

### Requirement: Comments are edited and deleted by number

`wf task comment edit <KEY> <id> <text>` and `wf task comment delete <KEY> <id>` SHALL change or remove the comment with that id, which MUST be a whole number, and print `Updated comment #<id> on task <KEY>` or `Deleted comment #<id> from task <KEY>`. When the tracker does not do it they SHALL print `Failed to update comment #<id> on task <KEY>` or `Failed to delete comment #<id> from task <KEY>` and exit 0. Both take `--project`.

#### Scenario: a comment that is not there

- **WHEN** `wf task comment delete PEN-7 9 --project work` runs and the task has no comment 9
- **THEN** it prints `Failed to delete comment #9 from task PEN-7` and exits 0

#### Scenario: an id that is not a number

- **WHEN** `wf task comment edit PEN-7 abc "text"` runs
- **THEN** the command is refused as a usage error before any tracker is asked

### Requirement: Markdown task files can be deleted and opened

`wf task delete <KEY>` SHALL delete a task's file from the local Markdown store, in whichever project folder holds it, after a yes/no confirmation that `--force` skips. `wf task edit <KEY>` SHALL open that file in `$EDITOR` (default `code`). Both act on the Markdown store only and SHALL print `Task '<KEY>' not found` when no file has that key.

#### Scenario: delete without confirming

- **WHEN** `wf task delete PERSONAL-3` runs and the user answers no
- **THEN** it prints `Cancelled` and the file stays

#### Scenario: forced delete

- **WHEN** `wf task delete PERSONAL-3 --force` runs and `~/.wf/tasks/personal/personal-3.md` exists
- **THEN** the file is removed and `Deleted task: PERSONAL-3` is printed

#### Scenario: opening a task

- **WHEN** `wf task edit PERSONAL-3` runs with `EDITOR=vim`
- **THEN** `vim` is run on the task's file and, when it ends without error, `Opened PERSONAL-3 in vim` is printed

#### Scenario: a Linear key

- **WHEN** `wf task delete PEN-7 --force` or `wf task edit PEN-7` runs and `PEN-7` is a Linear issue
- **THEN** it prints `Task 'PEN-7' not found`; Linear is not asked

### Requirement: The Markdown workflow table can be shown and extended

`wf task workflow show` SHALL print, for the current project's Markdown tasks, each status and the statuses it can move to. `set-transition <from> <to>` SHALL add one move and save the table to `~/.wf/tasks/<project>/workflow.yaml`. Without that file the table is: To Do to In Progress or Rejected; In Progress to In Review, To Do or Rejected; In Review to Done, In Progress or Rejected; Done to In Progress; Rejected to To Do.

#### Scenario: the default table

- **WHEN** the workflow of a project with no `workflow.yaml` is read
- **THEN** `Rejected` can be reached from `To Do`, `In Progress` and `In Review` but not from `Done`, and `Rejected` leads only to `To Do`

#### Scenario: a move is added

- **WHEN** `wf task workflow set-transition "To Do" Done` runs
- **THEN** `workflow.yaml` is written with the whole table, `To Do` now also leading to `Done`, and `Added transition: To Do → Done` is printed

#### Scenario: one status only, or another action

- **WHEN** `wf task workflow set-transition "To Do"` runs, or `wf task workflow reset`
- **THEN** the first prints `Both from and to status required`, and the second `Unknown action: reset` and `Available actions: show, set-transition`; nothing is written

### Requirement: wf task project lists and creates task folders

`wf task project list` SHALL list the Markdown store's project folders that hold a task file, marking the current project with `(current)`, or print `No task projects found.` `wf task project create <name>` SHALL make the folder `~/.wf/tasks/<name, lower case>` and print `Created project: <name>`; it adds no project to the config. `create` or `switch` with no name SHALL print `Project name required`, and any other action `Available actions: list, create, switch`.

#### Scenario: a folder with no task yet

- **WHEN** `wf task project create ideas` runs, then `wf task project list`
- **THEN** `~/.wf/tasks/ideas/` exists and `ideas` is not in the list until it holds a task

#### Scenario: no name, or another action

- **WHEN** `wf task project create` runs with no name, or `wf task project remove ideas`
- **THEN** the first prints `Project name required`, and the second `Unknown action: remove` and `Available actions: list, create, switch`

### Requirement: wf task project switch sets the current project

`wf task project switch <name>` SHALL make a configured project the current one and print `Switched to project: <name>`; inside a session pinned to another project by `WF_PROJECT` it SHALL also say that commands there keep acting on the pinned project. For a name that is a task folder but no configured project it SHALL print `Switched to markdown project: <name>` and change nothing. Any other name SHALL print `Project '<name>' not found`.

#### Scenario: switching inside a pinned session

- **WHEN** `wf task project switch work` runs in a session with `WF_PROJECT=personal`
- **THEN** it prints `Switched to project: work` and a note that the session is pinned to `personal`, with `--project work` as the way to override one command

#### Scenario: an unknown project

- **WHEN** `wf task project switch nope` runs and no configured project or task folder has that name
- **THEN** it prints `Project 'nope' not found`

#### Scenario: a task folder that is no configured project

- **WHEN** `wf task project switch ideas` runs, `~/.wf/tasks/ideas/` holds a task and no configured project is named `ideas`
- **THEN** it prints `Switched to markdown project: ideas` and the current project is unchanged

### Requirement: wf create files a task without starting it

`wf create <title> [description]` SHALL create a task in the tracker of the effective config, with `--issue-type` (default `Task`), and print `Creating task...`, `Created task <KEY>: <title>` and, when the tracker has a link, `View in <Jira|Linear>: <link>`. It SHALL NOT move the task to in progress, create a branch, or make it the current task. When the tracker returns no task it SHALL print `Failed to create task` and exit 0.

#### Scenario: a task for later

- **WHEN** `wf create "Rotate the keys" --issue-type Bug` runs with a Linear tracker
- **THEN** a Linear issue is created, its key, title and link are printed, and the current task and branch are unchanged

#### Scenario: the tracker creates nothing

- **WHEN** `wf create "Rotate the keys"` runs and the tracker fails to create the issue
- **THEN** the tracker's own failure line is followed by `Failed to create task`, and the exit code is 0

### Requirement: wf task with no subcommand prints its help

`wf task` and `wf task comment` run with no subcommand SHALL print their list of subcommands and ask no tracker. `wf task close` SHALL work as `wf task done` and SHALL NOT be listed in the help.

#### Scenario: no subcommand

- **WHEN** `wf task` runs
- **THEN** the help lists `create`, `list`, `show`, `update`, `transition`, `done`, `reject`, `delete`, `project`, `template`, `workflow`, `edit`, `backend` and `comment`, and not `close`

### Requirement: wf get-tasks prints open assigned tasks for completion

The hidden command `wf get-tasks` SHALL print one line per task that the tracker of the global config lists as the user's open assigned work (`tasks/task-backends`), as `<KEY>:<title>` with the title trimmed. The shell completion scripts read these lines into `~/.wf/task_cache`.

#### Scenario: two open tasks

- **WHEN** `wf get-tasks` runs and the tracker has two open tasks assigned to the user
- **THEN** it prints two lines, each a key, a colon and the title

# task-backends Specification

## Purpose
wf keeps tasks in one of three trackers: Jira, Linear, or Markdown files under `~/.wf/tasks`. Commands ask the tracker through one set of operations (find or create, pick, list, move, comment, link), so `wf start`, `wf done` and `wf task` read the same on each. This spec says how the tracker is chosen, where its credentials come from, and what each tracker does for those operations.

## Requirements

### Requirement: The tracker is chosen by task_backend

wf SHALL choose the tracker from the `task_backend` config key: `jira` (the default when the key is unset), `linear` or `markdown`. For any other value it SHALL print `Unknown backend type: <value>` and `Supported backends: jira, linear, markdown`, and give the calling command no tracker.

#### Scenario: an unknown value

- **WHEN** the config has `task_backend: trello`
- **THEN** wf prints `Unknown backend type: trello` and the supported three, and the command has no tracker

#### Scenario: no value

- **WHEN** the config has no `task_backend`
- **THEN** the Jira tracker is used

### Requirement: Missing tracker settings are reported with setup hints

When the Jira tracker has no `jira.url`, no `jira.email` or no token, or the Linear tracker has no API key, wf SHALL print `<Jira|Linear> configuration incomplete: <the missing setting>` followed by setup hints, and give the calling command no tracker. The hints are, for Jira, `wf init` or switching with `wf task backend linear` or `wf task backend markdown`; for Linear, `wf config linear-token` and `wf config set linear.team <TEAM-KEY>`.

#### Scenario: Linear with no API key

- **WHEN** the tracker is Linear and no API key is found
- **THEN** wf prints `Linear configuration incomplete` naming `linear.api_key`, then the `wf config linear-token` hint

#### Scenario: Jira with no address

- **WHEN** the tracker is Jira and the global config has no `jira.url`
- **THEN** wf prints `Jira configuration incomplete: 'url'`, then the `wf init` hint and the two `wf task backend` commands

### Requirement: wf task backend shows and switches the tracker

`wf task backend` or `wf task backend show` SHALL print the tracker of the global config and the commands that switch to the others. `wf task backend <jira|linear|markdown>` SHALL write the name to `task_backend` in the global config; any other name SHALL print `Unknown backend: <name>` and change nothing. After a switch to Linear it SHALL say which of the API key and the default team is still missing.

#### Scenario: switching to markdown

- **WHEN** `wf task backend markdown` runs
- **THEN** the global config has `task_backend: markdown` and wf prints `Switched to markdown backend` and that tasks are stored in `~/.wf/tasks/`

#### Scenario: an unknown name

- **WHEN** `wf task backend trello` runs
- **THEN** wf prints `Unknown backend: trello` and the config is unchanged

### Requirement: Jira credentials come from the global config and the Keychain

The Jira tracker SHALL sign in with basic authentication to `jira.url` as `jira.email`, both from the global config. The token SHALL be the one in the system Keychain (service `workflow.jira`, account `api_token`) when there is one, else `jira.token` in the global config. `wf config config-set-jira-token <token>`, `config-delete-jira-token` and `config-migrate-jira-token` SHALL store the token in the Keychain, remove it, and move it there from the config file.

#### Scenario: a token in both places

- **WHEN** the Keychain holds a Jira token and the config file holds another under `jira.token`
- **THEN** the Keychain's token is used

#### Scenario: migrating the token

- **WHEN** `wf config config-migrate-jira-token` runs and the config file has `jira.token`
- **THEN** the token is saved to the Keychain, removed from the config file, and wf prints `Token migrated to Keychain successfully`

### Requirement: The Linear API key comes from the environment, the Keychain or the config

The Linear API key SHALL be taken from the `LINEAR_API_KEY` environment variable, else the system Keychain (service `workflow.linear`, account `api_key`), else `linear.api_key` in the global config. It SHALL NOT be read from a project's settings. For `team`, `workspace`, `states`, `project` and `project_id`, a project's `linear` block SHALL override the global `linear` block.

#### Scenario: the environment wins

- **WHEN** `LINEAR_API_KEY` is set and the Keychain holds another key
- **THEN** the key from the environment is used

#### Scenario: a project's own team

- **WHEN** the global config has `linear.team: GLOBAL` and the project has `linear.team: PEN`
- **THEN** commands acting on that project use team `PEN` with the same API key

### Requirement: wf config stores, checks and removes the Linear key

`wf config linear-token [key]` SHALL save the key to the Keychain, asking for it with hidden input when it is not given, then check it by printing the signed-in user and the team keys; a failed check SHALL be a warning and the key stays saved. When the Keychain cannot be written it SHALL suggest `LINEAR_API_KEY`. `wf config linear-token-delete` SHALL remove the key, and `wf config linear-migrate-token` SHALL move `linear.api_key` from the config file into the Keychain.

#### Scenario: a key that works

- **WHEN** `wf config linear-token <key>` runs with a valid key for a workspace with teams `ENG` and `OPS` and no default team set
- **THEN** wf prints that the key was saved, `Authenticated as <name>`, `Teams: ENG, OPS` and the hint to set `linear.team`

#### Scenario: nothing to migrate

- **WHEN** `wf config linear-migrate-token` runs and the config file has no `linear.api_key`
- **THEN** wf prints `No API key found in config`

### Requirement: wf config shows Linear teams, states and what moves resolve to

`wf config linear-teams` SHALL list every Linear team with its workflow states in board order and each state's type, marking the default team. `wf config linear-status` SHALL print whether an API key was found, the default team and the workspace slug, and the state that each of in progress, review and done resolves to, marked `configured` or `auto-detected`.

#### Scenario: status without a key

- **WHEN** `wf config linear-status` runs and no API key is found
- **THEN** wf prints `API key: ❌ missing` and `Store a key with: wf config linear-token`, and asks Linear nothing

### Requirement: Linear is reached over its GraphQL API with the key as the Authorization header

The Linear tracker SHALL send GraphQL requests to `https://api.linear.app/graphql` with the API key as the whole `Authorization` header (no `Bearer` prefix) and a 30 second timeout. It SHALL report as errors: no connection (`could not reach the Linear API`), HTTP 401 or 403 (the key was rejected, with where to make a new one), a reply that is not JSON (with its first 200 characters), GraphQL `errors`, and a mutation answered with `success: false`.

#### Scenario: the key is sent as given

- **WHEN** the tracker is built with the key `lin_api_test`
- **THEN** the `Authorization` header is exactly `lin_api_test`

#### Scenario: a rejected key

- **WHEN** Linear answers HTTP 401
- **THEN** the error says the key was rejected and names `linear.app/<team-name>/settings/account/security/api-keys` and `wf config linear-token`

#### Scenario: a reply that is not JSON

- **WHEN** Linear answers HTTP 502 with an HTML body
- **THEN** the error says `non-JSON` and quotes the start of the body

#### Scenario: a mutation that did not succeed

- **WHEN** `issueUpdate` comes back with `success: false`
- **THEN** it is an error naming `issueUpdate`

### Requirement: Linear reads are bounded

A Linear read SHALL ask for at most: 100 issues in a listing or in the open assigned list, 100 comments of an issue, 250 labels of the team plus 250 workspace labels, 250 projects, 250 users, and 10 projects in a project lookup. Teams SHALL be read 25 to a page and each team's workflow states 50 to a page, through every page.

#### Scenario: a workspace with more than 25 teams

- **WHEN** Linear reports a further page of teams
- **THEN** the tracker asks for the next page until none is left

### Requirement: A Linear team is resolved from the key prefix or the default

The Linear tracker SHALL work in the team named by the issue key's prefix or by the caller, else `linear.team`. A key that matches no team MUST fail with `No Linear team with key '<KEY>'` and the available keys. With no team named it SHALL use the workspace's only team, and MUST fail when there are several, naming them and `wf config set linear.team <KEY>`.

#### Scenario: an unknown team key

- **WHEN** team `NOPE` is asked for in a workspace whose only team is `ENG`
- **THEN** the error has `Available teams: ENG`

#### Scenario: one team and no default

- **WHEN** `linear.team` is unset and the workspace has only `ENG`
- **THEN** `ENG` is used

#### Scenario: several teams and no default

- **WHEN** `linear.team` is unset and the workspace has `ENG` and `OPS`
- **THEN** the error names `linear.team`

### Requirement: Jira and Linear find an issue by key or create one from text

Given text shaped like an issue key (a letter, then letters or digits, a dash, a number; any case), Jira and Linear SHALL return that issue. When it does not exist they SHALL create one titled with the key: Jira in the project named by the prefix, Linear in the team named by the prefix, with the number Linear assigns. Any other text SHALL create an issue titled with the text and described `Auto-created ticket from: '<text>'`. Any other error SHALL print `Error accessing issue` and give nothing.

#### Scenario: what counts as a key

- **WHEN** the text is `ENG-123`, `eng-123` or `A1-9`
- **THEN** it is read as a key; `fix the servo preflight`, `ENG-` and `-123` are not

#### Scenario: free text on Linear

- **WHEN** the text is `fix the servo` and Linear creates `ENG-500` for it
- **THEN** the issue `ENG-500` is returned

#### Scenario: a missing Linear issue

- **WHEN** `ENG-999` is asked for and Linear has no such issue
- **THEN** the lookup fails with `does not exist or you do not have permission to see it`, and find-or-create makes a new issue in team `ENG`, saying that Linear assigns the number

### Requirement: Markdown finds a task by key or creates one from text

The Markdown tracker SHALL return the task whose file is named after the key, in any project folder. For key-shaped text with no such file it SHALL create a task with exactly that key, titled with the key, in the folder named after the key's letters when that folder exists, else in the current project's folder. For any other text it SHALL create a task keyed `TASK-<n>` in the current project's folder, titled with the text.

#### Scenario: a key with no file

- **WHEN** `PERSONAL-40` is asked for, no file has that key, and `~/.wf/tasks/personal/` exists
- **THEN** `~/.wf/tasks/personal/personal-40.md` is created with key and title `PERSONAL-40` and status `To Do`

### Requirement: The user picks a task from a completion prompt

When a command asks the user to pick a task, Jira and Linear SHALL show a `Task:` prompt with fuzzy completion over the user's open assigned issues, each as `<KEY> [<status>] <title>`; text that is not one of them SHALL create a new issue from that text. The Markdown tracker SHALL show `Select task:` over the current project's tasks as `<KEY>: <title>`, and SHALL print `No tasks found` when there are none.

#### Scenario: typed text that is no listed task

- **WHEN** the user types `tidy the logs` at the `Task:` prompt on Linear
- **THEN** wf prints that it was not found in existing tasks and creates a new issue titled `tidy the logs`

### Requirement: Each tracker lists the user's open assigned work

For pickers and completion, Jira SHALL list the issues matching `assignee = currentUser() AND statuscategory != Done`, newest update first. Linear SHALL list up to 100 issues assigned to the key's user whose state type is not `completed` or `canceled`, newest update first, limited to the configured Linear project when there is one. Markdown SHALL list every task in the current project's folder, whatever its status.

#### Scenario: Linear with no project scope

- **WHEN** the open assigned list is read and no Linear project is configured
- **THEN** the filter sent is only that the state type is not `completed` or `canceled`

#### Scenario: Linear scoped to a project

- **WHEN** `linear.project_id` is `proj-uuid`
- **THEN** the filter also requires the project id `proj-uuid`, and no project lookup is made

### Requirement: A Jira issue is moved through a transition matched by name

To move a Jira issue, wf SHALL use the first transition Jira offers whose name, ignoring case, is the target or one of: for in progress `in progress`, `start progress`, `start work`; for review `code review`, `in review`, `for review`, `peer review`, `review`; for done `done`, `mark as done`, `complete`, `close`, `closed`, `resolve`. With none it MUST fail with `No transition found for '<target>'` and the transitions Jira offers.

#### Scenario: a site that calls it Start Progress

- **WHEN** an issue is moved to in progress and Jira offers `Start Progress` and `Close`
- **THEN** `Start Progress` is used

#### Scenario: no review transition

- **WHEN** an issue is moved to review and Jira offers only `Start Progress` and `Close`
- **THEN** the move fails with `No transition found for 'Code Review'. Available transitions: Start Progress, Close`

### Requirement: A Linear issue is moved to a state resolved from config, name or type

To move a Linear issue to in progress, review or done, wf SHALL pick the team's state in this order: the name in `linear.states.in_progress`, `.review` or `.done`; a state named like the target; the first state of type `started` (in progress and review) or `completed` (done). A configured name that matches no state SHALL print a warning and fall through. With no match it MUST fail, listing the team's states and the `wf config set linear.states.<target>` hint.

#### Scenario: conventional names

- **WHEN** the team has `Backlog`, `Todo`, `In Progress`, `In Review` and `Done`
- **THEN** in progress, review and done resolve to `In Progress`, `In Review` and `Done`

#### Scenario: config wins

- **WHEN** `linear.states.review` is `Todo`
- **THEN** review resolves to `Todo`

#### Scenario: a configured state that does not exist

- **WHEN** `linear.states.done` is `Shipped To Prod` and the team has no such state
- **THEN** a warning with `not found` is printed and done resolves to `Done`

#### Scenario: only custom names

- **WHEN** the team has `Icebox` (backlog), `Cooking` (started) and `Landed` (completed)
- **THEN** in progress and review resolve to `Cooking` and done to `Landed`

#### Scenario: nothing fits

- **WHEN** the team has only `Icebox` (backlog) and done is asked for
- **THEN** the error lists `Icebox` and names `linear.states.done`

### Requirement: Linear state names are matched exactly, then by containment

A Linear state SHALL be matched to a list of names ignoring case: first a state whose name is one of them, in the list's order, then a state whose name contains one. The names are, for in progress: `in progress`, `started`, `doing`, `wip`, `in dev`; for review: `in review`, `code review`, `peer review`, `pr review`, `reviewing`, `review`; for done: `done`, `completed`, `complete`, `closed`, `shipped`, `merged`. The team is the one named by the issue key's prefix.

#### Scenario: names that only contain the word

- **WHEN** the team's states are `Code Review (PR open)` and `Shipped to prod`
- **THEN** review resolves to the first and done to the second

#### Scenario: another team's issue

- **WHEN** `OPS-1` is moved to in progress and team `OPS` has the state `Doing`
- **THEN** `Doing` is used, not a state of the default team

### Requirement: A Markdown task is moved by writing its status

The Markdown tracker SHALL move a task by writing its `status`: `In Progress`, `In Review` or `Done` for the three moves, `Rejected` for a rejected task, and any status a caller names, as written. Closing as done and rejecting SHALL work from any status. Each write SHALL also set `updated` to the current time. A key with no file changes nothing.

#### Scenario: closed straight from To Do

- **WHEN** a task with status `To Do`, whose workflow offers only `In Progress` and `Rejected`, is closed as done
- **THEN** its status is `Done` and the statuses it can move to are `In Progress`

#### Scenario: rejected and reopened

- **WHEN** a new task is rejected
- **THEN** its status is `Rejected` and the only status it can move to is `To Do`

#### Scenario: no such task

- **WHEN** `PERSONAL-999` is closed or rejected and has no file
- **THEN** nothing is written and the caller is told there is no such task

### Requirement: Each tracker says when a task is done

A task SHALL count as done when: in Jira its status is `done`, `resolved`, `closed` or `complete`; in Linear its state type is `completed`, or its state is named `done`, `completed`, `complete`, `closed`, `shipped` or `merged`; in Markdown its status is `done`, `closed` or `completed`. Names are compared ignoring case. A check that fails SHALL count as not done.

#### Scenario: a Linear state with its own name

- **WHEN** a Linear issue is in a state named `Landed` of type `completed`
- **THEN** it counts as done

#### Scenario: a started Linear issue

- **WHEN** a Linear issue is in `In Progress` of type `started`
- **THEN** it does not count as done

### Requirement: A new Jira issue is created in the project and assigned to the user

A new Jira issue SHALL be created in the given project key, else `jira.project`, else `DEV`, in upper case, with the given summary, description and issue type (default `Task`), and then assigned to the signed-in user. A failed assignment SHALL be a warning and the issue stays. A failed creation SHALL print `Failed to create Jira issue: <reason>` and give no issue. Default field values and the active sprint are specified in `tasks/jira-custom-fields`.

#### Scenario: assignment is refused

- **WHEN** Jira creates the issue but refuses to assign it
- **THEN** wf prints `Could not auto-assign ticket` and still returns the new issue

### Requirement: A new Linear issue is assigned, typed by label and put in the active cycle

A new Linear issue SHALL be created in the resolved team, assigned to the key's user, and put in the team's active cycle unless `auto_assign_sprint` is false. An issue type other than `Task` SHALL be attached as the team or workspace label of that name when one exists; an unknown one is skipped with `Skipping unknown Linear label(s)` and never created. A failed creation SHALL print `Failed to create Linear issue: <reason>` and give no issue.

#### Scenario: assigned to the current user

- **WHEN** an issue titled `Fix the servo preflight` is created in team `ENG`
- **THEN** the request carries the team's id, that title and the current user's id as assignee

#### Scenario: a type with a matching label

- **WHEN** the issue type is `Bug` and the team has a label `Bug`
- **THEN** the request carries that label's id

#### Scenario: a type with no label

- **WHEN** the issue type is `Widget` and no label has that name
- **THEN** the request carries no label and `Skipping unknown Linear label` is printed

#### Scenario: the active cycle

- **WHEN** the team has an active cycle, first with `auto_assign_sprint` unset and then with it `false`
- **THEN** the first request carries the cycle's id and the second carries none

#### Scenario: Linear fails

- **WHEN** Linear answers the creation with an error
- **THEN** no issue is returned and `Failed to create Linear issue` is printed

### Requirement: A wf project can be scoped to one Linear project

When `linear.project` or `linear.project_id` is set, the Linear tracker SHALL limit the open assigned list and unfiltered listings to that Linear project and SHALL create new issues in it, printing `Added ticket <KEY> to project <name>`. An issue created for another team's key prefix SHALL stay out of the project. A configured project that cannot be found MUST be an error; the scope SHALL NOT widen to the whole team.

#### Scenario: new issues go into the project

- **WHEN** the scope is project `Security` (`proj-uuid`) and an issue is created
- **THEN** the request carries project id `proj-uuid` and wf prints `to project Security`

#### Scenario: another team's issue

- **WHEN** the default team is `ENG`, the scope is `Security`, and an issue is created for team `OPS`
- **THEN** the request carries team `OPS` and no project id

#### Scenario: the project is gone

- **WHEN** `linear.project` is `Gone` and Linear has no such project
- **THEN** reading the open assigned list fails with `No Linear project matches 'Gone'`

### Requirement: A Linear project is found from its URL, id, slug or name

A Linear project SHALL be found from its URL (the 12-character slug id that ends `/project/<name>-<slugId>`, with or without a tab such as `/overview`), its UUID, its slug id, or its name ignoring case. No match MUST fail with `No Linear project matches '<ref>'`. Several matches MUST fail with `'<ref>' matches <n> Linear projects; pass one project's URL` and their URLs.

#### Scenario: a project URL with a tab

- **WHEN** the reference is `https://linear.app/acme/project/security-724445b7e39e/overview`
- **THEN** Linear is asked for the project whose slug id is `724445b7e39e`

#### Scenario: a name two projects share

- **WHEN** the reference is `Security` and two projects have that name
- **THEN** the error has `matches 2 Linear projects`

### Requirement: Markdown tasks are files with front matter under ~/.wf/tasks

The Markdown tracker SHALL keep each task as `~/.wf/tasks/<project, lower case>/<key, lower case>.md`: YAML front matter between `---` lines (key, title, status, type, priority, created, updated, labels, components, fix_versions, custom_fields), then the description. A new task SHALL have status `To Do` and priority `Medium`. Its key SHALL be `<PROJECT>-<n>`, or `TASK-<n>` with no project (folder `default`), n being one more than the highest number in that folder's keys with the prefix.

#### Scenario: the first task of a project

- **WHEN** a task titled `Fix the browser daemon` is created for project `personal` in an empty store
- **THEN** `~/.wf/tasks/personal/personal-1.md` is written with key `PERSONAL-1`, status `To Do` and the description below the front matter

### Requirement: A Jira listing filters by project and status

A Jira listing SHALL return at most 100 issues. With a project it SHALL match `project = '<key>'`, and with a status `status = '<name>'`, where `to do`, `todo`, `in progress`, `in review` and `done` in any case are written `To Do`, `In Progress`, `In Review` and `Done`. With neither it SHALL list the issues assigned to the user, newest update first.

#### Scenario: no filter

- **WHEN** a listing is asked for with no project and no status
- **THEN** the query is `assignee = currentUser() ORDER BY updated DESC`

### Requirement: A Linear listing filters by team, project and state

A Linear listing SHALL return at most 100 issues, newest update first. A project filter that is a team key SHALL match that team; any other SHALL match the Linear project of that name; either replaces the configured project scope. A status SHALL match the state name ignoring case, with `to do`, `todo` and `open` read as `Todo` and `review` as `In Review`. With no project filter and no status it SHALL list only the user's own issues.

#### Scenario: a team key

- **WHEN** the project filter is `ENG`, a team key
- **THEN** the filter sent is team key `ENG`

#### Scenario: a name that is no team

- **WHEN** the project filter is `Teleop`, even with a project scope configured
- **THEN** the filter sent is the project named `Teleop`, ignoring case, and nothing else

#### Scenario: a friendly status

- **WHEN** the status is `in review`
- **THEN** the state name asked for is `In Review`, ignoring case

#### Scenario: no filter

- **WHEN** no project and no status are given
- **THEN** the filter is that the assignee is the user, plus the configured project when there is one

### Requirement: A Markdown listing reads one project folder

A Markdown listing SHALL return the tasks of one project folder (the one named, else the current project's, else `default`), newest `updated` first, and a status filter SHALL match ignoring case. A file with no front matter SHALL be left out.

#### Scenario: a note beside the tasks

- **WHEN** the folder holds two task files and a Markdown file with no front matter
- **THEN** the listing has the two tasks

### Requirement: A Linear issue is shown with a type from its labels and a named priority

A Linear issue SHALL be shown with its state's name as status and, as type, its first label named `bug`, `feature`, `story`, `epic`, `task`, `improvement`, `chore` or `spike` (any case), else `Task`. Its priority SHALL be Linear's label for it, else by number: 0 `None`, 1 `Urgent`, 2 `High`, 3 `Medium`, 4 `Low`. Created and updated SHALL be shown as dates.

#### Scenario: a Bug label

- **WHEN** an issue has the labels `Bug` and `teleop`, state `In Progress` and priority label `High`
- **THEN** it is shown with type `Bug`, status `In Progress`, priority `High` and both labels

#### Scenario: no type label and no priority label

- **WHEN** an issue has only the label `teleop`, or has priority 1 with no label for it
- **THEN** its type is `Task`, or its priority is `Urgent`

### Requirement: A Linear issue is updated in wf's own vocabulary

Updating a Linear issue SHALL accept a title, a description, a priority by name and a whole list of label names. Priority names, in any case, are `none` or `no priority`; `urgent`, `critical`, `blocker` or `highest`; `high`; `medium`, `normal` or `default`; `low`, `lowest` or `minor`. An unknown priority MUST be an error that names None, Urgent, High, Medium and Low. An unknown label SHALL be skipped with a warning. An update with nothing in it SHALL send nothing.

#### Scenario: a title and a priority

- **WHEN** issue `ENG-123` is updated with title `New title` and priority `urgent`
- **THEN** Linear receives the title and priority 1 for the issue's id

#### Scenario: an unknown priority

- **WHEN** the priority is `whenever`
- **THEN** the update fails with `unknown priority` and nothing is sent

### Requirement: A Linear issue is moved, closed or rejected by state

A Linear issue SHALL be moved to a named state by exact name ignoring case, else the first state whose name contains it; with no such state nothing is changed. Closing as done SHALL use the done state resolved as for moves. Rejecting SHALL use the first state named `rejected`, `won't do`, `wont do`, `won't fix`, `wontfix`, `canceled` or `cancelled`, else the first of type `canceled`; with neither, nothing is changed. Every other state of the team SHALL count as reachable from the current one.

#### Scenario: a state by name

- **WHEN** `ENG-123` is moved to `in review`, then to `Shipped`, in a team with no `Shipped` state
- **THEN** the first sets the `In Review` state and the second changes nothing

#### Scenario: a team with a state named for rejection

- **WHEN** the team has two `canceled` states, `Duplicate` and `Won't do`, and an issue is rejected
- **THEN** it goes to `Won't do`

#### Scenario: a team with no canceled state

- **WHEN** an issue is rejected in a team with no rejected or canceled state
- **THEN** nothing is sent to Linear

#### Scenario: where an issue can go

- **WHEN** `ENG-123` is in `In Progress`
- **THEN** the statuses it can move to include `Done` and `In Review` and not `In Progress`

### Requirement: Field names from custom_fields map to Linear's own attributes

Names under `custom_fields` SHALL map to Linear issue attributes: `priority` or `priority_label`; `label` or `labels` (comma-separated, existing labels only); `project` or `pod` (a project name); `estimate`, `points` or `story_points` (a whole number); `assignee` or `owner` (name, display name, email, or `me`); `due`, `due_date` or `duedate`; `state` or `status`. A value that cannot be mapped, and any other name, SHALL be reported and skipped while the rest is still written.

#### Scenario: a priority name

- **WHEN** `priority` is `Urgent`
- **THEN** Linear receives priority 1

#### Scenario: an unknown priority

- **WHEN** `priority` is `Spicy`
- **THEN** `Unknown Linear priority` is printed and nothing is sent

#### Scenario: labels

- **WHEN** `labels` is `Bug, teleop`, one a team label and one a workspace label
- **THEN** Linear receives both label ids

#### Scenario: a name Linear has no attribute for

- **WHEN** the field is `pod_name`
- **THEN** wf prints `no field 'pod_name'` with the supported names, and nothing is sent

#### Scenario: an estimate that is no number

- **WHEN** `estimate` is `big`
- **THEN** wf prints `must be a number` and nothing is sent

#### Scenario: a state and the user

- **WHEN** `status` is `Todo`, or `assignee` is `me`
- **THEN** Linear receives the `Todo` state's id, or the key's user id

#### Scenario: other words for the user

- **WHEN** `owner` is `self`, `currentuser` or `current_user`
- **THEN** Linear receives the key's user id, as for `me`

#### Scenario: a project or a user that is not there

- **WHEN** `project` is `Nope` and no Linear project has that name, or `assignee` matches no user
- **THEN** wf prints `No Linear project named 'Nope'`, or `No Linear user matching` the value, and that attribute is not sent

### Requirement: custom_fields defaults are applied to a new Linear issue

When a Linear issue is created, each `custom_fields` entry that has a `default_value` SHALL be applied through the same mapping, unless its `project_key` names another team. `{variables}` in the value SHALL be replaced and `value_mapping` SHALL translate it first. Labels from a default and from the issue type SHALL both be attached.

#### Scenario: a default priority

- **WHEN** `custom_fields.priority` has `default_value: High` and an issue is created
- **THEN** the request carries priority 2

#### Scenario: a default for another team

- **WHEN** that entry has `project_key: OPS` and the issue is created in team `ENG`
- **THEN** the request carries no priority

#### Scenario: a default label and a type label

- **WHEN** `custom_fields.labels` has `default_value: teleop` and the issue type is `Bug`
- **THEN** the request carries the ids of both `teleop` and `Bug`

### Requirement: Linear's active cycle answers the active-sprint question

The Linear tracker SHALL answer the active-sprint question with the team's active cycle as `id`, `name` and `state: active`; a cycle with no name is named `Cycle <number>`. A team that cannot be resolved SHALL print `Could not resolve Linear team for cycle lookup` and give none.

#### Scenario: a named cycle

- **WHEN** team `ENG` has the active cycle `Hardening`
- **THEN** the answer has that cycle's id, name `Hardening` and state `active`

#### Scenario: an unnamed cycle

- **WHEN** the active cycle is number 12 with no name
- **THEN** its name is `Cycle 12`

#### Scenario: an unknown team

- **WHEN** the cycle of team `NOPE` is asked for
- **THEN** there is no answer and the warning is printed

### Requirement: Linear answers field lookups with its built-in attributes

Asked for its fields, the Linear tracker SHALL answer with seven built-in attributes: `priority`, `labels`, `project`, `estimate`, `assignee`, `due_date` and `state`, found by name ignoring case. It SHALL give options for `priority` (None, Urgent, High, Medium, Low), `labels` (the team's and workspace's labels), `state` (the default team's states) and `project` (up to 250 projects), and none for the rest. The Markdown tracker SHALL answer every field lookup with nothing.

#### Scenario: the priority options

- **WHEN** the options of `priority` are asked for
- **THEN** they are `None`, `Urgent`, `High`, `Medium` and `Low`

#### Scenario: the state options

- **WHEN** the options of `state` are asked for and the team has `Backlog`, `Todo`, `In Progress`, `In Review` and `Done`
- **THEN** the options are those five names, in that order

#### Scenario: a name in another case

- **WHEN** the field `Priority` is looked up
- **THEN** the attribute `priority` is found, and `nope` is not found

### Requirement: Only Linear reports a task as in review

The Linear tracker SHALL count an issue as in review when its state's name contains `review`, ignoring case; a check that fails SHALL count as not in review. The Jira and Markdown trackers SHALL have no in-review answer, so `wf status` shows a task that is in review there as `State: In Progress`.

#### Scenario: a Linear issue in review

- **WHEN** a Linear issue is in the state `In Review` of type `started`
- **THEN** it counts as in review

#### Scenario: a Markdown task in review

- **WHEN** `wf status` runs on a Markdown task whose status is `In Review`
- **THEN** it prints `State: In Progress`

### Requirement: Comments are read and written in every tracker

Comments SHALL be listed, added, edited and deleted in each tracker. Jira uses its own numeric comment ids. Linear numbers an issue's comments 1, 2, 3 in the order it returns its first 100, and takes that number or the comment's UUID to edit or delete, printing `No comment #<n> on <KEY>` when there is none. Markdown keeps comments in the task file's `comments` list with id, author, text, created and updated; a new comment's id is one more than the number of comments.

#### Scenario: Linear comments are numbered from one

- **WHEN** an issue has two comments, the second with no user
- **THEN** they are listed with ids 1 and 2, the first with its author's display name and the second with author `unknown`

#### Scenario: editing by number

- **WHEN** comment 2 of `ENG-123` is edited to `revised`
- **THEN** Linear receives the update for the second comment's UUID

#### Scenario: a number that is not there

- **WHEN** comment 9 is deleted and the issue has two
- **THEN** nothing is deleted and `No comment #9` is printed

#### Scenario: a UUID instead of a number

- **WHEN** a comment is deleted by its UUID
- **THEN** Linear is asked to delete it with no lookup first

### Requirement: A comment operation that fails gives no result

On Jira and Linear a comment operation that fails SHALL print a message (`Failed to get comments`, `Failed to add comment`, `Failed to update comment`, `Failed to delete comment`) and give no result; it SHALL NOT raise. On Markdown a task or comment that is not there SHALL give no result and print nothing.

#### Scenario: a comment on a missing Markdown task

- **WHEN** a comment is added to `PERSONAL-999`, which has no file
- **THEN** nothing is written, nothing is printed and the caller gets no comment

#### Scenario: a comment on a missing issue

- **WHEN** the comments of `ENG-999` are read and Linear has no such issue
- **THEN** the list is empty and `Failed to get comments` is printed

### Requirement: Each tracker gives a task's web link when it has one

A task's web link SHALL be: for Linear, the URL Linear returned with the issue, else `https://linear.app/<linear.workspace>/issue/<KEY>` when the workspace slug is set, else the URL fetched from Linear, else none; for Jira, `<jira.url>/browse/<KEY>`; for Markdown, none, and commands show the task's file path.

#### Scenario: the workspace slug

- **WHEN** `linear.workspace` is `acme` and the link of `ENG-7` is asked for
- **THEN** it is `https://linear.app/acme/issue/ENG-7` and Linear is not asked

#### Scenario: nothing to go on

- **WHEN** no slug is set and Linear has no such issue
- **THEN** there is no link and no error

### Requirement: A tracker reuses what it fetched within one process

Within one process a tracker SHALL reuse: the open assigned list for 30 seconds (Jira and Linear); Linear's teams and states for 1 hour; the Jira field list for 1 hour; the active sprint or cycle for 5 minutes, Linear also remembering that a team has none; and a Markdown folder's task list for 60 seconds or until that process writes a task.

#### Scenario: the open assigned list read twice

- **WHEN** the Linear open assigned list is read twice in a row
- **THEN** Linear is asked once

#### Scenario: a team with no active cycle

- **WHEN** the active cycle of a team with none is asked for twice
- **THEN** both answers are none and Linear is asked once

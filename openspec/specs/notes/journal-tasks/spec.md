# journal-tasks Specification

## Purpose
A task that an agent files with `wf task create` lands in Linear, Jira or the Markdown store, where the user does not see it while reading their day. wf also lists it in the day's journal note in NotesGraph, as a to-do line under the heading of its repo, and then moves that line along as the task is started, its PR opens and it ships, so the day's note shows where each task stands.

## Requirements

### Requirement: A created task is listed in the day's note inside a wf session, or when asked

`wf task create` SHALL add a line for the new task to today's journal note when `WF_PROJECT` is set (as `wf ai` sets it) or `--journal` is given, and SHALL NOT when `--no-journal` is given or when neither holds. After adding it, it SHALL print "Journal: under '<heading>' in <date>", except under `--quiet`.

#### Scenario: a task made in a wf ai session

- **WHEN** `wf task create` runs with `WF_PROJECT` set, in the repo folder `workflow`
- **THEN** today's note gains `- [ ] PERSONAL-7 E2E harness` under `## workflow` and the output holds "Journal: under 'workflow'"

#### Scenario: outside a session

- **WHEN** `wf task create --project personal` runs without `WF_PROJECT`
- **THEN** NotesGraph is not called; with `--journal` added, the line is written

#### Scenario: quiet

- **WHEN** `wf task create -q` runs inside a session
- **THEN** stdout holds only the key and the line is still written

### Requirement: The journal is in the workspace that wf notes uses

The journal note SHALL be read and written in the workspace `wf notes` would use: `NOTESGRAPH_WORKSPACE` with `NOTESGRAPH_URL` and `NOTESGRAPH_TOKEN` when set, else `deploy.notesgraph` in the wf config with the saved token.

#### Scenario: a session NotesGraph opened

- **WHEN** a task is created in a terminal session that has `NOTESGRAPH_WORKSPACE` set
- **THEN** the line goes to that workspace's journal

### Requirement: The line is a to-do with the task's key and title

The line SHALL be `- [ ] <key> <title>`, with the title's runs of white space made single spaces. When the task has a web link the key SHALL be written as a link, `[<key>](<url>)`.

#### Scenario: a task with a link

- **WHEN** the key is `PEN-3`, the title is ` Fix \n it ` and the task has a link
- **THEN** the line is `- [ ] [PEN-3](<url>) Fix it`

#### Scenario: a task with no link

- **WHEN** the key is `PERSONAL-9` and the title is `Fix it`
- **THEN** the line is `- [ ] PERSONAL-9 Fix it`

### Requirement: A task filed by an agent run links the run on its line

When `NOTESGRAPH_RUN` and `NOTESGRAPH_RUN_URL` are set, the line SHALL continue after the title with `· from run [<run title>](<run link>)`. The run title SHALL have `[` and `]` written as `(` and `)`, and a title over 48 characters SHALL be cut at a word and end with `…`. With no title the link text SHALL be the run's id.

#### Scenario: a long run title with brackets

- **WHEN** the run's title is "the retro agent keeps saying [even though] we create a lot of tasks"
- **THEN** the line is `- [ ] PERSONAL-7 E2E harness · from run [the retro agent keeps saying (even though) we…](<run link>)`

#### Scenario: outside a run

- **WHEN** the two variables are not set
- **THEN** the line holds no "from run"

### Requirement: A task filed for another repo ends its line with the repo tag

With `--repo <name>` the line SHALL end with `#repo:<name>`, after the run link when there is one.

#### Scenario: the tag comes last

- **WHEN** `wf task create --repo workflow` runs inside an agent run
- **THEN** the line starts `- [ ] PERSONAL-7 E2E harness · from run [` and ends `(<run link>) #repo:workflow`

### Requirement: The heading is the NotesGraph project of the task's repo

The heading SHALL be the `notesgraph_project` set for the task's repo in the wf config, else that repo's folder name. The repo SHALL be the one given with `--repo`; else the project's configured repo that holds the current folder (the longest path when several do), a git worktree counting as its main checkout; else the project's `default_repo`; else its first configured repo. With no repo the heading SHALL be the project's name, else `Inbox`.

#### Scenario: the session's repo

- **WHEN** the project `personal` has the repo folder `workflow` and the task is created from inside it
- **THEN** the heading is `workflow`

#### Scenario: a task for another repo of the same project

- **WHEN** the task is created from the `notes-graph` folder with `--repo workflow`
- **THEN** the line is added under `## workflow`

### Requirement: The day's page is made by the server before the line is added

wf SHALL first call the MCP tool `ensure_journal` with `date` (today, as `YYYY-MM-DD`) and `agent` `wf task create`, and SHALL add the line to the page whose `docId` it answers, so a day with no page gets the outline NotesGraph gives a new day.

#### Scenario: a day with no journal page

- **WHEN** today has no page and the server has `ensure_journal`
- **THEN** the calls are `ensure_journal` then `append_to_section`, and the page holds the server's outline with the line under its heading

### Requirement: The line is added with append_to_section and the page is never rewritten

wf SHALL add the line to an existing page with the MCP tool `append_to_section`, giving `docId`, `heading`, `lines` (the one line, without its `- [ ] ` marker) and `agent` `wf task create`. It SHALL NOT write an existing page with `update_document`.

#### Scenario: a page that already has tasks

- **WHEN** today's page has `- [ ] older` under `## workflow` and a task is created
- **THEN** `append_to_section` is called and `update_document` is not

### Requirement: A server without ensure_journal gets a page titled with the date

When `ensure_journal` fails or answers no `docId`, wf SHALL look for a note titled with the date. When there is one it SHALL add the line to it with `append_to_section`. When there is none it SHALL call `create_document` with that title, `agent` `wf task create` and the content `## <heading>`, an empty line and the line.

#### Scenario: no journal tool and no page

- **WHEN** the server has no `ensure_journal` and no note is titled with today's date
- **THEN** `create_document` is called, `append_to_section` is not, and the new note holds `- [ ] PERSONAL-7 E2E harness`

### Requirement: A journal that cannot be written costs a warning, not the task

When NotesGraph cannot be reached, has no `append_to_section`, or fails in any other way, `wf task create` SHALL print "Not added to today's journal: <reason>" on stderr, SHALL still create the task and print its key, and SHALL exit 0.

#### Scenario: NotesGraph cannot be reached

- **WHEN** a task is created inside a session and NotesGraph cannot be reached
- **THEN** the output holds "Created task: PERSONAL-7" and "Not added to today's journal", and the exit code is 0

#### Scenario: a server without append_to_section

- **WHEN** today's page exists and the server has no `append_to_section`
- **THEN** the page is unchanged, `update_document` is not called, and the warning is printed

### Requirement: A line has six statuses in order and only moves forward

A line's statuses SHALL be `todo`, `in-progress`, `committed`, `merged`, `deployed` and `done`, in that order. wf SHALL move a line only to a status later than the one it has, reading the line's status without regard to case, with `_` and spaces as `-`. A line whose status is none of the six SHALL count as before `todo`.

#### Scenario: starting a task again

- **WHEN** the line is `committed` and the task is marked `in-progress`, then `committed`, then `merged`
- **THEN** the first two change nothing and the third moves the line

#### Scenario: a status of the user's own

- **WHEN** the line's status is `blocked` and the task is marked `in-progress`
- **THEN** the line moves

### Requirement: Only the task's own to-do lines are moved

wf SHALL look for the task's lines with the MCP tool `search_blocks` (`query` the key, `limit` 20) across the workspace, and SHALL take from the answer's `blocks` only those whose `flavour` ends with `:list` and whose text, white space at its ends aside, opens with the key, or with `[` and the key, ignoring case, where the key is not followed by a letter, digit, `_` or `-`.

#### Scenario: keys and mentions that are not the task's line

- **WHEN** the key is `PERSONAL-485` and the search answers list items starting `PERSONAL-48 `, `PERSONAL-4850 `, `(decision) moved into PERSONAL-485`, `[PERSONAL-485](…) Linked` and `personal-485 lower case`, and a paragraph starting `PERSONAL-485`
- **THEN** only the linked item and the lower-case item are moved

#### Scenario: an answer wrapped for a model

- **WHEN** the search answer wraps a block's text in NotesGraph's untrusted tags
- **THEN** the line is found by its text without the tags

### Requirement: A move is one update_task call per line

For each line that moves, wf SHALL call the MCP tool `update_task` with the line's `docId` and `blockId`, the new `status`, and `agent`: `Claude` when `WF_PROJECT` is set, else `wf`. A note about the move, when there is one, SHALL go in `note`.

#### Scenario: starting a task

- **WHEN** the line ` PERSONAL-485 Chat: a tool to list notes ` in block `b1` of note `day` is marked in progress by Claude
- **THEN** `update_task` gets `{"docId": "day", "blockId": "b1", "status": "in-progress", "agent": "Claude"}`

### Requirement: The line follows wf start, wf done and wf deploy cloud inside a wf session

When `WF_PROJECT` is set, `wf start` SHALL mark the task's line `in-progress`; `wf done` SHALL mark it `committed` once the PR is open, with the note "PR open: <url>" when the PR's link starts with `http`; and `wf deploy cloud` SHALL mark it `merged`, `deployed` or `done` for each task it moves to that stage. Without `WF_PROJECT` these commands SHALL NOT call NotesGraph for the line.

#### Scenario: the PR goes in as a note

- **WHEN** the line is `in-progress` and it is marked `committed` with the note "PR open: <url>"
- **THEN** the `update_task` call's `note` is "PR open: <url>"

#### Scenario: outside a wf session

- **WHEN** `WF_PROJECT` is not set and a task's line is to follow it
- **THEN** nothing moves and no connection to NotesGraph is made

### Requirement: wf start and wf done say which line moved

`wf start` and `wf done` SHALL print "Journal: <key> marked <status>" once for each line moved. `wf deploy cloud` SHALL print nothing for a line it moves.

#### Scenario: a started task's line moves

- **WHEN** `wf start PERSONAL-485` runs with `WF_PROJECT` set and the task's line is a to-do
- **THEN** the output holds "Journal: PERSONAL-485 marked in-progress"

### Requirement: A line added a moment ago is looked for again

When the search finds no line, `wf start` SHALL search again, up to 3 searches in all, 2 seconds apart. `wf done` and `wf deploy cloud` SHALL search once.

#### Scenario: the index is behind

- **WHEN** the first two searches answer no blocks and the third answers the line
- **THEN** with 3 tries the line moves, and with 1 try nothing moves

### Requirement: A line that cannot be marked never fails the command

When marking the line fails, `wf start` and `wf done` SHALL print "<key>'s journal line was not marked <status>: <reason>" on stderr, and `wf deploy cloud` SHALL print it on stdout, and each SHALL carry on with the same exit code. When the task has no line they SHALL print nothing about it.

#### Scenario: NotesGraph cannot be reached

- **WHEN** the search fails with "NotesGraph can't be reached"
- **THEN** a warning holding "PERSONAL-485's journal line was not marked committed" is given and nothing is raised

#### Scenario: no line for the task

- **WHEN** the search answers no blocks
- **THEN** nothing moves and no warning is given

### Requirement: task create --start marks the new line in progress

With `--start`, `wf task create` SHALL mark the new task's line `in-progress`, searching up to 3 times, with or without `WF_PROJECT` and whether or not a line was added. Inside an agent run the `note` SHALL be "Picked up by the agent run that filed it: <run link>". A failure SHALL print "<key>'s journal line was not marked in progress: <reason>" on stderr and SHALL NOT fail the command. It SHALL then print "In progress: <key>", except under `--quiet`.

#### Scenario: a run that takes on what it files

- **WHEN** `wf task create --start` runs inside an agent run
- **THEN** one `update_task` call has `status` `in-progress` and a `note` holding the run's link, and the output holds "In progress: PERSONAL-7"

### Requirement: Without --start a session is told the line stays a to-do

When `wf task create` runs without `--start` inside an agent run or with `WF_PROJECT` set, it SHALL leave the line a to-do and print "Left as a to-do: it reads as not picked up. A run that works on what it files passes --start.", except under `--quiet`.

#### Scenario: a run that leaves the task for someone else

- **WHEN** `wf task create` runs inside an agent run without `--start`
- **THEN** the output holds "Left as a to-do" and `--start`, and `update_task` is not called

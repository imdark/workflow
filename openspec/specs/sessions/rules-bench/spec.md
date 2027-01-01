# rules-bench Specification

## Purpose
`wf bench` answers whether a prompt (the Agent rules note, a skill, an edit to either) helps or hurts. Such text changes with no deploy and so with no test. The command runs the same small coding tasks with Claude Code in print mode, with and without the prompt, checks each result with a script the agent never sees, and compares checks passed, cost, time and lines written against the run with no prompt. Every run calls the model and costs money. Two example tasks are kept in `bench/tasks`.

## Requirements

### Requirement: wf bench runs every task under every arm a set number of times

`wf bench <tasks folder>` SHALL run each task under each arm `--runs` times (default 3) with the model named by `--model` (default `sonnet`). The order SHALL be: the tasks by folder name; for each task, run 1 to the last; for each run, the arms in order, the baseline first.

#### Scenario: one task, one arm beside the baseline, two runs

- **WHEN** the tasks folder holds `slugify`, the arm `rules` is given and the bench is run with 2 runs
- **THEN** four runs happen, in the order `none`, `rules`, `none`, `rules`

### Requirement: A task is a folder with a prompt and a check

A task SHALL be a folder directly inside the tasks folder that holds both `prompt.md` (what the agent is asked) and `check.sh`; a folder without both SHALL be passed over. It MAY hold `files/`, the code the agent starts from. When the tasks folder holds no task, the command SHALL print "no tasks in <folder> (each needs prompt.md and check.sh)" and exit 1. The tasks folder SHALL be looked at only after every arm's prompt has been read.

#### Scenario: a folder with no tasks

- **WHEN** `wf bench <folder> --arm rules=<file>` is given a folder whose subfolders have no `check.sh`
- **THEN** it prints that there are no tasks there and exits 1

#### Scenario: no tasks and no Agent rules note

- **WHEN** `wf bench <folder>` is run with no `--arm`, the folder holds no task and the workspace has no Agent rules note
- **THEN** the message is the one about the note, not the one about tasks

### Requirement: The arm with no prompt is always run, as the baseline

An arm named `none`, with no added system prompt, SHALL be run for every task and every run, before the other arms, whatever arms are asked for. An `--arm` that is itself named `none` SHALL take the baseline's place: its text is then what every ratio is compared with.

#### Scenario: only one arm is asked for

- **WHEN** the bench is run with the single arm `rules`
- **THEN** each run of a task is done once as `none`, with no `--append-system-prompt`, and once as `rules`

#### Scenario: an arm called none

- **WHEN** the bench is run with `--arm none=<file>` and `--arm rules=<file>`
- **THEN** two arms run, `none` first with its file's text as system prompt

### Requirement: --arm adds a prompt file to compare

`--arm NAME=FILE` SHALL add an arm called NAME whose system prompt is the text of FILE, and MAY be given several times. A value with no `=` SHALL print "--arm wants NAME=FILE, got '<value>'" and exit 1 before anything is run.

#### Scenario: a value with no equals sign

- **WHEN** the command is `wf bench bench/tasks --arm rules.md`
- **THEN** it prints "--arm wants NAME=FILE, got 'rules.md'" and exits 1

### Requirement: The Agent rules note is an arm when asked for or when no arm is given

With `--agent-rules`, or with no `--arm` at all, the command SHALL add an arm `agent-rules` whose system prompt is the Agent rules note as a run gets it: its unscoped parts and the sections for the projects in `--rules-project` (else the current wf project), the tags in `--rules-tag` and the agents in `--rules-agent`. When the workspace has no such note, nothing of it applies to that scope, or NotesGraph does not answer, it SHALL print `no "Agent rules" note to compare` and exit 1.

#### Scenario: no arm and no note

- **WHEN** `wf bench bench/tasks` is run and the workspace has no Agent rules note
- **THEN** it prints `no "Agent rules" note to compare` and exits 1, and nothing is run

### Requirement: Each run works in a new folder that holds only the task's starting files

Each run SHALL be given a new folder in the system's temporary folder, named `wf-bench-<task>-` and a random ending, holding a copy of the task's `files/` when there is one and nothing else. The folder SHALL be the working folder of the agent and SHALL be deleted when the run and its check are over.

#### Scenario: the agent's folder

- **WHEN** a run of `slugify`, which has no `files/`, starts
- **THEN** the agent's folder is not inside a git repository and holds no `check.sh`

### Requirement: The check is never shown to the agent and decides pass or fail

`check.sh` SHALL NOT be copied into the run's folder. After the agent ends, however it ended, the command SHALL run `sh <the task's check.sh>` with the run's folder as working folder. The run SHALL pass when the check exits 0, and fail otherwise or when the check takes more than 120 seconds.

#### Scenario: a right and a wrong answer

- **WHEN** the agent of arm `rules` writes a `slug.py` that drops accents and joins words with single hyphens, and the agent of arm `none` writes one that only lowers the case and replaces spaces
- **THEN** the `rules` runs pass and the `none` runs fail

### Requirement: The agent is Claude Code in print mode, cut off from the user's own setup

Each run SHALL start `claude --print --output-format json --model <model> --setting-sources project --strict-mcp-config --permission-mode bypassPermissions --no-session-persistence`, then `--append-system-prompt <the arm's text>` when the arm has text, then the content of `prompt.md`. Its environment SHALL have `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`. A run SHALL be stopped after 15 minutes.

#### Scenario: an arm with a prompt

- **WHEN** a run is started for the arm `rules`, whose text is "Be brief.", with model `haiku`
- **THEN** the command holds `--model haiku` and `--append-system-prompt` followed by "Be brief."

### Requirement: A run's cost and time come from Claude's answer and the clock

A run's cost SHALL be `total_cost_usd` of the JSON that Claude prints, or 0 when it is missing. Its time SHALL be the seconds the Claude command took, rounded to 0.1, without the check.

#### Scenario: a cost of 0.2 against 0.1

- **WHEN** Claude reports `total_cost_usd` 0.2 for arm `none` and 0.1 for arm `rules`
- **THEN** those are the runs' costs, and the summary's cost for `rules` is 0.50

### Requirement: A run that goes wrong is kept, with its error

When the Claude command exits non-zero or its answer has `is_error`, the run's error SHALL be the first 200 characters of its error output, else of its `result`, else the word "None". When it runs out of time or prints something that is not JSON, the error SHALL be the first 200 characters of that failure, and the cost 0. The run SHALL still be checked, counted and written like any other.

#### Scenario: Claude prints no JSON

- **WHEN** the Claude command prints text that is not JSON
- **THEN** the run has an error and a cost of 0, and its check is still run

#### Scenario: Claude fails and says nothing

- **WHEN** the Claude command exits 1 with no error output and a JSON answer that has no `result`
- **THEN** the run's error is "None"

### Requirement: Lines written are the new non-blank lines of added or changed files

A run's lines SHALL be counted over the files in its folder after the agent ends: each non-blank line of a file that is new or differs from the starting file, when that exact line was not in the starting file. Files under a name that starts with `.`, files that are not UTF-8 text and files left unchanged SHALL count nothing.

#### Scenario: a new file of two lines

- **WHEN** the agent writes a new `slug.py` of two non-blank lines into a folder that started empty
- **THEN** the run's lines are 2

#### Scenario: a line that was there before

- **WHEN** the agent moves a line of a starting file to another place in that file, repeats another, and deletes a third
- **THEN** none of the three counts

### Requirement: Each run is printed when it ends and can be appended to a file

As each run ends the command SHALL print one line: the task, the arm, `#<run number from 1>`, `pass` or `FAIL`, `$<cost to 3 decimals>`, `<whole seconds>s`, `<lines> lines` and the error. With `--out FILE` it SHALL also append one JSON line to FILE with `task`, `arm`, `n` (from 0), `passed`, `cost_usd`, `seconds`, `lines` and `error`, at once, so that a bench stopped half way keeps its results.

#### Scenario: four runs written

- **WHEN** a bench of one task, two arms and 2 runs is run with an output file
- **THEN** the file holds 4 lines

### Requirement: The summary compares each arm with the baseline

After the last run the command SHALL print a table with one row per arm, in the order the arms ran: checks passed as `<passed>/<runs>`, then for cost, time and lines the median over the tasks of (the arm's median for the task ÷ the baseline's median for that task), with two decimals. A task whose baseline median is 0, or that has no baseline run, SHALL be left out of the ratio, and a ratio with no task left SHALL be shown as `–`.

#### Scenario: rules against none

- **WHEN** arm `rules` passes 2 of 2 at a cost of 0.1 each and arm `none` passes 0 of 2 at 0.2 each
- **THEN** the table has `rules` with `2/2` and `0.50`, and `none` with `0/2` and `1.00`

#### Scenario: no baseline to compare with

- **WHEN** the only run is of an arm `rules`
- **THEN** its ratios are shown as `–`

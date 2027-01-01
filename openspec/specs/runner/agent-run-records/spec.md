# agent-run-records Specification

## Purpose
What an agent run on a device leaves for the person and for itself. A record of what the run changed (notes, files, git) goes to NotesGraph with the run's result, so the person can review it. While it works, the run is told two things it cannot see about itself: that it is making the same call over and over, and that its conversation is about to be compacted. And the worktrees that `claude-code` jobs leave under `~/.wf/agent-jobs/` can be listed and, when nothing would be lost, removed.

## Requirements

### Requirement: A run's changes are written with its result and reported with it

When a run that ends on its own changed anything, wf SHALL write the record as `changes` in `result.json` in the job's folder, and the runner SHALL send it as `changes` in the report that ends the job, with status `done` or `error`. A run that changed nothing SHALL have no `changes` key. The record has `notes` (`created`, `edited`, `linked`), `files` and, in a git repository, `git`.

#### Scenario: a run writes a file in a repository

- **WHEN** the agent writes `made.txt` with one line through the `Write` tool and ends well
- **THEN** `result.json` has `changes.files` `[{"path": "made.txt", "before": null, "after": "hello\n"}]` and `changes.git.stat` `[{"path": "made.txt", "added": 1, "removed": 0}]`

#### Scenario: a run that only prints

- **WHEN** the agent prints a line and changes nothing
- **THEN** `result.json` has no `changes` key

#### Scenario: a failed run

- **WHEN** a run fails with "boom" after creating a note
- **THEN** the report has status `error`, the error and the same `changes`

### Requirement: A run that was stopped leaves no record

When the runner stops a run (cancelled or moved from NotesGraph, or past its time limit), wf SHALL write no `result.json` for that attempt, and the runner SHALL send no `changes` for it.

#### Scenario: a run cancelled from NotesGraph

- **WHEN** a running job is stopped after its agent wrote a file
- **THEN** the job's folder has `stopped` and neither `result.json` nor `exit_code`

### Requirement: A NotesGraph note tool is told by its name

A call SHALL count as a call to a NotesGraph note tool when its name is `mcp__<server>__<tool>` and the server's name holds `notesgraph`, in any case, or when it is the tool's bare name with no `mcp__` in front. A tool of the same name on any other MCP server SHALL NOT count.

#### Scenario: the same tool on two servers

- **WHEN** the run calls `mcp__notesgraph__create_document` and `mcp__other__create_document`, and both answer with a `docId`
- **THEN** `notes.created` lists the first note only

### Requirement: Notes the run created are listed

For each `create_document` call on the NotesGraph MCP server whose result is a JSON object with a `docId`, the record SHALL list `{"docId", "title"}` under `notes.created`, once per note, in the order they were made. The title SHALL be the call's `title` with runs of white space made one space, or empty.

#### Scenario: a title with stray white space

- **WHEN** the run calls `mcp__notesgraph__create_document` with the title `"  Weekly \n plan  "` and the answer holds `docId` `d1`
- **THEN** `notes.created` is `[{"docId": "d1", "title": "Weekly plan"}]`

### Requirement: Notes the run edited are listed

For each `update_document`, `update_document_meta`, `update_block` or `update_task` call on the NotesGraph MCP server, the record SHALL list the note under `notes.edited`, once, by the `docId` in the call or else in its result, with a `title` when a call carried one. A note the same run created SHALL NOT also be listed as edited.

#### Scenario: edits to three notes

- **WHEN** the run updates `d2`, renames `d2` to "New", updates a block whose result names `d3`, and updates a task in `d1`, which it created
- **THEN** `notes.edited` is `[{"docId": "d2", "title": "New"}, {"docId": "d3"}]`

### Requirement: Links the run made between notes are listed

For each `link_document` call on the NotesGraph MCP server, the record SHALL list `{"parentDocId", "childDocId"}` under `notes.linked`, taken from the result or else from the call, with no pair listed twice.

#### Scenario: a note is linked under another

- **WHEN** the run links `d1` under `d2` and the tool answers "linked"
- **THEN** `notes.linked` is `[{"parentDocId": "d2", "childDocId": "d1"}]`

### Requirement: File edits are listed with what was there and what replaced it

The record's `files` SHALL have one entry `{"path", "before", "after"}` per edit, in order: for `Edit`, the old and new strings; for `MultiEdit`, one entry per edit in the call; for `Write`, `before` null and the content; for `NotebookEdit`, `before` null and the new source. A path inside the run's working folder SHALL be given relative to it; any other path SHALL be given as the call gave it.

#### Scenario: four file tools

- **WHEN** the run edits `a.py`, writes `sub/b.md`, makes two edits in one call to `/elsewhere/c.py` and edits the notebook `n.ipynb`
- **THEN** `files` has five entries, with paths `a.py`, `sub/b.md`, `/elsewhere/c.py` twice, and `n.ipynb`

### Requirement: Only tool calls that succeeded count, subagents' included

A tool call SHALL count toward the record only when its result arrived and was not an error. A result with no matching call, and calls to other tools, SHALL be ignored. Calls made by a subagent SHALL count as the run's.

#### Scenario: a failed edit and a read

- **WHEN** an `Edit` ends in an error, a result arrives for an unknown call, and the run reads a file
- **THEN** the run has no record of changes

#### Scenario: a subagent writes a file

- **WHEN** a subagent writes `x` with content `c` in the working folder
- **THEN** `files` is `[{"path": "x", "before": null, "after": "c"}]`

### Requirement: The git part covers commits, uncommitted changes and untracked files

In a git repository the record's `git` SHALL hold `base` (the commit before the run's first attempt), `head`, `branch` (the branch at the start, when there was one), `commits` (`sha` cut to 12 characters and `subject`, oldest first), `stat` (`path`, `added`, `removed` per file) and `patch`. Stat and patch SHALL compare the working tree with `base`, and SHALL include untracked files that are not ignored, each with its line count as `added`.

#### Scenario: a commit, an uncommitted change and a new file

- **WHEN** the run commits `b.txt` with subject "add b", adds a line to `a.txt` without committing and leaves `new.txt` with two lines untracked
- **THEN** `commits` has the one subject "add b", `stat` is `a.txt` 1/0, `b.txt` 1/0 and `new.txt` 2/0, the patch holds all three additions, and `truncated` is false

#### Scenario: a job claimed again

- **WHEN** an interrupted attempt wrote `work.txt` and the job is resumed and ends
- **THEN** `git.stat` lists `work.txt`

### Requirement: Git is best effort

When the working folder is not in a git repository, or nothing was committed and the patch is empty, the record SHALL have no `git` part. Each git command is given 20 seconds; one that fails or runs out of time SHALL leave out what it would have added and SHALL NOT fail the run.

#### Scenario: outside a repository

- **WHEN** the run works in a folder with no git repository
- **THEN** no starting point is taken and the record has no `git`

#### Scenario: nothing changed yet

- **WHEN** the repository is as it was at the start
- **THEN** there is no `git` part

### Requirement: Each part of the record is capped

The record SHALL list at most 100 created notes, 100 edited notes, 100 links and 50 file entries. Each `before` and `after` SHALL be cut at 8,000 characters, and the patch at 60,000 characters, each cut ending with a new line and `… (cut)`. A cut patch SHALL set `git.truncated` to true. At most 200 untracked files SHALL be read; more SHALL set `truncated` too.

#### Scenario: many edits and one long file

- **WHEN** the run writes a 9,000-character file, 60 more files, and edits 120 notes
- **THEN** `files` has 50 entries, the first `after` is 8,000 characters followed by the cut mark, and `notes.edited` has 100

#### Scenario: a long patch

- **WHEN** the patch is 70,000 characters
- **THEN** it is cut to under 61,000 and `git.truncated` is true

### Requirement: The whole record stays under 200,000 bytes

When the record's JSON is over 200,000 bytes, wf SHALL empty `git.patch` and set `git.truncated`; if it is still over, empty `files`; if it is still over, empty `git.stat`.

#### Scenario: a big patch and a big file

- **WHEN** the record holds a 100,000-character patch and one file entry of 150,000 characters
- **THEN** the patch is emptied, `truncated` is true and the file entry stays

#### Scenario: fifty files at the cap

- **WHEN** the run wrote 50 files of 9,000 characters each
- **THEN** `files` is empty and the record is under 200,000 bytes

### Requirement: A run is told when it repeats the same call five times in a row

After a tool call, when the run has made the same call 5 times in a row, wf SHALL tell it so: that it made this exact call that many times, to wait longer between checks if it is waiting, and otherwise to read the last result and try something else or say what blocks it. It SHALL say so again after each further 5 (the 10th, the 15th). A different call in between SHALL start the count again.

#### Scenario: six identical calls

- **WHEN** the run makes the same `Bash` call six times
- **THEN** it is told nothing after the first four and the sixth, and after the fifth it is told "5 times in a row", naming `Bash`

#### Scenario: ten identical calls

- **WHEN** the run makes the same call ten times
- **THEN** it is told after the 5th and the 10th

#### Scenario: another call in between

- **WHEN** four identical calls are followed by an `Edit` and then four more of the first
- **THEN** it is told nothing

### Requirement: The same call means the same tool and input, counted per agent

Two calls SHALL count as the same when the tool's name and its input are equal, leaving out the input's `description`. The main agent and each subagent SHALL be counted apart.

#### Scenario: a reworded description

- **WHEN** the run makes five `Bash` calls with the command `npm test` and a different `description` each time
- **THEN** after the fifth it is told "5 times in a row"

#### Scenario: a subagent alongside

- **WHEN** the main agent and subagent `sub-1` each make the same call in turn, five times each
- **THEN** each is told after its own fifth

### Requirement: A run is told once to save its progress before its context is compacted

After a tool call by the main agent, when the tokens in the conversation at the model's last reply reach 80% of the point where Claude Code compacts it, wf SHALL tell the run, once: about how many thousand tokens it is at, where it will be compacted, and to commit what is ready and write what is done, what is left, decisions and ids into the task's note. It SHALL tell it again only after the count has fallen below 80%. A subagent SHALL NOT be told.

#### Scenario: once, and again after a compaction

- **WHEN** a 200,000-token session stands at 170,000, then 171,000, then 20,000, then 170,000 tokens at four tool calls
- **THEN** the run is told at the first and the fourth only

#### Scenario: a subagent's call

- **WHEN** a subagent makes a tool call while the main conversation is at 190,000 of 200,000
- **THEN** nothing is said

### Requirement: The compaction point is the smaller of the model's window and 400,000 tokens

wf SHALL take the compaction point as the smaller of the session's context window (200,000 when the hook does not give one) and the value of `CLAUDE_CODE_AUTO_COMPACT_WINDOW` (400,000 when it is not set; `200000`, `200k` and `1M` are read alike). The tokens in use SHALL be the input, cache-read, cache-creation and output tokens of the last reply in the session's transcript that is not a subagent's.

#### Scenario: a 200k model and a 1M model

- **WHEN** a 200,000-token session is at 159,000 and then 161,000, and a 1,000,000-token session is at 319,000 and then 321,000
- **THEN** each is told at the second figure only

#### Scenario: the person set a window

- **WHEN** `CLAUDE_CODE_AUTO_COMPACT_WINDOW` is `100k` and a 1,000,000-token session is at 85,000
- **THEN** the run is told

#### Scenario: a subagent's usage in the transcript

- **WHEN** the transcript's last usage entry is a subagent's 190,000 and the one before is the main agent's 50,000
- **THEN** the tokens in use are 50,000

### Requirement: The warnings come after a tool call, never when the run is about to stop

Both warnings SHALL reach the model as added context from the run's `PostToolUse` hook, in the same message as anything the person sent the run. They SHALL NOT be given on the `Stop` hook. What the run has been counted and told SHALL be kept in `watch.json` in the job's folder. A `watch.json` or transcript that is missing or cannot be read SHALL NOT fail the hook: it says nothing.

#### Scenario: a warning and a steer together

- **WHEN** the person sent "Skip the tests" and the run makes its fifth identical call
- **THEN** the added context holds both "Skip the tests" and "5 times in a row"

#### Scenario: the run is about to stop

- **WHEN** the `Stop` hook runs after four identical calls
- **THEN** nothing is said

#### Scenario: broken state

- **WHEN** `watch.json` is not JSON and the transcript named does not exist
- **THEN** the hook exits 0 and says nothing

### Requirement: A job's worktree stays when removing it would lose work

When a `claude-code` job ends and is not moved or suspended, wf SHALL remove its worktree (`repo/` in the job's folder) unless another run that has not ended uses it, or it has uncommitted or untracked changes, or commits on a detached HEAD that no branch holds. Branches the agent made SHALL stay in the repository. When the removed worktree was on a branch, wf SHALL write `{"branch": "<name>"}` to `worktree.json` in the job's folder.

#### Scenario: the work is on a branch

- **WHEN** the agent makes branch `agent-work`, commits on it and ends
- **THEN** the worktree is gone, and `agent-work` is a branch of the repository with that commit

#### Scenario: a half-done file

- **WHEN** the agent leaves `half-done.txt` uncommitted
- **THEN** the worktree is kept with the file in it, and the runner's own checkout does not have the file

### Requirement: wf agent worktrees lists what jobs left and what removing each would lose

`wf agent worktrees` SHALL print one line for every `repo/` worktree under `~/.wf/agent-jobs/<job id>/`, in order of job id, its parts joined by ` · `: the first 8 characters of the job id, its state, `job <status>`, its branch or `no branch`, the processes working inside (left out when there are none), and its path. With no worktree it SHALL print "No agent job has a worktree here."

#### Scenario: a merged and a dirty worktree

- **WHEN** `wf agent worktrees` runs with one merged and one dirty worktree
- **THEN** it exits 0, its output holds `merged` and `dirty`, and both worktrees are still there

#### Scenario: nothing there

- **WHEN** no job has a worktree
- **THEN** the command prints "No agent job has a worktree"

### Requirement: A worktree's state says what removing it would lose

A worktree's state SHALL be the first of these that holds: `broken` when `git status` fails in it; `dirty` when it has uncommitted or untracked changes; `merged` when the remote's main branch lacks nothing of it; `pushed` when every commit of it is on some `origin` branch; else `unpushed`.

#### Scenario: five worktrees

- **WHEN** jobs left a worktree with an unsaved file, one with a commit never pushed, one pushed, one merged into `main`, and one with no commits of its own
- **THEN** their states are `dirty`, `unpushed`, `pushed`, `merged` and `merged`

### Requirement: Merged means on the remote's main branch, or the head of a merged pull request

A clean worktree SHALL count as `merged` when its checked-out commit is contained in `origin/HEAD`, `origin/main` or `origin/master`, or when its branch's newest merged pull request, as `gh pr list --head <branch> --state merged` gives it, was merged at exactly that commit.

#### Scenario: a squashed pull request

- **WHEN** the branch's pull request was squash-merged at the commit checked out
- **THEN** the worktree is `merged`

#### Scenario: a commit after the merge

- **WHEN** a commit is added to the branch after its pull request was merged
- **THEN** the worktree is `unpushed`

### Requirement: Each worktree shows how its job ended and what runs inside

The job's status SHALL be the one NotesGraph gives for the job; when NotesGraph cannot be asked or does not know it, `ended` if the job's folder has an `exit_code`, else `unknown`. The processes inside SHALL be those whose working folder, as `lsof` lists it, is the worktree or a folder below it, each shown as `<name> (<pid>)`. When they cannot be listed the line SHALL say "can't tell what runs inside".

#### Scenario: a process in a subfolder

- **WHEN** `node` with pid 41 works in `web/` inside a job's worktree
- **THEN** that worktree's processes are `node (41)`

#### Scenario: no server to ask

- **WHEN** NotesGraph cannot be asked, one job's folder has an `exit_code` and another's does not
- **THEN** the first job's status is `ended` and the second's is unknown

### Requirement: Only a merged, ended, idle worktree can go

A worktree SHALL count as one that can go only when its state is `merged`, its job's status is `done`, `error`, `cancelled` or `ended`, and the list of processes inside is known and empty. Without `--clean`, when any can go, the command SHALL end with `<count> can go: wf agent worktrees --clean`, and SHALL remove nothing.

#### Scenario: running, busy, idle and open

- **WHEN** three merged worktrees belong to a running job, a job with `node` inside and an idle ended job, and a fourth is pushed but not merged
- **THEN** only the idle one can go

#### Scenario: what cannot be checked

- **WHEN** processes cannot be listed, or a job's status is unknown
- **THEN** that worktree cannot go

### Requirement: --clean removes the ones that can go and keeps their branches

`wf agent worktrees --clean` SHALL remove each worktree that can go, by the same rule as the end of a job: it SHALL look again, and SHALL keep one that changed since it was listed. The branch SHALL stay, and `worktree.json` SHALL name it. The line of each one it tried SHALL end `→ removed` or `→ kept: it changed just now`, and the command SHALL end with `Removed <n> of <total>.`, where the total counts every worktree listed.

#### Scenario: one merged and one open

- **WHEN** one worktree is merged and idle and another has an open pull request
- **THEN** the first is removed, its branch is still in the repository, its job's `worktree.json` is `{"branch": "merged"}`, and the second stays

#### Scenario: a file written since the listing

- **WHEN** a file is written in a worktree after it was found able to go
- **THEN** it is not removed

#### Scenario: the command

- **WHEN** `wf agent worktrees --clean` runs with one merged and one dirty worktree
- **THEN** it prints "Removed 1" and the dirty one is still there

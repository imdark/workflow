# memory-recall Specification

## Purpose
Gives an agent what earlier sessions learned. A small, stable block (the task's briefing and its facts) goes into the prompt a session starts with; the rest (every fact, every past conversation) is searched on demand. Memory can also be filled from what existed before capture: Claude Code's own transcripts, and a repository's merged pull requests and commits. Each read of a fact is counted, so facts that are used rank first and facts nobody reads can be found.

## Requirements

### Requirement: A task's memory goes into the session prompt as one block

For a session wf starts on a task, the task prompt SHALL hold, under `MEMORY (from earlier sessions on this task):`, one block that opens with `<wf-memory task="<KEY>">` and closes with `</wf-memory>`. The block SHALL be the same each time it is built from the same memory and read counts. With no task, or with nothing remembered for the task, there SHALL be no block.

#### Scenario: a task with a briefing and a fact

- **WHEN** task `T-1` has the briefing "Goal: ship it" and the decision "Use sqlite, not redis"
- **THEN** the block starts `<wf-memory task="T-1">` and holds "Goal: ship it" and `(decision) Use sqlite, not redis`

#### Scenario: nothing to remember

- **WHEN** the task has no memory, or no task is given
- **THEN** the block is empty

#### Scenario: the block is not learned again

- **WHEN** the block is cleaned the way a transcript is before it is summarized
- **THEN** nothing of it is left

### Requirement: The block leads with the briefing, or failing that with earlier summaries

The block SHALL start with `BRIEFING:` and the task's newest briefing, cut at 4,000 characters. When the task has no briefing it SHALL instead hold `PREVIOUS SESSIONS:` and the end of `~/.wf/memory/<TASK>/summary.md`: the whole file up to 3,000 characters, else the last 3,000 characters from the first `--- ` line in them, so that whole sessions are kept.

#### Scenario: no briefing yet

- **WHEN** the task has no briefing and its `summary.md` holds "fixed the login bug"
- **THEN** the block holds that text

#### Scenario: a long summary file

- **WHEN** `summary.md` holds a first session longer than the limit and then `--- 2 ---` and "latest work"
- **THEN** the block holds `PREVIOUS SESSIONS:`, then `--- 2 ---`, then "latest work"

### Requirement: The block lists a limited number of the task's facts

Under `KNOWN FACTS:` the block SHALL list facts as `- (<type>) <text>`: at most 25, and at least one but no more than fit in 4,000 characters. When facts are left over, a last line SHALL say `... <n> more: call search_task_facts`, or `... <n> more not shown` when the session does not have the wf-tools server.

#### Scenario: more facts than the limit

- **WHEN** a task has 30 different facts
- **THEN** the block lists 25 and says `5 more: call search_task_facts`

#### Scenario: long facts

- **WHEN** a task has 10 facts of about 1,000 characters each
- **THEN** fewer than 10 are listed and the block says how many more there are

#### Scenario: a session without the wf-tools server

- **WHEN** the block is built for a session that does not have wf-tools and facts are left over
- **THEN** the block says `more not shown` and does not name `search_task_facts`

### Requirement: The block carries decisions from the project's other tasks

When there is a current project, the block SHALL add, under `FROM OTHER TASKS IN <project>:`, the decisions, constraints and preferences of the 10 other tasks whose captured sessions in that project are the most recent, as `- (<type>, <TASK>) <text>`, up to 1,200 characters. Facts of tasks with no session in that project SHALL NOT appear.

#### Scenario: another task of the same project

- **WHEN** task `T-2` of project `web` has the decision "Use sqlite, not redis", task `T-3` of another project has a decision too, and the block is built for `T-1` in `web`
- **THEN** the block holds `FROM OTHER TASKS IN web:` and `- (decision, T-2) Use sqlite, not redis`, and not the decision of `T-3`

### Requirement: Memory that cannot be read never stops a session from starting

When the store fails while the block is built, wf SHALL print `Could not read task memory for <task>` and build the block from what is left, which MAY be nothing. No error SHALL reach the caller.

#### Scenario: a locked store

- **WHEN** the store raises an error on every read
- **THEN** the block is empty and no error is raised

### Requirement: Facts are listed once each, most read first

Wherever facts are listed or searched, a fact that occurs more than once, compared in lower case with punctuation ignored, SHALL be listed once. Facts SHALL be ordered by how often they have been read, most first, and newest first among equals.

#### Scenario: the same fact twice

- **WHEN** a task holds "fact number 0" and, saved later, "Fact number 0!"
- **THEN** the two count as one fact

#### Scenario: a fact that was read before

- **WHEN** a task holds "rarely read" and "often read", and "often read" has one read counted
- **THEN** "often read" is listed first

### Requirement: Every read of a fact is counted

Each time a fact is put into a session's block or returned by a fact search, wf SHALL add one to its count in `~/.wf/memory/usage.json` and note the time. A fact is identified there by 12 hex characters computed from its text in lower case with punctuation ignored. A failure to write the file SHALL be ignored.

#### Scenario: injected once and found once

- **WHEN** a task's two facts are put into a block, and a search for "mac" then returns one of them
- **THEN** that fact's count is 2 and the other's is 1

### Requirement: A fact search matches every word of the query

A fact search, as the `search_task_facts` tool runs it, SHALL return the facts of the task whose text or source contains every word of the query, ignoring case, up to the limit (20 by default). An empty query SHALL list the task's facts. With no task given and none current, the facts of every task and repository SHALL be searched. Each fact SHALL come with its `type`, `content`, `confidence`, `task_key`, `id`, and its `source` and `date` when it has them.

#### Scenario: two words

- **WHEN** the task holds "Deploy runs on the Mac agent" and "Tests use a fake upstream" and the query is `mac deploy`
- **THEN** only the first is returned

#### Scenario: an empty query

- **WHEN** the query is empty
- **THEN** both facts are returned

### Requirement: A search with a query also looks in the repository's facts

When a fact search has a query, a task and the key of the repository the caller works in, the matching facts of that repository (`repo:<owner>/<name>`) SHALL follow the task's own. With an empty query only the task's facts SHALL be listed, and the repository's facts SHALL NOT be put into the session block.

#### Scenario: a query that matches both

- **WHEN** task `T-1` holds "The crash is in the uploader", the repository holds two facts that mention a crash, and the query is `crash`
- **THEN** three facts are returned, the task's first, and the repository's carry their source such as `#7` and their date

#### Scenario: a pull request number

- **WHEN** the query is `#7`
- **THEN** only the facts whose source is `#7` are returned

#### Scenario: another repository

- **WHEN** the repository key given is that of another repository
- **THEN** only the task's own fact is returned

### Requirement: A conversation search returns short snippets

A search of past conversations, as the `search_past_conversations` tool runs it, SHALL return for each matching turn (10 by default) its `session_id`, `role`, `when` (date and time) and a `snippet`: the turn's text on one line, cut to 300 characters around the earliest place a query word occurs, with `…` where text was cut. A task key SHALL limit the search to that task.

#### Scenario: a match in the middle of a long turn

- **WHEN** a turn holds "the hostname changed under DHCP" between two long runs of other text, and the query is `hostname` with snippets of 80 characters
- **THEN** one hit is returned whose snippet holds "hostname" and is at most 82 characters

### Requirement: wf mem usage shows how often each fact was read

`wf mem usage` SHALL list the facts of the task given with `--task` (`-t`), or else of the current task, each with its read count, most read first. `--unused` SHALL list only facts never read. With none to list it SHALL print `No facts for <task>.` or `No unused facts for <task>.`, and with no task `No task specified and no current task set.` and exit 1.

#### Scenario: no task

- **WHEN** `wf mem usage` runs with no `--task` and no current task
- **THEN** it prints `No task specified and no current task set.` and exits 1

### Requirement: wf mem import reads Claude Code's own transcripts

`wf mem import` SHALL read every `<folder>/<session>.jsonl` directly under each `~/.claude*/projects` folder, or under the folder given with `--root`, and no file deeper than that. From each it SHALL take the `user` and `assistant` records that are not marked as a sidechain, turn them into turns as the proxy does for an Anthropic request, and store them under the record's session id, else the file's name, with the record's time.

#### Scenario: a transcript with other records

- **WHEN** a transcript holds a `summary` record, a user message "fix the login bug", an assistant text "on it", and a sidechain user message
- **THEN** the turns are "fix the login bug" and "on it"

### Requirement: An imported session gets its task from the branch and its project from the folder

An imported session SHALL have agent `claude-code`, the model of its assistant messages, the record's working folder as its repository, and as its project the configured project with a repository path that the folder starts with. Its task key SHALL come from the record's git branch: letters and digits, `-`, and a number at the start of the branch or after one `<prefix>/`, in upper case. A branch with no such start gives no task.

#### Scenario: branch names

- **WHEN** the branch is `personal-113-ideas-worth-taking`, `feat/ABC-7-thing`, or `main`
- **THEN** the task key is `PERSONAL-113`, `ABC-7`, or none

#### Scenario: a session in a configured repository

- **WHEN** a record's folder is `/src/web/app` and project `web` has the repository `/src/web`
- **THEN** the session's project is `web`

### Requirement: Importing transcripts again adds nothing

The import SHALL add to a session only the turns the store does not already hold, compared as `memory/conversation-stores` defines, and SHALL print each session that gained turns with the number added, or `Nothing new to import.` With `--task` (`-t`) it SHALL import only sessions with that task key. With `--summarize` it SHALL then run the ladder over each imported session.

#### Scenario: twice, and for another task

- **WHEN** a two-turn transcript of task `PERSONAL-113` is imported for task `OTHER-1`, then with no task, then again
- **THEN** the first import adds nothing, the second adds 2 turns to the session, and the third adds nothing

### Requirement: wf mem import --git takes its own options only

With `--git` the command SHALL read a repository's history instead of transcripts, and take `--repo` (default: the current folder), `--branch` and `--passes` (1 or more, default 1). `--git` together with `--task`, `--root` or `--summarize` SHALL print `--git reads a repository; it takes --repo, --branch and --passes only.` and exit 2. `--repo`, `--branch` or `--passes` without `--git` SHALL print `--repo, --branch and --passes need --git.` and exit 2.

#### Scenario: options that do not go together

- **WHEN** the command is `wf mem import --git --task T-1`, or `wf mem import --repo x`
- **THEN** it exits 2

#### Scenario: a folder that is no repository

- **WHEN** `wf mem import --git --repo <folder>` names a folder outside any git repository
- **THEN** it prints `<folder> is not in a git repository` and exits 1

### Requirement: A repository's facts are kept under one key from every checkout

Facts read from history SHALL be saved under the task key `repo:<owner>/<name>`, in lower case, taken from the `origin` remote's URL in either its SSH or HTTPS form. With no `origin`, the key SHALL be `repo:` and the name of the main checkout's folder. The key SHALL be the same from every worktree of the repository.

#### Scenario: a worktree, another URL form, no remote

- **WHEN** the origin is `Someone/web` and the key is asked from the checkout, from a worktree, and after the URL changes from SSH to HTTPS; then after the remote is removed
- **THEN** the key is `repo:someone/web` in the first three cases and `repo:web` in the last

### Requirement: History is read from origin's copy of the branch

The history read SHALL be that of `--branch` as `origin` has it, else of the local branch of that name. With no `--branch` it SHALL be origin's default branch, else the repository's default branch. A branch that does not exist SHALL fail with `no branch '<name>' in <path>`. Only what is already fetched SHALL be read.

#### Scenario: no branch given

- **WHEN** `wf mem import --git` runs in a clone whose origin has a default branch
- **THEN** that branch's history as last fetched is read

### Requirement: A merged pull request is one change

Among the newest 300 changes of the history, a pull request SHALL count as one change, whether it was merged with a merge commit (`Merge pull request #<n> from ...`) or squashed (a subject that ends `(#<n>)`), with its title, description and the messages of its own commits; those commits SHALL NOT be listed again. A commit that belongs to no pull request SHALL be a change of its own. A merge that is not a pull request SHALL be skipped while the commits it brought in still count.

#### Scenario: a direct commit, a merged pull request and a squashed one

- **WHEN** the history holds a direct commit, pull request 7 merged with two commits, and a commit "Retry uploads (#8)"
- **THEN** the changes are `#8`, `#7` and the direct commit by its short id, and `#7` holds its description and its two commit messages

#### Scenario: a release pull request

- **WHEN** pull request 9 merges a branch that itself holds pull requests 7 and 8 and one commit of its own
- **THEN** `#9`, `#8` and `#7` are three changes, and `#9` holds only its own commit

#### Scenario: a branch sync

- **WHEN** a branch is merged with the subject "Merge branch 'side'"
- **THEN** the merge is no change, and the commits of both sides are

### Requirement: Pull request descriptions come from gh when it is there

wf SHALL ask `gh` for the repository's 300 newest merged pull requests with their number, title, description and merge commit. When `gh` fails, it SHALL print `No pull request descriptions, reading commits only` and take each pull request's number and title from its merge commit.

#### Scenario: gh is not installed

- **WHEN** `gh` cannot be run
- **THEN** no pull request is listed and the import goes on

#### Scenario: a title from the merge commit

- **WHEN** a merge commit reads `Merge pull request #7 from ...` with "Use a queue" below it, and `gh` gave nothing
- **THEN** the change is pull request 7 titled "Use a queue"

### Requirement: Each pass reads the 50 newest changes not read yet

A pass SHALL read the 50 newest changes, among the newest 300, that are not marked as read. Changes SHALL be marked as read in `~/.wf/memory/git/<owner>_<name>.json` only once the provider has answered for them. A later pass SHALL so first read what was merged since, then older changes.

#### Scenario: passes of two over five commits, then a new commit

- **WHEN** five commits are imported in passes of 2, and a commit is added after the second pass
- **THEN** the first pass reads commits 4 and 3 and leaves 3, the second reads 2 and 1 and leaves 1, and the next pass reads the new commit

#### Scenario: everything is read

- **WHEN** a pass runs with nothing unread
- **THEN** the provider is not called

### Requirement: A change is shown to the provider with its reasons and a cut diff

Each change SHALL be given as a heading `=== <#n or short id> (<date>) <title>`, its description and commit messages without `Co-authored-by:`, `Signed-off-by:` and generated-by lines, cut at 4,000 characters, and its diff, cut at 3,000 characters. The diff of a merge SHALL be what the pull request brought in. Lock files, `go.sum`, and files ending `.min.js`, `.map`, `.snap` or `.svg` SHALL be left out of the diff.

#### Scenario: a commit with a co-author line, and a lock file

- **WHEN** a commit message ends with a `Co-Authored-By:` line, and another commit changes only `yarn.lock`
- **THEN** the first is shown with its reason and its diff and without the co-author, and the lock file's content is not shown

### Requirement: Changes are sent in batches that know the facts so far

The changes of a pass SHALL be sent to the provider in groups of at most 90,000 bytes, one call of up to 600 seconds per group, asking for the decisions in them and what caused each. Each call SHALL list the facts already saved for the repository, up to 12,000 bytes, with the instruction not to repeat them. The call SHALL be made as the ladder's calls are (`memory/memory-ladder`) but SHALL name no model, so the provider's default model answers.

#### Scenario: a pass that needs two calls

- **WHEN** four changes do not fit in one group
- **THEN** more than one call is made, the first lists no known facts, and the second lists a fact from the first

### Requirement: Only facts that name a change of their batch are kept

From the provider's answer wf SHALL keep a fact only when it has a text and a `source` equal to the heading id of a change in the same batch. Its type SHALL be `decision`, `constraint` or `fact` (`fact` for anything else), and it SHALL carry that source and the change's date. An answer with no JSON array in it SHALL count as no answer: the pass stops, and the changes of that batch and of later ones stay unread. An empty array SHALL count as an answer.

#### Scenario: made-up and missing sources

- **WHEN** the answer holds a fact with source `#999`, a fact with no source, and a fact with the short id of the change
- **THEN** only the last is kept

#### Scenario: no usable answer

- **WHEN** the provider gives nothing, or "Sorry, I can't do that."
- **THEN** the pass is marked failed, reads 0 changes and marks none as read

#### Scenario: nothing worth keeping

- **WHEN** the provider answers with an empty array in a code fence
- **THEN** the change counts as read and no fact is saved

### Requirement: Facts from history are dated by their change

The new facts of a batch, those whose text the repository does not already hold, SHALL be saved as one `facts` summary under the repository's key, with the session id `git:<commit of the batch's newest change>` and that change's time, so that facts of newer changes come first however late they were imported.

#### Scenario: found by a search

- **WHEN** a repository's history has been imported and a fact search with a query runs from a checkout of it
- **THEN** the facts found carry the repository's key as `task_key`

### Requirement: wf mem import --git reports each pass

The command SHALL print each new fact with its type and source, then `<n> fact(s) from <m> change(s)`. When the provider gave no usable answer it SHALL print that, with the number of changes still unread, and exit 1. When nothing is left unread it SHALL print `The newest 300 changes are all read.` and stop. When its passes are used up with changes left, it SHALL print `<k> older change(s) left: run it again, or with --passes N.`

#### Scenario: two passes of one over three commits, then more passes than needed

- **WHEN** three commits are imported with `--passes 2` at one change a pass, then with `--passes 9`
- **THEN** the first run calls the provider twice and prints `1 older change(s) left`, and the second calls it once more and prints `all read`

### Requirement: The task's memory folder keeps terminal transcripts

When a `wf ai` session on a task ends, and when an agent run on a task ends, wf SHALL append the terminal transcript to `~/.wf/memory/<TASK>/session.md` under a line `--- <date and time> ---`, and write `meta.json` there with `issue` (the task), `branch` (the current git branch), `provider` and `updated` (the time). A failure to save SHALL NOT fail the command or the run.

#### Scenario: a session on a task ends

- **WHEN** a `wf ai` session on task `PAN-1` exits
- **THEN** `~/.wf/memory/PAN-1/session.md` has gained the session's terminal transcript and `meta.json` names `PAN-1`

### Requirement: wf summarize writes a task's summary file from a terminal transcript

`wf summarize [task]` SHALL take the last `transcript_*.txt` by name under `~/.wf/tasks/<task in lower case>/`, or the file given with `--transcript`, for the task named (in upper case) or else the current one. It SHALL send the first 50,000 characters to `claude --print` with a time limit of 120 seconds, and replace `~/.wf/memory/<TASK>/summary.md` with the answer. With no task it SHALL print `No task specified and no current task set`.

#### Scenario: no transcript

- **WHEN** `wf summarize PAN-1` runs and the task has no transcript file
- **THEN** it prints `No transcript file found for PAN-1` and writes nothing

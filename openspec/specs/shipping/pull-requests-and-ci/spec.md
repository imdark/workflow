# pull-requests-and-ci Specification

## Purpose
People and agents ask the same few things about a pull request again and again: can it merge, which check failed and why, how did the build or deploy run go, and what does a review need to read. Through raw `gh` each takes a handful of calls. `wf pr` answers each in one call, as text or JSON, and names the task the pull request is for. It only reads: it never changes a pull request, a run or a task.

## Requirements

### Requirement: wf pr reads GitHub through gh and changes nothing

`wf pr show`, `list`, `checks`, `runs`, `workflows`, `run` and `review` SHALL get their answers by running the GitHub CLI `gh` in the folder `--repo-path` names, the current folder by default, so that they act as the account `gh` is signed in to. `--repo <owner/name>` SHALL be passed to `gh` as `--repo`, for a repository other than that folder's. The commands SHALL only read from GitHub.

#### Scenario: another repository is named

- **WHEN** a pull request is asked about with `--repo acme/app`
- **THEN** the `gh pr view` call ends with `--repo acme/app`

### Requirement: wf pr without a command prints its help

`wf pr` with no command SHALL print the list of its commands (`show`, `list`, `checks`, `runs`, `workflows`, `run`, `review`) and ask GitHub nothing.

#### Scenario: no command

- **WHEN** `wf pr` runs with no further argument
- **THEN** the help text with the seven commands is printed and `gh` is not run

### Requirement: Answers are text, or JSON with --json

Each `wf pr` command SHALL print its answer as lines of text, and with `--json` as the same answer in JSON, indented by 2 spaces, with the fields this spec names.

#### Scenario: JSON for a script

- **WHEN** `wf pr show 12 --json` runs for a pull request that is ready
- **THEN** the output is a JSON object with `number` 12 and `verdict` "ready to merge"

### Requirement: What gh complains of is what the caller is told

When `gh` fails, a `wf pr` command SHALL print "❌" and `gh`'s own message on standard error and exit 2. The message SHALL be "gh (the GitHub CLI) is not installed" when `gh` is missing, "gh <first three words of the call> gave no answer in <n>s" when a call runs past its limit, and "gh <first three words> did not answer in JSON" when the answer cannot be read. The limit SHALL be 60 seconds a call, and 120 seconds for a job's log and for the diff.

#### Scenario: the branch has no pull request

- **WHEN** `gh` exits 1 with "no pull requests found for branch "x""
- **THEN** the error given holds "no pull requests found"

#### Scenario: gh is not installed

- **WHEN** the `gh` program is not on the machine
- **THEN** the error given holds "not installed"

### Requirement: A pull request is named by number, URL, branch or task key, or left out

The commands about one pull request SHALL hand a number, URL or branch to `gh pr view` as given, and with none SHALL ask about the current branch's. An argument that is only a task key (letters and digits, a dash, a number) SHALL be looked up with `gh pr list --state all --search <KEY> --limit 30`; the first result whose own task key, read from its head branch, else its title, is that key SHALL be used. With none the error SHALL be "No pull request for <KEY> in this repository".

#### Scenario: a task key

- **WHEN** `personal-7` is given and the search returns #9 "Mentions PERSONAL-7 in passing" on `personal-3-other`, then #12 "PERSONAL-7 Fix the thing" on `personal-7-Fix`
- **THEN** pull request 12 is the one asked about

#### Scenario: a task with no pull request

- **WHEN** `PERSONAL-8` is given and the search returns nothing
- **THEN** the error is "No pull request for PERSONAL-8 in this repository"

#### Scenario: a number, a branch, or nothing

- **WHEN** `12`, then `my-branch`, then nothing is given
- **THEN** `gh` is called as `gh pr view 12`, `gh pr view my-branch`, and `gh pr view` with no pull request named

#### Scenario: the title names the key but the branch names another

- **WHEN** `PERSONAL-7` is given and the only result is titled "PERSONAL-7 Fix the thing" on the branch `personal-3-other`
- **THEN** that result is not used, because its branch gives the key `PERSONAL-3`, and the error is "No pull request for PERSONAL-7 in this repository"

### Requirement: The task key is read from the head branch, else the title

The task of a pull request SHALL be found by the key its head branch starts with, after an optional `<prefix>/`, or else the key its title starts with. A key SHALL be letters and digits starting with a letter, a dash, and a number, and SHALL be given in upper case.

#### Scenario: branches and titles

- **WHEN** the branch is `personal-12-fix-it`, then `<prefix>/pan-1187-arm`, then `fix-the-thing` with the title "PAN-3 Fix the thing"
- **THEN** the keys are `PERSONAL-12`, `PAN-1187` and `PAN-3`

#### Scenario: no key

- **WHEN** the branch is `main` and the title is "Fix the thing"
- **THEN** there is no key

### Requirement: Every pull request answer names its task

Answers about a pull request SHALL carry `task`: null when no key is found; `{key, found: false}` when the tracker has no such task or cannot be asked; else `key`, `found: true`, `title`, `status`, the task's `url` and `file` when it has them, and `note` with `docId` and `blockId` when the description holds "docId <id>, blockId <id>". The task SHALL be looked up in the backend of the project that owns the repository path, else the current project's, else the Markdown backend.

#### Scenario: a task cut from a note

- **WHEN** pull request 12 is on `personal-7-Fix-the-thing` and the tracker's `PERSONAL-7` is "Fix the thing", `In Review`, with the description "Task: docId abc123, blockId XyZ_9. Keep its status current"
- **THEN** `task` has `key` PERSONAL-7, `found` true, that title and status, the task's file, and `note` with `docId` abc123 and `blockId` XyZ_9

#### Scenario: the tracker cannot say

- **WHEN** the tracker has no `PERSONAL-7`, or raises an error when asked
- **THEN** `task` is `{"key": "PERSONAL-7", "found": false}`

#### Scenario: a branch and title with no key

- **WHEN** the pull request is "Fix a typo" on `fix-typo`
- **THEN** `task` is null

### Requirement: wf pr show answers where one pull request stands

`wf pr show [PR]` SHALL answer with `number`, `title`, `url`, `state`, `draft`, `author`, `base`, `head`, `head_sha`, `mergeable`, `merge_state`, `review`, `merged_at`, `merge_commit`, `updated_at`, `size` (`files`, `additions`, `deletions`), `checks`, `task` and `verdict`, from one `gh pr view` call.

#### Scenario: a pull request that is ready

- **WHEN** pull request 12 is open, mergeable, with one passing check, 3 files changed, 10 additions and 2 deletions
- **THEN** `verdict` is "ready to merge" and `size` is `{"files": 3, "additions": 10, "deletions": 2}`

### Requirement: Checks are counted as passed, failed, pending or skipped

`checks` SHALL count check runs and commit statuses as one list: `passed` for success; `skipped` for skipped or neutral; `pending` for a check run not yet completed or a status that is pending or expected; `failed` for everything else, a cancelled check included. `state` SHALL be `none` with no checks, else `failing` when any failed, else `pending` when any is pending, else `passing`.

#### Scenario: seven checks

- **WHEN** the checks are `unit` passed, `lint` failed, `e2e` in progress, `docs` skipped, `old` cancelled, the status `ci/legacy` success and the status `ci/slow` pending
- **THEN** `state` is `failing` with 2 passed, 2 failed, 2 pending and 1 skipped

#### Scenario: none, and all passing

- **WHEN** there are no checks, and then one passing check
- **THEN** `state` is `none`, and then `passing`

### Requirement: Failing and running checks are named, with their run and job

`checks.failing` SHALL list each failed check and `checks.pending_checks` each pending one, by `name`, `workflow` when it has one, and `url`. When the URL holds `/actions/runs/<run>`, the entry SHALL carry `run_id` as a number, and `job_id` too when `/job/<job>` follows. Each failing entry SHALL carry `conclusion` in lower case, or `failed` when GitHub gave none.

#### Scenario: two failed jobs of one run

- **WHEN** `lint` failed in job 22 of run 900, `old` was cancelled in job 44 of that run, and `e2e` and the status `ci/slow` are not finished
- **THEN** `failing` is `lint` (failure, run 900, job 22) and `old` (cancelled, run 900, job 44), and `pending_checks` is `e2e` and `ci/slow`

### Requirement: The verdict is the first thing in the way of merging

`verdict` SHALL be one line. It SHALL be "merged as <first 8 characters of the merge commit>" for a merged pull request, "closed without merging" for a closed one, and "conflicts with <base>" for an open one that conflicts, whatever its checks and reviews say. For an open pull request with nothing in the way it SHALL be "GitHub is still working out whether it merges cleanly" when `mergeable` is `UNKNOWN`, else "ready to merge".

#### Scenario: merged, closed and conflicting

- **WHEN** the pull request is merged as `abcdef1234567890`, then closed, then open and conflicting with its base `stage`
- **THEN** the verdicts are "merged as abcdef12", "closed without merging" and "conflicts with stage"

#### Scenario: merged with no merge commit given

- **WHEN** the pull request's state is `MERGED` and GitHub gives no merge commit
- **THEN** the verdict is "merged"

#### Scenario: nothing in the way

- **WHEN** the pull request is open, mergeable, with one passing check and no review asked for
- **THEN** the verdict is "ready to merge"

#### Scenario: GitHub has not decided

- **WHEN** the pull request is open with passing checks and `mergeable` is `UNKNOWN`
- **THEN** the verdict is "GitHub is still working out whether it merges cleanly"

### Requirement: An open pull request that is not ready says everything in the way

For an open pull request without conflicts, `verdict` SHALL be "not ready: " followed by each of these that holds, in this order, separated by commas: "a draft"; "changes requested"; "<n> check failing" or "<n> checks failing", or when none failed "<n> check still running" or "<n> checks still running"; and "review required".

#### Scenario: one thing in the way

- **WHEN** the pull request is a draft; or has changes requested; or needs a review; or has `unit` and `lint` failing; or has `unit` in progress
- **THEN** the verdicts are "not ready: a draft", "not ready: changes requested", "not ready: review required", "not ready: 2 checks failing" and "not ready: 1 check still running"

#### Scenario: several things in the way

- **WHEN** the pull request is a draft with one failing check
- **THEN** the verdict is "not ready: a draft, 1 check failing"

### Requirement: wf pr show prints the summary as lines

As text, `wf pr show` SHALL print "#<number> <title>", the URL, the verdict, "<state>[, draft]: <head> → <base> by <author>", "checks:" with the counts that are not zero or "no checks", a "✗ <name> (<workflow>)" line for each failing check, the review decision when there is one, and "size: <n> files, +<a> -<d>".

#### Scenario: the first lines

- **WHEN** the summary of the open pull request 12 "PERSONAL-7 Fix the thing" from `personal-7-Fix-the-thing` into `stage`, with one passing check, is printed
- **THEN** the text starts with "#12 PERSONAL-7 Fix the thing" and holds "ready to merge", "open: personal-7-Fix-the-thing → stage" and "checks: 1 passed"

### Requirement: The printed summary ends with the task

As text, a pull request's summary SHALL end with "task: <KEY> [<status>] <title>", or "task: <KEY> (not in the tracker)" when the tracker has no such task, or "task: none found in the branch or title". Under it SHALL come "note <docId>, block <blockId>" when the task was cut from a note, and the task's URL and file when it has them.

#### Scenario: a task with a note

- **WHEN** the summary of pull request 12 for `PERSONAL-7`, cut from a note, is printed
- **THEN** the text holds "task: PERSONAL-7 [In Review] Fix the thing" and "note abc123, block XyZ_9"

### Requirement: wf pr list lists the repository's pull requests with checks and task

`wf pr list` SHALL list pull requests with `--state` (`open` by default, `closed`, `merged` or `all`), `--mine` for those the signed-in account opened, `--search` for GitHub search terms, and `--limit` (30 by default). Each SHALL carry `number`, `title`, `url`, `state`, `draft`, `author`, `base`, `head`, `mergeable`, `review`, `updated_at`, `checks` and `task`.

#### Scenario: my pull requests matching a search

- **WHEN** the list is asked for with `--mine` and `--search typo`
- **THEN** `gh pr list` is called with `--author @me` and `--search typo`

#### Scenario: one pull request with a task and one without

- **WHEN** the list holds #12 "PERSONAL-7 Fix the thing" and #13 "Fix a typo" on `fix-typo`
- **THEN** the first one's task key is `PERSONAL-7` and the second has no task

### Requirement: The list marks each pull request by its checks and flags

As text, each listed pull request SHALL be "<mark> #<number> <title>" with the mark ✓ for passing checks, ✗ for failing, … for pending and – for none, followed by `[draft]`, `[conflicts]`, `[changes requested]` and `[approved]` for each that holds, and a second line "<head> → <base> · checks: <counts> · task: <task>". With no pull requests it SHALL print "No pull requests.".

#### Scenario: a passing one and a failing draft

- **WHEN** #12 passes its checks, and #13 "Fix a typo" is a draft that conflicts and has a failing check
- **THEN** the text holds "✓ #12 PERSONAL-7 Fix the thing", "✗ #13 Fix a typo [draft] [conflicts]" and "task: PERSONAL-7 [In Review] Fix the thing"

#### Scenario: nothing to list

- **WHEN** the list is empty
- **THEN** the text is "No pull requests."

### Requirement: wf pr checks says why each failing check failed

`wf pr checks [PR]` SHALL answer with the pull request's `number`, `title`, `url`, `head` and its checks. For each failing check that has a run and a job, it SHALL add `failed_steps`, the names of the job's steps that failed. The command SHALL exit 1 when any check failed. With `--no-logs` it SHALL name the failing checks from one `gh` call and add no steps, annotations or logs.

#### Scenario: a lint job that failed at one step

- **WHEN** the check `lint` of workflow `CI` failed in job 22 of run 900, whose steps are `Checkout` (success) and `Run actionlint` (failure)
- **THEN** `lint` has `failed_steps` of `Run actionlint`, and the text holds "✗ lint (CI): failure" and "failed at: Run actionlint"

#### Scenario: names only

- **WHEN** the checks are asked for without logs
- **THEN** the failing check has no `log_tail` and `gh` was called once

### Requirement: A failing check names the files and lines it pointed at

For each failing check with a job, `wf pr checks` SHALL add `annotations`, read from `repos/<owner>/<repo>/check-runs/<job>/annotations`: each annotation of level `failure` whose path is not `.github`, as `path`, `line` and `message`, at most 20 a job. As text each SHALL be printed as "<path>:<line>: <message>". When they cannot be read, the check SHALL have none.

#### Scenario: a linter's finding among the job's own messages

- **WHEN** job 22 has a failure at `.github` line 22 "Process completed with exit code 1.", a failure at `src/chat.ts` line 1 "Run autofix to sort these imports!", and a warning
- **THEN** `annotations` is the one entry for `src/chat.ts`, line 1, and the text holds "src/chat.ts:1: Run autofix to sort these imports!"

### Requirement: The end of a failing job's log is given for the first three jobs

`wf pr checks` SHALL add `log_tail` to the first 3 failing checks that have a job and were not cancelled: the output of `gh run view --job <job> --log-failed`, with the job name, step name and timestamp that start each line removed. A log longer than 4,000 characters SHALL keep its last 4,000, after "… ". Later failing checks SHALL be named without a log.

#### Scenario: six failing jobs

- **WHEN** six checks failed, each in its own job
- **THEN** the first three have a `log_tail` and the last three do not

#### Scenario: a long log

- **WHEN** the log has 500 lines, "line 0" to "line 499", and the limit is 60 characters
- **THEN** `log_tail` starts with "… ", ends with "line 499" and is at most 62 characters long

#### Scenario: what is left of each line

- **WHEN** the log's lines are the job `lint`, the step `Run actionlint`, a timestamp, and then "build.yml:249: use find" and "##[error]exit code 1"
- **THEN** `log_tail` is those two texts, one a line

### Requirement: A job that failed in a run still going is read through the API

When `gh run view --log-failed` gives no log, as it does until the whole run has ended, the log SHALL be read with `gh api --allow-escape-sequences repos/<owner>/<repo>/actions/jobs/<job>/logs`, with colour codes and leading timestamps removed and everything after the last line holding `##[error]` dropped. When that fails too, `log_tail` SHALL be "(log not available: <the first call's message>)".

#### Scenario: the run is still in progress

- **WHEN** the first call fails and the job's log is "setting up", a coloured "build.yml:249: use find", "##[error]Process completed with exit code 1." and "Post job cleanup.", each after a timestamp
- **THEN** `log_tail` is the first three lines without timestamps or colour codes

#### Scenario: no log either way

- **WHEN** the first call fails with "still in progress" and the API call fails too
- **THEN** `log_tail` is "(log not available: still in progress)"

### Requirement: wf pr checks prints failing checks first, then the ones still running

As text, `wf pr checks` SHALL print "#<number> <title>" and the counts, then for each failing check "✗ <name> (<workflow>): <conclusion>", "failed at: <steps>", its URL, its annotations, and its log indented by 4 spaces. It SHALL end with "… still running: " and the names of the first 5 pending checks, with " and <n> more" when there are more.

#### Scenario: the log under its check

- **WHEN** `lint` failed with the log line "build.yml:249: use find"
- **THEN** the text holds "    build.yml:249: use find", indented under the check

### Requirement: wf pr runs lists recent workflow runs

`wf pr runs` SHALL list GitHub Actions runs in the order `gh run list` gives them, newest first, narrowed by `--branch`, `--workflow` (its name or file) and `--commit`, up to `--limit` (10 by default). Each run SHALL carry `id`, `workflow`, `title`, `status`, `conclusion`, `event`, `branch`, `sha`, `created_at` and `url`.

#### Scenario: narrowed to a branch, a workflow and a commit

- **WHEN** runs are asked for with `--branch main --workflow deploy.yml --commit abc --limit 3` and run 900 on `main` succeeded
- **THEN** `gh run list` gets those four values, and the first run has `id` 900 and `conclusion` success

### Requirement: A run is printed as one marked line

As text, each run SHALL be "<mark> <id> <workflow> · <branch> <first 8 characters of sha> · <conclusion, or status when there is none> · <created_at>". The mark SHALL be … for a run that is not completed, ✓ for success, – for skipped and ✗ for any other conclusion. With no runs the text SHALL be "No workflow runs.".

#### Scenario: a deploy run on main

- **WHEN** run 900 of "Deploy prod" on `main` at a commit starting `ffffffff` succeeded, created at 2026-11-27T19:13:36Z
- **THEN** the text is "✓ 900 Deploy prod · main ffffffff · success · 2026-11-27T19:13:36Z"

#### Scenario: no runs

- **WHEN** there are no runs
- **THEN** the text is "No workflow runs."

### Requirement: wf pr run shows one run's jobs and why the failed ones failed

`wf pr run <RUN_ID>` SHALL answer with the run's `id`, `workflow`, `title`, `status`, `conclusion`, `event`, `branch`, `sha`, `attempt`, `created_at`, `url` and `jobs`, each job with `id`, `name`, `status`, `conclusion`, `url` and `failed_steps`. The first 3 jobs whose conclusion is failure SHALL carry `log_tail`, unless `--no-logs` is given. The command SHALL exit 1 when the run has a conclusion other than success or skipped.

#### Scenario: a build that failed on its second attempt

- **WHEN** run 900 of "Build APK" failed on attempt 2, with the job `changes` passing and the job `build` failing at the step `Build` with the log "Could not resolve plugin"
- **THEN** `build` has `failed_steps` of `Build` and that `log_tail`, `changes` has no log, and the text holds "✗ 900 Build APK: failure (attempt 2)" and "failed at: Build"

### Requirement: wf pr run prints the run, then each job

As text, `wf pr run` SHALL print "<mark> <id> <workflow>: <conclusion, or status when there is none>", adding " (attempt <n>)" from the second attempt on, then "<branch> <first 8 characters of sha> · <url>". Each job SHALL follow as "<mark> <name>: <conclusion, or status>", with "failed at: <steps>" under it when steps failed and its log indented by 8 spaces. The marks SHALL be those of `wf pr runs`.

#### Scenario: a run still going

- **WHEN** run 901 of "CI" is in progress with the job `unit` in progress
- **THEN** the text holds "… 901 CI: in_progress" and "… unit: in_progress", and the command exits 0

### Requirement: wf pr workflows lists the workflows with their last run

`wf pr workflows` SHALL list every workflow of the repository, disabled ones included, with `id`, `name`, `path`, `state`, `enabled` (true when the state is `active`), `triggers` and `last_run`. `last_run` SHALL be the newest run of that workflow's name among the repository's newest 100 runs, as `id`, `status`, `conclusion`, `branch`, `created_at` and `url`, or null when there is none among them.

#### Scenario: a workflow that ran twice and one that never ran

- **WHEN** `CI` has run 900 (failure) and the older run 800 (success), and `Deploy` is `disabled_manually` with no run
- **THEN** `CI` has `last_run` 900 with conclusion failure, and `Deploy` has `enabled` false and `last_run` null

### Requirement: What starts a workflow is read from its file in the checkout

`triggers` SHALL be read from the workflow's file, looked for at its path under `--repo-path` and each folder above it: "<event> (<branches>)" for an event limited to branches, the event's name otherwise, "cron <expression>" for each schedule, "manual" for `workflow_dispatch`, and "after <workflows>" for `workflow_run`. It SHALL be null when the file is not there or cannot be parsed, and whenever `--repo` is given.

#### Scenario: a file with four triggers

- **WHEN** `ci.yml` has `push` on `main` and `stage`, `pull_request`, a schedule `0 3 * * *` and `workflow_dispatch`, and the command runs from a folder inside the checkout
- **THEN** `triggers` is "push (main, stage)", "pull_request", "cron 0 3 * * *" and "manual"

#### Scenario: no file to read

- **WHEN** the workflow's path is `dynamic/github-code-scanning/codeql`, or `--repo acme/other` is given
- **THEN** `triggers` is null

#### Scenario: a file that cannot be parsed, and one with no events

- **WHEN** the workflow's file is not valid YAML, and then a file whose `on` is empty
- **THEN** `triggers` is null for the first and an empty list for the second, which the text shows as "no trigger"

#### Scenario: started by other workflows

- **WHEN** the file has `workflow_run` naming the workflows `Build` and `Test`, and then `workflow_run` naming none
- **THEN** `triggers` is "after Build, Test", and then "workflow_run"

### Requirement: wf pr workflows prints each workflow in two lines

As text, each workflow SHALL be "<mark> <name> (<file name>)", then "[<state>]" when it is not enabled, then "· <triggers>" when they are known, with the mark of its last run or "·" when it has none. The second line SHALL be "last: <conclusion, or status> · <branch> · <created_at> · run <id>", or "last: none in the last 100 runs". With no workflows it SHALL print "No workflows.".

#### Scenario: a failing workflow and a disabled one

- **WHEN** `CI` last failed on `stage` in run 900, and `Deploy` is disabled with a manual trigger and no run
- **THEN** the text holds "✗ CI (ci.yml) · push (main, stage), pull_request, cron 0 3 * * *, manual", "last: failure · stage · 2026-11-27T19:13:36Z · run 900" and "· Deploy (deploy.yml) [disabled_manually] · manual"

### Requirement: wf pr review gathers what a review reads

`wf pr review [PR]` SHALL answer with everything `wf pr show` gives and: the task's `description`; `body`, the pull request's own description; `files`, each with `path`, `additions` and `deletions`; and `discussion`, in the order it was said: each review that has text or a state other than `COMMENTED`, and each comment, with `kind`, `author`, `at`, `body`, and a review's `state`.

#### Scenario: a review, an empty review and a comment

- **WHEN** one reviewer asked for changes at 09:00 with "Needs a test", a bot left a review with no text at 09:30, and a comment "Why not b?" came at 10:00
- **THEN** `discussion` is the review asking for changes, then the comment, and the empty review is left out

### Requirement: The diff is given up to 60,000 characters

`wf pr review` SHALL add `diff`, the output of `gh pr diff`, cut to its first 60,000 characters, with `diff_truncated` true when it was cut. When the diff cannot be read, `diff` SHALL be "(diff not available: <gh's message>)".

#### Scenario: a diff over the limit

- **WHEN** the diff is 500 characters and the limit is 100
- **THEN** `diff` is 100 characters long, `diff_truncated` is true, and the text holds "## Diff (first 100 characters; the rest is cut)"

#### Scenario: a short diff

- **WHEN** the diff is two lines starting "diff --git"
- **THEN** `diff` is the whole diff and `diff_truncated` is false

### Requirement: wf pr review prints the summary and then one section each

As text, `wf pr review` SHALL print the summary of `wf pr show`, then "## Task <KEY>" with the task's description when it has one, "## Description" with the pull request's or "(none)", "## Discussion" when anything was said, each entry as "- <author> (<state>), <time>:" over its indented text, "## Files" with "- <path> (+<additions> -<deletions>)" lines, and "## Diff".

#### Scenario: a pull request with a task, a review and one file

- **WHEN** the review of pull request 12 is printed, with the task description "Make the thing work.", a review asking for changes with "Needs a test", and the file `a.py` with 9 additions and 1 deletion
- **THEN** the text holds "## Task PERSONAL-7", "Make the thing work.", "## Description", "(changes requested)", "    Needs a test", "- a.py (+9 -1)" and "## Diff" followed by the diff

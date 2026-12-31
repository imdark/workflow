# agent-run-loops Specification

## Purpose
When a Claude Code run on a device may end. A run that says it is done is sent back to work while a test, typecheck or lint command that failed has not passed again, while code it edited is unchecked, while it passes the code of other plan steps without a check of its own, or while a search or fetch of a research run is unanswered. It is sent back 3 times at most, and what is still open then is written with its result. A research run's searches and fetches are kept in a query log, which the research half reads. NotesGraph's cloud runner keeps the same rules.

## Requirements

### Requirement: A run that edited code is sent back until its checks pass, 3 times at most

When a run that edited code is about to stop while a check that failed has not passed since, or with no check passed since its last code edit, the `Stop` hook SHALL print `{"decision": "block", "reason": <what is open>}`. The reason SHALL name the command or the file, say "round <n> of 3", and ask for the full answer again. The fourth stop SHALL be let through.

#### Scenario: a red test

- **WHEN** the run edits `src/a.py`, `yarn test` fails and the run stops four times with nothing changed
- **THEN** the first three stops are blocked with "`yarn test` failed and has not passed since", rounds 1 to 3, and the fourth ends the run

#### Scenario: a green test

- **WHEN** the run edits code, its test passes and it stops
- **THEN** it ends at the first stop

#### Scenario: fixed after a send-back

- **WHEN** the run is sent back over `yarn test`, edits the code and `yarn test` passes
- **THEN** its next stop ends the run

#### Scenario: edited and never checked

- **WHEN** a test passed, then the run edits `src/a.py` and stops
- **THEN** it is sent back with "you edited src/a.py and no test, typecheck or lint command has passed since your last code edit"

### Requirement: The rounds are shared by everything that is open

The 3 rounds SHALL be counted once for a run, over its checks and its searches together. One stop with both open SHALL use one round and name both in one message.

#### Scenario: a gap, then a red test

- **WHEN** a research run is sent back over an open gap, then edits code and its test fails, and it stops three more times
- **THEN** two more stops are blocked, the first naming both, and the fourth stop ends the run

### Requirement: Only edits to code in the run's checkout need a check

A successful `Edit`, `MultiEdit`, `Write` or `NotebookEdit` SHALL count as an edit to code when its path is in the run's checkout and has an extension that is not one of `.md`, `.mdx`, `.markdown`, `.txt`, `.rst`, `.csv`, `.tsv`, `.log`, `.png`, `.jpg`, `.jpeg`, `.gif`, `.svg` or `.webp`. A run that works in its own job folder has no checkout, so none of its edits count. Code changed by a shell command does not count.

#### Scenario: a note and a file elsewhere

- **WHEN** the run edits `notes.md` in the checkout and writes `scratch.py` outside it
- **THEN** it may stop

### Requirement: A check is a command that runs a test, a typecheck or a linter

A check SHALL be a simple command within a `Bash` call that runs a known test runner, typechecker, linter or build check, or a call to an MCP tool whose name ends in `run_tests`, `typecheck`, `lint` or `test`. A command that only names one in its arguments, such as a search or a commit message, and the body of a heredoc SHALL NOT be a check.

#### Scenario: two checks on one line

- **WHEN** the run executes `python -m pytest -q tests && ruff check .`
- **THEN** it ran two checks

#### Scenario: a commit message

- **WHEN** the run executes `git commit -m "fix vitest; yarn test"`
- **THEN** it ran none

### Requirement: A check failed when its call failed or its output says so

A check SHALL count as failed when its tool call failed, or when the output of a call that succeeded holds `FAIL` or `FAILED`, a TypeScript error code (`error TS…`), or a count of failures above zero. A check that is not installed ("command not found", exit code 127) SHALL NOT count as failing, nor as passed.

#### Scenario: a pipe hides the exit code

- **WHEN** `pytest 2>&1 | tail -5` exits 0 and prints "2 failed, 3 passed"
- **THEN** the check failed

#### Scenario: no failures

- **WHEN** `yarn test` prints "12 passed, 0 failed"
- **THEN** it passed

### Requirement: A check in the background counts when it ends

A check Claude Code runs in the background SHALL count as neither passed nor failed until the session's transcript says it ended. Exit code 0 with no failures in its output SHALL then pass it, and a "failed" status SHALL fail it; one that was killed counts as neither. A pass SHALL NOT count when code was edited while it ran. A check the shell detached with a single `&` SHALL NOT count at all.

#### Scenario: still running, then green

- **WHEN** the run edits code and starts `yarn test` in the background
- **THEN** starting it does not make the edit checked, and its end with exit code 0 does

#### Scenario: red in the background

- **WHEN** that `yarn test` ends with exit code 1 and the run says it is done
- **THEN** it is sent back with "`yarn test` failed and has not passed since"

#### Scenario: detached by the shell

- **WHEN** the run edits code, executes `yarn test > out.log &` and stops
- **THEN** it is sent back over the unchecked edit

### Requirement: A failed check is made good only by the same check

A failed check SHALL stop counting only when a check of the same kind passes that covers all it covered: with no targets or with targets that hold every one of the failed check's, and with no filter the failed one did not have.

#### Scenario: another check passes

- **WHEN** `npx vitest run src/a.spec.ts` failed, then a typecheck and `npx vitest run src/b.spec.ts` pass
- **THEN** the run is still sent back over `src/a.spec.ts`

#### Scenario: the whole suite passes

- **WHEN** `npx vitest run` then passes
- **THEN** the run may stop

### Requirement: "Not verified" ends a run early only when no check is failing

An answer that holds "Not verified:" SHALL be let through before the third round only when the run was already sent back over its checks, no check is failing, and it is not a review passing code unchecked.

#### Scenario: nothing to run the check with

- **WHEN** the run edited code, was sent back once and answers "Not verified: there's no docker here."
- **THEN** it ends

#### Scenario: a failing test

- **WHEN** `yarn test` fails and the answer says "Not verified: flaky."
- **THEN** the run is sent back

### Requirement: A failed last write is sent back once

When the last call of the main agent that counts failed, the run SHALL be sent back once. A failed file edit, a failed shell command that is not a lookup (such as `rg`, `ls` or `git diff`) and a failed MCP tool whose name starts with a writing verb count. A later call that succeeds SHALL clear it. A call the person interrupted, an error that starts "Stop:" and a subagent's failure SHALL NOT count.

#### Scenario: a note that was not written

- **WHEN** the run's last call, `mcp__notesgraph__update_block`, fails with "HTTP 500" and it stops twice
- **THEN** the first stop is blocked, naming the tool and the error, and the second ends the run

### Requirement: A PASS verdict is sent back while a check the run made is failing

A run that edited no code SHALL be let through with a check failing, unless the last line of its answer that starts "VERDICT:" says PASS: then it SHALL be sent back over that check.

#### Scenario: a reviewer

- **WHEN** a run that edited nothing sees `yarn test` fail
- **THEN** it may end with "VERDICT: FAIL" and is sent back with "VERDICT: PASS"

### Requirement: A review passes code only on a check of its own

A plan step with no branch of its own that has code of earlier steps merged in SHALL be sent back, up to the same 3 times, when the last verdict of its answer is PASS and no check has passed in the run. "Not verified:" SHALL NOT end it sooner. If its final answer is still such a PASS, the run SHALL fail. Merged work that changed no code file needs no check.

#### Scenario: never checked

- **WHEN** such a step runs no check and stops four times with "VERDICT: PASS"
- **THEN** three stops are sent back with "your verdict is PASS but no test, typecheck or lint command has passed in this run", and the run is reported as an error, with the error "the review passed code it did not check"

#### Scenario: checked after the send-back

- **WHEN** a test passes after the first send-back and it stops with "VERDICT: PASS" again
- **THEN** the run is done with that answer

#### Scenario: the work is rejected

- **WHEN** its answer quotes an earlier "VERDICT: PASS" and ends "VERDICT: FAIL"
- **THEN** it may stop with no check run

#### Scenario: prose

- **WHEN** the merged work changed only `docs/guía.md` and the answer is "VERDICT: PASS"
- **THEN** it may stop with no check run

### Requirement: A research run is sent back while a gap is open, 3 times at most

When a `research` run is about to stop with open gaps, the `Stop` hook SHALL send it back, listing each by its number in the query log with its source, query and outcome, 20 at most and the rest counted. A gap is a search with no hits, or a search or fetch that failed. A search of the person's notes SHALL NOT be a gap, nor a search that only missed some of its sources.

#### Scenario: nothing answers it

- **WHEN** a web search for "nothing" has 0 hits and the run stops four times
- **THEN** three stops are blocked naming "1. web: nothing (0 hits)", and the fourth ends the run

#### Scenario: a search of the notes

- **WHEN** a keyword search of the notes finds nothing
- **THEN** the run may stop

### Requirement: A gap is closed by a later lookup that found something

A gap SHALL close by itself when a later lookup of the same kind and the same query or URL, in any case, brings something back; when that misses too, only the later one stays open. Any other gap SHALL close when the run calls `query_log` with `closed: [{gap, by}]`, both numbers from the log. A pair SHALL be refused, with the reason in the result, when a number is not in the log, or `by` came before the gap or found nothing.

#### Scenario: the same words work later

- **WHEN** "same words" has no hits and "Same words" later has 2
- **THEN** no gap is open

#### Scenario: a pair that proves nothing

- **WHEN** lookup 1 had a hit, 2 and 3 had none, and the run closes 2 by 1 and 2 by 3
- **THEN** the result starts "Not closed:", with "2 by 1: 1 came before the miss" and "2 by 3: 3 found nothing", and ends "Still open: 2, 3."

### Requirement: What is still open is written with the run's result

When a run ends with a result while something is open, the runner SHALL add a paragraph to the result, and a line starting with `!` to the transcript, for each of: "Open gaps", with how many searches or fetches are unanswered, and "Not verified", with the failing checks, the unchecked edit or the failed call. With nothing open the result SHALL be the agent's answer unchanged.

#### Scenario: a red test at the end

- **WHEN** a run ends at its fourth stop with a failing test
- **THEN** the reported result is its answer followed by "Not verified: " and the command that failed

#### Scenario: gaps left

- **WHEN** a research run ends with one gap open after 3 rounds
- **THEN** its result ends "Open gaps: 1 search or fetch still unanswered after 3 more rounds of searching (see query-log.md)."

### Requirement: Some stops are not judged

A stop SHALL NOT be judged, and SHALL use no round, when the person sent the run an instruction, which is handed over instead, or while the run has background tasks.

#### Scenario: an instruction at the stop

- **WHEN** the person sent "Use the other file" and the run stops with unchecked code
- **THEN** it is sent back with the instruction alone, and its next stop is round 1 of 3

#### Scenario: waiting for background work

- **WHEN** the run stops with a background task running
- **THEN** the stop is let through and no round is used

### Requirement: The state is kept in the job's folder

What the hooks noted SHALL be kept in `gate.json` in the job's folder, readable by its owner only, and calls that finish at the same time SHALL all be counted. A resumed run SHALL keep its failing checks and used rounds; a new attempt SHALL start over. A `gate.json` that cannot be read counts as empty, and an error while judging SHALL let the run go on.

#### Scenario: sixteen checks fail at once

- **WHEN** 16 hook processes record a failed check at the same time
- **THEN** all 16 are in `gate.json`

#### Scenario: a resumed run

- **WHEN** a run that used one round is resumed and stops with its test still failing
- **THEN** it is told "round 2 of 3"

### Requirement: A research run keeps a query log

For every search and fetch a `research` run makes, its subagents' included, a hook SHALL add a row to `query-log.jsonl` in the job's folder: the kind, source, query or URL, and the number of hits or why it failed. It covers web searches and fetches, `curl` and `wget`, `fetch_source`, searches of the notes and OmniSeek, with one row for each call in a gather. A number the result does not give SHALL be shown as unknown. Other runs SHALL keep no log.

#### Scenario: a page that answers 404

- **WHEN** a fetch returns HTTP 404
- **THEN** its row says it failed with "HTTP 404"

#### Scenario: another kind of run

- **WHEN** a `claude-code` run ends
- **THEN** it has no `query-log.jsonl`, and its settings have no hook for one

### Requirement: The agent reads the log and the person gets it as a file

The `run` server SHALL offer a `research` run the `query_log` tool, allowed without asking, which lists the log as tables, what found nothing first, and the numbers still open. When the run ends, well or not, the runner SHALL upload the same text as `query-log.md` to the run's files. A failed upload SHALL be noted in the transcript and SHALL NOT change how the run ended. An empty log is not sent.

#### Scenario: a run that fails

- **WHEN** a research run fails after a search
- **THEN** `query-log.md` is among its files

#### Scenario: a run moved from another device

- **WHEN** a research run was moved here
- **THEN** the log says that what was looked up before the move is not listed

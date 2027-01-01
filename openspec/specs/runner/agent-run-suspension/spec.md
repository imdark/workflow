# agent-run-suspension Specification

## Purpose
A question to a person can wait for hours, and a run that waits holds a Claude process, its MCP servers and one of the runner's slots. When NotesGraph sends a limit with the job, `wf agent serve` closes a run whose question has waited that long and gives the job back. The answer queues the job again, and the run goes on in the same session and folder. This spec covers when a run is suspended, what is kept, how it goes on, what happens when it is cut off after that, and the cleanup of a suspended run that never goes on.

## Requirements

### Requirement: Only a job with a limit is ever suspended

A Claude Code job (any model but `command` and the configured provider's) whose claim carries `suspendAfterMs` SHALL be suspended once a question of its has waited that many milliseconds. Without it, or with null, the run SHALL wait with its process open for as long as the person takes, and Claude Code SHALL be started with the prompt on its command line.

#### Scenario: no limit

- **WHEN** a job whose `suspendAfterMs` is null runs
- **THEN** `cmd.json` has no `suspend`, and the prompt is Claude Code's last argument with no `--input-format`

#### Scenario: within the limit

- **WHEN** a question has waited less than the limit
- **THEN** the run is left as it is

### Requirement: A run is suspended only when the question is all that is going on

The run's process SHALL check every second, and SHALL suspend only when exactly one question waits, exactly one tool call is open (a subagent's call and the call that started it count as two) and no background task runs. Otherwise it SHALL wait until that is so.

#### Scenario: something else still runs

- **WHEN** the question is past the limit while another tool call is open, a subagent asked it, a background task runs, or a second question waits
- **THEN** the run is not suspended

#### Scenario: the background task ends

- **WHEN** the background task that held it off ends and the question still waits
- **THEN** the run is suspended

### Requirement: A run with a limit gets its prompt over stdin

For a job with `suspendAfterMs`, Claude Code SHALL be started with `--input-format stream-json` in place of the prompt on the command line, and the prompt SHALL be sent to its stdin as a user message. Stdin SHALL stay open so the run can be asked what it has spent, and SHALL be closed at the first `result` of the main conversation.

#### Scenario: the run's own result

- **WHEN** Claude Code prints the main conversation's `result`
- **THEN** its stdin is closed

### Requirement: What the session spent is read before it is closed

Before it ends Claude Code, the run's process SHALL ask it for the session's cost and tokens, waiting at most 5 seconds. A Claude Code that does not say SHALL NOT keep the run from being suspended; the spend then stays as last known.

#### Scenario: the spend is asked first

- **WHEN** a question passes the limit and Claude Code says the session cost $0.50
- **THEN** the run is suspended and the $0.50 is kept

### Requirement: An answer that comes before the end calls the suspension off

The run's process SHALL look again after reading the spend, and once more with Claude Code paused, whether the same question still waits alone. When it does not, Claude Code SHALL go on untouched and the run SHALL NOT be suspended. Otherwise it SHALL end Claude Code with SIGKILL, and then every process Claude Code had started.

#### Scenario: answered while the spend is read

- **WHEN** the answer arrives while Claude Code is asked for its spend
- **THEN** the run is not suspended

#### Scenario: answered while it is paused

- **WHEN** the answer arrives while Claude Code is paused to be ended
- **THEN** Claude Code goes on and ends by itself

### Requirement: A suspended run leaves what it needs to go on

A suspended run SHALL leave `suspended.json` in the job's folder, readable by the owner only: the question, when it was suspended, and the steps, cost, tokens and changes so far. It SHALL take a checkpoint first, with `why` `suspended`, and SHALL write no `exit_code` and leave no `waiting-*` file. The worktree SHALL stay, a profile's teardown SHALL NOT run yet, and a plan step's branch SHALL NOT be handed on. `mcp.json` SHALL be deleted.

#### Scenario: the folder of a suspended run

- **WHEN** a run that wrote `work.txt` and cost $0.50 is suspended
- **THEN** `suspended.json` holds `costUsd` 0.5, `repo/work.txt` is there, and `exit_code`, `waiting-*` and `mcp.json` are not

### Requirement: A suspended run gives its slot up and the job back

The runner SHALL free the run's slot, send the transcript not yet sent, and call `POST /api/registry/workspaces/<workspace>/jobs/<job id>/suspend` with `{questionId}`, trying 5 times with a longer pause each time. When all tries fail it SHALL count the run as suspended, and the job is claimed again once its lease lapses. `wf agent serve` SHALL print that the agent waits for an answer and its slot is free.

#### Scenario: another job takes the slot

- **WHEN** the runner has one slot, `job1` is suspended, `job2` is queued, and `job1` is then answered
- **THEN** `job1`, `job2` and `job1` again are run, and both are reported done

#### Scenario: the server is away for a moment

- **WHEN** the first two calls fail and the third succeeds
- **THEN** the transcript's rest was sent once and the run is suspended

### Requirement: A report goes before the job is given back

Before its first `suspend` call the runner SHALL send a report, also with no transcript left to send: the report carries the job's claim, and the call does not.

#### Scenario: nothing left to send

- **WHEN** a run whose whole transcript was sent is suspended
- **THEN** a report with status `running` is sent, and then `suspend` is called

### Requirement: A suspended research run's query log waits for its end

A `research` run's query log SHALL NOT be sent when the run is suspended, and SHALL be sent when it ends.

#### Scenario: suspended once

- **WHEN** a research run is suspended, goes on and finishes
- **THEN** its query log is sent once, at the end

### Requirement: A run whose claim is lost is not suspended or cleaned up

When the report before the call is refused because another runner has the job, the runner SHALL NOT make the call, and SHALL end the run as any run whose claim is lost (see `runner/agent-job-runner`). A run that loses its claim after it went on SHALL keep `resuming.json`, a call allowed and not yet made, and its hold on the worktree. A runner SHALL NOT delete the `suspended.json` of the runner that took its job folder over, nor clean up a run that another runner on the machine has gone on with.

#### Scenario: the claim is lost as the run is suspended

- **WHEN** another runner claims the job just as this one suspends its run
- **THEN** `suspend` is not called, nothing is cleaned up, and the run is printed as claimed by another runner

#### Scenario: the claim is lost after the answer

- **WHEN** a run that went on with an allowed call loses its claim
- **THEN** `resuming.json` holds the answer, the call is still allowed once, and the worktree is there

### Requirement: A run answered or stopped as it is given back is not left suspended

When the server answers that the job is not suspended, the runner SHALL go by its `jobStatus`: on `running` (answered meanwhile) it SHALL run the job again at once, on `queued` it SHALL leave it to the next claim, and on any other it SHALL clean the run up as one that never goes on.

#### Scenario: answered at that moment

- **WHEN** the reply is `{"suspended": false, "jobStatus": "running"}`
- **THEN** the run goes on at once without a new claim

#### Scenario: cancelled at that moment

- **WHEN** the reply is `{"suspended": false, "jobStatus": "cancelled"}`
- **THEN** the run is cleaned up

### Requirement: A suspended job that is claimed goes on only with its answer

When a job with `suspended.json` is claimed, the runner SHALL first read the question from NotesGraph. When it is unanswered, or NotesGraph cannot say, the job SHALL be given back with its files untouched and Claude Code not started. Only the 404 with which NotesGraph says it has no such question SHALL count as the question being gone: the run then goes on, told to ask again if it still needs the answer.

#### Scenario: claimed with no answer

- **WHEN** the question has no answer, or reading it gives a 500, or a 404 saying the registry API is not enabled
- **THEN** Claude Code is not started and `suspended.json` is unchanged

#### Scenario: the question is gone

- **WHEN** reading it gives a 404 with "No question 'q1' on job 'job1'"
- **THEN** the run goes on and its first message says to ask again

### Requirement: The run goes on in its session with the answer as the first message

The runner SHALL resume the suspended session in the folder it ran in. Its first message SHALL say how long the run was closed, the question, the person's answer, and to go on with the task. When the session can be resumed no more, the run SHALL start over in that folder with the task's prompt, the question and its answer, and a note that the earlier conversation is lost but its work is there.

#### Scenario: answered

- **WHEN** the person answers "My son, 7"
- **THEN** Claude Code is started with `--resume` and the session's id in the same worktree, and its first message holds "My son, 7"

#### Scenario: the session is lost

- **WHEN** the transcript and its copy in the checkpoint are gone
- **THEN** Claude Code starts without `--resume`, with the task and "My son, 7" in its prompt

### Requirement: A call allowed while suspended goes through once

When the person allowed the permission the run waited on, the first message SHALL tell the agent to make the same call again, and `approve` SHALL allow that call, same tool and same input, once without asking. For `Bash` the `description` SHALL NOT count as part of the input. Any other call, and the same call a second time, SHALL be asked about. A denied call SHALL be told as denied, with what the person said.

#### Scenario: the same call again

- **WHEN** a `Bash` call was allowed while suspended and the agent makes it again with another description, and then a third time
- **THEN** the first is allowed with no question and the next one is asked about

#### Scenario: denied

- **WHEN** the person denied it
- **THEN** nothing is let through

### Requirement: An approval given while suspended opens the profile's gates

The person's answer to an `ask_user` question the run was suspended on SHALL count for the profile's `gates` as one given while the run waits does (see `safety/approval-gates`). An answer to a question put to another agent, a permission or a push approval SHALL NOT.

#### Scenario: approved while suspended

- **WHEN** a tool waits for "Approve" and the person answers "Approve" while the run is suspended
- **THEN** the resumed run may call the tool without asking again

### Requirement: Steps, spend and changes count from before the suspension

A run that goes on SHALL report the steps, cost, tokens and changes of the whole run, without counting twice what the resumed session still counts itself. Its `--max-budget-usd` SHALL be what is left of `maxCostUsd`, and at least 0.01.

#### Scenario: a cap of 2 dollars

- **WHEN** a run with `maxCostUsd` 2 was suspended after 1 step and $0.50, and then takes 1 step for $0.25
- **THEN** Claude Code was resumed with `--max-budget-usd` 1.5, and the run reports 2 steps and $0.75

### Requirement: The transcript goes on without a new start

A run that goes on after its answer SHALL NOT repeat the opening lines or the line that setup was skipped, and Claude Code's start SHALL read "▶ going on · model <model> · <folder>". When the session could not be resumed the transcript SHALL say "↻ the session from before the question could not be restored; starting again with the answer".

#### Scenario: the answer comes

- **WHEN** a suspended run is resumed with its answer
- **THEN** the next line of the transcript starts "▶ going on"

### Requirement: A run cut off after its answer keeps the answer and the spend

From the moment a suspended run goes on until it ends, `resuming.json` in the job's folder SHALL hold what it was suspended with, its answer, and the first messages that told it. When the runner dies meanwhile and the job is claimed again, the run SHALL go on with that answer, without asking NotesGraph, with the same steps and spend from before and what was left of the cap. A call allowed while suspended and not yet made SHALL still go through once.

#### Scenario: the runner dies after the run went on

- **WHEN** a run with a cap of $2 that had spent $0.50 is answered and resumed, the runner dies, and the job is claimed again
- **THEN** it is resumed with a cap of $1.50 and reports the $0.50 as part of its cost

#### Scenario: the allowed call was made before the cut

- **WHEN** the agent made the allowed call and the runner then died
- **THEN** the next attempt is asked about that call

### Requirement: An answer is told once

When a run that was cut off after its answer is resumed, its first message SHALL be the answer again only when the session's transcript does not hold a message that told it. When it does, the message SHALL be the one any interrupted run gets (see `runner/agent-run-checkpoints`).

#### Scenario: the agent had read the answer

- **WHEN** the transcript holds the message with the answer
- **THEN** the next attempt's first message says the run was interrupted and does not repeat the answer

#### Scenario: the agent had not

- **WHEN** the run was cut off before the message reached the session
- **THEN** the next attempt's first message holds the answer

### Requirement: Only the running attempt's own suspension counts

Each attempt of a job with a limit SHALL mark the `suspended.json` it leaves with an id of its own. The runner SHALL delete, and not act on, one that an earlier attempt leaves while a newer attempt runs.

#### Scenario: an older process ends late

- **WHEN** an earlier attempt's `suspended.json` appears as the next attempt starts
- **THEN** the next attempt runs to its end and the file is gone

### Requirement: A suspended run that never goes on is cleaned up

`wf agent serve` SHALL check the suspended runs on this machine from its own server and workspace at its start and every 600 seconds. It SHALL clean up those NotesGraph calls `done`, `error`, `cancelled` or `moved`, and those it answers with the 404 "No job '<id>' …". Any other answer or failure, and a job that is running here, SHALL leave the run suspended.

#### Scenario: stopped while it waited

- **WHEN** the jobs of five suspended runs are `cancelled`, `running`, `queued`, `cancelled` but running here, and of another workspace
- **THEN** only the first is cleaned up

#### Scenario: a 404 that says nothing about the job

- **WHEN** reading the job gives a 404 saying the registry API is not enabled
- **THEN** the run stays suspended, with its worktree and checkpoint

### Requirement: Cleaning up does what the suspension put off

Cleaning up a suspended run SHALL run the profile's teardown and delete the saved state. Unless the run moved, its worktree SHALL be removed or kept by the rules for any ended run. Its checkpoint SHALL be dropped, except for one that moved or failed.

#### Scenario: a run with a teardown step

- **WHEN** a suspended run whose profile has a teardown step is cancelled
- **THEN** the teardown runs in the folder the run worked in, and `suspended.json` is gone

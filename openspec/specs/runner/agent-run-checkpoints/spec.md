# agent-run-checkpoints Specification

## Purpose
Keeps what an agent run needs to start again: where the repo stood, the work so far and the provider's conversation. The device runner packs this into the job's folder (`~/.wf/agent-jobs/<job id>/`) while the run is healthy, because a device that has lost the network can pack nothing. With it, a job claimed again on the same device resumes instead of starting over, a run can be handed to another runner through NotesGraph, and a follow-up run can carry on the conversation of a run that ended.

## Requirements

### Requirement: The run's starting point is saved once and kept across attempts

When a run's working folder is in a git repository, wf SHALL write `base.json` in the job's folder before the agent starts, with `top` (the repo's top folder), `base` (the commit checked out), `branch` (when on one), `common` (the repo's shared git folder) and `remote` (origin's URL, when there is one). A later attempt in the same checkout SHALL reuse the saved file. A saved file for another checkout SHALL be replaced.

#### Scenario: the job starts again after the agent committed

- **WHEN** the first attempt saved its starting point, the agent made a commit, and the job starts again in the same checkout
- **THEN** `base` is still the commit from before the first attempt, and `common` ends in `.git`

### Requirement: The provider's session is recorded as soon as it starts

When Claude Code announces its session id, wf SHALL write `session.json` in the job's folder with `id`, `cwd` (the run's working folder) and, once the transcript exists, `file` (its path). The transcript SHALL be looked for as `projects/*/<session id>.jsonl` under the folder named by `CLAUDE_CONFIG_DIR` in the run's environment, else in wf's own, else `~/.claude`.

#### Scenario: a run outside a repository

- **WHEN** a run in a folder with no git repository announces session `s-1` and its transcript exists
- **THEN** `session.json` holds a `file` ending in `s-1.jsonl`

### Requirement: Checkpoints are taken as the run goes, at most every 120 seconds

Each time the agent prints a line, wf SHALL start a checkpoint in the background when at least 120 seconds have passed since the last one was started (or since the run began) and none is still being taken. Reading the agent's output SHALL NOT wait for it. A checkpoint that fails SHALL leave the previous one in place and SHALL NOT stop the run.

#### Scenario: sixty seconds, then two minutes

- **WHEN** the agent prints at 60 seconds, at 121 seconds and at 150 seconds
- **THEN** no checkpoint is started at 60, one is started at 121, and none at 150

### Requirement: A checkpoint is written only when something moved

wf SHALL write a new checkpoint only when the work in the repository, the commit checked out, the size of the session transcript, or the run's steps, cost or tokens differ from the last checkpoint this attempt wrote. When nothing moved it SHALL make no new commit and SHALL leave the checkpoint and its `seq` as they are.

#### Scenario: nothing changed

- **WHEN** a checkpoint is taken twice with no change in between, then a file is added and it is taken again
- **THEN** the second writes nothing, and the third is written with `seq` 2

#### Scenario: only the spend changed

- **WHEN** the run's cost rises to 1.25 with no change to its files
- **THEN** a new checkpoint is written whose `spent.costUsd` is 1.25

### Requirement: The work is snapshotted without touching the agent's checkout

A checkpoint SHALL hold the working tree as a commit whose parent is the commit checked out: tracked and untracked files, without ignored ones. The commit SHALL be kept by the ref `refs/wf/checkpoints/<job id>` in that repository. The agent's index, branch, checked-out commit and stash SHALL stay as they were, and nothing SHALL be pushed.

#### Scenario: staged, untracked and ignored files

- **WHEN** the checkout has a staged change to `kept.txt`, an untracked `new.txt` and an ignored `.env`
- **THEN** the snapshot holds the changed `kept.txt` and `new.txt` but not `.env`, its parent is the commit checked out, and `git status` reads the same as before

### Requirement: The snapshot commit is made as wf

The snapshot commit SHALL have the message `wf checkpoint <job id>` and SHALL name `wf` as its author and committer, whatever git identity the checkout has or lacks. Each new snapshot SHALL replace the one the ref held: the ref points at one commit, not a chain of them.

#### Scenario: a checkout with no git identity

- **WHEN** job `job1` is checkpointed twice, with a file added in between, in a repository with no `user.name` set
- **THEN** `refs/wf/checkpoints/job1` is a commit with the subject `wf checkpoint job1` by `wf`, and its parent is the commit checked out

### Requirement: Big untracked files are left out of the snapshot

An untracked file over 10 MB SHALL be left out of the snapshot and listed in the manifest under `repo.filesSkipped`. With more than 200 such files, wf SHALL NOT snapshot the work at all, and the manifest SHALL have no `repo`.

#### Scenario: one big file and one small

- **WHEN** the checkout has an untracked `big.bin` over the limit and an untracked `small.txt`
- **THEN** the snapshot holds `small.txt` only, and `repo.filesSkipped` is `["big.bin"]`

### Requirement: A repository that holds the job's folder is not snapshotted

When the job's folder lies inside the repository the run works in (a home folder kept in git, for instance), wf SHALL NOT snapshot that repository: its checkpoint has no `repo`, no bundle and no checkpoint ref. The session SHALL still be kept.

#### Scenario: a home folder in git

- **WHEN** the job's folder, with the run's `mcp.json` in it, is inside the repository
- **THEN** the checkpoint's manifest has no `repo`, and the repository has no `refs/wf/checkpoints/<job id>`

### Requirement: The newest checkpoint replaces the one before it, whole

wf SHALL keep one checkpoint per job, in `checkpoint/` in the job's folder: `manifest.json`, `work.bundle` when the work was bundled, and `session.jsonl` when the transcript was copied. A new one SHALL be built in `checkpoint.new/` and swapped in, so a reader never sees parts of two.

#### Scenario: a second checkpoint

- **WHEN** a second checkpoint is written
- **THEN** `checkpoint/manifest.json` holds `seq` 2 and no `checkpoint.new/` or `checkpoint.old/` is left

### Requirement: The manifest says which run it is, when, why and what it spent

`manifest.json` SHALL hold `version` 1, `jobId`, `seq` (one more than the checkpoint before it, also across attempts), `takenAt` (UTC), `why` (`periodic`, `error` or `move`), `device` (the host's name), `job` (the `id`, `agentId`, `agentName`, `title`, `model` and `maxCostUsd` the runner wrote for the run), `spent` (`costUsd`, `tokens`, `steps`), `cwd`, and `session` (`id`, and `copied`: whether the transcript is in the checkpoint) when the run has a session.

#### Scenario: a checkpoint of a run three steps in

- **WHEN** a run titled "Fix it" with session `s-1`, 3 steps and a cost of 0.5 is checkpointed
- **THEN** the manifest has `seq` 1, `why` `periodic`, `job` `{"title": "Fix it"}` and `spent` `{"costUsd": 0.5, "tokens": null, "steps": 3}`

### Requirement: The manifest says where the work stands

When the work was snapshotted, the manifest's `repo` SHALL hold `base`, `top`, `head` (the commit checked out), `checkpoint` (the snapshot commit), `branch` and `remote` when the run's start had them, and `headBranch` (the branch checked out now, absent on a detached HEAD).

#### Scenario: the agent works in a subfolder

- **WHEN** the run works in `pkg/` of a repository on branch `main`
- **THEN** `cwd` is that subfolder, `repo.top` is the repository's top folder and `repo.headBranch` is `main`

#### Scenario: a detached HEAD

- **WHEN** the checkout has no branch checked out
- **THEN** `repo` has no `headBranch`

### Requirement: The manifest lists the files changed outside the working folder

The manifest's `outside` SHALL list, sorted and each once, the absolute paths of files outside the run's working folder that the run changed with Claude Code's `Edit`, `MultiEdit`, `Write` or `NotebookEdit` tools in calls that did not fail. With no such file the manifest SHALL have no `outside`.

#### Scenario: carried into the last checkpoint

- **WHEN** the last manifest lists `outside` `["/etc/x"]` and a checkpoint is taken for a move
- **THEN** the new manifest's `outside` is `["/etc/x"]`

### Requirement: A snapshot git cannot make leaves the checkpoint without the work

Each git command a checkpoint runs is given 60 seconds. When git cannot stage or commit the snapshot, or a command runs out of time, the checkpoint SHALL still be written, with its session and spend and with no `repo` and no `work.bundle`, in place of the one before it.

#### Scenario: git cannot read the checkout

- **WHEN** a checkpoint is due for a run with session `s-1` and git cannot say which commit is checked out
- **THEN** a checkpoint is written whose manifest has `session` and no `repo`, and `checkpoint/` holds no `work.bundle`

### Requirement: The bundle opens in a clone of origin

`work.bundle` SHALL be a git bundle of `refs/wf/checkpoints/<job id>` holding everything that ref has and no `origin` branch has, so it needs only commits origin has. In a repository with no `origin` branches it SHALL hold the commits from `base` to the ref. When git cannot bundle the work, or the bundle is over 50 MB, the checkpoint SHALL have no bundle and `repo.bundleSkipped` SHALL say why.

#### Scenario: the run started on a commit that was never pushed

- **WHEN** the run started on a local-only commit, the agent committed once more and left `half.txt` uncommitted
- **THEN** the bundle verifies in a fresh clone of origin, and fetching it, checking out the ref and resetting one commit back gives `half.txt` uncommitted on top of both commits

#### Scenario: no remote

- **WHEN** the repository has no remote
- **THEN** the bundle's one prerequisite is `base`

### Requirement: The transcript is copied up to its last whole line

A checkpoint SHALL copy the session's transcript to `checkpoint/session.jsonl` up to the end of its last complete line, since Claude Code may be writing to it.

#### Scenario: a line half written

- **WHEN** the transcript is `{"turn": 1}`, `{"turn": 2}` and then an unfinished line
- **THEN** `session.jsonl` holds the two whole lines only

### Requirement: A failed run takes a last checkpoint, sent before the error

When a run ends in an error, wf SHALL take a checkpoint with `why` `error` before it writes the run's result, without waiting for the 120 seconds; as any checkpoint, it is written only when something moved since the last. The runner SHALL send the newest checkpoint to NotesGraph before it reports the job's status as `error`, and SHALL report the error even when the checkpoint cannot be sent.

#### Scenario: the provider fails mid-run

- **WHEN** the agent ends with an error after writing a file
- **THEN** a checkpoint with `why` `error` is uploaded, and the report with status `error` comes after it

#### Scenario: a server with no checkpoint route

- **WHEN** the upload is answered 404
- **THEN** the job is still reported with status `error`

### Requirement: A job claimed again resumes its unfinished attempt

When a job that runs Claude Code starts and its folder has a `session.json` with an `id` and no `exit_code` (an attempt that never finished), wf SHALL start Claude Code with `--resume <session id>` in place of a fresh start, provided the session's `cwd` is the folder the new attempt works in and its transcript is there. It SHALL write `"resumed": true` in `cmd.json`, and the run's log SHALL say `↻ resuming the interrupted attempt's session, in the worktree it left`.

#### Scenario: the runner died while the agent worked

- **WHEN** a `claude-code` job is stopped after its agent wrote `work.txt`, and the job is run again
- **THEN** the second attempt gets `--resume s-first`, runs in the same worktree with `work.txt` still in it, and the run's changes list `work.txt`

#### Scenario: the earlier attempt finished

- **WHEN** the job's folder holds `session.json` and an `exit_code`
- **THEN** the job starts fresh, with no `--resume`

#### Scenario: another folder

- **WHEN** the saved session's `cwd` is not the folder the new attempt works in
- **THEN** the session is not resumed

### Requirement: A lost transcript is put back from the checkpoint

When the session's transcript is gone from Claude Code's folder but `checkpoint/session.jsonl` exists and `session.json` names the transcript's path, wf SHALL copy the checkpoint's transcript back to that path and resume. With no copy to put back, the job SHALL start fresh.

#### Scenario: the transcript was deleted

- **WHEN** the transcript named in `session.json` is missing and the checkpoint holds `{"saved": true}`
- **THEN** the session is resumed and the transcript's path holds `{"saved": true}`

### Requirement: A resumed run is told why it stopped, not the task again

A resumed attempt's prompt SHALL be a fixed note in place of the task: the run was interrupted because the runner stopped or lost contact with NotesGraph, the conversation is restored, the working folder is as it was left with uncommitted changes, a tool call in progress may not have completed, and it should check what is done before redoing anything and ask again for any answer it was waiting on.

#### Scenario: the second attempt's prompt

- **WHEN** an interrupted `claude-code` job is run again
- **THEN** Claude Code's last three arguments are `--resume`, the session id and the resume note

### Requirement: A resumed run does not prepare its working folder again

A resumed attempt SHALL skip the agent profile's setup steps, saying `⚙ setup skipped: resuming where the last attempt left it`, and SHALL skip putting a plan step on its branch. For a `research` job, or a job run from a server profile, that has setup steps and an interrupted attempt, wf SHALL decide whether to resume against the folder the setup handed the agent (`cwd` in `automation.json` in the job's folder) when it named one.

#### Scenario: a profile with a setup step

- **WHEN** a job with a setup step runs with `"resumed": true`
- **THEN** the setup step is not run and the transcript says "setup skipped: resuming"

#### Scenario: setup moved the agent

- **WHEN** `automation.json` in the job's folder names `repo/` as `cwd`, the profile has a setup step and an attempt was interrupted
- **THEN** resuming is decided against `repo/`

#### Scenario: no interrupted attempt, or no setup step

- **WHEN** `automation.json` names `repo/` but no attempt was interrupted, or the profile has no setup step
- **THEN** resuming is decided against the job's own folder

### Requirement: Each new checkpoint is sent to NotesGraph

While an agent job runs, the runner SHALL check on every report tick (2 seconds) whether the job's folder holds a checkpoint with a higher `seq` than the last one sent, and SHALL send it with `POST /api/registry/workspaces/<workspace>/jobs/<job id>/checkpoint?seq=<seq>` as `application/octet-stream`. Uploads SHALL run apart from the reports, one at a time, also when the run prints nothing.

#### Scenario: two checkpoints

- **WHEN** a checkpoint exists, a tick passes, a second checkpoint is written and another tick passes
- **THEN** `seq` 1 and then `seq` 2 are uploaded, each once

#### Scenario: the request

- **WHEN** checkpoint 3 of job `j1` in workspace `ws` is sent
- **THEN** the request is `POST /api/registry/workspaces/ws/jobs/j1/checkpoint?seq=3` with the packed bytes as its body

### Requirement: An upload carries the claim the runner holds

When the job has a `claimSeq`, the upload SHALL carry it as the query parameter `claim`. When such an upload is answered 409, the runner SHALL read the job, and send the upload again with the new `claimSeq` if the job is still its own. If another runner has the job, it SHALL send no more checkpoints, and on the next report tick SHALL stop the run as one whose claim is lost (`runner/agent-job-runner`) without reporting first. If the job cannot be read, the upload SHALL count as failed.

#### Scenario: another runner claimed the job

- **WHEN** an upload with `claim` 1 is answered 409 and another runner has the job
- **THEN** the run stops at the next tick, and nothing more is uploaded or reported

#### Scenario: this runner was given the job again

- **WHEN** an upload with `claim` 1 is answered 409 and the job is this runner's with `claimSeq` 2
- **THEN** the whole checkpoint is sent again with `claim` 2

### Requirement: An upload holds only four named files

The upload SHALL be a gzipped tar of the checkpoint's top-level `manifest.json`, `work.bundle`, `session.jsonl` and `handoff.md`, each only when it is there and a regular file. No other file or folder SHALL be in it. It SHALL be packed as `checkpoint.upload.tar.gz` in the job's folder and removed after the attempt to send it. A checkpoint replaced while it was being packed SHALL NOT be sent.

#### Scenario: stray files in the checkpoint folder

- **WHEN** `checkpoint/` also holds `handoff.md`, `stray.txt` and a subfolder
- **THEN** the upload holds `handoff.md`, `manifest.json` and `work.bundle` only

### Requirement: A failed upload is retried, skipped or given up on by its cause

After 404, or a web page in place of JSON, the runner SHALL send no more checkpoints for that job while it runs. After 400 or 413 it SHALL skip that checkpoint and send the next. A packed checkpoint over 100 MB SHALL NOT be sent, and SHALL be skipped the same way. After any other failure (the network, a server error, any other status) it SHALL try again on a later tick with the newest checkpoint by then.

#### Scenario: the network comes back

- **WHEN** checkpoint 1 fails on the network, checkpoints 2 and 3 are written, and the network returns
- **THEN** only checkpoint 3 is uploaded

#### Scenario: a server from before checkpoints

- **WHEN** the first upload is answered 404 and a newer checkpoint is written
- **THEN** nothing more is uploaded for the job

#### Scenario: a refused checkpoint

- **WHEN** checkpoint 1 is answered 400 and checkpoint 2 is then written
- **THEN** checkpoint 1 is not sent again and checkpoint 2 is uploaded

### Requirement: A run asked to move is handed over with a last checkpoint

When a report's answer carries `moveTo`, the runner SHALL stop the agent, keep the job's worktree and checkpoint ref, take a checkpoint with `why` `move` from the files the run left, upload it, and then report status `moved` with any transcript text not yet sent. It SHALL report `moved` even when the checkpoint cannot be taken or sent. `wf agent serve` SHALL print that the agent moved to that device and that its worktree stays.

#### Scenario: the person moves a running job to "cloud"

- **WHEN** a report is answered `{"status": "running", "moveTo": "cloud"}` after the agent wrote `work.txt`
- **THEN** the last upload has `why` `move` with `work.bundle` and `session.jsonl`, the report after it has status `moved`, and the worktree with `work.txt`, the checkpoint and its ref are still there

#### Scenario: the checkpoint cannot be uploaded

- **WHEN** the upload is answered 404
- **THEN** the job is still reported `moved`

### Requirement: The last checkpoint of a moved run is built from what the run left

The checkpoint taken for a move SHALL be put together after the agent has stopped, from `base.json`, `session.json`, `cmd.json` and the last manifest in the job's folder. It SHALL take a new snapshot of the working tree and copy the transcript again, and SHALL carry over `spent`, `outside` and `cwd` from the last manifest. It SHALL be written with the next `seq` even when nothing moved since the last one. When the job's folder is gone, none is taken.

#### Scenario: a file written after the last periodic checkpoint

- **WHEN** the last manifest has `spent` `{"costUsd": 0.75, "tokens": 9, "steps": 4}` and `outside` `["/etc/x"]`, and `late.txt` was written since
- **THEN** the new manifest has `seq` 2, `why` `move`, the same `spent` and `outside`, and its snapshot holds `late.txt`

### Requirement: A run the server already moved stops and keeps its work

When a report's answer has status `moved`, the runner SHALL stop the agent and SHALL NOT report on the job again or take a last checkpoint. The job's worktree, checkpoint and `session.json` SHALL stay.

#### Scenario: moved while this device was away

- **WHEN** a report is answered `{"status": "moved", "movedTo": "job2"}`
- **THEN** the runner prints that the agent moved to `job2`, sends no report with status `moved`, and leaves `work.txt` and `session.json` in place

### Requirement: A report's answer is read as cancelled, then moved, then asked to move

The runner SHALL read each answer to a report in this order: status `cancelled` stops the run as a cancel; else status `moved` stops it as already moved, taking `movedTo` as where it went; else a `moveTo` value stops it to be handed over to that device. Any other answer, and a report that fails, SHALL let the run go on, except a report refused because another runner claimed the job (`runner/agent-job-runner`).

#### Scenario: four answers

- **WHEN** reports are answered `{"status": "running"}`, `{"status": "cancelled"}`, `{"status": "moved", "movedTo": "job2"}` and `{"status": "running", "moveTo": "cloud"}`
- **THEN** the run goes on after the first, and stops as cancelled, as moved to `job2`, and to move to `cloud` after the others

### Requirement: A move that comes after the agent ended is not acted on

When the answer that asks to stop arrives on the tick at which the run has already ended (its `exit_code` is written), the runner SHALL NOT hand the run over: it SHALL report the run `done` or `error` as it ended, and a run reported `done` SHALL drop its checkpoint.

#### Scenario: the agent finishes as the person presses Move

- **WHEN** a report is answered with `moveTo` on the tick that finds `exit_code` written with a result
- **THEN** no checkpoint with `why` `move` is taken and the job is reported `done`

### Requirement: A run that finished or was cancelled drops its checkpoint

After a job is reported `done`, and when a job is cancelled, the runner SHALL delete `refs/wf/checkpoints/<job id>` from the repository, remove `checkpoint/`, `checkpoint.new/`, `checkpoint.old/`, `ckpt.index` and `checkpoint.upload.tar.gz` from the job's folder, and rename `session.json` to `ended-session.json`. A run that failed, moved or lost its claim to another runner SHALL keep its checkpoint.

#### Scenario: a finished run

- **WHEN** a run with a checkpoint is dropped
- **THEN** `checkpoint/` is gone and the repository no longer has the checkpoint ref

#### Scenario: the session of an ended run

- **WHEN** a job's folder with `session.json` is dropped
- **THEN** `session.json` is gone, the job no longer counts as interrupted, and its session is still there for a follow-up

### Requirement: Checkpoints older than 14 days are dropped when the runner starts

When `wf agent serve` starts, it SHALL drop, as for a finished run, every checkpoint under `~/.wf/agent-jobs/` whose `manifest.json` was last written more than 14 days ago.

#### Scenario: one old, one new

- **WHEN** one job's manifest is 30 days old and another's is new
- **THEN** one checkpoint is dropped and the new one stays

### Requirement: A follow-up run carries on the ended run's session

A `claude-code`, `workflow` or `research` job, or one run from a server profile, whose `continues` names an ended run SHALL take that run's session from `ended-session.json`, else `session.json`, in that run's folder, and SHALL resume it with `--resume` when the session's `cwd` is the folder the follow-up works in and its transcript is there. The job's own interrupted attempt SHALL be resumed in preference. Any other job SHALL ignore `continues`.

#### Scenario: a follow-up of a run that finished

- **WHEN** run `job1` ran session `s-first`, was reported done, and `job2` continues `job1`
- **THEN** `job2` starts Claude Code with `--resume s-first`

#### Scenario: a follow-up of a run that failed

- **WHEN** the earlier run failed, so its folder still has `session.json` with `id` `s-1` and no `ended-session.json`
- **THEN** the session a follow-up takes is `s-1`

### Requirement: A claude-code follow-up works in the earlier run's worktree

A `claude-code` follow-up SHALL work in the earlier run's worktree (`repo/` in that run's folder) and SHALL make none of its own. When that worktree was removed, wf SHALL make it again: on the branch named in that run's `worktree.json` when git can check it out there, else detached at the commit checked out in the repository the job runs from. When the follow-up ends, that worktree SHALL be removed or kept as at the end of any `claude-code` job.

#### Scenario: a follow-up of a run whose work is on a branch

- **WHEN** run `job1` committed on branch `feature`, ended and lost its worktree, and `job2` continues `job1`
- **THEN** `job2` runs in the same folder as `job1`, on `feature`, and its own folder has no `repo/`

### Requirement: A workflow follow-up keeps the earlier run's task

When a `workflow` job follows up a run and its own folder has no `task.json`, wf SHALL copy the earlier run's `task.json` into it, so the follow-up works on the same task and so on that task's branch and worktree.

#### Scenario: the earlier run filed a task

- **WHEN** the earlier run's folder holds `task.json` and the follow-up's folder does not
- **THEN** the follow-up's folder gets a copy before the task is started

### Requirement: A follow-up is told the person's request under the earlier conversation

A follow-up's prompt SHALL give the person's request (the job's context, else its instructions) inside `<request>` tags, and tell the agent to build on the earlier work in a new pull request stacked on the earlier one, or only to answer when asked a question. It SHALL open with "Your run above has ended." when the session was resumed. Otherwise it SHALL say the earlier conversation could not be restored and to read the working folder, its git log and the task.

#### Scenario: the session is resumed

- **WHEN** the follow-up's context is "Now add tests, in a new PR" and the session resumes
- **THEN** the prompt holds "Your run above has ended" and that request

#### Scenario: the session is gone

- **WHEN** the earlier run's folder holds no session
- **THEN** the follow-up starts without `--resume`, and its prompt says the conversation "could not be restored" and holds the request

### Requirement: A follow-up's log says which run it follows

For a follow-up, wf SHALL write `"followsUp": "<earlier run's id>"` in `cmd.json`, and the run's log SHALL say `↻ following up run <first 8 characters of that id>`, ending `: its session resumed, in the worktree it left` when the session was resumed and `, in the worktree it left (its session could not be restored)` when it was not.

#### Scenario: the session was resumed

- **WHEN** a follow-up of run `job1` resumes that run's session
- **THEN** its log holds "following up run job1: its session resumed"

### Requirement: A follow-up of a run that is not on this device fails saying so

A follow-up SHALL fail before the agent starts when `continues` is not a plain folder name (`not a run id: …`), or when no folder for that run exists under `~/.wf/agent-jobs/` ("the run this follows up didn't run on this device, or its files are gone: follow it up on the device it ran on").

#### Scenario: a path in place of an id

- **WHEN** `continues` is `../job1`
- **THEN** the job fails with "not a run id"

#### Scenario: a run from another device

- **WHEN** `continues` is `elsewhere` and no such folder exists
- **THEN** the job fails saying to follow it up on the device it ran on

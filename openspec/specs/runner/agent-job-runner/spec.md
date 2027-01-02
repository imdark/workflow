# agent-job-runner Specification

## Purpose
`wf agent serve` makes a registered machine a runner for agent jobs queued in NotesGraph. It asks the server for work, so nothing has to connect inward. Each job runs in its own folder and tmux session, its transcript is sent up as it goes, and the runner reports how it ended. This spec covers claiming, running several jobs at once, the kinds of job, how Claude Code is started, the transcript, reporting, cancelling, and the commands for watching a job.

## Requirements

### Requirement: The runner checks tmux, the workspace and the device before it starts

`wf agent serve` SHALL exit with code 1, before it connects or claims, when tmux is not installed, and SHALL print how to install it. It SHALL also exit 1 when `deploy.notesgraph.workspace` is not set, when `--device` names no registered target, when no registered agent target of kind `machine` is this machine, or when several are (it then says "Name one with --device").

#### Scenario: tmux is missing

- **WHEN** `wf agent serve` runs on a Mac that has Homebrew and no tmux
- **THEN** it exits 1, prints "tmux is not installed on this machine" and "brew install tmux", and has not looked up the device or claimed anything

#### Scenario: this machine is not an agent target

- **WHEN** no registered agent target is this machine and `--device` is not given
- **THEN** it prints "This machine is not registered as an agent target." with the `wf deploy add <user>@<host> --agent` command, and exits 1

#### Scenario: no workspace or an unknown device

- **WHEN** `deploy.notesgraph.workspace` is not set, or `--device rig-9` is given and no target `rig-9` is registered
- **THEN** it prints "No NotesGraph workspace configured." in the first case and "No target 'rig-9' registered" in the second, and exits 1

### Requirement: Jobs are claimed by polling the registry

The runner SHALL claim work with `POST /api/registry/workspaces/<workspace>/devices/<device>/jobs/claim`, sending `runnerId` (`<hostname>-<start time>`), `leaseSeconds: 300` and the `kinds` it takes, with the NotesGraph token as a Bearer header. When the answer holds no job it SHALL wait `--interval` seconds (default 5) and ask again. With `--once` it SHALL run at most one job, print "Ran N job(s)" and exit.

#### Scenario: the claim request

- **WHEN** the runner `runner-1` claims for device `laptop` in workspace `ws-1`
- **THEN** it posts to `/api/registry/workspaces/ws-1/devices/laptop/jobs/claim` with `runnerId` `runner-1`

#### Scenario: an idle device

- **WHEN** `--once` is given and no job is queued
- **THEN** the runner reports nothing and returns having run 0 jobs

### Requirement: Automation jobs are asked for only where they can run

The claim's `kinds` SHALL be `["agent", "automation"]` when this machine has `node` to run automations, and `["agent"]` otherwise. When the server answers 403 to a claim that asks for automations, the runner SHALL print "<workspace>: this token may not run automations; taking agent jobs only", claim again for `["agent"]`, and ask only for agent jobs from then on.

#### Scenario: a token that may not run automations

- **WHEN** a claim for `["agent", "automation"]` is answered 403, and the runner claims twice
- **THEN** the kinds it sent are `["agent", "automation"]`, `["agent"]`, `["agent"]`

#### Scenario: no node on the machine

- **WHEN** `node` is not on PATH
- **THEN** only agent jobs are asked for

### Requirement: A failed claim does not stop the runner

When a claim fails (the server cannot be reached, answers an error status or a cut reply, or there is no token), the runner SHALL print "claim failed: <reason>" and claim again after four times the interval, at most 60 seconds. Each request SHALL give up after 30 seconds. With no token the reason SHALL be "No NotesGraph token. Run 'wf deploy notes-login <token>' first."; when the server answers a web page, it SHALL say the agent jobs API is not deployed on this server.

#### Scenario: the server cannot be reached

- **WHEN** the claim fails with "inventory unreachable" and `--once` is given
- **THEN** the runner returns 0 jobs and does not raise

#### Scenario: no token

- **WHEN** a claim is made with no NotesGraph token stored
- **THEN** it fails with a message naming `wf deploy notes-login`

### Requirement: Several jobs run at once, up to a limit

The runner SHALL run up to `--max-jobs` jobs at once (default 4, least 1), each on its own thread with its own job folder and tmux session. When a claim's answer carries `maxJobs` as a whole number of 1 or more (the device's "jobs at once" in the app), that number SHALL replace `--max-jobs`. With every slot taken it SHALL claim nothing, and a freed slot SHALL be filled without waiting for the next poll.

#### Scenario: two queued jobs

- **WHEN** jobs `j1` and `j2` are queued together
- **THEN** both are running at the same time, and both are reported done

#### Scenario: max-jobs of 2 and three jobs

- **WHEN** three jobs are queued and `--max-jobs` is 2
- **THEN** at most 2 run at once and all 3 are reported done

#### Scenario: the app's setting wins

- **WHEN** the app has the device at 1 job at once and `--max-jobs` is 4, or the app says 3 and `--max-jobs` is 1
- **THEN** at most 1 job runs at once in the first case and 3 in the second

### Requirement: A full runner notices a raised limit without claiming

While every slot is taken, the runner SHALL read `GET /api/registry/workspaces/<workspace>/devices/<device>` once per interval and take `device.maxJobs` as the new limit. A failure to read it SHALL print "reading jobs at once failed: <reason>" and change nothing.

#### Scenario: the limit is raised while the runner is full

- **WHEN** the app's limit is 1, job `j1` is running, and the limit is raised to 2 while `j2` waits
- **THEN** `j2` starts while `j1` is still running

### Requirement: A job already running here is not started twice

When a claim returns a job that this runner is still running (its lease lapsed and the server handed it back), the runner SHALL leave the running copy alone, start no second copy, and print "<first 8 characters of the id> was claimed again while running here; left running".

#### Scenario: a running job is claimed again

- **WHEN** the queue returns `j1`, then `j1` again while it runs, then `j2`
- **THEN** `j1` is started once and `j2` once

### Requirement: Every report carries the claim the runner holds

When a claim's answer gives the job a `claimSeq`, the runner SHALL send it as `claim` with every report on that job, of kind `automation` too, whatever its status. When the same runner is given the job again while it runs, the running copy SHALL report with the new `claimSeq`. An answer without `claimSeq`, from an older server, SHALL leave `claim` out.

#### Scenario: a claimed job

- **WHEN** a claim is answered with `claimSeq` 7 and the run writes text twice and finishes
- **THEN** the two `running` reports and the `done` report each carry `claim` 7

#### Scenario: the job is given to its own runner again

- **WHEN** the lease lapses during the run and this runner's next claim returns the job with `claimSeq` 2
- **THEN** the run goes on, and its later reports carry `claim` 2

### Requirement: A run whose claim is lost stops and reports nothing more

When a report that carried a claim is answered 409, the runner SHALL read the job. If `claimedBy` is this runner, it SHALL send the report again with the job's current `claimSeq`. If it is another runner, it SHALL stop the run as a cancel does, send no further report, `error` included, keep the job's worktree and checkpoint, and print "<agent> was claimed by another runner; stopped here, its files stay". If the job cannot be read, the report SHALL count as failed.

#### Scenario: another runner claimed the job

- **WHEN** another runner claims the job during the run and the next report is answered 409
- **THEN** the agent is stopped, no further report is sent, and the job's worktree and checkpoint are still there

#### Scenario: the last report is refused

- **WHEN** the run finished and its `done` report is answered 409 because another runner has the job
- **THEN** no `error` report follows and the job does not count as run

#### Scenario: a report overtakes the answer to this runner's own claim

- **WHEN** a report with `claim` 1 is answered 409 and the job is read as claimed by this runner with `claimSeq` 2
- **THEN** the report is sent again with `claim` 2 and the run goes on

### Requirement: A runner that starts a job ends the attempt still running here

Before it clears a job folder's files, a runner SHALL note itself in the folder's `runner.json`, which also gets the id of the job's process once launched. If the process noted there before is still that job's, the runner SHALL end it with SIGTERM and wait for it to exit, and with SIGKILL once it has written `exit_code` or 60 seconds have passed.

#### Scenario: a second runner takes a job that is still running

- **WHEN** runner A is running a job, its lease lapses, and runner B on the same machine claims the job
- **THEN** A's agent is gone before B's starts, and B's run finishes and is reported `done`, with tmux and without it

#### Scenario: the noted process id was given to another program

- **WHEN** the process id in `runner.json` now belongs to another program
- **THEN** that program is not ended

### Requirement: A runner leaves a job folder that was taken over alone

A runner whose job folder another runner has taken over SHALL end its run as one whose claim is lost, also when it was told to cancel or move it. It SHALL launch nothing, stop no session or process of the other run, and leave the folder's files, the worktree, the checkpoint and the repository's AI session mark as they are.

#### Scenario: the first runner notices while the second prepares

- **WHEN** B has written `mcp.json` and not yet launched the job when A learns that its claim is lost
- **THEN** `mcp.json` is still there and B's run finishes

#### Scenario: a late cancel

- **WHEN** A reads an answer that says the job is cancelled, moved or to be moved after B has started it
- **THEN** B's run goes on, and its token file and checkpoint stay

#### Scenario: the first runner's setup outlasts its lease

- **WHEN** B starts the job while A is still preparing it
- **THEN** A launches nothing

### Requirement: A finished run's report is tried again

When the `done` report of a finished run, of kind `automation` too, gets no answer or a server error (5xx), the runner SHALL send it again after 2, 5, 15 and 30 seconds. So SHALL it when the report is refused for its claim and the job cannot be read. If the last try fails too, or the server refuses the report with another error, the runner SHALL report the job as `error` with the reason.

#### Scenario: one failed read

- **WHEN** the `done` report is answered 409, reading the job fails once, and the job is still this runner's
- **THEN** the job is reported `done` at the second try, and never `error`

#### Scenario: the server stays away

- **WHEN** every try fails
- **THEN** `done` was sent 5 times, and then one `error` report

### Requirement: Each job has its own folder

A job SHALL keep its files in `~/.wf/agent-jobs/<job id>/`: `cmd.json` (what to run, readable by the owner only), `log.txt` (the transcript), `result.json`, and `exit_code`, written last and by rename, whose presence means the run is over. A new attempt at the same job SHALL first delete `log.txt`, `result.json`, `exit_code`, `stopped` and every `waiting-*` file. `mcp.json`, which holds the NotesGraph token, SHALL be mode 0600 and SHALL be deleted when the run ends.

#### Scenario: the token file is removed after the run

- **WHEN** a workflow job with id `job-1234abcd` finishes
- **THEN** `job-1234abcd/mcp.json` no longer exists

#### Scenario: the token file is private

- **WHEN** Claude Code's command line is built for a job
- **THEN** `mcp.json` in the job folder has mode 0600

### Requirement: A job runs in a tmux session a person can attach to

Each job's process SHALL run in a detached tmux session named `wf-job-<first 8 characters of the job id>`, 200 columns by 50 rows, started in the runner's folder. A session of that name left by an earlier attempt SHALL be killed first. When tmux cannot start the session the job SHALL fail with "could not start tmux: <reason>". After the run ends the session SHALL stay open 10 minutes, saying so, unless the run was stopped.

#### Scenario: the session exists while the job runs

- **WHEN** job `tmuxtest-0001` runs with tmux
- **THEN** `tmux has-session -t wf-job-tmuxtest` succeeds during the run, and the outcome names that session

### Requirement: The job's model decides how it runs

The runner SHALL run a job by its `model`: `claude-code`, `workflow` and `research` as Claude Code with NotesGraph's tools; `command` as a shell command; any other named model whose server profile has a `systemPrompt` as Claude Code in the job folder; and anything else through the plain provider. A Claude Code job with no NotesGraph connection SHALL fail with "a <model> job needs a NotesGraph connection".

#### Scenario: a model the runner does not know

- **WHEN** a job's model is `video-editor` and its profile has a system prompt
- **THEN** it runs as Claude Code on that profile; with no profile it does not, and a `command` job with that profile stays a command job

#### Scenario: no connection

- **WHEN** a `claude-code` or `workflow` job is run with no NotesGraph connection
- **THEN** it fails with "job needs a NotesGraph connection"

### Requirement: Any other job runs through the configured provider

A job that is none of those SHALL run `claude --print --verbose --output-format stream-json <prompt>`, `opencode run <prompt>` or `flow --print <prompt>`, chosen by `ai.provider` in the wf config (`claude` when unset; an unknown value counts as `claude`), in the folder the runner was started in. It SHALL get no NotesGraph tools, no worktree and no task.

#### Scenario: a plain provider job

- **WHEN** a job has no model and `ai.provider` is `claude`
- **THEN** the command holds `stream-json` and ends with a prompt that carries the job's instructions and context

### Requirement: The note item leads the prompt

When a job has both a context (the note item it was started on) and instructions (the agent's standing ones), the prompt SHALL begin "THE TASK - the note item this run was started on:" with the context, then "HOW TO WORK ON IT - standing instructions from the agent "<agent name>"", saying they are "not a separate feature or change to make", then the instructions. With only one of the two, the prompt SHALL be that one alone.

#### Scenario: an item and standing instructions

- **WHEN** the context is "the app scrolls up when I tap an empty line" and the agent "Board" has loop instructions
- **THEN** the prompt starts with "THE TASK", the item comes before the instructions, and it names the agent "Board"

#### Scenario: instructions only

- **WHEN** the context is blank
- **THEN** the prompt is the instructions and nothing else

### Requirement: A claude-code job works in its own worktree

Inside a git repository a `claude-code` job SHALL run in a worktree at `<job folder>/repo`, detached at the checkout's `HEAD`, in the same subfolder the runner was in; outside one it SHALL run in the job folder. It SHALL NOT create a task. A worktree left by an earlier attempt SHALL be reused. When git cannot make it the job SHALL fail with "could not make a worktree: <reason>".

#### Scenario: the agent branches and commits

- **WHEN** a job in a repository on `main` creates the branch `agent-work` and commits
- **THEN** it ran in `<job id>/repo`, the runner's checkout is still on `main`, and `agent-work` is a branch of the same repository

#### Scenario: outside a repository

- **WHEN** the runner's folder is not in a git repository
- **THEN** the job runs in its job folder

### Requirement: A claude-code job's worktree is removed only when nothing is lost

When a `claude-code` run ends and is not moved or suspended, the runner SHALL remove its worktree unless another run that has not ended uses it, or it has uncommitted changes or commits on a detached `HEAD` that no branch holds. When it removes a worktree that was on a branch, it SHALL save that branch in `worktree.json` in the job folder, and a later worktree for the same folder SHALL be made on that branch when it is free.

#### Scenario: everything is on a branch

- **WHEN** the run committed its work on the branch `agent-work`
- **THEN** `<job id>/repo` is gone after the run

#### Scenario: uncommitted work

- **WHEN** the run left `half-done.txt` uncommitted
- **THEN** the worktree and the file stay, and the file is not in the runner's checkout

#### Scenario: a follow-up works in it

- **WHEN** a run is dropped while its follow-up works in its worktree, or a follow-up ends while the run it follows is suspended there
- **THEN** the worktree stays, and is removed when the last of them ends

### Requirement: A workflow job is started as a wf task

A `workflow` job SHALL become a task in the project's task backend, titled with the first line of the job's title (else of its instructions) cut to 72 characters, moved to In Progress, with its key kept in `task.json` so a job claimed again keeps its task. In a configured repository its branch SHALL go in a worktree beside the repository, never the runner's checkout; elsewhere the job SHALL run in its job folder. The machine's current task SHALL NOT change.

#### Scenario: a job becomes a task on its own branch

- **WHEN** a workflow job titled "Find a show" starts in a configured repository on `main`
- **THEN** one task is created and moved to In Progress, its branch is checked out in a folder beside the repository, and the repository is still on `main`

#### Scenario: the job is claimed again

- **WHEN** the same job is started a second time
- **THEN** no second task is created and it gets the same task and worktree

#### Scenario: no configured repository

- **WHEN** no repository is configured
- **THEN** the job runs in its job folder and its task is still moved to In Progress

### Requirement: A workflow job gets what a wf ai session gets

A `workflow` job SHALL be given the prompt `wf ai` builds for the task (the job's own prompt when that fails), the task's skills as a plugin, the code map at session start, the project's Claude environment, and the `wf-tools` MCP server when it can load, with its read-only tools allowed without asking. While it runs in a task worktree, that worktree SHALL be recorded as having an AI session at work, as `wf ai` records one. When it ends, its transcript SHALL be saved in the task's memory.

#### Scenario: wf-tools loads

- **WHEN** a workflow job starts and the wf-tools server can load
- **THEN** the prompt is built for a session with wf-tools, and `mcp__wf-tools__search_task_facts` and `mcp__wf-tools__search_past_conversations` are among the allowed tools

#### Scenario: wf-tools cannot load

- **WHEN** the wf-tools server cannot load on this runner
- **THEN** the job gets no wf-tools server and its prompt is built without it

#### Scenario: the run is filed

- **WHEN** a workflow job finishes
- **THEN** its transcript is saved in the task's memory once

### Requirement: A workflow job's task worktree is pruned when the run ends

When a `workflow` run that worked in a task worktree ends and is not moved to another device or suspended, the runner SHALL try to remove that worktree under the rules of `branches/worktree-prune`. The branch SHALL stay, and a failure to prune SHALL NOT fail the job.

#### Scenario: a run whose pull request is up

- **WHEN** a workflow run ends with its branch pushed and a pull request open
- **THEN** its task worktree is removed and the branch remains

### Requirement: An item that starts with a task key is that task

When a `workflow` job's title starts with a task key (capital letters and digits, a dash, a number) and the job's backend answers that key with a task of the same key, the job SHALL work under that task and SHALL NOT create another. A key the backend does not have, a key answered with a different task, or a key that is not at the start SHALL get a new task.

#### Scenario: a filed item

- **WHEN** the title is "NG-7 Fix the board #repo:notes" and the backend has NG-7
- **THEN** no task is created, NG-7 is moved to In Progress, `task.json` holds `{"key": "NG-7"}`, and the branch name starts with `ng-7-`

#### Scenario: a key that is not this backend's

- **WHEN** the title is "NG-99 Fix the board", "OPS-7 Fix the board" or "Fix NG-7 on the board"
- **THEN** a new task is created with that title

### Requirement: A blocked item or task is refused

A `workflow` job SHALL fail, before any task is created or moved, when the first line of its title begins with `BLOCKED` (after any bullet or checkbox) or when its task's status is Blocked. The error SHALL read "<title or key> is BLOCKED; read its note, then move it out of BLOCKED to start it again".

#### Scenario: a blocked item

- **WHEN** the job's title is "BLOCKED **Allow gh pr list**"
- **THEN** it fails with "is BLOCKED", and no task is created or moved

#### Scenario: a blocked task

- **WHEN** the job's saved task PERSONAL-9 has the status Blocked
- **THEN** it fails with "PERSONAL-9 is BLOCKED" and the task is not moved

### Requirement: A job runs in the repository its item names

A `claude-code` or `workflow` job whose item names a repository (`#repo:<name>`) or a NotesGraph project that a configured repository matches SHALL run in that repository, not the one the runner was started in. When the item names a repository this machine has not configured, the job SHALL fail before a task is made, with "this task needs the <name> repo (#repo:<name>), which isn't configured here". Other jobs SHALL NOT be refused for it.

#### Scenario: an item from another project

- **WHEN** the runner is started elsewhere and the item's context has "Project: notes (projectId: p-1)", which matches the configured `notes` repository
- **THEN** the task's worktree is made beside the `notes` repository

#### Scenario: a repository this machine lacks

- **WHEN** the item is "Capture cold start #repo:notes-graph" and no configured repository is notes-graph
- **THEN** the workflow job fails, and no task is created or moved

### Requirement: A research job has the device's OmniSeek attached

A `research` job SHALL get no worktree and SHALL have the device's OmniSeek attached as the HTTP MCP server `omniseek`, at `<url>/mcp` with OmniSeek's token as a Bearer header. The URL SHALL be `agent.omniseek.url` in the wf config, else local port 8765. With no profile, `mcp__omniseek` SHALL be allowed without asking.

#### Scenario: OmniSeek is up

- **WHEN** a research job starts and OmniSeek answers at the configured URL with the token `seek-token`
- **THEN** `mcp.json` has an `omniseek` server at `<url>/mcp` with `Authorization: Bearer seek-token`, beside `notesgraph` and `run`, and `mcp__omniseek` is allowed

### Requirement: A research job needs OmniSeek running on the device

Before it starts a `research` job, the runner SHALL read the token in `~/.omniseek/credentials/omniseek_http.json` and call `<url>/healthz`, waiting at most 5 seconds. With no token the job SHALL fail with "OmniSeek isn't set up on this device"; when the call fails, with "OmniSeek isn't running on this device". Both messages SHALL say how to start it.

#### Scenario: no token file

- **WHEN** OmniSeek's token file does not exist
- **THEN** the job fails with "isn't set up"

#### Scenario: OmniSeek is stopped

- **WHEN** nothing answers at the configured URL, or the answer is cut
- **THEN** the job fails with "isn't running"

### Requirement: A research job's built-in prompt adds a research method

Without a profile, a `research` job's appended system prompt SHALL be the built-in one followed by a research section. The section SHALL name OmniSeek's tools (`mcp__omniseek__*`), set three passes (sweep, zoom, structure), ask for a source URL behind every claim, and tell the agent to write the findings into the note it was started from or a new note linked from it. With a profile, the profile's system prompt SHALL stand in for both.

#### Scenario: no profile

- **WHEN** a research job with no profile is started with the prompt "Survey X"
- **THEN** the appended system prompt starts with the built-in prompt and holds the research section, and the command ends with "Survey X"

#### Scenario: the server's profile

- **WHEN** the profile's system prompt is "notes part" and "research part" on two lines
- **THEN** the appended system prompt is exactly that, with no research section added

### Requirement: Command jobs run only with the device owner's opt-in

A `command` job SHALL run its instructions with `sh -c` and report the output as its result, only when `agent.allow_commands: true` is set in the wf config. Without it the job SHALL fail with a message naming `agent.allow_commands`. Empty instructions SHALL fail with "The monitor sent no command to run." A command still running after 60 seconds SHALL be stopped and fail with "the run exceeded 60s". A command that exits non-zero SHALL fail with the last lines of its output.

#### Scenario: an allowed command

- **WHEN** `agent.allow_commands` is true and the instructions are `echo rows: 42`
- **THEN** the result holds "rows: 42"

#### Scenario: a failing command

- **WHEN** the command prints "no such table" to stderr and exits 3
- **THEN** the job fails with an error holding "no such table"

#### Scenario: no opt-in

- **WHEN** the wf config does not set `agent.allow_commands`
- **THEN** the job fails with an error naming `allow_commands`

### Requirement: Claude Code is started without a terminal and with no turn limit

A Claude Code job SHALL run `claude --print --verbose --output-format stream-json` with `--mcp-config <job folder>/mcp.json --strict-mcp-config`, `--permission-prompt-tool mcp__run__approve`, `--setting-sources user`, `--settings` holding the run's hooks, and the prompt last (over stdin for a job with `suspendAfterMs`). It SHALL NOT pass `--max-turns`. When the job has `maxCostUsd` it SHALL pass `--max-budget-usd` with what is left of it.

#### Scenario: the command line

- **WHEN** the command is built for a claude-code job with the prompt "go"
- **THEN** it starts with `claude`, holds `--print`, names `mcp__run__approve` as the permission prompt tool, and ends with "go"

#### Scenario: a step limit of 8

- **WHEN** the job has `maxSteps` 8
- **THEN** no argument starts with `--max-turns`

#### Scenario: a cost cap

- **WHEN** the job has `maxCostUsd` 2.5
- **THEN** `--max-budget-usd 2.5` is passed, and a job with no cap has no such argument

### Requirement: Claude Code gets NotesGraph, the run server and the run's identity

`mcp.json` SHALL define `notesgraph` (HTTP, `<url>/api/workspaces/<workspace>/mcp`, the token as Bearer, and the header `x-notesgraph-run: <job id>`) and `run` (the stdio server of `runner/agent-run-interaction`, with a timeout of 2,147,483,647 ms), plus `automation` when the profile brings tools. The agent's environment SHALL hold `MCP_TOOL_TIMEOUT` (the profile's `toolTimeoutMs`, else 24 hours in ms), `NOTESGRAPH_RUN`, `NOTESGRAPH_RUN_URL` and, when the job has a title, `NOTESGRAPH_RUN_TITLE`.

#### Scenario: the MCP config

- **WHEN** the command is built for job `job-1234abcd` in workspace `ws-1`
- **THEN** `notesgraph` points at `/api/workspaces/ws-1/mcp` with the token and `x-notesgraph-run: job-1234abcd`, `run` has `NG_JOB` `job-1234abcd` and timeout 2147483647, and `notesgraph` has no timeout

#### Scenario: the run's identity

- **WHEN** the job is titled "Find a show"
- **THEN** the environment has `NOTESGRAPH_RUN` `job-1234abcd`, `NOTESGRAPH_RUN_TITLE` "Find a show" and `NOTESGRAPH_RUN_URL` ending `/workspace/ws-1/agents?job=job-1234abcd`

### Requirement: Only a short list of tools runs without asking

Without a profile the allowed tools SHALL be `mcp__notesgraph`, `mcp__run__ask_user`, `mcp__run__set_title`, `WebSearch`, `WebFetch`, `Read`, `Glob` and `Grep`. Whatever the profile says, the runner SHALL add `Bash(gh pr view:*)`, `list`, `checks` and `diff`, `Bash(jq:*)`, `tail`, `head` and `wc`, reading Claude's transcripts folder, and editing `<job folder>/scratch`, which it creates. Every other tool call SHALL go to the permission prompt. A SessionStart hook SHALL tell the agent this.

#### Scenario: the shell stays behind the prompt

- **WHEN** the command is built for a claude-code job with no profile
- **THEN** the only `Bash` entries allowed are the four `gh pr` lookups and `jq`, `tail`, `head`, `wc`

#### Scenario: a profile that allows one tool

- **WHEN** the profile's `allowedTools` is `["mcp__notesgraph"]`
- **THEN** the `jq`, `tail`, `head`, `wc`, transcripts and scratch entries are still allowed, nothing with `python` is, `scratch` exists, and `SessionStart.json` in the job folder mentions `scratch` and `jq`

### Requirement: A server profile replaces the built-in agent

When the job carries a profile, its `systemPrompt` SHALL replace the built-in system prompt, its `allowedTools` the built-in list, and its `toolTimeoutMs` the tool timeout. Each of its `skills` SHALL be fetched from its URL (20 seconds, at most 512 KiB), stripped of tool grants, and loaded as the plugin `notesgraph-skills` from `<job folder>/skills-plugin`; a skill that cannot be fetched SHALL be left out. A profile's automation tools SHALL be allowed as `mcp__automation`.

#### Scenario: the server's prompt and tools

- **WHEN** the profile has the system prompt "Be the agent the server says.", three allowed tools and `toolTimeoutMs` 1234
- **THEN** that is the appended system prompt (the "Available here" block is added to it after setup), the allowed tools are those three plus the always-added ones, and `MCP_TOOL_TIMEOUT` is "1234"

#### Scenario: one skill is gone

- **WHEN** the profile names the skills `investigate` (reachable) and `gone` (404)
- **THEN** `skills-plugin/skills/investigate/SKILL.md` is written, `gone` is not, and the plugin's name is `notesgraph-skills`

### Requirement: The server's model choice reaches Claude Code

When the profile's `routing` has a non-empty `model` and an `effort` of `low`, `medium`, `high`, `xhigh` or `max`, the runner SHALL pass `--model` and `--effort`, and `--fallback-model` when `fallbackModel` is given, and the transcript SHALL say "Model: <model>, effort <effort> (<reasons>)." Otherwise it SHALL pass none of the three and Claude Code's defaults stand.

#### Scenario: a full route

- **WHEN** routing is model `opus`, effort `high`, fallback `sonnet`, reasons "touches code" and "long note"
- **THEN** `--model opus --effort high --fallback-model sonnet` are passed and the line reads "  Model: opus, effort high (touches code; long note)."

#### Scenario: a route that cannot be used

- **WHEN** routing is missing, is a string, has no effort, has effort `extreme`, or has an empty model
- **THEN** none of `--model`, `--effort` and `--fallback-model` is passed

### Requirement: The built-in system prompt makes the agent ask and remember

Without a profile, the text appended to Claude Code's system prompt SHALL tell the agent that it runs inside NotesGraph, to name its run with `mcp__run__set_title`, to look a fact up in NotesGraph before asking, to ask with `mcp__run__ask_user` and not guess, to save each answer under a note titled "Agent memory" with a date, to run `wf lint --fix` before each commit, and to stage files by name, never `git add -A` or `git add .`.

#### Scenario: the prompt's contents

- **WHEN** a claude-code or workflow job with no profile is started
- **THEN** the appended system prompt names `mcp__run__ask_user`, "Agent memory", `keyword_search` and `wf lint --fix`

### Requirement: The system prompt ends with what is available to the run

Each time a Claude Code job starts or goes on, its process SHALL, once setup is done, end the appended system prompt with a block headed "## Available here". It lists the device, commands, MCP servers, the profile's own commands, workspace automations and secrets, and leaves out a line with nothing to say. What is missing SHALL also be named on one "Missing here:" line of the transcript, except when a run goes on after a suspension.

#### Scenario: where each line comes from

- **WHEN** the block is built
- **THEN** the device, the skills' commands and the secrets come from the profile's `surroundings`, the other commands from its automation's `requires`, the servers from `mcp.json`, and the workspace automations from NotesGraph's own tool list

#### Scenario: a tool and a secret are missing

- **WHEN** a skill "pdf" declares the command `no-such-tool` and the secret `PDF_KEY`, and this machine has neither
- **THEN** the block has "no-such-tool MISSING (skill pdf)" and "PDF_KEY NOT SET (pdf)", and the transcript has "Missing here: no-such-tool, PDF_KEY (not set)"

#### Scenario: setup installs the tool

- **WHEN** a setup step installs a command the profile requires
- **THEN** the block has it as present

### Requirement: Commands are looked up, and a skill's is never run

The job's process SHALL look for each command with `command -v`, with only `PATH`, `HOME`, `LANG` and `TMPDIR` in its environment, and give it as present or MISSING. Only a command the profile requires in a minimum version SHALL be run, for its `--version`; it is TOO OLD when that is lower or cannot be read. A name that is not a plain command name SHALL never reach the shell.

#### Scenario: the lookup itself fails

- **WHEN** the lookup fails or takes over 10 seconds
- **THEN** each command is given as "could not be checked", not MISSING

#### Scenario: a name that holds shell code

- **WHEN** a skill declares the command `x; touch ran`
- **THEN** nothing is run and the block does not name it

### Requirement: The block never holds a secret's value

The job's process SHALL give each secret the skills declare as set or NOT SET in the environment the agent starts with, and say when one that is not set is saved in the workspace, since agent runs are not given workspace secrets. It SHALL NOT put a value in the block or the transcript.

#### Scenario: a secret that is set

- **WHEN** a skill "pdf" declares `PDF_KEY` and the agent's environment has it
- **THEN** the block has "PDF_KEY set (pdf)" and not its value

### Requirement: A run starts even when what is available cannot be read

A profile without `surroundings`, one that cannot be read, or a NotesGraph tool list that fails or takes over 10 seconds SHALL NOT stop the run.

#### Scenario: NotesGraph's tool list cannot be read

- **WHEN** the workspace's MCP endpoint answers `tools/list` with an error
- **THEN** the run starts, and the block has "notesgraph (its tool list could not be read)"

### Requirement: Every subagent is given a brief at its start

The run's settings SHALL hold a `SubagentStart` hook that hands each subagent, from `SubagentStart.json` in the job folder: that its brief is the whole bar, not to ask the user, to back each finding with a command or a file and line, to leave writing outside the checkout to the agent that started it, to commit as it goes without pushing, to run `wf lint --fix` before each commit, and to stage files by name.

#### Scenario: a run with no rules note

- **WHEN** a subagent starts in a run that has no "Agent rules"
- **THEN** its context starts "The agent that started you wrote your brief", holds "Don't ask the user" and "commit as you go", and does not mention "Agent rules"

### Requirement: The run's settings carry its hooks

The `--settings` value SHALL hold hooks for `PostToolUse` and `PostToolUseFailure` (30 seconds) and `Stop` (60 seconds) for steering and the run's loops, `PreToolUse` (a fetch guard on `WebFetch`, the push guard on `Bash`, a path guard for a plan step, and the approval gate of `safety/approval-gates` for a profile with `gates`), `SubagentStart` and `SessionStart`, and deny rules for files that hold secrets. It SHALL NOT hold the NotesGraph token: hooks read the connection from `mcp.json`.

#### Scenario: the hooks of a run

- **WHEN** the command is built for a claude-code job
- **THEN** the settings' hooks are exactly `PostToolUse`, `PostToolUseFailure`, `Stop`, `PreToolUse`, `SubagentStart` and `SessionStart`, the `PostToolUse` command names `workflow.deploy.steer_hook` and `mcp.json`, and the settings do not contain "Bearer"

### Requirement: The runner says which job it took and where to watch it

When it claims an agent job, `wf agent serve` SHALL print the agent's name with the first 8 characters of the job id, and under it "watch it: tmux attach -t wf-job-<those 8 characters>".

#### Scenario: a claimed job

- **WHEN** the runner claims job `abcd1234ef` of the agent "shows"
- **THEN** it prints "▶ shows abcd1234" and "watch it: tmux attach -t wf-job-abcd1234"

### Requirement: The transcript opens by saying what runs

Before the agent starts, the job's process SHALL write "$ <program> … (<model or provider>, job <job id>)" to the transcript. For a Claude Code job it SHALL add "Claude can read and write your notes, and will ask you in NotesGraph when it needs something.", and for a `research` job also "Researching with OmniSeek: cross-lingual search, papers, PDFs and media."

#### Scenario: a research job

- **WHEN** a `research` job `job-1234abcd` starts
- **THEN** the transcript begins "$ claude … (research, job job-1234abcd)", then the line about notes, then the line about OmniSeek

### Requirement: The transcript narrates the run line by line

The job's process SHALL write a readable transcript to `log.txt` and the terminal: "▶ started · model <model> · <folder>", the agent's text, each tool call as "→ <tool>  <input, at most 160 characters>", each result as "  ← <at most 400 characters>" ("  ✗" for an error), a question as "? asking you: <question>  (answer in NotesGraph)", and last "✓ finished in N turns · $<cost>" or "✗ failed after N turns · $<cost>: <error>".

#### Scenario: a short run

- **WHEN** the provider reads `README.md`, gets "# Project", answers "It is a notes app." in 2 turns for $0.0123
- **THEN** the transcript has "▶ started · model fake-1", `→ Read  {"file_path": "README.md"}`, "← # Project" and "✓ finished in 2 turns · $0.0123"

### Requirement: Subagents and plain output are set apart in the transcript

A subagent's lines SHALL be indented under "↳", and its turns SHALL NOT count as the run's. When the main run starts again after background work the transcript SHALL say "▶ continuing", not "▶ started" a second time. A line of output that is not one of Claude's JSON events SHALL be written as it is.

#### Scenario: a subagent's tool call

- **WHEN** the run starts a subagent that calls `Grep` with pattern `x`, and the main run then starts again
- **THEN** the subagent's line is `    ↳ → Grep  {"pattern": "x"}`, "▶ started" appears once, and "▶ continuing" appears

### Requirement: The run's outcome is its last result

The job's process SHALL write `result.json` with `result`, `steps`, `error`, `costUsd`, `tokens` and, when there are any, `changes`. The outcome SHALL be Claude's last `result` event; subagents' turns do not count. A run stopped at its cost cap SHALL fail with "stopped at its cost cap ($<spent> spent)". `tokens` SHALL be the sum of input, output, cache-read and cache-creation tokens over every model. A provider with no JSON result that exits 0 SHALL have its output as the result.

#### Scenario: an early result, then a failure

- **WHEN** Claude emits a successful result "early" after 16 turns, carries on, and ends with `error_max_turns` after 25 turns and $4.00
- **THEN** the run has no result, its error is "error_max_turns", its steps are 25, and the last line is "✗ failed after 25 turns · $4.0000: error_max_turns"

#### Scenario: the cost cap

- **WHEN** the last result is `error_max_budget_usd` at $2.013 with 10 input, 5 output, 100 cache-read and 1 cache-creation tokens
- **THEN** the error is "stopped at its cost cap ($2.01 spent)" and `tokens` is 116

### Requirement: A run that cannot start or crashes still reports why

When the provider's program is not found, the run SHALL fail with "'<program>' is not on PATH on this device". When the provider exits non-zero without a JSON error, the error SHALL be the last 20 lines of its output (at most 500 characters), else "<program> exited <code>". When the job's process itself crashes it SHALL still write `result.json` with "the job's process failed: <reason>" and `exit_code` 1. A run with no `result.json` SHALL fail with "the run ended without writing a result".

#### Scenario: the program is missing

- **WHEN** the job's command is `no-such-provider-xyz`
- **THEN** the run fails with an error holding "not on PATH"

#### Scenario: the provider fails with output

- **WHEN** the provider prints "rate limited" and exits 2
- **THEN** the run fails with an error holding "rate limited"

#### Scenario: the job's process crashes

- **WHEN** `cmd.json` has no command to run
- **THEN** `exit_code` holds 1 and the error in `result.json` names `KeyError`

### Requirement: The transcript is sent up as it grows and the lease is renewed

Every 2 seconds the runner SHALL send the transcript text written since the last send with `POST /api/registry/workspaces/<workspace>/jobs/<job>/report`, as `status: "running"` and `logAppend`, with `leaseSeconds: 300` on every report and `tmuxSession` on the first. With nothing new it SHALL send a bare report every 60 seconds. Text whose report failed SHALL be kept and sent with the next one.

#### Scenario: text, then silence

- **WHEN** the run writes "→ Read", then nothing, and the heartbeat is not yet due
- **THEN** one report goes out with `status` running, `logAppend` "→ Read\n" and `tmuxSession`, and no report for the silent tick

#### Scenario: a report fails

- **WHEN** the report carrying "line 1" fails and the next tick brings "line 2"
- **THEN** the next report's `logAppend` is "line 1\nline 2\n"

### Requirement: The end of a job is reported once

When a run ends with a result the runner SHALL report `status: "done"` with `result`, `steps`, `costUsd` and `tokens` when known, `changes` when there are any, and any transcript text not yet sent. When it fails it SHALL report `status: "error"` with `error` (at most 2,000 characters), what it cost and changed, and the unsent text; a failure to send that report SHALL NOT stop the runner. The runner then prints "<agent> finished" or "<agent>: <error>".

#### Scenario: a successful run

- **WHEN** the run returns "the summary" in 3 steps
- **THEN** the only report is `{"status": "done", "result": "the summary", "steps": 3}`

#### Scenario: a failing run

- **WHEN** the run raises "claude is not on PATH on this device"
- **THEN** the report has `status` error with that text, and the job does not count as run

#### Scenario: a run stopped at its cost cap

- **WHEN** the run fails with "stopped at its cost cap ($2.51 spent)" having cost $2.51
- **THEN** the error report carries `costUsd` 2.51

### Requirement: A cancel from NotesGraph stops the run

When the server's answer to a report says the job is `cancelled`, the runner SHALL stop the run: it kills the tmux session, and the job's process ends the agent (killed after 10 seconds if it has not exited), runs the profile's teardown, writes a `stopped` file and no `exit_code`, and exits 143. The runner SHALL wait up to 60 seconds for that, send no final report, and print "<agent> cancelled from NotesGraph".

#### Scenario: the server says cancelled

- **WHEN** the run writes more text and the answer to the report that carries it has `status` cancelled
- **THEN** the runner stops the run

#### Scenario: a stop while the agent runs

- **WHEN** the job's process gets SIGTERM while its agent is running and it has a teardown step
- **THEN** it exits 143, the agent is gone before teardown runs, `stopped` holds "stopped", and there is no `exit_code`

### Requirement: A job keeps a Mac awake while it runs

On macOS with `caffeinate` on PATH, every job SHALL hold off idle and system sleep for the whole life of its process, setup and teardown included (`caffeinate -ims -w <pid>`), unless `agent.caffeinate: false` is set in the wf config. On other systems nothing is done.

#### Scenario: the config values

- **WHEN** the platform is macOS with caffeinate and `agent.caffeinate` is unset or true
- **THEN** the job is kept awake; with `agent.caffeinate: false`, without caffeinate, or on Linux it is not

#### Scenario: the process that is watched

- **WHEN** a job marked to be kept awake runs
- **THEN** caffeinate is started once, watching the job's own process

### Requirement: wf agent attach opens a job's tmux session

`wf agent attach [job]` SHALL attach to the session `wf-job-<first 8 characters of the id given>`, or with no id to the newest session whose name starts `wf-job-`. Inside tmux it SHALL switch the client instead of nesting one. It SHALL exit 1 when tmux is not installed, when the named session does not exist ("It may have finished more than 10 minutes ago, or run on another device."), or when there is no job session.

#### Scenario: no job sessions

- **WHEN** `wf agent attach` runs and no tmux session name starts with `wf-job-`
- **THEN** it prints "No agent job sessions on this machine." and exits 1

### Requirement: wf agent logs shows a job's transcript from NotesGraph

`wf agent logs [job]` SHALL print the transcript of the workspace's first listed job whose id starts with the text given, else of the first job listed for the device (`--device` names another), read from `GET /api/registry/workspaces/<workspace>/jobs/<id>?logFrom=<offset>`, then a line with the agent, the id's first 8 characters and the status. It SHALL print each open question once. `-f` SHALL poll every 2 seconds for new text only, until the job is done, error, cancelled or moved.

#### Scenario: following a job

- **WHEN** a job is followed over four polls whose `logEnd` are 10, 40, 40 and 51, with one question open from the second
- **THEN** the offsets asked for are 0, 10, 40, 40, the question is printed once, and following ends when the status is done

#### Scenario: a running job, not followed

- **WHEN** the newest job is running in the session `wf-job-abcd1234`
- **THEN** the output points at `wf agent logs abcd1234 -f` and `tmux attach -t wf-job-abcd1234`

#### Scenario: the newest job by default

- **WHEN** the device's jobs are listed as `newest-1234` then `older-5678`, and `newest-1234` is done with the agent "shows"
- **THEN** its transcript is printed, then "shows newest-1 — done"

### Requirement: wf agent logs says what a job waits on and how it failed

For each open question `wf agent logs` SHALL print "? is asking you: <text> (answer in NotesGraph)", or "? wants permission: <text> (answer in NotesGraph)" for a permission. Under the status line of a failed job it SHALL print the first 300 characters of the job's error. An unknown prefix SHALL exit 1 with "No job starting with '<text>' in this workspace.", and a device with no jobs SHALL print "No jobs for <device>." and exit 0.

#### Scenario: an unknown prefix

- **WHEN** `wf agent logs zzzz` is run and no job id starts with `zzzz`
- **THEN** it exits 1 with "No job starting with 'zzzz'"

#### Scenario: a failed job

- **WHEN** `wf agent logs bbbb` finds the job `bbbb2222`, whose status is error with "claude exited 1"
- **THEN** it exits 0 and the output holds `bbbb2222` and "claude exited 1"

### Requirement: wf agent logs falls back to this machine's copy

When a request to NotesGraph fails (it cannot be reached, or it answers an error status), `wf agent logs` SHALL print the reason and then the most recently changed `log.txt` under `~/.wf/agent-jobs/` whose job id starts with the text given (any job when none was given), saying which file it is. With no such file it SHALL exit 1.

#### Scenario: offline

- **WHEN** the server is unreachable and this machine has `abcd1234ef/log.txt`, and `wf agent logs abcd` is run
- **THEN** it exits 0 and prints the reason and the local transcript

### Requirement: wf agent jobs lists a device's recent jobs

`wf agent jobs` SHALL print the first `--limit` jobs (default 15) that `GET /api/registry/workspaces/<workspace>/jobs?device=<device>` lists for this device, or for the one `--device` names: one per line with the first 8 characters of the id, when it was created (month-day hour:minute), the agent's name and the status, and under a failed job the first 120 characters of its error. With none it SHALL print "No jobs for <device>." When the request fails it SHALL print the reason and exit 1.

#### Scenario: a device with no jobs

- **WHEN** the server lists no jobs for the device
- **THEN** it prints "No jobs for <device>."

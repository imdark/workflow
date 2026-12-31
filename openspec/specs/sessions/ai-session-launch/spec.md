# ai-session-launch Specification

## Purpose
`wf ai` starts the configured AI provider (Claude Code by default) for the current wf task. It writes the first message from the task, its memory and wf's standing rules, passes the caller's own `claude` arguments through, gives the session the project's account, the capture proxy and wf's MCP servers, records the terminal, and saves the session under the task when it ends. This spec covers the command, the first message and how the provider is run.

## Requirements

### Requirement: Arguments after the double dash go to claude as given

`wf ai` SHALL pass every argument after `--` to the provider's command line unchanged and in order. Its own options are `--prompt <text>`, `--here` and `--project <name>`.

#### Scenario: a resume and a model

- **WHEN** the command is `wf ai -- -r abc --model opus`
- **THEN** the provider is run with the arguments `-r abc --model opus` and nothing is piped in

### Requirement: The command's status lines go to standard error

`wf ai` SHALL print the command's own status lines on standard error: the project it runs as, "Using AI provider: <name>", "AI session completed, transcript length: <n>" and the like. With `WF_DEBUG` set it SHALL also print `DEBUG:` lines there about the arguments, repository and task it found. Three kinds of line go to standard output instead: those printed while a task's session is saved, the unknown-provider warning, and "Capture proxy unavailable; running without conversation capture".

#### Scenario: a print-mode run with no task, piped onward

- **WHEN** no task is current and `wf ai -- -p "hi"` is run with its standard output piped to another program
- **THEN** "Using AI provider: claude" is on standard error and that program does not receive it

#### Scenario: a session on a task ends

- **WHEN** a session on task `T-1` ends
- **THEN** "Starting session save for T-1..." and "Session saved successfully for T-1" are printed on standard output

### Requirement: A session's exit code is not passed on

When `wf ai` starts a provider session (not a claude verb), it SHALL exit 0 once the session ends, whatever exit code the provider's program had. A failure inside the Claude provider SHALL be printed as "DEBUG: Claude provider error: <error>" on standard error and the session SHALL count as one with an empty transcript.

#### Scenario: claude fails in print mode

- **WHEN** `wf ai -- -p "hi"` is run and `claude` exits with a non-zero code
- **THEN** `wf ai` exits 0

### Requirement: The first message is chosen in a fixed order

The context piped to the provider as its first message SHALL be the first of these that applies: the `--prompt` text; nothing, when the arguments resume a session; the task context, when a wf task is current; nothing, when the arguments ask for print mode (`-p`, `--print`, `--print=...`); else the no-task text.

#### Scenario: a resume skips the task context, and a prompt wins

- **WHEN** task `T-1` is current and the command is `wf ai -- -c`, then `wf ai --prompt hello -- -c`, then `wf ai`
- **THEN** the provider gets no context, then `hello`, then the task context

#### Scenario: no task, in print mode and not

- **WHEN** no task is current and the command is `wf ai -- -p hi`, then `wf ai`
- **THEN** the first run gets no context and the second gets a context that starts `NO ACTIVE TASK`

### Requirement: Resume and continue flags are recognised by name

The arguments SHALL count as resuming a session when any of them is `-r`, `--resume`, `-c`, `--continue`, `--from-pr` or `--desktop`, alone or in the form `<flag>=<value>`.

#### Scenario: flags that resume and flags that do not

- **WHEN** the arguments are `-r`, `--resume abc`, `-- -c` or `--from-pr=12`, and then none or `--model opus -p hi`
- **THEN** the first four resume a session and the last two do not

### Requirement: A resume of a conversation with no transcript is left out

When `-r` or `--resume` names a full conversation id (hex digits grouped 8-4-4-4-12) and no `projects/<any folder>/<id>.jsonl` exists in the session's Claude config folder (`CLAUDE_CONFIG_DIR`, else the project's account folder, else `~/.claude`), `wf ai` SHALL drop that flag, its value and any `--fork-session`, print "Conversation <id> has nothing in it to resume; starting a new one", and start a new session. Any other resume SHALL be left as given.

#### Scenario: an id Claude has no transcript of

- **WHEN** the arguments are `--model opus --resume <id>`, `-r <id> --fork-session hi` or `--resume=<id>`, and no transcript of `<id>` exists
- **THEN** the arguments become `--model opus`, `hi` and none

#### Scenario: resumes that are kept

- **WHEN** the arguments are `--resume <an id that has a transcript>`, `-r`, `--resume "the login bug"` or `-c`
- **THEN** they are passed on unchanged

### Requirement: A claude verb runs as given under the project's account

When the first argument after `--` is one of `agents`, `attach`, `auth`, `auto-mode`, `doctor`, `gateway`, `import`, `install`, `kill`, `logs`, `mcp`, `plugin`, `plugins`, `purge`, `rc`, `remote-control`, `respawn`, `rm`, `setup-token`, `stop`, `ultrareview`, `update` or `upgrade`, `wf ai` SHALL run `claude <arguments>` with the session's environment, pipe nothing, add no argument, record no transcript, and exit with claude's exit code.

#### Scenario: remote-control for a project

- **WHEN** the command is `wf ai --project acme -- remote-control --name x` and claude exits 3
- **THEN** `claude remote-control --name x` is run with project `acme`'s environment, no provider session is started, and `wf ai` exits 3

#### Scenario: only the first argument counts

- **WHEN** the arguments are `--model opus`, `-p doctor` or `fix the mcp server`
- **THEN** they are not taken for a verb

### Requirement: The session's project is the one named, the folder's, or the current one

`--project <name>` SHALL run the session as that project; an unknown name SHALL print "Unknown project '<name>'" and exit 2. `--here` SHALL use the project whose repositories hold the current folder, without changing the current project, and the current project when none does. Both together SHALL print "--here and --project are alternatives; give one" and exit 2. The session's project decides the provider, the Claude account, the skills and the `ai.*` settings read.

#### Scenario: an unknown project, and both options

- **WHEN** the command is `wf ai --project nope`, or `wf ai --here --project x`
- **THEN** it exits 2 and no provider is run

#### Scenario: the folder's project

- **WHEN** the current folder is in project `acme`'s repository and the command is `wf ai --here -- --model opus`
- **THEN** the provider is chosen for `acme` and run for `acme` with the arguments `--model opus`

### Requirement: A current task of another project is left out

When the session's project was chosen and the current task's key does not start with that project's key and a hyphen (compared without case), `wf ai` SHALL print "Current task <KEY> belongs to another project; starting without it" and start with the no-task text, which names that task.

#### Scenario: another project's task is current

- **WHEN** task `OTHER-7` is current and the session's project is `acme`, whose key is `ACME`
- **THEN** the context starts `NO ACTIVE TASK`, holds "OTHER-7 belongs to another project" and `--project acme`

### Requirement: A session at a terminal in a folder no project has asks for its project

`wf ai` SHALL ask which project the current folder is in when no project was chosen, no project's repositories hold the folder, standard input, output and error are all terminals, `WF_PROJECT` names no configured project, and the arguments are not a claude verb, print mode, `-v`, `--version`, `-h` or `--help`. It SHALL NOT ask about the home folder, a folder above it, or a folder that holds a project's repository.

#### Scenario: who is asked

- **WHEN** all three streams are terminals and the arguments are none or `-r`; and when they are `-p hi`, `--version` or `mcp list`, or standard input is a pipe
- **THEN** the first two may be asked and the others are not

#### Scenario: folders that would take in too much

- **WHEN** the folder is the home folder, or one that holds a project's repository
- **THEN** nothing is asked and the session runs as the current project

### Requirement: The answer puts the folder in a project

The question SHALL list the configured projects by number, `n` for a new project, and Enter for none. Enter SHALL change nothing. A number SHALL add the folder's git repository (else the folder itself) to that project's `repositories`, make it the project's `default_repo` when it has none, save the config, print "<folder> is in project <name> now" and run the session as that project. Any other answer SHALL print "a number from 1 to <count>, n, or Enter" and be asked again.

#### Scenario: a folder inside a repository, added to the second project

- **WHEN** the session starts in `deep/` inside a repository and the answer is `2`, naming project `work`
- **THEN** `work`'s `repositories` holds the repository's top folder, it is `work`'s `default_repo`, and the session runs as `work`

#### Scenario: Enter

- **WHEN** the answer is empty
- **THEN** the config file is unchanged

#### Scenario: an answer that is none of these

- **WHEN** the answers are `x` and then `n`
- **THEN** the question is asked again after `x`, and `n` starts a new project

### Requirement: The added folder's base branch is taken from its local branches

A folder added from the question SHALL get `base_branch` only when it is the top folder of a git repository: the first of `main`, `master`, `develop`, `dev`, `development` that is a local branch there, else the first local branch by name, and `main` when the branches cannot be read. A folder that is not a repository SHALL be added with no `base_branch`.

#### Scenario: a repository whose only branch is trunk

- **WHEN** the repository added has the single local branch `trunk`
- **THEN** its entry is `base_branch: trunk`

#### Scenario: a plain folder

- **WHEN** the folder added is not in a git repository
- **THEN** its entry in `repositories` is empty

### Requirement: A new project can be made from the question

On `n`, wf SHALL ask for a name (Enter gives up; a name in use is asked again), then for a Linear team key (Enter: local markdown tasks), then for the Claude login: a number for a login another project uses, `n` for `~/.claude-<name in lower case>`, or Enter for the default. The project SHALL be saved with `task_backend` `linear` and `linear.team` in upper case, or `markdown`, with `claude_config_dir` when a login was chosen, and with the folder as its repository.

#### Scenario: a Linear project that shares a login

- **WHEN** the answers are `n`, a name already in use, then `robots`, `pan` and `2`
- **THEN** project `robots` is saved with `task_backend: linear`, `linear.team: PAN` and the second known login

#### Scenario: markdown tasks and a login of its own

- **WHEN** the answers are `n`, `Garden`, Enter and `n`
- **THEN** project `Garden` is saved with `task_backend: markdown`, `name: GARDEN` and a `claude_config_dir` ending `.claude-garden`

### Requirement: The Mac stays awake while the command runs

On macOS `wf ai` SHALL start `caffeinate -ims -w <its own process id>`, which holds off sleep until the command exits, for a session and for a claude verb alike. `ai.caffeinate: false` in the session project's configuration SHALL turn this off. A machine with no `caffeinate` program SHALL go on without it.

#### Scenario: on by default, off when configured

- **WHEN** `wf ai` runs on macOS with no `ai.caffeinate` setting, and again with `ai.caffeinate: false`
- **THEN** the first run keeps the machine awake for its own process and the second does not

### Requirement: The provider is chosen by ai.provider

`ai.provider` in the session project's configuration SHALL choose the provider: `claude` (the default), `opencode` or `flow`. Any other value SHALL print "Unknown AI provider '<name>', falling back to Claude" and use Claude. `wf ai` SHALL print "Using AI provider: <name>" before it starts one.

#### Scenario: a provider wf does not know

- **WHEN** `ai.provider` is `gpt`
- **THEN** the warning is printed and Claude is started

### Requirement: The task context has fixed sections in a fixed order

For a current task the context SHALL hold, in this order: `CUSTOM INSTRUCTIONS` when any apply; `TASK`, `TITLE` and `DESCRIPTION` from the task; `MEMORY (from earlier sessions on this task)` when there is any; `BEFORE YOU START`; `THIS TASK HAS NO DESCRIPTION` when it has none; `MEASURE BEFORE CALLING IT DONE`; `VERIFY BEFORE CALLING IT DONE`; `WHEN YOU ARE DONE`; and `AVAILABLE MCP TOOLS` when the wf-tools server is loaded.

#### Scenario: the rules come before the shipping steps

- **WHEN** a context is built for task `T-1`
- **THEN** `MEASURE BEFORE CALLING IT DONE` and `VERIFY BEFORE CALLING IT DONE` both come before `WHEN YOU ARE DONE`

### Requirement: The agent is told which repository it is in and to check the task belongs there

`BEFORE YOU START` SHALL name the repository the session runs in (the git top level of the current folder, else the project's default repository): the last part of its `origin` address without `.git`, else its folder's name. It SHALL tell the agent to check the task belongs there and, if not, to use the file-task-elsewhere skill and `wf task create --repo <name>`. With no repository it SHALL tell the agent to find out with `git remote get-url origin`.

#### Scenario: named from the remote, then from the folder

- **WHEN** the checkout's folder is `workflow-personal-9-x` and its `origin` ends `notes-graph.git`, and then the remote is removed
- **THEN** the context says "checkout of the notes-graph repo" and names the file-task-elsewhere skill; without the remote the name is `workflow-personal-9-x`

### Requirement: A task with no description is not to be guessed at

When the task's description is empty, or holds only blank lines and lines that start with `#`, the context SHALL include `THIS TASK HAS NO DESCRIPTION`. It SHALL tell the agent not to guess from the title, to set the task BLOCKED with `wf task transition <KEY> Blocked` and a comment asking for a spec, to say so and to stop.

#### Scenario: empty and skeleton descriptions

- **WHEN** the description of `PAN-1` is empty, missing, only white space, or `## Description` and `## Notes` with nothing under them
- **THEN** the context holds `THIS TASK HAS NO DESCRIPTION` and `wf task transition PAN-1 Blocked`

#### Scenario: a real description

- **WHEN** the description is "Add a ratchet so the no-copy check can't regress."
- **THEN** the context has no such section

### Requirement: Every task context asks for measurement and for checks seen to fail

The context SHALL tell the agent that a change claimed to make something faster, smaller, cheaper or more reliable is done only when measured before and after, and otherwise to write "Not measured" in the PR and set the task BLOCKED. It SHALL also tell the agent that a check counts only once it was seen to fail, to mark each thing verified, not verified or inconclusive in the PR, and that inconclusive is not a pass.

#### Scenario: measuring

- **WHEN** a context is built for a task titled "Speed up the build"
- **THEN** it holds `MEASURE BEFORE CALLING IT DONE` and "set the task to BLOCKED"

#### Scenario: verifying

- **WHEN** a context is built for a task titled "Add a filter"
- **THEN** it holds "break the code it covers on a scratch change, watch the check go red" and "Inconclusive is not a pass."

### Requirement: The agent is told to ship with wf done and how to end its answer

`WHEN YOU ARE DONE` SHALL tell the agent to commit and then run `wf done --task <KEY> --title "<title>" --body "<description>"` as its last step, with a title under 70 characters. It SHALL give two closing lines: "<KEY> needs no PR: close it by hand." for a task that needed no code change, and "<KEY> is blocked: do not close it." for a task the agent set BLOCKED.

#### Scenario: the closing lines for T-1

- **WHEN** a context is built for task `T-1`
- **THEN** it holds "T-1 needs no PR: close it by hand." and "T-1 is blocked: do not close it."

### Requirement: The wf-tools tools are named only in a session that has them

The context SHALL list the wf-tools MCP tools, under `AVAILABLE MCP TOOLS` with `task_key="<KEY>"`, only when the provider loads that server: the provider is Claude, `--strict-mcp-config` is not among the arguments, and wf's Python can load the server. Otherwise the context SHALL NOT mention wf-tools and the memory section SHALL NOT point at its search tools.

#### Scenario: the server is loaded

- **WHEN** a context is built for `T-1` with the server loaded
- **THEN** it holds `search_past_conversations` and `task_key="T-1"`

#### Scenario: the server is not loaded

- **WHEN** a context is built without it, or the arguments are `--strict-mcp-config --mcp-config x.json`
- **THEN** the context holds neither `wf-tools` nor `search_task_facts`

### Requirement: A session with no task is told how work is tracked

The no-task text SHALL start `NO ACTIVE TASK`, name the project or say "No wf project is set.", and say "No wf task is in progress." or that the current task belongs to another project. It SHALL tell the agent to create a task with `wf task create "<title>" -d "<what and why>" --project <project> -q`, to start it with `wf start <KEY>`, and to finish it with `wf done --task <KEY>` before taking other work.

#### Scenario: project acme, no task

- **WHEN** `wf ai` runs with no current task in project `acme`
- **THEN** the context starts `NO ACTIVE TASK` and holds "No wf task is in progress" and `--project acme`

### Requirement: A Claude session gets wf's MCP servers

Unless the arguments hold `--strict-mcp-config`, wf SHALL write `wf-tools-mcp.json` in the session's folder and pass it as `--mcp-config=<file>`. Its `mcpServers` SHALL hold `wf-tools`, wf's own Python running the `workflow.mcp` module over stdio, and `sculta`, `npx -y -p sculta-3d@0.5.1 sculta-mcp --root <folder>`. That folder SHALL be `ai.sculta_root`, by default `~/.wf/3d`, made if missing. `ai.sculta: false`, or no `npx`, SHALL leave `sculta` out.

#### Scenario: sculta from npx, in its own folder

- **WHEN** `npx` is found and `ai.sculta_root` names a folder that does not exist
- **THEN** the `sculta` entry runs that `npx` with `-y -p sculta-3d@0.5.1 sculta-mcp --root <that folder>` and the folder exists

#### Scenario: no npx, or switched off

- **WHEN** there is no `npx`, or `ai.sculta` is false
- **THEN** no `sculta` entry is written

### Requirement: wf's own arguments come before the caller's

wf SHALL put the arguments it adds to a Claude session in front of the caller's, in this order when present: `--settings <state hooks file>`, `--mcp-config=<file>`, `--plugin-dir <skills plugin folder>`.

#### Scenario: a session with skills, servers and hooks

- **WHEN** a Claude session with all three is started with the caller's arguments `--model opus`
- **THEN** claude's arguments are `--settings`, the hooks file, `--mcp-config=<file>`, `--plugin-dir`, the plugin folder, `--model`, `opus`

### Requirement: A session's files are kept in a folder named for its task

The Claude provider SHALL keep a session's files in `~/.wf/tasks/<task key in lower case>/` for the task it was given, else for the current wf task, else in `~/.wf/tasks/prompt_<8 hex characters made from the context>/`. It SHALL write the context there as `current.prompt`, removed when the session ends, and record the terminal as `transcript_<YYYYmmdd_HHMMSS>.txt`.

#### Scenario: a session on PAN-12

- **WHEN** `wf ai` starts Claude for task `PAN-12`
- **THEN** `~/.wf/tasks/pan-12/` holds a `transcript_` file for the session, and `current.prompt` only while it runs

### Requirement: Claude is run through a shell with the context piped in

wf SHALL run `claude <arguments>` through `bash -c`, each argument quoted for the shell, with `cat <prompt file> |` in front when there is a context, and with standard input left to the terminal when there is none. The terminal SHALL be recorded with `script -q <transcript file>`, unless the session shares its terminal through a socket. Before it runs the command, wf SHALL print it on standard error as "DEBUG: Running: <command>", with or without `WF_DEBUG`.

#### Scenario: a context and an argument with a space

- **WHEN** the context is in `/t/p.prompt` and the arguments are `--model opus -p "say hi"`
- **THEN** the command is `script -q <transcript file> bash -c <script>`, and the script is `cat /t/p.prompt | claude --model opus -p 'say hi'`

#### Scenario: no context

- **WHEN** there is no context and the arguments are `-r`
- **THEN** the command ends `bash -c 'claude -r'` and has no `cat`

### Requirement: The session's environment names its account, proxy, project and session

Before it starts Claude, wf SHALL set the capture proxy's variables, `CLAUDE_CONFIG_DIR` for the project's account, and `WF_PROJECT` with the session's project (the one chosen, else the current one). When the session has a wf session id it SHALL also put the line `x-wf-session: <id>` in `ANTHROPIC_CUSTOM_HEADERS`, keeping the other lines there and replacing an older `x-wf-session` line.

#### Scenario: the project is pinned

- **WHEN** the environment is prepared for project `work`, and then for no named project while `personal` is current
- **THEN** `WF_PROJECT` is `work`, then `personal`

#### Scenario: the header line

- **WHEN** `ANTHROPIC_CUSTOM_HEADERS` holds `x-other: 1` and `x-wf-session: stale`, and the session id is `s1`
- **THEN** it becomes `x-other: 1` and `x-wf-session: s1`

### Requirement: A session on a task is tracked in a PID file

When a task is current and a repository path is known, `wf ai` SHALL write `~/.wf/state/ai_session_<8 hex characters made from the repository path>.pid`, a JSON object with `pid`, `repo_path`, `task_key`, `branch_name` and `started_at`, and print "AI session tracked (PID file created)". When a session ends, `wf ai` SHALL remove the PID file of its repository path, whether or not that command wrote it.

#### Scenario: a session in a task's checkout

- **WHEN** `wf ai` runs for task `PAN-12` in a checkout on branch `pan-12-fix`
- **THEN** the PID file holds `task_key` `PAN-12` and `branch_name` `pan-12-fix` while it runs, and is gone afterwards

#### Scenario: a second session with no task in the same repository

- **WHEN** a session on a task is running in a repository and a `wf ai` with no current task ends there
- **THEN** the first session's PID file is removed

### Requirement: The session is saved under its task when it ends

When the provider returns and a task is current, `wf ai` SHALL append the terminal transcript to `~/.wf/memory/<KEY>/session.md` under a line `--- <date and time> ---`, and write `meta.json` there with `issue`, `branch`, `provider` and `updated`. A failure to save SHALL be printed ("Failed to save session: <error>" or "Save failed: <error>") and SHALL NOT stop the command.

#### Scenario: a session on PAN-12 ends

- **WHEN** a Claude session for `PAN-12` ends
- **THEN** `~/.wf/memory/PAN-12/session.md` ends with that session's transcript and `meta.json` names provider `claude`

### Requirement: The opencode and flow providers take only the context

With `opencode`, wf SHALL run `tmux new-session -c <session folder> opencode --prompt <context>` and have no transcript to save. With `flow`, wf SHALL pipe the context into `flow ai` under `script -q <transcript file>`, with `--plugin-dir <plugin folder>` when the session has skills. Both SHALL ignore the arguments after `--` and print "<provider> provider ignores CLI arguments: <arguments>" on standard error. Neither gets the session environment, wf's MCP servers, state hooks or a socket.

#### Scenario: a flow session with a skill

- **WHEN** `ai.provider` is `flow` and one global skill is configured for a session on task `PAN-12`
- **THEN** the context is piped into `flow ai --plugin-dir <the task's plugin folder>`

#### Scenario: arguments with opencode

- **WHEN** `ai.provider` is `opencode` and the command is `wf ai -- --model opus`
- **THEN** the warning names `--model opus` and opencode is started without them

### Requirement: The open_ai_console action starts a session with retrieved project context

The `open_ai_console` action SHALL start the current project's provider on the current task, with the task context plus a `RELEVANT PROJECT CONTEXT` section of up to 5 pieces found in wf's project index for the task's title. With no current task it SHALL print "No current task set. Use 'wf start' to begin a task." and start nothing. Afterwards it SHALL save the session as `wf ai` does and copy `~/.wf/tasks/<key>/summary.txt`, if there, to `summary.md` beside `session.md`.

#### Scenario: no current task

- **WHEN** the action runs with no current task
- **THEN** the message is printed and no provider is started

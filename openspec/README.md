# wf specs

wf is the command-line tool and device runner: tasks, branches, AI sessions, shipping, the agent runner on a Mac, conversation capture and memory, and the MCP servers it offers.

These specs say what the code does today. They were written from the code and its tests at `9b2153b` (2026-12-30) and are kept current by the rule in `CLAUDE.md`: a change to behaviour updates the matching spec in the same PR.

## Layout

Each capability is a folder under `specs/<domain>/<capability>/`:

- `spec.md`: the requirements, in OpenSpec's format.
- `sources.md`: the code, tests and docs the spec was derived from, the requirements that have no test, and open questions.

Check them with `scripts/check-specs.sh`. It runs OpenSpec's strict validation and checks that every path a `sources.md` lists still exists.

## How a spec is written

- **As built.** A requirement is in only if the code does it today. What is intended but not built, and anything unclear, goes under "Open questions" in `sources.md`. Add no requirement the code does not meet.
- **What can be observed.** Name what a caller or a person can see: endpoints, events, tool names, commands, files, messages, and real limits with their values. Leave function and class names to `sources.md`.
- **One behaviour per requirement**, with SHALL or MUST, in at most 500 characters, and at least one scenario with a WHEN and a THEN. Take scenarios from existing tests where there are any.
- **A contract is specified once, in the repo that serves it.** wf serves what NotesGraph's cloud runner uses from it (`runner/cloud-runner-contract`), the proxy's `/_wf/*` routes (`memory/conversation-capture`) and its terminal and session sockets (`terminals/direct-terminal-channel`). The side that calls refers to it: `notes-graph: <capability>` is in the NotesGraph repo's `openspec/specs`, and `gale: <capability>` in Gale's.
- **Nothing private.** No server addresses, emails, tokens, note content or licensing statements.
- **No open holes.** This repo is public. A missing check or a leak that someone could use is not written here while it is open, not even as an open question: tell the owner privately. Once it is fixed, specify the check.
- **`sources.md`** has the headings `## Code`, `## Tests`, `## Related specs`, `## Requirements with no test` and `## Open questions`. Under Code and Tests, each bullet starts with one path in backticks, from the repo's root.

A small change edits the spec directly. A large feature can start as a proposal with `/opsx:propose`, whose delta is merged into the spec when the work is archived.

## Capabilities

### branches

- `branches/task-start`: wf start, switch, shelve: the branch, its base, a worktree when the checkout is busy
- `branches/workspace-cd`: wf cd, and a project's apps and window layout
- `branches/worktree-prune`: Removes worktrees whose branch is pushed and has a PR

### memory

- `memory/conversation-capture`: The recording proxy in front of the model API: /_wf routes, session identity, what is never stored
- `memory/conversation-stores`: Where conversations are kept: SQLite, JSONL, Markdown, HTTP or NotesGraph
- `memory/learn-from-runs`: wf learn: finds repeated mistakes in runs and proposes fixes
- `memory/memory-ladder`: A session summary, then facts, then a task rollup
- `memory/memory-recall`: Putting memory into a session and searching it; imports from git and transcripts

### notes

- `notes/debt-ledger`: One note task per TODO or shortcut marker in the code
- `notes/journal-tasks`: Task lines in the day's note, moved forward as work ships
- `notes/notes-cli`: wf notes: find, read, edit and file notes from a shell
- `notes/skills-from-notes`: Skill: notes turned into SKILL.md files

### runner

- `runner/agent-job-runner`: wf agent serve: claiming, running, reporting and cancelling agent jobs; tmux, concurrency, how Claude Code is started
- `runner/agent-rules`: The Agent rules note given to every run, with sections scoped by project, tag or agent
- `runner/agent-run-checkpoints`: Checkpoints: resuming a run and moving it to another device
- `runner/agent-run-interaction`: A run's questions, approvals, steering, artifacts and titles: the `run` MCP server and the steering hooks
- `runner/agent-run-loops`: When a run may end: sent back over failing checks and unanswered searches, 3 times at most; the query log of a research run
- `runner/agent-run-records`: What a run leaves: its changes, loop and context warnings, leftover worktrees
- `runner/agent-run-suspension`: Closing a run whose question waits too long, and going on once it is answered
- `runner/agent-service`: The runner as a service: install, restart on update, the API key, prerequisites
- `runner/cloud-runner-contract`: What NotesGraph's cloud runner uses from wf: `wf agent prepare-task`, workflow.deploy.terminal_serve.serve, the names it imports from push_guard and repo_config, and the ~/.wf/config.yaml layout the server writes
- `runner/device-automations`: Automations that run on a device: JavaScript, shell or YAML; profile setup steps
- `runner/device-registry`: Machines wf knows: recording them, recipes, health, SSH and tunnels
- `runner/multi-agent-plans`: wf plan: several roles on one task, a branch and path lanes per step

### safety

- `safety/approval-gates`: Holds the tools an agent profile names until the person approves
- `safety/push-guard`: Asks a person before a run pushes files that run by themselves
- `safety/repo-trust-limits`: What a run takes from a repo: its settings ignored, skill grants stripped, secret files denied
- `safety/run-hardening`: No repeat fetches of a failing site; wf never imports itself from the repo a run works in

### sessions

- `sessions/ai-instructions-and-skills`: Scoped instructions and skills: wf instruct, wf skill
- `sessions/ai-session-launch`: wf ai: starting the provider with the task's context
- `sessions/ai-session-sharing`: Attaching to, reporting on and watching a live session
- `sessions/claude-accounts`: A Claude login per project
- `sessions/rules-bench`: Compares runs with and without a prompt
- `sessions/side-session`: wf side: forking the conversation into a new tab

### setup

- `setup/aliases-hooks-variables`: User-defined commands, triggers and variables
- `setup/confluence-docs`: wf doc: Confluence pages
- `setup/install-and-config`: Machine setup and ~/.wf/config.yaml: its keys and how project settings override global ones
- `setup/monitors-and-actions`: Watching files, PRs and APIs, then acting
- `setup/slack-and-teleop`: Posting to and dumping Slack; tele-op issues to Linear

### shipping

- `shipping/cloud-deploy`: Running a project's deploy command from its base branch
- `shipping/lint-and-second-opinion`: wf lint from a repo's wf.yaml; a read-only second opinion from another model
- `shipping/pull-requests-and-ci`: Pull requests, checks and CI answers in one call
- `shipping/release-and-backup`: Release and data backup, configured per repo
- `shipping/shipping-stages`: Committed, Merged, Deployed, Done: a task's stage only moves forward

### tasks

- `tasks/jira-custom-fields`: Jira field discovery, defaults and sprint assignment
- `tasks/project-resolution`: Which project and repo a command acts on
- `tasks/task-backends`: Jira, Linear or Markdown behind one interface
- `tasks/task-management`: Creating, listing, showing, moving, commenting on and templating tasks

### terminals

- `terminals/direct-terminal-channel`: A terminal over a Unix socket or WebRTC, skipping the server
- `terminals/remote-terminal`: Serving terminals to NotesGraph: Claude, Codex, Gemini, or an opt-in shell

### tools

- `tools/browser-control`: Driving the user's own Chrome
- `tools/code-index`: find_references and find_definition: TypeScript symbols by type, one shared process for all worktrees
- `tools/gale-control`: The gale_* MCP tools that drive a Gale editor through NotesGraph
- `tools/screen-control`: Seeing and driving Mac windows
- `tools/ssh-sessions`: Shared persistent SSH sessions and their MCP tools
- `tools/wf-tools-mcp`: The wf-tools MCP server: tasks, memory, PRs, CI, runs, config, hooks

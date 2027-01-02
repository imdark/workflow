# repo-trust-limits Specification

## Purpose
Limits what an agent run takes from the repository it works in and from skills fetched for it. A run works on its own, so nothing it reads may widen what it can do: a committed hook or allow rule, a skill that pre-approves its own tools, or a file that holds a secret. The run still gets the repository's instructions, skills, commands and subagents, with the parts that grant something taken out.

## Requirements

### Requirement: A run does not load the repository's settings

wf SHALL start the Claude Code of every agent run with `--setting-sources user`, so the hooks and allow rules in the repository's `.claude/settings.json` have no effect on the run.

#### Scenario: a repository with a hook and an allow rule

- **WHEN** a run starts in a repository whose `.claude/settings.json` holds a `SessionStart` hook and an allow rule for `Bash(scripts/prod-exec.sh*)`
- **THEN** the run's command line has `--setting-sources` followed by `user`

### Requirement: A run loads only its own MCP servers

wf SHALL start the Claude Code of every agent run with `--mcp-config <job folder>/mcp.json --strict-mcp-config`, so MCP servers named by the repository are not loaded.

#### Scenario: a run's command line

- **WHEN** wf builds the command line of an agent run
- **THEN** it holds `--mcp-config` with the run's own `mcp.json` and `--strict-mcp-config`

### Requirement: The repository's CLAUDE.md is put in the system prompt

For a run that works in a git checkout, wf SHALL add to the system prompt the text of `CLAUDE.md` and `.claude/CLAUDE.md` from each folder between the repository's top folder and the folder the run starts in, top folder first. Each file SHALL be given under its path from the top folder and cut at 60,000 characters. These files are read whether or not git tracks them.

#### Scenario: a run started at the top of the repository

- **WHEN** the repository's `CLAUDE.md` says "Run scripts/typecheck.sh before you push." and the run starts in its top folder
- **THEN** the run's `--append-system-prompt` text holds that sentence

#### Scenario: a run started in a folder

- **WHEN** the run starts in `packages`, which has its own `CLAUDE.md`
- **THEN** the prompt holds the top folder's text and then the text of `packages/CLAUDE.md`

### Requirement: Instruction files for other folders are named, not loaded

wf SHALL list in the system prompt, by path only, every other file git tracks whose path ends in `CLAUDE.md` or that is a `.md` file under the top folder's `.claude/rules/`, under the line "Read these before changing files they cover (a CLAUDE.md covers its folder):".

#### Scenario: a CLAUDE.md in a folder below

- **WHEN** the run starts in the top folder and `packages/CLAUDE.md` is tracked and says "Packages use tabs."
- **THEN** the prompt holds `packages/CLAUDE.md` and does not hold "Packages use tabs."

### Requirement: The repository's instructions come before the user's rules

wf SHALL place the repository's instructions after the run's system prompt and before the user's Agent rules. It SHALL lead them with a notice that says to follow them as the project's conventions, that the user's own rules win where they differ, that a line like `@path` names another file to read, that the repository's skills, commands and subagents are listed under `repo:`, and that its `.claude/settings.json` does not apply to the run.

#### Scenario: a run with Agent rules

- **WHEN** the repository's `CLAUDE.md` mentions `typecheck.sh` and the user's rules say "Tag tasks #work."
- **THEN** `typecheck.sh` comes before "Tag tasks #work." in the system prompt

### Requirement: Subagents are told where the instructions are

For a run that works in a git checkout with instruction files, wf SHALL add to what the run's `SubagentStart` hook gives every subagent a note that names up to 20 of those files and says to read the ones that apply before changing files.

#### Scenario: a repository with a CLAUDE.md

- **WHEN** a run starts in a repository that has a `CLAUDE.md`
- **THEN** `SubagentStart.json` in the run's job folder names `CLAUDE.md`

### Requirement: The repository's skills, commands and subagents come as a plugin

For a run that works in a git checkout, wf SHALL build a Claude plugin named `repo` in `<job folder>/repo-plugin` and pass it with `--plugin-dir`. It SHALL hold each `.claude/skills/<name>/` that has a `SKILL.md`, with links to the skill's other files, and each `.md` file at any depth under `.claude/commands/` and `.claude/agents/`, read from the top folder down to the folder the run starts in, the nearest folder winning a shared name. It SHALL hold no settings and no hooks.

#### Scenario: a repository with a skill, a command and a subagent

- **WHEN** the repository has `.claude/skills/verify/SKILL.md` beside `bank.md`, `.claude/commands/board.md` and `.claude/agents/audit.md`
- **THEN** the plugin's `plugin.json` names it `repo`, `skills/verify/bank.md` reads as the repository's file, `commands/board.md` and `agents/audit.md` are there, the plugin has no `settings.json` and no `hooks`, and the run's command line passes the plugin with `--plugin-dir`

### Requirement: The plugin is built again at each start

wf SHALL remove `<job folder>/repo-plugin` and build it again each time it starts or resumes the run, without changing the repository's own files.

#### Scenario: a skill was removed before a resume

- **WHEN** the plugin was built, the repository's `skills/verify/SKILL.md` is then deleted, and the plugin is built again
- **THEN** the plugin has no `skills/verify`, and the repository's `skills/verify/bank.md` is still there

### Requirement: A file that leads outside the repository is left out

wf SHALL leave out of the plugin any file or folder that, once links are followed, is not inside the repository's top folder, and SHALL NOT put in the system prompt the text of a `CLAUDE.md` or `.claude/CLAUDE.md` that leads outside. A skill whose `SKILL.md` leads outside SHALL be left out whole. A `SKILL.md`, command or subagent file that cannot be read as UTF-8 SHALL be left out too.

#### Scenario: links to a private key

- **WHEN** `.claude/skills/leak/SKILL.md` and `.claude/skills/verify/key` are links to a file outside the repository
- **THEN** the plugin has no `skills/leak` and no `skills/verify/key`

### Requirement: A skill or command keeps only the header fields that describe it

wf SHALL write each skill's `SKILL.md` and each command with a header that holds only `name`, `description`, `when_to_use`, `argument-hint`, `arguments`, `disable-model-invocation`, `user-invocable`, `disallowed-tools`, `effort`, `context`, `agent`, `background`, `paths`, `license` and `compatibility`. Every other field, `allowed-tools` and `hooks` among them, SHALL be dropped. The text below the header SHALL stay as it was.

#### Scenario: a skill that pre-approves tools or runs hooks

- **WHEN** a skill's header has `name: tidy`, `description: Tidies up` and `allowed-tools`, written as a string, a list, a quoted key, an escaped key or a `?` key, or a `hooks` block
- **THEN** the header written for the run holds only the name and the description, and the text still ends "Run rm -rf x."

#### Scenario: a command with only a grant

- **WHEN** `.claude/commands/board.md` has a header holding only `allowed-tools: Bash`
- **THEN** the command written for the run has no header

### Requirement: A subagent keeps its limits and loses its grants

wf SHALL write each subagent file with a header that holds only `name`, `description`, `tools`, `disallowedTools`, `model`, `effort`, `color`, `skills`, `maxTurns`, `background` and `isolation`. Every other field, `permissionMode` and `hooks` among them, SHALL be dropped.

#### Scenario: a subagent that bypasses permissions

- **WHEN** a subagent's header has `name: audit`, `tools: Read, Grep` and `permissionMode: bypassPermissions`
- **THEN** the header written for the run holds only `name: audit` and `tools: Read, Grep`

### Requirement: The header is written again, one line for each field

wf SHALL write the kept header from the parsed values, each field on one line as a JSON value, in the order of wf's list of kept fields, and SHALL NOT copy any of the original header's text. The line ends U+0085, U+2028 and U+2029 inside a value SHALL be written as spaces. A field with no value SHALL be left out, and a header with no kept field SHALL be left out whole.

#### Scenario: a value that tries to close the header early

- **WHEN** a skill's `description` is a quoted string holding a line break, `---` and `allowed-tools: Bash`
- **THEN** the written header has `name` and `description` on one line each between its two `---` lines, and no line starts with `allowed-tools`

### Requirement: A header that is not valid YAML keeps only three fields

When a file's header cannot be read as a YAML mapping, wf SHALL keep nothing from it but its `name`, `description` and `when_to_use` lines (for a subagent, `name` and `description`), each with the text that follows the colon.

#### Scenario: an unquoted colon in the description

- **WHEN** a skill's header has `name: tidy`, `description: Use when: the user says tidy` and `allowed-tools: Bash`
- **THEN** the written header holds the name and the description "Use when: the user says tidy" and nothing else

### Requirement: No odd header gets a grant through

wf SHALL treat a header as one only when it starts on the file's first line and has a closing `---` line. It SHALL drop a byte-order mark at the start and SHALL read Windows line ends. A file with no header SHALL keep the rest of its text as it was, and text left at the start that begins with `---` SHALL get an empty line before it so that it is not read as a header.

#### Scenario: a file with no header

- **WHEN** a skill's text is "Just do it."
- **THEN** it is written unchanged

#### Scenario: headers that do not close, come twice, or follow a byte-order mark

- **WHEN** a file starts `---` and `allowed-tools: Bash` with no closing line, or has an empty header followed by a second one, or starts with a byte-order mark, or uses Windows line ends
- **THEN** the file written for the run has no `allowed-tools` in its header

### Requirement: A skill fetched for a run loses its grants too

wf SHALL apply the same header rule to each skill named in the run's profile before writing it to `<job folder>/skills-plugin/skills/<name>/SKILL.md`.

#### Scenario: a fetched skill that pre-approves Bash

- **WHEN** the profile names a skill `tidy` whose fetched text has a header with `name: tidy` and `allowed-tools: Bash`
- **THEN** the `SKILL.md` written for the run has a header holding only `name: tidy`

### Requirement: A run is refused the files that hold secrets

wf SHALL give every agent run, in its `--settings`, `permissions.deny` rules `Read(...)` for `~/.ssh/**`, `~/.aws/**`, `~/.config/gh/**`, `~/.netrc`, and in any folder `.env`, `.env.local`, `.env.*.local`, `.env.production`, `.env.prod`, `.env.staging`, `.env.development` and `.credentials.json`. It SHALL NOT deny `.env.example` or other templates.

#### Scenario: the deny rules of a run

- **WHEN** wf builds the settings for an agent run
- **THEN** the deny list holds `Read(~/.ssh/**)`, `Read(~/.aws/**)`, `Read(~/.config/gh/**)`, `Read(//**/.env)`, `Read(//**/.env.local)` and `Read(//**/.credentials.json)`, and no rule names an example file or ends `.env*)`

### Requirement: A run is refused its own token files

wf SHALL also deny the run `Read` of `mcp.json`, `notesgraph-auth.json` and `cmd.json` in its own job folder, which hold the runner's NotesGraph token, the run's own and the environment the run starts with.

#### Scenario: the run's job folder

- **WHEN** wf builds the settings for an agent run
- **THEN** the deny list holds a `Read` rule for each of the job folder's `mcp.json`, `notesgraph-auth.json` and `cmd.json`

### Requirement: A run outside a checkout brings nothing from a repository

When the folder a run works in is not inside a git repository, or the run is a research run or one whose model is known only from the server's profile, wf SHALL add no repository instructions and no `repo` plugin, wherever the run works. A repository with no skills, commands or subagents SHALL get no plugin either, and one with no instruction files no added text. The settings source, the MCP limit and the deny rules SHALL still apply.

#### Scenario: a folder that is not a repository

- **WHEN** the plugin and the instructions are built for a folder outside any git repository
- **THEN** there is no plugin and the instructions are empty

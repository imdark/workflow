# claude-accounts Specification

## Purpose
Gives each wf project its own Claude login. A Claude subscription login is not a key that a variable can swap; what selects it is Claude Code's config folder, named by `CLAUDE_CONFIG_DIR`. wf maps a project to a config folder, points every Claude session it starts for that project at it, and offers `wf auth` to set the mapping up, log in, and switch a shell. Two accounts stay logged in side by side and switching needs no new login.

## Requirements

### Requirement: A project names its Claude config folder in the wf config

A project's Claude config folder SHALL be the value of `projects.<name>.claude_config_dir` in `~/.wf/config.yaml`, with `~` expanded. A project with no such key, or a name that is no project, SHALL have none: Claude Code's default folder applies and wf switches nothing.

#### Scenario: a project with a folder and one without

- **WHEN** project `work` has `claude_config_dir` set and project `personal` has not, and `nope` is no project
- **THEN** `work` gets its folder, and `personal` and `nope` get none

#### Scenario: a folder written with a tilde

- **WHEN** `claude_config_dir` is `~/.claude-personal`
- **THEN** the folder is an absolute path with no `~`

### Requirement: A session wf starts for a project gets that project's folder

When wf prepares the environment of a Claude session (`wf ai`, an agent job, a Claude terminal it serves), it SHALL set `CLAUDE_CONFIG_DIR` to the folder of the session's project (the one named, else the current project) and create the folder if missing. With no folder for the project it SHALL leave the variable unset.

#### Scenario: the current project has a folder

- **WHEN** the current project is `work`, whose folder does not exist yet, and an environment with no `CLAUDE_CONFIG_DIR` is prepared
- **THEN** `CLAUDE_CONFIG_DIR` is `work`'s folder and the folder exists

#### Scenario: the current project has none

- **WHEN** the current project is `personal`, which has no folder
- **THEN** `CLAUDE_CONFIG_DIR` is not set

### Requirement: A CLAUDE_CONFIG_DIR already set is kept when a session is prepared

When the environment a session is prepared from already holds a non-empty `CLAUDE_CONFIG_DIR`, wf SHALL leave it as it is, whatever the project's mapping says. `wf auth login` is the one command that sets the variable regardless.

#### Scenario: the user exported a folder of their own

- **WHEN** the environment has `CLAUDE_CONFIG_DIR=/somewhere/chosen` and the current project maps to another folder
- **THEN** the variable still holds `/somewhere/chosen`

### Requirement: wf auth status lists each project's account

`wf auth status` SHALL list the projects in order of name, marking the current one "(current)", each with its folder and "logged in" or "not set up", or "default (~/.claude)" when it has no folder. It SHALL then print "This shell:" with the shell's own `CLAUDE_CONFIG_DIR`, or that it is unset, and a hint naming `wf auth login <project>`. With no projects it SHALL print "No projects configured."

#### Scenario: no projects

- **WHEN** the config has no projects
- **THEN** the command prints "No projects configured." and nothing else

### Requirement: Logged in means the folder has been used by Claude Code

wf SHALL call a config folder "logged in" when it holds `.credentials.json`, `settings.json`, `history.jsonl` or `.claude.json`, and "not set up" otherwise. It SHALL NOT read the credential itself, so the word does not promise a login that is still valid.

#### Scenario: both shapes of a used folder

- **WHEN** an empty folder gets `.credentials.json`, and another empty folder gets `settings.json`
- **THEN** each counts as not set up before and as logged in after

### Requirement: wf auth set points a project at a folder

`wf auth set <project> [folder]` SHALL save the folder, with `~` expanded, as the project's `claude_config_dir` and print "<project> → <folder>". With no folder it SHALL use `~/.claude-<project name in lower case>`. When the folder does not look logged in it SHALL add a hint naming `wf auth login <project>`. For a name that is no project it SHALL print "Project '<name>' not found" and exit 1.

#### Scenario: a folder is saved

- **WHEN** the folder `~/.claude-personal` is set for project `personal`
- **THEN** the config file holds a `claude_config_dir` for `personal` that ends `/.claude-personal`

#### Scenario: the default folder

- **WHEN** no folder is given for project `Work`
- **THEN** the folder ends `/.claude-work`

#### Scenario: an unknown project

- **WHEN** the project is `ghost`
- **THEN** the command fails with "not found"

### Requirement: wf auth set --clear removes the mapping

`wf auth set <project> --clear` SHALL remove the project's `claude_config_dir` from the config and print "<project> now uses the default ~/.claude". The folder itself SHALL be left on disk.

#### Scenario: clearing work

- **WHEN** the mapping of project `work` is cleared
- **THEN** the config file has no `claude_config_dir` under `work`

### Requirement: wf auth login opens Claude Code on a project's account

`wf auth login [project]` SHALL run `claude` with `CLAUDE_CONFIG_DIR` set to the project's folder, for the project named, else the current one, replacing a value the shell already has. When the project has no folder it SHALL first save `~/.claude-<project name in lower case>` as its mapping and print "Created mapping: <project> → <folder>". It SHALL create the folder, and print that the person is to run `/login` inside, then `/status`, and exit.

#### Scenario: a project with no mapping yet

- **WHEN** `wf auth login work` is run and `work` has no `claude_config_dir`
- **THEN** `work` is mapped to `~/.claude-work`, the folder exists, and `claude` is started with `CLAUDE_CONFIG_DIR` set to it

#### Scenario: the shell points at another account

- **WHEN** the shell has `CLAUDE_CONFIG_DIR` set to another folder and `wf auth login work` is run
- **THEN** `claude` is started with `CLAUDE_CONFIG_DIR` set to `work`'s folder

### Requirement: wf auth login drops credentials that would outrank the login

For that launch, `wf auth login` SHALL remove `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN` and `CLAUDE_CODE_OAUTH_TOKEN` from the environment `claude` gets, so that the session is not signed in as a key's account.

#### Scenario: an API key is exported

- **WHEN** the shell has `ANTHROPIC_API_KEY` set and `wf auth login work` is run
- **THEN** `claude` is started without `ANTHROPIC_API_KEY`

### Requirement: wf auth login says how it ended

With no project named and no current project, `wf auth login` SHALL print "No project specified and no current project set." and exit 1. When `claude` is not on the path it SHALL print "'claude' is not on PATH." and exit 1. After `claude` exits it SHALL print "<project> is set up." when the folder looks logged in, else "<folder> still looks empty — did /login complete?".

#### Scenario: no project to log in

- **WHEN** `wf auth login` is run with no argument and no current project
- **THEN** it exits 1 and `claude` is not started

### Requirement: wf auth env prints the line that switches a shell

`wf auth env [project]` SHALL print `export CLAUDE_CONFIG_DIR=<folder>` for the project named, else the current one. When that project has no folder it SHALL print `unset CLAUDE_CONFIG_DIR`, so that `eval "$(wf auth env)"` moves a shell back to the default account.

#### Scenario: a project with a folder and one without

- **WHEN** the line is asked for `work`, which has a folder, and for `personal`, which has none
- **THEN** the first is `export CLAUDE_CONFIG_DIR=<work's folder>` and the second is `unset CLAUDE_CONFIG_DIR`

# ai-instructions-and-skills Specification

## Purpose
Lets a person give standing guidance to the AI sessions wf starts, scoped to everything, a project, a repository or one task. An instruction is text put at the top of a task's first message. A skill is a named piece of text that reaches a Claude session as a plugin, to be loaded when needed. `wf instruct` and `wf skill` keep both in the wf config. wf can also propose skills from procedures it saw repeated across captured sessions, which a person promotes, and it links the skills this repository ships into every Claude account.

## Requirements

### Requirement: Instructions are saved under one of four scopes

`wf instruct global <text>`, `wf instruct project <project> <text>`, `wf instruct repo <path> <text>` and `wf instruct task <KEY> <text>` SHALL save the text in `~/.wf/config.yaml` under `ai_instructions.global`, `ai_instructions.projects.<project>`, `ai_instructions.repos.<path>` or `ai_instructions.tasks.<KEY>`, and print which scope was set and the instruction.

#### Scenario: an instruction for one task

- **WHEN** the command is `wf instruct task PROJ-123 "Keep the public API unchanged"`
- **THEN** the config holds that text under `ai_instructions.tasks.PROJ-123`

### Requirement: A further instruction is added to the one already there

When the scope already has an instruction, the new text SHALL be added after it on a new line. The earlier text SHALL be kept.

#### Scenario: two global instructions

- **WHEN** `wf instruct global "Use tabs"` is followed by `wf instruct global "No new dependencies"`
- **THEN** `ai_instructions.global` is the two texts, one per line, in that order

### Requirement: An instruction can be cleared or edited in an editor

`--clear` SHALL remove the scope's instruction and print that it was cleared, or that there was none. `--edit` SHALL open the scope's current text in `$EDITOR` (`vi` when unset) and save what comes back with white space trimmed at both ends; an empty result SHALL print "Empty instructions, clearing..." and remove the instruction.

#### Scenario: clearing a repository's instruction that is not there

- **WHEN** `wf instruct repo <path> --clear` is run and no instruction is saved for that path
- **THEN** it prints "No instructions found for repo: <path>" and the config is unchanged

### Requirement: A command with no text says what it needs

With no text, `--edit` or `--clear`, `wf instruct global`, `repo` and `task` SHALL print "Please provide an instruction, --edit, or --clear" and save nothing. `wf instruct project` SHALL instead ask "Enter instruction for project <name>" and save the answer.

#### Scenario: global with nothing given

- **WHEN** the command is `wf instruct global`
- **THEN** the message is printed and the config is unchanged

### Requirement: wf instruct project takes the project first and falls back to the current one

The first argument of `wf instruct project` SHALL be the project and the second the text. With no argument the project SHALL be the current project. With no argument and no current project the command SHALL list the configured projects under "No current project set. Available projects:", or print "No projects configured.", and save nothing.

#### Scenario: no current project

- **WHEN** `wf instruct project` is run with no argument, no project is current and projects `a` and `b` are configured
- **THEN** it lists `a` and `b` and saves nothing

### Requirement: wf instruct list shows every instruction by scope

`wf instruct list` SHALL print the instructions under the headings "Global (cross-project)", "Project-level", "Repository-level" and "Task-level", leaving out a scope that has none, marking the current project "(current)" and naming each repository by its last path part and its path. With no instructions at all it SHALL print "No LLM instructions configured." and usage lines.

#### Scenario: nothing configured

- **WHEN** the config has no `ai_instructions`
- **THEN** the command prints "No LLM instructions configured." and the usage lines

### Requirement: The instructions that apply are put first in a task's context

A task's context SHALL start with `CUSTOM INSTRUCTIONS:` and the instructions that apply, numbered from 1 in this order: the global one, the one for the current project, the one saved for exactly the session's repository path, and the one saved for exactly the task's key. With none that apply the section SHALL be left out.

#### Scenario: a global and a task instruction

- **WHEN** a context is built for task `T-1` with a global instruction and one for `T-1`, and none for the project or repository
- **THEN** the context starts with `CUSTOM INSTRUCTIONS:`, then "1." with the global text and "2." with the task's

### Requirement: Skills are saved by name under one of four scopes

`wf skill global <name> <content>`, and `wf skill project <project>`, `wf skill repo <path>` and `wf skill task <KEY>` followed by `<name> <content>`, SHALL save the content in `~/.wf/config.yaml` under `ai_skills.global`, `ai_skills.projects.<project>`, `ai_skills.repos.<path>` or `ai_skills.tasks.<KEY>`, keyed by the name. A skill of that name there SHALL be replaced. Without both a name and content the command SHALL print "Please provide skill name and content, or use --list or --clear".

#### Scenario: a global skill is set twice

- **WHEN** `wf skill global deploy "Run the release script"` is followed by `wf skill global deploy "Run scripts/release.sh"`
- **THEN** `ai_skills.global.deploy` is the second text

### Requirement: A scope's skills can be listed or cleared

With `--list`, each of the four commands SHALL print the names of that scope's skills, each with the first 100 characters of its content, or that none are configured. With `--clear` it SHALL remove every skill of that scope (all global ones, or all those of the project, repository or task named) and say so; `--clear` wins over `--list`. `wf skill repo` and `wf skill task` with no argument SHALL print "Please provide repository path" or "Please provide task key".

#### Scenario: clearing a task's skills

- **WHEN** `wf skill task PROJ-123 --clear` is run and that task has two skills
- **THEN** `ai_skills.tasks` has no entry for `PROJ-123`

### Requirement: wf skill project falls back to the current project

With no argument, `wf skill project` SHALL act on the current project. With no argument and no current project it SHALL list the configured projects under "No current project set. Available projects:", or print "No projects configured.", and change nothing.

#### Scenario: listing the current project's skills

- **WHEN** `wf skill project --list` is run while project `web` is current
- **THEN** the skills under `ai_skills.projects.web` are listed

#### Scenario: no current project

- **WHEN** `wf skill project --list` is run, no project is current and projects `a` and `b` are configured
- **THEN** it lists `a` and `b` as available projects and prints no skills

### Requirement: wf skill list shows every skill by scope

`wf skill list` SHALL print the skills under the headings "Global (cross-project)", "Project-level", "Repository-level" and "Task-level", each skill with its name and the first 80 characters of its content, marking the current project "(current)". With no skills it SHALL print "No LLM skills configured." and usage lines.

#### Scenario: nothing configured

- **WHEN** the config has no `ai_skills`
- **THEN** the command prints "No LLM skills configured." and the usage lines

### Requirement: The skills that apply reach a Claude session as a plugin

For a Claude session on a task, wf SHALL write the skills that apply (global, the session's project, exactly the session's repository path, exactly the task's key) as a plugin in `<session folder>/claude-plugin` and pass it with `--plugin-dir`. `plugin.json` SHALL name it `workflow-skills`, version `1.0.0`, with skills in `./skills/`. With no skill that applies, or no task, no plugin SHALL be passed.

#### Scenario: a session whose task has one skill

- **WHEN** a Claude session starts on task `PAN-12` and one global skill is configured
- **THEN** claude is started with `--plugin-dir ~/.wf/tasks/pan-12/claude-plugin`

### Requirement: Each skill is one file in the plugin, and removed skills go

Each skill SHALL be the file `skills/<name>.md` in the plugin, the name in lower case with spaces and `/` turned to `-`. The file SHALL hold a header with `name: <name>` and `description: Workflow skill - <scope> scope` (`global`, `project`, `repo` or `task`), then the content. A `.md` file there for a skill no longer configured SHALL be deleted.

#### Scenario: a skill is taken out of the config

- **WHEN** a session starts after the skill `Deploy Prod` was removed and `lint` was kept
- **THEN** the plugin's `skills` folder holds `lint.md` and no `deploy-prod.md`

### Requirement: wf skill propose drafts skills from procedures seen in two or more sessions

`wf skill propose` SHALL give the configured provider up to 40 session summaries from the conversation store (`--task`, `-t`: that task's only) and ask for procedures carried out in at least two sessions, at most `--limit` (`-l`, default 5); only that many of the answer are read. Each one with a name and steps SHALL be written as a draft and printed with its path. With fewer than 2 summaries the provider SHALL NOT be called.

#### Scenario: one procedure with steps and one without

- **WHEN** two sessions are summarized and the provider returns "Deploy Prod" with two steps and "no steps" with none
- **THEN** one draft is written, named `deploy-prod`

#### Scenario: a single session

- **WHEN** the store holds one session summary
- **THEN** the provider is not called and no draft is written

### Requirement: wf skill propose says what it wrote, or that it found nothing

For each draft written, `wf skill propose` SHALL print its name and path, and then "Review, then 'wf skill promote <name>' to turn one on.". With no draft written it SHALL print "No new procedures found (needs 2+ summarized sessions and a provider)" and nothing else.

#### Scenario: nothing new

- **WHEN** the store holds one session summary and `wf skill propose` is run
- **THEN** it prints that no new procedures were found

### Requirement: A skill that already exists is not proposed again

The provider SHALL be told the names of the existing drafts and of every skill in `ai_skills` as "Skills that already exist". A returned procedure with one of those names SHALL be skipped.

#### Scenario: proposing a second time

- **WHEN** `deploy-prod` was drafted and the provider returns it again
- **THEN** no draft is written and the request held the line "- deploy-prod"

### Requirement: A draft is a Markdown file with a header and five sections

A draft SHALL be `~/.wf/skills/drafts/<name>.md`, its name in lower case with every run of other characters than letters and digits turned to `-`, at most 60 characters. Its header SHALL hold `name`, `description`, `status: draft`, `version: 1` and `proposed: <date>`. Its body SHALL hold the sections "When to use", "When not to use", "Steps" (numbered), "Verify" and "Evidence".

#### Scenario: the draft for Deploy Prod

- **WHEN** "Deploy Prod" is drafted with steps "build" and "push" and "a hotfix" as when not to use it
- **THEN** `deploy-prod.md` has `status: draft`, `version: 1`, "## When not to use" over "a hotfix", and "1. build" and "2. push"

### Requirement: A draft is mirrored as a note when publishing to NotesGraph is on

When `proxy.capture.notesgraph` has `enabled` true and a `workspace`, `wf skill propose` SHALL also create a note titled "Skill draft: <name>" in the folder `<current project, else unscoped> / ai / skills`, the draft's header shown as a list, link it under that folder's note, and print the note's id beside the draft. A failure to publish SHALL print a warning and SHALL NOT fail the command.

#### Scenario: publishing is off

- **WHEN** a draft is written and NotesGraph publishing is off
- **THEN** the draft's line has no note id

### Requirement: wf skill drafts lists the drafts and their status

`wf skill drafts` SHALL print each draft as "<name> [<status> v<version>]" and its description, or "No skill drafts. Run 'wf skill propose' to look for some." when there are none.

#### Scenario: no drafts

- **WHEN** the drafts folder holds no file
- **THEN** the command prints that there are no skill drafts

### Requirement: wf skill promote turns a draft into a configured skill

`wf skill promote <name>` SHALL save the draft's description and body as `ai_skills.global.<name>`, or with `--project` as `ai_skills.projects.<current project>.<name>` (globally when no project is current), and print "Promoted '<name>'" with "(global)" or "(project <name>)". The draft file SHALL stay, with `status: active`, its version raised by one and `promoted: <date>`. With no such draft it SHALL print "No draft named '<name>' in <folder>" and exit 1.

#### Scenario: promoted for a project

- **WHEN** the draft `deploy-prod` at version 1 is promoted for project `web`
- **THEN** `ai_skills.projects.web.deploy-prod` holds the draft's body with "## Steps", and the draft reads `status: active`, `version: 2`

#### Scenario: no such draft

- **WHEN** the draft `missing` is promoted
- **THEN** the command fails

### Requirement: wf skill export writes a draft as a SKILL.md

`wf skill export <name>` SHALL write `<dest>/<name>/SKILL.md`, with `--dest` defaulting to `.claude/skills`, holding a header of `name` and `description` and the draft's body, and print "Wrote <file>". With no such draft it SHALL print "No draft named '<name>'" and exit 1.

#### Scenario: exporting deploy-prod

- **WHEN** the draft `deploy-prod`, described as "ship to prod", is exported
- **THEN** the file starts with a header holding `name: deploy-prod` and `description: ship to prod`

### Requirement: wf skill usage counts how often each skill was loaded

`wf skill usage` SHALL count the `Skill` tool calls in the captured sessions of a SQLite conversation store, identical calls in one session counting once, by the skill's name without any `<plugin>:` prefix. It SHALL print the skills most loaded first, each configured skill that was never loaded with 0 and "(never loaded)", or "No skills configured or loaded yet." when there is nothing to show.

#### Scenario: a plugin skill loaded in one session

- **WHEN** a session holds one `Skill` call for `plugin:deploy-prod`
- **THEN** `deploy-prod` is counted once

### Requirement: wf skill install links the repository's skills into every Claude account

`wf skill install [names...]` SHALL link each folder of this repository's `claude/skills` that holds a `SKILL.md` or a `.claude-plugin/plugin.json` into `~/.claude/skills` and into `<folder>/skills` of every distinct `claude_config_dir` a project sets, making those folders if missing. With names it SHALL link only those. It SHALL print "Linked <name> → <path>" for each link made, and "No skills to install" when it found no skill at all.

#### Scenario: skills, a mod and a folder that is neither

- **WHEN** the source holds `alpha` and `beta` with a `SKILL.md`, `gamma` with only `.claude-plugin/plugin.json`, and `not-a-skill` with neither
- **THEN** `alpha`, `beta` and `gamma` are linked and `not-a-skill` is not

#### Scenario: two accounts

- **WHEN** projects `personal` and `again` share one `claude_config_dir`, `work` has another and `plain` has none
- **THEN** the skills are linked into `~/.claude/skills` and into each of the two account folders' `skills`, once each

#### Scenario: only the skills named

- **WHEN** the command is given the name `beta`
- **THEN** `beta` is linked and `alpha` is not

### Requirement: An install leaves its own links, repoints stale ones and spares other people's skills

A link that already points at the repository's skill SHALL be left and counted in "<n> already installed in <folder>". A link that points elsewhere SHALL be repointed. A real folder or file of the same name SHALL be left, with the warning "<name>: <path> exists and isn't ours (--force to replace it)", unless `--force` is given, which SHALL replace it with the link.

#### Scenario: installing twice

- **WHEN** the skills are installed and then installed again
- **THEN** the second run links nothing and reports `alpha` and `beta` as already installed

#### Scenario: someone else's skill

- **WHEN** the destination already holds a real folder `alpha` with its own `SKILL.md`
- **THEN** it is skipped and its file is unchanged; with `--force` it becomes a link to the repository's `alpha`

#### Scenario: a stale link

- **WHEN** the destination holds a link `alpha` that points somewhere else
- **THEN** it is repointed at the repository's `alpha`

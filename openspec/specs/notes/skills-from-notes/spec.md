# skills-from-notes Specification

## Purpose
A runbook is easier to keep as a NotesGraph note than as a file in a repo, but Claude Code loads skills from `SKILL.md` files. `wf skill from-notes` writes every note titled "Skill: <name>" as `<name>/SKILL.md` with the header Claude Code wants. The note stays the source: the file is rewritten when the note changes, and a check mode tells when a file and its note have drifted apart.

## Requirements

### Requirement: A skill note is a note titled Skill: and a name

`wf skill from-notes` SHALL find skill notes with one `keyword_search` for `Skill:` and SHALL keep a hit only when its title, white space at its ends aside, starts with `Skill:` in any case and gives a name that is not empty. Each note SHALL count once, and skills SHALL be handled in the order of their names.

#### Scenario: titles that are and are not skills

- **WHEN** the workspace has notes titled "Skill: Deploy to prod", "skill: Board loop", "Skills I want to learn" and "Skill:"
- **THEN** the skills are `board-loop` and `deploy-to-prod`, in that order

### Requirement: A skill's name is made from the note's title

The name SHALL be the title after `Skill:`, in lower case, with every run of characters other than `a`-`z` and `0`-`9` made one `-`, and no `-` at either end. A name over 64 characters SHALL be cut at the last `-` within its first 65 characters, or at 64 characters when it has none.

#### Scenario: punctuation and spaces

- **WHEN** the titles are "Skill: Deploy to prod!" and "skill:  Board / loop"
- **THEN** the names are `deploy-to-prod` and `board-loop`

#### Scenario: a long title

- **WHEN** the title is "Skill: Deploy the notes app to production and check the footer version twice"
- **THEN** the name is `deploy-the-notes-app-to-production-and-check-the-footer-version`

#### Scenario: one long word

- **WHEN** the title is "Skill: " and 80 `x`
- **THEN** the name is 64 `x`

### Requirement: Each skill is written to its own folder under the skills directory

A skill SHALL be written to `<dir>/<name>/SKILL.md`, in UTF-8, making the folder when needed. `<dir>` SHALL be `--dir` when given, else `.claude/skills` at the top of the git repository the command runs in, else `.claude/skills` under the current folder.

#### Scenario: inside a repository

- **WHEN** the command runs in the folder `a/b` of a git repository
- **THEN** the default directory is `.claude/skills` at the repository's top

#### Scenario: outside a repository

- **WHEN** the command runs in a folder that is in no git repository
- **THEN** the default directory is `.claude/skills` under that folder

### Requirement: The file holds a header, where it came from, and the note's text

The file SHALL be, in order: a `---` line, `name`, `description`, `when_to_use` and `paths` when the note gives them, a `---` line, the comment `<!-- From the NotesGraph note "<title>" (<docId>). Edit the note, then run `wf skill from-notes`; edits here are overwritten. -->`, an empty line, and the note's text, ending with one new line.

#### Scenario: a deploy runbook

- **WHEN** the note "Skill: Deploy to prod" with id `d-deploy` is written
- **THEN** the header is `name: deploy-to-prod` and a `description:` line, the text after it starts `<!-- From the NotesGraph note "Skill: Deploy to prod" (d-deploy).`, and the file ends with the note's last line

### Requirement: The note's text is written without what is not its own

The text SHALL be the note's markdown without the lines taken for the header, without white space at its ends and without its "Edited via MCP" stamp, its line ends written as `\n`.

#### Scenario: a line taken for the header

- **WHEN** the note is "Paths: src/**", an empty line and "Run it."
- **THEN** the text is "Run it."

### Requirement: Description, When to use and Paths lines set the header

A `Description:` line SHALL give the description in place of the first paragraph, a `When to use:` line SHALL become `when_to_use` in double quotes, and a `Paths:` line SHALL become `paths`, a list of its globs in double quotes, split at the commas outside braces and without backticks. `allowed-tools` SHALL NOT be written. NotesGraph's own exporter reads the same lines (`notes-graph: agents/skill-library`).

#### Scenario: Paths and When to use lines

- **WHEN** the note starts with "Paths: `db/**/*.sql`, src/*.{ts,tsx}" and "**When to use:** any schema change.", then the paragraph "Write the migration first."
- **THEN** the header has `when_to_use: "any schema change."` and `paths: ["db/**/*.sql", "src/*.{ts,tsx}"]`, the description is "Write the migration first.", and neither line is in the text

#### Scenario: a Description line

- **WHEN** the note holds "Some words." and then "**Description:** Use for <name>."
- **THEN** the description is "Use for [name]." and the text no longer holds that line

#### Scenario: an Allowed-tools line

- **WHEN** the note holds "Allowed-tools: Bash(rm:*)"
- **THEN** the header has only `name` and `description`, and the line stays in the text

### Requirement: A header line is the first one outside code that gives a value

The label SHALL match in any case, bold or not. The first such line outside a code fence that gives a value SHALL count and SHALL leave the note's text. A line with nothing after its label, or a `Paths:` line with white space inside an entry, SHALL stay as text.

#### Scenario: a Paths line that is prose

- **WHEN** the note holds "Paths: see the table below."
- **THEN** the header has no `paths` and the line stays in the text

#### Scenario: lines in a code fence

- **WHEN** `paths: src/**` stands only inside a code fence
- **THEN** the header has no `paths` and the fence is unchanged

### Requirement: The description and when_to_use share 1,536 characters

When the description and the `When to use:` text together pass 1,536 characters, `when_to_use` SHALL be cut at a word and end with `…`, so that the two hold at most 1,536.

#### Scenario: a long When to use line

- **WHEN** the first paragraph is 400 words of "word" and the `When to use:` line 400 words of "case"
- **THEN** `when_to_use` ends with `case…` and the two hold at most 1,536 characters

### Requirement: Without a Description line, the description is the first paragraph of prose

Without a `Description:` line, the description SHALL be the first block of the note left once the header's lines are out, blocks being separated by empty lines, that does not start with `#`, three backticks, `---`, `|` or `<!--`, with its white space made single spaces and a leading `- `, `* ` or `> ` taken off. A note with no such block SHALL get its own title as the description.

#### Scenario: a heading before the prose

- **WHEN** the note starts with `# Deploying to prod` and then the paragraph "Deploy the notes app to production: build, push, verify. Never on a Friday."
- **THEN** the description is that paragraph

### Requirement: The header's texts are plain, with placeholders in square brackets

In the description and `when_to_use`, a `<…>` that holds 1 to 41 characters, the first a letter, digit or `_` and none of them `<` or `>`, SHALL be written `[…]`. The text of a `Description:` or `When to use:` line SHALL also lose its inline markdown: links and images keep their label, and emphasis and code marks go.

#### Scenario: placeholders

- **WHEN** the paragraph is `Files "Skill: <name>" notes into <repo>/.claude/skills. a -> b`
- **THEN** the description is `Files "Skill: [name]" notes into [repo]/.claude/skills. a -> b`

### Requirement: A description is at most 1,024 characters, cut at a word

A description of up to 1,024 characters SHALL be written whole. A longer one SHALL be cut at the last space within its first 1,024 characters, lose any trailing space, `,`, `;` or `:`, and end with `…`.

#### Scenario: a paragraph of a few hundred characters

- **WHEN** the first paragraph is between 400 and 1,024 characters
- **THEN** the description is the whole paragraph

#### Scenario: a very long paragraph

- **WHEN** the first paragraph is 300 words of "word"
- **THEN** the description is at most 1,025 characters and ends with `…`

### Requirement: A description is quoted when YAML would misread it

The description SHALL be written in double quotes, with `\` and `"` escaped, when it is empty, starts with `-` or `?`, starts or ends with white space, or holds any of `:`, `#`, `"`, `'`, `[`, `]`, `{`, `}`, `&`, `*`, `!`, `|`, `>`, `%`, `@` or a backtick. Otherwise it SHALL be written bare.

#### Scenario: a description with a colon

- **WHEN** the description is "Deploy the notes app to production: build, push, verify. Never on a Friday."
- **THEN** the line is `description: "Deploy the notes app to production: build, push, verify. Never on a Friday."`

#### Scenario: a plain description

- **WHEN** the description is "Work the board top to bottom."
- **THEN** the line is `description: Work the board top to bottom.`

### Requirement: A file follows its note, and a file that matches is left alone

For each skill, a run SHALL create the file when there is none (`created`), rewrite it when its bytes differ from what the note gives (`updated`), and SHALL NOT write a file that already matches (`unchanged`).

#### Scenario: three runs

- **WHEN** the command runs on two skill notes, runs again, then runs after "Then stop." was added to the Board loop note
- **THEN** the first run reports both `created`, the second both `unchanged`, and the third `board-loop` `updated` and `deploy-to-prod` `unchanged`

### Requirement: A run reports each skill and a total

A run SHALL print one line per skill: `+` for created, `~` for updated or `=` for unchanged, the name padded to 24 characters, the status padded to 9, and the file's path. It SHALL then print "<n> skill(s), <written> written to <dir>" and exit 0.

#### Scenario: two new skills

- **WHEN** the command writes two skills into an empty directory
- **THEN** the first line starts `+ board-loop` and holds `created`, and the last line is "2 skill(s), 2 written to <dir>"

### Requirement: Names limit a run to those skills

With names as arguments, each given as a skill's name or a note's title, a run SHALL handle only those skills, with or without `--check`. A name with no skill note SHALL fail the run before anything is written: it SHALL print `❌ no note titled "Skill: …" for: ` and the missing names, sorted and separated by `, `, and exit 1.

#### Scenario: one skill by title

- **WHEN** the run is limited to "Deploy to prod"
- **THEN** only `deploy-to-prod` is written and no `board-loop` folder is made

#### Scenario: a misspelt name

- **WHEN** the run is limited to `deploy-to-prd`
- **THEN** it fails with a message that holds `deploy-to-prd`

### Requirement: --list shows the skill notes and writes nothing

With `--list` the command SHALL print one line per skill note: the name padded to 24 characters, a space, the note's title, two spaces, and its id in round brackets, and SHALL write no file. With no skill note it SHALL print `No notes titled "Skill: <name>" in the workspace.` It SHALL exit 0 either way. Names and `--check` given beside `--list` SHALL have no effect.

#### Scenario: two skill notes

- **WHEN** `--list` runs on the two skill notes
- **THEN** the output is `board-loop               skill: Board loop  (d-loop)` and `deploy-to-prod           Skill: Deploy to prod  (d-deploy)`

### Requirement: --check compares files with their notes and writes nothing

With `--check` the command SHALL write no file. It SHALL print a line for each file that is not there (`-`, `missing`) or whose bytes differ from what its note gives (`~`, `stale`), and none for a file that matches. When every file matches and there is no orphan it SHALL print "<n> skill(s) match their notes" and exit 0; otherwise it SHALL exit 1.

#### Scenario: nothing written yet

- **WHEN** `--check` runs on two skill notes and an empty directory
- **THEN** it prints `- board-loop               missing   <path>` and the same for `deploy-to-prod`, exits 1, and the directory is still empty

#### Scenario: files that match

- **WHEN** `--check` runs after a plain run
- **THEN** the only output is "2 skill(s) match their notes" and the exit code is 0

#### Scenario: a file edited by hand

- **WHEN** "One more line." is added to `deploy-to-prod/SKILL.md` and `--check` runs
- **THEN** it prints `~ deploy-to-prod           stale     <path>`, exits 1, and leaves the added line in the file

### Requirement: A failed check says what differs and what to do

A failed check SHALL end with one line: "<d> of <n> skill(s) differ from their notes" when files differ, "<o> orphan(s) whose note is gone or renamed" when there are orphans, joined by `; ` when both, then the fix: "Run `wf skill from-notes` to rewrite them" for differences and "Delete them by hand" for orphans alone, or "delete the orphans by hand" after the first.

#### Scenario: only orphans left

- **WHEN** every skill file matches its note and two orphans remain
- **THEN** the last line is "2 orphan(s) whose note is gone or renamed. Delete them by hand."

#### Scenario: files that differ

- **WHEN** two files are missing
- **THEN** the last line names `wf skill from-notes`

### Requirement: A file whose note is gone or renamed is reported as an orphan

A run without names SHALL look at each `<dir>/*/SKILL.md` that has the "From the NotesGraph note" comment at the start of a line, and SHALL report it, after the skills' lines, as `!`, the folder's name padded to 24 characters, `orphan` padded to 9 and the path, when no skill note has both that comment's id and the folder's name. A file without the comment, or one that cannot be read, SHALL be ignored. A run with names SHALL NOT look for orphans.

#### Scenario: one note renamed, one deleted, one skill written by hand

- **WHEN** "skill: Board loop" is retitled "Skill: Card loop", the deploy note is deleted, and a `hand-written/SKILL.md` with no comment exists
- **THEN** a check lists `! board-loop               orphan    <path>` and the same for `deploy-to-prod`, exits 1, and no line names `hand-written`

### Requirement: An orphan is never deleted

wf SHALL NOT delete or rewrite an orphan. A plain run that found orphans SHALL print, as its last line, "<o> orphan(s): written from a note that is gone or renamed. Nothing deletes them; delete them by hand." and SHALL still exit 0.

#### Scenario: a plain run after the rename

- **WHEN** a plain run follows the rename of "skill: Board loop" to "Skill: Card loop"
- **THEN** it writes `card-loop/SKILL.md`, lists `board-loop` as an orphan, leaves `board-loop/SKILL.md` in place, exits 0, and its last line says to delete the orphans

### Requirement: A note is looked up by its title before its file is called an orphan

Before reporting an orphan, wf SHALL run a `keyword_search` for the title in the file's comment, and SHALL NOT report the file when a hit has the comment's id and a skill title whose name is the folder's name.

#### Scenario: a note the first search missed

- **WHEN** a file's note was not among the hits for `Skill:` and a search for its own title finds it, with the same id and name
- **THEN** the file is not reported as an orphan

### Requirement: A workspace with no skill notes is said, not failed

When a run that is not `--list` finds no skill note and no orphan, it SHALL print `No notes titled "Skill: <name>" in the workspace. Title a note that way and run this again.` and exit 0, with or without `--check`. With no skill note but with orphans, it SHALL report the orphans as any run does.

#### Scenario: an empty workspace

- **WHEN** the command runs on a workspace with no notes
- **THEN** the output holds "Title a note that way" and the exit code is 0

### Requirement: A NotesGraph failure ends the run with exit code 1

When NotesGraph cannot be reached, refuses the call, or no workspace or token is configured, the command SHALL print `❌ <reason>` and exit 1, with or without `--list` or `--check`.

#### Scenario: NotesGraph is down

- **WHEN** the search fails with "NotesGraph unreachable"
- **THEN** the output is `❌ NotesGraph unreachable`, the exit code is 1, and nothing is written

### Requirement: Skill notes are read from the configured workspace

The command SHALL read notes from the workspace in `deploy.notesgraph.workspace`, at `deploy.notesgraph.url` (else the hosted NotesGraph app), with the token saved by `wf deploy notes-login`. It SHALL NOT use `NOTESGRAPH_WORKSPACE`, `NOTESGRAPH_URL` or `NOTESGRAPH_TOKEN`.

#### Scenario: no workspace in the config

- **WHEN** the config has no `deploy.notesgraph.workspace`
- **THEN** the command prints `❌ No NotesGraph workspace configured. Set deploy.notesgraph.workspace, then 'wf deploy notes-login <token>'.` and exits 1

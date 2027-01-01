# debt-ledger Specification

## Purpose
`wf debt` keeps a repo's deliberate shortcuts where they are seen. It finds every `shortcut:`, `TODO`, `FIXME` and `HACK` comment in the code and writes them into one NotesGraph note, one task per marker, so they show on the task board and "later" does not become "never". A marker that names no condition for coming back to it is tagged so it stands out.

## Requirements

### Requirement: wf debt scans the whole git repository that holds the path

`wf debt [PATH]` SHALL scan the git repository that holds `PATH` (default: the current folder), from its top folder, wherever in it the path points. When the path is in no git repository it SHALL print `❌ <path> is not in a git repo` and exit 1.

#### Scenario: a folder outside any repository

- **WHEN** `wf debt` runs in a folder that is in no git repository
- **THEN** it prints "is not in a git repo" and exits 1

### Requirement: A marker is a comment that opens with shortcut:, TODO, FIXME or HACK

A line SHALL hold a marker when one of `#`, `//`, `/*`, `--`, `<!--` or `*` is followed, with only white space between, by `shortcut:` in lower case or by the whole word `TODO`, `FIXME` or `HACK` in upper case. Those words elsewhere on a line, or in another case, SHALL NOT count. A line SHALL give at most one marker, the first on it. The marker's kind SHALL be `shortcut`, `todo`, `fixme` or `hack`.

#### Scenario: comments and a string

- **WHEN** `app.py` holds `x = 1  # shortcut: in-memory cache, move to redis when there are 2 workers`, then `# TODO: handle unicode`, then `label = 'TODO list'`, and `web/a.ts` holds `// FIXME(someone): flaky once the socket drops`
- **THEN** the markers are `app.py` line 1 (`shortcut`), `app.py` line 2 (`todo`) and `web/a.ts` line 1 (`fixme`)

### Requirement: Markers are looked for in tracked text files, except some kinds of file

wf SHALL look for markers with `git grep` in the repository's tracked files, leaving out binary files and files whose name ends in `.md`, `.lock`, `.map`, `.svg` or `.json`.

#### Scenario: a TODO in a README

- **WHEN** `README.md` holds `- TODO: write docs`
- **THEN** it is not a marker

### Requirement: A marker's text is the rest of the comment, at most 160 characters

The text SHALL be what follows the marker word, after an optional `(…)` and an optional `:`, with white space and any trailing `*`, `/`, `-` and `>` taken off its ends. A text over 160 characters SHALL be cut to 159 and end with `…`.

#### Scenario: a plain TODO

- **WHEN** the line is `# TODO: handle unicode`
- **THEN** the text is `handle unicode`

#### Scenario: a name in brackets

- **WHEN** the line is `// FIXME(someone): flaky once the socket drops`
- **THEN** the text is `flaky once the socket drops`

### Requirement: A marker that names no condition is tagged #no-trigger

A marker SHALL count as naming a condition when its text holds one of the words `when`, `once`, `until`, `after`, `before`, `if` or `unless` in any case, or `<` or `>` (with or without `=`) followed by a digit, with or without white space between. Any other marker's task SHALL end with `#no-trigger`.

#### Scenario: with and without a condition

- **WHEN** the texts are "in-memory cache, move to redis when there are 2 workers", "flaky once the socket drops" and "handle unicode"
- **THEN** the first two name a condition and the third is tagged `#no-trigger`

### Requirement: The ledger is one note named after the repository

The note SHALL be titled `<repo> shortcut ledger`, where `<repo>` is the name of the folder that holds the repository's shared git folder, so every worktree of a repository writes the same note. For a bare repository a trailing `.git` SHALL be left off the name.

#### Scenario: a repository in the folder myrepo

- **WHEN** `wf debt` runs in the repository folder `myrepo`
- **THEN** the note is titled `myrepo shortcut ledger`

### Requirement: Each marker is one task line

The note SHALL hold one line per marker, in the order `git grep` gives them: `- <status> ` then the path and line number in backticks as `<path>:<line>`, the marker's text (its kind when it has no text), `#<tag>` and `#project:<project>`. `<tag>` SHALL be `--tag` (default `work`). `<project>` SHALL be the repository's name in lower case with each run of characters other than `a`-`z`, `0`-`9` and `-` made one `-`, and no `-` at its ends. A new marker's status SHALL be `[ ]`.

#### Scenario: a TODO with no condition

- **WHEN** the marker is `handle unicode` at `app.py` line 2 and the tags are `#work #project:x`
- **THEN** its line is ``- [ ] `app.py:2` handle unicode #work #project:x #no-trigger``

### Requirement: The note opens by saying what it is

The note SHALL start with a paragraph that says it lists the code's deliberate shortcuts and TODOs, that `wf debt` writes it from the code, that a removed marker drops off, that a status set in the note stays, and what `#no-trigger` means, then an empty line. With no marker the paragraph SHALL be followed by "No markers found."

#### Scenario: a repository with no markers

- **WHEN** `wf debt` finds no marker
- **THEN** the note holds the opening paragraph and "No markers found."

### Requirement: The note is written again from the code on every run

Each run SHALL replace the note's whole text with what the code holds now, so a marker that was removed from the code is no longer in the note, and anything else written in the note is lost.

#### Scenario: a second run

- **WHEN** `wf debt` runs on a repository whose ledger note exists
- **THEN** the note is written with `update_document`

### Requirement: A status set in the note is kept while its marker stays

When the note already has a task line for a marker, the new line SHALL keep that line's status: `[ ]`, `[x]`, `[X]`, `[-]`, or a word of two or more characters that starts with a capital letter and holds only capital letters and `-`. A line SHALL be matched to a marker by its path and text, not by its line number.

#### Scenario: a marker that moved down

- **WHEN** the note has ``- [-] `app.py:2` handle unicode …`` and the marker is now at line 5
- **THEN** the new line is ``- [-] `app.py:5` handle unicode …``

### Requirement: A note line's text is what stands before its first tag

To match a note's line to a marker, wf SHALL read the line's path from the backticks, without the line number, and its text as what follows the backticks up to the first ` #`. A marker whose path and text equal no line's SHALL get the status `[ ]`, and markers of one file with the same text SHALL get the same status.

#### Scenario: a text that holds a tag of its own

- **WHEN** a marker's text is "see #12 first" and its line in the note was set to `[x]`
- **THEN** the next run writes the line with `[ ]`

#### Scenario: a marker with no text

- **WHEN** a marker has no text, so its line shows its kind `todo`, and that line was set to `[x]`
- **THEN** the next run writes the line with `[ ]`

### Requirement: The note is updated when it exists and created when it does not

wf SHALL look for a note with the ledger's exact title, case and spacing aside. When there is one it SHALL read it with `read_document`, then call `update_document` with its `docId`, the new `content` and `agent` `wf debt`. When there is none it SHALL call `create_document` with the `title`, the `content` and the same `agent`.

#### Scenario: the first run and the second

- **WHEN** `wf debt` runs twice on a repository with no ledger note
- **THEN** the first run calls `create_document` and the second ends with `update_document`

### Requirement: --under files a new ledger under another note

With `--under <title>`, a ledger that was just created SHALL be linked under the note with that exact title, by `link_document` with that note as `parentDocId`. When no note has that title, wf SHALL print `⚠️  no note titled "<title>" to file the ledger under` and still exit 0. `--under` SHALL have no effect on a ledger that already exists.

#### Scenario: a new ledger under Parent

- **WHEN** `wf debt --under Parent` runs and the note "Parent" exists
- **THEN** the calls are `create_document` then `link_document`

### Requirement: --dry-run prints the ledger and writes nothing

With `--dry-run`, wf SHALL print the ledger's text with every status `[ ]`, then "<n> marker(s), <m> with no trigger; nothing written.", and exit 0. It SHALL NOT connect to NotesGraph.

#### Scenario: a dry run with no NotesGraph set up

- **WHEN** `wf debt --dry-run` runs on a machine with no NotesGraph workspace configured
- **THEN** the ledger is printed and the exit code is 0

### Requirement: A run ends by saying how many markers went where

After writing the note, wf SHALL print `<n> marker(s), <m> with no trigger → "<title>"` and exit 0. When NotesGraph cannot be reached or refuses a call, it SHALL print `❌ <reason>` and exit 1.

#### Scenario: a note written

- **WHEN** `wf debt` writes the ledger for a repository with three markers, one of them with no condition
- **THEN** the exit code is 0 and the last line starts "3 marker(s), 1 with no trigger"

### Requirement: The ledger is written to the configured workspace

The note SHALL be written to the workspace in `deploy.notesgraph.workspace`, at `deploy.notesgraph.url` (else the hosted NotesGraph app), with the token saved by `wf deploy notes-login`. With no workspace configured, a run that is not a dry run SHALL print `❌ No NotesGraph workspace configured. Set deploy.notesgraph.workspace, then 'wf deploy notes-login <token>'.` and exit 1.

#### Scenario: no workspace in the config

- **WHEN** `wf debt` runs without `--dry-run` and the config has no `deploy.notesgraph.workspace`
- **THEN** it prints a line that names `deploy.notesgraph.workspace` and exits 1

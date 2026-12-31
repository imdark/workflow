# debt-ledger: sources

## Code

- `workflow/debt_ledger.py`: what a marker is (`MARKER`, `find_markers`), the condition words (`TRIGGER`), the note's text and kept statuses (`render_ledger`, `_statuses`, `TASK_LINE`), the repository's name and the note's title (`repo_name`, `ledger_title`), and the command's messages and exit codes (`run_debt`).
- `workflow/cli.py`: the `wf debt` command and its options (`--tag`, `--under`, `--dry-run`).
- `workflow/deploy/notes.py`: `upsert_note`, which updates the note by title or creates it and links it under another, and `reader_from_config`.

## Tests

- `tests/test_debt_ledger.py`: which lines are markers, which name a condition, a status kept when its marker moves, and create-then-update with `--under`.

## Related specs

- `notes/notes-cli`: the MCP client, exact-title lookup and its errors.
- `runner/device-registry`: `wf deploy notes-login`.
- `setup/install-and-config`: the `deploy.notesgraph` keys.
- `memory/learn-from-runs`: the other writer that uses `upsert_note`.
- `notes-graph: mcp/mcp-write`: `update_document`, `create_document` and `link_document`.
- `notes-graph: mcp/mcp-read-and-search`: `keyword_search` and `read_document`, which find and read the ledger note.
- `notes-graph: mcp/mcp-server`: the endpoint, the secret check and what a limited agent run may change.
- `notes-graph: platform/access-tokens`: the token.
- `notes-graph: notes/task-lines`: how a `- [ ]` line with tags shows as a task.
- `notes-graph: notes/projects-and-boards`: the board that groups tasks by `#project:`.

## Requirements with no test

- wf debt scans the whole git repository that holds the path: the message outside a repository, and a path below the top folder.
- A marker is a comment that opens with shortcut:, TODO, FIXME or HACK: `HACK`, the comment signs other than `#` and `//`, and two markers on one line.
- Markers are looked for in tracked text files, except some kinds of file: only `.md` is tested.
- A marker's text is the rest of the comment, at most 160 characters: the cut, and the trailing characters taken off.
- A marker that names no condition is tagged #no-trigger: `<` or `>` with a digit, and the words other than `when` and `once`.
- The ledger is one note named after the repository: a worktree and a bare repository.
- Each marker is one task line: `--tag`, the project tag's spelling, and a marker with no text.
- The note opens by saying what it is.
- A status set in the note is kept while its marker stays: statuses other than `[-]`.
- A note line's text is what stands before its first tag.
- --under files a new ledger under another note: the warning, and a ledger that already exists.
- --dry-run prints the ledger and writes nothing.
- A run ends by saying how many markers went where.
- The ledger is written to the configured workspace.

## Open questions

- The list of file endings to skip holds `.min.js`, but only a name's last ending is compared, so `app.min.js` is scanned as a `.js` file. Should minified files be skipped?
- A status set on a marker with no text, or on one whose text holds ` #` (for example "see #12"), goes back to `[ ]` on the next run, and two markers in one file with the same text share one status. The spec states this as built. Is any of it wanted?
- `--tag` is described in its help as "work or personal" but any word is taken. Should other words be refused?
- A path with a `:` in it is split at the wrong place when `git grep`'s output is read, and the marker is dropped or given a wrong path. Should the output be read another way?
- Mismatch with `notes-graph: mcp/mcp-write`: only a plain `[ ]` or `[x]` comes back from NotesGraph as wf reads it. A status set in the app or with `update_task` comes back as a checkbox and then the status (``- [ ] [-] `path:line` …``), and a line written as `- [-] …` or `- BLOCKED …` comes back as a `* ` bullet; wf matches neither, so the next run writes the line with `[ ]` and the status is lost.
- Each run replaces the whole note, so anything a person wrote in it besides a status is lost. Is that wanted, or should text outside the task lines stay?
- When `create_document` answers no id and the new note is not yet found by its title, `--under` files nothing and says nothing. Should it warn?
- Mismatch with `notes-graph: mcp/mcp-write`: a marker's text goes into the note's markdown as it is, and NotesGraph refuses the whole write when one marker holds an HTML element such as `<div>` or text that looks like a secret, or when the ledger is over 200,000 bytes or 2,000 blocks. Should the text be escaped or put in backticks?
- Mismatch with `notes-graph: mcp/mcp-write`: the ledger is rewritten with no `baseRevision` and the `warning` is not shown, so a status set between wf's read and its write is lost without a word.
- Mismatch with `notes-graph: mcp/mcp-read-and-search`: the ledger is found by `keyword_search`, which returns at most 20 hits from an index filled in the background, so a ledger made a moment ago or crowded out by other notes is missed and a second one is made.
- Mismatch with `notes-graph: mcp/mcp-server`: in an agent run limited to its own notes, an existing ledger is not the run's, so the update is refused and `wf debt` fails.

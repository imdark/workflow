# skills-from-notes: sources

## Code

- `workflow/notes_skills.py`: finding skill notes (`list_skill_notes`, `is_skill_title`), the name (`skill_name`), the description (`description_of`, `_yaml_text`), the lines read into the header (`_field_line`, `_take_field`, `_read_paths`, `_plain`), the file (`render_skill`), writing and comparing (`sync_skills`), orphans (`written_from`, `find_orphans`), the default directory (`default_skills_dir`) and the command's output and exit codes (`run_from_notes`).
- `workflow/cli.py`: the `wf skill from-notes` command and its options (`--dir`, `--list`, `--check`).
- `workflow/deploy/notes.py`: the MCP client (`search`, `read`, which drops the edit stamp) and `reader_from_config`.

## Tests

- `tests/test_notes_skills.py`: names, descriptions, the `Description:`, `When to use:` and `Paths:` lines, the file's text, the three statuses, named runs, `--list`, `--check`, orphans, the default directory, and the messages for an empty workspace and for NotesGraph being down.

## Related specs

- `notes/notes-cli`: the MCP client, its errors and the edit stamp it drops.
- `sessions/ai-instructions-and-skills`: the other `wf skill` commands, and how skills reach a session.
- `safety/repo-trust-limits`: what a run takes from a repo's `.claude/skills`.
- `safety/push-guard`: when a pushed skill file is asked about.
- `memory/learn-from-runs`: an accepted skill proposal tells the user to write a "Skill: <name>" note and run this command.
- `runner/device-registry`: `wf deploy notes-login`.
- `setup/install-and-config`: the `deploy.notesgraph` keys of `~/.wf/config.yaml`.
- `notes-graph: agents/skill-library`: the other exporter of skill notes (`skill-notes.ts`), with the same rules for the header's lines.
- `notes-graph: mcp/mcp-read-and-search`: `keyword_search` and `read_document`.
- `notes-graph: mcp/mcp-server`: the endpoint and the untrusted wrapping.
- `notes-graph: platform/access-tokens`: the token.

## Requirements with no test

- A description is quoted when YAML would misread it: only a colon and a plain sentence are tested.
- Without a Description line, the description is the first paragraph of prose: the blocks that are passed over other than a heading, the leading `- `, `* ` or `> `, and the title as the description through the file.
- Names limit a run to those skills: the `❌` line and exit code through the command, and a named run with `--check`.
- --list shows the skill notes and writes nothing: the line for no skill note, and names or `--check` beside `--list`.
- A failed check says what differs and what to do: the line for differences and orphans together.
- A file whose note is gone or renamed is reported as an orphan: a file that cannot be read, and that a run with names does not look.
- A note is looked up by its title before its file is called an orphan.
- A workspace with no skill notes is said, not failed: `--check`, and orphans with no skill note.
- A NotesGraph failure ends the run with exit code 1: no workspace, no token, and a refused call.
- Skill notes are read from the configured workspace.
- Each skill is written to its own folder under the skills directory: `--dir` through the command.

## Open questions

- Two notes whose titles give the same name (for example "Skill: Board loop" and "Skill: board-loop") are both written to the same file in one run, so the file flips between them and each run reports it `created` or `updated`. Nothing warns about it. With names given, the later of the two is used. Should the run refuse, or warn?
- Mismatch with `notes-graph: mcp/mcp-read-and-search`: one `keyword_search` has to return every skill note, but NotesGraph returns its 20 best hits and has no next page, so with more matching notes some skills are not written and nothing says so; a file already there is only saved from being called an orphan by the second lookup. Should the notes be listed another way?
- A first paragraph that is a numbered list item ("1. …") is taken as the description with its number, while `- `, `* ` and `> ` are taken off. Wanted?

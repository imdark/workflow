# journal-tasks: sources

## Code

- `workflow/journal.py`: the line (`task_line`), the heading (`journal_heading`, `_session_repo`), adding it to the day's page (`record_task`, `record_created_task`), the statuses and their order (`LINE_STATUSES`), finding a task's lines (`find_task_lines`, `_is_task_line`), moving them (`mark_task`, `follow`, `line_agent`), and `insert_task`, which lays out a new page.
- `workflow/cli.py`: `wf task create` (`--journal/--no-journal`, `--repo`, `--start`, `--quiet`) with `_journal_task` and `_start_filed_task`, and `_journal_follow` as `wf start` and `wf done` call it.
- `workflow/cli_deploy.py`: `_follow_journal`, called by `wf deploy cloud` for each task it moves to Merged, Deployed or Done.
- `workflow/run_origin.py`: the run a command works for (`current`), the "from run" link (`journal_suffix`, `short_title`) and the 48 character cut.
- `workflow/cli_notes.py`: `reader_from_env`, which picks the workspace.
- `workflow/deploy/notes.py`: `upsert_note`, used to create a page titled with the date, and `_json_objects`.
- `workflow/projects.py`: `PROJECT_ENV` (`WF_PROJECT`) and the project's repositories.

## Tests

- `tests/test_task_create.py`: `wf task create` with a fake workspace: when the line is written, the heading, `--repo`, the run link, `--start`, `ensure_journal`, `append_to_section`, the fallbacks and the warnings.
- `tests/test_journal_follow.py`: which lines move, the order of statuses, the note, searching again, and failures as warnings.
- `tests/test_journal.py`: the line's text, and `insert_task` on new and existing pages.
- `tests/test_notes_wrapped.py`: a task line found in an answer wrapped in untrusted tags.
- `tests/conftest.py`: clears `WF_PROJECT` so tests of `wf start` and `wf done` do not write to a real journal.

## Related specs

- `tasks/task-management`: `wf task create` itself: the backend, the key it prints, `--quiet`, and how `--repo` picks the project.
- `branches/task-start`: `wf start`, and how it reads `#repo:<name>` from a task.
- `shipping/shipping-stages`: the stages Committed, Merged, Deployed and Done that the line follows.
- `shipping/cloud-deploy`: `wf deploy cloud`.
- `shipping/pull-requests-and-ci`: the PR whose link goes in the note.
- `sessions/ai-session-launch`: `wf ai`, which sets `WF_PROJECT`.
- `runner/agent-job-runner`: `NOTESGRAPH_RUN`, `NOTESGRAPH_RUN_URL` and `NOTESGRAPH_RUN_TITLE` in an agent run.
- `tools/wf-tools-mcp`: the `create_task` tool, which runs `wf task create`.
- `notes/notes-cli`: the MCP client, the workspace it uses and its errors.
- `notes-graph: notes/journal`: the day's page, its outline, and `ensure_journal`.
- `notes-graph: notes/task-lines`: a task line's statuses and what `update_task` does to a line.
- `notes-graph: mcp/mcp-write`: `append_to_section`, `update_task` and `create_document`.
- `notes-graph: mcp/mcp-read-and-search`: `search_blocks`, and the `keyword_search` that finds a page titled with the date.
- `notes-graph: mcp/mcp-server`: the endpoint, the run header and what a limited agent run may change.
- `notes-graph: platform/access-tokens`: the token.

## Requirements with no test

- The journal is in the workspace that wf notes uses: the tests replace the client.
- The heading is the NotesGraph project of the task's repo: `notesgraph_project`, a worktree, `default_repo`, the first configured repo, the project's name and `Inbox`.
- A server without ensure_journal gets a page titled with the date: the existing page titled with the date, and the `agent` on `create_document`.
- The line follows wf start, wf done and wf deploy cloud inside a wf session: that the three commands make the call.
- wf start and wf done say which line moved.
- A line added a moment ago is looked for again: the 2 second wait, and which command uses how many tries.
- A line that cannot be marked never fails the command: which stream each command prints the warning on.
- task create --start marks the new line in progress: the warning on failure, and marking when no line was added.
- A move is one update_task call per line: `agent` `wf` outside a session.

## Open questions

- `insert_task` knows how to place a line in an existing page (in place of the section's empty to-do, before its first subheading, a missing heading before `## Inbox`), and `tests/test_journal.py` tests that. wf only calls it for a page that does not exist yet; on an existing page the placement is the server's `append_to_section`. Is the rest kept to mirror the server, or is it dead?
- The search asks for 20 blocks. A key that more than 20 blocks mention may not have its line among them, and then nothing moves and nothing is said. Should wf ask for more, or say so?
- Every list item in the workspace that opens with the key moves, not only the one in a day's note, and a plain bullet with no status moves too. The code says "across the workspace"; is that wanted for a line the user wrote elsewhere?
- `wf task create --start` marks the line even when no line was added (outside a session, without `--journal`): it searches three times, 2 seconds apart, and warns when NotesGraph is not set up. Should it skip the search then?
- `wf deploy cloud` prints nothing when a line moves, and prints a failed marking on stdout, while `wf start` and `wf done` print "Journal: <key> marked <status>" and warn on stderr. Is the difference wanted?
- A new page titled with the date is made through `upsert_note`, which looks the title up again and would write the page with `update_document` if it appeared in between. That is the one path that could rewrite an existing page. Should it be closed?
- `wf done` marks the line `committed` whenever a PR was opened, also when the task itself was not moved to Committed in its backend. Should the line wait for the task?
- Mismatch with `notes-graph: mcp/mcp-server`: in an agent run limited to its own task, `update_task` is refused on a journal line the run did not file or start from. wf stops at the first refusal and warns, so the line, and any other line of the task after it, does not follow the task.
- Mismatch with `notes-graph: mcp/mcp-read-and-search`: on a server without `ensure_journal`, the page is looked up by its date title among at most 20 `keyword_search` hits from an index filled in the background, so a page made a moment ago can be missed and a second one made.

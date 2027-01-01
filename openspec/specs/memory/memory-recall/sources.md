# memory-recall: sources

## Code

- `workflow/recall.py`: the block for the prompt (`memory_block`), fact and conversation search (`search_facts`, `search_conversations`), read counts (`record_usage`, `fact_id`), the fallback to `summary.md` (`_legacy_summary`).
- `workflow/ai_context.py`: where the block goes into the task prompt (`build_context`).
- `workflow/mcp.py`: the `search_task_facts` and `search_past_conversations` tools that call the searches.
- `workflow/git_facts.py`: facts from history: the repository key (`repo_key`), the branch read (`history_ref`), changes (`history`, `merged_prs`), what the provider is shown (`render_change`, `_batches`), the answer (`_parse_reply`), a pass and its read state (`import_history`).
- `workflow/pr.py`: the `gh` call that lists merged pull requests (`gh`, `_json`).
- `workflow/mem_import.py`: reading Claude Code transcripts (`transcript_files`, `parse_transcript`, `task_key_from_branch`, `import_transcripts`).
- `workflow/memory.py`: the task's memory folder (`save_session`, `save_summary`, `save_meta`).
- `workflow/cli_proxy.py`: `wf mem import` (and `--git`, `_import_git`) and `wf mem usage`.
- `workflow/cli.py`: `wf summarize`, and the saving of a `wf ai` session's transcript.
- `workflow/ai.py`: the same saving for a session started from the TUI or an action (`launch_ai_session`).
- `workflow/deploy/jobs.py`: the same saving for an agent run (`_save_session`).
- `workflow/ladder.py`: the provider call, the fact parser and the text comparison that recall and the git import share.
- `docs/CONVERSATION_CAPTURE.md`: the user guide: "Facts from git history".

## Tests

- `tests/test_recall.py`: the block, its limits and fallbacks, fact and conversation search, read counts, facts from other tasks of the project.
- `tests/test_git_facts.py`: the repository key, changes from history, what a change looks like, passes, answers, batches, search of repository facts, the command's options.
- `tests/test_mem_import.py`: the task key from a branch, reading a transcript, importing twice, the task filter.

## Related specs

- `memory/memory-ladder`: makes the briefing and the facts that are read here, and runs the provider call.
- `memory/conversation-stores`: where summaries, facts and turns are kept, and how two turns are judged the same.
- `memory/conversation-capture`: how a request is split into turns, which the transcript import reuses.
- `tools/wf-tools-mcp`: the `search_task_facts` and `search_past_conversations` tools as an agent sees them.
- `sessions/ai-session-launch`: `wf ai` and the rest of the task prompt.
- `runner/agent-job-runner`: agent runs, whose log is saved into the task's memory folder.
- `shipping/pull-requests-and-ci`: the `gh` calls wf makes.
- `tasks/project-resolution`: which project is current, and a project's repositories.

## Requirements with no test

- A task's memory goes into the session prompt as one block: the heading in the prompt.
- The block leads with the briefing, or failing that with earlier summaries: the 4,000 character cut of the briefing.
- The block carries decisions from the project's other tasks: the limits of 10 tasks and 1,200 characters.
- Memory that cannot be read never stops a session from starting: the warning.
- A fact search matches every word of the query: a search with no task.
- A conversation search returns short snippets: the `when` field and the default of 10.
- wf mem usage shows how often each fact was read.
- wf mem import reads Claude Code's own transcripts: the default folders, and the command's output.
- An imported session gets its task from the branch and its project from the folder: the agent and the repository.
- Importing transcripts again adds nothing: `--summarize` and the printed lines.
- wf mem import --git takes its own options only: a folder that is no repository.
- History is read from origin's copy of the branch.
- A merged pull request is one change: the limit of 300 (a test uses a limit of 3).
- A change is shown to the provider with its reasons and a cut diff: the two cuts, and the other excluded files.
- Changes are sent in batches that know the facts so far: the sizes of 90,000 and 12,000 bytes, the 600 second limit, and the model.
- Facts from history are dated by their change.
- wf mem import --git reports each pass: the message for no usable answer, and the fact lines.
- The task's memory folder keeps terminal transcripts.
- wf summarize writes a task's summary file from a terminal transcript.

## Open questions

- Two things write `~/.wf/memory/<TASK>/summary.md`. The ladder appends each session summary under a dated line, and the block's fallback reads it that way. `wf summarize`, and a session started from the TUI or an action, replace the whole file. Which is meant to own the file?
- `wf summarize` puts up to 50,000 characters of transcript on `claude`'s command line and runs it with the caller's settings and tools. The ladder sends its prompt on standard input with no tools. Is `wf summarize` still in use?
- The session and metadata files of the task folder (`session.md`, `meta.json`) are written and never read by wf: the function that read them has no caller. Are they still wanted?
- The block's facts from other tasks use the current project of the machine, not the project the task belongs to. Is that meant?
- The git import calls the provider with no model, so the account's default model answers, but the facts are saved with the ladder's model label (`claude:haiku` by default). Should it use `proxy.ladder.model`, or should the label say what ran?
- With `gh` missing, a squashed pull request keeps its commit subject, with `(#n)`, as its title, and has no description. Is that good enough?
- `docs/CONVERSATION_CAPTURE.md` covers facts from git history only. The block put into the prompt, the two search tools' behaviour, `wf mem usage` and the import of Claude Code transcripts are in no guide. Should they be?

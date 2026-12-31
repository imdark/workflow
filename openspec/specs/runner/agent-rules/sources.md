# agent-rules: sources

## Code

- `workflow/rules_scope.py`: scoped sections. `filter_rules` (what a run keeps), `parse_scope` (a scope heading's kind and values), `normalize` (how names compare), `has_kept_scope`, `SCOPED_SENTENCE`, and `scope_sections` for `wf learn`.
- `workflow/deploy/jobs.py`: `load_agent_rules` (find, read, scope and cut the note), `job_rules_scope` (a job's project, tag and agent names), `rules_prompt` and `with_agent_rules` (the words around the rules), `subagent_prompt` and `run_settings` (the rules for subagents), `run_job` (reads the note once for a Claude job), and the constants `AGENT_RULES_TITLE`, `AGENT_RULES_MAX_CHARS`, `AGENT_RULES_PROMPT`, `SUBAGENT_RULES_PROMPT`.
- `workflow/deploy/notes.py`: `NotesReader.find` and `read`, which search by exact title and drop the edit trailer.
- `workflow/session.py`: `NOTESGRAPH_PROJECT_RE`, the "Project: … (projectId: …)" line of a job's context, and `task_home`, which routes an item to a wf project and repository.

## Tests

- `tests/test_rules_scope.py`: scoping, by the cases NotesGraph's own implementation also passes: matching, nesting, code fences, values, normalizing, blank lines, heading ranks.
- `tests/test_notes_reader.py`: finding and reading the note, a missing note or endpoint, the cut, the place in the system prompt, scoped sections per run, the sentence about scopes, a job's names, and what `run_job` hands the agent and its subagents.
- `tests/test_agent_claude_code.py`: the rules in the `SubagentStart` context, with and without a note.

## Related specs

- `runner/agent-job-runner`: builds the system prompt and the `SubagentStart` hook the rules are added to, and routes a job's item to a repository.
- `runner/cloud-runner-contract`: `wf agent prepare-task`, which hands a cloud run its task and adds no rules.
- `memory/learn-from-runs`: `wf learn` reads the whole note, unscoped, and writes new rules into it, under a scope heading when the rule is scoped.
- `sessions/rules-bench`: compares runs with and without the note's text.
- `tasks/project-resolution`: how an item is matched to a wf project and repository, whose names count as the run's projects.
- `notes-graph: agents/agent-memory-and-rules`: the same scoping rules, applied by NotesGraph to its cloud runs.
- `notes-graph: agents/agent-run-lifecycle`: the "Project:", "Tags:" and "Properties:" lines of a job's context.
- `notes-graph: mcp/mcp-read-and-search`: the `keyword_search` and `read_document` tools the note is read with.
- `notes-graph: mcp/mcp-server`: the endpoint and the untrusted wrapping.
- `notes-graph: platform/access-tokens`: the token.

## Requirements with no test

- Every Claude Code run reads the note once at its start: that command and plain provider jobs do not read it.
- A run goes on without the note when it cannot be read: a refused token.
- A scope heading names a project, tag or agent: a scope heading with only empty values, an indented heading, and a `#` with no space after it.
- A heading inside a code block is plain text: a fence that is indented, a closing fence longer than the opening one, and a block that is never closed.
- A run's names come from its item, its repository and its agent: a job whose item is routed nowhere.

## Open questions

- `docs/CONVERSATION_CAPTURE.md` ("The "Agent rules" note") says a note past 20,000 characters is cut there. It does not mention scoped sections, that the cut comes after scoping, or that subagents get the rules.
- Note tags and project tags are not read by `job_rules_scope`, which takes only the "Tags:" lines of a job's context. A "For tag:" section so matches only what NotesGraph writes on those lines. Should note-level tags count?
- A code block is closed by any later line that starts with the same three characters, so a block opened with four backticks is closed by a line of three inside it, which Markdown would not do. Is Markdown's rule wanted here, given that NotesGraph's implementation has to match?
- Mismatch with `notes-graph: mcp/mcp-read-and-search`: the note is found only when it is among the 20 best `keyword_search` hits for "Agent rules". In a workspace with many notes that hold those words it can be missed, and the run then goes on without the rules and says nothing.

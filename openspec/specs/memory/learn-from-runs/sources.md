# learn-from-runs: sources

## Code

- `workflow/learn.py`: all of it: scanning a run (`scan_session`, `_is_error`, `error_signature`, `invented_name`, `_peak_reads`), the time a call took (`Call`, `_covered`, `lost_text`), combining runs into findings (`detect`, `scan_store`), proposals (`propose`, `parse_scope`, `proposal_id`), the proposals file (`load_ledger`, `save_ledger`, `merge`, `decide`), the Agent rules text (`add_learned_rule`, `remove_learned_rule`), the note (`render_note`, `publish_note`), and the four commands (`run_learn`, `list_proposals`, `accept_proposal`, `reject_proposal`).
- `workflow/cli.py`: the `wf learn run`, `list`, `accept` and `reject` commands and their options.
- `workflow/rules_scope.py`: how a `For <kind>: <value>` heading is found and its value compared (`scope_sections`, `normalize`).
- `workflow/deploy/notes.py`: the NotesGraph reader (`reader_from_config`) and writing a note by title (`upsert_note`).
- `workflow/deploy/jobs.py`: the title of the Agent rules note and reading its text (`AGENT_RULES_TITLE`, `load_agent_rules`).
- `workflow/ladder.py`: the provider call and the JSON parser that proposals use (`_run_llm`, `_parse_json_array`).
- `workflow/conversation_store/notesgraph.py`: the escaping of tag-like text (`escape_taglike`).

## Tests

- `tests/test_learn.py`: signatures, the six kinds of finding, time lost and the order, the flag for web content, proposals and their scope, the proposals file, the note, adding and removing a learned rule, accept and reject.

## Related specs

- `memory/conversation-stores`: the captured sessions and turns that are scanned.
- `memory/conversation-capture`: how tool calls and results are recorded, which the detectors depend on.
- `memory/memory-ladder`: the provider call that makes the proposals.
- `runner/agent-rules`: the Agent rules note that every run reads, and its scoped sections.
- `notes/skills-from-notes`: `wf skill from-notes`, which an accepted skill proposal points to.
- `notes/notes-cli`: the NotesGraph reader and its sign-in.
- `notes-graph`: the nightly template "Learn from agent runs and conversations nightly" (`nightly-templates.ts`) has the same two detectors and the same order. A change to either belongs in both.
- `notes-graph: agents/agent-memory-and-rules`: the Agent rules note on the NotesGraph side, and the tools `update_document`, `create_document` and `link_document` that wf calls.

## Requirements with no test

- wf learn run looks at recently captured runs: the limit of 200 and the mark for web content.
- The name is read from the start of the error: the 400 characters, commands, imports, exports and query fields.
- A failed tool call is told from a successful one: the openers other than `command not found`.
- Reading one thing three times with no write is a reread: `WebFetch` and the two NotesGraph reads.
- A write to the target starts the count again: `Write`, `NotebookEdit` and the two NotesGraph updates.
- Findings from runs that read outside content are flagged: `WebSearch` and the three name prefixes.
- At most 25 findings are kept, the costliest first: the limit of 25 and the id.
- One model call turns findings into proposals: reading the rules from the note, the limit of 60 entries, and the model.
- Only well-formed proposals that cite a finding are kept: the cuts at 600 and 300 characters and the limit of 10.
- A proposal is recorded as pending with its evidence: the write to the file by `wf learn run`, and the printed lines.
- A missing or unreadable proposals file counts as empty.
- Proposals are shown in a NotesGraph note: the note after `wf learn run` and after a reject, and the printed line.
- The note lists pending proposals, then decided ones: the limit of 20 decided.
- Tag-like text in the note is escaped outside inline code: the rule line in the Agent rules note.
- Without a NotesGraph workspace proposals stay in the file: both messages.
- wf learn list shows proposals.
- Accepting a rule needs the workspace and the note.
- Accepting a skill or a memory fact only records it.
- Rejecting a proposal records it for good: the printed messages and a proposal already rejected.
- Rejecting an accepted rule takes it out of the Agent rules note: the printed line, the missing workspace, the missing note, a note that cannot be updated, and a skill or memory proposal.

## Open questions

- The detectors need each tool turn's tool name, call id and error mark. The Markdown store does not give them back, so with it as the primary store rereads and questions are never found and a failure has no tool; the HTTP store gives back nothing at all. The file's own notes name only the SQLite file. Is `wf learn` meant to work with any store but SQLite and JSONL?
- The proposals call passes no model and no project. For `claude` it therefore runs on the account's default model, and under the current project's account, where the ladder's own calls use `proxy.ladder.model` and the account of the project the session ran under. Should it use the ladder's model?
- The note's opening paragraph ends with the fixed tags `#work #project:workflow`, whatever project or workspace the user has. Should the tags come from the config?
- Rejecting an accepted rule when the "Agent rules" note no longer exists marks it rejected and says nothing about the note. Should it say that there was nothing to take back?
- `wf learn run` reads a proposals file that is not valid JSON as empty and then writes the new proposals over it. Should it stop and keep the file instead?
- A scoped rule is added to a matching scope heading of any level that is not inside another scoped section, so a `### For tag: x` under an ordinary `##` section takes it. Is only a top-level section meant?
- The command help for `wf learn accept` says a rule is added under Learned; a scoped rule goes under its `For ...` heading. Should the help say so?

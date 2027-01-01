# conversation-stores: sources

## Code

- `workflow/conversation_store/__init__.py`: the store chosen from config (`get_store`, `build_store`) and the fan-out to mirrors (`MultiStore`).
- `workflow/conversation_store/base.py`: the records (`SessionMeta`, `Turn`, `Summary`), the fingerprint (`Turn.fingerprint`), the comparison (`reconcile`), the interface every store has (`ConversationStore`).
- `workflow/conversation_store/sqlite.py`: the SQLite store (`SqliteStore`): tables, the update rule for a session, full-text search and its fallback.
- `workflow/conversation_store/jsonl.py`: the JSONL store (`JsonlStore`): day files, `sessions.jsonl`, `summaries.jsonl`.
- `workflow/conversation_store/markdown.py`: the Markdown store (`MarkdownStore`): file names (`_slug`), front matter, turn sections, rollup files, listing by file time.
- `workflow/conversation_store/http.py`: the HTTP store (`HttpStore`): the three post bodies, background sending, counted failures.
- `workflow/conversation_store/notesgraph.py`: publishing (`publish_session`), the document (`render_conversation`, `doc_title`, `folder_path`, `escape_taglike`), the size cut (`_fit`), the file of published documents, the note tree (`ensure_path`, `_link_conversations`), and the notes API calls (`NotesGraphDocClient`: `POST .../docs`, `PUT .../docs/<id>`, `PUT .../docs/<id>/folder`, `POST .../docs/<id>/links`).
- `workflow/cli_proxy.py`: `wf mem sessions`, `show`, `search`, `compact` and `publish`, and naming a session by the start of its id (`_resolve_session`).
- `workflow/deploy/registry/notesgraph.py`: the saved NotesGraph token (`load_token`) and the error type (`NotesGraphError`).
- `workflow/net.py`: which errors count as a failed connection (`NETWORK_ERRORS`).
- `docs/CONVERSATION_CAPTURE.md`: the user guide: "Storage" and "Publishing conversations to NotesGraph".

## Tests

- `tests/test_proxy_capture.py`: fingerprints, the comparison of turns, write and read back in the SQLite, JSONL and Markdown stores, summaries, an unknown store.
- `tests/test_notesgraph_publish.py`: the published document, its folder and title, size cut, escaping, publishing again, the note tree, documents from before folders, the settings.
- `tests/test_dropped_connection.py`: a cut answer while publishing, and a failed post of the HTTP store.

## Related specs

- `memory/conversation-capture`: the proxy that writes sessions and turns, and `/_wf/health` and `wf proxy status`, which show the store's name.
- `memory/memory-ladder`: writes the summaries, and publishes a session once it is summarized.
- `memory/memory-recall`: reads summaries and searches turns; `wf mem import` adds sessions from transcripts.
- `memory/learn-from-runs`: reads the turns of recent sessions.
- `runner/device-registry`: the NotesGraph registry client, whose saved token (`wf deploy notes-login`) publishing uses.
- `setup/install-and-config`: `~/.wf/config.yaml`, which holds the `proxy.capture` keys.
- `notes-graph: platform/notes-api`: the notes API that publishing calls (create and update a document, file it in a folder, link it under another).

## Requirements with no test

- The primary store is chosen in the config: the defaults and the per-kind options.
- Mirrors receive every write and are never read.
- A store is reported by its name.
- A later write to a SQLite session refreshes only some fields.
- SQLite search is full-text, with a plain fallback: the fallback.
- The JSONL store appends lines to plain files: the file names.
- The JSONL store reads by scanning its files: the last session line, and a line that is not JSON.
- The Markdown store writes one file per session.
- A Markdown session file is made once.
- A turn in a Markdown file is a section that can be read back: the tool name and call id not coming back.
- The Markdown store lists and searches by reading its files: the order of the list and of the matches.
- The Markdown store puts summaries in the session file or a rollup file: the section added to a session file.
- The HTTP store posts each write to a URL.
- The HTTP store never fails a write and answers no read: printing only the first three failures, and the empty reads.
- wf mem sessions lists captured conversations.
- wf mem show prints a conversation.
- wf mem search searches every conversation.
- A session can be named by the start of its id.
- wf mem compact removes repeated turns from a SQLite store.
- Publishing to NotesGraph is off until it is configured: publishing when a session is summarized (the ladder's tests replace that step).
- wf mem publish publishes on demand.
- Publishing signs in with the stored NotesGraph token.
- A failed call to the notes API says what went wrong: the web page answer and the HTTP error.

## Open questions

- Nothing stops `http` from being the primary store. Its reads are empty, so the proxy would then send the whole history again with every request and `wf mem` would show nothing. The guide says to pair it with a local primary. Should the config refuse it?
- With `markdown` as the primary, session summaries and facts cannot be read back. The ladder then sees no summary and summarizes a session again each time it goes quiet, and facts are never compared with earlier ones. The Markdown store's own notes call it write-oriented. Is it supported as a primary?
- In the Markdown store a summary with no session file replaces the task's one rollup file whatever its level. Facts from `wf mem import --git` (which name no session file) therefore replace each other batch by batch, and a rollup replaces them. Is one file per task and level what is wanted?
- Reading a Markdown session back ends a turn at the first line of its content that starts with `## `, or at a `---` line, so a turn that holds Markdown is cut short on read. Its fingerprint is not affected. Should the sections be marked in a way content cannot imitate?
- The Markdown store finds a session's file by any name that ends with the session's id, so a session whose id is the end of another's would share its file. Can ids overlap that way in practice?
- In the JSONL store the last session line replaces the whole record. The proxy writes a new start time and the then current task with every exchange, so a JSONL session's start time is that of its last exchange, and an exchange made with no task open clears the task. Should it keep the first start time and the last task, as the SQLite store does?
- `wf mem compact` removes every later turn with a fingerprint seen before. The comparison of turns keeps a message that was really sent twice on purpose; compact would remove it. Is that acceptable for a clean-up command?
- `docs/CONVERSATION_CAPTURE.md` shows an index document named "All conversations" in each project's folder. The code makes a note named `conversations` and links the documents under it. Should the document be brought in line?
- Mismatch with `notes-graph: platform/notes-api`: any failed update of a published conversation, a rate limit or a server error included, is taken to mean that the note was deleted, and a second note is made. Only a 404 means that.

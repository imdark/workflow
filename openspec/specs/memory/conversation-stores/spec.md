# conversation-stores Specification

## Purpose
Captured conversations are kept in a store that the user chooses: a SQLite file with a search index (the default), plain JSONL files, one Markdown file per session for a notes folder, or an HTTP endpoint. One store is the primary, which is read from; others can mirror every write. A finished conversation can also be published as a document in NotesGraph. This capability covers what each store writes and reads, how two turns are judged to be the same, and the `wf mem` commands that read the store.

## Requirements

### Requirement: The primary store is chosen in the config

The store SHALL be the kind named in `proxy.capture.store`: `sqlite` (the default), `jsonl`, `markdown` or `http`, built with the options under `proxy.capture.<kind>`. Any other name SHALL fail with `Unknown conversation store '<name>'. Supported: sqlite, jsonl, markdown, http`.

#### Scenario: a store that does not exist

- **WHEN** the store `redis` is asked for
- **THEN** the error says `Unknown conversation store`

### Requirement: Mirrors receive every write and are never read

Each kind listed in `proxy.capture.mirrors` SHALL receive every session, turn and summary written to the primary. Reads SHALL come from the primary only. A mirror that fails on a write SHALL print `conversation mirror '<kind>' failed on <operation>` and SHALL NOT stop the primary's write or the other mirrors. A mirror that cannot be built SHALL be skipped with `Skipping conversation mirror '<kind>'`, and a mirror of the same kind as the primary SHALL be ignored.

#### Scenario: a mirror is down

- **WHEN** the primary is `sqlite`, `markdown` is a mirror and the Markdown folder cannot be written
- **THEN** the turn is in the SQLite store and a warning names the `markdown` mirror

### Requirement: A store is reported by its name

The store's name SHALL be the primary's kind (`sqlite`, `jsonl`, `markdown` or `http`) when there are no mirrors and `multi` when at least one mirror was built. It is the `store` that `/_wf/health` and `wf proxy status` show.

#### Scenario: a mirror is configured

- **WHEN** the primary is `sqlite` and `markdown` is a mirror
- **THEN** the store's name is `multi`

### Requirement: A store keeps sessions, turns and summaries

A store SHALL take three kinds of record. A session has an id, agent, protocol, model, task key, project, repository, start time and last update time. A turn has a session id, role, content, time, tool name and tool call id. A summary has a level (`session`, `facts` or `rollup`), content, session id, task key, model and time. The `sqlite` and `jsonl` stores SHALL give each turn a sequence number that starts at 0 and rises by one within its session.

#### Scenario: write and read back

- **WHEN** a session `s1` for task `PAN-1` gets the turns "how do I run tests" and "use pytest" in a `sqlite`, `jsonl` or `markdown` store
- **THEN** reading `s1` gives those two turns in order, the session is listed, and a search for `pytest` finds a turn

### Requirement: A turn's fingerprint ignores when and where it was stored

Each turn SHALL have a fingerprint of 16 hex characters computed from its role, content, tool name and tool call id, and not from its time or sequence number. For `tool_call` and `tool_result` turns, content that is JSON SHALL be compared by value, so key order and spacing make no difference.

#### Scenario: the same tool call spelled two ways

- **WHEN** one `tool_call` has the content `{"file":"a.py","n":1}` and another `{"n": 1, "file": "a.py"}`, with the same tool name and call id
- **THEN** their fingerprints are equal

#### Scenario: the same message at another time

- **WHEN** two `user` turns have the content "same", with different times and sequence numbers
- **THEN** their fingerprints are equal

### Requirement: New turns are those the store has fewer of

Given the fingerprints a session already holds and a list of incoming turns, the turns to add SHALL be found by counting: each incoming turn uses up one stored turn with the same fingerprint, wherever it is, and an incoming turn with none left to use SHALL be new. The new turns SHALL keep their incoming order.

#### Scenario: history plus one new turn

- **WHEN** the store holds "one" and "two" and the incoming turns are "one", "two", "three"
- **THEN** only "three" is new

#### Scenario: a changed turn at the front

- **WHEN** the store holds "one" and "two" and the incoming turns are a new system prompt, then "one" and "two"
- **THEN** only the system prompt is new

#### Scenario: a message that really was sent twice

- **WHEN** the store holds one "do it" and the incoming turns are "do it", "done", "do it"
- **THEN** "done" and the second "do it" are new

#### Scenario: nothing changed, or only the order did

- **WHEN** the incoming turns are exactly the stored ones, or the stored ones in reverse order followed by "c"
- **THEN** nothing is new in the first case and only "c" in the second

### Requirement: The SQLite store is one file with a search index

The `sqlite` store SHALL keep sessions, turns and summaries in the file at `proxy.capture.sqlite.path` (default `~/.wf/conversations.db`), creating its folder when needed. It SHALL list sessions by last update, newest first, and summaries newest first.

#### Scenario: appending to a session

- **WHEN** turns "a" and "b" are stored, then the new turn "c" is appended
- **THEN** the session reads back as "a", "b", "c"

### Requirement: A later write to a SQLite session refreshes only some fields

When a session that exists is written again, the `sqlite` store SHALL set its last update time to now, replace its model when the new one is not empty, and replace its task key when the new one is set. Its agent, protocol, project, repository and start time SHALL stay as first written.

#### Scenario: the model changes during a conversation

- **WHEN** a session first written with model `a` is written again with model `b` and no task key
- **THEN** the session's model is `b` and its task key is unchanged

### Requirement: SQLite search is full-text, with a plain fallback

The `sqlite` store SHALL search turn content with a full-text index that matches word stems, best match first. When the index is not available, or the query is not valid for it, the search SHALL instead return turns whose content contains the query text, newest first. A task key SHALL limit either search to that task's sessions.

#### Scenario: a query the index cannot parse

- **WHEN** the query is an unbalanced quote
- **THEN** the search returns the turns that contain that text and raises no error

### Requirement: The JSONL store appends lines to plain files

The `jsonl` store SHALL write under `proxy.capture.jsonl.dir` (default `~/.wf/memory/conversations`): each turn as one JSON line, with its sequence number and fingerprint, in the file `<YYYY-MM-DD>.jsonl` of the turn's local date; each session write as a line in `sessions.jsonl`; each summary as a line in `summaries.jsonl`. It SHALL only ever append.

#### Scenario: a turn is stored

- **WHEN** a turn timed on 2026-10-01 is appended
- **THEN** a line is added to `2026-10-01.jsonl`

### Requirement: The JSONL store reads by scanning its files

For a session written more than once, the `jsonl` store SHALL use the last line in `sessions.jsonl`, and SHALL list sessions by last update, newest first. It SHALL skip a line that is not valid JSON. Its search SHALL return turns whose content contains the query, ignoring case, oldest file first, up to the limit.

#### Scenario: a line cut off by an interrupted write

- **WHEN** the last line of a day file is half a JSON object
- **THEN** the other turns are read and no error is raised

### Requirement: The Markdown store writes one file per session

The `markdown` store SHALL write each session to `<YYYY-MM-DD>-<task>-<session id>.md` under `proxy.capture.markdown.dir` (default `~/.wf/memory/notes`), with the session's start date and its task in lower case, or `untasked`. In the name, each run of characters other than letters, digits, `.`, `_` and `-` SHALL become one `-`, and the task and the id SHALL each be cut at 60 characters.

#### Scenario: a session of a task

- **WHEN** session `s1` of task `PAN-1`, started on 2026-10-01, is first written
- **THEN** its file is `2026-10-01-pan-1-s1.md`

### Requirement: A Markdown session file is made once

A new session file SHALL start with front matter (`session_id`, `agent`, `protocol`, `model`, `task`, `project`, `repo`, `started`) and the heading `# <task> — <agent>`, with `Session` for no task. A session that already has a file, found by the id at the end of its name, SHALL keep that file, and its front matter SHALL NOT be rewritten.

#### Scenario: a session gets a task later

- **WHEN** a session first written with no task is written again with task `PAN-1`
- **THEN** its turns go on in the same `untasked` file

### Requirement: A turn in a Markdown file is a section that can be read back

Each turn SHALL be appended as a section headed `## User`, `## Assistant`, `## System`, `## Tool call` or `## Tool result`, with `: <tool name>` after it when the turn has one, then a comment `<!-- fp:<fingerprint> ts:<time> -->`, then the content. Read back, a turn SHALL have its role, content, time and its place in the file as sequence number; its tool name and call id are not restored. Fingerprints SHALL be read from the comments.

#### Scenario: write and read back

- **WHEN** the turns "how do I run tests" and "use pytest" are appended and the session is read
- **THEN** the two turns come back in order and the fingerprints equal those of the turns written

### Requirement: The Markdown store lists and searches by reading its files

The `markdown` store SHALL list the sessions whose file has a `session_id` in its front matter, most recently changed file first, and SHALL take a session's last update from the file's change time. Its search SHALL return turns whose content contains the query, ignoring case, most recently changed session first, up to the limit.

#### Scenario: a search after writing

- **WHEN** a session holds the turn "use pytest" and `pytest` is searched for
- **THEN** the turn is found and the session is listed

### Requirement: The Markdown store puts summaries in the session file or a rollup file

A summary that names a session with a file SHALL be appended to that file under `## Summary (<level>)`. Any other summary SHALL replace the file `rollup-<task>.md` (`rollup-global.md` with no task), which holds the level, the task and the content. When summaries are read back, the store SHALL return only those in rollup files, and none when a session id is asked for.

#### Scenario: a session summary and a rollup

- **WHEN** a `session` summary for `s1` and a `rollup` for task `PAN-1` are saved
- **THEN** asking for the `rollup` summaries of `PAN-1` returns the rollup

### Requirement: The HTTP store posts each write to a URL

The `http` store SHALL send each write as a JSON `POST` to `proxy.capture.http.url`, with the headers in `proxy.capture.http.headers`: `{"type": "session", "session": {...}}`, `{"type": "turns", "session_id": "...", "turns": [...]}` with each turn's fingerprint, or `{"type": "summary", "summary": {...}}`. Each post SHALL be sent in the background with a time limit of `proxy.capture.http.timeout` seconds (default 5). With no URL the store SHALL fail with `http store requires a 'url'`.

#### Scenario: turns are appended

- **WHEN** two turns are appended to session `s1`
- **THEN** one `POST` is sent whose body has `type` `turns`, `session_id` `s1` and two turns

### Requirement: The HTTP store never fails a write and answers no read

A post that fails SHALL be counted, and only the first three failures SHALL be printed, as `http store POST failed (<n>)`. Every read from the `http` store (turns, sessions, search, summaries, fingerprints) SHALL return nothing.

#### Scenario: the endpoint answers with something that is not HTTP

- **WHEN** a post is answered by a server that does not speak HTTP
- **THEN** the failure is counted and no error is raised

### Requirement: wf mem sessions lists captured conversations

`wf mem sessions` SHALL print the newest sessions, 20 unless `--limit` (`-l`) says otherwise, each with the start of its id, its last update, task, agent and number of turns. `--task` (`-t`) SHALL list one task's sessions. With none it SHALL print `No conversations captured yet.`

#### Scenario: an empty store

- **WHEN** `wf mem sessions` runs on a store with no sessions
- **THEN** it prints `No conversations captured yet.` and a hint to start the proxy

### Requirement: wf mem show prints a conversation

`wf mem show <session>` SHALL print the session's `user`, `assistant` and `system` turns in order, each under its role and tool name. `--tools` SHALL add the tool calls and results, and `--limit <n>` (`-l`) SHALL print only the last `n` turns.

#### Scenario: tool turns are left out by default

- **WHEN** a session with a tool call is shown without `--tools`
- **THEN** the tool call is not printed

### Requirement: wf mem search searches every conversation

`wf mem search <query>` SHALL print up to 10 matching turns, or the number given with `--limit` (`-l`), each with the start of its session id, its role, its time and up to 160 characters around the match. `--task` (`-t`) SHALL limit the search to one task. With no match it SHALL print `No matches for '<query>'`.

#### Scenario: nothing matches

- **WHEN** the query occurs in no stored turn
- **THEN** the command prints `No matches for` and the query

### Requirement: A session can be named by the start of its id

Where a `wf mem` command takes a session, it SHALL accept any start of the id that fits exactly one of the 1,000 newest sessions. With no fit it SHALL print `No session matching '<text>'`, and with several it SHALL print that the text is ambiguous and up to 10 of the ids. Both SHALL exit 1.

#### Scenario: a start that fits two sessions

- **WHEN** two session ids start with `65c4` and `wf mem show 65c4` runs
- **THEN** the command lists both ids and exits 1

### Requirement: wf mem compact removes repeated turns from a SQLite store

`wf mem compact` SHALL, for one session or for all, find the turns whose fingerprint an earlier turn of the same session already has, and print how many there are per session. Only with `--apply` SHALL it delete them, from the search index too. When the primary store is not `sqlite` it SHALL print `compact needs the sqlite store` and exit 1. With nothing to remove it SHALL print `Nothing to compact.`

#### Scenario: a dry run

- **WHEN** `wf mem compact` runs without `--apply` on a session holding the same turn three times
- **THEN** it prints that it would remove 2 turns and changes nothing

### Requirement: Publishing to NotesGraph is off until it is configured

Conversations SHALL be published to NotesGraph only when `proxy.capture.notesgraph.enabled` is true and `proxy.capture.notesgraph.workspace` is set. A session SHALL then be published each time it is summarized, and by `wf mem publish`. A session that is unknown to the store or has no turns SHALL NOT be published.

#### Scenario: the settings that switch it on

- **WHEN** the config is empty, or has `enabled: true` and no workspace, or has both
- **THEN** publishing is off, off, and on

#### Scenario: an empty session

- **WHEN** a session with no turns is published
- **THEN** no document is created

### Requirement: A conversation is one document, filed by project

Each session SHALL be published as one document titled `<YYYY-MM-DD> <task> · <short id>`, where the date is the session's start, the task is left out when there is none, and the short id is the session id up to its first `-`, at most 12 characters. It SHALL be filed in the folders `<project>`, `ai`, `conversations`, with `unscoped` as the project when the session has none.

#### Scenario: a session of project work

- **WHEN** a session of task `PAN-484` in project `work`, with an id that starts `65c43237-`, is published
- **THEN** the document's title ends `PAN-484 · 65c43237` and its folder is `work`, `ai`, `conversations`

#### Scenario: a session outside any project

- **WHEN** a session with no project is published
- **THEN** its folder is `unscoped`, `ai`, `conversations`

### Requirement: The document leads with the outcome

The document SHALL hold, in this order: a heading; the project, task, repository, agent and model, start time, number of turns and session id; `## Ending` with the newest `session` summary, when there is one; `## Durable facts` with each fact's type and text, when there are any; `## Transcript` with one `###` section per turn.

#### Scenario: a session with a summary

- **WHEN** a session whose summary is "Fixed the relative path bug." is published
- **THEN** `## Ending` comes before `## Transcript` and holds that text

#### Scenario: where the session came from

- **WHEN** a session of task `PAN-484`, project `work`, agent `claude-code` and model `claude-opus-5` is published
- **THEN** the document names the task, the project, the repository, the agent and the model

### Requirement: Tool payloads are fenced and cut, and tag-like text is escaped

In the published document, the content of a `tool_call` or `tool_result` turn SHALL be inside a code fence, cut after 400 characters with a note of how many characters were cut, and SHALL NOT be able to close the fence itself. In the summary, in the facts and in the text of every other turn, a `<` followed by a letter, `/`, `!` or `?` SHALL be written as `&lt;`.

#### Scenario: a long tool result

- **WHEN** a `tool_result` of 5,000 characters is published
- **THEN** the document is under 3,000 characters and says `chars truncated`

#### Scenario: tags in prose

- **WHEN** the text is `see <system-reminder> here`, `Vec<T>`, `</close>` or `5 < 6 and 7 > 3`
- **THEN** it is published as `see &lt;system-reminder> here`, `Vec&lt;T>`, `&lt;/close>` and, unchanged, `5 < 6 and 7 > 3`

#### Scenario: a payload that holds a fence

- **WHEN** a tool result's content is a code fence around a `<script>` tag
- **THEN** the document has exactly the two fence marks that were put around it

### Requirement: A long conversation is cut from the middle to fit

The document SHALL stay under `proxy.capture.notesgraph.max_doc_bytes` bytes (default 90,000). When the transcript does not fit, whole turns SHALL be kept from the start and the end in turn until the next does not fit, the rest SHALL be dropped, and the document SHALL say how many turns were elided and that `wf mem show` has them all. The heading, the ending and the facts SHALL never be dropped.

#### Scenario: 200 long turns

- **WHEN** a session of 200 turns of about 2,000 characters each is published
- **THEN** the document is under 90,000 bytes, says `elided from the middle`, and holds turn 0 and turn 199 but not turn 100

#### Scenario: a smaller limit

- **WHEN** `max_doc_bytes` is 4000
- **THEN** the document is under 4,000 bytes

### Requirement: Publishing a session again updates its document

wf SHALL remember which document holds which session in `~/.wf/state/notesgraph_docs.json`, and publishing a session again SHALL update that document instead of creating another. When the server refuses the update, as it does for a document that was deleted, a new document SHALL be created. A file that cannot be read as JSON SHALL be treated as empty.

#### Scenario: the same session twice

- **WHEN** a session is published twice
- **THEN** both give the same document id, and only one conversation document was created

#### Scenario: the document was deleted in the app

- **WHEN** a published session is published again and the update fails
- **THEN** a new document is created for it

#### Scenario: a damaged file

- **WHEN** the file holds text that is not JSON
- **THEN** the session is still published

### Requirement: Conversations are linked under their project in the note tree

For each folder on the path (`<project>`, `ai`, `conversations`) wf SHALL create one note named after it, filed in that folder, and link it under the note before it. Each conversation document SHALL be linked under the `conversations` note. Every link SHALL be made once; a document created anew SHALL be linked again. When linking fails, the publish SHALL still succeed with a warning, and the link SHALL be tried at the next publish.

#### Scenario: two sessions of one project

- **WHEN** two sessions of project `work` are published
- **THEN** `ai` is linked under `work`, `conversations` under `ai`, both documents under `conversations`, and `work` has no parent

#### Scenario: published three times

- **WHEN** one session is published three times
- **THEN** there are three links in all, none repeated

#### Scenario: a server without links

- **WHEN** a session is published to a server that refuses links, then to one that accepts them
- **THEN** the first publish succeeds with the session marked as not linked, and the second links it

### Requirement: Documents from before folders are brought into the tree

A document published before conversations had folders SHALL be filed in its folder and given its new title at the next publish. Against a server that cannot file it, it SHALL stay where it is and be tried again later. An index document from the earlier layout SHALL become the project's `conversations` note: renamed, its table replaced, and the project's conversations linked under it.

#### Scenario: an old document

- **WHEN** a session whose document was published before folders is published again
- **THEN** the same document is filed in `work`, `ai`, `conversations`, gets the new title and is marked as filed

#### Scenario: an older server

- **WHEN** the server refuses to file the document
- **THEN** the session is published and stays marked as not filed

#### Scenario: an old index

- **WHEN** the project `work` has an index document from the earlier layout
- **THEN** that document is titled `conversations`, no longer holds its table, and the project's conversations are linked under it

### Requirement: wf mem publish publishes on demand

`wf mem publish` SHALL publish the newest session, or the one named. `--all` SHALL publish up to 1,000 sessions and `--task` (`-t`) those of one task. It SHALL print a line per session, go on after one fails, and end with `Published <n>/<m> conversation(s)`. When publishing is not configured it SHALL print `NotesGraph publishing is not configured.` and exit 1.

#### Scenario: publishing is not configured

- **WHEN** `wf mem publish` runs with no `proxy.capture.notesgraph` settings
- **THEN** it prints `NotesGraph publishing is not configured.` and exits 1

### Requirement: Publishing signs in with the stored NotesGraph token

Publishing SHALL call the notes API of the server in `proxy.capture.notesgraph.url` (default: the hosted NotesGraph app) with the token saved by `wf deploy notes-login` as a bearer token, with a time limit of `proxy.capture.notesgraph.timeout` seconds (default 30). With no token it SHALL fail with `No NotesGraph token. Run 'wf deploy notes-login <token>' first.`

#### Scenario: no token saved

- **WHEN** a session is published and no NotesGraph token is saved
- **THEN** the publish fails and the error names `wf deploy notes-login`

### Requirement: A failed call to the notes API says what went wrong

A connection that fails or is cut SHALL be reported as `NotesGraph unreachable at <server>`. An answer that is a web page in place of JSON SHALL be reported as the notes API not being available on that server. An HTTP error SHALL be reported with the method, the path, the status code and up to 300 characters of the answer.

#### Scenario: the answer is cut off

- **WHEN** the server closes the connection partway through its answer
- **THEN** the error says `unreachable`

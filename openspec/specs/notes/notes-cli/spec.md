# notes-cli Specification

## Purpose
`wf notes` lets a person or a script work on a NotesGraph workspace from a shell: find notes, read one, write or edit one, attach a file, and group notes under a folder note. Every command is a call to the workspace's MCP endpoint, the same tools an agent gets, so a script can do what an agent would. The same client is what the rest of wf reads and writes notes with.

## Requirements

### Requirement: The workspace comes from the environment, else from the config

`wf notes` SHALL act on the workspace in `NOTESGRAPH_WORKSPACE` when it is set, at the address in `NOTESGRAPH_URL` (else the hosted NotesGraph app), with the token in `NOTESGRAPH_TOKEN` (else the one saved by `wf deploy notes-login`). When `NOTESGRAPH_WORKSPACE` is not set it SHALL use `deploy.notesgraph.workspace` and `deploy.notesgraph.url` (else the hosted app) from the wf config with the saved token, and SHALL NOT read the other two variables.

#### Scenario: a terminal that NotesGraph opened

- **WHEN** `NOTESGRAPH_URL`, `NOTESGRAPH_WORKSPACE` (`ws-1`) and `NOTESGRAPH_TOKEN` (`pat`) are set and `wf notes find robot` runs
- **THEN** the request goes to `/api/workspaces/ws-1/mcp` at that address with `Authorization: Bearer pat`

#### Scenario: the workspace from the config

- **WHEN** the variables are not set and the config has `deploy.notesgraph.url` `https://ng.example/` and `workspace` `ws-9`
- **THEN** the endpoint is `https://ng.example/api/workspaces/ws-9/mcp`

### Requirement: A command with no workspace or no token says how to set one

With no workspace in the environment or the config, a command SHALL fail with "No NotesGraph workspace configured. Set deploy.notesgraph.workspace, then 'wf deploy notes-login <token>'." With a workspace but no token, it SHALL fail with "No NotesGraph token. Run 'wf deploy notes-login <token>' first." and SHALL send nothing.

#### Scenario: no workspace configured

- **WHEN** the config has no `deploy.notesgraph.workspace` and `NOTESGRAPH_WORKSPACE` is not set
- **THEN** the command fails with a message that names `deploy.notesgraph.workspace`

#### Scenario: no token saved

- **WHEN** a workspace is known and there is no token in the environment or the keychain
- **THEN** the command fails with a message that names `wf deploy notes-login`

### Requirement: Every command is a JSON-RPC call to the workspace's MCP endpoint

Each tool call SHALL be one `POST <url>/api/workspaces/<workspace>/mcp` with a JSON-RPC 2.0 body, method `tools/call` and params `name` and `arguments`, the token as a Bearer token, and `Content-Type` and `Accept` of `application/json`. A request SHALL give up after 20 seconds and SHALL NOT be retried. When `NOTESGRAPH_RUN` is set, the request SHALL carry it in the header `x-notesgraph-run`.

#### Scenario: reading a note by id

- **WHEN** the tool `read_document` is called with `docId` `d-memory` on workspace `ws-1` with token `pat`
- **THEN** the server gets a POST to `/api/workspaces/ws-1/mcp` with `Authorization: Bearer pat`, method `tools/call` and params `{"name": "read_document", "arguments": {"docId": "d-memory"}}`

### Requirement: A failure is one line on stderr and exit code 1

When a command cannot do what was asked it SHALL print `wf notes: <reason>` on stderr and exit 1.

#### Scenario: a missing file

- **WHEN** `wf notes attach /no/such/file.mp4` runs
- **THEN** it exits 1 and the output holds "no file"

### Requirement: A failed call says what failed and why

A failed call's reason SHALL be, with `<what>` the tool's name or `tools/list`: "NotesGraph <what> failed: " and the HTTP status with the first 300 characters of the answer, the JSON-RPC error's message, or the first 300 characters of a tool's own error; "NotesGraph unreachable at <url>" for a network failure; "the MCP endpoint returned a web page, not JSON" when the answer starts with `<`; "NotesGraph <what> returned invalid JSON" for any other answer that is not JSON.

#### Scenario: the server refuses the token

- **WHEN** the server answers a call with HTTP 401
- **THEN** the call fails with a reason that holds `401`

#### Scenario: a tool the server does not have

- **WHEN** the server answers the JSON-RPC error "Tool not found: list_boards"
- **THEN** the call fails with a reason that holds "Tool not found"

#### Scenario: a tool reports an error

- **WHEN** `read_document` answers with `isError` and the text "no such document"
- **THEN** the call fails with a reason that holds "no such document"

### Requirement: A note is named by its id or its exact title

Where a command takes a note, an argument made only of 16 or more letters, digits, `-` and `_` SHALL be used as the doc id without a lookup. Any other argument SHALL be a title: wf SHALL run `keyword_search` for it and take the first hit whose title is the same ignoring case and runs of white space. With no such hit the command SHALL fail with "no note titled '<argument>'" and change nothing.

#### Scenario: case and spacing aside

- **WHEN** the workspace has notes titled "Agent rules" and "Agent rules for the robot lab" and the title asked for is `agent  RULES`
- **THEN** the note "Agent rules" is the one found

#### Scenario: part of a title is not a match

- **WHEN** the title asked for is `Agent`
- **THEN** no note is found

#### Scenario: an unknown title

- **WHEN** `wf notes read Nope` runs and no note is titled "Nope"
- **THEN** it exits 1 and prints "no note titled 'Nope'"

### Requirement: find lists the notes that match a query

`wf notes find <query>` SHALL call `keyword_search` with the query as given, or `semantic_search` with `--semantic` (`-s`), and SHALL list each note in the answer once, in the order answered. Only a JSON object with a `docId` counts as a note: an answer made of plain passages, which is how NotesGraph answers `semantic_search`, SHALL list nothing and exit 0.

#### Scenario: two notes match

- **WHEN** `wf notes find robot` runs and the notes "Diffusion policy paper" and "ACT blog post" hold the word
- **THEN** it prints `id-paper-aaaaaaaaaaaaa<TAB>Diffusion policy paper` and `id-blog-bbbbbbbbbbbbbb<TAB>ACT blog post`, one per line, and exits 0

#### Scenario: a search by meaning answered with passages

- **WHEN** `wf notes find robot --semantic` runs and `semantic_search` answers two passages of text with no `docId`
- **THEN** it prints nothing and exits 0

### Requirement: A search answer is read however the server lays it out

wf SHALL read the notes in a search answer whether they come as one JSON object per line, as objects run together with nothing between them, or as one JSON array.

#### Scenario: three layouts

- **WHEN** `keyword_search` answers three hits as lines, as an array, or run together
- **THEN** the same three notes are found each time

### Requirement: Notes in a list answer are found under the keys the tools use

For `find`, `ls` and `links`, a note SHALL be any JSON object in the answer that has a `docId`, at the top level or inside the lists under the keys `documents`, `results`, `blocks`, `links` and `backlinks`. A `docId` that comes a second time SHALL be left out.

#### Scenario: links answered under a key

- **WHEN** `get_links` answers `{"links": [...]}` with two notes
- **THEN** `wf notes links` lists those two notes

#### Scenario: hits answered as objects of their own

- **WHEN** a search answers two objects with the `docId` values `d` and `e`
- **THEN** both are listed, in that order

### Requirement: Lists print as id and title, ids only, or JSON

`find`, `ls` and `links` SHALL print one note per line as its id, a tab and its title ("Untitled" when it has none). With `--ids` they SHALL print only the id. With `--json` they SHALL print the notes as a JSON array, as the server answered them, and `--ids` SHALL have no effect.

#### Scenario: ids only

- **WHEN** `wf notes links Robots --ids` runs and the note links to two notes
- **THEN** the output is the two ids and nothing else

### Requirement: ls lists notes up to a limit

`wf notes ls` SHALL call `list_documents` with `limit` set by `--limit` (`-n`, default 50), raised to 1 when lower and cut to 200 when higher, and SHALL list the notes in the answer.

#### Scenario: the default

- **WHEN** `wf notes ls` runs with no option
- **THEN** `list_documents` is called with `limit` 50

#### Scenario: a limit over the maximum

- **WHEN** `wf notes ls -n 500` runs
- **THEN** `list_documents` is called with `limit` 200

### Requirement: read prints the note's markdown as it is stored

`wf notes read <note>` SHALL call `read_document` with the note's `docId` and print the note's markdown without white space at its end. It SHALL leave out the "Edited via MCP by …" quote that ends a note written through MCP, and the last text of the answer when that text starts with `revision: ` and is not the only one. A quoted line or a line starting `revision:` inside the note's own text SHALL be kept.

#### Scenario: a stamped note

- **WHEN** the stored text ends with `> Edited via MCP by <agent> — <time>` and an empty quote line
- **THEN** the text printed stops before that quote

#### Scenario: a revision after the note

- **WHEN** `read_document` answers the note's text and then a text starting `revision: r1`
- **THEN** only the note's text is printed

#### Scenario: a note that looks like a revision

- **WHEN** the note's own text is `revision: r0 of the plan`
- **THEN** that text is printed

### Requirement: The wrapping NotesGraph adds for a model is taken off every answer

When an answer starts with NotesGraph's header naming its `<untrusted_<kind> nonce="…">` tags, wf SHALL drop the header and take those tags off the texts and JSON string values they enclose, and SHALL drop a JSON answer's `untrusted` field. A tag the header does not name, such as one written in a note, SHALL be kept.

#### Scenario: a wrapped note

- **WHEN** `read_document` answers the header, the note's text and the closing tag as three texts
- **THEN** the note reads the same as when it is answered bare

#### Scenario: a comments answer with two kinds of tag

- **WHEN** an answer's `untrusted` field names the `comment` and `note` tags and a comment's `text` and `quote` are wrapped in them
- **THEN** the answer is `{"docId": "d", "comments": [{"text": "said", "quote": "a line"}]}`

#### Scenario: a tag of the note's own

- **WHEN** a wrapped note's text holds `</untrusted_note nonce="0000">`, which the header does not name
- **THEN** the text is read with that line in it

### Requirement: links lists what a note links to, or what links to it

`wf notes links <note>` SHALL call `get_links` with the note's `docId` and list the notes in the answer. With `--back` (`-b`) it SHALL call `get_backlinks`.

#### Scenario: a folder's notes and a note's folder

- **WHEN** two notes are filed under "Robots"
- **THEN** `wf notes links Robots --ids` prints their two ids, and `wf notes links "ACT blog post" --back` lists "Robots"

### Requirement: new creates a note and prints its id

`wf notes new <title>` SHALL call `create_document` with the title and the body text (empty when none is given) and print the new note's id on stdout. With `--into` (`-i`) it SHALL then file the note under that folder. When the answer holds no `docId` it SHALL fail with "create_document gave no docId".

#### Scenario: a note with a body, filed in a folder

- **WHEN** `wf notes new Todo --content "- [ ] call" --into Home` runs
- **THEN** a note "Todo" holds `- [ ] call`, its id is printed, and the note "Home" links to it

### Requirement: Body text comes from --content or standard input

`new` and `edit` SHALL take their text from `--content` (`-c`). `--content -` SHALL read standard input. With no `--content`, text piped to standard input SHALL be used, and an empty pipe SHALL count as no text.

#### Scenario: text piped in

- **WHEN** `eggs` is piped to `wf notes edit Shopping --append`
- **THEN** `eggs` is the text added

#### Scenario: an empty pipe

- **WHEN** nothing is piped to `wf notes edit Shopping` and no `--content` is given
- **THEN** the note keeps its text

### Requirement: edit replaces a note's body, or adds to its end

`wf notes edit <note>` with text SHALL call `update_document` with the note's `docId` and that text as `content`. With `--append` (`-a`) the content SHALL be the note's current text without trailing white space, an empty line, then the new text; for a note with no text it SHALL be the new text alone.

#### Scenario: appending

- **WHEN** the note "Shopping" holds `milk` and `eggs` is appended
- **THEN** the note holds `milk`, an empty line and `eggs`

### Requirement: edit with no text opens an editor

With no text and a terminal on standard input, `edit` SHALL write the note's markdown to a temporary `.md` file, run `$VISUAL`, else `$EDITOR`, else `vi` on it, and write back what is saved, without an "Edited via MCP" stamp, as the whole body: `--append` SHALL have no effect. Text that is unchanged, white space at the end aside, SHALL print "unchanged" on stderr, write nothing and exit 0. An editor that exits non-zero SHALL fail with "<editor> exited with an error; the note is unchanged".

#### Scenario: nothing changed in the editor

- **WHEN** the editor saves the text as it was
- **THEN** "unchanged" is printed on stderr and `update_document` is not called

### Requirement: edit with no text and no terminal refuses

With no text and a standard input that is not a terminal, `edit` SHALL fail with "no new text: pass --content, pipe it in, or run in a terminal for $EDITOR" and SHALL NOT write the note.

#### Scenario: no text and no terminal

- **WHEN** `wf notes edit Shopping` runs with an empty standard input that is not a terminal
- **THEN** it exits 1 and the note still holds `milk`

### Requirement: rename retitles a note

`wf notes rename <note> <title>` SHALL call `update_document_meta` with the note's `docId` and the new `title`.

#### Scenario: a new title

- **WHEN** `wf notes rename Shopping Groceries` runs
- **THEN** the note's title is "Groceries" and the command exits 0

### Requirement: file links notes under a folder note

`wf notes file <note>... --into <folder>` SHALL call `link_document` with the folder as `parentDocId` and the note as `childDocId` for each note that the folder does not already link to (as `get_links` says), and SHALL skip the folder itself and a note given twice. It SHALL unlink nothing. It SHALL print "filed <added> of <given> under <folder>" on stderr, followed by " (<n> already there)" when some were skipped. `--into` (`-i`) MUST be given.

#### Scenario: filing a note twice

- **WHEN** "ACT blog post" is already under "Research / Robots" and is filed there again
- **THEN** no second link is made and the output says "already there"

### Requirement: file reads notes from standard input

An argument `-` to `wf notes file` SHALL stand for the notes on standard input: one per non-empty line, taking the text before the first tab, so the output of `wf notes find` can be piped in.

#### Scenario: found notes piped into a folder

- **WHEN** the output of `wf notes find robot` is piped to `wf notes file - --into "Research / Robots"`
- **THEN** the two found notes are linked under "Robots", in the order found

### Requirement: A folder is a path of notes, made where missing

A folder SHALL be given as titles separated by ` / `. The first SHALL be the note with that exact title anywhere in the workspace. Each later one SHALL be looked for by title, case and white space aside, among the notes its parent links to. A missing note SHALL be created empty, and one that is not the first SHALL be linked under its parent. A path with no title SHALL fail with "a folder needs a title".

#### Scenario: a new nested folder

- **WHEN** notes are filed into "Research / Robots" and neither note exists
- **THEN** "Research" and "Robots" are created, "Research" links to "Robots", and the notes are linked under "Robots"

### Requirement: attach uploads a file and shows it in a note

`wf notes attach <path> [note]` SHALL upload the file, then call `attach_file` with the upload's `key`, `name` (`--name`, else the file's name), `caption` when `--caption` (`-c`) is given, `embed` true for `--embed` or false for `--card` (left out when neither), and `docId` for a given note or else `title` (`--title`, `-t`, else the file's name). It SHALL print the id the tool answers. An answer with no `docId` SHALL fail with "attach_file answered no docId".

#### Scenario: a video added to an existing note

- **WHEN** `wf notes attach run.mp4 Shopping --caption "Side camera"` runs
- **THEN** `attach_file` gets the key, `name` `run.mp4`, `agent` `wf notes`, `caption` "Side camera" and the note's `docId`, and that id is printed

#### Scenario: a new note for the file

- **WHEN** `wf notes attach clip.mp4 --title "Run video" --card --into Robots` runs
- **THEN** `attach_file` gets `title` "Run video", `embed` false and no `docId`, and the new note is linked under "Robots"

### Requirement: attach files only a note it was not given

`--into` (`-i`) on `attach` SHALL file the note the tool answered under that folder when no note argument was given. With a note argument, `--into` SHALL have no effect.

#### Scenario: a new note filed

- **WHEN** `wf notes attach clip.mp4 --title "Run video" --card --into Robots` runs
- **THEN** the note "Robots" links to the note the file went into

### Requirement: attach refuses a path that is not a file

When the path is not an existing file, `attach` SHALL fail with "no file <path>" and SHALL upload nothing.

#### Scenario: a missing file

- **WHEN** `wf notes attach /no/such/file.mp4` runs
- **THEN** it exits 1, prints "no file" and makes no upload

### Requirement: A file is uploaded through the app's blob upload

The upload SHALL be a multipart `POST <url>/graphql` running the `setBlob` mutation for the workspace, with the Bearer token and the headers `apollo-require-preflight: true` and `x-operation-name: setBlob`. The file part SHALL have as its file name the URL-safe base64 of the SHA-256 of the file's bytes, and a content type guessed from the file's name, else `application/octet-stream`. The request SHALL give up after 60 seconds plus one second per million bytes.

#### Scenario: an mp4

- **WHEN** `run.mp4` is attached
- **THEN** the upload has `apollo-require-preflight: true`, a file part named with the bytes' SHA-256 key and `Content-Type: video/mp4`, and the file's bytes

### Requirement: A failed upload fails the command

An upload SHALL fail the command, before `attach_file` is called, with "NotesGraph upload failed: " and the HTTP status with the first 300 characters of the answer, or the first GraphQL error's message; "NotesGraph unreachable at <url>" for a network failure; "NotesGraph upload returned invalid JSON"; or "NotesGraph upload answered no key" when the answer holds no `setBlob` value.

#### Scenario: the server refuses the upload

- **WHEN** the upload is answered with an HTTP error status
- **THEN** the command exits 1 with "NotesGraph upload failed" and the status, and no note is changed

### Requirement: Notes that wf notes writes are signed

Calls to `create_document` (for a new note or a new folder note), `update_document` and `attach_file` from `wf notes` SHALL carry `agent` `wf notes`, which NotesGraph shows on the note as who edited it. Calls to `update_document_meta` and `link_document` SHALL carry no `agent`.

#### Scenario: an edit

- **WHEN** `wf notes edit Shopping --append` writes the note
- **THEN** the `update_document` call has `agent` `wf notes`

### Requirement: tools lists the workspace's MCP tools

`wf notes tools` SHALL send the JSON-RPC method `tools/list` and print one line per tool: its name, a tab, and its description up to the first full stop followed by a space, at most 100 characters.

#### Scenario: one tool

- **WHEN** the server offers `keyword_search` described as "Fuzzy search. More."
- **THEN** the output is `keyword_search<TAB>Fuzzy search`

### Requirement: call runs any MCP tool with arguments from the command line

`wf notes call <tool> [args]` SHALL call that tool. One argument starting with `{` SHALL be the arguments as a JSON object; otherwise each argument SHALL be `key=value`, the value used as JSON when it parses as JSON and as a string when not. It SHALL fail with "arguments are not valid JSON" or "expected key=value, got '<arg>'" for arguments it cannot read. With no arguments the tool SHALL get `{}`.

#### Scenario: key=value arguments

- **WHEN** `wf notes call list_documents limit=1` runs
- **THEN** the tool gets `limit` as the number 1 and the answer is printed as JSON

#### Scenario: a JSON object

- **WHEN** `wf notes call update_document_meta '{"docId": "id-shop-cccccccccccccc", "title": "X"}'` runs
- **THEN** that note's title is "X"

### Requirement: call prints a JSON answer indented

`wf notes call` SHALL print an answer that is one JSON object or array indented by 2 spaces, an answer of several JSON values as one JSON array indented by 2, and any other answer as its text.

#### Scenario: an answer that is an object

- **WHEN** `wf notes call list_documents limit=1` is answered `{"documents": [...], "nextCursor": null}`
- **THEN** the output parses as that JSON object

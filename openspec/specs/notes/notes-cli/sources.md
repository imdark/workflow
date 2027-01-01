# notes-cli: sources

## Code

- `workflow/cli_notes.py`: the `wf notes` commands (`find`, `ls`, `read`, `links`, `new`, `attach`, `edit`, `rename`, `file`, `tools`, `call`), how a note and a folder are resolved (`resolve`, `folder`, `file_under`), which objects of an answer are notes (`_hits`), body text (`_body`), the editor (`_in_editor`), argument parsing for `call` (`parse_args`), and which workspace is used (`reader_from_env`).
- `workflow/deploy/notes.py`: the MCP client (`NotesReader`: `call`, `tools`, `search`, `find`, `read`, `upload`), its error messages, the edit stamp (`strip_mcp_stamp`), the untrusted wrapping (`_unwrapped`), search answer parsing (`_json_objects`), title matching (`_same_title`) and the reader built from the config (`reader_from_config`). Also `upsert_note`, which `wf notes` does not use: the debt ledger and `wf learn` write their note with it.
- `workflow/deploy/registry/notesgraph.py`: `load_token`, which reads the saved token from the keychain, and `NotesGraphError`.
- `workflow/run_origin.py`: `header`, the `x-notesgraph-run` header taken from `NOTESGRAPH_RUN`.
- `workflow/net.py`: `NETWORK_ERRORS`, what counts as a network failure.
- `workflow/cli.py`: registers `wf notes` on the `wf` command.

## Tests

- `tests/test_cli_notes.py`: the commands against a local HTTP server that speaks the MCP tools and the blob upload.
- `tests/test_notes_reader.py`: the request's shape, search answer layouts, exact-title lookup, the edit stamp, error cases, the reader from the config.
- `tests/test_notes_wrapped.py`: the untrusted tags, their header, the revision text, and notes found in a wrapped search answer.

## Related specs

- `runner/device-registry`: `wf deploy notes-login`, which checks and saves the token this client uses.
- `terminals/remote-terminal`: sets `NOTESGRAPH_URL`, `NOTESGRAPH_WORKSPACE` and `NOTESGRAPH_TOKEN` in the sessions it opens.
- `runner/agent-job-runner`: sets `NOTESGRAPH_RUN` for an agent run.
- `setup/install-and-config`: the `deploy.notesgraph` keys of `~/.wf/config.yaml`.
- `runner/agent-rules`: reads the Agent rules note with this client.
- `notes/journal-tasks`: writes task lines with this client, in the workspace `wf notes` would use.
- `notes/skills-from-notes`: reads skill notes with this client.
- `notes/debt-ledger`: writes the ledger note with this client.
- `memory/learn-from-runs`: writes its note with this client.
- `notes-graph: mcp/mcp-server`: the MCP endpoint, its authentication and the untrusted wrapping.
- `notes-graph: mcp/mcp-read-and-search`: `keyword_search`, `semantic_search`, `list_documents`, `read_document`, `get_links`, `get_backlinks`.
- `notes-graph: mcp/mcp-write`: `create_document`, `update_document`, `update_document_meta`, `link_document`, and the edit stamp.
- `notes-graph: mcp/mcp-create-content`: `attach_file`.
- `notes-graph: mcp/mcp-comments`, `notes-graph: mcp/mcp-agent-control`: tools that only `wf notes call` reaches.
- `notes-graph: inherited/blob-storage-and-quota`: the `setBlob` upload and its limits.
- `notes-graph: platform/access-tokens`: the token.

## Requirements with no test

- The workspace comes from the environment, else from the config: the config is tested on the client only, not through a `wf notes` command with the variable unset; the hosted app as the default address.
- A command with no workspace or no token says how to set one: the client's errors are tested; the `wf notes:` line and exit code for them are not.
- Every command is a JSON-RPC call to the workspace's MCP endpoint: the 20 second limit, no retry, and the `x-notesgraph-run` header.
- A failure is one line on stderr and exit code 1: the exit code is tested; the `wf notes: ` prefix and the stream are not.
- A failed call says what failed and why: the unreachable, web page and invalid JSON reasons, and the cut at 300 characters.
- find lists the notes that match a query: `--semantic`.
- Notes in a list answer are found under the keys the tools use: the `results` and `blocks` keys, and a `docId` that comes twice.
- Lists print as id and title, ids only, or JSON: `--json` and "Untitled".
- ls lists notes up to a limit.
- new creates a note and prints its id: the answer with no `docId`.
- Body text comes from --content or standard input: `--content -`.
- edit with no text opens an editor.
- A folder is a path of notes, made where missing: the path with no title.
- attach uploads a file and shows it in a note: `--name`, `--embed`, and the answer with no `docId`.
- attach files only a note it was not given: `--into` beside a note argument.
- A file is uploaded through the app's blob upload: the time limit and the fallback content type.
- A failed upload fails the command.
- Notes that wf notes writes are signed: `create_document` and that `update_document_meta` and `link_document` carry no `agent`.
- call runs any MCP tool with arguments from the command line: the two error messages and a call with no arguments.
- call prints a JSON answer indented: an answer that is not JSON, and one of several JSON values.

## Open questions

- An argument of one word with 16 or more letters, digits, `-` or `_` is always taken as a doc id, so a note whose whole title is such a word cannot be named by its title. Is that wanted, or should a failed id fall back to a title search?
- `rename` sends no `agent`, so NotesGraph does not record `wf notes` as the editor of a retitled note, unlike the other writes. Intended?
- The help of `ls` says "the most recently updated notes". wf only passes `limit`; the order is whatever `list_documents` answers. NotesGraph's index sorts by best match and then last update, so the help holds today, though nothing on either side checks it.
- With no `--content`, `new` and `edit` read standard input whenever it is not a terminal, so in a shell whose standard input is an open pipe they wait for it to close. Should they wait?
- A title is looked up only among the `keyword_search` hits that are objects of their own. `find`, `ls` and `links` also look under keys such as `results`. Should a title lookup read an answer the same way?
- `edit --content ""` writes an empty body, while an empty pipe counts as no text. Is blanking a note that way wanted?
- The module text of `workflow/deploy/notes.py` describes a read-only client for the Agent rules and skill notes. The code also uploads files and writes notes.
- Mismatch with `notes-graph: mcp/mcp-read-and-search`: `find --semantic` looks for JSON objects with a `docId`, but `semantic_search` answers plain passages that name no note, so the command always prints nothing. Should it print the passages, or use the `search` tool?
- Mismatch with `notes-graph: mcp/mcp-read-and-search`: a title is looked up with `keyword_search`, which reads parts of it such as `tag:x` or `-word` as filters, returns at most 20 hits and may not have indexed a new note yet, so an existing note can be missed and a folder or note made a second time.
- Mismatch with `notes-graph: mcp/mcp-read-and-search`: `file` and folder paths take `get_links` for every link of a note, but it reads at most 200 linking blocks from the search index, so a link that is there can be added again.
- Mismatch with `notes-graph: mcp/mcp-write`: `edit` drops the `revision:` that `read_document` gives, sends no `baseRevision` and shows no `warning`, so text someone adds while the editor is open can be deleted without a word.
- Mismatch with `notes-graph: mcp/mcp-server`: in an agent run limited to its own notes, `edit`, `rename` and other changes to a note that is not the run's are refused because wf names the run in `x-notesgraph-run`. Is that wanted for `wf notes`?

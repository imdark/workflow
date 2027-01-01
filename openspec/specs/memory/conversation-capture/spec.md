# conversation-capture Specification

## Purpose
A local reverse proxy that sits between a coding agent and its model provider. It forwards every request and keeps a copy of the conversation (system prompt, user turns, tool calls and results, replies) in the conversation store, tagged with the wf task that was current. A terminal recording holds screen redraws; the proxy sees the messages themselves. It also serves the `/_wf/*` routes that other programs on the machine call: health, the captured sessions, and what an agent session did.

## Requirements

### Requirement: The proxy listens on a local address and forwards what it does not serve itself

The proxy SHALL listen on `proxy.host` and `proxy.port` (default `127.0.0.1:8099`). It SHALL serve `GET /_wf/health`, `GET /_wf/sessions` and `POST /_wf/watch` itself. Every other request, of any method on any path, SHALL be forwarded to a model provider with its query string and body. Request bodies up to 1 GiB SHALL be accepted.

#### Scenario: a path the proxy does not record

- **WHEN** a client sends `GET /v1/models`
- **THEN** the request is forwarded to a provider and nothing is recorded

### Requirement: The provider is chosen from the path

The proxy SHALL send a path ending in `/messages` to the address in `proxy.upstream.anthropic` and a path ending in `/chat/completions` or `/responses` to the address in `proxy.upstream.openai`. Any other path SHALL go to the Anthropic address when it contains `/messages` and to the OpenAI address otherwise. Each address defaults to that provider's public API.

#### Scenario: an auxiliary Anthropic path

- **WHEN** a client sends `POST /v1/messages/count_tokens`
- **THEN** the request goes to the Anthropic address

#### Scenario: a path that names no provider

- **WHEN** a client sends `GET /v1/models`
- **THEN** the request goes to the OpenAI address

### Requirement: An agent-name prefix is taken off the path

A path of the form `/<name>/v1/...`, with one segment before `v1`, SHALL be forwarded as `/v1/...`. A path that starts with `/v1` SHALL be forwarded unchanged, and so SHALL any path whose second segment is not `v1`.

#### Scenario: a prefixed path

- **WHEN** a client sends `POST /claude-code/v1/messages`
- **THEN** the provider receives `POST /v1/messages`

#### Scenario: a prefix with no v1 after it

- **WHEN** a client sends `POST /claude-code/messages`
- **THEN** the provider receives `POST /claude-code/messages`

### Requirement: Request headers pass through, except connection headers and the wf session header

The proxy SHALL forward the client's request headers, credentials included, except `host`, `content-length`, `connection`, `keep-alive`, `transfer-encoding`, `upgrade`, `proxy-authorization`, `proxy-connection`, `te`, `trailer`, `accept-encoding` and `x-wf-session`.

#### Scenario: the wf session header stays on the machine

- **WHEN** a client sends a model call with the header `x-wf-session: wf-9`
- **THEN** the provider receives the call without an `x-wf-session` header

### Requirement: The reply is passed back as it arrives

The proxy SHALL answer with the provider's status and headers, minus `content-encoding`, `content-length`, `transfer-encoding`, `connection` and `keep-alive`, and SHALL write each piece of the body to the client as it arrives. It SHALL NOT follow redirects. It SHALL allow 30 seconds to connect to the provider and set no limit on how long the reply takes.

#### Scenario: a streamed reply

- **WHEN** the provider streams server-sent events whose text is "the answer"
- **THEN** the client's response body contains "the answer"

### Requirement: A provider that cannot be reached gives a 502

When the request to the provider fails, the proxy SHALL answer with status 502 and the JSON body `{"error": {"type": "wf_proxy_upstream_error", "message": "<reason>"}}`.

#### Scenario: the provider is down

- **WHEN** the connection to the provider is refused
- **THEN** the client receives status 502 and an error of type `wf_proxy_upstream_error`

### Requirement: Only successful model calls are recorded

The proxy SHALL record an exchange only when the request is a `POST` whose path ends in `/messages` (protocol `anthropic`), `/chat/completions` (protocol `openai-chat`) or `/responses` (protocol `openai-responses`), its body is a JSON object, and the provider's status is below 400. A slash at the end of the path SHALL be ignored.

#### Scenario: paths and their protocols

- **WHEN** the path is `/v1/messages` or `/claude-code/v1/messages`, `/v1/chat/completions`, `/v1/responses`, or `/v1/models`
- **THEN** the protocol is `anthropic`, `openai-chat`, `openai-responses`, or none

#### Scenario: the provider refuses the call

- **WHEN** the provider answers a model call with status 429
- **THEN** the client receives the 429 and nothing is recorded

### Requirement: Every protocol is recorded as the same shape of turn

A recorded turn SHALL have a role, its content as it was sent, the time, and for a tool turn the tool's name and call id. The role SHALL be `tool_call` or `tool_result` for tool traffic and otherwise the role the message was sent with (`system`, `user`, `assistant`). A text message with only white space SHALL NOT be recorded. The proxy SHALL hand content to the store whole: it cuts and cleans nothing.

#### Scenario: both sides of an exchange

- **WHEN** a client sends the user message "question" and the provider replies "the answer"
- **THEN** the session holds a `user` turn "question" followed by an `assistant` turn "the answer"

### Requirement: An Anthropic request is split into turns in the order it was sent

For protocol `anthropic` the `system` field SHALL become a `system` turn. In a message with content blocks, text blocks next to each other SHALL become one turn, placed before the tool block that follows them. A `tool_use` block SHALL become a `tool_call` turn, a `tool_result` block a `tool_result` turn, a `thinking` block an `assistant` turn marked `thinking`, and an `image` block a turn with the text `[image]` marked `image`. A block of any other type SHALL NOT be recorded.

#### Scenario: text and tool blocks in one message

- **WHEN** a request has system "be brief", user "hi", an assistant message with text "looking" and a `tool_use` of `Read`, then a user message with a `tool_result` "contents" and text "now fix it"
- **THEN** the turns are `system` "be brief", `user` "hi", `assistant` "looking", `tool_call` `{"f": "a.py"}`, `tool_result` "contents", `user` "now fix it"

### Requirement: OpenAI requests map to the same turns

For `openai-chat`, a message of role `tool` SHALL become a `tool_result` turn and each entry of `tool_calls` a `tool_call` turn after the message's text. For `openai-responses`, `instructions` SHALL become a `system` turn, a `developer` message a `system` turn, a `function_call` item a `tool_call` turn, a `function_call_output` item a `tool_result` turn, and a `reasoning` item with a summary an `assistant` turn marked `thinking`. An `input` that is a string SHALL become one `user` turn.

#### Scenario: chat completions with a tool call

- **WHEN** the messages are user "run tests", assistant "ok" with a tool call `c1` to `bash`, and a `tool` message for `c1`
- **THEN** the turns are `user`, `assistant`, `tool_call` named `bash`, `tool_result` with call id `c1`

#### Scenario: Responses items

- **WHEN** a request has `instructions`, a user message, a `reasoning` item with an empty summary, a `function_call` and a `function_call_output`
- **THEN** the turns are `system`, `user`, `tool_call`, `tool_result`

### Requirement: The reply is rebuilt from the response body

The proxy SHALL rebuild the model's reply from the response, whether it is a stream of server-sent events or one JSON body: the text pieces joined into one `assistant` turn, then one `tool_call` turn per tool call with its name, call id and arguments. An event split across two chunks of the body SHALL still count. In a streamed Anthropic reply, thinking text SHALL be joined into that same `assistant` turn.

#### Scenario: a streamed Anthropic reply

- **WHEN** the stream holds the text deltas "he" and "llo", then a `tool_use` block for `Edit` with JSON input
- **THEN** the reply is an `assistant` turn "hello" and a `tool_call` turn named `Edit`

#### Scenario: an event cut in two

- **WHEN** one `data:` line arrives as its first 12 bytes and then the rest
- **THEN** its text is in the reply

#### Scenario: a reply that is not streamed

- **WHEN** an `openai-chat` response is one JSON body whose message content is "buffered reply"
- **THEN** the reply is an `assistant` turn "buffered reply"

### Requirement: A client that hangs up does not lose the reply

When the client closes its connection while a reply is streaming, the proxy SHALL keep reading the provider's reply to its end and record the exchange.

#### Scenario: the user interrupts the agent

- **WHEN** the client disconnects halfway through a streamed reply
- **THEN** the whole reply is still recorded

### Requirement: A failure to record never fails the request

An error while reading the request for capture, rebuilding the reply or writing to the store SHALL NOT change what the client receives. The proxy SHALL write such errors, and each capture, to its log only when `proxy.verbose` is true, on lines that start with `[wf-proxy]`.

#### Scenario: the store cannot be written

- **WHEN** writing an exchange to the store raises an error
- **THEN** the client has already received the provider's full reply and the next request is served as usual

### Requirement: Headers and the credentials in them are not stored

The proxy SHALL NOT write any request or response header to the store. From the request headers it uses only the session id, the `User-Agent` (to name the agent) and the wf session id. `Authorization`, `x-api-key` and cookies are forwarded to the provider and kept nowhere.

#### Scenario: an API key in a header

- **WHEN** a model call arrives with the header `x-api-key: sk-do-not-store`
- **THEN** no stored turn of the session contains `sk-do-not-store`

### Requirement: A conversation is known by the agent's own session id

The session id SHALL be the value of the first of these request headers that is set: `x-conversation-id`, `x-session-id`, `x-claude-code-session-id`, `x-deepseek-harness-session-id`, `x-chat-id`, `x-thread-id`. With none set it SHALL be `derived-` and 16 hex characters computed from the agent's name and the first 4,000 characters of the first user turn (or, with no user turn, of the first turn with text), so the requests of one conversation share an id.

#### Scenario: the agent names its session

- **WHEN** a model call has the header `x-session-id: sess-1`
- **THEN** its turns are stored under session `sess-1`

#### Scenario: no session header

- **WHEN** two calls from the same agent carry no session header and start with the same user message
- **THEN** both are stored under the same `derived-` id

### Requirement: The agent is named from the path or the user agent

The agent's name SHALL be the first path segment when the path starts `/<name>/v1/` or `/<name>/` followed by `messages`, `chat` or `responses`, where `<name>` is 2 to 31 lower-case letters, digits, `_` or `-`, begins with a letter or digit, and is not `v1`. Otherwise it SHALL come from the `User-Agent`: `claude-cli` or `claude-code` gives `claude-code`, `codex` gives `codex`, `opencode` gives `opencode`, `openai` gives `openai-sdk`. Otherwise it SHALL be `unknown`.

#### Scenario: a prefix names the agent

- **WHEN** a call is sent to `/claude-code/v1/messages`
- **THEN** the session's agent is `claude-code`

#### Scenario: nothing names the agent

- **WHEN** a call is sent to `/v1/messages` with a `User-Agent` that matches none of the known fragments
- **THEN** the session's agent is `unknown`

### Requirement: A session carries the task, project and repository that were current

With each recorded exchange the proxy SHALL save the session's agent, protocol and the request's `model`, together with wf's current task key, wf's current project, and a repository, all as the proxy process sees them at that moment. The repository SHALL be the current project's configured repository that holds the proxy's own working folder, or else that folder.

#### Scenario: a task is open

- **WHEN** an exchange is recorded while wf's current task is `PAN-1`
- **THEN** the session's task key is `PAN-1`

### Requirement: Only new turns are added to a session

Agents resend the whole history with each request. The proxy SHALL add to the store only the history turns the session does not already hold, compared as `memory/conversation-stores` defines, and SHALL always add the turns of the reply. It SHALL record `system` turns only from the first request of a session that has one.

#### Scenario: three requests whose system prompt changes each time

- **WHEN** a session sends the same user message "question" three times, each with a different system prompt, and gets the same reply each time
- **THEN** the session holds 5 turns: one `system`, one `user` and three `assistant`

### Requirement: The wf session a conversation belongs to is remembered

When a model call carries an `x-wf-session` header, the proxy SHALL append one JSON line with `wf` (that wf session id), `id` (the conversation's session id) and `at` (the time) to `~/.wf/state/agent-links.jsonl`, once per pair. A wf session id that is not 1 to 128 letters, digits, `.`, `_` or `-`, or a conversation id that is not 8 to 64 letters, digits or `-`, SHALL NOT be written.

#### Scenario: a session wf started

- **WHEN** a call arrives with `x-claude-code-session-id` set to a conversation id and `x-wf-session: wf-9`
- **THEN** that conversation is listed as one of `wf-9`'s

#### Scenario: a pair seen before, or an id that could not be one

- **WHEN** the same pair is recorded twice, or the wf session id is `wf/../x`, or the conversation id is `../../etc/passwd`
- **THEN** the pair is written once in the first case and not at all in the others

### Requirement: /_wf/health reports the proxy's state

`GET /_wf/health` SHALL answer a JSON object with `status` (`ok`), `store` (the name of the conversation store), `active_sessions` (how many sessions have an exchange not yet handed to the summarizer) and `upstream` (the provider addresses in use).

#### Scenario: the proxy is up

- **WHEN** a client sends `GET /_wf/health`
- **THEN** the answer is JSON with `status` equal to `ok`

### Requirement: /_wf/sessions lists captured sessions

`GET /_wf/sessions` SHALL answer a JSON array of at most 50 sessions from the store, each with `session_id`, `agent`, `protocol`, `model`, `task_key`, `project`, `repo`, `started_at` and `updated_at`. With `?task=<key>` it SHALL list only that task's sessions.

#### Scenario: one task's sessions

- **WHEN** a client sends `GET /_wf/sessions?task=PAN-1`
- **THEN** every session in the answer has `task_key` equal to `PAN-1`

### Requirement: /_wf/watch answers questions about agent sessions

`POST /_wf/watch` SHALL take a JSON object with an `op` and answer a JSON object with `ok`, and with `error` when `ok` is false. A body that is not JSON SHALL get status 400 and `{"ok": false, "error": "the request is not JSON"}`. Any other bad request SHALL get status 200 with `ok` false: `a request is an object` for JSON that is not an object, `no such op: '<op>'` for an unknown `op`. On this route a caller MAY ask about any agent session on the machine.

#### Scenario: a request that makes no sense

- **WHEN** the request is not an object, names the op `nothing`, or asks for the changes of a conversation that is not on the machine
- **THEN** the answer has `ok` false and the proxy keeps serving

#### Scenario: asked through the proxy

- **WHEN** a client posts `{"op": "sessions", "wf": "wf-9"}` to `/_wf/watch`
- **THEN** the answer has `ok` true

### Requirement: An error while answering a watch request is an answer

A git command that runs longer than 20 seconds while a watch request is answered SHALL give `ok` false with the error `git took too long`. Any other error raised while answering SHALL give `ok` false with the error `<error type>: <message>`. Neither SHALL stop the proxy.

#### Scenario: git hangs

- **WHEN** a `changes` request needs a git command that does not finish in 20 seconds
- **THEN** the answer is `{"ok": false, "error": "git took too long"}`

### Requirement: A conversation's transcript is found in the Claude config folders

The watch ops SHALL read a conversation from the Claude Code transcript file `projects/<any folder>/<id>.jsonl` in the first of these folders that has it: `~/.claude`, the folder in `CLAUDE_CONFIG_DIR`, every `~/.claude-*` folder, and each project's `claude_config_dir` from wf's config. An `id` that is not 8 to 64 letters, digits or `-` SHALL count as having no transcript.

#### Scenario: a transcript is found by its conversation id

- **WHEN** a config folder holds `projects/-repo/<id>.jsonl`, and the ids `nope-nope-nope` and `../x` are also asked for
- **THEN** the first is found and the other two have no transcript

### Requirement: The sessions op lists a wf session's conversations

With `op` `sessions` and `wf`, the answer SHALL give `sessions`: that wf session's conversations, oldest first; without `wf`, those of the last 200 recorded pairs, newest first. Each entry has `id`, `wf`, `cwd`, `title`, `size` and `mtime`, read from the conversation's transcript. A conversation whose transcript is not on the machine SHALL be left out. `title` SHALL be the name a person gave the session, else the name the harness gave it, else empty.

#### Scenario: a session with one conversation

- **WHEN** wf session `wf-1` has one conversation whose transcript is on the machine
- **THEN** the answer lists it with its id, `wf-1` and the folder it worked in

#### Scenario: a given name wins

- **WHEN** a transcript holds a harness title "Guessed", then a custom title "given", then another harness title
- **THEN** the title is "given"

### Requirement: The transcript op returns whole lines from a byte offset

With `op` `transcript`, `id` and `from` (a byte offset, default 0), the answer SHALL give `text`, `from` and `size`: at most 1 MiB of the transcript from that offset, ending at the end of a line. A line longer than 1 MiB SHALL come in pieces cut between characters. A `from` past the end of the file SHALL be answered with `from` 0 and empty text. A transcript that is not there SHALL give the error `the transcript is not on this machine`.

#### Scenario: reading on from where the last answer ended

- **WHEN** a transcript of three lines is read with a size limit of one and a half lines, then read again from the end of the first answer
- **THEN** the first answer is exactly the first line and the second starts at the second line

#### Scenario: a line longer than the limit

- **WHEN** the limit is 7 bytes and the line is forty two-byte characters
- **THEN** the answer is three whole characters

### Requirement: The changes op lists the repositories a session works in

With `op` `changes` and `id`, the answer SHALL give `repos`: first the git repository of the folder the conversation started in, then the repository of each absolute path in `paths` that its transcript names (at most 400 new paths looked at per request). Each has `root`, `branch`, `head` and `files`. A path the transcript does not name SHALL add no repository. With no repository at all the error SHALL be `it works in no git repository here`.

#### Scenario: a repository the transcript never names

- **WHEN** `paths` holds a folder the transcript names and a file in a repository it never names
- **THEN** `repos` holds the session's own repository and the named one only

### Requirement: Each changed file comes with its kind and line counts

Each entry of a repository's `files` SHALL have `path`, `code`, `added`, `removed` and `mtime`. `code` SHALL be `A` for a file that is untracked or newly added, `D` for a deleted one, `R` for a renamed one and `M` otherwise. `added` and `removed` SHALL be the lines changed against `HEAD`, or null where git gives no count (an untracked or binary file). `mtime` SHALL be null for a file that is gone.

#### Scenario: a modified, a deleted and a new file

- **WHEN** the session's repository has `src/a.txt` changed by 2 added and 1 removed lines, `gone.txt` deleted and `new.txt` untracked
- **THEN** the files are `src/a.txt` with code `M`, 2 and 1, `gone.txt` with `D` and `new.txt` with `A`

### Requirement: The file op returns a file's versions from inside the repository only

With `op` `file`, `id`, `root` and `path`, the answer SHALL give the file as it is now (`now`) and at `HEAD` (`head`), each null when there is none. `root` MUST be a repository the session works in, else the error is `not a repository this session works in`; with no `root` the session's first repository is used. `path` MUST stay inside `root` once links are followed, else the error is `not a file of the repository`.

#### Scenario: a changed file

- **WHEN** `src/a.txt` is asked for
- **THEN** `head` is "one\ntwo\n" and `now` is "one\nTWO\nthree\n"

#### Scenario: a file that is new, and one that is gone

- **WHEN** an untracked file and a deleted file are asked for
- **THEN** `head` is null for the first and `now` is null for the second

#### Scenario: a way out of the repository

- **WHEN** `path` is `../secret.txt`, an absolute path outside the root, empty, `src/../../secret.txt`, or a link inside the root that leads outside it
- **THEN** the answer has `ok` false

#### Scenario: a repository the session does not work in

- **WHEN** `root` is a repository the transcript never names
- **THEN** the answer is `{"ok": false, "error": "not a repository this session works in"}`

### Requirement: The file op shows a file at a commit

With a `rev` string, the `file` op SHALL give the file at that commit (`after`) and at the commit before it (`before`) in place of `now` and `head`. `rev` MUST be 4 to 64 hex characters, else the error SHALL be `not a commit`.

#### Scenario: a file at a commit

- **WHEN** `src/a.txt` is asked for with the `rev` of the commit that changed it
- **THEN** `before` is "one\ntwo\n" and `after` is "one\nTWO\nthree\n"

#### Scenario: a rev that is not a commit id

- **WHEN** `rev` is `HEAD; rm -rf`
- **THEN** the answer has `ok` false

### Requirement: Large and binary files are not sent by the file op

A version of a file that is larger than 2 MiB, or that has a zero byte in its first 8,000 bytes, SHALL come as `{"skipped": "too large", "bytes": <n>}` or `{"skipped": "binary", "bytes": <n>}` in place of its text.

#### Scenario: a binary file

- **WHEN** the file asked for is a picture
- **THEN** its version is an object with `skipped` equal to `binary`

### Requirement: The log op lists the commits made in a time span

With `op` `log`, `id`, `root`, `since` and `until` (seconds since 1970), the answer SHALL give `commits`, newest first and at most 200, each with `rev`, `time`, `subject` and `files` (each a `code` and a `path`). When `since` or `until` is not a number the error SHALL be `since and until are seconds since 1970`. `root` SHALL be checked as for the `file` op.

#### Scenario: two commits

- **WHEN** the repository has commits "first" and "second" and the span covers both
- **THEN** the commits are "second" then "first", and "second" lists `gone.txt` as `D`, `new.txt` as `A` and `src/a.txt` as `M`

#### Scenario: a span that is not numbers

- **WHEN** `since` is `"a"` and `until` is 1
- **THEN** the answer has `ok` false

### Requirement: The peek, pasted and fetch ops are asked by wf session

The `peek`, `pasted` and `fetch` ops SHALL take `wf`, a wf session id, and look at that session's conversations whose transcript is on the machine, newest first. Without a `wf` string the error SHALL be `not a session that can be asked about here`. When the session has no such conversation the error SHALL be `nothing is known of that session's agent on this machine`.

#### Scenario: a session nothing is known of

- **WHEN** a `peek` names a wf session that has no recorded conversation
- **THEN** the answer has `ok` false

### Requirement: The peek op shows a file or folder the session has to do with

With `op` `peek` and an absolute `path` (else the error is `a path to peek at is absolute`), the answer SHALL give a file's `size` and its first 8 MiB as base64 `data`, or for a folder `folder` true, its first 500 `entries` by name (a folder's name ends in `/`) and `more`. The path, with links followed, MUST be in the folder a conversation of the session worked in or in a repository it works in, or be named in its transcript. Otherwise the error SHALL be `not a file this session has to do with`.

#### Scenario: a file in the session's repository

- **WHEN** `src/a.txt` in the session's repository is peeked at
- **THEN** `data` decodes to the file's content and `size` is 14

#### Scenario: the session's folder

- **WHEN** the session's repository folder is peeked at
- **THEN** `folder` is true and `entries` holds `src/` and `new.txt`

#### Scenario: a file outside, before and after the transcript names it

- **WHEN** a file outside the repository is peeked at, and again after the transcript has named its path
- **THEN** the first answer has `ok` false and the second holds the file

#### Scenario: a link out of the folder, and a relative path

- **WHEN** the path is a link in the repository that leads outside it, or `relative.txt`
- **THEN** the answer has `ok` false

### Requirement: The fetch op returns a file a session made over ssh

With `op` `fetch`, `wf`, `remote` (`user@host`) and an absolute `path`, the answer SHALL give the file's `size` and its first 32 MiB as base64 `data`, got from that host by the ssh daemon (`tools/ssh-sessions`). One line of a transcript of the session MUST name both `remote` and `path`, as the answer of an `ssh_*` tool does; otherwise the error SHALL be `not a file this session made or changed over ssh`. When the daemon cannot give the file, the answer SHALL have `ok` false and say why.

#### Scenario: a file the session was told of, and another

- **WHEN** a file is fetched that an `ssh_exec` answer in the transcript lists, and then one on the same host that nothing names
- **THEN** the first answer holds the file and the second has `ok` false

### Requirement: The pasted op returns a picture pasted into a session

With `op` `pasted`, `wf` and a whole number `n` of 1 or more, the answer SHALL give the `media_type` and base64 `data` of the picture pasted as `[Image #n]`, from the wf session's latest conversation that has it. When `n` is not such a number, or no conversation has that picture, the answer SHALL have `ok` false.

#### Scenario: the second of two pictures

- **WHEN** a message has pictures pasted as 1 and 2 and `n` is 2
- **THEN** the answer is `{"ok": true, "media_type": "image/png", "data": "BBBB"}`, the second picture's data

#### Scenario: a number that is not there, or not a number

- **WHEN** `n` is 3, or the string `"1"`
- **THEN** the answer has `ok` false

### Requirement: wf proxy start runs the proxy as a background process

`wf proxy start` SHALL start the proxy detached from the shell, write its pid, host, port and start time to `~/.wf/state/proxy.pid`, append its output to `~/.wf/logs/proxy.log`, and check `/_wf/health` up to 20 times, 0.1 seconds apart, before it reports. When a proxy is already running it SHALL report that one and start nothing. When the new process exits during the checks it SHALL print `Proxy failed to start: exited <code>; see <log file>` and exit 1.

#### Scenario: the process dies on start

- **WHEN** the proxy process exits within the wait
- **THEN** the pid file is removed and the command exits 1 with `Proxy failed to start`

### Requirement: wf proxy start --foreground runs the proxy in the terminal

With `--foreground` (`-f`), `wf proxy start` SHALL print `Proxy listening on <address> (Ctrl-C to stop)`, write the pid file with its own pid, serve in the terminal until interrupted, and remove the pid file when it ends. When a proxy is already running it SHALL print the same line and return without serving.

#### Scenario: a proxy is already running

- **WHEN** `wf proxy start --foreground` runs while the background proxy is up
- **THEN** it prints the listening line and returns, and the running proxy is left as it was

### Requirement: The background proxy does not inherit a session's proxy settings

The detached proxy SHALL be started without `ANTHROPIC_BASE_URL`, `OPENAI_BASE_URL` and `ANTHROPIC_CUSTOM_HEADERS` in its environment, and with the rest of the caller's environment. Started from a task run with a credential proxy (see `runner/agent-service`), it SHALL also lose the variables that point at that proxy, which ends with the run.

#### Scenario: started from a session that goes through the proxy

- **WHEN** `ANTHROPIC_BASE_URL` points at the proxy and the proxy is started
- **THEN** the new process's environment has no `ANTHROPIC_BASE_URL` and still has `PATH`

### Requirement: wf proxy stop ends the proxy

`wf proxy stop` SHALL send the proxy `SIGTERM`, wait up to 10 seconds for it to exit, send `SIGKILL` if it has not, remove the pid file and print `Proxy stopped`. With no running proxy it SHALL print `Proxy was not running`. A proxy that is shutting down SHALL hand every session still active to the summarizer before it exits.

#### Scenario: nothing to stop

- **WHEN** `wf proxy stop` runs and there is no pid file
- **THEN** it prints `Proxy was not running`

### Requirement: wf proxy status shows what is running

`wf proxy status` SHALL print `Proxy not running` when there is none. Otherwise it SHALL print the proxy's address, pid and uptime, then from `/_wf/health` the store, the number of active sessions and each provider address, or a warning that the process is up but not answering `/_wf/health` yet. It SHALL end with the summarizer's last outcome and how many sessions are not summarized (see `memory/memory-ladder`).

#### Scenario: no proxy

- **WHEN** `wf proxy status` runs with no proxy running
- **THEN** it prints `Proxy not running` and a hint to run `wf proxy start`

### Requirement: wf proxy env prints the settings that route an agent through the proxy

`wf proxy env` SHALL print two lines: `export ANTHROPIC_BASE_URL=http://<host>:<port>` and `export OPENAI_BASE_URL=http://<host>:<port>/v1`, with the configured host and port, whether or not the proxy is running.

#### Scenario: default settings

- **WHEN** `wf proxy env` runs with no `proxy` settings
- **THEN** it prints `export ANTHROPIC_BASE_URL=http://127.0.0.1:8099` and `export OPENAI_BASE_URL=http://127.0.0.1:8099/v1`

### Requirement: wf proxy logs shows the end of the log

`wf proxy logs` SHALL print the last 40 lines of `~/.wf/logs/proxy.log`, or the number given with `--lines` (`-n`), and `(empty)` for a log with no lines. With no log file it SHALL print `No log yet at <path>`.

#### Scenario: no log yet

- **WHEN** `wf proxy logs` runs before the proxy has ever been started in the background
- **THEN** it prints `No log yet at` and the file's path

### Requirement: Sessions that wf starts go through the proxy

When wf prepares the environment of a Claude session it starts (`wf ai`, an agent run, a served Claude terminal), it SHALL set `ANTHROPIC_BASE_URL` to the proxy's address and `OPENAI_BASE_URL` to that address with `/v1`, starting the proxy first when it is not running. A variable that already has a value SHALL be left as it is. `proxy.enabled: false` SHALL turn this off, and `proxy.auto_start: false` SHALL keep wf from starting the proxy.

#### Scenario: the proxy cannot be started

- **WHEN** the proxy is not running and starting it fails
- **THEN** wf prints `Capture proxy unavailable; running without conversation capture`, sets no variable and starts the session

#### Scenario: the user exported their own endpoint

- **WHEN** `ANTHROPIC_BASE_URL` is already set when a session starts
- **THEN** it keeps its value

#### Scenario: capture is switched off

- **WHEN** `proxy.enabled` is false
- **THEN** no variable is set and the proxy is not started

#### Scenario: the proxy is down and may not be started

- **WHEN** `proxy.auto_start` is false and the proxy is not running
- **THEN** no variable is set, nothing is printed and the proxy is not started

### Requirement: Quiet sessions are handed to the summarizer

Every 30 seconds the proxy SHALL hand to the summarizer (`memory/memory-ladder`) each session that has had no recorded exchange for `proxy.idle_seconds` seconds (default 300). A session SHALL be handed over once per quiet period: a new exchange makes it due again.

#### Scenario: a session goes quiet

- **WHEN** a session's last exchange was more than 300 seconds ago and it has not been handed over since
- **THEN** the proxy asks the summarizer to summarize it and no longer counts it as active

### Requirement: Summaries that were missed are retried on a timer

When `proxy.ladder.backfill_every` is a number of seconds above 0 (default 0, which is off), the proxy SHALL, from 60 seconds after it starts and then at that interval, ask the summarizer for up to `proxy.ladder.backfill_batch` (default 5) sessions that have no summary. It SHALL leave out sessions that are still active and, until the proxy restarts, a session that has failed twice in passes that sign-in did not stop.

#### Scenario: the timer is not set

- **WHEN** `proxy.ladder.backfill_every` is absent
- **THEN** the proxy never retries missed summaries by itself

### Requirement: A retry pass is reported in the log

When a retry pass summarized a session or failed on one, the proxy SHALL print `[wf-proxy] backfill: <n> summarized, <n> failed, <n> left` to its log, whatever `proxy.verbose` is. A pass that raises an error SHALL print `[wf-proxy] backfill failed: <reason>`.

#### Scenario: a pass with nothing to do

- **WHEN** a retry pass finds no session without a summary
- **THEN** nothing is printed

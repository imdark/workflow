# agent-run-interaction Specification

## Purpose
A Claude Code agent run has no terminal, so it reaches the person who started it through NotesGraph. This spec covers the `run` MCP server wf gives every such run (`ask_user`, `approve`, `set_title`, `upload_artifact`), how a question waits for its answer, how instructions the person sends while the run works reach the model, and the Mac notification that lets a question be answered without opening NotesGraph.

## Requirements

### Requirement: The run server speaks MCP over stdio

`python -m workflow.deploy.agent_mcp` SHALL serve newline-delimited JSON-RPC on stdin and stdout. `initialize` SHALL answer the client's `protocolVersion` (default `2025-06-18`), `capabilities: {"tools": {}}` and the server name `notesgraph-run`; `tools/list` SHALL list `ask_user`, `upload_artifact`, `set_title` and `approve`; `ping` SHALL answer `{}`. Any other method with an id SHALL get error -32601. Notifications and lines that are not JSON SHALL get no answer.

#### Scenario: a client loads the server

- **WHEN** a client sends `initialize` with `protocolVersion` `2025-06-18`, then `notifications/initialized`, then `tools/list`
- **THEN** the first answer has that version and `capabilities` `{"tools": {}}`, the notification gets no answer, and the tools are `ask_user`, `approve`, `set_title` and `upload_artifact`

### Requirement: Each tool says what it takes

`tools/list` SHALL give each tool an input schema: `ask_user` takes `question` (required), `options` and `attachments` (lists of strings); `upload_artifact` takes `path` (required) and `name`; `set_title` takes `title` (required); `approve` takes `tool_name` and `input` (both required) and `tool_use_id`. The description of `ask_user` SHALL tell the agent to upload with `upload_artifact` first and pass the key in `attachments`.

#### Scenario: what ask_user advertises

- **WHEN** a client lists the tools
- **THEN** `ask_user` has an `attachments` property and its description names `upload_artifact`

### Requirement: The server reaches NotesGraph with the run's own connection

The server SHALL take its connection from the environment the runner sets: `NG_URL`, `NG_WORKSPACE`, `NG_JOB`, `NG_TOKEN`, `NG_JOB_DIR` and `NG_CLAIM_FILE`. Every request SHALL go to `<NG_URL>/api/registry/workspaces/<NG_WORKSPACE>/jobs/<NG_JOB>/...` with `Authorization: Bearer <NG_TOKEN>`.

#### Scenario: a question is asked over stdio

- **WHEN** the server is started with those variables and a client calls `ask_user` with "Go on?"
- **THEN** the question is posted to that job's `questions` route with the token as Bearer

### Requirement: What a run writes to its job carries the claim its runner holds

The `run` server, the steering hook and the push guard SHALL read the claim from the file `NG_CLAIM_FILE` names before each write, and SHALL send it as `claim` in the JSON body of `questions`, `title` and `steer/take`, and as the query parameter `claim` of `artifacts`. Polling a question and sending an answer given on the Mac SHALL carry none. With no such file (an older server) the calls SHALL leave `claim` out.

#### Scenario: each call of a claimed job

- **WHEN** the runner holds `claimSeq` 1 and the run asks a question, sets a title, takes instructions or uploads an artifact
- **THEN** the request carries `claim` 1

#### Scenario: the runner is given the job again

- **WHEN** the same runner claims the job again with `claimSeq` 2 while the run's server is running
- **THEN** that server's next call carries `claim` 2

### Requirement: A write refused for its claim is checked before the run is given up

When a write that carried a claim is answered 409, the caller SHALL read the claim file again, and the job too when the file holds the same claim or another runner's. If the job is the same runner's under a new claim, it SHALL send the write again with that claim; if not, the claim is lost. If the job cannot be read, the write SHALL count as failed.

#### Scenario: a call overtakes the answer to this runner's own claim

- **WHEN** a write with `claim` 1 is answered 409 and the job is read as claimed by the same runner with `claimSeq` 2
- **THEN** it is sent again with `claim` 2

#### Scenario: a second runner on the same machine took the job folder

- **WHEN** a write is answered 409 and the claim file now holds another runner's claim
- **THEN** that claim is not used, and the agent is told to stop

### Requirement: A run whose claim is lost tells its agent to stop

Once the claim is lost, a tool SHALL return the error "Stop: another runner has claimed this run. Do not continue the task.", the push guard SHALL refuse the push, and the steering hook SHALL print `{"continue": false, "stopReason": ...}`, or nothing for `Stop`.

#### Scenario: another runner claimed the job

- **WHEN** another runner claims the job and the agent then calls `set_title`, `ask_user`, `approve` or `upload_artifact`
- **THEN** the server changes nothing, and the result is the error that says to stop

#### Scenario: the hook after another runner claimed the job

- **WHEN** the event is `PostToolUse` and `steer/take` is answered 409
- **THEN** the output's `continue` is false, and the instructions stay on the server for the run that has the job

### Requirement: A waiting call does not hold up the others

Each `tools/call` SHALL be handled on its own thread, so that while one call waits for a person the server still answers `ping` and other calls.

#### Scenario: a ping while a question is open

- **WHEN** a client calls `ask_user`, and sends `ping` before the question is answered
- **THEN** the ping is answered, and the `ask_user` call is answered once the person replies

### Requirement: ask_user posts a question and waits for the answer

`ask_user` SHALL post `{kind: "question", text, detail: null, options}` to `.../questions`, then read `.../questions/<id>` every 2 seconds until it has `answeredAt`, and return the answer's text. `options` SHALL be the non-empty strings given, trimmed. A blank `question` SHALL return the error "question is required" and post nothing.

#### Scenario: a question answered after a while

- **WHEN** `ask_user` is called with "Go on?" and the person answers "yes" some polls later
- **THEN** one question of kind `question` with text "Go on?", `detail` null and no options was posted, it was polled at least twice, and the result is "yes" with `isError` false

### Requirement: A question can show artifacts

`ask_user` SHALL send `attachments` (artifact keys from `upload_artifact`) with the question only when the call gives some: non-empty strings, trimmed, at most the first 6.

#### Scenario: attachments given, not given, and too many

- **WHEN** `ask_user` is called with attachments `["agent-job-1-9f3c21ab04-preview.mp4", " ", 7]`, then with none, then with 10 keys
- **THEN** the first question carries that key and "7", the second has no `attachments` field, and the third carries the first 6 keys

### Requirement: approve puts a permission to the person

`approve` (Claude Code's permission prompt tool) SHALL post a question of kind `permission` with the text "Allow <tool_name>?" and, as `detail`, the tool's input as JSON, cut at 200,000 characters. When the answer has `allowed` true it SHALL return `{"behavior": "allow", "updatedInput": <the input>}`; otherwise `{"behavior": "deny", "message": "The user denied this."}` with " They said: <answer>" added when the person wrote something.

#### Scenario: allowed

- **WHEN** `approve` is called for `Bash` with input `{"command": "ls"}` and the person allows it
- **THEN** the question has kind `permission`, text "Allow Bash?" and a detail holding `"command": "ls"`, and the result is `{"behavior": "allow", "updatedInput": {"command": "ls"}}`

#### Scenario: denied with a note

- **WHEN** the person denies `rm -rf build` and writes "not on my laptop"
- **THEN** the result's behavior is `deny` and its message holds "not on my laptop"

### Requirement: A question answered as it is asked returns at once

When the server's answer to the post already has `answeredAt` (the person chose "Allow all", or the tool is one of the run's own), the call SHALL return it without polling, without a waiting file and without a notification.

#### Scenario: a permission allowed on the spot

- **WHEN** `approve` is called for `mcp__run__set_title` and the post comes back answered and allowed
- **THEN** the result's behavior is `allow`, nothing was polled, no `waiting-*` file exists and no notification was shown

### Requirement: A waiting question leaves a marker in the job folder

While a call waits, the server SHALL keep a file `waiting-<question id>` holding the question's text in `NG_JOB_DIR`, and SHALL delete it when the wait ends, however it ends. When `NG_JOB_DIR` is not set it SHALL keep no such file.

#### Scenario: the marker comes and goes

- **WHEN** `ask_user` waits on question `q1`
- **THEN** `waiting-q1` exists in the job folder during the wait and no `waiting-*` file is left after the answer

### Requirement: A question can wait as long as the person takes

A waiting `ask_user` or `approve` SHALL have no time limit of its own. When the call carries a `progressToken`, the server SHALL send `notifications/progress` on it at most once every 20 seconds, with a `progress` that goes up each time and the message "Waiting for the user to answer". Without a token it SHALL send none.

#### Scenario: progress while waiting

- **WHEN** `ask_user` is called with `progressToken` `tok-1` and the answer takes several progress intervals
- **THEN** at least 2 progress notifications are sent on `tok-1`, their `progress` values rise, and there are fewer of them than polls

#### Scenario: no token

- **WHEN** the call has no `progressToken`
- **THEN** no progress is sent

### Requirement: A run that is no longer running stops waiting

When a poll's `jobStatus` is anything but `running` and the question is unanswered, the call SHALL return the error "Stop: the run is <status>. Do not continue the task." A poll with no `jobStatus` counts as not running and reads "Stop: the run is None."

#### Scenario: the run was cancelled

- **WHEN** `ask_user` waits and the poll says `jobStatus` `cancelled`
- **THEN** the result is an error holding "Do not continue", and no `waiting-*` file is left

#### Scenario: a reply without the run's status

- **WHEN** a poll's reply holds the unanswered question and no `jobStatus`
- **THEN** the result is the error "Stop: the run is None. Do not continue the task."

### Requirement: A failed poll is not an answer

When a poll fails, by a network error, a cut reply or any error status (401 and 404 included), the server SHALL wait 2 seconds and poll again, with no limit on how many times. It SHALL NOT end the wait or treat the failure as a denial. Each request SHALL give up after 30 seconds.

#### Scenario: the connection is cut during a poll

- **WHEN** the first poll's reply is cut and the second poll says the question is answered
- **THEN** the call returns that answer, after 3 requests in all

### Requirement: A rate limit is waited out

When posting a question, a title or an answer gets status 429, 502, 503 or 504, the server SHALL send it again for up to 120 seconds, pausing for the `Retry-After` header kept between 1 and 30 seconds, or 5 seconds when the header is missing or not a number. After that the call SHALL fail with an error that names the status.

#### Scenario: two 429s, then allowed

- **WHEN** `approve` is rate limited twice and then answered allowed
- **THEN** the result's behavior is `allow` and the question was recorded once

#### Scenario: a limit that lasts

- **WHEN** every post is answered 429 past the retry time
- **THEN** the result is an error holding "429"

#### Scenario: Retry-After values

- **WHEN** `Retry-After` is "0", "7", "3600", missing, or a date
- **THEN** the pause is 1, 7, 30, 5 and 5 seconds

### Requirement: NotesGraph out of reach is an error result, not a crash

When NotesGraph cannot be reached for `ask_user`, `approve` or `set_title`, the call SHALL return an error result that starts "Could not reach NotesGraph to ask:". `ask_user` and `approve` SHALL return the same when posting the question gets an error status, or when a reply is not the JSON expected. For `approve` this is an error result, not a deny decision. The server SHALL always answer the call. A tool name it does not have SHALL return the error "unknown tool <name>".

#### Scenario: the connection is cut

- **WHEN** `ask_user`, `approve` or `set_title` is called and the server's reply is cut
- **THEN** each returns `isError` true with "Could not reach NotesGraph"

#### Scenario: a tool the server does not have

- **WHEN** `tools/call` names `delete_run`
- **THEN** the result is the error "unknown tool delete_run"

### Requirement: set_title renames the run

`set_title` SHALL post `{title}` to `.../title`, with the title's white space collapsed to single spaces, and return "Run renamed to: <the title the server kept>" at once. It SHALL NOT ask a question. A blank title SHALL return the error "title is required" and post nothing. An error status from the server SHALL return "Could not rename the run (<status>); carry on."

#### Scenario: a title with a line break

- **WHEN** `set_title` is called with a title that has leading spaces and a line break in the middle
- **THEN** the title posted to `/api/registry/workspaces/ws-1/jobs/job-1/title` is one line with single spaces, the result starts "Run renamed to:", and no question was asked

#### Scenario: a blank title

- **WHEN** the title is two spaces
- **THEN** the result is an error and nothing is posted

### Requirement: upload_artifact sends a file the run made

`upload_artifact` SHALL post the file's bytes to `.../artifacts?name=<name, URL-encoded>` with `Content-Type: application/octet-stream`, where the name is the `name` given or the file's own, and SHALL allow 600 seconds. On success it SHALL return the artifact's name, size, `key` and `url`, and say to pass the key in `ask_user`'s attachments.

#### Scenario: a preview clip

- **WHEN** `upload_artifact` is called with the path of `preview.mp4` and the server keeps it under the key `agent-job-1-9f3c21ab04-preview.mp4`
- **THEN** the bytes go to `/api/registry/workspaces/ws-1/jobs/job-1/artifacts?name=preview.mp4` as `application/octet-stream`, and the result holds "key: agent-job-1-9f3c21ab04-preview.mp4" and the artifact's url

#### Scenario: a name to show

- **WHEN** the call gives the name "cut 3 filmstrip.png"
- **THEN** the route ends `/artifacts?name=cut%203%20filmstrip.png`

### Requirement: A file that is missing or too big is not sent

`upload_artifact` SHALL send nothing and return an error when `path` is blank ("path is required"), when there is no file there ("no file at <path>"), or when the file is larger than 100 MiB (104,857,600 bytes), in which case the message gives the size and the limit and asks for a shorter or lower-resolution preview.

#### Scenario: no such file

- **WHEN** the path names a file that does not exist
- **THEN** the result is an error holding "no file at" and nothing is uploaded

#### Scenario: over the limit

- **WHEN** the file is larger than the limit
- **THEN** the result is an error holding "lower-resolution preview" and nothing is uploaded

### Requirement: Page snapshots under .verify stay on the machine

`upload_artifact` SHALL refuse a file whose name ends `.html` or `.htm` (any case) and which lies in a folder named `.verify` at any depth, judged both by the path given and by where a symbolic link leads. The error SHALL say the file "stays on this machine". Giving another `name` SHALL NOT get it through. Other files under `.verify`, and HTML elsewhere, SHALL be sent.

#### Scenario: a page snapshot

- **WHEN** the path is `.verify/evidence/<run>/002-after-1/after-1.html` or `after-1.HTM`, or the same file with the name "page.txt", or a link to it from outside `.verify`
- **THEN** each is refused with "stays on this machine" and nothing is uploaded

#### Scenario: what still goes up

- **WHEN** the path is that step's `after-1.png` or `after-1.console.json`, a `preview.html` in another folder, or a file named `.verify.html`
- **THEN** each is uploaded

### Requirement: A refused upload says what the server said

When the server answers an upload with status 404, the result SHALL be the error "This NotesGraph server does not take artifacts yet; describe the result in words instead." For any other status of 400 or more it SHALL be "NotesGraph refused the upload (HTTP <status>: <the server's message>).", also when the server hangs up before the body is all sent. When nothing can be sent it SHALL be "Could not send <file name> to NotesGraph: <reason>".

#### Scenario: the run is over

- **WHEN** the server answers 400 with the message "Job 'job-1' is done, not running"
- **THEN** the error holds "400" and that message, and not "Could not reach"

#### Scenario: refused before the body is read

- **WHEN** an 8 MiB file is uploaded and the server answers 400 "This run already sent 40 files; at most 40 per run." and closes the connection
- **THEN** the error holds "400" and "at most 40 per run", and not "Broken pipe"

#### Scenario: a server without artifacts

- **WHEN** the server answers 404
- **THEN** the error holds "does not take artifacts yet"

### Requirement: Instructions sent meanwhile come back with a tool's result

After `ask_user`, `upload_artifact` or `set_title` succeeds, the server SHALL post `{}` to `.../steer/take` and add the instructions it gets to the result: for one, "The user sent a new instruction while you were working: <text>" and "Take it into account from here on."; for several, a bulleted list under "The user sent new instructions while you were working:". A failed take SHALL add nothing, unless the claim is lost, which is the error above. `approve` SHALL NOT take any.

#### Scenario: one instruction during a question

- **WHEN** the person sent "Use the staging DB" and then answers the open question
- **THEN** the result is the answer, a blank line, "The user sent a new instruction while you were working: Use the staging DB" and "Take it into account from here on."

#### Scenario: it is not handed out twice

- **WHEN** `set_title` is called next with "Shows"
- **THEN** the result is just "Run renamed to: Shows"

#### Scenario: the take is cut

- **WHEN** the reply to `steer/take` is cut
- **THEN** no instructions are taken and nothing fails

### Requirement: Instructions reach the model after each tool call and at the stop

The hook `python -m workflow.deploy.steer_hook <job folder>/mcp.json` SHALL read the run's connection from the `run` server's environment in that file, take the waiting instructions, and print hook JSON on stdout. For `PostToolUse` (also when the event is not named) it SHALL print them as `hookSpecificOutput.additionalContext`. For `Stop` it SHALL print `{"decision": "block", "reason": <them>}`, which sends the agent back to work. With nothing to say it SHALL print nothing.

#### Scenario: two instructions after a tool call

- **WHEN** the event is `PostToolUse` and the person sent "Skip tests" and "Open a draft PR"
- **THEN** the output's `hookEventName` is `PostToolUse` and its `additionalContext` holds "- Skip tests" and "- Open a draft PR" on following lines

#### Scenario: an instruction as the agent wraps up

- **WHEN** the event is `Stop` and the person sent "Also update the README"
- **THEN** the output's `decision` is `block`

#### Scenario: nothing was sent

- **WHEN** either event fires and no instruction waits
- **THEN** nothing is printed

### Requirement: The steering hook never fails the run

The steering hook SHALL exit 0 and print no instructions when it is given no config path, when its config file is missing or unreadable, or when NotesGraph cannot be reached. Input that is not a JSON object SHALL be read as an empty `PostToolUse` event.

#### Scenario: no config and no server

- **WHEN** the hook is given a path that does not exist, and then a config that points at a port nothing listens on with the input "not json"
- **THEN** both runs exit 0 and print nothing

### Requirement: A Mac notifies about a question left open

On macOS, once a question has waited 5 seconds unanswered, the server SHALL show a notification headed "Agent has a question" or "Agent needs permission", with the title this run was last given by `set_title` as its subtitle and the question's text. A question answered sooner SHALL show nothing. `NG_NOTIFY=0`, or any other system, SHALL show nothing.

#### Scenario: a named run asks and wants permission

- **WHEN** the run was titled "Pick a show", then asks "Go on?" and wants to run `Bash`, and neither is answered at once
- **THEN** the notifications are ("Agent has a question", "Pick a show", "Go on?") and ("Agent needs permission", "Pick a show", "Allow Bash?")

#### Scenario: answered before the wait is up

- **WHEN** the answer arrives in 0.1 seconds and the notification wait is 0.5 seconds
- **THEN** no notification is shown

### Requirement: The notification can be answered on the Mac when Swift is installed

The server SHALL build the app "NotesGraph Agent.app" from its Swift source with `swiftc` on first use, keep it under `~/Library/Caches/wf/ask-notifier/`, rebuild it when the source changes, and start it through `open -n -W` with the whole question. Without `swiftc`, or when the build fails, it SHALL show a plain notification with the sound "Glass" and the text cut at 300 characters. Nothing it starts SHALL write to the server's stdout.

#### Scenario: the app is opened with the question

- **WHEN** a permission for `Bash` with detail `{"command":"ls"}` and question id `q/1` is shown
- **THEN** the command starts `open -n -W`, the question passed has id `q_1`, kind `permission`, that detail and the server's process id, and stdout is not inherited

#### Scenario: no swiftc

- **WHEN** the app cannot be built
- **THEN** a plain notification with the heading and text is shown

### Requirement: An answer given on the Mac is sent to NotesGraph

When the person answers in the Mac app, the server SHALL post the reply to `.../questions/<id>/answer`: `{answer}` for a question, `{allowed}` for a permission, with `allowAll: true` or an `answer` note when given. Status 400 (answered in NotesGraph meanwhile) SHALL be ignored; any other failure SHALL show the notification "Could not send your answer". When the app says notifications are off for it, the server SHALL show the plain notification and post nothing.

#### Scenario: a choice picked on the Mac

- **WHEN** nobody answers in NotesGraph and the person picks "Breaking Bad" on the Mac
- **THEN** `{"answer": "Breaking Bad"}` is posted to `/api/registry/workspaces/ws-1/jobs/job-1/questions/q1/answer` and the tool returns "Breaking Bad"

#### Scenario: a permission allowed on the Mac

- **WHEN** the person allows a `Bash` call on the Mac
- **THEN** `{"allowed": true}` is posted and the tool returns behavior `allow`

#### Scenario: notifications are off for the app

- **WHEN** the app answers `{"shown": false}`
- **THEN** the plain notification is shown and no answer is posted

### Requirement: A question answered elsewhere leaves the Mac

When the wait ends without the Mac's answer, the server SHALL create `<question id>.cancel` beside the app's files, and the app SHALL remove its notification and any open dialog and quit. The app SHALL also quit when the server's process is gone. The app's answer and cancel files SHALL be deleted afterwards.

#### Scenario: answered in NotesGraph

- **WHEN** the question is answered in NotesGraph while the Mac notification is up
- **THEN** the notification is taken away, the tool returns the answer, and nothing is posted to `/answer`

#### Scenario: nothing is left behind

- **WHEN** a Mac question is taken away
- **THEN** it reports no answer and the `questions` folder is empty

### Requirement: The Mac app offers every way to answer

The app's notification SHALL carry Allow, Allow all and Deny for a permission, and Reply for a question. A click on it SHALL open a dialog with the whole question, the tool's input laid out to read, a box to type in, a button for each option, and Later, which puts the notification back without a sound. For a permission the notification's text SHALL add what the tool says it is doing, or its command.

#### Scenario: a permission's buttons

- **WHEN** a permission is shown and the person chooses "Allow all"
- **THEN** the app answers `{"allowed": true, "allowAll": true}`

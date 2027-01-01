# gale-control Specification

## Purpose
Gale is the editor. A Gale that is open joins its NotesGraph workspace's live channel, and these tools reach it there, so an agent on one machine can drive the Gale on another machine or on a phone: see what it shows, open files and pages, lay out panes, put up widgets and buttons, build 3D scenes and send files. wf only carries the request and the answer; what each request does is Gale's.

## Requirements

### Requirement: The wf-tools server offers ten Gale tools

The `wf-tools` MCP server SHALL offer the tools `gale_list`, `gale_state`, `gale_show`, `gale_widget`, `gale_button`, `gale_resize`, `gale_view`, `gale_scene`, `gale_scene_look` and `gale_send`. Each SHALL answer with text: JSON indented by 2 when it worked, or `Error: <reason>` when it did not, and SHALL NOT raise.

#### Scenario: the tools are registered

- **WHEN** the Gale tools are added to an MCP server
- **THEN** `gale_list`, `gale_state`, `gale_show`, `gale_widget`, `gale_button`, `gale_resize`, `gale_view` and `gale_send` are among its tools

#### Scenario: an error is text

- **WHEN** `gale_send` is called with the path `/no/such/file`
- **THEN** the answer is text that starts with `Error:`

### Requirement: The tools use wf's NotesGraph login

The tools SHALL connect to `deploy.notesgraph.url` (else the hosted NotesGraph app) for the workspace `deploy.notesgraph.workspace`, with the token saved by `wf deploy notes-login`. With no workspace or no token a tool SHALL answer "Error: wf has no NotesGraph login: set deploy.notesgraph.workspace and run 'wf deploy notes-login <token>'".

#### Scenario: no token saved

- **WHEN** a Gale tool is called on a machine with a workspace configured and no saved token
- **THEN** the answer is an error that names `wf deploy notes-login`

### Requirement: Each tool call is one short connection to NotesGraph

For each request wf SHALL open a new socket.io connection to the NotesGraph address over the websocket transport, with the header `Authorization: Bearer <token>`, send one event with `workspaceId` in its body and wait for the gateway's acknowledgement, and, once connected, SHALL disconnect when the request is over, whether it worked or not. Connecting and the acknowledgement SHALL each be given 15 seconds, and a connection that drops SHALL NOT be opened again.

#### Scenario: a call that worked

- **WHEN** a `show` request is sent and answered
- **THEN** the connection carried the Bearer token and is closed afterwards

### Requirement: gale_list asks NotesGraph which Gales are open

`gale_list` SHALL send the event `gale:list` and answer with the `data` of the gateway's acknowledgement, which lists the open Gales.

#### Scenario: one Gale open

- **WHEN** the gateway acknowledges `gale:list` with `{"data": {"gales": [{"name": "laptop"}]}}`
- **THEN** the tool's answer holds `gales` with the one entry named `laptop`

### Requirement: Every other tool sends one gale:call with an op and its arguments

Every tool but `gale_list` SHALL send the event `gale:call` with `op`, `args`, and `gale` when the caller named one (a Gale's name or platform). Arguments the caller left unset SHALL be left out of `args`. With no `gale`, the choice of Gale is NotesGraph's.

#### Scenario: a call to a named Gale

- **WHEN** `show` is requested with `path` `/a`, no `side`, and the Gale `phone`, in workspace `w`
- **THEN** the event sent is `gale:call` with `{"workspaceId": "w", "op": "show", "args": {"path": "/a"}, "gale": "phone"}`

### Requirement: The Gale's own reply is waited for, for 20 seconds

After the gateway acknowledges a `gale:call` with a `callId`, wf SHALL wait for the event `gale:reply` with that `callId`, including one that arrived before the acknowledgement, and SHALL answer `{"gale": <the Gale the gateway named>, "result": <the reply's data>}`. When 20 seconds pass with no reply on the connection, the wait starting again at a reply to another call, it SHALL answer "Error: <Gale's name> did not answer within 20s", with "the Gale" when the gateway named none.

#### Scenario: the reply comes first

- **WHEN** the Gale's reply `{"ok": true, "data": {"shown": true}}` arrives before the gateway's acknowledgement naming the Gale `laptop`
- **THEN** the answer is `{"gale": {"name": "laptop"}, "result": {"shown": true}}`

#### Scenario: no reply

- **WHEN** the gateway acknowledges the call and no reply comes in the time allowed
- **THEN** the request fails with "did not answer"

### Requirement: What NotesGraph or the Gale refuses comes back as the error

When the gateway's acknowledgement holds an `error`, the tool SHALL answer `Error:` with that error's `message`, or with the error as text when it has none. When the acknowledgement is not an object, the answer SHALL be "Error: NotesGraph did not answer". When the Gale's reply has `ok` false, the answer SHALL be `Error:` with the reply's `error`, else "the Gale could not do that".

#### Scenario: no Gale is open

- **WHEN** the gateway acknowledges with the error message "No Gale is open in this workspace"
- **THEN** the request fails with that message

#### Scenario: the Gale refuses

- **WHEN** the Gale replies `{"ok": false, "error": "there is no /a"}`
- **THEN** the request fails with "there is no /a"

### Requirement: gale_state asks a Gale what it shows

`gale_state` SHALL send the op `state` with no arguments and answer with the Gale's reply.

#### Scenario: a look at a Gale

- **WHEN** `gale_state` is called
- **THEN** the event sent is `gale:call` with `op` `state` and empty `args`

### Requirement: gale_show opens a file, page, note, session or tab

`gale_show` SHALL send the op `show` with those of `path`, `url`, `note`, `session`, `tab` and `side` that the caller gave.

#### Scenario: a file

- **WHEN** `gale_show` is called with `path` `/a` only
- **THEN** the `args` sent are `{"path": "/a"}`

### Requirement: gale_resize moves a line between panes or resizes the window

`gale_resize` SHALL send the op `resize` with those of `line`, `share`, `width` and `height` that the caller gave.

#### Scenario: a line moved

- **WHEN** `gale_resize` is called with `line` 1 and `share` 0.3
- **THEN** the `args` sent are `{"line": 1, "share": 0.3}`

### Requirement: gale_view brings back a saved view, or saves one

`gale_view` SHALL send the op `view` with `name`. With `save` true it SHALL add `save: true`; otherwise `save` SHALL be left out.

#### Scenario: bringing a view back

- **WHEN** `gale_view` is called with `name` `review` and no `save`
- **THEN** the `args` sent are `{"name": "review"}`

### Requirement: gale_widget puts a page of HTML in Gale

`gale_widget` SHALL send the op `widget` with `title`, `html` and, when given, `side`, and answer with the Gale's reply.

#### Scenario: a plain widget

- **WHEN** `gale_widget` is called with the title "Board" and `<p>hi</p>`, and the Gale replies with the file `/w/x.html`
- **THEN** the answer's `result` is `{"file": "/w/x.html"}` and one event was sent

### Requirement: A widget whose links Gale would ignore is answered with a warning

When the widget's HTML holds `gale:` and the reply names its `file`, wf SHALL wait 1.5 seconds, send the op `state` to the same Gale, and add a `warning` to the answer when any entry of the state's `tabs` whose `at`, percent-decoded, is `file://<file>` has a `kind` other than `widget`. The warning SHALL say the page's `gale:` links do nothing when pressed. When that `state` call fails the answer SHALL be the widget's reply with no warning.

#### Scenario: a widget file under a folder with a space in its name

- **WHEN** the widget's file is in a folder named "Application Support" and the state lists a tab at the same address with `%20`, of kind `page`
- **THEN** the answer holds a `warning` with "do NOTHING when pressed" and still holds the `result`

#### Scenario: Gale takes the page for a widget

- **WHEN** the state lists the widget's tab with kind `widget`
- **THEN** the answer has no `warning`

#### Scenario: the look at the state fails

- **WHEN** the Gale answers the `state` call with `{"ok": false, "error": "busy"}`
- **THEN** the answer is the widget's own, `{"gale": {"name": "laptop"}, "result": {"file": …}}`

### Requirement: gale_button puts up a widget that is one button running one command

`gale_button` SHALL build a whole HTML page that is a single link to `gale:run` for `cmd` (with `on` and `cwd` when given), showing `label` and, when given, `note`, in the colour `color` (`red`, `green`, `blue` or `grey`; default `grey`), and SHALL send it as `gale_widget` does, with the same check. The title, label, note and link SHALL be HTML-escaped, and the command SHALL appear on the page only inside the link.

#### Scenario: a stop button

- **WHEN** the title is `Stop <it>`, the label `STOP & GO`, the command `ssh rig ./stop && echo done`, the note `halts <both> arms` and the colour `red`
- **THEN** the page holds `href="gale:run?cmd=ssh%20rig%20.%2Fstop%20%26%26%20echo%20done"`, `STOP &amp; GO`, `halts &lt;both&gt; arms` and `<title>Stop &lt;it&gt;</title>`, and the text `ssh rig` nowhere

#### Scenario: the button is sent as a widget

- **WHEN** `gale_button` is called with the title "Stop", the label "STOP", the command `ssh rig ./stop` and `side` `bottom`
- **THEN** a `widget` op is sent with that title, that side and the button's page as `html`, followed by a `state` op

### Requirement: A button that could not work is refused before anything is sent

`gale_button` SHALL answer an error and send nothing when the label is empty or only white space ("a button needs the words on it (label)"), the command is empty or only white space ("a button needs the command a press runs (cmd)"), the command holds a line break ("the command must be one line: join its steps with && or ; or put them in a script"), or the colour is not one of the four ("color must be one of red, green, blue, grey, not <color>").

#### Scenario: a command of two lines

- **WHEN** `gale_button` is called with a command of two lines
- **THEN** the answer starts "Error: the command must be one line" and no event is sent

### Requirement: A run link escapes every character Gale could misread

The link SHALL be `gale:run?cmd=<cmd>`, followed by `&on=<machine>` and `&cwd=<folder>` when given, with every character of each value percent-encoded except letters, digits, `_`, `.`, `-` and `~`, so a space is `%20` and a `+` is `%2B`.

#### Scenario: a command with +, & and =

- **WHEN** the command is `/opt/bin/x -p a+b 'c d' && echo e=f`, `on` is `lap top` and `cwd` is `/a b`
- **THEN** the link is `gale:run?cmd=%2Fopt%2Fbin%2Fx%20-p%20a%2Bb%20%27c%20d%27%20%26%26%20echo%20e%3Df&on=lap%20top&cwd=%2Fa%20b`

#### Scenario: a bare command

- **WHEN** the command is `ls` with no machine and no folder
- **THEN** the link is `gale:run?cmd=ls`

### Requirement: gale_scene sends a scene's changes in one call

`gale_scene` SHALL send the op `scene` with `name`, `ops` (the caller's changes, in order) and, when given, `side`. With `show` false it SHALL add `show: false`; otherwise `show` SHALL be left out. A change without a `model` SHALL be sent as given.

#### Scenario: a box added

- **WHEN** `gale_scene` is called for the scene "Shop" with `side` `right` and a change that adds a box
- **THEN** one `scene` op is sent with `name` "Shop", `side` `right`, and that change unchanged

### Requirement: A scene's model file is read on the agent's machine and sent inside the call

A change with `model` SHALL have the file at that path (a leading `~` expanded) read and sent as base64 under `glb`, with `model` removed. A path not ending in `.glb`, in any case, SHALL fail with "<path>: a model is a .glb file (glTF binary); export one as that". A file over 6 MiB (6 × 1,024 × 1,024 bytes) SHALL fail with "<path> is <n> KB; models over 6 MB are not sent". A file that cannot be read SHALL fail too. On any of these nothing SHALL be sent.

#### Scenario: a part exported as glb

- **WHEN** a change names the model `part.glb` and a position
- **THEN** the change sent has no `model`, a `glb` that decodes to the file's bytes, and the same position

#### Scenario: a model that is not a glb

- **WHEN** a change names the model `part.stl`
- **THEN** the answer holds "glTF binary" and no event is sent

### Requirement: gale_scene_look asks what a scene holds

`gale_scene_look` SHALL send the op `scene` with `name`, an empty `ops` list and `look: true`.

#### Scenario: a look at a scene

- **WHEN** `gale_scene_look` is called for "Shop"
- **THEN** the `args` sent are `{"name": "Shop", "ops": [], "look": true}`

### Requirement: gale_send sends a file of at most 6 MiB to a Gale

`gale_send` SHALL read the file at `path` on the machine where wf runs (a leading `~` expanded) and send the op `send` with `name` (the given name, else the file's own), `data` (the bytes as base64) and, when given, `side`. With `open` false it SHALL add `open: false`; otherwise `open` SHALL be left out. A file over 6 MiB SHALL fail with "files over 6 MB are not sent", and a file that cannot be read SHALL fail, with nothing sent.

#### Scenario: a file that is not there

- **WHEN** `gale_send` is called with `/no/such/file`
- **THEN** the answer starts with `Error:`

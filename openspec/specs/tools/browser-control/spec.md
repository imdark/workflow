# browser-control Specification

## Purpose
Drives the Chrome the user already has open, with their own logins, instead of a fresh automated browser. A small daemon on the machine keeps one connection to Chrome's remote debugging port and works in one tab at a time: open a URL, read the page, click, type, press keys, wait, take a screenshot, read cookies. `wf browser` commands and wf's own automations (the Slack ones, for instance) call it over local HTTP. It never attaches to tabs it was not pointed at, so a profile with dozens of tabs stays untouched.

## Requirements

### Requirement: The daemon serves JSON on a local port

The daemon SHALL listen on `127.0.0.1`, port 18765 unless `BROWSER_DAEMON_PORT` names another, and answer `GET /health` with `{"status": "ok"}` without contacting Chrome. On start it SHALL write its process id and port to `~/.wf/browser/state`, log to `~/.wf/browser/daemon.log` and print `Browser daemon started on port <port>`.

#### Scenario: health with no Chrome

- **WHEN** `GET /health` is asked while no Chrome is reachable
- **THEN** the answer is `{"status": "ok"}`

### Requirement: Success and failure have one JSON shape each

Every other route SHALL answer `{"status": "ok", ...}` with its fields on success. A failure inside a route SHALL be answered as `{"status": "error", "error": "<message>"}` with HTTP status 500 unless stated otherwise, never as an HTML error page; a failure the daemon did not expect SHALL read `<error type>: <message>`. A request with no body or a body that is not a JSON object SHALL be read as an empty object.

#### Scenario: waiting for text that never appears

- **WHEN** `POST /wait` is called with `text: "NoSuchTextOnThisPage"` and `timeout: 1000`
- **THEN** the answer has HTTP status 500 and a JSON body with `status: "error"`

### Requirement: Chrome is found from the environment, its debugging port or its profile

On first use the daemon SHALL connect to the websocket in `CHROME_WS_ENDPOINT` when set. Otherwise it SHALL ask `http://localhost:<port>/json/version` (`CHROME_DEBUG_PORT`, default 9222) for 3 seconds, and failing that read the `DevToolsActivePort` file of the Chrome, Chromium, Edge and Brave profile folders, `CHROME_USER_DATA_DIR` first. When `CHROME_DEBUG_PORT` is set, only a file naming that port counts.

#### Scenario: a Chrome switched to debugging from its own settings

- **WHEN** `/json/version` answers 404 and the profile's `DevToolsActivePort` holds the port and `/devtools/browser/abc`
- **THEN** the endpoint used is `ws://127.0.0.1:<port>/devtools/browser/abc`

#### Scenario: a file for another port

- **WHEN** the file names port 9222 and the port asked for is 9333
- **THEN** the file is not used

### Requirement: Stale and malformed port files are skipped

A `DevToolsActivePort` file SHALL be skipped when it is missing, when its first line is not a port number, when its second line is not a path starting with `/`, or when nothing listens on its port (Chrome leaves the file behind when it quits). The first file that passes SHALL be used.

#### Scenario: three bad files and a good one

- **WHEN** the candidates are an absent file, one reading `not a port`, one with a port and no path, and one with `9555` and `/devtools/browser/xyz`
- **THEN** the endpoint is `ws://127.0.0.1:9555/devtools/browser/xyz`

#### Scenario: nothing listens

- **WHEN** the file is well formed but nothing listens on its port
- **THEN** it is not used

### Requirement: A Chrome that cannot be found or does not accept says what to do

When no Chrome is found, the request SHALL fail with a message that names what was tried and says to turn remote debugging on at `chrome://inspect/#remote-debugging`, start Chrome with `--remote-debugging-port`, or set `CHROME_WS_ENDPOINT`. When Chrome does not accept the connection within `CHROME_CONNECT_TIMEOUT` seconds (default 120), it SHALL fail saying Chrome is probably showing an `Allow remote debugging?` prompt: click Allow and retry.

#### Scenario: no Chrome anywhere

- **WHEN** nothing answers on the debugging port and no profile file is found
- **THEN** the error mentions `chrome://inspect`

#### Scenario: Chrome holds the handshake open

- **WHEN** Chrome does not complete the websocket handshake within the connect timeout
- **THEN** the error mentions `Allow remote debugging`

### Requirement: What Chrome refuses or does not answer is passed on by name

When Chrome answers a command with an error, the request SHALL fail with `<command>: <Chrome's message>`. When Chrome does not answer a command within its limit (60 seconds unless a route says otherwise), it SHALL fail with `<command> timed out after <n>s`. When the websocket cannot be opened, it SHALL fail with `could not connect to Chrome at <endpoint>: <reason>`.

#### Scenario: a command Chrome never answers

- **WHEN** Chrome accepts a command and sends no answer for 60 seconds
- **THEN** the route answers HTTP 500 with an error ending `timed out after 60s`

### Requirement: The daemon attaches to one tab only

The daemon SHALL list tabs without attaching to them, and SHALL attach only to the tab it works in (the current tab). A command that needs a tab when none is current SHALL use the first open page tab, and SHALL open a blank tab when there is none.

#### Scenario: listing pages

- **WHEN** `POST /pages` is called on a browser with two page tabs and a service worker
- **THEN** the two page tabs are returned and Chrome was only asked for its target list

#### Scenario: selecting then evaluating

- **WHEN** the tab whose URL contains `console.example` is selected and a script is evaluated
- **THEN** the script runs in that tab and that is the only tab ever attached to

### Requirement: A dropped connection is reopened and the same tab is used again

When Chrome closes the connection, or answers that the tab's session is not known, the daemon SHALL connect again on the next command, attach again to the same tab when it still exists, and run the command once more.

#### Scenario: Chrome drops every connection

- **WHEN** a tab was selected, Chrome drops the connection, and `POST /eval` is called with `script: "1"`
- **THEN** the answer is ok, the script ran in the same tab, and Chrome saw a second connection

### Requirement: PUT /open opens a URL in a new tab and makes it current

`PUT /open` SHALL take `url`, `background` (default false; true opens the tab without bringing it to the front) and `timeout` in milliseconds (default 60,000). It SHALL open a new tab, make it current, load the URL and answer with `url` and `loaded`, which is false when the page's load event has not fired within the timeout. A navigation Chrome reports as failed, or a document answered with HTTP status 400 or more, SHALL be an error (`HTTP <status>` for the latter).

#### Scenario: a page opens

- **WHEN** `PUT /open` is called with `url: "https://example.com"`
- **THEN** the answer is `status: "ok"` with the same `url`

### Requirement: POST /pages and /select_page list tabs and pick the current one

`POST /pages` SHALL return `pages`, each with `url`, `title`, `id` and `current`. `POST /select_page` SHALL make current the first tab whose id equals `id`, whose URL contains `url_contains`, or whose title contains `title_contains`, and answer with its `url`, `title` and `id`. With no match it SHALL answer HTTP 404 with the error `no matching page`.

#### Scenario: the current tab is marked

- **WHEN** the second of two tabs was selected and pages are listed
- **THEN** `current` is false for the first and true for the second

#### Scenario: no tab matches

- **WHEN** `POST /select_page` is called with `url_contains: "nowhere.example"`
- **THEN** the answer is HTTP 404 with `status: "error"`

### Requirement: POST /close_page closes the current tab

`POST /close_page` SHALL close the tab the daemon is attached to and no other, leave no tab current, and answer with the closed tab's `id`. With no current tab it SHALL answer HTTP 400 with the error `no current page`.

#### Scenario: nothing is current

- **WHEN** `POST /close_page` is called before any tab was opened or selected
- **THEN** the answer is HTTP 400 with `no current page`

### Requirement: POST /eval runs a function or an expression in the current tab

`POST /eval` SHALL take `script` and `timeout` in milliseconds (default 60,000). A script that starts with `function` or `async `, or contains `=>`, SHALL be called as a function; anything else SHALL be evaluated as written. Promises SHALL be awaited. The answer SHALL carry `value` (the result as JSON) and `result` (the same value as Python prints it, so true reads `True`). A script that throws SHALL be an error carrying the exception's description.

#### Scenario: a function and an expression

- **WHEN** the scripts are `() => document.title` and `2 + 2`
- **THEN** the first is sent to the page wrapped in a call and the second as written

### Requirement: POST /click clicks an element by CSS selector

`POST /click` SHALL take `uid`, a CSS selector, and `mode`. In `mouse` mode (the default) it SHALL scroll the first matching element into view and send a real mouse move, press and release at its centre. In `dom` mode it SHALL dispatch pointer, mouse and click events on the element from script, which also reaches a tab in the background. When nothing matches it SHALL answer the error `no element matches selector: <selector>`.

#### Scenario: a selector that matches nothing

- **WHEN** `POST /click` is called with `uid: "nonexistent-element-12345"` on a page without such an element
- **THEN** the answer is HTTP 500 with `status: "error"`, as JSON

### Requirement: POST /fill and /insert_text type text as one input event

`POST /fill` SHALL scroll the first element matching `uid` into view, focus it and insert `value` at the cursor, answering the error `no element matches selector: <selector>` when nothing matches. `POST /insert_text` SHALL insert `text` into whatever has focus. Neither clears what is already there.

#### Scenario: fill a field that is not there

- **WHEN** `POST /fill` is called with a selector no element matches
- **THEN** the answer is an error and nothing is typed

### Requirement: POST /press presses a key with its modifiers

`POST /press` SHALL take `key`: a key, or modifiers and a key joined by `+` (`Enter`, `Escape`, `Control+C`, `Meta+v`). Modifiers are `Alt`, `Control`, `Meta` and `Shift`, pressed in order and released in reverse after the key. With a modifier other than Shift held, the key SHALL send no text, so it acts as a shortcut. A modifier of another name SHALL fail with `unknown modifier: '<name>'`.

#### Scenario: Enter, a letter and a shortcut

- **WHEN** the keys are `Enter`, `a`, and `a` with Control held
- **THEN** Enter is key code 13 with a carriage return as text, `a` types `a`, and Control+a is key code 65 with no text

### Requirement: Keys are named as the page's keyboard events name them

A key for `POST /press` SHALL be one character, or one of `Enter`, `Tab`, `Escape`, `Backspace`, `Delete`, `Space`, `ArrowLeft`, `ArrowUp`, `ArrowRight`, `ArrowDown`, `Home`, `End`, `PageUp`, `PageDown`, `Insert`, `Shift`, `Control`, `Alt`, `Meta` and `F1` to `F12`. Any other name SHALL fail with `unknown key: '<name>'`.

#### Scenario: a key that does not exist

- **WHEN** the key is `NoSuchKey`
- **THEN** it fails with `unknown key`

### Requirement: POST /hover, /real_click and /scroll send mouse input at a point

`POST /hover` SHALL move the mouse to (`x`, `y`) in the page's viewport. `POST /real_click` SHALL move, press and release the left button there. `POST /scroll` SHALL turn the wheel by `deltaY` (default 1,000) at (`x`, `y`) (default 640, 400).

#### Scenario: a click at a point

- **WHEN** `POST /real_click` is called with `x: 200` and `y: 300`
- **THEN** a mouse move, a left press and a left release are sent at (200, 300)

### Requirement: POST /wait waits for text or a selector

`POST /wait` SHALL take `text` or `selector`, and `timeout` in milliseconds (default 30,000). It SHALL check every 0.1 seconds whether the page's visible text contains `text`, or whether `selector` (which wins when both are given) matches an element, and answer ok as soon as it does. At the timeout it SHALL answer the error `timed out after <n>s waiting for text '<text>'` or `... selector '<selector>'`. With neither it SHALL answer HTTP 400 with `pass either 'text' or 'selector'`.

#### Scenario: text that is on the page

- **WHEN** a page showing `Example` is open and `POST /wait` is called with `text: "Example"` and `timeout: 5000`
- **THEN** the answer is HTTP 200

#### Scenario: neither argument

- **WHEN** `POST /wait` is called with an empty object
- **THEN** the answer is HTTP 400 with `status: "error"`

### Requirement: POST /screenshot saves a picture of the current tab

`POST /screenshot` SHALL write a picture of the current tab to the path `output` (default `screenshot.png`) as PNG, or as JPEG when the name ends `.jpg` or `.jpeg`, and answer with `saved_path`. Another extension SHALL be the error `unsupported screenshot format: <ext> (use .png or .jpg)`. When Chrome does not deliver the picture in 20 seconds the error SHALL add that Chrome does not paint tabs in the background and to bring the tab to the front.

#### Scenario: an unsupported format

- **WHEN** `POST /screenshot` is called with an `output` ending `.webp`
- **THEN** the answer is HTTP 500 with `status: "error"` and no file is written

### Requirement: POST /snapshot and /cookies read the current page

`POST /snapshot` SHALL answer with `content`: the page's doctype, when it has one, followed by the outer HTML of its document element. `POST /cookies` SHALL answer with `cookies`: the cookies Chrome holds for the current page's URL, HTTP-only ones included.

#### Scenario: a snapshot of a page

- **WHEN** `POST /snapshot` is called on an open page
- **THEN** `content` holds the page's HTML, with its `html` and `body` tags

### Requirement: Daemon status ignores a state file left by a dead process

`wf browser status` SHALL print `✅ Daemon running on port <port>` only when `~/.wf/browser/state` says running and the process it names is alive, and `❌ Daemon not running` otherwise.

#### Scenario: a stale state file

- **WHEN** the state file names a process id that does not exist
- **THEN** the daemon counts as not running

### Requirement: wf browser open and screenshot start the daemon when it is not running

`wf browser open <url>` and `wf browser screenshot` SHALL, when nothing accepts connections on port 18765, print `Starting daemon...`, start the daemon in the background and wait for `/health` before sending their request. The other `wf browser` commands that act on a page SHALL NOT start the daemon.

#### Scenario: the first command of the day

- **WHEN** `wf browser open https://example.com` is run and no daemon is listening
- **THEN** it prints `Starting daemon...`, then `✅ Opened: https://example.com`

### Requirement: wf browser open reports the page it opened

`wf browser open <url>` SHALL print `✅ Opened: <url>`, with ` (still loading)` when the page has not finished loading, or `❌ Failed to open URL: <the daemon's error>` and exit 1. `--background/-b` SHALL open the tab without bringing it to the front. It SHALL wait up to 150 seconds for the daemon's answer.

#### Scenario: a page that answers 404

- **WHEN** `wf browser open` is given a URL whose document is answered with HTTP 404
- **THEN** it prints `❌ Failed to open URL: HTTP 404` and exits 1

### Requirement: wf browser screenshot reports where the picture was saved

`wf browser screenshot` SHALL take `--output/-o` (default `screenshot.png`) and print `📸 Screenshot saved to: <path>`. When the daemon answers with an error status it SHALL print `❌ Failed to take screenshot: ` followed by the HTTP error (`HTTP Error 500: Internal Server Error`), not the daemon's message, and exit 1.

#### Scenario: an unsupported format

- **WHEN** `wf browser screenshot -o shot.webp` is run
- **THEN** it prints `❌ Failed to take screenshot: HTTP Error 500: Internal Server Error` and exits 1

### Requirement: wf browser connect starts the daemon

`wf browser connect` SHALL print `✅ Daemon already running on port <port>` when the state file names a live process. Otherwise it SHALL start the daemon detached, wait 2 seconds and print `✅ Daemon started with PID: <pid>` and `📡 Listening on port: <port>` from the state file, or `❌ Failed to start daemon` when there is no state file. It SHALL exit 0 either way.

#### Scenario: connect twice

- **WHEN** `wf browser connect` is run while the daemon is running
- **THEN** it prints that the daemon is already running and starts no second one

### Requirement: wf browser close stops the daemon and closes no tab

`wf browser close` SHALL kill every process that `lsof` lists with a socket on port 18765 and every process whose command line contains `chrome-devtools-mcp`, remove `~/.wf/browser/state` and print `✅ Daemon stopped`, whether or not a daemon was running. It SHALL close no tab.

#### Scenario: close with no daemon

- **WHEN** `wf browser close` is run and no daemon is running
- **THEN** it prints `✅ Daemon stopped`

### Requirement: wf browser pages lists the open tabs

`wf browser pages` SHALL print each tab as `<mark><n>. <title> - <url>`, numbered from 1, where the mark is `*` for the current tab and a space for the others, or `No pages open`. A failure SHALL print `❌ Failed to list pages: <error>` and exit 1.

#### Scenario: the second of two tabs is current

- **WHEN** `wf browser pages` is run with two tabs open and the second current
- **THEN** the first line starts with a space and `1. ` and the second starts `*2. `

### Requirement: wf browser select makes a tab current

`wf browser select <text>` SHALL make current the first tab whose URL contains the text, or whose title does with `--title/-t`, and print `✅ Selected: <title>` (the URL when the tab has no title). A failure SHALL print `❌ <the daemon's error>` and exit 1.

#### Scenario: a tab that is not open

- **WHEN** `wf browser select nowhere.example` is run and no tab matches
- **THEN** it prints `❌ no matching page` and exits 1

### Requirement: wf browser click clicks an element

`wf browser click <selector>` SHALL click the first element the CSS selector matches with real mouse input, or from script with `--dom`, and print `✅ Clicked`. A failure SHALL print `❌ Failed to click: <the daemon's error>` and exit 1.

#### Scenario: nothing matches

- **WHEN** `wf browser click "#nope"` is run on a page with no such element
- **THEN** it prints `❌ Failed to click: no element matches selector: #nope` and exits 1

### Requirement: wf browser press presses a key

`wf browser press <key>` SHALL press the key or shortcut and print `✅ Pressed: <key>`. When the daemon answers with an error status it SHALL print `❌ Failed to press key: ` followed by the HTTP error, not the daemon's message, and exit 1.

#### Scenario: a key that does not exist

- **WHEN** `wf browser press NoSuchKey` is run
- **THEN** it prints a line starting `❌ Failed to press key: HTTP Error 500` and exits 1

### Requirement: wf browser fill reads its value from an argument or a file

`wf browser fill <selector> [value]` SHALL take the value from the argument, or with `--file/-f` from a file (`-` for standard input) with trailing newlines removed; the file wins when both are given. It SHALL print `✅ Filled`, or `❌ Failed to fill: <the daemon's error>` and exit 1. With neither it SHALL print `Error: either provide the value as an argument or use --file` and exit 1.

#### Scenario: a value kept off the command line

- **WHEN** `wf browser fill "#token" --file -` is run with `abc` and a newline on standard input
- **THEN** `abc` is filled in

### Requirement: wf browser eval prints a script's result

`wf browser eval [script]` SHALL take the script from the argument, or from the file named by `--file/-f`, which wins when both are given, and print the result as the daemon's `result` text (so true prints `True` and no value prints `None`). A failure SHALL print `❌ Error: <the daemon's error>` and exit 1. With neither it SHALL print `Error: either provide script as argument or use --file` and exit 1.

#### Scenario: a script that throws

- **WHEN** `wf browser eval "() => { throw new Error('boom') }"` is run
- **THEN** it prints a line starting `❌ Error:` that holds `boom`, and exits 1

### Requirement: wf browser wait waits for text on the page

`wf browser wait <text>` SHALL wait for the text with `--timeout/-t` in milliseconds (default 30,000) and print `✅ Text found`. When the text does not appear it SHALL print `❌ Failed to wait: ` followed by the HTTP error, not the daemon's message, and exit 1. It SHALL wait 10 seconds longer than the timeout for the daemon's answer.

#### Scenario: text that never appears

- **WHEN** `wf browser wait NoSuchText -t 1000` is run
- **THEN** it prints a line starting `❌ Failed to wait: HTTP Error 500` and exits 1

### Requirement: wf browser cookies prints the current page's cookies

`wf browser cookies` SHALL print, for each cookie, `Name:`, `Domain:`, `Path:`, `Value:` (in full), `HttpOnly:` and `Secure:` (`✓` or `✗`), then `Total: <n> cookies`. `--domain` SHALL keep cookies whose domain contains the text, any case. It SHALL print `No cookies found` when the page has none and `No cookies found for domain: <text>` when the filter leaves none. A failure SHALL print `❌ Failed to get cookies: <error>` and exit 1.

#### Scenario: cookies of one domain

- **WHEN** `wf browser cookies --domain example` is run on a page with cookies from two domains
- **THEN** only the cookies whose domain contains `example` are printed

### Requirement: wf browser snapshot only confirms the snapshot

`wf browser snapshot` SHALL ask the daemon for the page's HTML and print `Snapshot taken`, without printing or saving the HTML. A failure SHALL print `❌ Failed to take snapshot: <error>` and exit 1.

#### Scenario: a snapshot of an open page

- **WHEN** `wf browser snapshot` is run with a page open
- **THEN** the only output is `Snapshot taken`

### Requirement: The client library starts the daemon for wf's own automations

wf's Python client SHALL talk to the daemon at `http://127.0.0.1:18765`, waiting 25 seconds for an answer by default, 90 for an open and 20 for pages, a screenshot, a snapshot and cookies. Asked to start the daemon, it SHALL return at once when `/health` answers; otherwise it SHALL delete `state` and `daemon.pid` from `~/.wf/browser`, start the daemon with `CHROME_DEBUG_PORT` set to the port given (default 9222), and report whether `/health` answered within 15 checks, 0.2 seconds apart.

#### Scenario: the daemon is already up

- **WHEN** the client is asked to start the daemon and `/health` answers
- **THEN** it starts nothing and reports success

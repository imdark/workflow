# browser-control: sources

## Code

- `workflow/browser_daemon.py`: the daemon: finding Chrome, the connection, the one tab it attaches to, every HTTP route, the JSON error shape, the state file and status (`discover_ws_endpoint`, `ws_endpoint_from_port_files`, `CDP`, `Browser`, `key_event`, `build_app`, `json_errors`, `get_status`).
- `workflow/browser_client.py`: the Python client wf's automations use, its timeouts, and starting the daemon (`BrowserClient`, `start_daemon`, `is_daemon_running`); also two helpers built on `/eval` (`real_click_selector`, `paste_text`).
- `workflow/cli.py`: the `wf browser` commands (`browser_connect`, `browser_close`, `browser_status`, `browser_open`, `browser_screenshot`, `browser_pages`, `browser_select`, `browser_snapshot`, `browser_click`, `browser_fill`, `browser_press`, `browser_eval`, `browser_wait`, `browser_cookies`, `browser_capture`, `_browser_call`).
- `workflow/browser_automation.py`: an earlier way to reach Chrome, through the `chrome-devtools-mcp` package and `~/.wf/browser_state.yaml`. Nothing in this spec comes from it; see Open questions.
- `workflow/actions/browser.py`: the only caller of `workflow/browser_automation.py` (`BrowserAction`).
- `workflow/actions/registry.py`: the subtypes the browser action types ask for (`open`, `click`, `type`).
- `workflow/own_module.py`: the arguments the daemon is started with (`module_args`).

## Tests

- `tests/test_browser_daemon.py`: finding Chrome from the profile's port file, stale and malformed files, the two "what to do" errors, listing without attaching, selecting and evaluating in one tab, the 404 for no match, reconnecting to the same tab, key events, and status with a stale state file. Chrome is played by a small websocket server.
- `tests/integration/conftest.py`: starts a real daemon for the files below; they run only when the pytest command names `tests/integration`, and skip without a Chrome that has remote debugging on.
- `tests/integration/test_health.py`: `/health`.
- `tests/integration/test_open.py`: `/open`.
- `tests/integration/test_pages.py`: `/pages`.
- `tests/integration/test_eval.py`: `/eval`.
- `tests/integration/test_click.py`: `/click`, and its JSON error for no match.
- `tests/integration/test_fill.py`: `/fill`.
- `tests/integration/test_wait.py`: `/wait` for text and for a selector, its timeout error and its 400.
- `tests/integration/test_screenshot.py`: `/screenshot` as PNG and JPEG, and the unsupported format error.
- `tests/integration/test_snapshot.py`: `/snapshot`.
- `tests/integration/test_browser_destructive.py`: the routes against a real Confluence page; changes that page.
- `tests/test_integration_gate.py`: the rule that the integration tests start only when named.

## Related specs

- `setup/slack-and-teleop`: the Slack automations that drive a logged-in tab through the client, and read Slack's cookies from `/cookies`.
- `setup/confluence-docs`: `wf doc`, and the skill text that tells agents to edit Confluence with `wf browser`.
- `setup/monitors-and-actions`: the `browser_open`, `browser_click` and `browser_type` action types.
- `tools/screen-control`: driving any Mac window by screen position.
- `safety/run-hardening`: how the daemon is started so that it does not import from the folder it runs in.

## Requirements with no test

- The daemon serves JSON on a local port: the state file, the log and `BROWSER_DAEMON_PORT` are used by the integration fixture but not checked.
- Success and failure have one JSON shape each: the `<error type>: <message>` form and the empty-object reading of a bad body.
- Chrome is found from the environment, its debugging port or its profile: `CHROME_WS_ENDPOINT`, `CHROME_USER_DATA_DIR` and the order of profile folders.
- What Chrome refuses or does not answer is passed on by name.
- The daemon attaches to one tab only: the first-tab and blank-tab fallbacks.
- PUT /open opens a URL in a new tab and makes it current: `background`, `loaded: false`, and the `HTTP <status>` error.
- POST /close_page closes the current tab.
- POST /eval runs a function or an expression in the current tab: awaited promises and thrown errors.
- POST /click clicks an element by CSS selector: `dom` mode.
- POST /fill and /insert_text type text as one input event: `/insert_text`.
- POST /press presses a key with its modifiers: the route itself; the key table is tested.
- POST /hover, /real_click and /scroll send mouse input at a point.
- POST /screenshot saves a picture of the current tab: the background-tab hint.
- POST /snapshot and /cookies read the current page: `/cookies`.
- wf browser open and screenshot start the daemon when it is not running.
- wf browser open reports the page it opened.
- wf browser screenshot reports where the picture was saved.
- wf browser connect starts the daemon.
- wf browser close stops the daemon and closes no tab.
- wf browser pages lists the open tabs.
- wf browser select makes a tab current.
- wf browser click clicks an element.
- wf browser press presses a key.
- wf browser fill reads its value from an argument or a file.
- wf browser eval prints a script's result.
- wf browser wait waits for text on the page.
- wf browser cookies prints the current page's cookies.
- wf browser snapshot only confirms the snapshot.
- The client library starts the daemon for wf's own automations.
- Everything listed under `tests/integration` is tested only when those tests are named and a Chrome with remote debugging is up.

## Open questions

- `wf browser capture` imports `trigger_screenshot` from the daemon module, which has no such name, so the command fails as soon as it runs. It is left out of the requirements. Should it be removed?
- `wf browser close` first sends `DELETE /close`, a route the daemon does not have, and ignores the answer. It also kills every process matching `chrome-devtools-mcp`, which the daemon no longer uses; a `chrome-devtools-mcp` server the user runs for something else is killed too. It kills by port, so a client with a connection open to port 18765 is killed as well.
- `wf browser snapshot` fetches the page's HTML and prints only `Snapshot taken`. Was it meant to print or save the HTML?
- `wf browser wait` can wait only for text. The daemon's `/wait` also takes `selector`, and `docs/SKILL_CONFLUENCE.md` shows `wf browser wait "<selector>"`, which waits for that string as page text.
- `wf browser screenshot`, `press` and `wait` print the HTTP error (`HTTP Error 500: Internal Server Error`) when the daemon reports a failure, while `open`, `select`, `click`, `fill` and `eval` print the daemon's own message. Should all of them print the daemon's message?
- `wf browser screenshot` sends `--wait/-w` (default 5) to the daemon, which ignores it. The `output` path is sent as typed, so a relative path is written in the daemon's working folder, not the caller's.
- `wf browser connect` starts the daemon by its file path, while `open`, `screenshot` and the client start it as a module with the flag that keeps the current folder off the import path. It also reports `❌ Failed to start daemon` with exit code 0, and reads a state file left by a dead daemon as a successful start.
- The daemon's port can be moved with `BROWSER_DAEMON_PORT`, but the `wf browser` commands and the client always call port 18765.
- `PUT /open` opens the new tab before it loads the URL, so a navigation that fails leaves a blank tab open and current. Should the tab be closed?
- `workflow/browser_automation.py` is reached only through the `browser_open`, `browser_click` and `browser_type` action types, which ask it for the subtypes `open`, `click` and `type`; it knows only `connect` and `check`, so each answers `Unknown browser action subtype`. Its `send_command` calls a method its client does not have. Should the module and the three action types be removed?
- `daemon.pid` is named in the daemon module and deleted by the client, but nothing writes it.

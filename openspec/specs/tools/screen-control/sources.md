# screen-control: sources

## Code

- `workflow/screen.py`: everything that touches the system: the window list, target lookup, capture and shrinking, key parsing, typing, the position maths, the check that the target is under the point, click, drag, scroll, focus, permissions (`list_windows`, `find_window`, `capture`, `parse_keys`, `press`, `type_text`, `to_screen`, `owner_at`, `click`, `drag`, `scroll`, `focus`, `permissions`).
- `workflow/screen_mcp.py`: the `screen` MCP server and its nine tools, the default picture size, the capture file's name, the `region` check, error lines, ending a cancelled call (`build_server`, `_run`).
- `workflow/cli_screen.py`: `wf screen install`, `uninstall`, `permissions`, `windows`, `capture`, `mcp`.
- `workflow/cli_ssh.py`: the list of Claude config directories and the `claude mcp` call that both installers share (`claude_config_dirs`, `_claude`).
- `workflow/own_module.py`: the arguments the registered server is started with (`module_args`).
- `workflow/cli.py`: mounts the commands as `wf screen`.
- `docs/SCREEN_MCP.md`: the user's guide; it agrees with the code.

## Tests

- `tests/test_screen_mcp.py`: target lookup, key parsing, positions and scale, the topmost window at a point, a click's events, refusals when the target is covered, a drag's two ends, the Accessibility error, the capture error and its permission hint, scale and shrinking, and the tools' error text. Everything that touches the system is replaced.
- `tests/test_ssh_daemon.py`: the Claude config directories the installer writes to.

## Related specs

- `tools/ssh-sessions`: `wf ssh install`, whose config directories this installer shares.
- `tools/browser-control`: driving a web page in Chrome, where selectors work better than screen positions.
- `safety/run-hardening`: how the server is started so that it does not import from the folder it runs in.

## Requirements with no test

- The server is named screen and offers nine tools: only `screen_type` and `screen_windows` are called through the server.
- A target is named by window id, process id or application name: a window that has to fit two of the three.
- screen_capture takes a picture of a window, a region or the display: a region, the whole display, and a region given with a window.
- A region needs four numbers.
- Captures with no path go to the wf screen folder.
- Text and keys go to the target's process only: that events go to one process is by construction (the system call takes the process id); the test checks which process is chosen.
- Keys are named by their US-layout positions: only the keys in the key-parsing test.
- An unknown key or modifier is refused by name: the `empty key` message.
- Mouse positions are measured from the window's top-left corner: the `scale must be positive` message.
- screen_click clicks through the real pointer and puts it back: the unknown button message.
- screen_drag presses, moves and releases the left button: a drag that goes through.
- screen_scroll turns the wheel at a position: a scroll that goes through, and its direction.
- screen_focus brings the target application to the front.
- screen_permissions reports what macOS allows.
- A failure is returned as an error line: the message on a system that is not macOS.
- A cancelled tool call ends at once.
- wf screen install registers the server for every Claude config directory.
- wf screen uninstall removes the registration everywhere.
- wf screen permissions shows what macOS allows.
- wf screen windows lists windows from a shell.
- wf screen capture saves a picture from a shell.

## Open questions

- When `screen_capture` is given both a window target and a `region`, the window is captured and the region is ignored without a word. Should that be an error?
- The check that the target is under the point looks only at normal application windows (layer 0). A menu, a notification or another overlay drawn above the target is not seen by it, so a click can land on one. Should those layers count?
- Capture and shrinking are run with a 20-second limit each, and `screen_focus` with 10 seconds. A timeout there is not turned into an `Error:` line; the MCP library reports it instead. Should it be?
- `screen_focus` goes through System Events, which macOS guards with its own Automation permission. `screen_permissions` does not report that one.
- `screen_key` returns `repeat` as it was given, so `repeat: 0` reads 0 although the key was pressed once.

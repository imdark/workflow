# Screen MCP server

Lets Claude see and operate windows on this Mac, so a GUI change can be
checked for real: take a picture of the window, type and click in it, take
another picture.

```bash
wf screen install       # register the `screen` server in every Claude config dir (user scope)
wf screen permissions   # is capture and input allowed? (--request shows the macOS prompts)
wf screen windows [app] # on-screen windows, front to back
wf screen capture [id-or-app] -o shot.png
wf screen uninstall
```

`install` registers the server at user scope in `~/.claude.json` and in every
`~/.claude-*` directory that holds a login or is set as a project's
`claude_config_dir`. Sessions that are already running need a restart to
pick it up.

## Permissions

macOS grants these to the app that runs the process, which is your terminal
(or whatever hosts Claude Code), in System Settings > Privacy & Security:

| Permission | Needed for | Without it |
| --- | --- | --- |
| Screen Recording | `screen_capture`, window titles | the capture fails |
| Accessibility | every input tool | macOS drops the events silently, so the tools refuse up front |

They are separate switches. Granting one does not grant the other, and the
terminal may need a restart after a change.

## Tools

A target is named by `window_id`, `pid` or `app` (part of the application
name). For a process with several windows the frontmost real one is used.

| Tool | What it does |
| --- | --- |
| `screen_windows(app?, pid?)` | Lists on-screen windows: id, app, pid, title, position and size in points. |
| `screen_capture(target?, region?, max_size=2000, path?)` | Returns a picture of a window, a screen region, or the main display, plus its path and `scale`. |
| `screen_type(text, target)` | Types text. Newlines press Return, tabs press Tab. |
| `screen_key(keys, repeat=1, target)` | Presses a key or shortcut: `return`, `cmd+s`, `shift+left`, `cmd+shift+]`. |
| `screen_click(x, y, count=1, button="left", modifiers?, scale=1, target)` | Clicks inside the window. `count` 2 or 3 for double and triple clicks. |
| `screen_drag(x1, y1, x2, y2, scale=1, target)` | Presses the left button, moves, and releases. |
| `screen_scroll(x, y, dy, dx=0, scale=1, target)` | Turns the wheel at a position. Negative `dy` moves towards the end of the content. |
| `screen_focus(target)` | Brings the application to the front. |
| `screen_permissions(request=False)` | Reports both permissions and where to grant them. |

Mouse positions are measured from the window's top-left corner, title bar
included, in points. A capture of a Retina window is larger than that in
pixels; `screen_capture` returns `scale` (pixels per point), and passing it to
a mouse tool lets you use positions read straight off the picture.

## What keeps input from going astray

- **Keys and text go to one process** (`CGEventPostToPid`), not to whatever
  has focus. The target does not need to be in front.
- **Mouse events have to go through the real pointer**, because the window
  server routes them by what is under it. So before any click, drag or scroll
  the server checks that the topmost window at that point is the target, and
  refuses otherwise (use `screen_focus`, or move what covers it). A drag
  checks both ends. The pointer is put back where it was afterwards.
- **Shortcuts use US-layout key codes.** Text is typed as characters, so it
  is right on any layout.

## How it works

- `workflow/screen.py` holds everything that touches the system, with no
  dependencies: windows come from `CGWindowListCopyWindowInfo` and events are
  posted with CoreGraphics, both through `ctypes`; pictures are taken with
  `/usr/sbin/screencapture` and shrunk with `sips` when larger than
  `max_size`.
- `workflow/screen_mcp.py` is a small stdio MCP server over it. Like the ssh
  server, a cancelled call ends at once and is never answered late.
- There is no daemon and no state: each call looks the window up afresh, so
  ids stay valid for as long as the window exists.
- Captures without a `path` go to `~/.wf/screen/`. Nothing cleans that
  directory.

macOS only. On other systems every tool returns an error.

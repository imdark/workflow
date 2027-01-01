# screen-control Specification

## Purpose
Lets Claude see and operate the windows of applications on a Mac, so a change to a GUI can be checked for real: take a picture of a window, type and click in it, take another picture. The tools are the `screen` MCP server; `wf screen` installs it and offers the same listing and capture from a shell. Two rules keep input from landing in the wrong place: keys and text go to one process and never to "whatever has focus", and a mouse action is refused unless the target window is what lies under the point. There is no daemon and no state: each call looks its window up afresh.

## Requirements

### Requirement: The server is named screen and offers nine tools

`wf screen mcp` SHALL serve, on standard input and output, an MCP server named `screen` with the tools `screen_windows`, `screen_capture`, `screen_type`, `screen_key`, `screen_click`, `screen_drag`, `screen_scroll`, `screen_focus` and `screen_permissions`. Its instructions SHALL tell the agent never to click or type into a window the user did not ask it to operate, and, when a permission is missing, to tell the user which switch to turn on and not to retry until they have.

#### Scenario: a tool is called by name

- **WHEN** a client calls `screen_windows` and `screen_type` on the server
- **THEN** both tools answer

### Requirement: screen_windows lists on-screen windows front to back

`screen_windows` SHALL return `windows`: the normal application windows now on screen, frontmost first, each with `id`, `pid`, `app`, `title`, `x`, `y`, `width`, `height` (in points) and `layer`. With `app` it SHALL keep only windows whose application name contains that text, ignoring case; with `pid`, only that process's windows.

#### Scenario: a filter by application name

- **WHEN** a browser window (id 22) and an editor window are on screen and the tool is called with `app: "safari"`
- **THEN** only the window with id 22 is returned

### Requirement: A target is named by window id, process id or application name

Every tool that acts on a window SHALL take `window_id`, `pid` or `app` (part of an application name, any case). A window SHALL match only when it fits every one of the three that is given. Among the windows that match, it SHALL use the frontmost one at least 50 by 50 points in size, or the frontmost match when none is that large. With none of the three it SHALL fail with `say which window: window_id, pid, or app`; with no match, with `no on-screen window for <window N | pid N | app 'name'>`.

#### Scenario: a tiny helper window in front

- **WHEN** process 100 has a 20 by 20 window in front of its 800 by 600 window and the target is `pid: 100`
- **THEN** the 800 by 600 window is used

#### Scenario: no such application

- **WHEN** the target is `app: "vim"` and no window belongs to an application with that in its name
- **THEN** the call fails with `no on-screen window for app 'vim'`

### Requirement: screen_capture takes a picture of a window, a region or the display

`screen_capture` SHALL save a PNG of the target window, or, with no target, of `region` (`[x, y, width, height]` of the screen in points, each rounded to a whole number), or, with neither, of the main display. With both, the window SHALL be captured and the region ignored. It SHALL return the picture itself and JSON with `path`, `width` and `height` in pixels, `scale`, and the `window` when one was the target.

#### Scenario: a window is captured

- **WHEN** the window with id 11 is captured
- **THEN** the system's screen capture is run for window 11 only, without its shadow and without a sound

### Requirement: A region needs four numbers

`screen_capture` SHALL fail with `region needs four numbers: x, y, width, height` when `region` is given with fewer or more than four numbers, whether or not a window is also named, and SHALL take no picture.

#### Scenario: a region with three numbers

- **WHEN** `screen_capture` is called with `region: [0, 0, 100]`
- **THEN** it fails with `region needs four numbers: x, y, width, height`

### Requirement: Captures with no path go to the wf screen folder

`screen_capture` SHALL write the PNG to `path` when one is given (a leading `~` is the home folder), creating its folder and replacing a file already there. Without `path` it SHALL write a new file named `capture-<YYYYMMDD>-<HHMMSS>-<six digits>.png` under `~/.wf/screen`, creating the folder when needed. Nothing removes files from that folder.

#### Scenario: no path is given

- **WHEN** `screen_capture` is called without `path`
- **THEN** the answer's `path` is a new `capture-*.png` under `~/.wf/screen`

### Requirement: A picture is shrunk to a longest edge and never enlarged

`screen_capture` SHALL shrink a picture whose longer edge exceeds `max_size` pixels (default 2,000) so that edge equals `max_size`, keeping its proportions. A picture within the limit SHALL be left as taken, and `max_size: 0` SHALL keep any picture at full size.

#### Scenario: within and over the limit

- **WHEN** a 1600 by 1200 picture is taken with `max_size: 2000`, and again with `max_size: 1000`
- **THEN** the first is left alone and the second is shrunk to a longest edge of 1000

### Requirement: scale turns positions in the picture back into points

`screen_capture` SHALL return `scale` as the picture's width in pixels divided by the width in points of the window or region it shows, rounded to four places, and `null` for a picture of the whole display. The mouse tools SHALL take `scale` (default 1) and divide the given `x` and `y` by it, so positions read off the picture can be passed as they are.

#### Scenario: a Retina window

- **WHEN** an 800-point-wide window is captured as a 1600-pixel-wide picture
- **THEN** `scale` is 2.0, and the position (300, 100) with `scale: 2` in a window at (100, 50) is the screen point (250, 100)

### Requirement: A capture that fails names the missing permission

When no picture is produced, `screen_capture` SHALL fail with `capture failed: <what the system printed, or "no image produced">.` and, when Screen Recording is not granted to the app running the process, SHALL add that it is not granted and where to grant it.

#### Scenario: Screen Recording is off

- **WHEN** the capture produces no file, prints `could not create image from window`, and Screen Recording is not granted
- **THEN** the error holds `could not create image` and `Screen Recording is not granted`

### Requirement: Text and keys go to the target's process only

`screen_type` and `screen_key` SHALL post their key events to the process that owns the target window and to no other, whether or not it is in front. `screen_type` SHALL type `text` character by character, pressing Return for a newline and Tab for a tab, and return `typed` (the length of the text), `pid` and `app`.

#### Scenario: typing into a window that is behind another

- **WHEN** `screen_type` is called with `app: "edit"` and `text: "hello"` while a browser window is in front of the editor, whose process id is 100
- **THEN** `hello` is typed into process 100 and the answer names the app `editor`

### Requirement: screen_key presses a named key or shortcut

`screen_key` SHALL take `keys` as a key with any modifiers before it, joined by `+` (`return`, `cmd+s`, `shift+left`, `cmd+shift+]`), ignoring case and spaces, and press it `repeat` times (default 1, at least once). Modifiers are `cmd`, `shift`, `alt`, `ctrl` and the aliases `command`, `meta`, `super`, `option`, `opt`, `control`. It SHALL return `pressed`, `repeat`, `pid` and `app`.

#### Scenario: shortcuts are read

- **WHEN** the keys are `return`, `cmd+s`, `Command + Shift + ]` and `option+left`
- **THEN** they are the Return key, S with Command, `]` with Command and Shift, and Left with Option

### Requirement: Keys are named by their US-layout positions

The keys `screen_key` accepts SHALL be the letters, the digits, the punctuation keys `` ` - = [ ] \ ; ' , . / ``, and `return`, `enter`, `tab`, `space`, `backspace`, `delete`, `escape`, `esc`, `home`, `end`, `pageup`, `pagedown`, `left`, `right`, `up`, `down` and `f1` to `f12`. A shortcut SHALL be sent as the key code that key has on a US keyboard layout; text sent with `screen_type` is typed as characters and does not depend on the layout.

#### Scenario: a letter shortcut

- **WHEN** the keys are `cmd+s`
- **THEN** the key code sent is the one for S on a US layout (1), with Command held

### Requirement: An unknown key or modifier is refused by name

`screen_key` SHALL fail with `unknown modifier '<name>'; use shift, ctrl, alt, cmd` for a modifier it does not know, with `unknown key '<name>'` followed by the named keys it accepts for a key it does not know, and with `empty key` for an empty `keys`.

#### Scenario: a modifier and a key that do not exist

- **WHEN** the keys are `hyper+s`, then `cmd+frobnicate`
- **THEN** the first fails with `unknown modifier` and the second with `unknown key`

### Requirement: Mouse positions are measured from the window's top-left corner

`screen_click`, `screen_drag` and `screen_scroll` SHALL take positions from the top-left corner of the target window, title bar included. A position outside the window SHALL fail with `(<x>, <y>) is outside the window, which is <width> x <height> points`, followed by ` (<width> x <height> at scale <scale>)` in the picture's pixels when `scale` is not 1. A `scale` of zero or less SHALL fail with `scale must be positive`.

#### Scenario: inside and outside

- **WHEN** the window is at (100, 50) and 800 by 600 points
- **THEN** the position (10, 20) is the screen point (110, 70), and (900, 20), or (1700, 20) with `scale: 2`, fails as outside the window

### Requirement: A mouse action is refused unless the target window is under the point

Before a click, drag or scroll, the server SHALL check that the topmost normal window covering the screen point is the target window. Otherwise it SHALL post nothing and fail with `the target window is not what is under (<x>, <y>): '<app>' (window <id>) is. Bring the target to the front (screen_focus) or move what covers it.`, naming `nothing` when no window is there. A drag SHALL check both its ends.

#### Scenario: another window covers the target

- **WHEN** a browser window lies in front of the editor and a click, a drag or a scroll is aimed at the editor
- **THEN** each fails naming `'Safari'`, and no mouse event is posted

#### Scenario: the far end of a drag is over another window

- **WHEN** a drag in the editor ends at a point covered by a Notes window
- **THEN** it fails naming `'Notes'` and nothing is posted

### Requirement: screen_click clicks through the real pointer and puts it back

`screen_click` SHALL move the pointer to the position, press and release `button` (`left` by default, or `right`) `count` times (default 1, at least once; 2 is a double-click, 3 a triple-click) with `modifiers` held, and then return the pointer to where it was. It SHALL return `clicked`, `count`, `window` and `app`. A button other than `left` or `right` SHALL fail with `unknown button '<name>'; use left or right`.

#### Scenario: a shift double-click

- **WHEN** the editor at (100, 50) is on top and is clicked at (10, 20) with `count: 2` and `modifiers: ["shift"]`
- **THEN** the pointer moves to (110, 70), two press-and-release pairs are posted there with Shift held, numbered 1 and 2, and the pointer is restored

### Requirement: screen_drag presses, moves and releases the left button

`screen_drag` SHALL press the left button at (`x1`, `y1`), move to (`x2`, `y2`) in 12 steps and release there, then return the pointer to where it was. It SHALL return `dragged`, `window` and `app`.

#### Scenario: a drag inside one window

- **WHEN** both ends of the drag lie in the target window and it is on top
- **THEN** the button goes down at the first point and up at the second

### Requirement: screen_scroll turns the wheel at a position

`screen_scroll` SHALL move the pointer to (`x`, `y`) and scroll by `dy` and `dx` (default 0), each rounded to a whole number, then return the pointer to where it was. A negative `dy` moves towards the end of the content and a positive one back towards its start. It SHALL return `scrolled` (`[dx, dy]`), `at` (`[x, y]`), `window` and `app`.

#### Scenario: scrolling down a page

- **WHEN** `screen_scroll` is called with `dy: -40` on a window that is on top
- **THEN** the content moves towards its end

### Requirement: Input without Accessibility is an error, not a silent drop

Before typing, pressing a key, clicking, dragging or scrolling, the server SHALL check that the app running the process may post input events. When it may not, the call SHALL fail with `Accessibility is not granted to the app running this process, so input would be silently dropped.` and where to grant it, and SHALL post nothing.

#### Scenario: Accessibility is off

- **WHEN** input events are not allowed and a key press, typing or a click is asked for
- **THEN** each fails with `Accessibility is not granted`

### Requirement: screen_focus brings the target application to the front

`screen_focus` SHALL make the process that owns the target window frontmost and return `focused` (the app's name) and `pid`. When the system refuses, it SHALL fail with `could not bring pid <n> to the front: <reason>`.

#### Scenario: a covered window

- **WHEN** `screen_focus` is called for an application whose window is behind another
- **THEN** the application comes to the front and a mouse action on its window can go through

### Requirement: screen_permissions reports what macOS allows

`screen_permissions` SHALL return `screen_recording`, `accessibility` and `post_events` as true or false, and `where`: that both are granted in System Settings > Privacy & Security, to the app that runs the process. With `request: true` it SHALL first ask macOS to show its permission prompts.

#### Scenario: nothing granted yet

- **WHEN** neither permission is granted and the tool is called
- **THEN** the three values are false and `where` names Screen Recording and Accessibility

### Requirement: A failure is returned as an error line

A `screen_*` tool that cannot do what was asked SHALL return the text `Error: <message>` in place of its JSON. On a system that is not macOS every tool SHALL fail with `screen capture and control are only available on macOS`.

#### Scenario: a target that is not on screen

- **WHEN** `screen_type` is called with `app: "nonesuch"`
- **THEN** its text starts with `Error: no on-screen window for app 'nonesuch'`

### Requirement: A cancelled tool call ends at once

When the client cancels a `screen_*` call, the server SHALL end it immediately and SHALL NOT send an answer for it later.

#### Scenario: a capture is cancelled

- **WHEN** the client cancels a `screen_capture` call that is still waiting for the system
- **THEN** the call ends and no late answer follows

### Requirement: wf screen install registers the server for every Claude config directory

`wf screen install` SHALL register an MCP server named `screen` at user scope, run on stdio by wf's own Python, in the same Claude config directories as `wf ssh install`, removing an earlier registration first. It SHALL print `✅ <directory>` or `❌ <directory>: <reason>` for each, then `New Claude sessions get the screen_* tools; running ones need a restart.` and that the tools need Screen Recording and Accessibility. It SHALL exit 1 when `claude` is not on `PATH` or a registration fails.

#### Scenario: claude is not installed

- **WHEN** `wf screen install` is run and `claude` is not on `PATH`
- **THEN** it prints ``❌ `claude` is not on PATH`` and exits 1

### Requirement: wf screen uninstall removes the registration everywhere

`wf screen uninstall` SHALL remove the `screen` server's user-scope registration from the same Claude config directories that `wf screen install` writes to, and print each directory with `removed` or `not registered`, naming the default one `~/.claude (default)`.

#### Scenario: a directory that never had it

- **WHEN** `wf screen uninstall` reaches a config directory where the server is not registered
- **THEN** it prints that directory with `not registered` and goes on to the next

### Requirement: wf screen permissions shows what macOS allows

`wf screen permissions` SHALL print `✅` or `❌` before `Screen Recording (capture)` and before `Accessibility (keys and mouse)`, the second `✅` only when the process is both trusted for Accessibility and may post input events. It SHALL then print where to grant them when capture or posting input is not allowed. `--request` SHALL first ask macOS to show its prompts. A failure SHALL print `❌ <error>` and exit 1.

#### Scenario: nothing granted yet

- **WHEN** `wf screen permissions` is run with neither permission granted
- **THEN** it prints `❌ Screen Recording (capture)`, `❌ Accessibility (keys and mouse)` and the line that says where to grant them

### Requirement: wf screen windows lists windows from a shell

`wf screen windows [app]` SHALL print a table with the columns `Id`, `App`, `Pid`, `Title`, `Position` and `Size` for each on-screen window, front to back, keeping only applications whose name contains `app`, any case, when it is given. A failure SHALL print `❌ <error>` and exit 1.

#### Scenario: windows of one application

- **WHEN** `wf screen windows safari` is run
- **THEN** only windows of applications with `safari` in their name are listed

### Requirement: wf screen capture saves a picture from a shell

`wf screen capture [target]` SHALL save a picture of the window whose id is `target` when it is all digits, else of the frontmost window of an application with `target` in its name, else, with no target, of the main display. It SHALL write `--output/-o` (default `capture.png` in the current folder), shrink only when `--max-size` is given (default 0), and print `<path>  <width> x <height>` in pixels, or `❌ <error>` and exit 1.

#### Scenario: a capture by application name

- **WHEN** `wf screen capture editor -o shot.png` is run
- **THEN** the frontmost editor window is saved to `shot.png` and its path and size are printed

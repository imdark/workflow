"""`screen` MCP server: see and drive windows on this Mac.

Lets Claude look at an application it is working on (screen_capture) and
operate it (screen_type, screen_key, screen_click, ...), for checking a GUI
end to end. `wf screen install` registers the server for every Claude config
directory on the machine. The work is done in workflow/screen.py, which also
explains the two safety rules for input.
"""

import json
import time
from typing import Annotated, List, Optional

from workflow import screen

# Longest edge of a returned picture, in pixels. Large enough to read text in a Retina window capture, small enough
# not to flood the conversation.
DEFAULT_MAX_SIZE = 2000


def _ok(**fields) -> str:
    return json.dumps(fields, indent=2, ensure_ascii=False)


def _window(window_id: Optional[int], pid: Optional[int], app: Optional[str]) -> screen.Window:
    return screen.find_window(window_id=window_id, pid=pid, app=app)


async def _run(fn):
    """Run blocking work off the event loop. abandon_on_cancel: a cancelled call ends at once and is never answered
    late, which Claude Code would treat as a broken server (see workflow/ssh_mcp.py)."""
    import anyio

    def guarded():
        try:
            return fn()
        except screen.ScreenError as e:
            return f"Error: {e}"

    return await anyio.to_thread.run_sync(guarded, abandon_on_cancel=True)


WindowId = Annotated[Optional[int], "Window id from screen_windows"]
Pid = Annotated[Optional[int], "Process id; its frontmost window is used"]
App = Annotated[Optional[str], "Part of an application name (case-insensitive); its frontmost window is used"]
Scale = Annotated[float, "Pass `scale` from screen_capture to give x and y as pixels in that picture; "
                         "1 means points from the window's top-left corner"]


def build_server():
    from fastmcp import FastMCP
    from fastmcp.utilities.types import Image

    mcp = FastMCP(
        "screen",
        instructions=(
            "See and operate windows on this Mac, to check a GUI for real instead of guessing. "
            "Typical loop: screen_windows to find the window, screen_capture to look, then screen_type / "
            "screen_key / screen_click, then screen_capture again to confirm. Name a target by window_id, pid "
            "or app. Positions for the mouse tools are measured from the window's top-left corner; pass the "
            "`scale` that screen_capture returned and you can use pixel positions read off that picture. "
            "Keys and text go only to the target process. Mouse actions move the real pointer briefly and are "
            "refused unless the target window is what is under the point, so bring it forward with "
            "screen_focus first if something covers it. Never click or type into a window the user did not "
            "ask you to operate. If a tool reports a missing permission, call screen_permissions and tell the "
            "user which switch to turn on; do not retry until they have."
        ),
    )

    @mcp.tool()
    async def screen_windows(
        app: Annotated[Optional[str], "Only windows of applications whose name contains this"] = None,
        pid: Annotated[Optional[int], "Only windows of this process"] = None,
    ) -> str:
        """List on-screen windows, front to back: id, app, pid, title, and position and size in points."""
        def go():
            windows = [w for w in screen.list_windows()
                       if (pid is None or w.pid == pid) and (not app or app.lower() in w.app.lower())]
            return _ok(windows=[w.to_dict() for w in windows])
        return await _run(go)

    @mcp.tool()
    async def screen_capture(
        window_id: WindowId = None,
        pid: Pid = None,
        app: App = None,
        region: Annotated[Optional[List[float]], "Instead of a window: [x, y, width, height] of the screen, in points"] = None,
        max_size: Annotated[int, "Shrink the picture so its longest edge is at most this many pixels; 0 keeps full size"] = DEFAULT_MAX_SIZE,
        path: Annotated[Optional[str], "Where to save the PNG (default: a new file under ~/.wf/screen)"] = None,
    ):
        """Take a picture of one window (by window_id, pid or app), a screen region, or with no target the whole
        main display. Returns the picture, where it was saved, and `scale` for the mouse tools."""
        def go():
            window = _window(window_id, pid, app) if (window_id is not None or pid is not None or app) else None
            if region is not None and len(region) != 4:
                raise screen.ScreenError("region needs four numbers: x, y, width, height")
            target = screen.Path(path).expanduser() if path else (
                screen.CAPTURE_DIR / f"capture-{time.strftime('%Y%m%d-%H%M%S')}-{time.time_ns() % 1000000:06d}.png")
            info = screen.capture(target, window=window, region=tuple(region) if region else None,
                                  max_size=max_size or None)
            if window is not None:
                info["window"] = window.to_dict()
            return [_ok(**info), Image(path=info["path"])]
        return await _run(go)

    @mcp.tool()
    async def screen_type(
        text: Annotated[str, "Text to type; newlines press Return and tabs press Tab"],
        window_id: WindowId = None,
        pid: Pid = None,
        app: App = None,
    ) -> str:
        """Type text into the target process, as if on its keyboard. It does not need to be in front."""
        def go():
            window = _window(window_id, pid, app)
            screen.type_text(window.pid, text)
            return _ok(typed=len(text), pid=window.pid, app=window.app)
        return await _run(go)

    @mcp.tool()
    async def screen_key(
        keys: Annotated[str, "A key or shortcut: 'return', 'escape', 'cmd+s', 'shift+left', 'cmd+shift+]'. "
                             "Modifiers: cmd, shift, alt, ctrl"],
        repeat: Annotated[int, "Press it this many times"] = 1,
        window_id: WindowId = None,
        pid: Pid = None,
        app: App = None,
    ) -> str:
        """Press a key or keyboard shortcut in the target process."""
        def go():
            window = _window(window_id, pid, app)
            screen.press(window.pid, keys, repeat)
            return _ok(pressed=keys, repeat=repeat, pid=window.pid, app=window.app)
        return await _run(go)

    @mcp.tool()
    async def screen_click(
        x: Annotated[float, "Horizontal position inside the window"],
        y: Annotated[float, "Vertical position inside the window, from its top edge (title bar included)"],
        count: Annotated[int, "1 click, 2 double-click, 3 triple-click"] = 1,
        button: Annotated[str, "left or right"] = "left",
        modifiers: Annotated[Optional[List[str]], "Keys held during the click, e.g. ['shift']"] = None,
        scale: Scale = 1.0,
        window_id: WindowId = None,
        pid: Pid = None,
        app: App = None,
    ) -> str:
        """Click at a position inside the target window."""
        def go():
            window = _window(window_id, pid, app)
            screen.click(window, x, y, count=count, button=button, modifiers=modifiers, scale=scale)
            return _ok(clicked=[x, y], count=count, window=window.id, app=window.app)
        return await _run(go)

    @mcp.tool()
    async def screen_drag(
        x1: Annotated[float, "Start, horizontal"],
        y1: Annotated[float, "Start, vertical"],
        x2: Annotated[float, "End, horizontal"],
        y2: Annotated[float, "End, vertical"],
        scale: Scale = 1.0,
        window_id: WindowId = None,
        pid: Pid = None,
        app: App = None,
    ) -> str:
        """Hold the left button at one position inside the target window, move to another, and release."""
        def go():
            window = _window(window_id, pid, app)
            screen.drag(window, x1, y1, x2, y2, scale=scale)
            return _ok(dragged=[[x1, y1], [x2, y2]], window=window.id, app=window.app)
        return await _run(go)

    @mcp.tool()
    async def screen_scroll(
        x: Annotated[float, "Horizontal position inside the window to scroll at"],
        y: Annotated[float, "Vertical position inside the window to scroll at"],
        dy: Annotated[float, "Points to scroll: negative moves towards the end of the content, positive back towards the start"],
        dx: Annotated[float, "Horizontal points to scroll"] = 0,
        scale: Scale = 1.0,
        window_id: WindowId = None,
        pid: Pid = None,
        app: App = None,
    ) -> str:
        """Turn the scroll wheel at a position inside the target window."""
        def go():
            window = _window(window_id, pid, app)
            screen.scroll(window, x, y, dy, dx, scale=scale)
            return _ok(scrolled=[dx, dy], at=[x, y], window=window.id, app=window.app)
        return await _run(go)

    @mcp.tool()
    async def screen_focus(
        window_id: WindowId = None,
        pid: Pid = None,
        app: App = None,
    ) -> str:
        """Bring the target application to the front, so the mouse tools can reach its window."""
        def go():
            window = _window(window_id, pid, app)
            screen.focus(window.pid)
            return _ok(focused=window.app, pid=window.pid)
        return await _run(go)

    @mcp.tool()
    async def screen_permissions(
        request: Annotated[bool, "Ask macOS to show its permission prompts"] = False,
    ) -> str:
        """Report whether capture (Screen Recording) and input (Accessibility) are allowed, and where to allow them."""
        return await _run(lambda: _ok(**screen.permissions(request)))

    return mcp


def main():
    build_server().run()


if __name__ == "__main__":
    main()

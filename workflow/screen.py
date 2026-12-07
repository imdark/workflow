"""macOS screen capture and input, with no dependencies beyond the system.

Windows are listed and events are posted through CoreGraphics via ctypes;
pictures are taken with /usr/sbin/screencapture. Used by the `screen` MCP
server (workflow/screen_mcp.py) and `wf screen`.

Two rules keep input from landing in the wrong place:

* Keys and text are posted to one process (CGEventPostToPid), never to
  "whatever is focused".
* Mouse events have to go through the real pointer, because the window
  server routes them by what is under it. So they are refused unless the
  topmost window at that point belongs to the target, and the pointer is put
  back afterwards.

macOS asks for two permissions, both granted to the app that hosts the
process (the terminal): Screen Recording for capture, Accessibility for
input. `permissions()` reports them.
"""

import ctypes
import subprocess
import sys
import time
from ctypes import POINTER, Structure, byref, c_bool, c_double, c_int32, c_int64, c_uint16, c_uint32, c_uint64, c_void_p
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable, List, Optional, Sequence, Tuple

CAPTURE_DIR = Path.home() / ".wf" / "screen"

# Pause after each posted event, so the target handles them in order.
EVENT_GAP_SECONDS = 0.01

MODIFIER_FLAGS = {"shift": 0x20000, "ctrl": 0x40000, "alt": 0x80000, "cmd": 0x100000}
MODIFIER_ALIASES = {"control": "ctrl", "option": "alt", "opt": "alt", "command": "cmd", "meta": "cmd", "super": "cmd"}

# Virtual key codes of the US layout. A shortcut names a key, so it needs the code; plain text is typed as
# characters instead (type_text) and works on any layout.
KEYCODES = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9, "b": 11, "q": 12, "w": 13,
    "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25,
    "7": 26, "-": 27, "8": 28, "0": 29, "]": 30, "o": 31, "u": 32, "[": 33, "i": 34, "p": 35, "l": 37, "j": 38,
    "'": 39, "k": 40, ";": 41, "\\": 42, ",": 43, "/": 44, "n": 45, "m": 46, ".": 47, "`": 50,
    "return": 36, "enter": 36, "tab": 48, "space": 49, "backspace": 51, "escape": 53, "esc": 53, "delete": 117,
    "home": 115, "end": 119, "pageup": 116, "pagedown": 121, "left": 123, "right": 124, "down": 125, "up": 126,
    "f1": 122, "f2": 120, "f3": 99, "f4": 118, "f5": 96, "f6": 97, "f7": 98, "f8": 100, "f9": 101, "f10": 109,
    "f11": 103, "f12": 111,
}

MOUSE_BUTTONS = {"left": (1, 2, 6, 0), "right": (3, 4, 7, 1)}  # down, up, dragged, button number
MOUSE_MOVED = 5
HID_TAP = 0
CLICK_STATE_FIELD = 1
UTF8 = 0x08000100
CF_NUMBER_SINT64 = 4
ON_SCREEN_ONLY = 1
EXCLUDE_DESKTOP = 16


class ScreenError(Exception):
    pass


class CGPoint(Structure):
    _fields_ = [("x", c_double), ("y", c_double)]


class CGSize(Structure):
    _fields_ = [("width", c_double), ("height", c_double)]


class CGRect(Structure):
    _fields_ = [("origin", CGPoint), ("size", CGSize)]


@dataclass
class Window:
    id: int
    pid: int
    app: str
    title: str
    x: float
    y: float
    width: float
    height: float
    layer: int

    def contains(self, x: float, y: float) -> bool:
        return self.x <= x < self.x + self.width and self.y <= y < self.y + self.height

    def to_dict(self) -> dict:
        return asdict(self)


_libs = None


def _load():
    """The system frameworks, with the signatures of what we call. Loaded on first use."""
    global _libs
    if _libs is not None:
        return _libs
    if sys.platform != "darwin":
        raise ScreenError("screen capture and control are only available on macOS")
    cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    cf = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    ax = ctypes.CDLL("/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices")

    def sig(lib, name, restype, *argtypes):
        fn = getattr(lib, name)
        fn.restype, fn.argtypes = restype, list(argtypes)

    sig(cg, "CGWindowListCopyWindowInfo", c_void_p, c_uint32, c_uint32)
    sig(cg, "CGRectMakeWithDictionaryRepresentation", c_bool, c_void_p, POINTER(CGRect))
    sig(cg, "CGEventCreate", c_void_p, c_void_p)
    sig(cg, "CGEventGetLocation", CGPoint, c_void_p)
    sig(cg, "CGEventSetLocation", None, c_void_p, CGPoint)
    sig(cg, "CGEventCreateKeyboardEvent", c_void_p, c_void_p, c_uint16, c_bool)
    sig(cg, "CGEventKeyboardSetUnicodeString", None, c_void_p, ctypes.c_ulong, POINTER(c_uint16))
    sig(cg, "CGEventCreateMouseEvent", c_void_p, c_void_p, c_uint32, CGPoint, c_uint32)
    sig(cg, "CGEventCreateScrollWheelEvent2", c_void_p, c_void_p, c_uint32, c_uint32, c_int32, c_int32, c_int32)
    sig(cg, "CGEventSetFlags", None, c_void_p, c_uint64)
    sig(cg, "CGEventSetIntegerValueField", None, c_void_p, c_uint32, c_int64)
    sig(cg, "CGEventPost", None, c_uint32, c_void_p)
    sig(cg, "CGEventPostToPid", None, c_int32, c_void_p)
    sig(cg, "CGWarpMouseCursorPosition", c_int32, CGPoint)
    for name in ("CGPreflightScreenCaptureAccess", "CGRequestScreenCaptureAccess",
                 "CGPreflightPostEventAccess", "CGRequestPostEventAccess"):
        sig(cg, name, c_bool)
    sig(ax, "AXIsProcessTrusted", c_bool)
    sig(cf, "CFArrayGetCount", ctypes.c_long, c_void_p)
    sig(cf, "CFArrayGetValueAtIndex", c_void_p, c_void_p, ctypes.c_long)
    sig(cf, "CFDictionaryGetValue", c_void_p, c_void_p, c_void_p)
    sig(cf, "CFNumberGetValue", c_bool, c_void_p, ctypes.c_long, c_void_p)
    sig(cf, "CFStringGetLength", ctypes.c_long, c_void_p)
    sig(cf, "CFStringGetCString", c_bool, c_void_p, ctypes.c_char_p, ctypes.c_long, c_uint32)
    sig(cf, "CFRelease", None, c_void_p)
    _libs = (cg, cf, ax)
    return _libs


def permissions(request: bool = False) -> dict:
    """Whether this process may capture the screen and post input. `request` asks macOS to show its prompts."""
    cg, _, ax = _load()
    if request:
        cg.CGRequestScreenCaptureAccess()
        cg.CGRequestPostEventAccess()
    return {
        "screen_recording": bool(cg.CGPreflightScreenCaptureAccess()),
        "accessibility": bool(ax.AXIsProcessTrusted()),
        "post_events": bool(cg.CGPreflightPostEventAccess()),
        "where": "System Settings > Privacy & Security > Screen Recording (capture) and Accessibility (input); "
                 "grant them to the app that runs this process, usually your terminal",
    }


def list_windows(all_layers: bool = False) -> List[Window]:
    """On-screen windows, front to back. Normal application windows only, unless `all_layers`."""
    cg, cf, _ = _load()
    key = lambda name: c_void_p.in_dll(cg, name)  # noqa: E731  (exported CFString constants)

    def number(d, name) -> int:
        value = cf.CFDictionaryGetValue(d, key(name))
        out = c_int64(0)
        if value:
            cf.CFNumberGetValue(value, CF_NUMBER_SINT64, byref(out))
        return out.value

    def text(d, name) -> str:
        value = cf.CFDictionaryGetValue(d, key(name))
        if not value:
            return ""
        size = cf.CFStringGetLength(value) * 4 + 1
        buf = ctypes.create_string_buffer(size)
        return buf.value.decode("utf-8", "replace") if cf.CFStringGetCString(value, buf, size, UTF8) else ""

    array = cg.CGWindowListCopyWindowInfo(ON_SCREEN_ONLY | EXCLUDE_DESKTOP, 0)
    if not array:
        return []
    windows = []
    try:
        for i in range(cf.CFArrayGetCount(array)):
            d = cf.CFArrayGetValueAtIndex(array, i)
            rect = CGRect()
            bounds = cf.CFDictionaryGetValue(d, key("kCGWindowBounds"))
            if not bounds or not cg.CGRectMakeWithDictionaryRepresentation(bounds, byref(rect)):
                continue
            w = Window(
                id=number(d, "kCGWindowNumber"), pid=number(d, "kCGWindowOwnerPID"),
                app=text(d, "kCGWindowOwnerName"), title=text(d, "kCGWindowName"),
                x=rect.origin.x, y=rect.origin.y, width=rect.size.width, height=rect.size.height,
                layer=number(d, "kCGWindowLayer"),
            )
            if all_layers or w.layer == 0:
                windows.append(w)
    finally:
        cf.CFRelease(array)
    return windows


def find_window(window_id: Optional[int] = None, pid: Optional[int] = None, app: Optional[str] = None,
                windows: Optional[Sequence[Window]] = None) -> Window:
    """The window meant by an id, a process id, or part of an application name.

    For a process or application with several windows: the frontmost one of a reasonable size.
    """
    if window_id is None and pid is None and not app:
        raise ScreenError("say which window: window_id, pid, or app")
    candidates = list(list_windows() if windows is None else windows)
    if window_id is not None:
        candidates = [w for w in candidates if w.id == window_id]
    if pid is not None:
        candidates = [w for w in candidates if w.pid == pid]
    if app:
        candidates = [w for w in candidates if app.lower() in w.app.lower()]
    if not candidates:
        target = f"window {window_id}" if window_id is not None else (f"pid {pid}" if pid is not None else f"app {app!r}")
        raise ScreenError(f"no on-screen window for {target}")
    sizable = [w for w in candidates if w.width >= 50 and w.height >= 50]
    return (sizable or candidates)[0]


def capture(path: Path, window: Optional[Window] = None, region: Optional[Tuple[float, float, float, float]] = None,
            max_size: Optional[int] = None) -> dict:
    """Save a PNG of one window, a screen region (x, y, width, height in points), or the main display.

    Returns the path, the image size in pixels, and `scale`: image pixels per point, for turning positions in the
    picture back into the points that the input functions take.
    """
    _load()
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["/usr/sbin/screencapture", "-x", "-t", "png"]
    if window is not None:
        cmd += ["-o", "-l", str(window.id)]
    elif region is not None:
        cmd += ["-R", ",".join(str(int(round(v))) for v in region)]
    cmd.append(str(path))
    if path.exists():
        path.unlink()
    result = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
    if not path.exists():
        hint = "" if permissions()["screen_recording"] else (
            " Screen Recording is not granted to the app running this process; " + permissions()["where"])
        raise ScreenError(f"capture failed: {(result.stderr or result.stdout).strip() or 'no image produced'}.{hint}")
    width, height = _png_size(path)
    if max_size and max(width, height) > max_size:
        # Only ever shrink: sips would also enlarge a smaller picture to the given size.
        subprocess.run(["/usr/bin/sips", "-Z", str(int(max_size)), str(path)], capture_output=True, timeout=20)
        width, height = _png_size(path)
    points = window.width if window is not None else (region[2] if region is not None else None)
    return {"path": str(path), "width": width, "height": height,
            "scale": round(width / points, 4) if points else None}


def _png_size(path: Path) -> Tuple[int, int]:
    with open(path, "rb") as f:
        head = f.read(24)
    return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")


def parse_keys(spec: str) -> Tuple[int, int]:
    """'cmd+shift+s' -> (key code, modifier flags). The key is the last part."""
    parts = [p.strip().lower() for p in spec.replace(" ", "").split("+") if p.strip()]
    if spec.strip().endswith("+") and spec.strip() != "+":
        parts.append("+")
    if not parts:
        raise ScreenError("empty key")
    *mods, key = parts
    flags = 0
    for m in mods:
        m = MODIFIER_ALIASES.get(m, m)
        if m not in MODIFIER_FLAGS:
            raise ScreenError(f"unknown modifier {m!r}; use {', '.join(MODIFIER_FLAGS)}")
        flags |= MODIFIER_FLAGS[m]
    if key not in KEYCODES:
        raise ScreenError(f"unknown key {key!r}; letters, digits, punctuation, or one of: "
                          + ", ".join(k for k in KEYCODES if len(k) > 1))
    return KEYCODES[key], flags


def _post_to_pid(pid: int, event) -> None:
    cg, cf, _ = _load()
    cg.CGEventPostToPid(pid, event)
    cf.CFRelease(event)
    time.sleep(EVENT_GAP_SECONDS)


def _require_input_permission() -> None:
    p = permissions()
    if not p["post_events"]:
        raise ScreenError("Accessibility is not granted to the app running this process, so input would be "
                          "silently dropped. " + p["where"])


def press(pid: int, keys: str, repeat: int = 1) -> None:
    """Press a key or shortcut ('return', 'cmd+s', 'shift+left') in one process."""
    cg, _, _ = _load()
    _require_input_permission()
    code, flags = parse_keys(keys)
    for _ in range(max(1, repeat)):
        for down in (True, False):
            event = cg.CGEventCreateKeyboardEvent(None, code, down)
            cg.CGEventSetFlags(event, flags)
            _post_to_pid(pid, event)


def type_text(pid: int, text: str) -> None:
    """Type text into one process, character by character. Newlines press Return and tabs press Tab."""
    cg, _, _ = _load()
    _require_input_permission()
    for ch in text.replace("\r\n", "\n"):
        if ch in "\n\t":
            press(pid, "return" if ch == "\n" else "tab")
            continue
        units = ch.encode("utf-16-le")
        buf = (c_uint16 * (len(units) // 2)).from_buffer_copy(units)
        for down in (True, False):
            event = cg.CGEventCreateKeyboardEvent(None, 0, down)
            cg.CGEventSetFlags(event, 0)
            cg.CGEventKeyboardSetUnicodeString(event, len(buf), buf)
            _post_to_pid(pid, event)


def to_screen(window: Window, x: float, y: float, scale: float = 1.0) -> Tuple[float, float]:
    """A position inside a window (from its top-left corner) as a point on the screen.

    With `scale` from `capture`, x and y are pixels in that picture.
    """
    if scale <= 0:
        raise ScreenError("scale must be positive")
    px, py = x / scale, y / scale
    if not (0 <= px < window.width and 0 <= py < window.height):
        raise ScreenError(f"({x}, {y}) is outside the window, which is {window.width:.0f} x {window.height:.0f} points"
                          + (f" ({window.width * scale:.0f} x {window.height * scale:.0f} at scale {scale})"
                             if scale != 1 else ""))
    return window.x + px, window.y + py


def owner_at(x: float, y: float, windows: Optional[Iterable[Window]] = None) -> Optional[Window]:
    """The topmost normal window covering a screen point."""
    for w in (list_windows() if windows is None else windows):
        if w.layer == 0 and w.contains(x, y):
            return w
    return None


def _guard(window: Window, points: Sequence[Tuple[float, float]]) -> None:
    current = list_windows()
    for x, y in points:
        top = owner_at(x, y, current)
        if top is None or top.id != window.id:
            other = f"{top.app!r} (window {top.id})" if top else "nothing"
            raise ScreenError(f"the target window is not what is under ({x:.0f}, {y:.0f}): {other} is. "
                              "Bring the target to the front (screen_focus) or move what covers it.")


class _Pointer:
    """Posts mouse events through the real pointer and puts it back on exit."""

    def __enter__(self):
        cg, cf, _ = _load()
        probe = cg.CGEventCreate(None)
        self.before = cg.CGEventGetLocation(probe)
        cf.CFRelease(probe)
        return self

    def __exit__(self, *exc):
        cg, _, _ = _load()
        cg.CGWarpMouseCursorPosition(self.before)

    def event(self, kind: int, x: float, y: float, button: int = 0, clicks: int = 1, flags: int = 0) -> None:
        cg, cf, _ = _load()
        event = cg.CGEventCreateMouseEvent(None, kind, CGPoint(x, y), button)
        cg.CGEventSetIntegerValueField(event, CLICK_STATE_FIELD, clicks)
        cg.CGEventSetFlags(event, flags)
        cg.CGEventPost(HID_TAP, event)
        cf.CFRelease(event)
        time.sleep(EVENT_GAP_SECONDS)


def _flags(modifiers: Optional[Sequence[str]]) -> int:
    return parse_keys("+".join([*(modifiers or []), "a"]))[1]


def click(window: Window, x: float, y: float, count: int = 1, button: str = "left",
          modifiers: Optional[Sequence[str]] = None, scale: float = 1.0) -> None:
    """Click inside a window. `count` 2 is a double-click, 3 a triple-click."""
    _require_input_permission()
    if button not in MOUSE_BUTTONS:
        raise ScreenError(f"unknown button {button!r}; use left or right")
    down, up, _, number = MOUSE_BUTTONS[button]
    sx, sy = to_screen(window, x, y, scale)
    _guard(window, [(sx, sy)])
    flags = _flags(modifiers)
    with _Pointer() as pointer:
        pointer.event(MOUSE_MOVED, sx, sy)
        for n in range(1, max(1, count) + 1):
            pointer.event(down, sx, sy, number, n, flags)
            pointer.event(up, sx, sy, number, n, flags)


def drag(window: Window, x1: float, y1: float, x2: float, y2: float, steps: int = 12, scale: float = 1.0) -> None:
    """Press the left button at one position inside a window, move to another, and release."""
    _require_input_permission()
    a, b = to_screen(window, x1, y1, scale), to_screen(window, x2, y2, scale)
    _guard(window, [a, b])
    down, up, dragged, number = MOUSE_BUTTONS["left"]
    with _Pointer() as pointer:
        pointer.event(MOUSE_MOVED, *a)
        pointer.event(down, *a, number)
        for i in range(1, max(1, steps) + 1):
            t = i / max(1, steps)
            pointer.event(dragged, a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, number)
        pointer.event(up, *b, number)


def scroll(window: Window, x: float, y: float, dy: float, dx: float = 0, scale: float = 1.0) -> None:
    """Scroll at a position inside a window. Positive `dy` moves the content down (towards its start), in points."""
    cg, cf, _ = _load()
    _require_input_permission()
    sx, sy = to_screen(window, x, y, scale)
    _guard(window, [(sx, sy)])
    with _Pointer() as pointer:
        pointer.event(MOUSE_MOVED, sx, sy)
        event = cg.CGEventCreateScrollWheelEvent2(None, 0, 2, int(round(dy)), int(round(dx)), 0)
        cg.CGEventSetLocation(event, CGPoint(sx, sy))
        cg.CGEventPost(HID_TAP, event)
        cf.CFRelease(event)
        time.sleep(EVENT_GAP_SECONDS)


def focus(pid: int) -> None:
    """Bring a process's windows to the front."""
    script = f'tell application "System Events" to set frontmost of (first process whose unix id is {int(pid)}) to true'
    result = subprocess.run(["/usr/bin/osascript", "-e", script], capture_output=True, text=True, timeout=10)
    if result.returncode != 0:
        raise ScreenError(f"could not bring pid {pid} to the front: {result.stderr.strip()}")
    time.sleep(0.15)

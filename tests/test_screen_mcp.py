"""The screen MCP: targets resolve to the right window, input never goes anywhere but the target, and a missing
permission is reported instead of failing silently (events posted without Accessibility are simply dropped)."""

import json

import anyio
import pytest

from workflow import screen, screen_mcp


def win(id, pid, app, x=0, y=0, w=800, h=600, layer=0, title=""):
    return screen.Window(id=id, pid=pid, app=app, title=title, x=x, y=y, width=w, height=h, layer=layer)


EDITOR = win(11, 100, "editor", x=100, y=50)
BROWSER = win(22, 200, "Safari", x=0, y=0, w=1600, h=1000)


def test_find_window_by_id_pid_or_app_name():
    windows = [BROWSER, win(12, 100, "editor", w=20, h=20), EDITOR]
    assert screen.find_window(window_id=22, windows=windows) is BROWSER
    assert screen.find_window(app="SAF", windows=windows) is BROWSER
    # A process's tiny helper window is passed over for a real one, even when it is in front.
    assert screen.find_window(pid=100, windows=windows) is EDITOR
    with pytest.raises(screen.ScreenError, match="no on-screen window for app 'vim'"):
        screen.find_window(app="vim", windows=windows)
    with pytest.raises(screen.ScreenError, match="say which window"):
        screen.find_window(windows=windows)


def test_parse_keys():
    assert screen.parse_keys("return") == (36, 0)
    assert screen.parse_keys("cmd+s") == (1, 0x100000)
    assert screen.parse_keys("Command + Shift + ]") == (30, 0x100000 | 0x20000)
    assert screen.parse_keys("option+left") == (123, 0x80000)
    with pytest.raises(screen.ScreenError, match="unknown modifier"):
        screen.parse_keys("hyper+s")
    with pytest.raises(screen.ScreenError, match="unknown key"):
        screen.parse_keys("cmd+frobnicate")


def test_positions_are_measured_from_the_window_and_scaled_from_the_picture():
    assert screen.to_screen(EDITOR, 10, 20) == (110, 70)
    # A Retina capture is twice the size of the window in points.
    assert screen.to_screen(EDITOR, 300, 100, scale=2) == (250, 100)
    with pytest.raises(screen.ScreenError, match="outside the window"):
        screen.to_screen(EDITOR, 900, 20)
    with pytest.raises(screen.ScreenError, match="outside the window"):
        screen.to_screen(EDITOR, 1700, 20, scale=2)


def test_owner_at_is_the_frontmost_normal_window():
    menu_bar = win(1, 1, "Window Server", w=3000, h=30, layer=24)
    assert screen.owner_at(150, 100, [menu_bar, EDITOR, BROWSER]) is EDITOR
    assert screen.owner_at(50, 100, [menu_bar, EDITOR, BROWSER]) is BROWSER
    assert screen.owner_at(5000, 5000, [EDITOR, BROWSER]) is None


@pytest.fixture
def recorded(monkeypatch):
    """Replace everything that touches the system; record the mouse events that would be posted."""
    events = []

    class FakePointer:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            events.append("pointer restored")

        def event(self, kind, x, y, button=0, clicks=1, flags=0):
            events.append((kind, x, y, clicks, flags))

    monkeypatch.setattr(screen, "_Pointer", FakePointer)
    monkeypatch.setattr(screen, "_require_input_permission", lambda: None)
    return events


def test_click_goes_through_only_when_the_target_is_on_top(monkeypatch, recorded):
    monkeypatch.setattr(screen, "list_windows", lambda all_layers=False: [EDITOR, BROWSER])
    screen.click(EDITOR, 10, 20, count=2, modifiers=["shift"])
    assert recorded == [
        (screen.MOUSE_MOVED, 110, 70, 1, 0),
        (1, 110, 70, 1, 0x20000), (2, 110, 70, 1, 0x20000),
        (1, 110, 70, 2, 0x20000), (2, 110, 70, 2, 0x20000),
        "pointer restored",
    ]


def test_mouse_input_is_refused_when_another_window_covers_the_target(monkeypatch, recorded):
    # The browser is in front of the editor now.
    monkeypatch.setattr(screen, "list_windows", lambda all_layers=False: [BROWSER, EDITOR])
    for act in (lambda: screen.click(EDITOR, 10, 20),
                lambda: screen.drag(EDITOR, 10, 20, 30, 40),
                lambda: screen.scroll(EDITOR, 10, 20, -40)):
        with pytest.raises(screen.ScreenError, match="'Safari' .* is"):
            act()
    assert recorded == [], "nothing may be posted to a window that is not the target"


def test_drag_checks_both_ends(monkeypatch, recorded):
    # The far end of the drag is over a different window.
    other = win(33, 300, "Notes", x=500, y=50, w=400, h=600)
    monkeypatch.setattr(screen, "list_windows", lambda all_layers=False: [other, EDITOR])
    with pytest.raises(screen.ScreenError, match="'Notes'"):
        screen.drag(EDITOR, 10, 20, 450, 20)
    assert recorded == []


def test_input_without_accessibility_is_an_error_not_a_silent_drop(monkeypatch):
    monkeypatch.setattr(screen, "_load", lambda: (None, None, None))
    monkeypatch.setattr(screen, "permissions", lambda request=False: {
        "screen_recording": True, "accessibility": False, "post_events": False, "where": "System Settings > ..."})
    for act in (lambda: screen.press(100, "cmd+s"), lambda: screen.type_text(100, "hi"),
                lambda: screen.click(EDITOR, 1, 1)):
        with pytest.raises(screen.ScreenError, match="Accessibility is not granted"):
            act()


def test_capture_failure_names_the_missing_permission(monkeypatch, tmp_path):
    class Done:
        returncode, stdout, stderr = 1, "", "could not create image from window"

    monkeypatch.setattr(screen, "_load", lambda: (None, None, None))
    monkeypatch.setattr(screen.subprocess, "run", lambda *a, **k: Done())
    monkeypatch.setattr(screen, "permissions", lambda request=False: {
        "screen_recording": False, "accessibility": True, "post_events": True, "where": "System Settings > ..."})
    with pytest.raises(screen.ScreenError, match="could not create image.*Screen Recording is not granted"):
        screen.capture(tmp_path / "x.png", window=EDITOR)


def test_capture_reports_scale_for_turning_pixels_back_into_points(monkeypatch, tmp_path):
    calls = []

    def fake_run(cmd, **kwargs):
        calls.append(cmd)
        if cmd[0].endswith("screencapture"):
            # A 1600 x 1200 PNG header is enough for the size to be read.
            header = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + (1600).to_bytes(4, "big") + (1200).to_bytes(4, "big")
            open(cmd[-1], "wb").write(header)

        class Done:
            returncode, stdout, stderr = 0, "", ""
        return Done()

    monkeypatch.setattr(screen, "_load", lambda: (None, None, None))
    monkeypatch.setattr(screen.subprocess, "run", fake_run)
    info = screen.capture(tmp_path / "x.png", window=EDITOR, max_size=2000)
    assert (info["width"], info["height"], info["scale"]) == (1600, 1200, 2.0)
    assert calls[0][:6] == ["/usr/sbin/screencapture", "-x", "-t", "png", "-o", "-l"] and calls[0][6] == "11"
    assert len(calls) == 1, "a picture already within the limit is left alone, never enlarged"

    screen.capture(tmp_path / "x.png", window=EDITOR, max_size=1000)
    assert calls[-1][:3] == ["/usr/bin/sips", "-Z", "1000"]


def test_tools_report_errors_as_text_and_resolve_targets(monkeypatch):
    typed = []
    monkeypatch.setattr(screen, "list_windows", lambda all_layers=False: [BROWSER, EDITOR])
    monkeypatch.setattr(screen, "type_text", lambda pid, text: typed.append((pid, text)))
    server = screen_mcp.build_server()

    def text_of(result):
        return result.content[0].text

    async def go():
        ok = await server.call_tool("screen_type", {"app": "edit", "text": "hello"})
        missing = await server.call_tool("screen_type", {"app": "nonesuch", "text": "x"})
        listed = await server.call_tool("screen_windows", {"app": "safari"})
        return text_of(ok), text_of(missing), text_of(listed)

    ok, missing, listed = anyio.run(go)
    assert typed == [(100, "hello")], "text goes to the process that owns the matched window"
    assert json.loads(ok)["app"] == "editor"
    assert missing.startswith("Error: no on-screen window for app 'nonesuch'")
    assert [w["id"] for w in json.loads(listed)["windows"]] == [22]

"""Tools for agents to drive Gale, the editor, wherever it is open.

A Gale joins its NotesGraph workspace's live channel and says hello; these
tools reach it there (``gale:call`` through the NotesGraph gateway, the
answer coming back as ``gale:reply``), so an agent on one machine can drive
the Gale on another, or on a phone. With no Gale named, the one last
brought to the front is driven.

Registered on wf's ``wf-tools`` MCP server by ``register``.
"""

import base64
import html as html_text
import json
import asyncio
import threading
import time
from pathlib import Path
from typing import Annotated, Callable, Optional
from urllib.parse import quote, unquote

# How long a Gale has to answer. (It answers as soon as it has done what
# was asked; what it shows may take longer to load.)
ANSWER_WAIT = 20.0

GaleName = Annotated[
    Optional[str],
    "Which Gale: its name or platform (\"mac\", \"android\") as gale_list shows; "
    "default the one used last",
]
Side = Annotated[
    Optional[str],
    "Open it in a new pane beside the one in front: left, right, top or bottom. "
    "Default: in the pane in front",
]


def _login():
    """The NotesGraph address, workspace and token wf is set up with."""
    from workflow.config import load_effective_config
    from workflow.deploy.registry.notesgraph import load_token

    ng = ((load_effective_config().get("deploy") or {}).get("notesgraph") or {})
    url = (ng.get("url") or "https://app.notesgraph.com").rstrip("/")
    workspace, token = ng.get("workspace"), load_token()
    if not workspace or not token:
        raise RuntimeError("wf has no NotesGraph login: set deploy.notesgraph.workspace "
                           "and run 'wf deploy notes-login <token>'")
    return url, workspace, token


class GaleLink:
    """One conversation with the gateway: connect, ask, wait for the answer, leave."""

    def __init__(self, client_factory: Optional[Callable] = None, login=None):
        self._factory = client_factory
        self._login = login or _login

    def _client(self):
        if self._factory:
            return self._factory()
        import socketio
        # (The async client, as `wf terminal serve` uses: it goes over aiohttp, which wf has; the plain client
        # would need websocket-client for its websocket.)
        return socketio.AsyncClient(reconnection=False)

    def ask(self, event: str, body: dict, wait_reply: bool = False,
            timeout: float = ANSWER_WAIT) -> dict:
        """Send `event` and return its answer; with `wait_reply`, wait for the Gale's own reply to the call.

        Runs on a thread of its own, with its own event loop, so it can be called from inside one (as MCP tools are)."""
        result: dict = {}

        def run():
            try:
                result["ok"] = asyncio.run(self._ask(event, body, wait_reply, timeout))
            except BaseException as e:  # (Handed back to the caller as it is.)
                result["error"] = e

        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        worker.join()
        if "error" in result:
            raise result["error"]
        return result["ok"]

    async def _ask(self, event: str, body: dict, wait_reply: bool, timeout: float) -> dict:
        url, workspace, token = self._login()
        sio = self._client()
        replies: dict = {}
        arrived = asyncio.Event()

        async def on_reply(data):
            if isinstance(data, dict) and data.get("callId"):
                replies[data["callId"]] = data
                arrived.set()

        sio.on("gale:reply", on_reply)
        await sio.connect(url, headers={"Authorization": f"Bearer {token}"},
                          transports=["websocket"], wait_timeout=15)
        try:
            answer = await sio.call(event, {"workspaceId": workspace, **body}, timeout=15)
            if not isinstance(answer, dict):
                raise RuntimeError("NotesGraph did not answer")
            if answer.get("error"):
                error = answer["error"]
                raise RuntimeError(error.get("message", str(error)) if isinstance(error, dict) else str(error))
            data = answer.get("data") or {}
            if not wait_reply:
                return data
            call_id = data.get("callId")
            while call_id not in replies:
                arrived.clear()
                if call_id in replies:
                    break
                try:
                    await asyncio.wait_for(arrived.wait(), timeout)
                except asyncio.TimeoutError:
                    break
            reply = replies.get(call_id)
            if reply is None:
                gale = (data.get("gale") or {}).get("name", "the Gale")
                raise RuntimeError(f"{gale} did not answer within {timeout:.0f}s")
            if not reply.get("ok"):
                raise RuntimeError(reply.get("error") or "the Gale could not do that")
            return {"gale": data.get("gale"), "result": reply.get("data")}
        finally:
            await sio.disconnect()

    def call(self, op: str, args: dict, gale: Optional[str] = None) -> dict:
        body = {"op": op, "args": {k: v for k, v in args.items() if v is not None}}
        if gale:
            body["gale"] = gale
        return self.ask("gale:call", body, wait_reply=True)


_link = GaleLink()


def _said(fn) -> str:
    try:
        return json.dumps(fn(), indent=2)
    except Exception as err:  # what NotesGraph or the Gale said
        return f"Error: {err}"


# How long a widget's page is given to load before Gale is asked what it takes the page for.
WIDGET_SETTLE = 1.5

NOT_A_WIDGET = (
    "Gale shows this page but does not take it for a widget, so its gale: links do NOTHING when pressed. "
    "(Known in a Gale whose settings folder has a space in its path, as on a Mac: the page's address comes "
    "back with %20 and no longer matches the widgets folder.) Do not hand the person this button: tell them, "
    "and give them the command to run in a terminal."
)


def not_a_widget(state: dict, file: str) -> bool:
    """Whether Gale shows the widget `file` in a tab that it takes for a plain page.

    Only a widget's page may ask Gale for anything: a `gale:` link in a plain page is pressed and nothing happens."""
    tabs = (state.get("result") or {}).get("tabs") or []
    return any(tab.get("kind") != "widget" for tab in tabs if unquote(tab.get("at") or "") == f"file://{file}")


def put_widget(use, title: str, html: str, side: Optional[str], gale: Optional[str]) -> dict:
    """Put the widget in Gale; if its page asks Gale for things, look that Gale will listen, and say so if not."""
    made = use.call("widget", {"title": title, "html": html, "side": side}, gale)
    file = (made.get("result") or {}).get("file")
    if file and "gale:" in html:
        time.sleep(WIDGET_SETTLE)
        try:
            state = use.call("state", {}, gale)
        except Exception:  # (The widget is there; only the look at it failed.)
            return made
        if not_a_widget(state, file):
            made["warning"] = NOT_A_WIDGET
    return made


# A button's colours: its face, its edge, its face under the pointer, and while pressed. (White words read on all four.)
BUTTON_COLORS = {
    "red": ("#c62828", "#ff8a80", "#d32f2f", "#8e0000"),
    "green": ("#2e7d32", "#a5d6a7", "#388e3c", "#1b5e20"),
    "blue": ("#1565c0", "#90caf9", "#1976d2", "#0d47a1"),
    "grey": ("#424242", "#9e9e9e", "#616161", "#212121"),
}


def run_link(cmd: str, on: Optional[str] = None, cwd: Optional[str] = None) -> str:
    """The `gale:run` link that has Gale run `cmd` when a widget's person presses it.

    Every value is escaped whole (a space as %20, a + as %2B): Gale reads a bare + back as a space."""
    fields = [("cmd", cmd), ("on", on), ("cwd", cwd)]
    return "gale:run?" + "&".join(f"{key}={quote(value, safe='')}" for key, value in fields if value)


def button_page(title: str, label: str, cmd: str, note: Optional[str] = None, color: str = "grey",
                on: Optional[str] = None, cwd: Optional[str] = None) -> str:
    """A widget's page that is one button: the whole page is the link, so it cannot be missed in a small pane."""
    label, cmd = label.strip(), cmd.strip()
    if not label:
        raise ValueError("a button needs the words on it (label)")
    if not cmd:
        raise ValueError("a button needs the command a press runs (cmd)")
    if "\n" in cmd or "\r" in cmd:
        # (Gale types the command into a shell and presses Enter: a second line would be run as its own command.)
        raise ValueError("the command must be one line: join its steps with && or ; or put them in a script")
    if color not in BUTTON_COLORS:
        raise ValueError(f"color must be one of {', '.join(BUTTON_COLORS)}, not {color}")
    face, edge, over, down = BUTTON_COLORS[color]
    said = html_text.escape
    # The words fill the pane's width whatever their length: fewer letters, bigger letters.
    wide = max(4.0, min(14.0, 130.0 / max(len(label), 6)))
    under = f'<span class="note">{said(note.strip())}</span>' if note and note.strip() else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{said(title)}</title>
<style>
  html, body {{ height: 100%; margin: 0; background: #121212; }}
  body {{ display: flex; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif; }}
  a#go {{
    flex: 1; margin: 8px; border-radius: 12px; text-decoration: none; cursor: pointer;
    display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center;
    background: {face}; color: #fff; border: 2px solid {edge}; user-select: none; -webkit-user-select: none;
  }}
  a#go:hover {{ background: {over}; }}
  a#go:active {{ background: {down}; }}
  a#go:focus-visible {{ outline: 3px solid #fff; outline-offset: 2px; }}
  .label {{ font-weight: 800; letter-spacing: 0.04em; line-height: 1.05; padding: 0 8px;
            font-size: clamp(18px, min(30vh, {wide:.1f}vw), 96px); }}
  .note, .pressed {{ margin-top: 0.5em; padding: 0 10px; font-size: clamp(11px, min(9vh, 3.6vw), 18px); }}
  .pressed {{ font-weight: 600; min-height: 1.2em; }}
</style>
</head>
<body>
  <a id="go" href="{said(run_link(cmd, on, cwd), quote=True)}">
    <span class="label">{said(label)}</span>
    {under}
    <span class="pressed" id="pressed"></span>
  </a>
  <script>
    // (Only the line under the button changes here: the link itself does the work.)
    document.getElementById("go").addEventListener("click", function () {{
      document.getElementById("pressed").textContent =
        "Pressed at " + new Date().toLocaleTimeString() + ": the terminal shows what it said.";
    }});
  </script>
</body>
</html>
"""


# A scene's models go to Gale inside the call, which may not be bigger than the server lets through.
MAX_MODEL = 6 * 1024 * 1024


def _with_model(op: dict) -> dict:
    """A scene change with its "model" file (a .glb on this machine) put in it, as Gale takes it ("glb")."""
    if not isinstance(op, dict) or "model" not in op:
        return op
    path = Path(str(op["model"])).expanduser()
    if path.suffix.lower() != ".glb":
        raise RuntimeError(f"{path}: a model is a .glb file (glTF binary); export one as that")
    data = path.read_bytes()
    if len(data) > MAX_MODEL:
        raise RuntimeError(f"{path} is {len(data) // 1024} KB; models over {MAX_MODEL // 1024 // 1024} MB are not sent")
    out = {k: v for k, v in op.items() if k != "model"}
    out["glb"] = base64.b64encode(data).decode()
    return out


def register(mcp, link: Optional[GaleLink] = None) -> None:
    """Add the Gale tools to `mcp`."""
    use = link or _link

    @mcp.tool()
    def gale_list() -> str:
        """The Gale editors open now (on Macs and phones), the one used last first.
        Each has a name and platform to pass as `gale` to the other gale_ tools."""
        return _said(lambda: use.ask("gale:list", {}))

    @mcp.tool()
    def gale_state(gale: GaleName = None) -> str:
        """What a Gale shows: its tabs, its panes and the lines between them (by number,
        for gale_resize), its saved views, the workspace's machines, and its window size."""
        return _said(lambda: use.call("state", {}, gale))

    @mcp.tool()
    def gale_show(
        path: Annotated[Optional[str], "A file on the Gale's machine"] = None,
        url: Annotated[Optional[str], "A web page"] = None,
        note: Annotated[Optional[str], "A NotesGraph note id"] = None,
        session: Annotated[Optional[str], "An agent session id"] = None,
        tab: Annotated[Optional[int], "A tab's number, as gale_state lists it, to bring to the front"] = None,
        side: Side = None,
        gale: GaleName = None,
    ) -> str:
        """Show a file, web page, note, session or tab in Gale; with `side`, in a new pane."""
        return _said(lambda: use.call("show", {"path": path, "url": url, "note": note,
                                               "session": session, "tab": tab, "side": side}, gale))

    @mcp.tool()
    def gale_widget(
        title: Annotated[str, "The widget's name: the same title again replaces it"],
        html: Annotated[str, "A whole HTML page; it may use CSS and JavaScript"],
        side: Side = None,
        gale: GaleName = None,
    ) -> str:
        """Put a widget in Gale: a small page of HTML shown in a tab or pane.

        Its links (or `location.href = ...` in its script) can ask Gale for things
        when the person presses them:
        - `gale:view?name=<view>`: bring back a saved view (gale_state lists them).
        - `gale:run?cmd=<command>&on=<machine>&cwd=<folder>`: run a shell command in
          a terminal the person can see. Without `on`, on the Mac Gale runs it in its
          own terminal; on a phone, `on` names the machine (gale_state lists them).
        Escape values in the link (e.g. encodeURIComponent).
        For a widget that is just one button running one command, use gale_button.
        Read the answer: a `warning` in it means its links will do nothing."""
        return _said(lambda: put_widget(use, title, html, side, gale))

    @mcp.tool()
    def gale_button(
        title: Annotated[str, "The widget's name, on its tab: the same title again replaces it where it is"],
        label: Annotated[str, "The words on the button, a few at most (e.g. STOP ARMS)"],
        cmd: Annotated[str, "The shell command one press runs: one line, needing no typed answer"],
        note: Annotated[Optional[str], "One line under the label: what a press does"] = None,
        color: Annotated[str, "red (a stop), green, blue or grey"] = "grey",
        on: Annotated[Optional[str], "The machine to run it on (gale_state lists them): for a phone, or "
                                     "another machine. On a Mac leave it out"] = None,
        cwd: Annotated[Optional[str], "A folder to run it in (default: where the terminal starts)"] = None,
        side: Side = None,
        gale: GaleName = None,
    ) -> str:
        """Put a button in Gale: a widget whose whole page is one button.

        One press runs `cmd` at once, with no question asked. On a Mac, Gale opens a new
        terminal under the text and types the command into its shell, so the person sees
        what it says. That shell has to start first (about a second), and has the person's
        own PATH. The command is not shown on the button: say what a press does in `note`.

        Before making one:
        - Run the exact command yourself, in a shell on that machine, and read what it says.
        - It must need no typed answer. One that stops at a prompt (an ssh password, a
          "sure?") looks pressed and does nothing: give it a key, sshpass, or -y.
        - What is in `cmd` is kept as written in the widget's file on that machine (the
          tool's answer names it). Tell the person if it holds a password.
        - You cannot press it. Ask the person to press it once, at a moment when that does
          no harm, and say what the terminal showed.
        With `side` it opens beside the pane in front (often half of it: gale_state, then
        gale_resize). For more than one button, or a press that should ask first, write the
        page with gale_widget.
        Read the answer: a `warning` in it means a press will do nothing."""
        return _said(lambda: put_widget(use, title, button_page(title, label, cmd, note, color, on, cwd), side, gale))

    @mcp.tool()
    def gale_resize(
        line: Annotated[Optional[int], "Which line between panes (gale_state numbers them)"] = None,
        share: Annotated[Optional[float], "Where it goes: the share (0.1-0.9) of the room before it"] = None,
        width: Annotated[Optional[float], "The window's new width, in points (Mac only)"] = None,
        height: Annotated[Optional[float], "The window's new height, in points (Mac only)"] = None,
        gale: GaleName = None,
    ) -> str:
        """Move a line between Gale's panes, or resize its window."""
        return _said(lambda: use.call("resize", {"line": line, "share": share,
                                                 "width": width, "height": height}, gale))

    @mcp.tool()
    def gale_view(
        name: Annotated[str, "The view's name"],
        save: Annotated[bool, "Keep what Gale shows now as this view, instead of bringing it back"] = False,
        gale: GaleName = None,
    ) -> str:
        """Bring back a saved Gale view (its panes, tabs and sessions), or save the
        current layout as one. Views are kept in NotesGraph, for every Gale."""
        return _said(lambda: use.call("view", {"name": name, "save": True if save else None}, gale))

    @mcp.tool()
    def gale_scene(
        name: Annotated[str, "The scene's name: the same name again changes that scene where it is"],
        ops: Annotated[list[dict], "The changes, in order (see above)"],
        side: Side = None,
        show: Annotated[bool, "Bring the scene to the front if it is not on show"] = True,
        gale: GaleName = None,
    ) -> str:
        """Build a live 3D scene in Gale, which the person can orbit, fly or walk around in.

        A scene opens in a tab or pane the first time; after that each call changes it in
        place (no reload), so call it again and again as you build. Gale keeps what is in
        it, across restarts too. Positions are [x, y, z] in metres, y up, the ground at y=0;
        rotations are degrees about x, y, z; colours CSS ("#a0522d", "orange").
        Each change is an object with an "op":
        - {"op": "add", "id", "shape": "box|sphere|cylinder|cone|torus|plane", "size": [w, h, d]
           (sphere [diameter], cylinder/cone [diameter, height], torus [diameter, thickness]),
           "position", "rotation", "scale", "color", "metalness", "roughness", "opacity",
           "emissive", "shadows", "spin": [degrees a second about x, y, z]}
          or, for a model, "model": "/path/to/part.glb" (a glTF binary on this machine, e.g.
          one sculta exported) instead of "shape".
        - {"op": "set", "id", ...}: change only what it says of a thing (moves, colours...).
        - {"op": "remove", "id"}
        - {"op": "light", "id", "kind": "sun|point|spot|ambient|sky", "color", "intensity",
           "position", "target", "distance", "angle", "shadows", "ground" (sky's lower colour)}.
          A new scene has a "sun" and a "sky" light already.
        - {"op": "ground", "size", "color", "grid": true|false, "visible"}
        - {"op": "sky", "color"} or {"op": "sky", "top", "bottom"}; "fog": [near, far] or null.
        - {"op": "camera", "position", "target", "mode": "orbit|fly|walk", "fov"}
        - {"op": "clear"}: back to an empty scene (ground, sky, sun).
        Use gale_scene_look to see what a scene holds."""
        def build():
            changes = [_with_model(op) for op in ops]
            return use.call("scene", {"name": name, "ops": changes, "side": side,
                                      "show": None if show else False}, gale)
        return _said(build)

    @mcp.tool()
    def gale_scene_look(
        name: Annotated[str, "The scene's name"],
        gale: GaleName = None,
    ) -> str:
        """What a scene in Gale holds now: each thing, light, the ground, sky and camera, as
        the change that would make it so (a model's file is given by its size)."""
        return _said(lambda: use.call("scene", {"name": name, "ops": [], "look": True}, gale))

    @mcp.tool()
    def gale_send(
        path: Annotated[str, "A file on this machine (where the agent runs) to send"],
        name: Annotated[Optional[str], "What to call it there (default: its own name)"] = None,
        open: Annotated[bool, "Open it in Gale once it is there"] = True,
        side: Side = None,
        gale: GaleName = None,
    ) -> str:
        """Send a file to a Gale, into its Downloads folder (on a phone too), and open it there."""
        def send():
            data = Path(path).expanduser().read_bytes()
            if len(data) > 6 * 1024 * 1024:
                raise RuntimeError("files over 6 MB are not sent")
            return use.call("send", {"name": name or Path(path).name,
                                     "data": base64.b64encode(data).decode(),
                                     "open": None if open else False, "side": side}, gale)
        return _said(send)

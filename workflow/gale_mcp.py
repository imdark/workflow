"""Tools for agents to drive Gale, the editor, wherever it is open.

A Gale joins its NotesGraph workspace's live channel and says hello; these
tools reach it there (``gale:call`` through the NotesGraph gateway, the
answer coming back as ``gale:reply``), so an agent on one machine can drive
the Gale on another, or on a phone. With no Gale named, the one last
brought to the front is driven.

Registered on wf's ``wf-tools`` MCP server by ``register``.
"""

import base64
import json
import asyncio
import threading
from pathlib import Path
from typing import Annotated, Callable, Optional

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
        Escape values in the link (e.g. encodeURIComponent)."""
        return _said(lambda: use.call("widget", {"title": title, "html": html, "side": side}, gale))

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

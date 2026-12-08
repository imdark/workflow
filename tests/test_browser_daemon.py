"""The browser daemon against a Chrome the user already has open: it finds the browser from the profile's
DevToolsActivePort file, lists tabs without attaching to them, attaches to one tab only, and reconnects after
the browser drops the connection. Chrome is played by a small websocket server that records every command."""

import asyncio
import json

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from workflow import browser_daemon as bd

TABS = [
    {"targetId": "T1", "type": "page", "url": "https://mail.example/inbox", "title": "Inbox"},
    {"targetId": "T2", "type": "page", "url": "https://console.example/admin", "title": "Admin"},
    {"targetId": "W1", "type": "service_worker", "url": "https://mail.example/sw.js", "title": "sw"},
]


class FakeChrome:
    """Speaks just enough CDP: target listing, flat-session attach, evaluate."""

    def __init__(self):
        self.commands = []
        self.sockets = []
        self.connections = 0
        self.sessions = {}

    async def handle(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.connections += 1
        self.sockets.append(ws)
        async for msg in ws:
            cmd = json.loads(msg.data)
            self.commands.append(cmd)
            method, params, session = cmd["method"], cmd.get("params", {}), cmd.get("sessionId")
            if session is not None and session not in self.sessions:
                await ws.send_json({"id": cmd["id"], "error": {"code": -32001, "message": "Session with given id not found."}})
                continue
            result = {}
            if method == "Target.getTargets":
                result = {"targetInfos": TABS}
            elif method == "Target.attachToTarget":
                sid = f"S{len(self.sessions) + 1}"
                self.sessions[sid] = params["targetId"]
                result = {"sessionId": sid}
            elif method == "Runtime.evaluate":
                result = {"result": {"type": "string", "value": f"{self.sessions[session]}:{params['expression']}"}}
            await ws.send_json({"id": cmd["id"], "result": result})
        return ws

    def methods(self):
        return [c["method"] for c in self.commands]

    async def drop_connections(self):
        self.sessions.clear()  # a restarted browser knows none of the old session ids
        for ws in self.sockets:
            await ws.close()
        self.sockets.clear()


def run(scenario):
    """Start a fake Chrome and the daemon's HTTP app wired to it, then run `scenario(chrome, client)`."""

    async def main():
        chrome = FakeChrome()
        chrome_app = web.Application()
        chrome_app.router.add_get("/devtools/browser/abc", chrome.handle)
        async with TestServer(chrome_app) as server:
            endpoint = f"ws://127.0.0.1:{server.port}/devtools/browser/abc"
            bd.browser = bd.Browser(bd.CDP(endpoint, connect_timeout=5))
            try:
                async with TestClient(TestServer(bd.build_app())) as client:
                    await scenario(chrome, client)
            finally:
                await bd.browser.cdp.close()
                bd.browser = None

    asyncio.run(main())


def test_endpoint_is_read_from_the_profiles_devtools_port_file(tmp_path):
    port_file = tmp_path / "DevToolsActivePort"
    port_file.write_text("9222\n/devtools/browser/0c9170e5-eb9c\n")
    listening = lambda port: True

    assert bd.ws_endpoint_from_port_files(files=[port_file], is_listening=listening) == \
        "ws://127.0.0.1:9222/devtools/browser/0c9170e5-eb9c"
    # Asked for a specific port, a file for another browser's port is not an answer.
    assert bd.ws_endpoint_from_port_files(9333, files=[port_file], is_listening=listening) is None
    # Chrome leaves the file behind when it quits; nothing listening means it is stale.
    assert bd.ws_endpoint_from_port_files(files=[port_file], is_listening=lambda port: False) is None


def test_missing_and_malformed_port_files_are_skipped(tmp_path):
    good = tmp_path / "good"
    good.write_text("9555\n/devtools/browser/xyz")
    garbage = tmp_path / "garbage"
    garbage.write_text("not a port\n")
    no_path = tmp_path / "no_path"
    no_path.write_text("9222\n")

    assert bd.ws_endpoint_from_port_files(
        files=[tmp_path / "absent", garbage, no_path, good], is_listening=lambda port: True
    ) == "ws://127.0.0.1:9555/devtools/browser/xyz"


def test_discovery_falls_back_to_the_port_file_when_json_version_is_a_404(tmp_path, monkeypatch):
    """A Chrome with debugging switched on from chrome://inspect answers 404 on /json/version."""

    async def main():
        app = web.Application()  # no routes: every path is a 404
        async with TestServer(app) as server:
            port_file = tmp_path / "DevToolsActivePort"
            port_file.write_text(f"{server.port}\n/devtools/browser/abc\n")
            monkeypatch.setattr(bd, "devtools_port_files", lambda: [port_file])
            return server.port, await bd.discover_ws_endpoint(server.port)

    port, endpoint = asyncio.run(main())
    assert endpoint == f"ws://127.0.0.1:{port}/devtools/browser/abc"


def test_discovery_says_how_to_enable_debugging_when_no_chrome_is_found(monkeypatch):
    monkeypatch.setattr(bd, "devtools_port_files", lambda: [])
    with pytest.raises(bd.BrowserError, match="chrome://inspect"):
        asyncio.run(bd.discover_ws_endpoint(1))  # nothing listens on port 1


def test_listing_pages_attaches_to_no_tab():
    async def scenario(chrome, client):
        data = await (await client.post("/pages")).json()
        assert [p["url"] for p in data["pages"]] == ["https://mail.example/inbox", "https://console.example/admin"]
        assert chrome.methods() == ["Target.getTargets"]

    run(scenario)


def test_selecting_a_page_attaches_to_that_tab_only_and_eval_runs_there():
    async def scenario(chrome, client):
        selected = await (await client.post("/select_page", json={"url_contains": "console.example"})).json()
        assert selected["id"] == "T2"

        data = await (await client.post("/eval", json={"script": "() => document.title"})).json()
        assert data["status"] == "ok"
        assert data["value"] == "T2:(() => document.title\n)()"  # a function is called
        data = await (await client.post("/eval", json={"script": "2 + 2"})).json()
        assert data["value"] == "T2:2 + 2"  # an expression is evaluated as written

        attached = [c["params"]["targetId"] for c in chrome.commands if c["method"] == "Target.attachToTarget"]
        assert attached == ["T2"]

        pages = (await (await client.post("/pages")).json())["pages"]
        assert [p["current"] for p in pages] == [False, True]

    run(scenario)


def test_select_page_without_a_match_is_a_404():
    async def scenario(chrome, client):
        resp = await client.post("/select_page", json={"url_contains": "nowhere.example"})
        assert resp.status == 404
        assert (await resp.json())["status"] == "error"

    run(scenario)


def test_reconnects_and_reattaches_to_the_same_tab_after_chrome_drops_the_connection():
    async def scenario(chrome, client):
        await client.post("/select_page", json={"url_contains": "console.example"})
        await chrome.drop_connections()
        await asyncio.sleep(0.1)

        data = await (await client.post("/eval", json={"script": "1"})).json()
        assert data == {"status": "ok", "result": "T2:1", "value": "T2:1"}
        assert chrome.connections == 2

    run(scenario)


def test_a_chrome_that_never_accepts_is_reported_as_the_permission_prompt():
    """Chrome holds the websocket handshake open while it shows 'Allow remote debugging?'."""

    async def main():
        async def never_answers(request):
            await asyncio.sleep(30)

        app = web.Application()
        app.router.add_get("/devtools/browser/abc", never_answers)
        async with TestServer(app) as server:
            cdp = bd.CDP(f"ws://127.0.0.1:{server.port}/devtools/browser/abc", connect_timeout=0.3)
            try:
                with pytest.raises(bd.BrowserError, match="Allow remote debugging"):
                    await cdp.send("Target.getTargets")
            finally:
                await cdp.close()

    asyncio.run(main())


def test_key_names_map_to_cdp_key_events():
    assert bd.key_event("Enter", 0) == {"key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13, "text": "\r"}
    assert bd.key_event("a", 0)["text"] == "a"
    # With Control held the key is a shortcut, not typed text.
    assert bd.key_event("a", bd.MODIFIER_BITS["Control"]) == {"key": "a", "code": "KeyA", "windowsVirtualKeyCode": 65, "text": ""}
    with pytest.raises(bd.BrowserError, match="unknown key"):
        bd.key_event("NoSuchKey", 0)


def test_status_ignores_a_state_file_left_by_a_dead_daemon(tmp_path, monkeypatch):
    state = tmp_path / "state"
    monkeypatch.setattr(bd, "STATE_FILE", state)
    state.write_text(json.dumps({"pid": 2 ** 30, "port": 18765, "running": True}))
    assert bd.get_status() == {"running": False}

    import os
    state.write_text(json.dumps({"pid": os.getpid(), "port": 18765, "running": True}))
    assert bd.get_status() == {"running": True, "port": 18765, "pid": os.getpid()}

"""Gale tools: a call goes through the gateway and its answer is waited for."""

import base64
import json
from urllib.parse import unquote_plus

import pytest

from workflow import gale_mcp
from workflow.gale_mcp import (
    BUTTON_COLORS,
    GaleLink,
    button_page,
    not_a_widget,
    register,
    run_link,
)


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(gale_mcp, "WIDGET_SETTLE", 0)


def tools_of(client):
    tools = {}

    class Mcp:
        def tool(self):
            def keep(fn):
                tools[fn.__name__] = fn
                return fn
            return keep

    register(Mcp(), link(client))
    return tools


class FakeClient:
    """A socket.io client whose gateway answers `gale:call` and then sends the Gale's reply."""

    def __init__(self, reply, answer=None, by_op=None):
        self.handlers, self.sent, self.reply, self.answer = {}, [], reply, answer
        self.by_op = by_op or {}  # (What the Gale replies to one op, where that differs.)
        self.connected = False

    def on(self, event, handler):
        self.handlers[event] = handler

    async def connect(self, url, headers, transports, wait_timeout):
        self.connected = (url, headers["Authorization"])

    async def call(self, event, body, timeout):
        self.sent.append((event, body))
        if self.answer is not None:
            return self.answer
        if event == "gale:list":
            return {"data": {"gales": [{"name": "laptop"}]}}
        reply = self.by_op.get(body.get("op"), self.reply)
        if reply is not None:
            # (The Gale's answer can come before the call's own.)
            await self.handlers["gale:reply"]({"callId": "c1", **reply})
        return {"data": {"callId": "c1", "gale": {"name": "laptop"}}}

    async def disconnect(self):
        self.connected = False


def link(client):
    return GaleLink(client_factory=lambda: client, login=lambda: ("https://ng", "w", "tok"))


def test_a_call_is_sent_to_the_named_gale_and_its_answer_returned():
    client = FakeClient({"ok": True, "data": {"shown": True}})
    got = link(client).call("show", {"path": "/a", "side": None}, gale="phone")
    assert client.sent == [("gale:call", {"workspaceId": "w", "op": "show", "args": {"path": "/a"}, "gale": "phone"})]
    assert got == {"gale": {"name": "laptop"}, "result": {"shown": True}}
    assert client.connected is False


def test_a_refusal_or_silence_is_an_error():
    with pytest.raises(RuntimeError, match="there is no /a"):
        link(FakeClient({"ok": False, "error": "there is no /a"})).call("show", {"path": "/a"})
    with pytest.raises(RuntimeError, match="No Gale is open"):
        link(FakeClient(None, answer={"error": {"message": "No Gale is open in this workspace"}})).call("state", {})
    slow = GaleLink(client_factory=lambda: FakeClient(None), login=lambda: ("u", "w", "t"))
    with pytest.raises(RuntimeError, match="did not answer"):
        slow.ask("gale:call", {"op": "state", "args": {}}, wait_reply=True, timeout=0.05)


def test_the_tools_are_registered_and_say_errors_as_text():
    tools = {}

    class Mcp:
        def tool(self):
            def keep(fn):
                tools[fn.__name__] = fn
                return fn
            return keep

    register(Mcp(), link(FakeClient({"ok": True, "data": {"file": "/w/x.html"}})))
    assert {"gale_list", "gale_state", "gale_show", "gale_widget", "gale_button", "gale_resize", "gale_view",
            "gale_send"} <= set(tools)
    assert json.loads(tools["gale_widget"]("Board", "<p>hi</p>"))["result"] == {"file": "/w/x.html"}
    assert json.loads(tools["gale_list"]())["gales"] == [{"name": "laptop"}]
    assert tools["gale_send"]("/no/such/file").startswith("Error:")


def test_a_run_link_escapes_what_gale_would_read_as_something_else():
    # (Gale reads a bare + as a space, and & and = as the next field: all three are in this command.)
    cmd = "/opt/bin/x -p a+b 'c d' && echo e=f"
    got = run_link(cmd, on="lap top", cwd="/a b")
    assert got == ("gale:run?cmd=%2Fopt%2Fbin%2Fx%20-p%20a%2Bb%20%27c%20d%27%20%26%26%20echo%20e%3Df"
                   "&on=lap%20top&cwd=%2Fa%20b")
    assert unquote_plus(got.split("cmd=")[1].split("&")[0]) == cmd
    assert run_link("ls") == "gale:run?cmd=ls"


def test_a_button_page_is_one_link_that_runs_the_command():
    page = button_page("Stop <it>", "STOP & GO", "ssh rig ./stop && echo done", note="halts <both> arms", color="red")
    # The link, with its & written as HTML needs it; the words, with theirs.
    assert 'href="gale:run?cmd=ssh%20rig%20.%2Fstop%20%26%26%20echo%20done"' in page
    assert "STOP &amp; GO" in page and "halts &lt;both&gt; arms" in page and "<title>Stop &lt;it&gt;</title>" in page
    assert BUTTON_COLORS["red"][0] in page
    # The command is on the page once, in the link: not as words a passer-by reads.
    assert "ssh rig" not in page
    assert 'href="gale:run?cmd=ls&amp;on=phone%20mac"' in button_page("T", "Go", "ls", on="phone mac")
    assert 'class="note"' not in button_page("T", "Go", "ls")


def test_a_button_that_could_not_work_is_refused():
    for bad, why in (({"label": "Go", "cmd": "a\nb"}, "one line"), ({"label": "Go", "cmd": "  "}, "command"),
                     ({"label": " ", "cmd": "ls"}, "words"),
                     ({"label": "Go", "cmd": "ls", "color": "pink"}, "color")):
        with pytest.raises(ValueError, match=why):
            button_page("T", **bad)


def test_the_button_tool_sends_its_page_as_a_widget():
    seen = {"ok": True, "data": {"tabs": [{"at": "file:///w/stop.html", "kind": "widget"}]}}
    client = FakeClient({"ok": True, "data": {"file": "/w/stop.html"}}, by_op={"state": seen})
    tools = tools_of(client)
    got = json.loads(tools["gale_button"]("Stop", "STOP", "ssh rig ./stop", note="halts it", color="red", side="bottom"))
    assert got["result"] == {"file": "/w/stop.html"} and "warning" not in got
    (event, body), (_, looked) = client.sent
    assert (event, body["op"], body["args"]["title"], body["args"]["side"]) == ("gale:call", "widget", "Stop", "bottom")
    assert body["args"]["html"] == button_page("Stop", "STOP", "ssh rig ./stop", "halts it", "red")
    assert looked["op"] == "state"
    # A button that could not work is said, and nothing is sent.
    assert tools["gale_button"]("Stop", "STOP", "a\nb").startswith("Error: the command must be one line")
    assert len(client.sent) == 2


def test_a_button_gale_would_not_listen_to_is_said():
    # (On a Mac the widgets are under "Application Support": the page's address comes back with %20, and Gale
    # took such a page for a plain one, whose gale: links it ignores. xidax1's stop button, 2026-12-22.)
    file = "/Users/m/Library/Application Support/rea-text-editor/widgets/stop.html"
    plain = {"at": "file:///Users/m/Library/Application%20Support/rea-text-editor/widgets/stop.html", "kind": "page"}
    made = {"ok": True, "data": {"file": file}}
    client = FakeClient(made, by_op={"state": {"ok": True, "data": {"tabs": [{"at": "http://x/", "kind": "page"}, plain]}}})
    got = json.loads(tools_of(client)["gale_button"]("Stop", "STOP", "ssh rig ./stop"))
    assert "do NOTHING when pressed" in got["warning"] and got["result"] == {"file": file}
    # One tab of it that is taken for a widget does not make the other one work.
    both = {"result": {"tabs": [plain, {"at": f"file://{file}", "kind": "widget"}]}}
    assert not_a_widget(both, file) and not not_a_widget({"result": {"tabs": both["result"]["tabs"][1:]}}, file)
    assert not not_a_widget({"result": {"tabs": []}}, file) and not not_a_widget({}, file)
    # A widget that asks Gale for nothing is not looked at again; one whose look fails is still made.
    quiet = FakeClient(made)
    assert "warning" not in json.loads(tools_of(quiet)["gale_widget"]("Board", "<p>hi</p>")) and len(quiet.sent) == 1
    deaf = FakeClient(made, by_op={"state": {"ok": False, "error": "busy"}})
    assert json.loads(tools_of(deaf)["gale_widget"]("Go", '<a href="gale:view?name=a">a</a>')) == {
        "gale": {"name": "laptop"}, "result": {"file": file}}


def test_a_scene_is_built_in_gale_with_its_models_sent_along(tmp_path):
    model = tmp_path / "part.glb"
    model.write_bytes(b"glTF-bytes")
    client = FakeClient({"ok": True, "data": {"scene": "Shop", "count": 2}})
    tools = tools_of(client)
    ops = [{"op": "add", "id": "bench", "shape": "box", "size": [2, 1, 1]},
           {"op": "add", "id": "part", "model": str(model), "position": [0, 1, 0]}]
    got = json.loads(tools["gale_scene"]("Shop", ops, side="right"))
    assert got["result"] == {"scene": "Shop", "count": 2}
    (event, body), = client.sent
    assert (event, body["op"], body["args"]["name"], body["args"]["side"]) == ("gale:call", "scene", "Shop", "right")
    sent = body["args"]["ops"]
    assert sent[0] == ops[0]
    assert "model" not in sent[1] and base64.b64decode(sent[1]["glb"]) == b"glTF-bytes" and sent[1]["position"] == [0, 1, 0]
    # Only a .glb is a model; nothing is sent for one that is not.
    (tmp_path / "part.stl").write_bytes(b"solid")
    assert "glTF binary" in tools["gale_scene"]("Shop", [{"op": "add", "id": "x", "model": str(tmp_path / "part.stl")}])
    assert len(client.sent) == 1
    json.loads(tools["gale_scene_look"]("Shop"))
    assert client.sent[-1][1]["args"] == {"name": "Shop", "ops": [], "look": True}

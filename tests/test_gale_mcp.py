"""Gale tools: a call goes through the gateway and its answer is waited for."""

import json

import pytest

from workflow.gale_mcp import GaleLink, register


class FakeClient:
    """A socket.io client whose gateway answers `gale:call` and then sends the Gale's reply."""

    def __init__(self, reply, answer=None):
        self.handlers, self.sent, self.reply, self.answer = {}, [], reply, answer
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
        if self.reply is not None:
            # (The Gale's answer can come before the call's own.)
            await self.handlers["gale:reply"]({"callId": "c1", **self.reply})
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
    assert {"gale_list", "gale_state", "gale_show", "gale_widget", "gale_resize", "gale_view", "gale_send"} <= set(tools)
    assert json.loads(tools["gale_widget"]("Board", "<p>hi</p>"))["result"] == {"file": "/w/x.html"}
    assert json.loads(tools["gale_list"]())["gales"] == [{"name": "laptop"}]
    assert tools["gale_send"]("/no/such/file").startswith("Error:")

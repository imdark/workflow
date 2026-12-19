"""`wf terminal serve`'s direct channel: a browser's WebRTC data channel to a session."""

import asyncio
import shutil
import stat
import tempfile
from pathlib import Path

import pytest

from workflow.deploy import terminal_direct
from workflow.deploy.terminal_direct import Direct, Ring, units
from workflow.deploy.terminal_serve import Device


def test_offsets_count_as_a_browser_does():
    assert units("abc") == 3
    assert units("é") == 1
    assert units("😀") == 2  # a surrogate pair in a JavaScript string


def test_the_ring_keeps_recent_output_and_replays_from_an_offset(monkeypatch):
    monkeypatch.setattr(terminal_direct, "RING_LIMIT", 10)
    ring = Ring()
    for offset, text in [(0, "aaaa"), (4, "bbbb"), (8, "cccc")]:
        ring.add(offset, text)
    # Over the limit: the oldest piece went.
    assert [o for o, _ in ring.since(0)] == [4, 8]
    # A piece that only partly follows the offset is sent whole.
    assert ring.since(9) == [(8, "cccc")]
    assert ring.since(12) == []


def test_output_is_numbered_where_it_starts():
    events = []

    async def emit(ev, body):
        events.append((ev, body))

    async def go():
        d = Device("w", "dev", emit, overrides={"claude": "printf 'h😀\\n'"})
        await d.spawn({"id": "s1", "harness": "claude"})
        for _ in range(100):
            if any(e == "terminal:device:exit" for e, _ in events):
                break
            await asyncio.sleep(0.05)
        return d

    d = asyncio.run(go())
    out = [b for e, b in events if e == "terminal:device:output"]
    assert out[0]["offset"] == 0
    # Each piece starts where the one before ended, in UTF-16 units.
    at = 0
    for b in out:
        assert b["offset"] == at
        at += units(b["data"])
    assert at == units("h😀\r\n")
    assert d.printed == {}  # forgotten with the session


# --- with a real peer ----------------------------------------------------------

async def viewer(direct: Direct, sid: str, to_viewer: asyncio.Queue, since=0):
    """What the browser does: ask, answer the offer, say where it is.
    Returns (pc, channel, received messages queue)."""
    from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription

    await direct.on_signal({"sessionId": sid, "viewer": "v1", "data": {"type": "want"}})
    offer = await asyncio.wait_for(to_viewer.get(), 10)
    assert offer["type"] == "offer" and offer["iceServers"] == []
    pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    got: asyncio.Queue = asyncio.Queue()
    opened = asyncio.get_running_loop().create_future()

    @pc.on("datachannel")
    def on_channel(ch):
        ch.on("message", got.put_nowait)
        opened.set_result(ch)

    await pc.setRemoteDescription(RTCSessionDescription(offer["sdp"], "offer"))
    await pc.setLocalDescription(await pc.createAnswer())
    await direct.on_signal({"sessionId": sid, "viewer": "v1",
                            "data": {"type": "answer", "sdp": pc.localDescription.sdp}})
    ch = await asyncio.wait_for(opened, 15)
    for _ in range(100):
        if ch.readyState == "open":
            break
        await asyncio.sleep(0.05)
    ch.send(f"s{since}")
    return pc, ch, got


def parse(message: str):
    head, _, data = message.partition("\n")
    assert head[0] == "o"
    return int(head[1:]), data


async def output_from(get):
    """The next output message; "r" (caught up) is passed over."""
    while True:
        message = await asyncio.wait_for(get(), 10)
        if message != "r":
            return parse(message)


def test_a_viewer_types_and_reads_over_the_channel():
    pytest.importorskip("aiortc")
    events, shown = [], []

    async def emit(ev, body):
        events.append((ev, body))

    async def go():
        to_viewer: asyncio.Queue = asyncio.Queue()

        async def signal(sid, who, data):
            assert (sid, who) == ("s1", "v1")
            to_viewer.put_nowait(data)

        # `cat` with the terminal's own echo: what is typed comes back.
        d = Device("w", "dev", emit, overrides={"claude": "cat"})
        d.direct = Direct(signal, d.stdin, lambda sid: sid in d.ptys, [],
                          on_event=lambda kind, detail=None: shown.append(kind))
        await d.spawn({"id": "s1", "harness": "claude"})
        d.stdin("s1", "before\n")
        await asyncio.sleep(0.5)

        # It joins having seen nothing: the channel replays from the start.
        pc, ch, got = await viewer(d.direct, "s1", to_viewer, since=0)
        text, at = "", 0
        while "before" not in text:
            offset, data = await output_from(got.get)
            assert offset == at
            text, at = text + data, at + units(data)

        ch.send("ihello\n")
        while "hello" not in text:
            offset, data = await output_from(got.get)
            assert offset == at
            text, at = text + data, at + units(data)

        # The gateway was sent the same output at the same offsets.
        relayed = "".join(b["data"] for e, b in events if e == "terminal:device:output")
        for _ in range(40):
            if "hello" in relayed:
                break
            await asyncio.sleep(0.05)
            relayed = "".join(b["data"] for e, b in events if e == "terminal:device:output")
        assert relayed.startswith(text) or text.startswith(relayed)

        await d.kill_all()
        await pc.close()
        await d.direct.close()
        return d

    d = asyncio.run(go())
    assert "direct" in shown
    assert d.direct.peers == {} and d.direct.rings == {}


def test_a_viewer_that_is_caught_up_is_sent_only_what_is_new():
    pytest.importorskip("aiortc")

    async def emit(ev, body):
        pass

    async def go():
        to_viewer: asyncio.Queue = asyncio.Queue()

        async def signal(sid, who, data):
            to_viewer.put_nowait(data)

        d = Device("w", "dev", emit, overrides={"claude": "cat"})
        d.direct = Direct(signal, d.stdin, lambda sid: sid in d.ptys, [])
        await d.spawn({"id": "s1", "harness": "claude"})
        d.stdin("s1", "old\n")
        await asyncio.sleep(0.5)
        have = d.printed["s1"]
        pc, ch, got = await viewer(d.direct, "s1", to_viewer, since=have)
        # Nothing to replay: told at once that it is caught up.
        assert await asyncio.wait_for(got.get(), 10) == "r"
        ch.send("inew\n")
        offset, data = await output_from(got.get)
        await d.kill_all()
        await pc.close()
        await d.direct.close()
        return have, offset, data

    have, offset, data = asyncio.run(go())
    assert offset == have and "old" not in data and "new" in data


def test_nobody_gets_a_channel_to_a_session_that_is_not_running():
    pytest.importorskip("aiortc")
    sent = []

    async def go():
        async def signal(sid, who, data):
            sent.append(data)

        direct = Direct(signal, lambda *a: None, lambda sid: False)
        await direct.on_signal({"sessionId": "nope", "viewer": "v1", "data": {"type": "want"}})
        return direct

    direct = asyncio.run(go())
    assert sent == [] and direct.peers == {}


def test_an_interface_that_never_answers_is_not_waited_five_seconds_for():
    pytest.importorskip("aiortc")
    import inspect

    from aioice import ice

    terminal_direct.gather_briefly()
    waits = ice.Connection.get_component_candidates
    assert inspect.signature(waits).parameters["timeout"].default == terminal_direct.GATHER_SECONDS
    # Asked for again, it is not wrapped again.
    terminal_direct.gather_briefly()
    assert ice.Connection.get_component_candidates is waits


def test_gathering_stops_soon_after_the_first_address_is_seen():
    async def go():
        async def after(seconds, fails=False):
            await asyncio.sleep(seconds)
            if fails:
                raise OSError("unreachable")
            return seconds

        tasks = [asyncio.ensure_future(after(0.01, fails=True)), asyncio.ensure_future(after(0.05)),
                 asyncio.ensure_future(after(0.1)), asyncio.ensure_future(after(30))]
        started = asyncio.get_running_loop().time()
        done, pending = await terminal_direct._Gathering.wait(tasks, timeout=5)
        took = asyncio.get_running_loop().time() - started
        for t in pending:
            t.cancel()
        return took, sorted(t.result() for t in done if t.exception() is None), len(pending)

    took, results, pending = asyncio.run(go())
    # The one never answering is let go SETTLE_SECONDS after the first answer; those answering meanwhile are kept.
    assert took < 0.05 + terminal_direct.SETTLE_SECONDS + 0.2
    assert results == [0.05, 0.1] and pending == 1


def test_gathering_with_no_answer_waits_the_whole_timeout():
    async def go():
        async def fails():
            raise OSError("unreachable")

        never = asyncio.ensure_future(asyncio.sleep(30))
        done, pending = await terminal_direct._Gathering.wait([asyncio.ensure_future(fails()), never], timeout=0.2)
        never.cancel()
        return len(done), len(pending)

    assert asyncio.run(go()) == (1, 1)


def test_a_public_stun_server_unless_the_device_names_its_own():
    pytest.importorskip("aiortc")
    servers = terminal_direct._ice_servers
    # Unset: the default, for both ends.
    ours, theirs = servers(None)
    assert theirs == [{"urls": "stun:stun.l.google.com:19302"}] and len(ours) == 1
    # An empty list is a choice: none.
    assert servers([]) == ([], [])
    ours, theirs = servers(["stun:mine:3478",
                            {"urls": "turn:mine:3478", "username": "u", "credential": "c"}])
    assert theirs == [{"urls": "stun:mine:3478"},
                      {"urls": "turn:mine:3478", "username": "u", "credential": "c"}]


# --- a viewer on this machine ----------------------------------------------------

@pytest.fixture
def sock_dir():
    """A folder with a short path: a Unix socket's is limited to about 100
    bytes, less than pytest's tmp_path on macOS."""
    path = Path(tempfile.mkdtemp(prefix="wf", dir="/tmp"))
    yield path
    shutil.rmtree(path, ignore_errors=True)


async def local_viewer(path, sid, since=0):
    reader, writer = await asyncio.open_unix_connection(str(path))
    writer.write(terminal_direct.frame(f"a{sid}") + terminal_direct.frame(f"s{since}"))
    return reader, writer


def test_a_viewer_on_this_machine_types_and_reads_through_a_socket(sock_dir):
    events, shown = [], []

    async def emit(ev, body):
        events.append((ev, body))

    async def nobody(*a):
        raise AssertionError("a local viewer needs no handshake through the gateway")

    async def go():
        d = Device("w", "dev", emit, overrides={"claude": "cat"})
        d.direct = Direct(nobody, d.stdin, lambda sid: sid in d.ptys, [],
                          on_event=lambda kind, detail=None: shown.append((kind, detail)))
        sock = sock_dir / "t.sock"
        await d.direct.listen(sock)
        # Only its owner may open it.
        assert stat.S_IMODE(sock.stat().st_mode) == 0o600
        await d.spawn({"id": "s1", "harness": "claude"})
        d.stdin("s1", "before\n")
        await asyncio.sleep(0.5)

        reader, writer = await local_viewer(sock, "s1")
        text, at = "", 0

        async def until(word):
            nonlocal text, at
            while word not in text:
                offset, data = await output_from(lambda: terminal_direct.read_frame(reader))
                assert offset == at
                text, at = text + data, at + units(data)

        await until("before")          # replayed from the start
        writer.write(terminal_direct.frame("ihello\n"))
        await until("hello")
        # The gateway is still sent everything.
        relayed = ""
        for _ in range(40):
            relayed = "".join(b["data"] for e, b in events if e == "terminal:device:output")
            if "hello" in relayed:
                break
            await asyncio.sleep(0.05)
        assert "hello" in relayed

        # The session ends: so does the connection.
        await d.kill_all()
        await asyncio.wait_for(reader.read(), 10)
        await d.direct.close()
        return d, sock

    d, sock = asyncio.run(go())
    assert shown and shown[0][0] == "direct" and shown[0][1]["local"] is True
    assert d.direct.peers == {} and not sock.exists()


def test_a_local_viewer_is_refused_a_session_that_is_not_running(sock_dir):
    async def go():
        async def nobody(*a):
            pass

        direct = Direct(nobody, lambda *a: None, lambda sid: False, [])
        sock = sock_dir / "t.sock"
        await direct.listen(sock)
        reader, writer = await local_viewer(sock, "nope")
        first = await asyncio.wait_for(terminal_direct.read_frame(reader), 10)
        rest = await asyncio.wait_for(reader.read(), 10)
        await direct.close()
        return first, rest, direct

    first, rest, direct = asyncio.run(go())
    assert first == "x" and rest == b"" and direct.peers == {}


def test_a_newer_runners_socket_is_left_alone(sock_dir):
    async def go():
        async def nobody(*a):
            pass

        sock = sock_dir / "t.sock"
        old = Direct(nobody, lambda *a: None, lambda sid: False, [])
        await old.listen(sock)
        new = Direct(nobody, lambda *a: None, lambda sid: False, [])
        await new.listen(sock)      # takes the place over
        await old.close()           # ...and the old one going must not remove it
        there = sock.exists()
        await new.close()
        return there, sock.exists()

    assert asyncio.run(go()) == (True, False)

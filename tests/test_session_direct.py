"""A session's socket, reached over a WebRTC data channel."""
import asyncio
import shutil
import tempfile
from pathlib import Path

import pytest

from workflow.deploy.session_direct import Pipes, socket_for


def test_only_a_plain_id_and_a_known_kind_name_a_socket(tmp_path):
    assert socket_for("abc-1", "terminal", tmp_path) == tmp_path / "abc-1.sock"
    assert socket_for("../x", "terminal", tmp_path) is None
    assert socket_for("abc", "files", tmp_path) is None
    assert socket_for("", "terminal", tmp_path) is None


async def client(pipes: Pipes, sid: str, to_client: asyncio.Queue, kind: str = "terminal"):
    """What a client elsewhere does: ask, answer the offer. (pc, channel, bytes received)"""
    from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription

    await pipes.on_signal({"sessionId": sid, "viewer": "v1", "data": {"type": "want", "kind": kind}})
    offer = await asyncio.wait_for(to_client.get(), 10)
    assert offer["kind"] == kind
    if offer["type"] != "offer":
        return None, None, offer
    pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
    got: asyncio.Queue = asyncio.Queue()
    opened = asyncio.get_running_loop().create_future()

    @pc.on("datachannel")
    def on_channel(ch):
        ch.on("message", got.put_nowait)
        opened.set_result(ch)

    await pc.setRemoteDescription(RTCSessionDescription(offer["sdp"], "offer"))
    await pc.setLocalDescription(await pc.createAnswer())
    await pipes.on_signal({"sessionId": sid, "viewer": "v1",
                           "data": {"type": "answer", "kind": kind, "sdp": pc.localDescription.sdp}})
    ch = await asyncio.wait_for(opened, 15)
    for _ in range(100):
        if ch.readyState == "open":
            break
        await asyncio.sleep(0.05)
    return pc, ch, got


def test_the_channel_is_a_pipe_to_the_sessions_socket():
    pytest.importorskip("aiortc")
    # A socket's path may be no longer than about a hundred bytes.
    folder = Path(tempfile.mkdtemp(prefix="wfp", dir="/tmp"))

    async def go():
        ended = asyncio.Event()

        async def session(reader, writer):
            # Says who it is, then says back what it is told, in capitals.
            writer.write(b"hello\n")
            while not ended.is_set():
                data = await reader.read(65536)
                if not data:
                    break
                writer.write(data.upper())
                await writer.drain()
            writer.close()

        server = await asyncio.start_unix_server(session, str(folder / "s1.sock"))
        to_client: asyncio.Queue = asyncio.Queue()

        async def signal(sid, who, data):
            assert who == "v1"
            to_client.put_nowait(data)

        pipes = Pipes(signal, [], folder)
        try:
            # A session that is not here is said to be gone.
            assert (await client(pipes, "other", to_client))[2] == {"type": "gone", "kind": "terminal"}

            pc, ch, got = await client(pipes, "s1", to_client)
            # More than one message's worth each way, as bytes and as text.
            big = b"x" * 100_000
            ch.send(big)
            ch.send("and text\n")
            want = b"hello\n" + big.upper() + b"AND TEXT\n"
            raw, pieces = b"", 0
            while len(raw) < len(want):
                piece = await asyncio.wait_for(got.get(), 15)
                pieces += 1
                raw += piece if isinstance(piece, bytes) else piece.encode()
            assert raw == want and pieces > 3
            assert len(pipes.pipes) == 1

            # The session ends: so does the channel.
            ended.set()
            ch.send("x")
            for _ in range(200):
                if not pipes.pipes:
                    break
                await asyncio.sleep(0.05)
            assert not pipes.pipes
            await pc.close()
        finally:
            await pipes.close()
            server.close()

    try:
        asyncio.run(go())
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def test_a_watch_channel_and_a_terminal_channel_to_one_session_are_both_kept():
    pytest.importorskip("aiortc")
    import json
    import struct

    folder = Path(tempfile.mkdtemp(prefix="wfp", dir="/tmp"))

    class Echo:
        def answer(self, request):
            return {"ok": True, "asked": request}

    async def go():
        async def session(reader, writer):
            writer.write(b"hello\n")
            await writer.drain()
            await reader.read(1)
            writer.close()

        server = await asyncio.start_unix_server(session, str(folder / "s1.sock"))
        to_client: asyncio.Queue = asyncio.Queue()

        async def signal(sid, who, data):
            to_client.put_nowait(data)

        pipes = Pipes(signal, [], folder, watch=lambda sid: Echo())
        try:
            tpc, tch, tgot = await client(pipes, "s1", to_client)
            assert await asyncio.wait_for(tgot.get(), 15) == b"hello\n"
            # Asking to watch it does not take its terminal away.
            wpc, wch, wgot = await client(pipes, "s1", to_client, "watch")
            assert set(pipes.pipes) == {("s1", "v1", "terminal"), ("s1", "v1", "watch")}
            frame = json.dumps({"op": "sessions"}).encode()
            wch.send(struct.pack(">I", len(frame)) + frame)
            raw = b""
            while len(raw) < 4 or len(raw) < 4 + struct.unpack(">I", raw[:4])[0]:
                raw += await asyncio.wait_for(wgot.get(), 15)
            assert json.loads(raw[4:]) == {"ok": True, "asked": {"op": "sessions"}}
            # Nor does leaving the watch.
            await pipes.on_signal({"sessionId": "s1", "viewer": "v1", "data": {"type": "bye", "kind": "watch"}})
            assert set(pipes.pipes) == {("s1", "v1", "terminal")}
            await wpc.close()
            await tpc.close()
        finally:
            await pipes.close()
            server.close()

    try:
        asyncio.run(go())
    finally:
        shutil.rmtree(folder, ignore_errors=True)

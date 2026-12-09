"""A session's socket, reached over a WebRTC data channel."""
import asyncio
import json
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

from workflow.deploy.session_direct import Pipes, socket_for
from tests.test_acp_host import AGENT


def test_only_a_plain_id_and_a_known_kind_name_a_socket(tmp_path):
    assert socket_for("abc-1", "acp", tmp_path) == tmp_path / "abc-1.acp.sock"
    assert socket_for("abc-1", "terminal", tmp_path) == tmp_path / "abc-1.sock"
    assert socket_for("../x", "acp", tmp_path) is None
    assert socket_for("abc", "files", tmp_path) is None
    assert socket_for("", "acp", tmp_path) is None


async def client(pipes: Pipes, sid: str, kind: str, to_client: asyncio.Queue):
    """What a client elsewhere does: ask, answer the offer. (pc, channel, bytes received)"""
    from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription

    await pipes.on_signal({"sessionId": sid, "viewer": "v1", "data": {"type": "want", "kind": kind}})
    offer = await asyncio.wait_for(to_client.get(), 10)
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
                           "data": {"type": "answer", "sdp": pc.localDescription.sdp}})
    ch = await asyncio.wait_for(opened, 15)
    for _ in range(100):
        if ch.readyState == "open":
            break
        await asyncio.sleep(0.05)
    return pc, ch, got


def test_a_conversation_is_had_over_the_channel():
    pytest.importorskip("aiortc")
    folder = Path(tempfile.mkdtemp(prefix="wfp", dir="/tmp"))

    async def go():
        (folder / "agent.py").write_text(AGENT)
        host = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "workflow.acp_host", "--no-report", "--cwd", str(folder),
            "--socket", str(folder / "s1.acp.sock"), "--", sys.executable, str(folder / "agent.py"),
            stdout=asyncio.subprocess.PIPE)
        await host.stdout.readline()
        for _ in range(200):
            if (folder / "s1.acp.sock").exists():
                break
            await asyncio.sleep(0.02)
        to_client: asyncio.Queue = asyncio.Queue()

        async def signal(sid, who, data):
            assert who == "v1"
            to_client.put_nowait(data)

        pipes = Pipes(signal, [], folder)
        try:
            # A session that is not here is said to be gone.
            assert (await client(pipes, "other", "acp", to_client))[2] == {"type": "gone"}

            pc, ch, got = await client(pipes, "s1", "acp", to_client)
            # More than one message's worth, so the answer comes back in pieces.
            big = "x" * 100_000
            for i, (method, params) in enumerate([
                    ("initialize", {}), ("session/load", {}),
                    ("session/prompt", {"prompt": [{"type": "text", "text": big}]})], 1):
                ch.send(json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}) + "\n")
            raw, messages, pieces = b"", [], 0
            while not any(m.get("id") == 3 for m in messages):
                piece = await asyncio.wait_for(got.get(), 15)
                pieces += 1
                raw += piece if isinstance(piece, bytes) else piece.encode()
                *whole, raw = raw.split(b"\n")
                messages += [json.loads(line) for line in whole]
            assert pieces > 3
            said = [m["params"]["update"]["content"]["text"] for m in messages
                    if m.get("method") == "session/update" and "content" in m["params"]["update"]]
            assert said == ["you said " + big]
            assert len(pipes.pipes) == 1

            # The session ends: so does the channel.
            host.terminate()
            await host.wait()
            for _ in range(200):
                if not pipes.pipes:
                    break
                await asyncio.sleep(0.05)
            assert not pipes.pipes
            await pc.close()
        finally:
            await pipes.close()
            if host.returncode is None:
                host.kill()

    try:
        asyncio.run(go())
    finally:
        shutil.rmtree(folder, ignore_errors=True)

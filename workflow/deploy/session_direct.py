"""A session on this machine, reached from another one over a WebRTC data channel.

A session someone started here (`wf ai`, in a terminal or `--headless`)
serves itself at a Unix socket in ~/.wf/ai-sessions: its terminal at
<id>.sock (workflow/ai_attach.py), or its conversation, as the Agent Client
Protocol, at <id>.acp.sock (workflow/acp_host.py). A client on this machine
connects to the socket. One elsewhere (an editor on another computer, a
phone) cannot, so `wf terminal serve`, which is already connected to
NotesGraph for this device, makes it a data channel that is a pipe to that
socket: the bytes a client would write to the socket it sends on the
channel, and what the socket says comes back on it. Both protocols are
unchanged, and the session does not know which kind of client it has.

The handshake is relayed by NotesGraph's gateway as `ai:signal`, and is the
terminal channel's (workflow/deploy/terminal_direct.py) with one more field:

    client -> device   {type: "want", kind: "acp" | "terminal"}
    device -> client   {type: "offer", sdp, iceServers}
                       {type: "gone"}        no such session here
    client -> device   {type: "answer", sdp}
    client -> device   {type: "bye"}         (optional)

The channel is ordered and reliable, and is a stream: a message is a piece
of the bytes, cut wherever (at most CHUNK), not a unit of either protocol.
"""
import asyncio
import re
from pathlib import Path
from typing import Callable, Optional

from workflow.ai_attach import SOCKET_DIR
from workflow.deploy.terminal_direct import (CONNECT_SECONDS, MAX_BUFFERED, _ice_servers,
                                             available)

# What a session's socket is called, by what is asked for.
KINDS = {"acp": ".acp.sock", "terminal": ".sock"}
# A data channel message any browser takes is at most 64 KB; smaller pieces
# also let keystrokes in between a long replay's.
CHUNK = 16 * 1024
# Above this much unsent the socket is not read: the session's own queue
# for this client fills instead, and it lets the client go if it never reads.
HIGH_WATER = 1024 * 1024
MAX_PIPES = 32
_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


def socket_for(session_id: str, kind: str, folder: Path = SOCKET_DIR) -> Optional[Path]:
    """Where the session serves `kind`; None when the id or kind could not name one."""
    if kind not in KINDS or not _ID.match(session_id or ""):
        return None
    return folder / f"{session_id}{KINDS[kind]}"


class Pipes:
    """Data channels to the sockets of this machine's sessions."""

    def __init__(self, signal: Callable, ice_servers=None, folder: Path = SOCKET_DIR,
                 on_event: Optional[Callable] = None):
        # async (session id, viewer, data) -> None: this side of a handshake.
        self._signal = signal
        self._configured = ice_servers
        self._folder = folder
        self._on_event = on_event or (lambda kind, detail=None: None)
        # (session id, viewer) -> (peer connection, tasks)
        self.pipes: dict = {}

    async def on_signal(self, body: dict) -> None:
        sid, viewer = str(body.get("sessionId") or ""), str(body.get("viewer") or "")
        data = body.get("data")
        if not sid or not viewer or not isinstance(data, dict):
            return
        kind = data.get("type")
        if kind == "want":
            await self._offer(sid, viewer, str(data.get("kind") or "acp"))
        elif kind == "answer":
            await self._answer(sid, viewer, data.get("sdp"))
        elif kind == "bye":
            await self._drop(sid, viewer)

    async def _offer(self, sid: str, viewer: str, kind: str) -> None:
        path = socket_for(sid, kind, self._folder)
        if not available() or path is None or not path.exists() or len(self.pipes) >= MAX_PIPES:
            if path is None or not path.exists():
                await self._signal(sid, viewer, {"type": "gone"})
            return
        from aiortc import RTCConfiguration, RTCPeerConnection

        await self._drop(sid, viewer)  # a client asking again starts over
        ours, theirs = _ice_servers(self._configured)
        pc = RTCPeerConnection(RTCConfiguration(iceServers=ours))
        channel = pc.createDataChannel(kind)
        entry = {"pc": pc, "tasks": [], "open": False}
        self.pipes[(sid, viewer)] = entry
        mine = lambda: self.pipes.get((sid, viewer)) is entry
        # What the client says before the socket is open waits here.
        said: asyncio.Queue = asyncio.Queue()

        @channel.on("message")
        def on_message(message):
            said.put_nowait(message.encode() if isinstance(message, str) else bytes(message))

        async def pipe():
            try:
                reader, writer = await asyncio.open_unix_connection(str(path))
            except OSError:
                return await self._drop(sid, viewer)
            entry["open"] = True
            self._on_event("pipe", {"id": sid, "viewer": viewer, "kind": kind})

            async def up():
                while True:
                    writer.write(await said.get())
                    await writer.drain()

            async def down():
                while True:
                    data = await reader.read(CHUNK)
                    if not data:
                        return
                    while channel.bufferedAmount > HIGH_WATER:
                        if channel.bufferedAmount > MAX_BUFFERED or channel.readyState != "open":
                            return
                        await asyncio.sleep(0.01)
                    channel.send(data)

            going_up = asyncio.create_task(up())
            try:
                await down()
            except Exception:
                pass
            finally:
                going_up.cancel()
                writer.close()
                # The session ended, or the client stopped reading: the channel goes too.
                if mine():
                    await self._drop(sid, viewer)

        @channel.on("open")
        def on_open():
            if mine():
                entry["tasks"].append(asyncio.create_task(pipe()))

        @pc.on("connectionstatechange")
        def on_state():
            if pc.connectionState in ("failed", "closed") and mine():
                task = asyncio.ensure_future(self._drop(sid, viewer))
                task.add_done_callback(lambda f: f.cancelled() or f.exception())

        async def give_up():
            await asyncio.sleep(CONNECT_SECONDS)
            if not entry["open"] and mine():
                await self._drop(sid, viewer)

        entry["tasks"].append(asyncio.create_task(give_up()))
        try:
            # aiortc gathers every candidate before this returns: the offer is complete.
            await pc.setLocalDescription(await pc.createOffer())
            if mine():
                await self._signal(sid, viewer, {"type": "offer", "sdp": pc.localDescription.sdp,
                                                 "iceServers": theirs})
        except Exception:
            if mine():
                await self._drop(sid, viewer)

    async def _answer(self, sid: str, viewer: str, sdp) -> None:
        from aiortc import RTCSessionDescription

        entry = self.pipes.get((sid, viewer))
        if not entry or not isinstance(sdp, str):
            return
        try:
            await entry["pc"].setRemoteDescription(RTCSessionDescription(sdp, "answer"))
        except Exception:
            if self.pipes.get((sid, viewer)) is entry:
                await self._drop(sid, viewer)

    async def _drop(self, sid: str, viewer: str) -> None:
        entry = self.pipes.pop((sid, viewer), None)
        if not entry:
            return
        for task in entry["tasks"]:
            if task is not asyncio.current_task():
                task.cancel()
        try:
            await entry["pc"].close()
        except Exception:
            pass

    async def close(self) -> None:
        for sid, viewer in list(self.pipes):
            await self._drop(sid, viewer)

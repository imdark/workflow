"""A session on this machine, reached from another one over a WebRTC data channel.

A session someone started here in a terminal of their own (`wf ai`) shares
that terminal at a Unix socket, ~/.wf/ai-sessions/<id>.sock
(workflow/ai_attach.py). A client on this machine connects to the socket.
One elsewhere (an editor on another computer, a phone) cannot, so
`wf terminal serve`, which is already connected to NotesGraph for this
device, makes it a data channel that is a pipe to that socket: the bytes a
client would write to the socket it sends on the channel, and what the
socket says comes back on it. The socket's protocol is unchanged, and the
session does not know which kind of client it has.

The handshake is relayed by NotesGraph's gateway as `ai:signal`, and is the
terminal channel's (workflow/deploy/terminal_direct.py) with one more field:

    client -> device   {type: "want", kind: "terminal"}
    device -> client   {type: "offer", kind, sdp, iceServers}
                       {type: "gone", kind}  no such session here
    client -> device   {type: "answer", kind, sdp}
    client -> device   {type: "bye", kind}   (optional)

A client may have a channel of each kind to a session at once; `kind` says
which one a message is about, and is "terminal" when it is left out.

The channel is ordered and reliable, and is a stream: a message is a piece
of the bytes, cut wherever (at most CHUNK), not a unit of the protocol.

A `watch` channel is not a pipe to a socket: it is answered here, about
what the session's agent did (workflow.agent_watch), and only about that
session. Each request and each reply is a frame: its length in bytes as
four bytes, big-endian, then a JSON object in UTF-8. The same `Pipes` serve
watch channels for the sessions `wf terminal serve` runs itself, with
`here` saying which those are and `signal` answering as `terminal:`.
"""
import asyncio
import json
import re
import struct
from pathlib import Path
from typing import Callable, Optional

from workflow.ai_attach import SOCKET_DIR
from workflow.deploy.terminal_direct import (CONNECT_SECONDS, MAX_BUFFERED, _ice_servers,
                                             available, gather_briefly)

# What a session's socket is called, by what is asked for.
KINDS = {"terminal": ".sock"}
# A channel answered here, not piped to a socket.
WATCH = "watch"
# The largest request taken on a watch channel.
MAX_REQUEST = 64 * 1024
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


def _socket_here(session_id: str, folder: Path) -> bool:
    path = socket_for(session_id, "terminal", folder)
    return path is not None and path.exists()


def _watch_of(session_id: str):
    from workflow.agent_watch import Watch
    return Watch(scope=session_id)


class Pipes:
    """Data channels to the sockets of this machine's sessions."""

    def __init__(self, signal: Callable, ice_servers=None, folder: Path = SOCKET_DIR,
                 on_event: Optional[Callable] = None, here: Optional[Callable] = None,
                 watch: Optional[Callable] = None):
        # async (session id, viewer, data) -> None: this side of a handshake.
        self._signal = signal
        self._configured = ice_servers
        self._folder = folder
        self._on_event = on_event or (lambda kind, detail=None: None)
        # Whether a session runs on this machine, for a watch channel to it:
        # by default, whether its socket is here.
        self._here = here or (lambda sid: _socket_here(sid, folder))
        # session id -> what answers a watch channel's requests about it.
        self._watch = watch or _watch_of
        # (session id, viewer, kind) -> (peer connection, tasks)
        self.pipes: dict = {}

    async def on_signal(self, body: dict) -> None:
        sid, viewer = str(body.get("sessionId") or ""), str(body.get("viewer") or "")
        data = body.get("data")
        if not sid or not viewer or not isinstance(data, dict):
            return
        what, kind = data.get("type"), str(data.get("kind") or "terminal")
        if what == "want":
            await self._offer(sid, viewer, kind)
        elif what == "answer":
            await self._answer(sid, viewer, kind, data.get("sdp"))
        elif what == "bye":
            await self._drop(sid, viewer, kind)

    def has(self, sid: str, viewer: str, kind: str) -> bool:
        """Whether a channel of `kind` to `sid` is being made or is open for `viewer`."""
        return (sid, viewer, kind) in self.pipes

    async def _offer(self, sid: str, viewer: str, kind: str) -> None:
        if kind == WATCH:
            path, here = None, _ID.match(sid or "") is not None and self._here(sid)
        else:
            path = socket_for(sid, kind, self._folder)
            here = path is not None and path.exists()
        if not available() or not here or len(self.pipes) >= MAX_PIPES:
            if not here:
                await self._signal(sid, viewer, {"type": "gone", "kind": kind})
            return
        from aiortc import RTCConfiguration, RTCPeerConnection

        await self._drop(sid, viewer, kind)  # a client asking again starts over
        ours, theirs = _ice_servers(self._configured)
        gather_briefly()
        pc = RTCPeerConnection(RTCConfiguration(iceServers=ours))
        channel = pc.createDataChannel(kind)
        entry = {"pc": pc, "tasks": [], "open": False}
        self.pipes[(sid, viewer, kind)] = entry
        mine = lambda: self.pipes.get((sid, viewer, kind)) is entry
        # What the client says before the socket is open waits here.
        said: asyncio.Queue = asyncio.Queue()

        @channel.on("message")
        def on_message(message):
            said.put_nowait(message.encode() if isinstance(message, str) else bytes(message))

        async def answer():
            """Take the requests of a watch channel and answer each in turn."""
            entry["open"] = True
            self._on_event("pipe", {"id": sid, "viewer": viewer, "kind": kind})
            watch = self._watch(sid)
            got = b""
            try:
                while True:
                    got += await said.get()
                    while len(got) >= 4:
                        (size,) = struct.unpack(">I", got[:4])
                        if size > MAX_REQUEST:
                            return
                        if len(got) < 4 + size:
                            break
                        frame, got = got[4:4 + size], got[4 + size:]
                        try:
                            request = json.loads(frame)
                        except ValueError:
                            request = None
                        reply = await asyncio.to_thread(watch.answer, request)
                        data = json.dumps(reply).encode()
                        data = struct.pack(">I", len(data)) + data
                        for at in range(0, len(data), CHUNK):
                            while channel.bufferedAmount > HIGH_WATER:
                                if channel.bufferedAmount > MAX_BUFFERED or channel.readyState != "open":
                                    return
                                await asyncio.sleep(0.01)
                            channel.send(data[at:at + CHUNK])
            except Exception:
                pass
            finally:
                if mine():
                    await self._drop(sid, viewer, kind)

        async def pipe():
            try:
                reader, writer = await asyncio.open_unix_connection(str(path))
            except OSError:
                return await self._drop(sid, viewer, kind)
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
                    await self._drop(sid, viewer, kind)

        @channel.on("open")
        def on_open():
            if mine():
                entry["tasks"].append(asyncio.create_task(answer() if kind == WATCH else pipe()))

        @pc.on("connectionstatechange")
        def on_state():
            if pc.connectionState in ("failed", "closed") and mine():
                task = asyncio.ensure_future(self._drop(sid, viewer, kind))
                task.add_done_callback(lambda f: f.cancelled() or f.exception())

        async def give_up():
            await asyncio.sleep(CONNECT_SECONDS)
            if not entry["open"] and mine():
                await self._drop(sid, viewer, kind)

        entry["tasks"].append(asyncio.create_task(give_up()))
        try:
            # aiortc gathers every candidate before this returns: the offer is complete.
            await pc.setLocalDescription(await pc.createOffer())
            if mine():
                await self._signal(sid, viewer, {"type": "offer", "kind": kind, "sdp": pc.localDescription.sdp,
                                                 "iceServers": theirs})
        except Exception:
            if mine():
                await self._drop(sid, viewer, kind)

    async def _answer(self, sid: str, viewer: str, kind: str, sdp) -> None:
        from aiortc import RTCSessionDescription

        entry = self.pipes.get((sid, viewer, kind))
        if not entry or not isinstance(sdp, str):
            return
        try:
            await entry["pc"].setRemoteDescription(RTCSessionDescription(sdp, "answer"))
        except Exception:
            if self.pipes.get((sid, viewer, kind)) is entry:
                await self._drop(sid, viewer, kind)

    async def _drop(self, sid: str, viewer: str, kind: str) -> None:
        entry = self.pipes.pop((sid, viewer, kind), None)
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
        for sid, viewer, kind in list(self.pipes):
            await self._drop(sid, viewer, kind)

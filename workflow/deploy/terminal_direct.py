"""A direct line between a viewer and this device for a terminal session.

Through NotesGraph's gateway every keystroke and its echo cross the internet
twice, to the server and back out. A viewer can instead reach this machine
directly, by the shortest path there is:

- on this machine, a Unix socket (LOCAL_SOCKET), owner-only: no network;
- from a browser, a WebRTC data channel, peer to peer across a network or
  between networks.

The gateway stays as it was -- it still gets all output (for viewers without
a direct line, and for the replay on attach), carries the WebRTC handshake,
and is what a viewer falls back to when no direct path can be made.

WebRTC handshake, relayed by the gateway as `terminal:signal`:

    viewer -> device   {type: "want"}
    device -> viewer   {type: "offer", sdp, iceServers}
    viewer -> device   {type: "answer", sdp}
    viewer -> device   {type: "bye"}          (optional)

On either line, text messages, the first character saying which:

    viewer -> device   "s<since>"   I have output up to <since>: send the rest
                       "i<data>"    keystrokes
    device -> viewer   "o<offset>\\n<data>"   output that starts at <offset>
                       "r"          caught up to <since>: keystrokes are
                                    taken from now on

The Unix socket is a stream, so there each message is a frame: its length in
bytes as four bytes, big-endian, then the message in UTF-8. A viewer's first
frame names the session, "a<session id>"; a session that isn't running here
is answered "x" and the connection closed, as it is when the session ends.

Offsets are the session's, as the gateway counts them: UTF-16 code units,
what a browser's `string.length` gives. Both paths carry the same offsets, so
a viewer applies whichever copy of a piece of output arrives first.

WebRTC needs aiortc (`pip install aiortc`). Without it `available()` is
False and browsers use the gateway only; the Unix socket needs nothing.
"""

import asyncio
import os
import struct
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

# Where viewers on this machine connect. Not under ~/.wf/terminal: that
# folder's entries are named by session ids.
LOCAL_SOCKET = Path.home() / ".wf" / "terminal.sock"
# The largest frame taken from a local viewer.
MAX_FRAME = 1024 * 1024

# Where both ends ask what address the internet sees them at, to find a path
# between two networks, unless the device's config names its own servers
# (terminal.ice_servers; an empty list for none: same machine or network
# only). A STUN server sees each end's address, never the session.
DEFAULT_ICE_SERVERS = ("stun:stun.l.google.com:19302",)
# Recent output kept per session, to bring a new channel up to where its
# viewer already is. In UTF-16 units, like offsets.
RING_LIMIT = 256 * 1024
# A viewer that isn't reading is dropped, back to the gateway, rather than
# have its output pile up here.
MAX_BUFFERED = 4 * 1024 * 1024
MAX_PEERS_PER_SESSION = 8
# How long a handshake may take before it is given up.
CONNECT_SECONDS = 30.0
# How long an interface may take to learn what address the internet sees it
# at. One that reaches nothing (a VPN's) never learns, and aioice waits five
# seconds for it before any offer is made.
GATHER_SECONDS = 2.0
# Once one address the internet sees this machine at is in, how long the
# others still have. Tailscale's interface, for one, never learns its own,
# and without this every offer was held the whole GATHER_SECONDS for it.
SETTLE_SECONDS = 0.3
# Keystrokes and pastes; a channel message is at most 64 KB.
MAX_INPUT = 48 * 1024


def available() -> bool:
    try:
        import aiortc  # noqa: F401
    except Exception:  # not installed, or its native parts don't load here
        return False
    return True


async def _settle(tasks, timeout: float):
    """asyncio.wait(tasks, timeout=timeout), but over SETTLE_SECONDS after the
    first task to succeed: (done, pending), as it gives them."""
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    done, pending = set(), set(tasks)
    while pending and loop.time() < end:
        new, pending = await asyncio.wait(pending, timeout=end - loop.time(),
                                          return_when=asyncio.FIRST_COMPLETED)
        done |= new
        if any(not t.cancelled() and t.exception() is None for t in new):
            left = min(SETTLE_SECONDS, end - loop.time())
            if pending and left > 0:
                more, pending = await asyncio.wait(pending, timeout=left)
                done |= more
            break
    return done, pending


class _Gathering:
    """asyncio, as aioice.ice sees it: the one wait it gives a timeout, the
    wait for what the STUN and TURN servers say, is over once one has."""

    def __getattr__(self, name):
        return getattr(asyncio, name)

    @staticmethod
    def wait(tasks, *, timeout=None, **rest):
        if timeout is None or rest:
            return asyncio.wait(tasks, timeout=timeout, **rest)
        return _settle(tasks, timeout)


def gather_briefly() -> None:
    """Have aioice wait GATHER_SECONDS, not its own five, for the addresses,
    and only SETTLE_SECONDS more once the first the internet sees is in.

    An interface that never answers (a VPN's, Tailscale's) would otherwise
    hold the offer until the wait ran out.
    """
    from aioice import ice

    waits = ice.Connection.get_component_candidates
    if getattr(waits, "brief", False):
        return

    async def gather(self, component, addresses, timeout=GATHER_SECONDS):
        return await waits(self, component, addresses, timeout)

    gather.brief = True
    ice.Connection.get_component_candidates = gather
    ice.asyncio = _Gathering()


def units(text: str) -> int:
    """Length as a browser counts it: UTF-16 code units."""
    return len(text) if text.isascii() else len(text.encode("utf-16-le")) // 2


def _ice_servers(configured) -> tuple:
    """(what aiortc takes, what a browser's RTCPeerConnection takes)."""
    from aiortc import RTCIceServer

    ours, theirs = [], []
    for entry in (DEFAULT_ICE_SERVERS if configured is None else configured):
        if isinstance(entry, str):
            entry = {"urls": entry}
        if not isinstance(entry, dict) or not entry.get("urls"):
            continue
        ours.append(RTCIceServer(urls=entry["urls"], username=entry.get("username"),
                                 credential=entry.get("credential")))
        theirs.append({k: entry[k] for k in ("urls", "username", "credential") if entry.get(k)})
    return ours, theirs


@dataclass
class Peer:
    """One viewer's line to a session, whatever it is made of."""
    # (message) -> None; raises when the viewer can't be sent to: gone, or
    # not reading.
    send: Callable[[str], None]
    close: Callable[[], None]
    # Set once the viewer has said where it is and been caught up; live
    # output goes to it from then on.
    live: bool = False
    timeout: Optional[asyncio.Task] = None


def frame(message: str) -> bytes:
    data = message.encode("utf-8")
    return struct.pack(">I", len(data)) + data


async def read_frame(reader: asyncio.StreamReader) -> Optional[str]:
    """The next message from a local viewer; None when it is done, or sent
    something that isn't one."""
    try:
        size, = struct.unpack(">I", await reader.readexactly(4))
        if size > MAX_FRAME:
            return None
        return (await reader.readexactly(size)).decode("utf-8")
    except (asyncio.IncompleteReadError, ConnectionError, UnicodeDecodeError):
        return None


@dataclass
class Ring:
    """A session's recent output as (offset, text) pieces, oldest first."""
    pieces: deque = field(default_factory=deque)
    size: int = 0

    def add(self, offset: int, text: str) -> None:
        n = units(text)
        self.pieces.append((offset, text, n))
        self.size += n
        while self.size > RING_LIMIT and len(self.pieces) > 1:
            self.size -= self.pieces.popleft()[2]

    def since(self, offset: int):
        """Pieces holding anything at or after `offset`. A piece may start
        before it: the viewer skips what it already has."""
        return [(o, t) for o, t, n in self.pieces if o + n > offset]


class Direct:
    """The device's direct lines to viewers, by session and viewer."""

    def __init__(self, signal: Callable, stdin: Callable[[str, str], None],
                 has_session: Callable[[str], bool], ice_servers=None,
                 on_event: Callable = lambda *a: None):
        # signal: async (session_id, viewer, data) -> None, through the gateway
        self._signal = signal
        self._stdin = stdin
        self._has_session = has_session
        self._configured = ice_servers
        self._on_event = on_event
        self.peers: dict = {}   # (session_id, viewer) -> Peer
        self.rings: dict = {}   # session_id -> Ring
        self._pcs: dict = {}    # (session_id, viewer) -> RTCPeerConnection
        self._local: Optional[asyncio.AbstractServer] = None
        self._local_path: Optional[Path] = None
        self._local_inode = None
        self._local_viewers = 0

    # --- output ---------------------------------------------------------------

    def output(self, session_id: str, offset: int, text: str) -> None:
        """Keep it for replay and send it to the session's live channels."""
        self.rings.setdefault(session_id, Ring()).add(offset, text)
        for (sid, viewer), peer in list(self.peers.items()):
            if sid == session_id and peer.live:
                self._write(sid, viewer, peer, offset, text)

    def _write(self, sid: str, viewer: str, peer: Peer, offset: int, text: str) -> None:
        try:
            peer.send(f"o{offset}\n{text}")
        except Exception:
            self._drop(sid, viewer)

    def _room(self, sid: str) -> bool:
        return sum(1 for s, _ in self.peers if s == sid) < MAX_PEERS_PER_SESSION

    # --- viewers on this machine ---------------------------------------------

    async def listen(self, path: Path = LOCAL_SOCKET) -> None:
        """Take viewers on this machine at a Unix socket only its owner can
        open. A socket left by a runner that is gone is replaced."""
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        mask = os.umask(0o177)  # owner-only from the moment it exists
        try:
            self._local = await asyncio.start_unix_server(self._viewer, str(path))
        finally:
            os.umask(mask)
        self._local_path, self._local_inode = path, path.stat().st_ino

    async def _viewer(self, reader: asyncio.StreamReader,
                      writer: asyncio.StreamWriter) -> None:
        sid = viewer = None
        try:
            hello = await read_frame(reader)
            if not hello or hello[0] != "a":
                return
            sid = hello[1:]
            if not self._has_session(sid) or not self._room(sid):
                writer.write(frame("x"))
                await writer.drain()
                return
            self._local_viewers += 1
            viewer = f"local:{self._local_viewers}"

            def send(message: str) -> None:
                if writer.is_closing() \
                        or writer.transport.get_write_buffer_size() > MAX_BUFFERED:
                    raise ConnectionError("not reading")
                writer.write(frame(message))

            peer = Peer(send=send, close=writer.close)
            self.peers[(sid, viewer)] = peer
            while self.peers.get((sid, viewer)) is peer:
                message = await read_frame(reader)
                if message is None:
                    break
                self._message(sid, viewer, peer, message)
        finally:
            if viewer:
                self._drop(sid, viewer)
            writer.close()

    # --- handshake ------------------------------------------------------------

    async def on_signal(self, body: dict) -> None:
        sid, viewer = str(body.get("sessionId") or ""), str(body.get("viewer") or "")
        data = body.get("data")
        if not sid or not viewer or not isinstance(data, dict):
            return
        kind = data.get("type")
        if kind == "want":
            await self._offer(sid, viewer)
        elif kind == "answer":
            await self._answer(sid, viewer, data.get("sdp"))
        elif kind == "bye":
            self._drop(sid, viewer)

    async def _offer(self, sid: str, viewer: str) -> None:
        if not available():
            return
        from aiortc import RTCConfiguration, RTCPeerConnection

        if not self._has_session(sid):
            return
        self._drop(sid, viewer)  # a viewer asking again starts over
        if not self._room(sid):
            return
        ours, theirs = _ice_servers(self._configured)
        gather_briefly()
        pc = RTCPeerConnection(RTCConfiguration(iceServers=ours))
        channel = pc.createDataChannel("terminal")

        def send(message: str) -> None:
            if channel.readyState != "open" or channel.bufferedAmount > MAX_BUFFERED:
                raise ConnectionError("not reading")
            channel.send(message)

        def close() -> None:
            closing = asyncio.ensure_future(pc.close())
            closing.add_done_callback(lambda f: f.cancelled() or f.exception())

        peer = Peer(send=send, close=close)
        self.peers[(sid, viewer)] = peer
        self._pcs[(sid, viewer)] = pc

        @channel.on("message")
        def on_message(message):
            if self.peers.get((sid, viewer)) is peer:
                self._message(sid, viewer, peer, message)

        @pc.on("connectionstatechange")
        def on_state():
            if pc.connectionState in ("failed", "closed") \
                    and self.peers.get((sid, viewer)) is peer:
                self._drop(sid, viewer)

        peer.timeout = asyncio.create_task(self._give_up(sid, viewer, peer))
        try:
            # aiortc gathers every candidate before this returns, so the offer
            # is complete: no candidates trickle after it.
            await pc.setLocalDescription(await pc.createOffer())
            if self.peers.get((sid, viewer)) is not peer:
                return
            await self._signal(sid, viewer, {"type": "offer", "sdp": pc.localDescription.sdp,
                                             "iceServers": theirs})
        except Exception:
            if self.peers.get((sid, viewer)) is peer:
                self._drop(sid, viewer)

    async def _answer(self, sid: str, viewer: str, sdp) -> None:
        from aiortc import RTCSessionDescription

        peer, pc = self.peers.get((sid, viewer)), self._pcs.get((sid, viewer))
        if not peer or not pc or not isinstance(sdp, str):
            return
        try:
            await pc.setRemoteDescription(RTCSessionDescription(sdp, "answer"))
        except Exception:
            if self.peers.get((sid, viewer)) is peer:
                self._drop(sid, viewer)

    async def _give_up(self, sid: str, viewer: str, peer: Peer) -> None:
        await asyncio.sleep(CONNECT_SECONDS)
        if not peer.live and self.peers.get((sid, viewer)) is peer:
            peer.timeout = None
            self._drop(sid, viewer)

    def _message(self, sid: str, viewer: str, peer: Peer, message) -> None:
        if not isinstance(message, str) or not message:
            return
        kind, rest = message[0], message[1:]
        if kind == "s":
            try:
                since = max(0, int(rest))
            except ValueError:
                return
            # Caught up and made live in one step, with nothing awaited in
            # between, so no output can fall between the replay and the
            # live stream.
            ring = self.rings.get(sid)
            for offset, text in (ring.since(since) if ring else []):
                self._write(sid, viewer, peer, offset, text)
            if self.peers.get((sid, viewer)) is not peer:
                return
            # Caught up: its keystrokes are taken from here on.
            try:
                peer.send("r")
            except Exception:
                return self._drop(sid, viewer)
            if not peer.live:
                peer.live = True
                self._on_event("direct", {"id": sid, "viewer": viewer,
                                          "local": viewer.startswith("local:")})
        elif kind == "i" and peer.live and len(rest) <= MAX_INPUT:
            self._stdin(sid, rest)

    # --- endings ----------------------------------------------------------------

    def _drop(self, sid: str, viewer: str) -> None:
        peer = self.peers.pop((sid, viewer), None)
        self._pcs.pop((sid, viewer), None)
        if not peer:
            return
        if peer.timeout and peer.timeout is not asyncio.current_task():
            peer.timeout.cancel()
        try:
            peer.close()
        except Exception:
            pass

    def end(self, session_id: str) -> None:
        """The session is over: its channels and kept output go."""
        for sid, viewer in [k for k in self.peers if k[0] == session_id]:
            self._drop(sid, viewer)
        self.rings.pop(session_id, None)

    async def close(self) -> None:
        if self._local:
            self._local.close()
            # Ours to remove only while it is still the one we made: a runner
            # started since may have put its own there.
            try:
                if self._local_path.stat().st_ino == self._local_inode:
                    self._local_path.unlink()
            except OSError:
                pass
            self._local = None
        pcs = list(self._pcs.values())
        for sid, viewer in list(self.peers):
            self._drop(sid, viewer)
        self.rings.clear()
        await asyncio.gather(*(pc.close() for pc in pcs), return_exceptions=True)

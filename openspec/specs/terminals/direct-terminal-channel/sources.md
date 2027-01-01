# direct-terminal-channel: sources

## Code

- `workflow/deploy/terminal_direct.py`: direct lines to a terminal session: the Unix socket and its frames (`Direct.listen`, `frame`, `read_frame`), the WebRTC handshake (`Direct.on_signal`), the messages on a line, kept output (`Ring`), offsets (`units`), the STUN and TURN servers (`_ice_servers`, `DEFAULT_ICE_SERVERS`), gathering (`gather_briefly`), and the limits (`MAX_FRAME`, `RING_LIMIT`, `MAX_BUFFERED`, `MAX_PEERS_PER_SESSION`, `CONNECT_SECONDS`, `GATHER_SECONDS`, `SETTLE_SECONDS`, `MAX_INPUT`).
- `workflow/deploy/session_direct.py`: data channels to `wf ai` sessions' sockets and watch channels (`Pipes`, `socket_for`), and their limits (`CHUNK`, `HIGH_WATER`, `MAX_PIPES`, `MAX_REQUEST`).
- `workflow/deploy/terminal_serve.py`: where direct lines are set up, fed with output and wired to the `terminal:signal`, `ai:signal`, `terminal:device:signal` and `ai:device:signal` events (`serve`, `Device._output`).
- `workflow/cli_terminal.py`: reads `terminal.direct` and `terminal.ice_servers`, and prints the aiortc notice and the line for each direct viewer.
- `workflow/deploy/agent_terminal.py`: the same settings when the agent runner serves the terminals (`for_runner`).
- `workflow/ai_attach.py`: the folder of the `wf ai` sessions' sockets (`SOCKET_DIR`).
- `workflow/agent_watch.py`: what answers a watch channel's requests (`Watch`).

## Tests

- `tests/test_terminal_direct.py`: offsets, kept output, a WebRTC viewer, a caught-up viewer, a session that is not running, gathering, the STUN and TURN servers, a local viewer, a newer process's socket.
- `tests/test_session_direct.py`: which ids and kinds name a socket, the pipe to a session's socket, a watch channel beside a terminal channel.

## Related specs

- `terminals/remote-terminal`: the sessions themselves, the output sent to the gateway, and which process serves a machine's terminals.
- `notes-graph: runners/remote-terminal`: the gateway that relays `terminal:signal` and `ai:signal`, and who may ask for a line.
- `sessions/ai-session-sharing`: a `wf ai` session's own socket, which speaks the socket protocol here with one more message, and the watch requests and their answers.
- `sessions/side-session`: an editor that opens sessions through these lines.
- `setup/install-and-config`: `~/.wf/config.yaml` and the `terminal.*` keys.
- `gale: terminals/remote-sessions`: the editor's side of the socket, the data channels and the pipes.
- `gale: terminals/agent-watch-board`: the editor's use of the watch channel.
- `gale: terminals/terminal-peek`: the editor's `peek` and `pasted` requests on the watch channel.
- `gale: terminals/terminal-panel`: the keys and pasted text the editor sends as `i<data>`.
- `memory/conversation-capture`: what answers the `peek` and `pasted` requests.

## Requirements with no test

- Direct lines are on unless the device turns them off: the `terminal.direct` switch itself.
- Viewers on the machine connect to an owner-only Unix socket: that it listens only once the gateway is first reached.
- Messages on the socket are length-prefixed frames: the 1 MiB limit, a frame that is not UTF-8.
- A local viewer names its session first: a first frame that is not `a...`, and a session with 8 viewers.
- A viewer says how much output it has and is caught up: a `since` that is not a number or is negative.
- Keystrokes are taken only from a caught-up viewer: an `i` before `r`, and the 48 × 1024 character limit.
- A session has at most 8 direct viewers, and a slow one is dropped.
- A browser gets a data channel through a relayed handshake: `bye`, and a viewer that asks again.
- Nobody gets a channel to a session that is not running: a session with 8 viewers, and a malformed signal.
- Without aiortc there are no WebRTC channels.
- A handshake that does not finish is given up.
- A session that is not here is said to be gone: a malformed signal, and `gone` without `aiortc`.
- A pipe carries the socket's bytes unchanged: what the client sends before the socket is connected.
- A pipe keeps pace with its client and ends with the session: the 1 MiB and 4 MiB marks, a socket that cannot be opened, and the 30 second limit.
- A client has one channel of each kind to a session: the limit of 32.
- A watch channel is offered for a session that runs here: a terminal session's watch channel through `terminal:signal`, and `gone`.
- A watch channel answers framed JSON requests about one session: the 64 KiB limit, replies longer than 16 KiB, and a frame that is not JSON.
- wf terminal serve says when a viewer takes a direct line: the printed line itself.

## Open questions

- The module's description says a local viewer of a session that is not running is answered `x` and closed, "as it is when the session ends". When a session ends the connection is closed with no `x`.
- A `want` on `terminal:signal` for a session that is not running gets no answer, while the same on `ai:signal` gets `gone`. Whether a terminal line should answer `gone` too is undecided.
- A terminal session's id may hold `.` and be up to 128 characters, but a watch channel takes only ids of up to 80 letters, digits, `_` and `-`, so a terminal session with another id is answered `gone`. Whether the two id rules should match is undecided.
- Mismatch with `gale: terminals/remote-sessions`: the editor sends a paste as one `i<data>` message. One over 48 × 1024 characters is ignored here with no word back, and a frame over 1 MiB ends the viewer's line; the editor takes the paste as sent.
- Mismatch with `gale: terminals/remote-sessions`: the offer's `iceServers` carry `username` and `credential`, but the editor uses only each entry's `urls`, so it asks a TURN server from `terminal.ice_servers` with no credentials.
- Mismatch with `gale: terminals/terminal-peek`: the editor asks `peek` over a watch channel for any path in any session on another machine. A session with no conversation linked to it, such as a plain shell, is always answered "nothing is known of that session's agent on this machine" (`memory/conversation-capture`).
- Mismatch with `gale: terminals/terminal-peek`: a `pasted` answer whose picture names no media type carries `media_type` as an empty string (`memory/conversation-capture`). The editor takes a missing `media_type` as PNG but an empty one as the type, and names the copy `image-<n>.` with no extension.

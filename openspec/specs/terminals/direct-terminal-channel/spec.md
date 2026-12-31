# direct-terminal-channel Specification

## Purpose
Gives a viewer a line straight to the machine a terminal session runs on, so keystrokes and their echo do not cross the internet twice through NotesGraph's gateway. A viewer on the same machine uses a Unix socket; a browser or an editor elsewhere uses a WebRTC data channel whose handshake the gateway relays. The same machinery reaches the sessions a person started on the machine with `wf ai`, and answers an editor's questions about what a session's agent did. The gateway still gets all output and is what a viewer falls back to.

## Requirements

### Requirement: Direct lines are on unless the device turns them off

The process that serves a machine's terminals SHALL offer direct lines unless `terminal.direct` is `false` in the device's `~/.wf/config.yaml`. With it off there SHALL be no Unix socket and no answer to `terminal:signal` or `ai:signal`. With direct lines on, every piece of output SHALL still go to the gateway as well.

#### Scenario: output on both paths

- **WHEN** a viewer on a direct line types `hello` into a session that echoes it
- **THEN** the viewer gets the echo on its line and the gateway is sent output holding `hello` too

### Requirement: Viewers on the machine connect to an owner-only Unix socket

With direct lines on, the serving process SHALL listen at `~/.wf/terminal.sock`, created with mode 600, once its first connection to the gateway is made. It SHALL replace a socket file already there. When it stops it SHALL remove the file only if it is still the one it made.

#### Scenario: the socket's mode

- **WHEN** the serving process starts listening
- **THEN** the socket file's mode is 600

#### Scenario: a newer process took the place over

- **WHEN** a second process listens at the same path and the first then stops
- **THEN** the socket file is still there, and it is gone once the second stops

### Requirement: Messages on the socket are length-prefixed frames

On the Unix socket each message SHALL be a frame: its length in bytes as four bytes, big-endian, then the message in UTF-8. A frame longer than 1 MiB, one that is not UTF-8, or a connection that ends mid-frame SHALL end the viewer's connection.

#### Scenario: a local viewer reads output

- **WHEN** a local viewer has joined a session and the session prints
- **THEN** each message arrives as four length bytes followed by `o<offset>`, a line feed and the output

### Requirement: A local viewer names its session first

A local viewer's first frame SHALL be `a<session id>`; a connection whose first frame is anything else SHALL be closed. When that session is not running on this machine, or already has 8 viewers, the server SHALL answer `x` and close the connection. No handshake through the gateway is needed.

#### Scenario: a session that is not running

- **WHEN** a local viewer sends `anope` and no session `nope` runs here
- **THEN** it gets the one frame `x` and the connection is closed

### Requirement: A viewer says how much output it has and is caught up

On either kind of line the viewer SHALL send `s<since>`, the offset it has output up to. The server SHALL send the kept output from that offset as `o<offset>` + line feed + text messages, then `r`. A kept piece that starts before `since` and reaches past it SHALL be sent whole. A `since` that is not a number SHALL be ignored, and a negative one SHALL count as 0. From the `r` on the viewer SHALL get new output as it is printed.

#### Scenario: a viewer that has seen nothing

- **WHEN** a session has printed `before` and a viewer joins with `s0`
- **THEN** it gets output from offset 0 holding `before`, each piece starting where the one before ended

#### Scenario: a viewer that is caught up

- **WHEN** a viewer joins with `since` equal to what the session has printed
- **THEN** its first message is `r`, and what is printed next arrives at that offset without the older output

### Requirement: Offsets count UTF-16 code units, as the gateway's do

Offsets on a direct line SHALL be the session's own, counted in UTF-16 code units, and SHALL equal the `offset` sent to the gateway for the same output, so a viewer can apply whichever copy arrives first.

#### Scenario: how characters count

- **WHEN** the text is `abc`, `é` or one emoji
- **THEN** it counts 3, 1 and 2 units

### Requirement: Recent output is kept for catching up

The server SHALL keep each running session's recent output for replay, up to 256 × 1024 UTF-16 units, dropping the oldest pieces past that but always keeping the newest piece. When the session ends its kept output SHALL be dropped.

#### Scenario: over the limit

- **WHEN** the limit is 10 units and three pieces of 4 units are kept at offsets 0, 4 and 8
- **THEN** a replay from 0 gives the pieces at 4 and 8, a replay from 9 gives the piece at 8 whole, and a replay from 12 gives nothing

### Requirement: Keystrokes are taken only from a caught-up viewer

The server SHALL write the text of an `i<data>` message to the session's terminal only after that viewer has been sent `r`, and only when the data is at most 48 × 1024 characters. Other `i` messages, empty messages and messages of any other kind SHALL be ignored.

#### Scenario: typing over a direct line

- **WHEN** a caught-up viewer sends `ihello` and a line feed to a session running `cat`
- **THEN** the session's output, on the line and at the gateway, holds `hello`

### Requirement: A session has at most 8 direct viewers, and a slow one is dropped

A session SHALL have at most 8 direct viewers, local and WebRTC together. A viewer that cannot be sent to, or has more than 4 MiB of output waiting unsent, SHALL be dropped and its line closed; it falls back to the gateway.

#### Scenario: a ninth viewer

- **WHEN** a session has 8 direct viewers and a local viewer names it
- **THEN** that viewer is answered `x` and closed

### Requirement: The end of a session closes its direct lines

When a session ends, or the serving process stops, the server SHALL close every direct line to the session. A local viewer's connection is closed without a further message.

#### Scenario: a session is ended

- **WHEN** a session with a local viewer is ended
- **THEN** the viewer's connection reaches its end, and no viewers or kept output remain for the session

### Requirement: A browser gets a data channel through a relayed handshake

On `terminal:signal` with `sessionId`, `viewer` and `data.type` `want`, for a session running here, the server SHALL create a WebRTC data channel named `terminal` and send `terminal:device:signal` with `workspaceId`, `sessionId`, `viewer` and `data` `{type: "offer", sdp, iceServers}`. The offer SHALL be complete: no candidates follow it. `data.type` `answer` with `sdp` completes the handshake and `bye` closes the line. A viewer that asks again SHALL start over.

#### Scenario: a viewer asks, answers and reads

- **WHEN** viewer `v1` sends `want` for session `s1`, answers the offer and sends `s0` on the channel
- **THEN** the offer goes to `s1` and `v1`, and the channel carries the session's output from offset 0

### Requirement: Nobody gets a channel to a session that is not running

For a `want` that names a session not running here, or a session that already has 8 direct viewers, the server SHALL send nothing back and create no channel. A signal with no `sessionId`, no `viewer` or no `data` object SHALL be ignored.

#### Scenario: a session that is not here

- **WHEN** a viewer sends `want` for a session `nope` that does not run here
- **THEN** no signal is sent back and no line exists

### Requirement: Without aiortc there are no WebRTC channels

When the `aiortc` package cannot be loaded, the server SHALL send no offer to any `want`; the Unix socket SHALL still work. `wf terminal serve` SHALL print at start "no direct channels to browsers: aiortc is not installed (pip install aiortc)".

#### Scenario: aiortc is not installed

- **WHEN** `wf terminal serve` starts with direct lines on and `aiortc` missing
- **THEN** it prints the notice and viewers on the machine can still use the socket

### Requirement: The device chooses the STUN and TURN servers for both ends

The server SHALL use the servers listed under `terminal.ice_servers`, each a URL or an object with `urls` and optional `username` and `credential`, and SHALL send the same servers to the viewer as `iceServers` in the offer, each as an object with `urls` and, when set, `username` and `credential`. With the key unset it SHALL use one public STUN server (Google's). With an empty list it SHALL use none, which limits a line to the same machine or network.

#### Scenario: unset, empty and the device's own

- **WHEN** the setting is unset, then an empty list, then a STUN URL and a TURN object with a user name and a credential
- **THEN** the viewer is given the one default STUN URL as `{urls}`, then no servers, then both entries with the TURN entry's user name and credential

### Requirement: An offer is not held up by an interface that never answers

When gathering its addresses for an offer, the server SHALL wait at most 2 seconds for the STUN and TURN servers, and once one lookup has succeeded SHALL wait at most 0.3 seconds more for the others.

#### Scenario: one lookup fails, two answer, one never does

- **WHEN** lookups fail at 0.01 seconds, answer at 0.05 and 0.1 seconds, and one never answers, with a limit of 5 seconds
- **THEN** gathering ends about 0.3 seconds after the first answer, keeping the two answers and leaving the last one

#### Scenario: no lookup answers

- **WHEN** one lookup fails and the other never answers, with a limit of 0.2 seconds
- **THEN** gathering waits the whole limit

### Requirement: A handshake that does not finish is given up

The server SHALL drop a WebRTC line whose viewer has not been caught up 30 seconds after the `want`, one whose connection fails or closes, and one whose offer or answer cannot be applied.

#### Scenario: a viewer that never answers the offer

- **WHEN** a viewer sends `want` and nothing more for 30 seconds
- **THEN** its line is dropped

### Requirement: A wf ai session's socket is reached as a pipe over a data channel

On `ai:signal` with `data.type` `want` and `data.kind` `terminal` (the default), for a session whose id is 1 to 80 letters, digits, `_` or `-` and whose socket `~/.wf/ai-sessions/<id>.sock` exists, the server SHALL offer a data channel named `terminal` through `ai:device:signal` with `workspaceId`, `sessionId`, `viewer` and `data` `{type: "offer", kind, sdp, iceServers}`. `answer` and `bye` work as for a terminal line; their `kind` names the channel, and is `terminal` when left out.

#### Scenario: a session whose socket is here

- **WHEN** a client sends `want` with `kind` `terminal` for session `s1`, whose socket exists
- **THEN** it is sent an offer whose `kind` is `terminal`

### Requirement: A pipe carries the socket's bytes unchanged

Once the channel is open, the server SHALL connect to the session's socket and carry its bytes both ways unchanged: what the client sends, a text message as its UTF-8 bytes, is written to the socket, and what the socket says is sent as binary messages. What the client sends before the socket is connected SHALL wait and be written first.

#### Scenario: bytes both ways

- **WHEN** a client opens a channel to session `s1`, whose socket says `hello` and repeats what it is told in capitals, and sends 100,000 bytes and then the text `and text`
- **THEN** it receives `hello`, the bytes in capitals and `AND TEXT`, in more than 3 messages

### Requirement: A session that is not here is said to be gone

When an `ai:signal` `want` names a session with no socket here, an id that could not name one, or an unknown `kind`, the server SHALL send `{type: "gone", kind}` through `ai:device:signal`, with or without `aiortc`. An `ai:signal` with no `sessionId`, no `viewer` or no `data` object SHALL be ignored.

#### Scenario: an unknown session

- **WHEN** a client sends `want` for a session `other` that has no socket here
- **THEN** it is sent `{type: "gone", kind: "terminal"}`

#### Scenario: ids and kinds that name no socket

- **WHEN** the id is `../x` or empty, or the kind is `files`
- **THEN** no socket is named for it

### Requirement: A pipe keeps pace with its client and ends with the session

The server SHALL send what the socket says in messages of at most 16 KiB. It SHALL stop reading the socket while more than 1 MiB waits unsent on the channel, and SHALL end the pipe when more than 4 MiB waits or the channel is no longer open. When the socket closes or cannot be opened, or the channel has not opened 30 seconds after the `want`, the server SHALL close the channel.

#### Scenario: the session ends

- **WHEN** the session behind an open pipe closes its socket
- **THEN** the pipe is gone

### Requirement: A client has one channel of each kind to a session

A client MAY hold a `terminal` channel and a `watch` channel to one session at once. A `want` or `bye` SHALL affect only the channel of its `kind`. The server SHALL hold at most 32 such channels to `wf ai` sessions at once, and 32 `watch` channels to terminal sessions; a `want` past that SHALL get no answer.

#### Scenario: watching does not take the terminal away

- **WHEN** a client with a `terminal` channel to `s1` opens a `watch` channel to it and then sends `bye` with `kind` `watch`
- **THEN** both channels exist after the second `want`, and only the `terminal` channel after the `bye`

### Requirement: A watch channel is offered for a session that runs here

On a `want` with `kind` `watch`, the server SHALL offer a data channel named `watch`: asked through `ai:signal` for a `wf ai` session whose socket is here, and through `terminal:signal` (answered on `terminal:device:signal`) for a terminal session running here. For a session that is not here, or an id that is not 1 to 80 letters, digits, `_` or `-`, it SHALL send `{type: "gone", kind: "watch"}`.

#### Scenario: a watch channel beside a terminal channel

- **WHEN** a client that has a `terminal` channel to the `wf ai` session `s1` sends `want` with `kind` `watch`
- **THEN** it is sent an offer whose `kind` is `watch`

### Requirement: A watch channel answers framed JSON requests about one session

On a watch channel each request and each reply SHALL be four length bytes, big-endian, then a JSON object in UTF-8. The server SHALL answer the requests in order, about that session only, and SHALL send each reply in messages of at most 16 KiB. A frame that is not JSON SHALL be answered like any other request that is not an object. A request longer than 64 KiB SHALL end the channel.

#### Scenario: a request and its reply

- **WHEN** a client sends the framed request `{"op": "sessions"}` on a watch channel to `s1`
- **THEN** it receives one framed JSON reply to that request

### Requirement: wf terminal serve says when a viewer takes a direct line

`wf terminal serve` SHALL print a line with the first 8 characters of the session id the first time a viewer is caught up on a direct line, calling it a "local viewer" on the Unix socket and a "direct channel" over WebRTC.

#### Scenario: a local viewer joins

- **WHEN** a local viewer is caught up on session `s1`
- **THEN** a `direct` event is reported for `s1` marked as local

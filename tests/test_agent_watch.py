"""What an agent session did, answered for an editor (workflow.agent_watch)."""
import asyncio
import json
import os
import struct
import subprocess
from pathlib import Path

import pytest

from workflow import agent_watch
from workflow.agent_watch import Watch, conversations_of, read_links, record_link, transcript_path
from workflow.ai_sessions import CUSTOM_HEADERS_ENV, tag_requests

CONV = "0b7e8f7c-1111-4222-8333-444455556666"
OTHER = "9d2c0a11-aaaa-4bbb-8ccc-ddddeeeeffff"


@pytest.fixture(autouse=True)
def links(tmp_path, monkeypatch):
    path = tmp_path / "state" / "agent-links.jsonl"
    monkeypatch.setattr(agent_watch, "LINKS", path)
    return path


def git(cwd, *args):
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                        "GIT_COMMITTER_EMAIL": "t@t"})


@pytest.fixture
def machine(tmp_path):
    """A repository with a commit and changes since, and a Claude config folder with a transcript of a session in it."""
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    git(repo, "init", "-q", "-b", "main")
    (repo / "src" / "a.txt").write_text("one\ntwo\n")
    (repo / "gone.txt").write_text("bye\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "first")
    (repo / "src" / "a.txt").write_text("one\nTWO\nthree\n")
    (repo / "gone.txt").unlink()
    (repo / "new.txt").write_text("hello\n")
    (tmp_path / "secret.txt").write_text("not yours\n")
    config = tmp_path / "claude"
    folder = config / "projects" / "-repo"
    folder.mkdir(parents=True)
    lines = [json.dumps({"type": "user", "cwd": str(repo), "message": {"content": f"line {i}"}}) for i in range(3)]
    (folder / f"{CONV}.jsonl").write_text("\n".join(lines) + "\n")
    (folder / f"{OTHER}.jsonl").write_text(lines[0] + "\n")
    return repo, [config]


def test_a_pairing_is_kept_once_and_only_for_ids_that_could_be_ones(links):
    assert record_link("wf-1", CONV)
    assert not record_link("wf-1", CONV)
    assert record_link("wf-1", OTHER)
    assert not record_link("wf/../x", CONV)
    assert not record_link("wf-1", "../../etc/passwd")
    assert conversations_of("wf-1") == [CONV, OTHER]
    assert [l["id"] for l in read_links()] == [CONV, OTHER]


def test_the_harness_names_the_session_in_its_requests():
    env = {CUSTOM_HEADERS_ENV: "x-other: 1\nx-wf-session: stale"}
    tag_requests(env, "s1")
    assert env[CUSTOM_HEADERS_ENV] == "x-other: 1\nx-wf-session: s1"
    empty = {}
    tag_requests(empty, None)
    assert empty == {}


def test_a_transcript_is_found_by_its_conversation(machine):
    _, dirs = machine
    assert transcript_path(CONV, dirs).name == f"{CONV}.jsonl"
    assert transcript_path("nope-nope-nope", dirs) is None
    assert transcript_path("../x", dirs) is None


def test_a_session_is_answered_about_its_own_conversations_only(machine):
    repo, dirs = machine
    record_link("wf-1", CONV)
    record_link("wf-2", OTHER)
    watch = Watch(scope="wf-1", dirs=dirs)
    found = watch.answer({"op": "sessions"})
    assert [(s["id"], s["wf"], s["cwd"]) for s in found["sessions"]] == [(CONV, "wf-1", str(repo))]
    refused = watch.answer({"op": "transcript", "id": OTHER})
    assert refused == {"ok": False, "error": "not a conversation of this session"}
    # Unscoped (this machine's owner), anything here.
    assert Watch(dirs=dirs).answer({"op": "transcript", "id": OTHER})["ok"]


def test_a_transcript_comes_in_whole_lines_from_where_it_was_left(machine, monkeypatch):
    record_link("wf-1", CONV)
    watch = Watch(scope="wf-1", dirs=machine[1])
    whole = watch.answer({"op": "transcript", "id": CONV, "from": 0})
    assert whole["text"].count("\n") == 3 and whole["size"] == len(whole["text"])
    line = len(whole["text"].split("\n")[0]) + 1
    monkeypatch.setattr(agent_watch, "MAX_CHUNK", line + line // 2)
    first = watch.answer({"op": "transcript", "id": CONV, "from": 0})
    assert first["text"].endswith("\n") and first["text"].count("\n") == 1
    rest = watch.answer({"op": "transcript", "id": CONV, "from": len(first["text"].encode())})
    assert rest["text"].startswith('{"type"')
    # A line longer than a chunk comes in pieces, cut between characters.
    (Path(watch._path(CONV))).write_text("\u00e9" * 40 + "\n")
    monkeypatch.setattr(agent_watch, "MAX_CHUNK", 7)
    piece = watch.answer({"op": "transcript", "id": CONV, "from": 0})
    assert piece["text"] == "\u00e9" * 3


def test_changes_and_files_are_those_of_the_sessions_repository(machine):
    repo, dirs = machine
    record_link("wf-1", CONV)
    watch = Watch(scope="wf-1", dirs=dirs)
    answered = watch.answer({"op": "changes", "id": CONV})
    assert answered["ok"] and len(answered["repos"]) == 1
    changed = answered["repos"][0]
    assert changed["branch"] == "main" and len(changed["head"]) == 40 and changed["root"] == os.path.realpath(repo)
    by_path = {f["path"]: f for f in changed["files"]}
    assert (by_path["src/a.txt"]["code"], by_path["src/a.txt"]["added"], by_path["src/a.txt"]["removed"]) == ("M", 2, 1)
    assert by_path["gone.txt"]["code"] == "D" and by_path["new.txt"]["code"] == "A"

    root = changed["root"]
    a = watch.answer({"op": "file", "id": CONV, "root": root, "path": "src/a.txt"})
    assert (a["head"], a["now"]) == ("one\ntwo\n", "one\nTWO\nthree\n")
    assert watch.answer({"op": "file", "id": CONV, "root": root, "path": "new.txt"})["head"] is None
    assert watch.answer({"op": "file", "id": CONV, "root": root, "path": "gone.txt"})["now"] is None
    # Nothing outside the repository, however it is asked for.
    for path in ["../secret.txt", str(repo.parent / "secret.txt"), "", "src/../../secret.txt"]:
        assert not watch.answer({"op": "file", "id": CONV, "root": root, "path": path})["ok"], path
    os.symlink(repo.parent / "secret.txt", repo / "link.txt")
    assert not watch.answer({"op": "file", "id": CONV, "root": root, "path": "link.txt"})["ok"]


def test_the_commits_made_meanwhile_and_what_each_changed(machine):
    repo, dirs = machine
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "second")
    record_link("wf-1", CONV)
    watch = Watch(scope="wf-1", dirs=dirs)
    root = watch.answer({"op": "changes", "id": CONV})["repos"][0]["root"]
    found = watch.answer({"op": "log", "id": CONV, "root": root, "since": 0, "until": 4_000_000_000})
    assert [c["subject"] for c in found["commits"]] == ["second", "first"]
    files = {f["path"]: f["code"] for f in found["commits"][0]["files"]}
    assert files == {"gone.txt": "D", "new.txt": "A", "src/a.txt": "M"}
    rev = found["commits"][0]["rev"]
    a = watch.answer({"op": "file", "id": CONV, "root": root, "path": "src/a.txt", "rev": rev})
    assert (a["before"], a["after"]) == ("one\ntwo\n", "one\nTWO\nthree\n")
    assert not watch.answer({"op": "file", "id": CONV, "root": root, "path": "src/a.txt", "rev": "HEAD; rm -rf"})["ok"]
    assert not watch.answer({"op": "log", "id": CONV, "root": root, "since": "a", "until": 1})["ok"]


def test_a_bad_request_is_an_answer_not_a_failure(machine):
    watch = Watch(dirs=machine[1])
    assert not watch.answer(None)["ok"]
    assert not watch.answer({"op": "nothing"})["ok"]
    assert not watch.answer({"op": "changes", "id": "not-here-at-all"})["ok"]


async def _proxy_records(tmp_path):
    from aiohttp import ClientSession, web
    seen = {}

    async def upstream(request):
        seen.update(request.headers)
        return web.json_response({"content": [{"type": "text", "text": "hi"}]})

    up = web.Application()
    up.router.add_post("/v1/messages", upstream)
    up_runner = web.AppRunner(up)
    await up_runner.setup()
    await web.TCPSite(up_runner, "127.0.0.1", 18331).start()
    from workflow.proxy.server import CaptureProxy
    proxy = CaptureProxy({"proxy": {"host": "127.0.0.1", "port": 18330,
                                    "upstream": {"anthropic": "http://127.0.0.1:18331"},
                                    "ladder": {"enabled": False},
                                    "capture": {"store": "sqlite", "sqlite": {"path": str(tmp_path / "c.db")}}}})
    px_runner = web.AppRunner(proxy.build_app())
    await px_runner.setup()
    await web.TCPSite(px_runner, "127.0.0.1", 18330).start()
    try:
        async with ClientSession() as client:
            async with client.post("http://127.0.0.1:18330/v1/messages",
                                   json={"model": "m", "messages": [{"role": "user", "content": "q"}]},
                                   headers={"x-claude-code-session-id": CONV, "x-wf-session": "wf-9"}) as r:
                await r.read()
            async with client.post("http://127.0.0.1:18330/_wf/watch", json={"op": "sessions", "wf": "wf-9"}) as r:
                answered = await r.json()
        return seen, answered
    finally:
        await px_runner.cleanup()
        await up_runner.cleanup()


def test_the_proxy_learns_which_session_a_conversation_is_and_keeps_it_to_itself(tmp_path):
    seen, answered = asyncio.run(_proxy_records(tmp_path))
    assert conversations_of("wf-9") == [CONV]
    assert "x-wf-session" not in {k.lower() for k in seen}, "not sent on to the model's provider"
    assert answered["ok"]  # (its transcript is not on this test machine, so none are listed)


def test_a_watch_channel_answers_framed_requests_about_its_session(machine):
    pytest.importorskip("aiortc")
    from aiortc import RTCConfiguration, RTCPeerConnection, RTCSessionDescription
    from workflow.deploy.session_direct import Pipes

    record_link("wf-1", CONV)
    record_link("wf-2", OTHER)
    dirs = machine[1]

    async def go():
        to_client: asyncio.Queue = asyncio.Queue()

        async def signal(sid, who, data):
            to_client.put_nowait(data)

        pipes = Pipes(signal, [], here=lambda sid: sid in ("wf-1", "wf-2"),
                      watch=lambda sid: Watch(scope=sid, dirs=dirs))
        try:
            await pipes.on_signal({"sessionId": "elsewhere", "viewer": "v", "data": {"type": "want", "kind": "watch"}})
            assert await asyncio.wait_for(to_client.get(), 10) == {"type": "gone", "kind": "watch"}

            await pipes.on_signal({"sessionId": "wf-1", "viewer": "v", "data": {"type": "want", "kind": "watch"}})
            offer = await asyncio.wait_for(to_client.get(), 10)
            pc = RTCPeerConnection(RTCConfiguration(iceServers=[]))
            got: asyncio.Queue = asyncio.Queue()
            opened = asyncio.get_running_loop().create_future()

            @pc.on("datachannel")
            def on_channel(ch):
                ch.on("message", got.put_nowait)
                opened.set_result(ch)

            await pc.setRemoteDescription(RTCSessionDescription(offer["sdp"], "offer"))
            await pc.setLocalDescription(await pc.createAnswer())
            assert pipes.has("wf-1", "v", "watch")
            await pipes.on_signal({"sessionId": "wf-1", "viewer": "v",
                                   "data": {"type": "answer", "kind": "watch", "sdp": pc.localDescription.sdp}})
            ch = await asyncio.wait_for(opened, 15)
            for _ in range(100):
                if ch.readyState == "open":
                    break
                await asyncio.sleep(0.05)

            buffered = b""

            async def ask(request):
                nonlocal buffered
                data = json.dumps(request).encode()
                frame = struct.pack(">I", len(data)) + data
                # Cut anywhere on the way.
                ch.send(frame[:3])
                ch.send(frame[3:])
                while True:
                    if len(buffered) >= 4:
                        (size,) = struct.unpack(">I", buffered[:4])
                        if len(buffered) >= 4 + size:
                            reply, buffered = buffered[4:4 + size], buffered[4 + size:]
                            return json.loads(reply)
                    piece = await asyncio.wait_for(got.get(), 15)
                    buffered += piece if isinstance(piece, bytes) else piece.encode()

            assert [s["id"] for s in (await ask({"op": "sessions"}))["sessions"]] == [CONV]
            assert (await ask({"op": "transcript", "id": CONV}))["ok"]
            assert not (await ask({"op": "transcript", "id": OTHER}))["ok"], "another session's"
            assert (await ask({"op": "changes", "id": CONV}))["ok"]
            await pc.close()
        finally:
            await pipes.close()

    asyncio.run(go())


def test_the_repositories_it_works_in_are_those_its_transcript_names(machine, tmp_path):
    repo, dirs = machine
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init", "-q", "-b", "main")
    (other / "x.txt").write_text("x\n")
    stranger = tmp_path / "stranger"
    stranger.mkdir()
    git(stranger, "init", "-q", "-b", "main")
    (stranger / "private.txt").write_text("p\n")
    record_link("wf-1", CONV)
    transcript = transcript_path(CONV, dirs)
    with open(transcript, "a") as f:
        f.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash",
                            "input": {"command": f"cd {other} && echo y > x.txt"}}]}}) + "\n")
    watch = Watch(scope="wf-1", dirs=dirs)
    found = watch.answer({"op": "changes", "id": CONV, "paths": [str(other), str(stranger / "private.txt")]})
    roots = [r["root"] for r in found["repos"]]
    assert roots == [os.path.realpath(repo), os.path.realpath(other)], "not one its transcript never names"
    assert [f["path"] for f in found["repos"][1]["files"]] == ["x.txt"]
    assert watch.answer({"op": "file", "id": CONV, "root": os.path.realpath(other), "path": "x.txt"})["now"] == "x\n"
    refused = watch.answer({"op": "file", "id": CONV, "root": os.path.realpath(stranger), "path": "private.txt"})
    assert refused == {"ok": False, "error": "not a repository this session works in"}


def test_a_session_is_called_by_the_name_given_it_else_by_its_harnesss(tmp_path):
    from workflow.agent_watch import transcript_title
    path = tmp_path / "t.jsonl"
    path.write_text(json.dumps({"type": "ai-title", "aiTitle": "Guessed"}) + "\n")
    assert transcript_title(path) == "Guessed"
    with open(path, "a") as f:
        f.write(json.dumps({"type": "custom-title", "customTitle": "given"}) + "\n")
        f.write(json.dumps({"type": "ai-title", "aiTitle": "Guessed again"}) + "\n")
    assert transcript_title(path) == "given"
    assert transcript_title(tmp_path / "none.jsonl") == ""


def test_a_peek_is_at_the_sessions_own_files_and_those_it_named(machine, tmp_path):
    import base64
    repo, dirs = machine
    record_link("wf-1", CONV)
    watch = Watch(scope="wf-1", dirs=dirs)
    got = watch.answer({"op": "peek", "path": str(repo / "src" / "a.txt")})
    assert got["ok"] and base64.b64decode(got["data"]) == b"one\nTWO\nthree\n" and got["size"] == 14
    folder = watch.answer({"op": "peek", "path": str(repo)})
    assert folder["folder"] and "src/" in folder["entries"] and "new.txt" in folder["entries"]
    secret = tmp_path / "secret.txt"
    assert not watch.answer({"op": "peek", "path": str(secret)})["ok"], "not a file it has to do with"
    # Once the transcript names it, it is one.
    with open(transcript_path(CONV, dirs), "a") as f:
        f.write(json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": f"see {secret}"}]}}) + "\n")
    assert base64.b64decode(watch.answer({"op": "peek", "path": str(secret)})["data"]) == b"not yours\n"
    # A link out of the folder is not a way out of it.
    (repo / "out").symlink_to(tmp_path / "claude")
    assert not watch.answer({"op": "peek", "path": str(repo / "out")})["ok"]
    # Nor is asking about another session.
    assert not watch.answer({"op": "peek", "wf": "wf-2", "path": str(repo)})["ok"]
    assert not watch.answer({"op": "peek", "path": "relative.txt"})["ok"]


def test_a_pasted_picture_is_found_by_its_number(machine):
    repo, dirs = machine
    record_link("wf-1", CONV)
    picture = lambda data: {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}}
    with open(transcript_path(CONV, dirs), "a") as f:
        f.write(json.dumps({"type": "user", "imagePasteIds": [1, 2], "message": {"content": [
            {"type": "text", "text": "[Image #1] [Image #2]"}, picture("AAAA"), picture("BBBB")]}}) + "\n")
    watch = Watch(dirs=dirs)
    assert watch.answer({"op": "pasted", "wf": "wf-1", "n": 2}) == {"ok": True, "media_type": "image/png", "data": "BBBB"}
    assert watch.answer({"op": "pasted", "wf": "wf-1", "n": 1})["data"] == "AAAA"
    assert not watch.answer({"op": "pasted", "wf": "wf-1", "n": 3})["ok"]
    assert not watch.answer({"op": "pasted", "wf": "wf-1", "n": "1"})["ok"]

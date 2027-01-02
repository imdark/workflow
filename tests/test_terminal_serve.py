"""`wf terminal serve`: harnesses in a pty, relayed to NotesGraph's gateway."""

import asyncio
import json
import os
import re
import shutil
import stat
from pathlib import Path

import pytest

from workflow.deploy import supervisor
from workflow.deploy.terminal_serve import (
    Device, HarnessRefused, NotesGraphMcp, claude_launch, harness_argv, serve)


@pytest.fixture(autouse=True)
def no_sculta(monkeypatch):
    """(Whether this machine could run sculta is not what these are about.)"""
    monkeypatch.setattr("workflow.ai_context.sculta_server", lambda *a: None)


# --- which command a harness runs ----------------------------------------------

def test_harness_argv():
    assert harness_argv("claude") == ["claude"]
    assert harness_argv("claude", "abc") == ["claude", "--resume", "abc"]
    assert harness_argv("codex", "abc") == ["codex", "resume", "abc"]
    assert harness_argv("claude", "fork.abc") == ["claude", "--resume", "abc", "--fork-session"]
    with pytest.raises(HarnessRefused):
        harness_argv("codex", "fork.abc")
    assert harness_argv("claude", None, {"claude": "wf ai --x"}) == ["wf", "ai", "--x"]
    # A model goes to wf's own command; an owner's override runs as written.
    assert harness_argv("claude", "abc", model="haiku") == [
        "claude", "--model", "haiku", "--resume", "abc"]
    assert harness_argv("claude", None, {"claude": "wf ai --x"}, model="haiku") == [
        "wf", "ai", "--x"]
    with pytest.raises(HarnessRefused):
        harness_argv("claude", model="haiku; rm -rf /")
    with pytest.raises(HarnessRefused):
        harness_argv("vim")


def test_a_shell_is_refused_unless_the_device_allows_it(monkeypatch):
    monkeypatch.setenv("SHELL", "/bin/zsh")
    with pytest.raises(HarnessRefused, match="allow_shell"):
        harness_argv("shell")
    assert harness_argv("shell", allow_shell=True) == ["/bin/zsh", "-l"]


# --- running a session ---------------------------------------------------------

def run_session(device_kwargs, session, stdin=None):
    events = []

    async def emit(ev, body):
        events.append((ev, body))

    async def go():
        d = Device("w", "dev", emit, **device_kwargs)
        await d.spawn({"id": "s1", "cols": 100, "rows": 30, **session})
        if stdin:
            await asyncio.sleep(0.3)
            d.stdin("s1", stdin)
        for _ in range(100):
            if any(e == "terminal:device:exit" for e, _ in events):
                break
            await asyncio.sleep(0.1)

    asyncio.run(go())
    return events


def output(events):
    return "".join(b["data"] for e, b in events if e == "terminal:device:output")


def test_output_exit_and_size():
    ev = run_session({"overrides": {"claude": "sh -c 'stty size; echo hi; exit 3'"}},
                     {"harness": "claude"})
    assert "30 100" in output(ev) and "hi" in output(ev)
    assert ev[0][0] == "terminal:device:started"
    assert ev[-1] == ("terminal:device:exit", {"workspaceId": "w", "sessionId": "s1", "code": 3})


def test_stdin_reaches_the_harness():
    ev = run_session({"overrides": {"claude": "sh -c 'read x; echo got:$x'"}},
                     {"harness": "claude"}, stdin="ping\n")
    assert "got:ping" in output(ev)


def test_a_session_starts_in_the_folder_it_names(tmp_path):
    own, named = tmp_path / "own", tmp_path / "named"
    own.mkdir()
    named.mkdir()
    device = {"overrides": {"claude": "pwd"}, "cwd": str(own)}
    assert str(own.resolve()) in output(run_session(device, {"harness": "claude"}))
    ev = run_session(device, {"harness": "claude", "cwd": str(named)})
    assert str(named.resolve()) in output(ev)
    # A folder that isn't here: refused, not started somewhere else.
    ev = run_session(device, {"harness": "claude", "cwd": str(tmp_path / "gone")})
    assert "is not on this machine" in output(ev)
    assert ev[-1][1]["code"] == 127


def test_a_refused_harness_ends_the_session_with_why():
    ev = run_session({}, {"harness": "shell"})
    assert "allow_shell" in output(ev)
    assert ev[-1][1]["code"] == 127
    ev = run_session({}, {"harness": "vim"})
    assert ev[-1][1]["code"] == 127


def test_claude_gets_notesgraphs_tools_in_a_private_file_gone_after(tmp_path, monkeypatch):
    """wf's own Claude: NotesGraph's MCP as the runner's user. The config
    carries the token, so it is owner-only and removed with the session."""
    seen = {}
    monkeypatch.setattr("workflow.session.apply_claude_env",
                        lambda env, project=None: env.update({"CLAUDE_CONFIG_DIR": "/c"}))
    fake_claude = tmp_path / "claude"
    # Prints its arguments, the config's mode and the account env, then exits.
    fake_claude.write_text(
        "#!/bin/sh\n"
        "echo \"args:$*\"\n"
        "stat -f '%Lp' \"$2\" 2>/dev/null || stat -c '%a' \"$2\"\n"
        "echo \"dir:$CLAUDE_CONFIG_DIR\"\n"
        "cat \"$2\"\n")
    fake_claude.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    mcp = NotesGraphMcp("https://ng.test", "ws1", "tok")
    ev = run_session({"mcp": mcp, "sessions_dir": tmp_path / "sessions"},
                     {"harness": "claude", "resume": "abc"})
    out = output(ev)
    config_path = tmp_path / "sessions" / "s1" / "mcp.json"
    hooks_path = config_path.parent / "state-hooks.json"
    assert f"args:--mcp-config {config_path} --settings {hooks_path} --resume abc" in out
    assert "\n600" in out.replace("\r", "")
    assert "dir:/c" in out
    assert '"https://ng.test/api/workspaces/ws1/mcp"' in out
    assert "Bearer tok" in out
    assert not config_path.parent.exists()


def test_a_session_does_not_inherit_the_services_claude_account(monkeypatch):
    """The service runs with the installing shell's CLAUDE_CONFIG_DIR, for its
    jobs. A session is not one of them: a login made in it would land in that
    account, whatever the session's project. It gets what a terminal would."""
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/the/services/account")
    ev = run_session({"overrides": {"claude": "sh -c 'echo \"dir:[$CLAUDE_CONFIG_DIR]\"'"}},
                     {"harness": "claude"})
    assert "dir:[]" in output(ev)


def test_wfs_claude_gets_the_account_of_the_project_its_folder_is_in(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr("workflow.projects.project_for_path", lambda path: asked.append(path) or "work")
    monkeypatch.setattr("workflow.session.apply_claude_env",
                        lambda env, project=None: env.update({"CLAUDE_CONFIG_DIR": f"/{project}"}))
    _, env = claude_launch(["claude"], tmp_path / "s", None, "/code/security")
    assert asked == ["/code/security"] and env["CLAUDE_CONFIG_DIR"] == "/work"


def test_an_overridden_claude_runs_as_written(tmp_path):
    ev = run_session({"overrides": {"claude": "sh -c 'echo \"$@\"' x"},
                      "mcp": NotesGraphMcp("u", "w", "t"),
                      "sessions_dir": tmp_path},
                     {"harness": "claude"})
    assert "mcp-config" not in output(ev)
    assert not any(tmp_path.iterdir())


# --- the connection --------------------------------------------------------------

def fake_gateway(on_attach, handlers):
    """A socket.io server standing in for NotesGraph's; returns (app, sio)."""
    from aiohttp import web
    import socketio

    sio = socketio.AsyncServer(async_mode="aiohttp")
    app = web.Application()
    sio.attach(app)
    sio.on("terminal:device:attach")(on_attach(sio))
    for event, handler in handlers.items():
        sio.on(event)(handler(sio))
    return app


async def start(app):
    from aiohttp import web

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    return runner, f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"


def test_against_a_fake_gateway():
    out, seen = [], {}

    async def go():
        done = asyncio.Event()

        def attach(sio):
            async def handler(sid, body):
                seen["device"] = body["deviceKey"]
                await sio.emit("terminal:spawn",
                               {"id": "s", "harness": "shell", "cols": 80, "rows": 24}, to=sid)
                return {"data": {"pending": [], "live": []}}
            return handler

        def started(sio):
            async def handler(sid, body):
                await sio.emit("terminal:stdin",
                               {"sessionId": "s", "data": "echo wire-ok; exit\n"}, to=sid)
            return handler

        def got_output(sio):
            async def handler(sid, body):
                out.append(body["data"])
            return handler

        def exited(sio):
            async def handler(sid, body):
                seen["code"] = body["code"]
                done.set()
            return handler

        runner, url = await start(fake_gateway(attach, {
            "terminal:device:started": started,
            "terminal:device:output": got_output,
            "terminal:device:exit": exited,
        }))
        task = asyncio.create_task(serve(url, "tok", "w", "dev", allow_shell=True))
        await asyncio.wait_for(done.wait(), 15)
        task.cancel()
        await runner.cleanup()

    asyncio.run(go())
    assert seen["device"] == "dev"
    assert "wire-ok" in "".join(out) and seen["code"] == 0


def test_an_update_exits_once_no_session_is_running(monkeypatch):
    """Under a supervisor it restarts on new code, but never cuts a session off."""
    monkeypatch.setattr("workflow.deploy.terminal_serve.UPDATE_POLL_SECONDS", 0.05)

    async def go():
        def attach(sio):
            async def handler(sid, body):
                return {"data": {"pending": [], "live": []}}
            return handler

        runner, url = await start(fake_gateway(attach, {}))
        events = []
        await asyncio.wait_for(
            serve(url, "tok", "w", "dev", stop_when=lambda: True,
                  on_event=lambda kind, detail=None: events.append(kind)),
            10)
        await runner.cleanup()
        return events

    assert "stopping" in asyncio.run(go())


def test_an_update_waits_for_a_running_session(monkeypatch):
    monkeypatch.setattr("workflow.deploy.terminal_serve.UPDATE_POLL_SECONDS", 0.05)
    exits = []

    async def go():
        def attach(sio):
            async def handler(sid, body):
                # A session waiting for this device when it connects.
                return {"data": {"pending": [{"id": "s", "harness": "claude"}], "live": []}}
            return handler

        def exited(sio):
            async def handler(sid, body):
                exits.append((asyncio.get_running_loop().time(), body["code"]))
            return handler

        runner, url = await start(fake_gateway(attach, {"terminal:device:exit": exited}))
        await asyncio.wait_for(
            serve(url, "tok", "w", "dev", overrides={"claude": "sleep 0.6"},
                  stop_when=lambda: True),
            10)
        returned = asyncio.get_running_loop().time()
        await runner.cleanup()
        return returned

    returned = asyncio.run(go())
    # It ran to its own end (0), not killed by the restart, before serve returned.
    assert exits and exits[0][1] == 0 and exits[0][0] <= returned


def drain(monkeypatch, harness, **limits):
    """Serve one pending session through an update; (events, exit codes, output)."""
    monkeypatch.setattr("workflow.deploy.terminal_serve.UPDATE_POLL_SECONDS", 0.05)
    events, exits, out = [], [], []

    async def go():
        def attach(sio):
            async def handler(sid, body):
                return {"data": {"pending": [{"id": "s", "harness": "claude"}], "live": []}}
            return handler

        def exited(sio):
            async def handler(sid, body):
                exits.append(body["code"])
            return handler

        def got_output(sio):
            async def handler(sid, body):
                out.append(body["data"])
            return handler

        runner, url = await start(fake_gateway(attach, {
            "terminal:device:exit": exited, "terminal:device:output": got_output}))
        await asyncio.wait_for(
            serve(url, "tok", "w", "dev", overrides={"claude": harness},
                  stop_when=lambda: True,
                  on_event=lambda kind, detail=None: events.append(kind), **limits),
            15)
        await asyncio.sleep(0.2)
        await runner.cleanup()

    asyncio.run(go())
    return events, exits, "".join(out)


def test_an_update_does_not_wait_for_ever_on_an_idle_session(monkeypatch):
    """A forgotten session must not keep new ones from starting."""
    events, exits, out = drain(monkeypatch, "sleep 30", drain_idle=0.3)
    assert "cutting" in events
    assert exits and exits[0] != 0
    assert "wf was updated" in out


def test_an_update_waits_on_a_session_in_use_but_only_so_long(monkeypatch):
    busy = "sh -c 'while :; do echo tick; sleep 0.05; done'"
    # Time for 16 ticks even on a busy Mac, where one can take 200 ms.
    events, exits, out = drain(monkeypatch, busy, drain_idle=0.5, drain_max=5)
    # It kept printing, so idleness never ended it: the cap did.
    assert "cutting" in events and out.count("tick") > 15
    assert exits and exits[0] != 0


# --- an update that keeps the sessions ----------------------------------------------

LIVES = """
import asyncio, os, sys
from workflow.deploy import agent_terminal, terminal_handover, terminal_serve
from pathlib import Path
terminal_serve.UPDATE_POLL_SECONDS = terminal_serve.QUIET_SECONDS = 0.1
taken = terminal_handover.taken()
lock = agent_terminal.Held(Path(sys.argv[2]))
if taken:
    lock.adopt(taken["lock"])
assert lock.take()
print("LIFE", os.getpid(), "again" if taken else "first", flush=True)
kept = asyncio.run(terminal_serve.serve(
    sys.argv[1], "tok", "w", "dev", allow_shell=True, direct=False,
    stop_when=None if taken else (lambda: os.path.exists(sys.argv[3])),
    can_keep=terminal_handover.ready, taken=taken))
terminal_handover.restart(kept, lock.fileno())
"""


def test_an_update_keeps_the_sessions_running(tmp_path, monkeypatch):
    """The service becomes the new code: same process, same shell, nothing printed lost."""
    import subprocess
    import sys

    from workflow.deploy import agent_terminal

    monkeypatch.setenv("SHELL", "/bin/sh")
    monkeypatch.setenv("PYTHONPATH", str(Path(__file__).resolve().parents[1]))
    script, update, lock = tmp_path / "lives.py", tmp_path / "updated", tmp_path / "lock"
    script.write_text(LIVES)
    attached, exits, out = [], [], []

    def text():
        return "".join(b["data"] for b in out)

    async def until(what):
        for _ in range(200):
            if what():
                return
            await asyncio.sleep(0.1)
        raise AssertionError((attached, exits, text()))

    # (The stand-in's own server is needed to type with.)
    import socketio
    from aiohttp import web

    async def scenario():
        sio = socketio.AsyncServer(async_mode="aiohttp")
        app = web.Application()
        sio.attach(app)

        @sio.on("terminal:device:attach")
        async def attach(sid, body):
            attached.append(sid)
            shell = {"id": "s", "harness": "shell", "cols": 80, "rows": 24}
            return {"data": {"pending": [] if out else [shell], "live": [shell] if out else []}}

        @sio.on("terminal:device:exit")
        async def exited(sid, body):
            exits.append(body["code"])

        @sio.on("terminal:device:output")
        async def got_output(sid, body):
            out.append(body)

        async def types(data):
            await sio.emit("terminal:stdin", {"sessionId": "s", "data": data}, to=attached[-1])

        runner, url = await start(app)
        log = open(tmp_path / "log", "w+")
        service = subprocess.Popen([sys.executable, str(script), url, str(lock), str(update)],
                                   stdout=log, stderr=subprocess.STDOUT)
        try:
            await until(lambda: out)
            await types("mine=kept; echo before-$((40+2)); (i=0; while [ $i -lt 60 ]; do "
                        "echo n$i-; i=$((i+1)); sleep 0.1; done) &\n")
            await until(lambda: "before-42" in text() and "n3-" in text())
            update.touch()
            await until(lambda: len(set(attached)) == 2)
            # (Nobody else could take over the terminals meanwhile, nor can now.)
            assert not agent_terminal.Held(lock).take()
            await until(lambda: "n59-" in text())
            await types("echo it-is-$mine; exit 7\n")
            await until(lambda: exits)
            log.seek(0)
            return service.pid, log.read()
        finally:
            service.kill()
            service.wait()
            await runner.cleanup()

    pid, log = asyncio.run(scenario())
    assert f"LIFE {pid} first" in log and f"LIFE {pid} again" in log, log
    assert "it-is-kept" in text() and exits == [7]
    # Every line once, in order, and each piece of output numbered where the last one ended.
    assert [int(n) for n in re.findall(r"n(\d+)-", text())] == list(range(60))
    at = 0
    for piece in out:
        assert piece["offset"] == at
        at += len(piece["data"].encode("utf-16-le")) // 2


def test_code_that_does_not_load_is_not_handed_the_sessions(monkeypatch):
    """The old limits hold then."""
    monkeypatch.setattr("workflow.deploy.terminal_serve.QUIET_SECONDS", 0.0)
    events, exits, out = drain(monkeypatch, "sleep 30", drain_idle=0.3, can_keep=lambda: False)
    assert "cutting" in events and "keeping" not in events
    assert exits and "wf was updated" in out


def test_what_a_session_prints_while_handed_over_is_not_lost():
    asked = []

    async def go():
        sent = []

        async def emit(ev, body):
            sent.append((ev, body))

        d = Device("w", "dev", emit, overrides={"claude": "cat"})
        await d.spawn({"id": "s", "harness": "claude"})
        d.stdin("s", "caf\u00e9\n")
        assert d.quiet_seconds() < 0.5  # (the restart waits for a moment without typing)
        await asyncio.sleep(0.3)
        state = json.loads(json.dumps(await d.hand_over()))
        # What is printed while nobody reads waits for who reads next.
        d.stdin("s", "later\n")
        await asyncio.sleep(0.2)
        asked.append("".join(b["data"] for e, b in sent if e == "terminal:device:output"))
        assert not any(e == "terminal:device:exit" for e, _ in sent)
        nxt = Device("w", "dev", emit)
        nxt.take_back(state)
        await asyncio.sleep(0.3)
        asked.append("".join(b["data"] for e, b in sent if e == "terminal:device:output"))
        nxt.kill("s")
        for _ in range(50):
            if any(e == "terminal:device:exit" for e, _ in sent):
                break
            await asyncio.sleep(0.1)
        assert [e for e, _ in sent].count("terminal:device:exit") == 1

    asyncio.run(go())
    assert "caf\u00e9" in asked[0] and "later" not in asked[0]
    assert "later" in asked[1]


# --- the service -----------------------------------------------------------------

def test_the_terminal_service_runs_beside_the_agent_runner(tmp_path, monkeypatch):
    calls = []

    def run(argv, **kw):
        calls.append(argv)

        class Done:
            stdout, stderr, returncode = "", "", 0
        return Done()

    paths = supervisor.Paths(tmp_path)
    monkeypatch.setattr(supervisor, "ensure_supervisor", lambda run=None: None)
    monkeypatch.setattr(supervisor, "start_supervisord", lambda p, env, run=None: "test")
    monkeypatch.setattr(supervisor, "_wait_for_socket", lambda p, timeout=20.0: True)

    supervisor.install("laptop", tmp_path, 2, paths=paths, run=run)
    supervisor.install_program(supervisor.TERMINAL_PROGRAM,
                               supervisor.terminal_command("laptop"), tmp_path,
                               paths=paths, run=run)
    ini = paths.program_file(supervisor.TERMINAL_PROGRAM).read_text()
    assert "[program:wf-terminal]" in ini
    assert "-m workflow.cli terminal serve --exit-on-update --device laptop" in ini
    assert paths.program_file().exists()

    # Removing the terminal leaves the runner, and supervisord, in place.
    paths.socket.parent.mkdir(parents=True, exist_ok=True)
    paths.socket.touch()
    calls.clear()
    supervisor.uninstall(paths, run, name=supervisor.TERMINAL_PROGRAM)
    assert not paths.program_file(supervisor.TERMINAL_PROGRAM).exists()
    assert paths.program_file().exists()
    sub = [argv[3:] for argv in calls if str(argv[0]).endswith("supervisorctl")]
    assert sub == [["stop", "wf-terminal"], ["reread"], ["update"]]


# --- what the review of PR #48 found here too ------------------------------------

@pytest.mark.parametrize("sid", ["..", ".", "...", "/tmp/x", "a/../..", "", None])
def test_a_session_id_that_is_a_path_is_ignored(tmp_path, sid):
    """The id names the session's folder, which is deleted when it ends."""
    sessions = tmp_path / "terminal"
    sessions.mkdir()
    (tmp_path / "keep").write_text("config")
    events = []

    async def emit(ev, body):
        events.append(ev)

    async def go():
        d = Device("w", "dev", emit, sessions_dir=sessions,
                   overrides={"claude": "true"})
        await d.spawn({"id": sid, "harness": "claude"})
        await asyncio.sleep(0.2)

    asyncio.run(go())
    assert events == []
    assert (tmp_path / "keep").exists()


def test_a_dropped_connection_keeps_the_harness_and_its_output(tmp_path):
    """Output while the socket is down waits for it, instead of killing the
    reader -- and with it the harness."""
    sent, down = [], {"on": False}

    async def emit(ev, body):
        if down["on"]:
            raise ConnectionError("not a connected namespace")
        sent.append((ev, body))

    async def go():
        d = Device("w", "dev", emit,
                   overrides={"claude": "sh -c 'sleep 0.4; echo during; sleep 0.4; exit 5'"})
        await d.spawn({"id": "s1", "harness": "claude"})
        down["on"] = True
        await asyncio.sleep(1.5)       # it prints and exits while disconnected
        assert d.backlog["s1"]
        down["on"] = False
        return await d.flush()

    ended = asyncio.run(go())
    assert ended == {"s1"}
    assert "during" in output(sent)
    assert sent[-1] == ("terminal:device:exit", {"workspaceId": "w", "sessionId": "s1", "code": 5})


def test_wfs_claude_gets_the_hooks_that_keep_its_place(tmp_path, monkeypatch):
    monkeypatch.setattr("workflow.session.apply_claude_env", lambda env, *a: env)
    monkeypatch.setattr("workflow.ai_context.sculta_server", lambda *a: None)
    argv, env = claude_launch(["claude", "--resume", "c1"], tmp_path / "s", None, "/code/app", "sid-1")
    assert argv[:2] == ["claude", "--settings"] and argv[-2:] == ["--resume", "c1"]
    hooks = json.loads(Path(argv[2]).read_text())["hooks"]
    assert "SessionStart" in hooks and "Stop" in hooks
    assert env["WF_AI_SESSION_ID"] == "sid-1"


def test_wfs_claude_starts_afresh_when_the_conversation_has_no_transcript(tmp_path, monkeypatch):
    monkeypatch.setattr("workflow.session.apply_claude_env",
                        lambda env, *a: env.update({"CLAUDE_CONFIG_DIR": str(tmp_path / "account")}))
    conversation = "ab849e0c-18bb-48f4-8b0e-35cae5ba6805"
    start = lambda: claude_launch(["claude", "--resume", conversation], tmp_path / "s", None, "/code/app", "sid-1")[0]
    assert "--resume" not in start() and conversation not in start()
    (tmp_path / "account" / "projects" / "-code-app").mkdir(parents=True)
    (tmp_path / "account" / "projects" / "-code-app" / f"{conversation}.jsonl").write_text("{}")
    assert start()[-2:] == ["--resume", conversation]


def test_wfs_claude_can_build_3d_models_with_sculta(tmp_path, monkeypatch):
    monkeypatch.setattr("workflow.session.apply_claude_env", lambda env, *a: env)
    server = {"type": "stdio", "command": "/bin/npx", "args": ["-y", "-p", "sculta-3d@0.5.1", "sculta-mcp"]}
    monkeypatch.setattr("workflow.ai_context.sculta_server", lambda *a: server)
    argv, _ = claude_launch(["claude"], tmp_path / "s", NotesGraphMcp("https://ng", "w", "t"), "/code/app")
    servers = json.loads(Path(argv[argv.index("--mcp-config") + 1]).read_text())["mcpServers"]
    assert servers["sculta"] == server and "notesgraph" in servers


def test_the_gateway_is_told_where_each_session_works_now(tmp_path):
    """A shell by its process's folder; wf's own Claude by what its hooks wrote, with its conversation."""
    from workflow.ai_state import write_place
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    sent = []

    async def emit(ev, body):
        sent.append((ev, body))

    async def go():
        d = Device("w", "dev", emit, state_dir=tmp_path / "states",
                   overrides={"claude": f"sh -c 'cd {tmp_path / 'b'}; sleep 2'"})
        await d.spawn({"id": "s1", "harness": "claude", "cwd": str(tmp_path / "a")})
        await asyncio.sleep(0.5)
        await d.look_places()
        await d.look_places()  # (said once)
        d.ptys["s1"].hooked = True
        write_place(tmp_path / "states" / "s1.state", {"cwd": "/code/wt", "conversation": "conv-9"})
        await d.look_places()
        d.kill("s1")
        for _ in range(50):
            if any(e == "terminal:device:exit" for e, _ in sent):
                break
            await asyncio.sleep(0.1)
        return d

    d = asyncio.run(go())
    places = [b for e, b in sent if e == "terminal:device:place"]
    assert [p.get("cwd") for p in places] == [os.path.realpath(tmp_path / "b"), "/code/wt"]
    assert places[1]["conversation"] == "conv-9" and places[1]["sessionId"] == "s1"
    # Gone with the session.
    assert not (tmp_path / "states" / "s1.state").exists() and d.places == {}


def test_a_failed_start_leaves_no_token_behind(tmp_path, monkeypatch):
    events = []

    async def emit(ev, body):
        events.append((ev, body))

    def broken_fork():
        raise OSError("out of ptys")

    monkeypatch.setattr("workflow.deploy.terminal_serve.pty.fork", broken_fork)
    monkeypatch.setattr("workflow.session.apply_claude_env", lambda env, *a: env)
    mcp = NotesGraphMcp("https://ng", "w", "secret")
    asyncio.run(Device("w", "dev", emit, mcp=mcp, sessions_dir=tmp_path)
                .spawn({"id": "s1", "harness": "claude"}))
    assert not (tmp_path / "s1").exists()
    assert events[-1][1]["code"] == 127


def test_installing_a_program_leaves_a_running_supervisord_alone(tmp_path, monkeypatch):
    """Restarting it would restart the runner's jobs and every open terminal."""
    calls = []

    def run(argv, **kw):
        calls.append(argv)

        class Done:
            stdout, stderr, returncode = ("4242\n" if argv[-1] == "pid" else ""), "", 0
        return Done()

    import socket
    import tempfile

    # A short home, so the socket is its own and not the shared fallback.
    home = Path(tempfile.mkdtemp(dir="/tmp"))
    paths = supervisor.Paths(home)
    paths.socket.parent.mkdir(parents=True, exist_ok=True)
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(paths.socket))
    monkeypatch.setattr(supervisor, "ensure_supervisor", lambda run=None: None)
    restarted = []
    monkeypatch.setattr(supervisor, "start_supervisord",
                        lambda p, env, run=None: restarted.append(1) or "restarted")

    how = supervisor.install_program(supervisor.TERMINAL_PROGRAM,
                                     supervisor.terminal_command("laptop"), tmp_path,
                                     paths=paths, run=run)
    listener.close()
    shutil.rmtree(home)
    assert restarted == [] and "already running" in how
    assert [argv[3:] for argv in calls] == [["pid"], ["reread"], ["update"]]


def test_a_session_asked_for_while_waiting_to_restart_starts(monkeypatch):
    """An update must not keep a new shell from starting for hours."""
    monkeypatch.setattr("workflow.deploy.terminal_serve.UPDATE_POLL_SECONDS", 0.05)
    started, out = [], []

    async def go():
        def attach(sio):
            async def handler(sid, body):
                # One running, so the restart waits on it.
                return {"data": {"pending": [{"id": "s", "harness": "claude"}], "live": []}}
            return handler

        def on_started(sio):
            async def handler(sid, body):
                started.append(body["sessionId"])
                if body["sessionId"] == "s":
                    await asyncio.sleep(0.2)
                    await sio.emit("terminal:spawn",
                                   {"id": "t", "harness": "shell", "cols": 80, "rows": 24}, to=sid)
            return handler

        def got_output(sio):
            async def handler(sid, body):
                out.append((body["sessionId"], body["data"]))
            return handler

        runner, url = await start(fake_gateway(attach, {
            "terminal:device:started": on_started, "terminal:device:output": got_output}))
        await asyncio.wait_for(
            serve(url, "tok", "w", "dev", overrides={"claude": "sleep 30"}, allow_shell=True,
                  stop_when=lambda: True, drain_idle=1.0),
            15)
        await runner.cleanup()

    asyncio.run(go())
    assert started == ["s", "t"]
    assert "may be ended" in "".join(d for sid, d in out if sid == "t")

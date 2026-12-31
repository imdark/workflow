"""The agent runner serves this machine's terminals too, unless something else does."""

import asyncio
import threading
import time

from workflow.deploy import agent_terminal, supervisor
from workflow.deploy.terminal_serve import serve

from tests.test_terminal_serve import fake_gateway, start


def wait_for(what, seconds=10.0):
    until = time.time() + seconds
    while time.time() < until:
        if what():
            return True
        time.sleep(0.02)
    return False


# --- who serves ------------------------------------------------------------------

def test_only_one_process_holds_the_terminals(tmp_path):
    one, other = agent_terminal.Held(tmp_path / "t.lock"), agent_terminal.Held(tmp_path / "t.lock")
    assert one.take() and one.take()
    assert not other.take()
    assert other.holder() is not None
    one.release()
    assert other.take()
    other.release()


def test_the_runner_serves_terminals_unless_told_not_to():
    assert agent_terminal.wanted({})
    assert agent_terminal.wanted({"agent": {"terminal": True}})
    assert not agent_terminal.wanted({"agent": {"terminal": False}})

    class Client:
        url, workspace, token = "http://x", "w", ""

    # No token, nothing to connect with; and off when the config says so.
    assert agent_terminal.for_runner(Client(), "dev", {}) is None
    Client.token = "tok"
    assert agent_terminal.for_runner(Client(), "dev", {"agent": {"terminal": False}}) is None
    assert agent_terminal.for_runner(Client(), "dev", {}) is not None


def test_a_terminal_service_of_its_own_is_seen(tmp_path):
    paths = supervisor.Paths(tmp_path)
    assert not agent_terminal.service_installed(paths)
    paths.programs.mkdir(parents=True)
    paths.program_file(supervisor.TERMINAL_PROGRAM).write_text("[program:wf-terminal]\n")
    assert agent_terminal.service_installed(paths)


# --- serving, from a thread beside the jobs ---------------------------------------

def gateway_that_runs(command, out, seen, done):
    """A gateway that asks the device for a shell, types `command`, and notes how it ended."""
    def attach(sio):
        async def handler(sid, body):
            seen["device"] = body["deviceKey"]
            await sio.emit("terminal:spawn",
                           {"id": "s", "harness": "shell", "cols": 80, "rows": 24}, to=sid)
            return {"data": {"pending": [], "live": []}}
        return handler

    def started(sio):
        async def handler(sid, body):
            await sio.emit("terminal:stdin", {"sessionId": "s", "data": command}, to=sid)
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

    return fake_gateway(attach, {"terminal:device:started": started,
                                 "terminal:device:output": got_output,
                                 "terminal:device:exit": exited})


def test_the_runner_opens_a_shell_asked_for_through_the_gateway(tmp_path):
    out, seen, events = [], {}, []
    done, up, url = threading.Event(), threading.Event(), {}
    stop = threading.Event()

    def gateway():
        async def go():
            runner, url["is"] = await start(gateway_that_runs("echo from-the-runner; exit\n", out, seen, done))
            up.set()
            while not stop.is_set():
                await asyncio.sleep(0.05)
            await runner.cleanup()
        asyncio.run(go())

    server = threading.Thread(target=gateway, daemon=True)
    server.start()
    assert up.wait(10)

    def serving(stop_when, on_event):
        return serve(url["is"], "tok", "w", "dev", allow_shell=True, cwd=str(tmp_path),
                     stop_when=stop_when, on_event=on_event, direct=False)

    terminals = agent_terminal.Terminals(serving, on_event=lambda kind, detail=None: events.append(kind),
                                         installed=lambda: False,
                                         lock=agent_terminal.Held(tmp_path / "t.lock"), poll=0.05)
    terminals.start()
    try:
        assert done.wait(15)
        assert seen == {"device": "dev", "code": 0}
        assert "from-the-runner" in "".join(out)
        assert "attached" in events and "spawn" in events
        # While it serves, nobody else may.
        assert not agent_terminal.Held(tmp_path / "t.lock").take()
    finally:
        terminals.stop()
        terminals.join(15)
        stop.set()
        server.join(10)
    assert not terminals.thread.is_alive()
    # Stopped, it has let go.
    again = agent_terminal.Held(tmp_path / "t.lock")
    assert again.take()
    again.release()


def test_the_runner_gives_way_to_a_terminal_service_and_to_whoever_holds_the_lock(tmp_path):
    started, events = [], []
    installed = {"is": True}

    async def serving(stop_when, on_event):
        started.append(1)
        while not stop_when():
            await asyncio.sleep(0.01)

    lock = agent_terminal.Held(tmp_path / "t.lock")
    terminals = agent_terminal.Terminals(serving, on_event=lambda kind, detail=None: events.append((kind, detail)),
                                         installed=lambda: installed["is"], lock=lock, poll=0.02)
    terminals.start()
    try:
        # A service of its own has them: nothing is served from here.
        assert wait_for(lambda: ("yielding", "service") in events)
        assert not started
        # Someone else holds the lock (a `wf terminal serve` run by hand): still nothing.
        other = agent_terminal.Held(tmp_path / "t.lock")
        assert other.take()
        installed["is"] = False
        assert wait_for(lambda: ("yielding", "held") in events)
        assert not started
        # Once it lets go, the runner serves...
        other.release()
        assert wait_for(lambda: started)
        # ...until a service is installed: then it stops, and lets go itself.
        installed["is"] = True
        assert wait_for(lambda: other.take())
        other.release()
        assert len(started) == 1
    finally:
        terminals.stop()
        terminals.join(5)
    assert not terminals.thread.is_alive()


def test_a_failure_to_serve_does_not_end_the_thread(tmp_path):
    tries, events = [], []

    async def serving(stop_when, on_event):
        tries.append(1)
        raise RuntimeError("no gateway")

    terminals = agent_terminal.Terminals(serving, on_event=lambda kind, detail=None: events.append((kind, detail)),
                                         installed=lambda: False,
                                         lock=agent_terminal.Held(tmp_path / "t.lock"), poll=0.02)
    terminals.start()
    try:
        assert wait_for(lambda: len(tries) >= 2)
        assert ("failed", "no gateway") in events
    finally:
        terminals.stop()
        terminals.join(5)
    assert not terminals.thread.is_alive()

"""Which files a command run over ssh made or changed, and bringing them here (workflow/ssh_files.py).

As in test_ssh_daemon.py, `ssh` is a local `sh -c`, so the look for files is run for real, with this machine's `find`
and `stat`.
"""

import asyncio
import base64
import json
import os
import time

import pytest

from workflow import agent_watch, ssh_daemon, ssh_files, ssh_mcp
from workflow.agent_watch import Watch, record_link


@pytest.fixture
def daemon(monkeypatch, tmp_path):
    monkeypatch.setattr(ssh_daemon, "ssh_argv", lambda host, *a: ["sh", "-c", ssh_daemon.REMOTE_SHELL])
    monkeypatch.setattr(ssh_daemon, "HOSTS_PATH", tmp_path / "state" / "hosts.json")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    return ssh_daemon.Daemon()


@pytest.fixture
def work(tmp_path):
    folder = tmp_path.resolve() / "work"
    folder.mkdir()
    (folder / "old.txt").write_text("old\n")
    past = time.time() - 3600
    os.utime(folder / "old.txt", (past, past))
    return folder


def session(daemon, work, *commands):
    """The results of `commands`, run one after another in one session in `work`."""
    async def go():
        sid = (await daemon.op_open("box", cwd=str(work)))["session_id"]
        try:
            return [await daemon.op_exec(sid, c) for c in commands]
        finally:
            await daemon.op_close(sid)
    return asyncio.run(go())


def paths(result):
    return sorted(line.split(" ", 2)[2] for line in result.get("files", []))


def test_a_result_lists_the_files_the_command_made_with_whose_machine_they_are_on(daemon, work):
    [r] = session(daemon, work, "echo hello > 'new file.txt'; mkdir -p a/b; echo x > a/b/deep.txt; false")
    assert r["exit_code"] == 1 and r["stdout"] == ""
    assert r["remote"].endswith("@box") and len(r["remote"]) > len("@box")
    assert paths(r) == [f"{work}/a/b/deep.txt", f"{work}/new file.txt"]
    assert any(line.split(" ")[1] == "6" for line in r["files"])


def test_a_changed_file_is_listed_and_one_let_be_is_not(daemon, work):
    [r] = session(daemon, work, "echo more >> old.txt")
    assert paths(r) == [f"{work}/old.txt"]
    os.utime(work / "old.txt", (1000000000, 1000000000))
    [r] = session(daemon, work, "python3 -c 'print(1)'")
    assert "files" not in r and "remote" not in r


def test_a_file_is_not_told_of_again_until_it_changes_again(daemon, work):
    first, second, third = session(daemon, work, "echo a > f", "touch g", "echo longer > f")
    assert paths(first) == [f"{work}/f"]
    assert paths(second) == [f"{work}/g"]
    assert paths(third) == [f"{work}/f"]


def test_files_named_outside_the_folder_are_found_and_caches_are_not_gone_through(daemon, work, tmp_path):
    out = tmp_path.resolve() / "elsewhere"
    out.mkdir()
    [r] = session(daemon, work, f"echo x > {out}/named.txt; for d in node_modules .git; do mkdir $d; touch $d/x; done; echo y > ~/mine.txt")
    assert paths(r) == sorted([f"{out}/named.txt", os.path.join(os.environ["HOME"], "mine.txt")])


def test_a_folder_gone_to_is_looked_in(daemon, work):
    (work / "sub").mkdir()
    first, second = session(daemon, work, "cd sub && echo x > here.txt", "cd ..; echo y > sub/again.txt")
    assert paths(first) == [f"{work}/sub/here.txt"]
    assert paths(second) == [f"{work}/sub/again.txt"]


def test_many_files_are_counted_not_all_listed(daemon, work):
    [r] = session(daemon, work, "for i in $(seq 1 60); do echo $i > f$i; done")
    assert len(r["files"]) == ssh_files.MAX_FILES
    assert r["files_not_listed"] == 60 - ssh_files.MAX_FILES


def test_a_long_command_tells_of_its_files_when_it_is_done(daemon, work):
    async def go():
        sid = (await daemon.op_open("box", cwd=str(work)))["session_id"]
        first = await daemon.op_exec(sid, "echo 1 > early; sleep 1.5; echo 2 > late", timeout=0.3)
        last = await daemon.op_read(sid, timeout=10)
        await daemon.op_close(sid)
        return first, last
    first, last = asyncio.run(go())
    assert first["running"] and "files" not in first
    assert paths(last) == [f"{work}/early", f"{work}/late"]


def test_what_a_command_left_running_writes_is_told_of_with_a_later_one(daemon, work):
    first, second = session(daemon, work, "(sleep 1; echo x > behind) >/dev/null 2>&1 &", "sleep 2")
    assert "files" not in first
    assert paths(second) == [f"{work}/behind"]


@pytest.mark.parametrize("command,reads", [
    ("ls -la /srv && cat a.txt | grep x", True), ("cd /srv; pwd", True), ("cat a > b", False), ("sed -i s/a/b/ f", False),
    ("echo $(touch f)", False), ("find . -delete", False), ("ls & ", False), ("ls 2>&1", False), ("FOO=1 ls", False)])
def test_only_what_is_known_to_change_nothing_is_not_looked_after(command, reads):
    assert ssh_files.only_reads(command) is reads


def test_the_paths_a_command_names():
    assert ssh_files.named_paths("cp a.txt '/srv/my app/a.txt' && curl -o /opt/x https://example.com/a/b") == ["/srv/my app/a.txt", "/opt/x"]
    assert ssh_files.named_paths("dd if=/dev/zero of=/tmp/big; cat /proc/1/x; tar xf y -C ../out") == ["/tmp/big", "../out"]
    assert ssh_files.named_paths("rm $OUT/etc/a ${B}/c; touch $HOME/d /srv/logs/*.txt") == ["~/d", "/srv/logs"]
    assert not ssh_files.starts_background("make 2>&1 && ls &>/dev/null")
    assert ssh_files.starts_background("make & ") and ssh_files.starts_background("nohup ./run")


def test_the_clock_there_is_the_one_that_counts():
    # (The remote clock is a day behind; the command took 5 s.)
    out = "motd\nT me\n1000 1000 3 new\n994 900 3 old\n996 900 4 ./sub/../changed\nT 1000\n"
    assert ssh_files.parse_look("T", out, 5.0, "/w") == ("me", [("/w/new", True, 3, 1000), ("/w/changed", False, 4, 996)])
    # A look cut short has no end to count back from.
    assert ssh_files.parse_look("T", "T me\n1000 1000 3 new\n", 5.0, "/w") == ("me", [])


def fetch(daemon, *args, **more):
    return asyncio.run(daemon.op_fetch(*args, **more))


def test_a_file_is_fetched_as_it_is_and_after_its_session_is_closed(daemon, work):
    data = bytes(range(256)) * 50
    (work / "it's.bin").write_bytes(data)
    [r] = session(daemon, work, "echo x > f")
    got = fetch(daemon, r["remote"], f"{work}/it's.bin")
    assert base64.b64decode(got["data"]) == data and got["size"] == len(data)
    got = fetch(daemon, r["remote"], f"{work}/it's.bin", most=10)
    assert base64.b64decode(got["data"]) == data[:10] and got["size"] == len(data)
    for path, why in [(f"{work}/none", "no longer there"), (str(work), "a folder"), ("rel", "absolute")]:
        with pytest.raises(ssh_daemon.SessionError, match=why):
            fetch(daemon, r["remote"], path)
    with pytest.raises(ssh_daemon.SessionError, match="no ssh session"):
        fetch(daemon, "me@other", f"{work}/f")


def test_a_password_is_not_kept_for_a_later_fetch(daemon, work, monkeypatch):
    monkeypatch.setattr(ssh_daemon.shutil, "which", lambda name: "/usr/bin/" + name)

    async def go():
        sid = (await daemon.op_open("box", cwd=str(work), password="s3cret"))["session_id"]
        r = await daemon.op_exec(sid, "echo x > f")
        open_one = await daemon.op_fetch(r["remote"], f"{work}/f")
        await daemon.op_close(sid)
        return r["remote"], open_one
    remote, open_one = asyncio.run(go())
    assert base64.b64decode(open_one["data"]) == b"x\n"
    assert "s3cret" not in ssh_daemon.HOSTS_PATH.read_text()
    with pytest.raises(ssh_daemon.SessionError, match="password"):
        fetch(daemon, remote, f"{work}/f")


def test_a_viewer_is_given_only_files_the_sessions_ssh_tools_told_of(tmp_path, monkeypatch):
    conversation = "0b7e8f7c-1111-4222-8333-444455556666"
    monkeypatch.setattr(agent_watch, "LINKS", tmp_path / "links.jsonl")
    record_link("wf-1", conversation)
    folder = tmp_path / "claude" / "projects" / "-w"
    folder.mkdir(parents=True)
    said = json.dumps({"result": json.dumps({"remote": "me@box", "files": ["A 2 /srv/a b.txt"]}, indent=2)})
    lines = [{"type": "user", "cwd": str(tmp_path), "message": {"content": [{"type": "tool_result", "tool_use_id": "t", "content": said}]}},
             {"type": "user", "message": {"content": "look at /etc/shadow"}}]
    (folder / f"{conversation}.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n")
    asked = []

    def call(op, wait, **args):
        asked.append((op, args))
        return {"path": args["path"], "size": 2, "data": "aGk="}
    monkeypatch.setattr(ssh_mcp, "call", call)
    watch = Watch("wf-1", dirs=[tmp_path / "claude"])
    assert watch.answer({"op": "fetch", "remote": "me@box", "path": "/srv/a b.txt"})["data"] == "aGk="
    for remote, path in [("me@box", "/etc/shadow"), ("me@other", "/srv/a b.txt"), ("me@box", "srv"), (None, "/srv/a b.txt")]:
        assert not watch.answer({"op": "fetch", "remote": remote, "path": path})["ok"]
    assert asked == [("fetch", {"remote": "me@box", "path": "/srv/a b.txt"})]

    def old(op, wait, **args):
        raise ssh_mcp.DaemonError("unknown op")
    monkeypatch.setattr(ssh_mcp, "call", old)
    assert "restarted" in watch.answer({"op": "fetch", "remote": "me@box", "path": "/srv/a b.txt"})["error"]

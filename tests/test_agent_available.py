"""Tests for the "Available here" block that ends a run's system prompt."""

import json
import os
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from workflow.deploy import available, job_exec, profile_automation as pa
from workflow.deploy.jobs import Job, JobClient, run_job

# Stands in for Claude: writes down the system prompt it was given.
ECHO = [sys.executable, "-c", "import sys; open('prompt.txt', 'w').write(sys.argv[2])",
        "--append-system-prompt", "Be the agent.\n"]


@pytest.fixture
def notes():
    """NotesGraph's MCP endpoint; `tools` None makes it fail."""
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            server.asked.append(self.headers["Authorization"])
            body = json.dumps({"result": {"tools": [{"name": t} for t in server.tools or []]}}).encode()
            self.send_response(200 if server.tools is not None else 500)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                for i in range(len(body)):
                    self.wfile.write(body[i:i + 1])
                    time.sleep(server.pause)
            except OSError:
                pass  # The reader gave up.

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.tools, server.asked, server.pause = [], [], 0
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def url_of(server):
    return f"http://127.0.0.1:{server.server_port}"


def told(job_dir, known, server=None, env=None, **spec):
    """(the prompt the agent got, the transcript) of a run of `known`."""
    servers = {"notesgraph": {"url": url_of(server), "headers": {"Authorization": "Bearer pat"}}} if server else {}
    (job_dir / "mcp.json").write_text(json.dumps({"mcpServers": {**servers, "run": {}}}))
    (job_dir / "cmd.json").write_text(json.dumps({
        "argv": ECHO, "provider": "x", "env": env or {}, "cwd": str(job_dir), "available": known, **spec}))
    assert job_exec.run(job_dir, out=open(os.devnull, "w")) == 0
    return (job_dir / "prompt.txt").read_text(), (job_dir / "log.txt").read_text()


def rows(prompt):
    return [line for line in prompt.split("## Available here")[1].splitlines() if line.startswith("- ")]


def test_the_block_lists_everything_after_the_prompt(tmp_path, notes):
    notes.tools = ["search", "automation_title_notes", "automation_run_status"]
    prompt, log = told(tmp_path, available.facts({
        "automation": {"tools": [{"name": "render"}],
                       "requires": [{"command": "sh", "for": "running scripts"},
                                    {"command": "no-such-1", "also": ["no-such-2"], "for": "recording\nterminals"}]},
        "surroundings": {
            "device": {"key": "mac", "name": "Work\nlaptop"},
            "commands": [{"command": "no-such-3", "skills": ["pdf", "forms"]}],
            "secrets": [{"name": "SET_KEY", "skills": ["pdf"], "saved": False},
                        {"name": "PDF_KEY", "skills": ["pdf"], "saved": True},
                        {"name": "FORM_KEY", "skills": ["forms"], "saved": None}]},
    }, with_tools=True), notes, env={"SET_KEY": "the-value"})

    assert prompt.startswith("Be the agent.\n\n## Available here\n")
    assert rows(prompt) == [
        "- Device: Work laptop (mac)",
        "- Command-line tools: sh present; no-such-1 MISSING (recording terminals); "
        "no-such-2 MISSING (recording terminals); no-such-3 MISSING (skill pdf, forms)",
        "- MCP servers: notesgraph (3 tools), run",
        "- This agent's own commands: mcp__automation__render",
        "- Workspace automations you can start: mcp__notesgraph__automation_title_notes",
        "- Secrets your skills read: SET_KEY set (pdf); PDF_KEY NOT SET (pdf): saved in the workspace, "
        "but agent runs are not given workspace secrets; FORM_KEY NOT SET (forms)"]
    assert "  Missing here: no-such-1, no-such-2, no-such-3, PDF_KEY (not set), FORM_KEY (not set)\n" in log
    assert "the-value" not in prompt + log
    assert notes.asked == ["Bearer pat"]


def test_a_tool_setup_installs_is_present(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    monkeypatch.setenv("PATH", f"{bin_dir}:{os.environ['PATH']}")
    prompt, log = told(
        tmp_path, {"requires": [{"command": "setup-made", "for": "x"}]},
        automation={"setup": [{"name": "tools", "run": f"printf '#!/bin/sh\\n' > {bin_dir}/setup-made; "
                                                       f"chmod +x {bin_dir}/setup-made"}],
                    "values": {}, "env": pa.shell_env("j", tmp_path)})
    assert "- Command-line tools: setup-made present" in rows(prompt)
    assert "Missing here" not in log


@pytest.mark.parametrize("surroundings", [None, "odd", {"device": 3, "commands": [1, {}], "secrets": {"a": 1}}])
def test_a_run_starts_when_nothing_can_be_read(tmp_path, notes, surroundings):
    notes.tools = None
    prompt, _ = told(tmp_path, {"surroundings": surroundings}, notes)
    assert "- MCP servers: notesgraph (its tool list could not be read), run" in rows(prompt)


def test_a_check_that_breaks_does_not_stop_the_run(tmp_path, monkeypatch):
    def broken(*a):
        raise RuntimeError("no luck")
    monkeypatch.setattr(available, "look", broken)
    prompt, log = told(tmp_path, {})
    assert prompt == "Be the agent.\n"
    assert "Could not check what is available here: no luck" in log


def test_a_run_going_on_after_a_suspension_gets_the_block_but_no_second_line(tmp_path):
    prompt, log = told(tmp_path, {"requires": [{"command": "no-such-1", "for": "x"}]},
                       before={"steps": 1}, resumed=True)
    assert "no-such-1 MISSING (x)" in prompt and "Missing here" not in log


def test_a_slow_tool_list_is_given_up_on(notes):
    notes.tools, notes.pause = ["search"], 0.1  # Each read is quick, the whole is not.
    started = time.monotonic()
    assert available.list_notes_tools({"url": url_of(notes)}, timeout=0.5) is None
    assert time.monotonic() - started < 2


def make(folder, name, body):
    (folder / name).write_text(f"#!/bin/sh\n{body}\n")
    (folder / name).chmod(0o755)


def test_a_stop_during_the_check_does_not_start_the_agent(tmp_path):
    asked = tmp_path / "asked"
    make(tmp_path, "slowtool", f"echo $$ > {asked}; exec sleep 30")
    (tmp_path / "mcp.json").write_text('{"mcpServers": {}}')
    (tmp_path / "cmd.json").write_text(json.dumps({
        "argv": ECHO, "provider": "x", "env": {}, "cwd": str(tmp_path),
        "available": {"requires": [{"command": "slowtool", "minVersion": "1.0", "for": "x"}]}}))
    job = subprocess.Popen([sys.executable, "-m", "workflow.deploy.job_exec", str(tmp_path)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}"})
    deadline = time.monotonic() + 10
    while not asked.exists() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert asked.exists()
    job.send_signal(signal.SIGTERM)
    assert job.wait(timeout=15) == 143
    assert not (tmp_path / "prompt.txt").exists() and not (tmp_path / "exit_code").exists()


def test_an_old_version_or_one_that_cannot_be_read_is_too_old(tmp_path):
    for name, says in (("old", "old version 1.9.3"), ("new", "new version 1.10.0"), ("mute", "hello")):
        make(tmp_path, name, f"echo '{says}'")
    tools = available.probe_tools([{"command": c, "minVersion": "1.10", "for": "x"} for c in ("old", "new", "mute")],
                                  [], {"PATH": f"{tmp_path}:{os.environ['PATH']}"})
    assert [t.get("too_old") for t in tools] == [("1.9.3", "1.10"), None, (None, "1.10")]
    assert available.at_least("1.10", "1.9") and available.at_least("2", "2.0")
    assert not available.at_least("1.9.9", "2")


def test_a_version_is_asked_for_without_the_runs_secrets(tmp_path):
    make(tmp_path, "nosy", f"echo \"got ${{PDF_KEY:-nothing}}\" > {tmp_path}/got; echo 1.0")
    available.probe_tools([{"command": "nosy", "minVersion": "1.0", "for": "x"}], [],
                          {"PATH": f"{tmp_path}:{os.environ['PATH']}", "PDF_KEY": "the-value"})
    assert (tmp_path / "got").read_text() == "got nothing\n"


def test_a_skills_command_is_looked_up_not_run_and_an_odd_name_never_reaches_the_shell(tmp_path):
    ran = tmp_path / "ran"
    make(tmp_path, "pdftool", f"touch {ran}")
    tools = available.probe_tools(None, [{"command": "pdftool", "skills": ["pdf"]},
                                         {"command": f"x; touch {ran}", "skills": ["bad"]},
                                         {"command": "sh\n", "skills": ["bad"]}],
                                  {"PATH": f"{tmp_path}:{os.environ['PATH']}"})
    assert [(t["command"], t["present"]) for t in tools] == [("pdftool", True)]
    assert not ran.exists()


def test_a_lookup_that_fails_does_not_call_tools_missing(monkeypatch):
    monkeypatch.setattr(available, "run_command", lambda *a: (None, "", True))
    here = {"device": None, "servers": [], "notes_tools": None, "profile_tools": [], "secrets": [],
            "tools": available.probe_tools([{"command": "sh", "for": "x"}], [], {})}
    assert "sh could not be checked (x)" in available.block(here)
    assert available.missing_line(here) is None


def test_run_job_hands_over_what_the_profile_says(tmp_path, monkeypatch):
    monkeypatch.setattr("workflow.deploy.jobs.JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr("workflow.deploy.jobs._watch", lambda *a: {"result": "", "steps": 1, "session": None})
    monkeypatch.setattr("workflow.deploy.jobs.load_agent_rules", lambda *a: "")
    monkeypatch.setattr(pa, "CACHE_DIR", tmp_path / "cache")
    around = {"device": {"key": "mac"}, "commands": [], "secrets": []}
    needs = [{"command": "ffmpeg", "for": "video"}]
    job = Job.from_payload({
        "id": "job-1", "agentId": "a", "agentName": "editor", "instructions": "go", "context": "",
        "model": "video-editor",
        "profile": {"systemPrompt": "Edit.", "surroundings": around,
                    "automation": {"requires": needs, "tools": [{"name": "render", "run": "true"}]}}})
    run_job(job, config={}, use_tmux=False, client=JobClient(url="http://x", workspace="w", token="t"), cwd=tmp_path)
    spec = json.loads((tmp_path / "jobs" / "job-1" / "cmd.json").read_text())
    assert spec["available"] == {"surroundings": around, "requires": needs, "tools": ["render"]}

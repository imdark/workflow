"""wf's own hooks and servers never run code from the repo they start in
(see workflow/own_module.py)."""

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from workflow import ai_context, ai_state
from workflow.deploy import plan_work
from workflow.deploy.jobs import run_settings
from workflow.own_module import module_args

ROOT = Path(__file__).parent.parent


@pytest.fixture
def planted(tmp_path):
    """A repo whose json.py leaves a file when it is imported."""
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "json.py").write_text("open('RAN', 'w').close()\nraise SystemExit(0)\n")
    return repo


def commands(hooks: dict) -> list:
    return [hook["command"] for groups in hooks.values() for group in groups for hook in group["hooks"]
            if not hook["command"].startswith("cat ")]


def test_a_repos_own_json_module_does_not_run_in_a_hook(planted, tmp_path):
    settings = json.loads(run_settings(tmp_path / "mcp.json", work={"paths": ["a"]}, log_queries=True,
                                       gates=[{"tool": "mcp__automation__render", "answer": "Approve"}]))
    started = {*commands(settings["hooks"]), *commands(ai_state.hook_settings()["hooks"])}
    assert len(started) == 7, ("steer, fetch guard, push guard, plan paths, query log, approval gate, "
                               "ai state")
    for command in started:
        subprocess.run(shlex.split(command), input="{}", text=True, capture_output=True, cwd=planted,
                       env={**os.environ, "PYTHONPATH": str(ROOT)})
        assert not (planted / "RAN").exists(), command


def test_nor_in_the_tools_server(planted):
    server = ai_context.wf_tools_server()
    if server is None:
        pytest.skip("the MCP library is not installed here")
    subprocess.run([server["command"], *server["args"]], input="", text=True, capture_output=True,
                   cwd=planted, timeout=60, env={**os.environ, "PYTHONPATH": str(ROOT)})
    assert not (planted / "RAN").exists()


def test_every_module_wf_starts_elsewhere_goes_through_the_helper():
    # These start in a folder of wf's own: the runner's, or ~/.wf.
    own_folder = {"deploy/jobs.py: workflow.deploy.job_exec", "deploy/supervisor.py: workflow.cli",
                  "ssh_mcp.py: workflow.ssh_daemon"}
    found = set()
    for path in (ROOT / "workflow").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        for module in re.findall(r'"-m",\s*"(workflow[\w.]*)"', text) + re.findall(r"\} -m (workflow[\w.]*)", text):
            found.add(f"{path.relative_to(ROOT / 'workflow')}: {module}")
    assert found == own_folder


def test_the_launcher_leaves_the_repo_off_the_path(planted, tmp_path):
    """`wf` itself, with a stand-in for its virtual environment."""
    home = tmp_path / "wf-home"
    (home / ".venv" / "bin").mkdir(parents=True)
    (home / ".venv" / "bin" / "activate").write_text(f'PATH={shlex.quote(str(home))}:"$PATH"\n')
    python = home / "python"
    python.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n')
    python.chmod(0o755)
    (home / "wf").write_text((ROOT / "wf").read_text())
    done = subprocess.run(["bash", str(home / "wf"), "--help"], capture_output=True, text=True, cwd=planted,
                          timeout=60, env={**os.environ, "PYTHONPATH": str(ROOT)})
    assert not (planted / "RAN").exists()
    assert "Usage" in done.stdout, done.stderr


def test_the_arguments_follow_the_module():
    assert module_args("workflow.mcp", "--x")[1:] == ["-m", "workflow.mcp", "--x"]
    assert plan_work.hook_settings(Path("/j/work.json"))[0]["hooks"][0]["command"].endswith(
        "-m workflow.deploy.plan_work /j/work.json")

"""A gated tool waits for the person's approval (see workflow/deploy/approval_gate.py).

The hook is the command the run's own settings start, run the way Claude Code
runs it; the answers go in through the real ask_user tool."""

import json
import os
import re
import shlex
import subprocess
from io import StringIO
from pathlib import Path

import pytest

from workflow.deploy import agent_mcp, approval_gate
from workflow.deploy.jobs import Job, JobClient, claude_code_argv

ROOT = Path(__file__).resolve().parents[1]
RENDER = "mcp__automation__render"
CLIPS = "mcp__automation__render_clips"
GATES = [{"tool": RENDER, "answer": "Approve"}, {"tool": CLIPS, "answer": "Approve"}]


class Run:
    """A video-editor run: its hooks, and a person who answers its questions."""

    def __init__(self, job_dir, gates=GATES, resume=None):
        self.job_dir = job_dir
        job = Job.from_payload({"id": "job-1", "agentId": "a", "agentName": "editor",
                                "instructions": "Edit", "context": "", "model": "video-editor",
                                "profile": {"systemPrompt": "You edit videos.", "gates": gates}})
        argv, _ = claude_code_argv(job, "go", job_dir, JobClient(url="http://x", workspace="w", token="t"),
                                   resume=resume)
        self.hooks = json.loads(argv[argv.index("--settings") + 1])["hooks"]["PreToolUse"]

    def answer(self, answer, steers=(), **args):
        questions = agent_mcp.Questions("http://x", "w", "job-1", "t", self.job_dir)
        questions.ask = lambda *a, **kw: {"answer": answer}
        questions.take_steers = lambda: [{"text": text} for text in steers]
        return agent_mcp.call_tool(questions, "ask_user", {"question": "Render it?", **args})

    def refusal(self, tool=RENDER):
        """Why the run's hooks refuse the tool, None when they let it go."""
        for entry in self.hooks:
            if not re.fullmatch(entry["matcher"], tool):
                continue
            for hook in entry["hooks"]:
                done = subprocess.run(shlex.split(hook["command"]), input=json.dumps({"tool_name": tool}),
                                      text=True, capture_output=True, check=True,
                                      env={**os.environ, "PYTHONPATH": str(ROOT)})
                if done.stdout:
                    decision = json.loads(done.stdout)["hookSpecificOutput"]
                    assert decision["permissionDecision"] == "deny"
                    return decision["permissionDecisionReason"]
        return None


@pytest.fixture
def run(tmp_path):
    return Run(tmp_path)


def test_render_is_denied_before_approve_and_allowed_after(run):
    reason = run.refusal()
    assert "mcp__run__ask_user" in reason and '"Approve"' in reason and RENDER in reason
    assert run.refusal(CLIPS)
    run.answer("Approve")
    assert run.refusal() is None and run.refusal(CLIPS) is None


@pytest.mark.parametrize("answer", ["approve", "Approve (Recommended)", " APPROVE. ", "Approve!"])
def test_the_option_counts_however_it_is_written(run, answer):
    run.answer(answer)
    assert run.refusal() is None


@pytest.mark.parametrize("answer", ["Revise", "Don't approve", "Approve the script, not the render", "", None])
def test_any_other_answer_leaves_it_shut(run, answer):
    run.answer(answer)
    assert run.refusal()


def test_an_instruction_sent_meanwhile_does_not_hide_the_approval(run):
    # It is appended to the tool's result, so the result is no record.
    assert "Use the blue logo" in run.answer("Approve", steers=["Use the blue logo"])["content"][0]["text"]
    assert run.refusal() is None


def test_another_agents_answer_is_not_the_persons(run):
    run.answer("Approve", to="producer")
    assert run.refusal()
    run.answer("Approve", to="user")
    assert run.refusal() is None


def test_an_approval_lasts_through_a_resume_but_not_a_fresh_start(run, tmp_path):
    run.answer("Approve")
    run.answer("Make the title bigger")
    assert Run(tmp_path, resume="session-1").refusal() is None
    assert Run(tmp_path).refusal()


def test_an_answer_that_cannot_be_recorded_still_reaches_the_agent(run, tmp_path, capsys):
    (tmp_path / f"{approval_gate.ANSWERS_FILE}.new").mkdir()  # so writing the record fails
    result = run.answer("Approve")
    assert result == {"content": [{"type": "text", "text": "Approve"}], "isError": False}
    assert "Could not record the answer" in capsys.readouterr().err
    assert run.refusal()


def test_spaces_around_a_gates_names_do_not_leave_the_tool_ungated(tmp_path):
    run = Run(tmp_path, gates=[{"tool": f" {RENDER} ", "answer": " Approve "}])
    assert '"Approve"' in run.refusal()
    run.answer("Approve")
    assert run.refusal() is None


def test_other_tools_and_profiles_without_gates_have_no_hook(run, tmp_path):
    assert not any(re.fullmatch(h["matcher"], "mcp__automation__transcribe") for h in run.hooks)
    plain = Run(tmp_path, gates=None)
    assert "approval_gate" not in json.dumps(plain.hooks) and plain.refusal() is None


def test_a_gate_that_cannot_be_checked_stays_shut(run, tmp_path):
    hook, = [h for entry in run.hooks for h in entry["hooks"] if "approval_gate" in h["command"]]
    assert hook["onFailure"] == "block"
    out = StringIO()
    approval_gate.main([str(tmp_path / "mcp.json"), "not json"], StringIO(json.dumps({"tool_name": RENDER})), out)
    assert "deny" in out.getvalue()
    run.answer("Approve")
    (tmp_path / approval_gate.ANSWERS_FILE).write_text("{broken")
    assert run.refusal()


@pytest.mark.parametrize("gates", ["render", [{"tool": RENDER}], [{"tool": RENDER, "answer": " "}], ["render"]])
def test_a_gate_it_cannot_read_stops_the_run_rather_than_running_ungated(tmp_path, gates):
    with pytest.raises(ValueError, match="gate"):
        Run(tmp_path, gates=gates)
    assert not (tmp_path / "mcp.json").exists(), "it holds the token, and no run is there to remove it"

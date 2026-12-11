"""wf plan: start a NotesGraph plan run, see how it stands, answer its gates."""
import json

import pytest
from typer.testing import CliRunner

from workflow import cli_plan, plans
from workflow.agent_runs import RunsError


def step(id, status="pending", kind="agent", **over):
    return {"id": id, "kind": kind, "role": None if kind == "gate" else "builder", "needs": [],
            "status": status, "attempt": 1, "jobId": None, "output": None, "error": None,
            "branch": None, **over}


def run(id="aaaa1111-0000", status="waiting", steps=None, **over):
    return {"id": id, "name": "Software factory", "status": status, "error": None,
            "goal": "Invoice reminders\nwith details", "deviceKey": "cloud", "skipped": [],
            "steps": steps if steps is not None else [
                step("spec", "done", output="## Story\n\nThe spec."),
                step("approve", "waiting", kind="gate", question="Build it?",
                     options=["Approve", "Change the spec", "Stop"], shows=["spec"]),
                step("build", branch=None)], **over}


class Client:
    workspace = "ws1"

    def __init__(self, runs=()):
        self.runs, self.calls = list(runs), []

    def _request(self, method, path, payload=None):
        self.calls.append((method, path, payload))
        if path.endswith("/templates"):
            return {"templates": [{"id": "software-factory", "name": "Software factory",
                                   "description": "Researcher, story writer and planner."}]}
        if path.endswith("/check"):
            return ({"ok": True, "plan": {"name": "P", "steps": [1, 2], "roles": {"r": {}}}}
                    if "name:" in payload["plan"] else {"ok": False, "error": "The plan has no name"})
        if method == "POST" and path.endswith("/runs"):
            return {"run": run("new00000-1", "running")}
        if path.endswith("/runs/waiting"):
            return {"runs": [r for r in self.runs if r["status"] == "waiting"]}
        if "/runs?" in path:
            return {"runs": self.runs}
        found = next(r for r in self.runs if f"/runs/{r['id']}" in path)
        return {"run": found}


def test_a_run_is_started_with_the_repo_and_its_lanes():
    client = Client()
    lanes = {"backend": ["server/**"]}
    started = plans.start_plan("Invoice reminders", "cloud", client, template="software-factory",
                               lanes=lanes, repo="notes-graph")
    assert started["id"] == "new00000-1"
    method, path, body = client.calls[-1]
    assert (method, path) == ("POST", "/api/plans/workspaces/ws1/runs")
    assert body == {"goal": "Invoice reminders\n\n#repo:notes-graph", "deviceKey": "cloud",
                    "template": "software-factory", "lanes": lanes}
    # A task that already names its repo keeps it.
    plans.start_plan("Fix it #repo:workflow", "laptop", client, note="doc9", repo="notes-graph")
    assert client.calls[-1][2] == {"goal": "Fix it #repo:workflow", "deviceKey": "laptop",
                                   "planDocId": "doc9"}
    for wrong in ({}, {"template": "a", "note": "b"}):
        with pytest.raises(RunsError, match="Say which plan"):
            plans.start_plan("x", "cloud", client, **wrong)


def test_a_repos_lanes_are_read_from_its_wf_folder(tmp_path):
    assert plans.repo_lanes(None) is None
    assert plans.repo_lanes(tmp_path) is None
    (tmp_path / ".wf").mkdir()
    file = tmp_path / ".wf" / "lanes.yml"
    file.write_text("backend:\n  - server/**\nfrontend: web/**\n")
    assert plans.repo_lanes(tmp_path) == {"backend": ["server/**"], "frontend": ["web/**"]}
    file.write_text("lanes:\n  backend: [server/**]\n")
    assert plans.repo_lanes(tmp_path) == {"backend": ["server/**"]}
    for bad in ("- a\n- b\n", "backend: 3\n", "backend: []\n", "a: [b\n"):
        file.write_text(bad)
        with pytest.raises(RunsError):
            plans.repo_lanes(tmp_path)


def test_a_gate_is_answered_by_its_options_text_start_or_number():
    client = Client([run()])
    plans.answer_gate("aaaa1111-0000", "approve", client)
    assert client.calls[-1] == ("POST", "/api/plans/workspaces/ws1/runs/aaaa1111-0000/steps/approve/answer",
                                {"option": "Approve"})
    plans.answer_gate("aaaa1111-0000", "2", client, text="Shorter.")
    assert client.calls[-1][2] == {"option": "Change the spec", "text": "Shorter."}
    plans.answer_gate("aaaa1111-0000", "sto", client, step="approve")
    assert client.calls[-1][2] == {"option": "Stop"}
    with pytest.raises(RunsError, match="not one of the options: Approve, Change the spec, Stop"):
        plans.answer_gate("aaaa1111-0000", "maybe", client)
    with pytest.raises(RunsError, match="not waiting at the gate ship"):
        plans.answer_gate("aaaa1111-0000", "Approve", client, step="ship")
    client.runs = [run(status="running", steps=[step("spec", "running")])]
    with pytest.raises(RunsError, match="not waiting at a gate \\(it is running\\)"):
        plans.answer_gate("aaaa1111-0000", "Approve", client)


def test_a_run_is_found_by_the_start_of_its_id_or_as_the_newest():
    client = Client([run("aaaa1111-0000"), run("aaab2222-0000", "running"), run("cccc3333-0000", "done")])
    assert plans.resolve_run("cccc", client) == "cccc3333-0000"
    assert plans.resolve_run(None, client) == "aaaa1111-0000"
    assert plans.resolve_run(None, client, waiting=True) == "aaaa1111-0000"
    assert plans.resolve_run("zzzz-not-recent", client) == "zzzz-not-recent"
    with pytest.raises(RunsError, match="start of 2 plan runs"):
        plans.resolve_run("aaa", client)
    with pytest.raises(RunsError, match="No plan run is waiting"):
        plans.resolve_run(None, Client([run(status="done")]), waiting=True)


def test_a_run_prints_its_steps_and_what_its_gate_asks():
    text = plans.format_run(run(skipped=["build-frontend"], steps=[
        step("spec", "done", output="## Story\n\nThe spec.", attempt=2),
        step("build", "done", branch="plan/aaaa1111/build"),
        step("verify", "failed", error="Still failing after 2 rounds\nmore", rounds=2, maxRounds=2),
        step("approve", "waiting", kind="gate", question="Build it?",
             options=["Approve", "Stop"], shows=["spec"])]))
    assert text.splitlines()[0] == "Software factory  aaaa1111  waiting"
    assert "  Invoice reminders" in text
    assert "✓ spec" in text and "attempt 2" in text
    assert "plan/aaaa1111/build" in text
    assert "sent work back 2/2" in text and "✗ Still failing after 2 rounds" in text
    assert "? approve" in text and "you" in text
    assert "      Build it?\n        1. Approve\n        2. Stop" in text
    assert "Read first: spec (wf plan status aaaa1111 --documents)" in text
    assert "Not run, nothing to do: build-frontend" in text
    assert "The spec." not in text
    assert "      The spec." in plans.format_run(run(), documents=True)
    assert plans.format_runs([run()]) == "aaaa1111  waiting  1/3  Software factory: Invoice reminders"
    assert plans.format_runs([]) == "No plan runs."


def test_the_commands(monkeypatch, tmp_path):
    client = Client([run()])
    monkeypatch.setattr(plans, "client_from_config", lambda: client)
    monkeypatch.setattr(plans, "repo_root", lambda cwd=None: tmp_path)
    (tmp_path / ".wf").mkdir()
    (tmp_path / ".wf" / "lanes.yml").write_text("backend: [server/**]\n")
    runner = CliRunner()

    assert "software-factory" in runner.invoke(cli_plan.plan_app, ["templates"]).output

    r = runner.invoke(cli_plan.plan_app, ["start", "Invoice reminders"])
    assert r.exit_code == 0, r.output
    assert client.calls[-1][2] == {"goal": f"Invoice reminders\n\n#repo:{tmp_path.name}", "deviceKey": "cloud",
                                   "template": "software-factory", "lanes": {"backend": ["server/**"]}}
    assert "wf plan status new00000" in r.output
    plan_file = tmp_path / "plan.yml"
    plan_file.write_text("name: P\n")
    runner.invoke(cli_plan.plan_app, ["start", "x", "--file", str(plan_file), "--device", "laptop", "--no-lanes"])
    assert client.calls[-1][2] == {"goal": f"x\n\n#repo:{tmp_path.name}", "deviceKey": "laptop", "plan": "name: P\n"}

    assert "aaaa1111  waiting" in runner.invoke(cli_plan.plan_app, ["status"]).output
    r = runner.invoke(cli_plan.plan_app, ["status", "aaaa", "--json"])
    assert json.loads(r.output)["id"] == "aaaa1111-0000"

    r = runner.invoke(cli_plan.plan_app, ["answer", "Change the spec", "-m", "Shorter."])
    assert r.exit_code == 0, r.output
    assert client.calls[-1][1].endswith("/runs/aaaa1111-0000/steps/approve/answer")
    assert client.calls[-1][2] == {"option": "Change the spec", "text": "Shorter."}
    assert runner.invoke(cli_plan.plan_app, ["answer", "nope"]).exit_code == 2

    runner.invoke(cli_plan.plan_app, ["stop", "aaaa"])
    assert client.calls[-1][:2] == ("POST", "/api/plans/workspaces/ws1/runs/aaaa1111-0000/stop")

    assert runner.invoke(cli_plan.plan_app, ["check", str(plan_file)]).output.startswith("✓ P: 2 steps, 1 roles")
    plan_file.write_text("roles: {}\n")
    r = runner.invoke(cli_plan.plan_app, ["check", str(plan_file)])
    assert r.exit_code == 1

    def no_workspace():
        raise RunsError("No NotesGraph workspace configured.")
    monkeypatch.setattr(plans, "client_from_config", no_workspace)
    assert runner.invoke(cli_plan.plan_app, ["status"]).exit_code == 2

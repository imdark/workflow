"""NotesGraph plans from the command line: several agents on one task.

A plan (NotesGraph's docs/reference/plans.md) names roles and steps; the
server's conductor runs it, one agent run per step, stopping at each gate
for the person who started it. These start one, show how it stands, answer
a gate and stop it:

    start_plan   start a run of a template, a plan note or a plan file
    plan_runs    recent runs, or the ones waiting at a gate
    plan_run     one run with its steps
    answer_gate  pick a gate's option
    stop_plan    stop a run

A repo's lanes (the parts of it each building role may change) live in its
`.wf/lanes.yml`, a mapping of lane name to path globs. `start_plan` sends
them with the run, where they replace the plan's lanes of the same name.
"""
from __future__ import annotations

import subprocess
from pathlib import Path
from typing import List, Optional

from workflow.agent_runs import RunsError, client_from_config

LANES_FILE = Path(".wf") / "lanes.yml"

STEP_MARKS = {"done": "✓", "failed": "✗", "running": "…", "waiting": "?", "pending": "·"}


def _base(client) -> str:
    return f"/api/plans/workspaces/{client.workspace}"


def repo_root(cwd: Optional[Path] = None) -> Optional[Path]:
    """The top folder of the git repo `cwd` is in, or None outside one."""
    try:
        proc = subprocess.run(["git", "-C", str(cwd or Path.cwd()), "rev-parse", "--show-toplevel"],
                              capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    top = proc.stdout.strip()
    return Path(top) if proc.returncode == 0 and top else None


def repo_lanes(root: Optional[Path]) -> Optional[dict]:
    """The lanes a repo's .wf/lanes.yml gives, or None when it has none.
    Raises RunsError on a file that is not a mapping of names to globs."""
    if root is None:
        return None
    path = root / LANES_FILE
    if not path.is_file():
        return None
    import yaml

    try:
        data = yaml.safe_load(path.read_text())
    except yaml.YAMLError as e:
        raise RunsError(f"{path} is not valid YAML: {e}") from e
    if data is None:
        return None
    lanes = data.get("lanes", data) if isinstance(data, dict) else data
    if not isinstance(lanes, dict):
        raise RunsError(f"{path} must map each lane's name to its path globs.")
    out = {}
    for name, globs in lanes.items():
        globs = [globs] if isinstance(globs, str) else globs
        if not isinstance(globs, list) or not globs or not all(isinstance(g, str) for g in globs):
            raise RunsError(f"{path}: lane {name} must list path globs.")
        out[str(name)] = globs
    return out or None


def plan_templates(client=None) -> List[dict]:
    client = client or client_from_config()
    return client._request("GET", f"{_base(client)}/templates").get("templates") or []


def check_plan(source: str, client=None) -> dict:
    """{"ok": True, "plan": ...} or {"ok": False, "error": "..."} for plan YAML."""
    client = client or client_from_config()
    return client._request("POST", f"{_base(client)}/check", {"plan": source})


def start_plan(goal: str, device: str, client=None, template: Optional[str] = None,
               note: Optional[str] = None, source: Optional[str] = None,
               lanes: Optional[dict] = None, doc_id: Optional[str] = None,
               block_id: Optional[str] = None, repo: Optional[str] = None) -> dict:
    """Start a plan run. One of `template`, `note` (a plan note's id) or
    `source` (plan YAML). `repo` is named in the task so a device runner
    works in that repo (`#repo:<name>`, as for any agent job)."""
    if sum(1 for given in (template, note, source) if given) != 1:
        raise RunsError("Say which plan: one of a template, a plan note or a plan file.")
    client = client or client_from_config()
    if repo and "#repo:" not in goal:
        goal = f"{goal.rstrip()}\n\n#repo:{repo}"
    body = {"goal": goal, "deviceKey": device}
    for key, value in (("template", template), ("planDocId", note), ("plan", source),
                       ("lanes", lanes), ("docId", doc_id), ("blockId", block_id)):
        if value:
            body[key] = value
    return client._request("POST", f"{_base(client)}/runs", body)["run"]


def plan_runs(client=None, waiting: bool = False, limit: int = 20) -> List[dict]:
    client = client or client_from_config()
    path = f"{_base(client)}/runs/waiting" if waiting else f"{_base(client)}/runs?limit={limit}"
    return (client._request("GET", path).get("runs") or [])[:limit]


def resolve_run(run: Optional[str], client=None, waiting: bool = False) -> str:
    """A full run id from an id, the start of one, or nothing (the newest
    run; with `waiting`, the newest stopped at a gate)."""
    client = client or client_from_config()
    runs = plan_runs(client, waiting=waiting and not run, limit=50)
    if not run:
        if not runs:
            raise RunsError("No plan run is waiting at a gate." if waiting else "No plan runs yet.")
        return runs[0]["id"]
    matches = [r["id"] for r in runs if r["id"].startswith(run)]
    if len(matches) > 1:
        raise RunsError(f"'{run}' is the start of {len(matches)} plan runs: give more of it.")
    # Not among the recent ones: let the server say whether it exists.
    return matches[0] if matches else run


def plan_run(run_id: str, client=None) -> dict:
    client = client or client_from_config()
    return client._request("GET", f"{_base(client)}/runs/{run_id}")["run"]


def waiting_gate(run: dict, step: Optional[str] = None) -> dict:
    """The gate of a run that is waiting for an answer: `step`, or the only one."""
    gates = [s for s in run.get("steps") or [] if s.get("kind") == "gate" and s.get("status") == "waiting"]
    if step:
        gates = [s for s in gates if s["id"] == step]
    if not gates:
        raise RunsError(f"Plan run {run['id'][:8]} is not waiting at "
                        f"{'the gate ' + step if step else 'a gate'} (it is {run.get('status')}).")
    if len(gates) > 1:
        raise RunsError("More than one gate is waiting: name the step ("
                        + ", ".join(g["id"] for g in gates) + ").")
    return gates[0]


def pick_option(gate: dict, said: str) -> str:
    """The gate's option `said` means: its label, the start of one, or its number."""
    options = gate.get("options") or []
    if said.isdigit() and 1 <= int(said) <= len(options):
        return options[int(said) - 1]
    low = said.strip().lower()
    exact = [o for o in options if o.lower() == low]
    starts = exact or [o for o in options if o.lower().startswith(low)]
    if len(starts) != 1:
        raise RunsError(f"'{said}' is not one of the options: " + ", ".join(options) + ".")
    return starts[0]


def answer_gate(run_id: str, option: str, client=None, step: Optional[str] = None,
                text: Optional[str] = None) -> dict:
    client = client or client_from_config()
    gate = waiting_gate(plan_run(run_id, client), step)
    body = {"option": pick_option(gate, option)}
    if text:
        body["text"] = text
    return client._request(
        "POST", f"{_base(client)}/runs/{run_id}/steps/{gate['id']}/answer", body)["run"]


def stop_plan(run_id: str, client=None) -> dict:
    client = client or client_from_config()
    return client._request("POST", f"{_base(client)}/runs/{run_id}/stop", {})["run"]


# --- what is printed --------------------------------------------------------

def _first_line(text: Optional[str], width: int = 70) -> str:
    line = next((l.strip() for l in (text or "").splitlines() if l.strip()), "")
    return line if len(line) <= width else line[:width - 1] + "…"


def format_runs(runs: List[dict]) -> str:
    if not runs:
        return "No plan runs."
    lines = []
    for run in runs:
        steps = run.get("steps") or []
        done = sum(1 for s in steps if s.get("status") == "done")
        lines.append(f"{run['id'][:8]}  {run.get('status', '?'):8} {done}/{len(steps)}  "
                     f"{run.get('name')}: {_first_line(run.get('goal'), 50)}")
    return "\n".join(lines)


def format_run(run: dict, documents: bool = False) -> str:
    """One run: its steps in order, what each waits on, and what a gate asks."""
    lines = [f"{run.get('name')}  {run['id'][:8]}  {run.get('status')}",
             f"  {_first_line(run.get('goal'))}"]
    if run.get("error"):
        lines.append(f"  ✗ {run['error']}")
    for step in run.get("steps") or []:
        mark = STEP_MARKS.get(step.get("status"), "·")
        who = "you" if step.get("kind") == "gate" else step.get("role")
        extra = []
        if step.get("attempt", 0) > 1:
            extra.append(f"attempt {step['attempt']}")
        if step.get("rounds"):
            extra.append(f"sent work back {step['rounds']}/{step.get('maxRounds')}")
        if step.get("branch"):
            extra.append(step["branch"])
        if step.get("jobId") and step.get("status") == "running":
            extra.append(f"run {step['jobId'][:8]}")
        lines.append(f"  {mark} {step['id']:<18} {who or '':<18} {step.get('status'):8}"
                     + (f"  {', '.join(extra)}" if extra else ""))
        if step.get("error"):
            lines.append(f"      ✗ {_first_line(step['error'], 100)}")
        if step.get("kind") == "gate" and step.get("status") == "waiting":
            lines.append(f"      {step.get('question')}")
            for number, option in enumerate(step.get("options") or [], 1):
                lines.append(f"        {number}. {option}")
            if step.get("shows"):
                lines.append(f"      Read first: {', '.join(step['shows'])} "
                             f"(wf plan status {run['id'][:8]} --documents)")
        elif documents and step.get("output"):
            lines.append("")
            lines.extend(f"      {line}" for line in step["output"].splitlines())
            lines.append("")
    if run.get("skipped"):
        lines.append(f"  Not run, nothing to do: {', '.join(run['skipped'])}")
    return "\n".join(lines)

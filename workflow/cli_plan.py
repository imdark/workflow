"""`wf plan`: run a NotesGraph plan (several agents on one task) and answer its gates."""
from pathlib import Path
from typing import Optional

import typer

plan_app = typer.Typer(help="Run a plan: several agents on one task, with your approval at its gates",
                       no_args_is_help=True)


def _call(fn, *args, **kwargs):
    from workflow.agent_runs import RunsError
    from workflow.deploy.registry.notesgraph import NotesGraphError

    try:
        return fn(*args, **kwargs)
    except (RunsError, NotesGraphError) as e:
        typer.echo(f"❌ {e}", err=True)
        raise typer.Exit(2)


def _show(result, formatter, as_json: bool) -> None:
    import json

    typer.echo(json.dumps(result, indent=2) if as_json else formatter(result))


@plan_app.command("templates")
def plan_templates_cmd(as_json: bool = typer.Option(False, "--json", help="Print JSON")):
    """The plans the server ships, to run as they are or copy into a plan note."""
    from workflow import plans

    templates = _call(plans.plan_templates)
    _show(templates, lambda items: "\n".join(
        f"{t['id']:<20} {t.get('description') or t.get('name')}" for t in items) or "No templates.",
        as_json)


@plan_app.command("check")
def plan_check_cmd(file: Path = typer.Argument(..., help="A plan written as YAML")):
    """Say whether a file is a plan the server can run, or what is wrong with it."""
    from workflow import plans

    result = _call(plans.check_plan, file.read_text())
    if not result.get("ok"):
        typer.echo(f"❌ {result.get('error')}", err=True)
        raise typer.Exit(1)
    plan = result["plan"]
    typer.echo(f"✓ {plan['name']}: {len(plan['steps'])} steps, {len(plan['roles'])} roles")


@plan_app.command("start")
def plan_start_cmd(
    goal: str = typer.Argument(..., help="What the plan is to do: the task, in your words"),
    template: Optional[str] = typer.Option(None, "--template", "-t", help="A shipped plan (see `wf plan templates`)"),
    note: Optional[str] = typer.Option(None, "--note", "-n", help="The id of a plan note"),
    file: Optional[Path] = typer.Option(None, "--file", "-f", help="A plan written as YAML"),
    device: str = typer.Option("cloud", "--device", "-d",
                               help="Where its steps run unless a role says otherwise"),
    no_lanes: bool = typer.Option(False, "--no-lanes", help="Don't send this repo's .wf/lanes.yml"),
    as_json: bool = typer.Option(False, "--json", help="Print JSON"),
):
    """Start a plan run on a task.

    With none of --template, --note or --file it runs the software factory.
    Run it from the repo the task is in: the repo's name goes with the task,
    and its .wf/lanes.yml (which paths each building role may change) with
    the run.
    """
    from workflow import plans

    if not (template or note or file):
        template = "software-factory"
    root = plans.repo_root()
    lanes = None if no_lanes else _call(plans.repo_lanes, root)
    run = _call(plans.start_plan, goal, device, template=template, note=note,
                source=file.read_text() if file else None, lanes=lanes,
                repo=root.name if root else None)
    _show(run, plans.format_run, as_json)
    if not as_json:
        typer.echo(f"\nwf plan status {run['id'][:8]}   to see how it stands")


@plan_app.command("status")
def plan_status_cmd(
    run: Optional[str] = typer.Argument(None, help="A plan run's id or the start of it (default: list recent runs)"),
    waiting: bool = typer.Option(False, "--waiting", "-w", help="Only runs stopped at a gate"),
    documents: bool = typer.Option(False, "--documents", "-D", help="Print each step's document"),
    limit: int = typer.Option(20, "--limit", "-l"),
    as_json: bool = typer.Option(False, "--json", help="Print JSON"),
):
    """Recent plan runs, or one run with its steps and what its gate asks."""
    from workflow import plans

    if run is None:
        _show(_call(plans.plan_runs, waiting=waiting, limit=limit), plans.format_runs, as_json)
        return
    found = _call(plans.plan_run, _call(plans.resolve_run, run))
    _show(found, lambda r: plans.format_run(r, documents=documents), as_json)


@plan_app.command("answer")
def plan_answer_cmd(
    option: str = typer.Argument(..., help="The option to pick: its text, the start of it, or its number"),
    run: Optional[str] = typer.Option(None, "--run", "-r", help="The plan run (default: the newest one waiting at a gate)"),
    step: Optional[str] = typer.Option(None, "--step", "-s", help="The gate, when more than one is waiting"),
    text: Optional[str] = typer.Option(None, "--text", "-m", help="What to tell the step you send back"),
    as_json: bool = typer.Option(False, "--json", help="Print JSON"),
):
    """Answer a plan run's gate: approve, stop, or send a step back with your words."""
    from workflow import plans

    run_id = _call(plans.resolve_run, run, waiting=True)
    _show(_call(plans.answer_gate, run_id, option, step=step, text=text), plans.format_run, as_json)


@plan_app.command("stop")
def plan_stop_cmd(
    run: str = typer.Argument(..., help="A plan run's id or the start of it"),
    as_json: bool = typer.Option(False, "--json", help="Print JSON"),
):
    """Stop a plan run: its going steps are cancelled and nothing more starts."""
    from workflow import plans

    _show(_call(plans.stop_plan, _call(plans.resolve_run, run)), plans.format_run, as_json)

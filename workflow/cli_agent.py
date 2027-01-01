"""`wf agent` -- run agent jobs dispatched from NotesGraph on this device."""

import os
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console

console = Console()

agent_app = typer.Typer(help="Serve remote agent jobs on this machine", no_args_is_help=True)


def _client_and_device(device: Optional[str], known: Optional[str] = None):
    """Resolve the registry client and which device key this machine is
    (`known`: found out before, and not asked of the registry again)."""
    from workflow.config import load_effective_config
    from workflow.deploy.jobs import JobClient
    from workflow.deploy.registry import get_registry
    from workflow.deploy.ssh import is_local_host, preferred_local_hostname

    cfg = load_effective_config()
    ng = (cfg.get("deploy") or {}).get("notesgraph") or {}
    if not ng.get("workspace"):
        console.print("❌ No NotesGraph workspace configured.")
        console.print("💡 Set deploy.notesgraph.workspace, then 'wf deploy notes-login <token>'")
        raise typer.Exit(1)

    registry = get_registry() if not known else None
    if known:
        from types import SimpleNamespace
        resolved = SimpleNamespace(id=known)
    elif device:
        resolved = registry.get(device)
        if not resolved:
            console.print(f"❌ No target '{device}' registered")
            raise typer.Exit(1)
    else:
        # Default to whichever registered agent target is this machine.
        candidates = [d for d in registry.list(agent_target=True)
                      if is_local_host(d.host) and d.kind == "machine"]
        if not candidates:
            console.print("❌ This machine is not registered as an agent target.")
            console.print(f"💡 Register it: wf deploy add <user>@{preferred_local_hostname()} --agent")
            raise typer.Exit(1)
        if len(candidates) > 1:
            console.print(f"❌ Several local agent targets: "
                          f"{', '.join(d.id for d in candidates)}. Name one with --device.")
            raise typer.Exit(1)
        resolved = candidates[0]

    client = JobClient(url=ng.get("url", "https://app.notesgraph.com"),
                       workspace=ng["workspace"])
    return client, resolved


@agent_app.command("serve")
def agent_serve(
    device: Optional[str] = typer.Option(None, "--device", "-d", help="Target id (default: this machine)"),
    interval: int = typer.Option(5, "--interval", "-i", help="Seconds between polls"),
    once: bool = typer.Option(False, "--once", help="Run at most one job, then exit"),
    max_jobs: int = typer.Option(4, "--max-jobs", "-j", min=1,
                                 help="Jobs to run at once, each in its own worktree"),
    exit_on_update: bool = typer.Option(
        False, "--exit-on-update",
        help="When wf's code changes, finish running jobs and exit (for a "
             "supervisor to restart it on the new code; see `wf agent install`)"),
):
    """Claim and run agent jobs queued for this device.

    Polls the registry; nothing connects inward, so this works from behind
    NAT. Up to --max-jobs run side by side. Ctrl-C to stop — a job already
    running is left to finish and its lease lapses if this process dies.

    The runner serves remote terminals too, as `wf terminal serve` does, so
    NotesGraph can open a session on any machine it can queue work for:
    harnesses start in the folder the runner works from (or terminal.cwd),
    a viewer reaches them straight over a WebRTC channel, and what may be
    started is terminal.* in ~/.wf/config.yaml (a plain shell only with
    terminal.allow_shell: true). Where a `wf terminal` service is installed
    that serves them, not the runner; agent.terminal: false turns it off.
    """
    from workflow.deploy.jobs import serve as serve_jobs
    from workflow.deploy.prereqs import check_tmux, tmux_missing_message
    from workflow.deploy.ssh import LocalRunner

    # Jobs run in tmux so they can be watched; refuse to start without it
    # rather than take a job this machine can't run the way it's meant to.
    check = check_tmux(LocalRunner(None))
    if not check.installed:
        for line in tmux_missing_message(check, "this machine"):
            console.print(line)
        raise typer.Exit(1)

    client, target = _client_and_device(device)
    console.print(f"🤖 Serving agent jobs for [bold]{target.id}[/bold] "
                  f"(every {interval}s, up to {max_jobs} at once, Ctrl-C to stop)")

    def on_event(kind, job=None, detail=""):
        if kind == "claimed":
            console.print(f"   ▶ {job.agent_name} [dim]{job.id[:8]}[/dim]")
            if detail:
                console.print(f"     [dim]watch it: tmux attach -t {detail}[/dim]")
        elif kind == "done":
            console.print(f"   [green]✓[/green] {job.agent_name} finished")
        elif kind == "cancelled":
            console.print(f"   [dim]■ {job.agent_name} cancelled from NotesGraph[/dim]")
        elif kind == "suspended":
            console.print(f"   [dim]⏸ {job.agent_name} waits for an answer; its slot is free "
                          "and it goes on once answered[/dim]")
        elif kind == "moved":
            where = f" to {detail}" if detail else ""
            console.print(f"   [cyan]↪[/cyan] {job.agent_name} moved{where}; "
                          "its worktree stays here")
        elif kind == "lost":
            console.print(f"   [cyan]↪[/cyan] {job.agent_name} was claimed by another "
                          "runner; stopped here, its files stay")
        elif kind == "failed":
            console.print(f"   [red]✗[/red] {job.agent_name}: {detail}")
        elif kind == "error":
            console.print(f"   [yellow]![/yellow] {job or detail}")
        elif kind == "stopping":
            console.print(f"♻️  wf was updated: taking no new jobs ({detail}), "
                          "then exiting to restart on the new code")

    stop_when = None
    if exit_on_update:
        from workflow.deploy.updates import UpdateWatch
        stop_when = UpdateWatch()

    terminals = None
    if not once:
        from workflow.config import load_effective_config
        from workflow.deploy import agent_terminal

        def on_terminal(kind, detail=None):
            if kind == "attached":
                console.print("   [green]✓[/green] serving terminals too")
            elif kind == "spawn":
                console.print(f"   🖥️  {detail.get('harness')} [dim]{str(detail.get('id'))[:8]}[/dim]")
            elif kind == "yielding":
                who = ("the wf terminal service" if detail == "service"
                       else "another process (wf terminal serve)")
                console.print(f"   [dim]terminals are served by {who}, not from here[/dim]")
            elif kind == "failed":
                console.print(f"   [yellow]![/yellow] terminals: {detail}")

        terminals = agent_terminal.for_runner(client, target.id, load_effective_config(),
                                              stop_when=stop_when, on_event=on_terminal)
        if terminals:
            terminals.start()

    try:
        ran = serve_jobs(client, target.id, poll_seconds=interval, once=once,
                         on_event=on_event, max_jobs=max_jobs,
                         stop_when=stop_when)
    except KeyboardInterrupt:
        console.print("\n🛑 Stopped")
        return
    if terminals and stop_when is not None and stop_when():
        # The jobs are done; the sessions get the time `wf terminal serve` gives them.
        terminals.join()
    if stop_when is not None and stop_when():
        console.print("♻️  Exiting for the update")
        return
    if once:
        console.print(f"Ran {ran} job(s)")


def _other_runners() -> list:
    """`wf agent serve` processes not run by the installed service."""
    import subprocess

    found = subprocess.run(["pgrep", "-fl", "agent serve"],
                           capture_output=True, text=True).stdout.splitlines()
    mine = str(os.getpid())
    return [line for line in found
            if line.split(" ", 1)[0] != mine and "--exit-on-update" not in line]


@agent_app.command("install")
def agent_install(
    device: Optional[str] = typer.Option(None, "--device", "-d", help="Target id (default: this machine)"),
    cwd: Path = typer.Option(Path.cwd(), "--cwd", help="Folder the runner works from"),
    max_jobs: int = typer.Option(4, "--max-jobs", "-j", min=1, help="Jobs to run at once"),
):
    """Run `wf agent serve` as a service that restarts itself on wf updates.

    Sets up a per-user supervisord (pip-installed into wf's environment,
    started at login by launchd or systemd --user) running the runner with
    --exit-on-update: after a `git pull` in wf's checkout it finishes its jobs
    and comes back on the new code. Run again to change the device, folder or
    job count. Logs: ~/.wf/logs/wf-agent.log.
    """
    from workflow.deploy import supervisor

    _client_and_device(device)  # fail now, not in the background, if unconfigured
    others = _other_runners()
    if others:
        console.print("⚠️  Another `wf agent serve` is running; stop it (Ctrl-C in its "
                      "terminal) so two runners don't share this device:")
        for line in others:
            console.print(f"   [dim]{line}[/dim]")
    how = supervisor.install(device, cwd.resolve(), max_jobs)
    console.print(f"✓ Installed {supervisor.PROGRAM}, started by {how}")
    console.print(f"   {supervisor.status()}")
    claude_dir = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
    console.print(f"   [dim]jobs run claude logged in from {claude_dir} "
                  "(reinstall from another shell to change it)[/dim]")
    console.print(f"   [dim]logs: {supervisor.default_paths().logs / (supervisor.PROGRAM + '.log')}[/dim]")


@agent_app.command("uninstall")
def agent_uninstall():
    """Stop the runner service and remove it (and its supervisord)."""
    from workflow.deploy import supervisor

    supervisor.uninstall()
    console.print(f"✓ Removed {supervisor.PROGRAM}")


@agent_app.command("status")
def agent_status():
    """Whether the runner service is installed and running."""
    from workflow.deploy import supervisor

    console.print(supervisor.status())


@agent_app.command("api-key")
def agent_api_key(action: str = typer.Argument("status", help="set, clear or status")):
    """The Anthropic API key task runs sign in with (kept in the Keychain).

    With one, every task run on this device is billed to the API, not to the
    Claude subscription. `wf ai` sessions keep the Claude Code sign-in.
    """
    from workflow.config import load_effective_config
    from workflow.deploy import api_key

    if action == "set":
        key = typer.prompt("Anthropic API key", hide_input=True).strip()
        if not key.startswith("sk-ant-"):
            console.print("❌ That doesn't look like an Anthropic API key (sk-ant-...).")
            raise typer.Exit(1)
        api_key.store_key(key)
        console.print("✅ Saved. Task runs use it from their next start; `wf ai` sessions don't.")
    elif action == "clear":
        cleared = api_key.clear_key()
        console.print("✅ Removed from the Keychain." if cleared else "No key in the Keychain.")
    elif action == "status":
        console.print(f"Task runs sign in with: {api_key.key_source(load_effective_config())}")
    else:
        console.print("❌ Use set, clear or status.")
        raise typer.Exit(2)


@agent_app.command("jobs")
def agent_jobs(
    device: Optional[str] = typer.Option(None, "--device", "-d"),
    limit: int = typer.Option(15, "--limit", "-l"),
):
    """List recent agent jobs for a device."""
    import time

    from workflow.deploy.registry.notesgraph import NotesGraphError

    client, target = _client_and_device(device)
    try:
        jobs = client.list_jobs(target.id)[:limit]
    except NotesGraphError as e:
        console.print(f"❌ {e}")
        raise typer.Exit(1)

    if not jobs:
        console.print(f"No jobs for {target.id}.")
        return

    styles = {"done": "green", "error": "red", "running": "yellow",
              "queued": "cyan", "cancelled": "dim", "moved": "cyan"}
    for job in jobs:
        when = time.strftime("%m-%d %H:%M", time.localtime(job.get("createdAt", 0)))
        status = job.get("status", "?")
        console.print(f"  [{styles.get(status, 'white')}]●[/] {job['id'][:8]}  {when}  "
                      f"{job.get('agentName', '?'):<20} {status}")
        if status == "error" and job.get("error"):
            console.print(f"      [dim]{job['error'][:120]}[/dim]")


@agent_app.command("worktrees")
def agent_worktrees(
    clean: bool = typer.Option(False, "--clean", help="Remove the merged ones nothing is using"),
):
    """What agent jobs left in their own worktrees on this machine.

    Each is dirty (changes not committed), unpushed, pushed or merged, with
    how its job ended and what is running inside. --clean removes a worktree
    only when it is merged, its job has ended and nothing runs in it; its
    branch stays. `wf prune` does this for task worktrees.
    """
    from workflow.deploy import job_worktrees, jobs

    found = job_worktrees.find(jobs.JOB_ROOT, job_worktrees.status_of(), job_worktrees.merged_pr_head,
                               job_worktrees.working_folders)
    if not found:
        typer.echo("No agent job has a worktree here.")
        return
    removed = 0
    for tree in found:
        inside = "can't tell what runs inside" if tree.processes is None else ", ".join(tree.processes)
        line = " · ".join(part for part in (tree.job_id[:8], tree.state, f"job {tree.status or 'unknown'}",
                                            tree.branch or "no branch", inside, str(tree.path)) if part)
        if clean and tree.can_go:
            gone = job_worktrees.remove(tree)
            removed += gone
            line += "  → removed" if gone else "  → kept: it changed just now"
        typer.echo(line)
    if clean:
        typer.echo(f"Removed {removed} of {len(found)}.")
    elif any(tree.can_go for tree in found):
        typer.echo(f"{sum(tree.can_go for tree in found)} can go: wf agent worktrees --clean")


def _runs_call(fn, formatter, as_json: bool, **kwargs):
    """Run one of workflow.agent_runs' readers and print it, as text or JSON."""
    import json

    from workflow.agent_runs import RunsError
    from workflow.deploy.registry.notesgraph import NotesGraphError

    try:
        result = fn(**kwargs)
    except (RunsError, NotesGraphError) as e:
        typer.echo(f"❌ {e}", err=True)
        raise typer.Exit(2)
    typer.echo(json.dumps(result, indent=2) if as_json else formatter(result))


@agent_app.command("runs")
def agent_runs_cmd(
    status: Optional[str] = typer.Option(None, "--status", "-s", help="queued, running, done, error or cancelled"),
    device: Optional[str] = typer.Option(None, "--device", "-d", help="Only runs on this device (cloud, prod, ...)"),
    kind: Optional[str] = typer.Option(None, "--kind", "-k", help="agent or automation"),
    agent: Optional[str] = typer.Option(None, "--agent", "-a", help="Only runs whose agent or title has this text"),
    since: Optional[str] = typer.Option(None, "--since", help="Ended within 30m, 24h, 7d, 2w, or since an ISO date"),
    limit: int = typer.Option(20, "--limit", "-l", help="How many to list"),
    as_json: bool = typer.Option(False, "--json", help="Print JSON"),
):
    """Agent and automation runs on every device, newest first.

    Unlike `wf agent jobs`, this machine doesn't have to be a registered
    device. `wf agent logs <id>` shows one run's transcript.
    """
    from workflow import agent_runs as runs
    _runs_call(runs.agent_runs, runs.format_runs, as_json, status=status, device=device, kind=kind,
               agent=agent, since=since, limit=limit)


@agent_app.command("templates")
def agent_templates_cmd(as_json: bool = typer.Option(False, "--json", help="Print JSON")):
    """What runs are started from: automation templates, saved automations, and the agents in use."""
    from workflow import agent_runs as runs
    _runs_call(runs.agent_templates, runs.format_templates, as_json)


@agent_app.command("attach")
def agent_attach(
    job: Optional[str] = typer.Argument(None, help="Job id or its first 8 characters (default: the newest running job)"),
):
    """Attach to a job's tmux session on this machine to watch it run.

    Detach again with Ctrl-B d; the job keeps running either way.
    """
    import os
    import shutil
    import subprocess

    from workflow.deploy.jobs import tmux_session_name

    if not shutil.which("tmux"):
        console.print("❌ tmux is not installed, so jobs here run without a session to attach to.")
        raise typer.Exit(1)

    listed = subprocess.run(
        ["tmux", "list-sessions", "-F", "#{session_created} #{session_name}"],
        capture_output=True, text=True,
    )
    # (created, name), newest first.
    sessions = sorted(
        (tuple(line.split(" ", 1)) for line in listed.stdout.splitlines()),
        reverse=True,
    )
    sessions = [(created, s) for created, s in sessions if s.startswith("wf-job-")]
    if job:
        name = tmux_session_name(job)
        if name not in {s for _, s in sessions}:
            console.print(f"❌ No session {name} on this machine. It may have finished "
                          "more than 10 minutes ago, or run on another device.")
            raise typer.Exit(1)
    elif sessions:
        name = sessions[0][1]
    else:
        console.print("No agent job sessions on this machine.")
        raise typer.Exit(1)

    # Inside tmux already: switch instead of nesting a client.
    verb = "switch-client" if os.environ.get("TMUX") else "attach-session"
    os.execvp("tmux", ["tmux", verb, "-t", name])


@agent_app.command("logs")
def agent_logs(
    job: Optional[str] = typer.Argument(None, help="Job id or its first characters (default: this device's newest job)"),
    follow: bool = typer.Option(False, "--follow", "-f", help="Keep printing until the job finishes"),
    device: Optional[str] = typer.Option(None, "--device", "-d", help="Newest job of this target instead"),
):
    """Show a job's transcript: tool calls, results, questions, the answer.

    Read from NotesGraph, so it works for a job on any device. Falls back to
    this machine's own copy if NotesGraph can't be reached.
    """
    import sys

    from workflow.deploy.jobs import JOB_ROOT, follow_log
    from workflow.deploy.registry.notesgraph import NotesGraphError

    client, target = _client_and_device(device)

    def local_copy(prefix: str) -> bool:
        logs = sorted(JOB_ROOT.glob(f"{prefix}*/log.txt"),
                      key=lambda p: p.stat().st_mtime, reverse=True)
        if not logs:
            return False
        console.print(f"[dim]From this machine's copy: {logs[0]}[/dim]")
        sys.stdout.write(logs[0].read_text(encoding="utf-8", errors="replace"))
        return True

    try:
        if job:
            job_id = client.resolve_job(job)
            if not job_id:
                console.print(f"❌ No job starting with '{job}' in this workspace.")
                raise typer.Exit(1)
        else:
            jobs = client.list_jobs(target.id)
            if not jobs:
                console.print(f"No jobs for {target.id}.")
                return
            job_id = jobs[0]["id"]

        for kind, payload in follow_log(client, job_id, follow=follow):
            if kind == "log":
                sys.stdout.write(payload)
                sys.stdout.flush()
            elif kind == "question":
                what = "wants permission" if payload.get("kind") == "permission" else "is asking you"
                console.print(f"\n[yellow]? {what}:[/yellow] {payload.get('text', '')} "
                              "[dim](answer in NotesGraph)[/dim]")
            else:
                status = payload.get("status", "?")
                style = {"done": "green", "error": "red", "running": "yellow"}.get(status, "dim")
                console.print(f"\n[{style}]● {payload.get('agentName', 'job')} "
                              f"{job_id[:8]} — {status}[/]")
                if status == "error" and payload.get("error"):
                    console.print(f"  [dim]{payload['error'][:300]}[/dim]")
                if status == "running" and payload.get("tmuxSession") and not follow:
                    console.print(f"  [dim]still running: wf agent logs {job_id[:8]} -f, "
                                  f"or tmux attach -t {payload['tmuxSession']} on "
                                  f"{payload.get('deviceKey', 'its device')}[/dim]")
    except NotesGraphError as e:
        console.print(f"⚠️  {e}")
        if not local_copy(job or ""):
            raise typer.Exit(1)
    except KeyboardInterrupt:
        console.print("\n[dim]stopped following; the job keeps running[/dim]")


@agent_app.command("prepare-task")
def agent_prepare_task(
    job_dir: Path = typer.Option(..., "--job-dir", help="The job's own directory"),
    repo: Path = typer.Option(..., "--repo", help="Checkout of a configured repo to branch from"),
    prompt_file: Path = typer.Option(..., "--prompt-file", help="What the job asks"),
    out: Path = typer.Option(..., "--out", help="Where to write what the agent needs"),
):
    """Make a job a task, the way a workflow job starts on a Mac.

    For a runner elsewhere (NotesGraph's cloud runner) to call as an
    automation setup step: the job becomes a ticket in the configured
    backend, moved to In Progress, with its branch in a worktree beside
    `repo`. Writes {key, cwd, prompt, plugins} to `out` -- the worktree, the
    prompt `wf ai` would build, the task's skills as a Claude plugin --
    which the runner hands to the agent.
    """
    import json

    from workflow.ai_providers.claude import skills_plugin_dir
    from workflow.deploy.jobs import Job, _job_context, start_job_task

    instructions = prompt_file.read_text(encoding="utf-8")
    # The runner leaves the job's title (the note item it is about) beside
    # the prompt, to name the ticket by; the prompt's first line is the
    # agent's standing instructions or a heading, not the task.
    title_file = job_dir / "title.txt"
    title = title_file.read_text(encoding="utf-8").strip() if title_file.exists() else ""
    job = Job(id=job_dir.name, agent_id="", agent_name="agent",
              instructions=instructions, context="", title=title)
    issue, workdir, repo_path = start_job_task(job, job_dir, repo)
    plugin_dir = skills_plugin_dir(issue, issue.key.lower(),
                                   Path.home() / ".wf" / "tasks" / issue.key.lower(),
                                   repo_path)
    out.write_text(json.dumps({
        "key": issue.key,
        "cwd": str(workdir),
        "prompt": _job_context(issue, job, workdir),
        "plugins": [str(plugin_dir)] if plugin_dir else [],
    }))
    console.print(f"✓ {issue.key} in {workdir}")

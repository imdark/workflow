"""The worktrees agent jobs left behind, and which of them can go.

A claude-code job works in a git worktree in its job directory
(`~/.wf/agent-jobs/<id>/repo`, see jobs.job_workdir). It is removed when the
job ends, unless that would lose work, so the ones still there hold something
or belong to a run that was cut off. For each: what is in it, how the job
ended, and what is running inside. Only one that is merged and idle can go,
and one that can't be checked stays.

A task run's worktree is beside its repo instead: `wf prune` looks after those.
"""

import json
import subprocess
from pathlib import Path
from typing import Callable, Dict, List, NamedTuple, Optional

# "ended": the job wrote its exit code here, and NotesGraph can't say more.
ENDED = ("done", "error", "cancelled", "ended")


class JobWorktree(NamedTuple):
    job_id: str
    path: Path
    branch: Optional[str]
    # dirty: changes not committed. unpushed: commits only here. pushed: on
    # the remote, not merged. merged: nothing here the main branch lacks.
    state: str
    status: Optional[str]  # the job's, None when nobody knows
    processes: Optional[List[str]]  # working inside; None when they can't be listed

    @property
    def can_go(self) -> bool:
        return self.state == "merged" and self.status in ENDED and self.processes == []


def _git(tree: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(tree), *args], capture_output=True, text=True, timeout=60)


def merged_pr_head(repo: str, branch: str) -> Optional[str]:
    """The commit `branch` was at when its newest pull request was merged."""
    try:
        out = subprocess.run(["gh", "pr", "list", "--head", branch, "--state", "merged",
                              "--json", "headRefOid", "--limit", "1"],
                             cwd=repo, capture_output=True, text=True, timeout=30)
        found = json.loads(out.stdout or "[]") if out.returncode == 0 else []
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return found[0].get("headRefOid") if found else None


def working_folders() -> Optional[Dict[Path, List[str]]]:
    """Each folder some process works in, with those processes; None if they can't be listed."""
    try:
        out = subprocess.run(["lsof", "-w", "-d", "cwd", "-Fpcn"], capture_output=True, text=True,
                             timeout=60, errors="replace").stdout
    except (OSError, subprocess.SubprocessError):
        return None
    folders: Dict[Path, List[str]] = {}
    pid = name = ""
    for line in out.splitlines():
        kind, value = line[:1], line[1:]
        if kind == "p":
            pid = value
        elif kind == "c":
            name = value
        elif kind == "n":
            folders.setdefault(Path(value), []).append(f"{name} ({pid})")
    # This process has a working folder too, so an empty list is a failure.
    return folders or None


def status_of() -> Callable[[str], Optional[str]]:
    """Looks a job's status up in NotesGraph; None for one it can't find or ask about."""
    from workflow.agent_runs import RunsError, client_from_config
    from workflow.deploy.registry.notesgraph import NotesGraphError

    try:
        client = client_from_config()
    except (RunsError, NotesGraphError, OSError):
        return lambda job_id: None

    def look_up(job_id: str) -> Optional[str]:
        try:
            return client.get_job(job_id).get("status")
        except (NotesGraphError, OSError, ValueError):
            return None
    return look_up


def _state(tree: Path, branch: Optional[str],
           merged_head: Callable[[str, str], Optional[str]]) -> str:
    changes = _git(tree, "status", "--porcelain")
    if changes.returncode != 0:
        return "broken"
    if changes.stdout.strip():
        return "dirty"
    for main in ("origin/HEAD", "origin/main", "origin/master"):
        if _git(tree, "merge-base", "--is-ancestor", "HEAD", main).returncode == 0:
            return "merged"
    # A squashed pull request leaves none of the branch's commits on main.
    if branch and merged_head(str(tree), branch) == _git(tree, "rev-parse", "HEAD").stdout.strip():
        return "merged"
    only_here = _git(tree, "rev-list", "--count", "HEAD", "--not", "--remotes=origin")
    return "pushed" if only_here.stdout.strip() == "0" else "unpushed"


def find(root: Path, status: Callable[[str], Optional[str]],
         merged_head: Callable[[str, str], Optional[str]],
         processes: Callable[[], Optional[Dict[Path, List[str]]]]) -> List[JobWorktree]:
    """Every job worktree under `root`, by job id."""
    trees = sorted(path for path in root.glob("*/repo") if (path / ".git").exists())
    if not trees:
        return []
    folders = processes()
    found = []
    for tree in trees:
        on = _git(tree, "symbolic-ref", "-q", "--short", "HEAD")
        branch = on.stdout.strip() or None
        inside = None
        if folders is not None:
            real = tree.resolve()
            inside = [name for folder, names in folders.items()
                      if folder == real or real in folder.parents for name in names]
        job_id = tree.parent.name
        ended = "ended" if (tree.parent / "exit_code").exists() else None
        found.append(JobWorktree(job_id, tree, branch, _state(tree, branch, merged_head),
                                 status(job_id) or ended, inside))
    return found


def remove(tree: JobWorktree) -> bool:
    """Take a worktree away, the way the end of its job would have. Its branch
    stays. False when git finds something in it after all."""
    from workflow.deploy.jobs import _drop_worktree_if_empty

    _drop_worktree_if_empty(tree.path.parent)
    return not tree.path.exists()

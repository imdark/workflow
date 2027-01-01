"""The code side of a NotesGraph plan step, on this runner.

A plan (NotesGraph's plugins/plans) has several agents work one task. Their
documents pass between steps as text; their code passes as git branches. A
step's job carries `work`:

    {"branch": "plan/<run>/<step>" | null,   # where its commits go
     "merge": ["plan/<run>/<earlier>", ...], # merged in before it starts
     "writablePaths": ["packages/backend/**", ...] | null,  # null: no limit
     "fresh": bool}                          # start the branch again

and this module follows it: `prepare` before the agent starts, the
`python -m workflow.deploy.plan_work` PreToolUse hook while it works (an
edit outside the paths is refused as it is made), then `commit_leftovers`
and `push`. The server checks the whole diff again when the run ends, so a
change made another way (a shell command) is still caught there.

The cloud runner's twin is tools/agent-runner/src/plan-work.ts in the
notes-graph repo; the two match globs the same way.
"""

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, List, Optional

GIT_TIMEOUT = 300
_BRANCH = re.compile(r"^\w[\w./-]{0,200}$")
# Merges and the commit of leftovers are the runner's, not the agent's.
_AS_RUNNER = ["-c", "user.name=NotesGraph plan", "-c", "user.email=plan@notesgraph.invalid"]
# In the job directory: {"start": the commit before the merges, "end": the one after}.
MERGED_FILE = "merged.json"
EDIT_TOOLS = "Edit|Write|MultiEdit|NotebookEdit"


class WorkError(RuntimeError):
    """Why a plan step cannot start or hand on its work, in words for the person."""


@dataclass
class Work:
    branch: Optional[str] = None
    merge: List[str] = field(default_factory=list)
    writable_paths: Optional[List[str]] = None
    fresh: bool = False


def _safe_branch(value) -> bool:
    return isinstance(value, str) and bool(_BRANCH.match(value)) and ".." not in value


def work_of(raw) -> Optional[Work]:
    """A job's `work`, or None when it has none. Raises WorkError on one this
    runner cannot follow."""
    if raw is None:
        return None
    problem = WorkError("The job's plan work is not something this runner reads.")
    if not isinstance(raw, dict):
        raise problem
    branch, merge, paths = raw.get("branch"), raw.get("merge") or [], raw.get("writablePaths")
    if branch is not None and not _safe_branch(branch):
        raise problem
    if not isinstance(merge, list) or not all(_safe_branch(b) for b in merge):
        raise problem
    if paths is not None and not (isinstance(paths, list) and all(isinstance(p, str) for p in paths)):
        raise problem
    return Work(branch=branch, merge=list(merge), writable_paths=paths, fresh=raw.get("fresh") is True)


# --- lanes ------------------------------------------------------------------

def _glob_pattern(glob: str) -> "re.Pattern":
    """A path glob as a pattern: "**" spans folders, "*" and "?" stay in one."""
    out, i = "", 0
    while i < len(glob):
        char = glob[i]
        if char == "*" and glob[i + 1:i + 2] == "*":
            if glob[i + 2:i + 3] == "/":
                out += "(?:.*/)?"
                i += 3
            else:
                out += ".*"
                i += 2
            continue
        if char == "*":
            out += "[^/]*"
        elif char == "?":
            out += "[^/]"
        else:
            out += char if re.match(r"[\w/-]", char) else "\\" + char
        i += 1
    return re.compile(f"^{out}$")


def in_lane(path: str, globs: List[str]) -> bool:
    return any(_glob_pattern(glob).match(path) for glob in globs)


def refusal(file: str, cwd: str, top: str, paths: Optional[List[str]]) -> Optional[str]:
    """Why an edit of `file` is refused, or None when the step may make it."""
    if paths is None:
        return None
    full = file if os.path.isabs(file) else os.path.join(cwd, file)
    rel = os.path.relpath(os.path.realpath(full), os.path.realpath(top))
    # Outside the repo (the job's own folder, a temp file): not the plan's.
    if rel == "." or rel.startswith("..") or os.path.isabs(rel):
        return None
    rel = rel.replace(os.sep, "/")
    if in_lane(rel, paths):
        return None
    if paths:
        return (f"{rel} is outside the paths this step may change ({', '.join(paths)}). "
                "Don't change it another way either: the whole step is rejected if you do. "
                "If the task needs this change, say so in your document.")
    return (f"This step only reads the code: it may not change {rel}. "
            "Say what should change in your document.")


# --- git --------------------------------------------------------------------

def _git(cwd: str, *args: str) -> tuple:
    """(exit code, output) of a git command in `cwd`."""
    try:
        proc = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True,
                              timeout=GIT_TIMEOUT, errors="replace")
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)
    return proc.returncode, (proc.stdout + proc.stderr).strip()


def _remote_ref(branch: str) -> str:
    return f"refs/remotes/origin/{branch}"


def _fetch(cwd: str, branch: str) -> bool:
    return _git(cwd, "fetch", "origin", f"+refs/heads/{branch}:{_remote_ref(branch)}")[0] == 0


def head(cwd: str) -> Optional[str]:
    """The commit the checkout is on, or None outside one."""
    code, out = _git(cwd, "rev-parse", "HEAD")
    return out if code == 0 else None


def merge_start(job_dir: Path, cwd: str) -> Optional[str]:
    """The commit the step's merges begin from. A step started over in the
    worktree its first attempt left stands on the merged work already: it
    began where that attempt did."""
    now = head(cwd)
    try:
        kept = json.loads((job_dir / MERGED_FILE).read_text())
        start, end = str(kept["start"]), str(kept["end"])
    except (OSError, ValueError, KeyError, TypeError):
        start = end = ""
    # Not in a worktree made again since: that one has nothing merged yet.
    if start and _git(cwd, "merge-base", "--is-ancestor", end, "HEAD")[0] == 0:
        return start
    if now:
        # Noted before the merges too, for a runner that stops during them.
        _note_merges(job_dir, now, now)
    return now


def merges_done(job_dir: Path, cwd: str, start: Optional[str]) -> None:
    """Keep where the merges began, for when the step is started over."""
    end = head(cwd)
    if start and end:
        _note_merges(job_dir, start, end)


def _note_merges(job_dir: Path, start: str, end: str) -> None:
    (job_dir / MERGED_FILE).write_text(json.dumps({"start": start, "end": end}))


def merged_code(cwd: str, start: Optional[str]) -> bool:
    """Whether the work merged in since the commit `start` changed code, not
    prose alone. True when git can't say."""
    from workflow.deploy.loop_gate import is_code

    if not start:
        return True
    # -z: a name that isn't ASCII would come quoted, its suffix with it.
    code, out = _git(cwd, "diff", "--name-only", "-z", f"{start}...HEAD")
    return code != 0 or any(is_code(path) for path in out.split("\0") if path)


def prepare(cwd: str, work: Work, say: Callable[[str], None]) -> str:
    """Put the checkout where the step starts: on its branch, with the earlier
    steps' branches merged. Returns the repo's top folder. Raises WorkError."""
    code, top = _git(cwd, "rev-parse", "--show-toplevel")
    if code != 0 or not top:
        raise WorkError("This plan step works on code, but the runner has no checkout "
                        "of the repo here.")
    if work.branch:
        had = _fetch(cwd, work.branch)
        start = [_remote_ref(work.branch)] if had and not work.fresh else []
        # An earlier attempt's worktree may still hold the branch.
        code, out = _git(cwd, "checkout", "--ignore-other-worktrees", "-B", work.branch, *start)
        if code != 0:
            raise WorkError(f"Couldn't start the branch {work.branch}: {out[-300:]}")
        say(f"  On {work.branch}, going on from its earlier work." if start
            else f"  On a new branch, {work.branch}.")
    for branch in work.merge:
        if not _fetch(cwd, branch):
            raise WorkError(f"Couldn't fetch {branch}, the work of a step before this one.")
        code, out = _git(cwd, *_AS_RUNNER, "merge", "--no-edit", _remote_ref(branch))
        if code != 0:
            _git(cwd, "merge", "--abort")
            raise WorkError("The work of the steps before this one doesn't merge: "
                            f"{branch} conflicts with the rest. {out[-300:]}")
        say(f"  Merged {branch}.")
    return top.splitlines()[0]


def commit_leftovers(cwd: str, work: Work, say: Callable[[str], None]) -> None:
    """Commit what the agent left uncommitted, so the branch holds all of the
    step's work. Before the run's changes are collected: they count commits."""
    if not work.branch:
        return
    _git(cwd, "add", "-A")
    if _git(cwd, "diff", "--cached", "--quiet")[0] == 0:
        return
    code, _ = _git(cwd, *_AS_RUNNER, "commit", "--no-verify", "-m",
                   f"{work.branch}: work left uncommitted")
    if code == 0:
        say("  Committed what the agent left uncommitted.")


def push(cwd: str, work: Work, say: Callable[[str], None]) -> None:
    """Push the step's branch, replacing an earlier attempt's. Raises WorkError."""
    if not work.branch:
        return
    code, out = _git(cwd, "push", "--force", "origin", f"HEAD:refs/heads/{work.branch}")
    if code != 0:
        raise WorkError(f"Couldn't push {work.branch}, so the next step can't get this "
                        f"work: {out[-300:]}")
    say(f"  Pushed {work.branch}.")


# --- the hook ---------------------------------------------------------------

def hook_settings(work_file: Path) -> list:
    """The PreToolUse entry (for run_settings) that refuses edits outside the paths."""
    import shlex

    from workflow.own_module import module_args

    command = shlex.join([sys.executable, *module_args("workflow.deploy.plan_work", str(work_file))])
    return [{"matcher": EDIT_TOOLS,
             "hooks": [{"type": "command", "command": command, "timeout": 10}]}]


def decision(hook_input: dict, paths: Optional[List[str]]) -> Optional[dict]:
    """The hook output refusing this edit, or None to let it go ahead."""
    args = hook_input.get("tool_input") or {}
    file = args.get("file_path") or args.get("notebook_path")
    cwd = hook_input.get("cwd") or os.getcwd()
    if not isinstance(file, str) or not file:
        return None
    code, top = _git(cwd, "rev-parse", "--show-toplevel")
    if code != 0 or not top:
        return None
    reason = refusal(file, cwd, top.splitlines()[0], paths)
    if not reason:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                   "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def main(argv=None, stdin=None, stdout=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    try:
        work = work_of(json.loads(Path(argv[0]).read_text()))
        hook_input = json.loads(stdin.read() or "{}")
        output = decision(hook_input, work.writable_paths) if work else None
    except Exception as e:  # noqa: BLE001
        # A lane that cannot be read is not a lane that lets everything by.
        output = {"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": f"Couldn't read which paths this step may change ({e})."}}
    if output:
        stdout.write(json.dumps(output))
        stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Asking which project a folder belongs to, when a session starts in one no project has.

`wf ai` in a folder that is in no project's repositories would run as the
current project, whatever that is: its Claude account, its tasks. In a
terminal it asks instead: add the folder to a project there is, make a new
one for it, or leave it and use the current project as before.
"""

import subprocess
from pathlib import Path
from typing import Callable, Dict, List, Optional

TRACKERS = ("markdown", "linear")


def folder_of(cwd: str) -> Path:
    """What is added for `cwd`: the git repository it is in, else the folder itself."""
    try:
        top = subprocess.run(["git", "-C", cwd, "rev-parse", "--show-toplevel"],
                             capture_output=True, text=True, timeout=5)
        if top.returncode == 0 and top.stdout.strip():
            return Path(top.stdout.strip()).resolve()
    except (OSError, subprocess.SubprocessError):
        pass
    return Path(cwd).resolve()


def too_wide(folder: Path, projects: Dict[str, dict]) -> bool:
    """A folder that would take in too much if added: the home folder or one above it, or one
    holding a project's repository (every folder under it would then be that project's)."""
    home = Path.home().resolve()
    if folder == home or folder in home.parents:
        return True
    for config in projects.values():
        for repo in (config.get("repositories") or {}):
            try:
                if folder in Path(repo).expanduser().resolve().parents:
                    return True
            except OSError:
                continue
    return False


def base_branch(folder: Path) -> Optional[str]:
    """The branch work in the repository starts from; None if the folder is no repository."""
    if not (folder / ".git").exists():
        return None
    from workflow.git_utils import get_default_branch
    try:
        return get_default_branch(str(folder))
    except Exception:
        return "main"


def accounts(projects: Dict[str, dict]) -> List[tuple]:
    """The Claude config directories projects use: (directory, [projects]), each once."""
    seen: Dict[str, List[str]] = {}
    for name, config in projects.items():
        directory = config.get("claude_config_dir")
        if directory:
            seen.setdefault(str(Path(directory).expanduser()), []).append(name)
    return list(seen.items())


def new_project(name: str, tracker: str, team: str = "") -> dict:
    """A project's config, as `wf project add` makes it, with no repositories yet."""
    if tracker == "linear":
        return {"name": team.upper(), "task_backend": "linear", "linear": {"team": team.upper()},
                "repositories": {}, "git_enabled": True, "github_enabled": False}
    return {"name": name.upper(), "task_backend": "markdown", "repositories": {},
            "git_enabled": True, "github_enabled": False}


def ask_project(cwd: str, current: Optional[str], ask: Callable[[str], str] = input,
                say: Callable[[str], None] = print) -> Optional[str]:
    """Ask which project the folder `cwd` is in, adding it there (to a new project, if asked).
    Returns that project, or None to go on as before with the current one."""
    from workflow.config import load_config, save_config

    cfg = load_config()
    projects = cfg.get("projects") or {}
    folder = folder_of(cwd)
    if too_wide(folder, projects):
        return None
    names = list(projects)
    say(f"📁 {folder} is in no wf project. Which project is it?")
    for i, name in enumerate(names, 1):
        say(f"   {i}. {name}")
    say("   n. a new project")
    say(f"   Enter: none, use the current project{f' ({current})' if current else ''}")
    while True:
        answer = ask("> ").strip()
        if not answer:
            return None
        if answer.isdigit() and 1 <= int(answer) <= len(names):
            name = names[int(answer) - 1]
            break
        if answer.lower() in ("n", "new"):
            name = _ask_new(projects, ask, say)
            if name is None:
                return None
            break
        say(f"   a number from 1 to {len(names)}, n, or Enter")
    project = projects[name]
    branch = base_branch(folder)
    project.setdefault("repositories", {})[str(folder)] = {"base_branch": branch} if branch else {}
    if not project.get("default_repo"):
        project["default_repo"] = str(folder)
    cfg["projects"] = projects
    save_config(cfg)
    say(f"✅ {folder} is in project {name} now")
    return name


def _ask_new(projects: Dict[str, dict], ask, say) -> Optional[str]:
    """What the new project is: its name, where its tasks are kept, its Claude login. Put among
    `projects`; returns its name, or None if no name was given."""
    while True:
        name = ask("   Name of the new project (Enter: none after all): ").strip()
        if not name:
            return None
        if name in projects:
            say(f"   there is a project called {name} already")
            continue
        break
    team = ask("   Its tasks: a Linear team key, or Enter for local markdown tasks: ").strip()
    project = new_project(name, "linear" if team else "markdown", team)
    known = accounts(projects)
    say("   Its Claude login:")
    for i, (directory, users) in enumerate(known, 1):
        say(f"   {i}. {directory} (as {', '.join(users)})")
    fresh = str(Path(f"~/.claude-{name.lower()}").expanduser())
    say(f"   n. a login of its own, in {fresh}")
    say("   Enter: the default login, in ~/.claude")
    while True:
        answer = ask("   > ").strip()
        if not answer:
            break
        if answer.isdigit() and 1 <= int(answer) <= len(known):
            project["claude_config_dir"] = known[int(answer) - 1][0]
            break
        if answer.lower() in ("n", "new"):
            project["claude_config_dir"] = fresh
            say(f"   🔑 it starts logged out: /login in its first session")
            break
        say(f"   a number from 1 to {len(known)}, n, or Enter" if known else "   n, or Enter")
    projects[name] = project
    return name

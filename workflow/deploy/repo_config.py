"""What an agent run takes from a repo, and from skills fetched for it.

A run works on its own, so nothing it reads may widen what it can do. Two
kinds of file could:

- A repo's `.claude/settings.json`: its hooks run shell commands before the
  model says a word, and its allow rules skip the permission prompt. Runs
  start with `--setting-sources user`, which leaves that file out. It leaves
  out the repo's CLAUDE.md, skills, commands and subagents as well, so those
  come back here: the text in the system prompt (`repo_instructions`), the
  rest as a plugin named `repo` (`repo_plugin`).
- A skill's own header: `allowed-tools` pre-approves tools once the skill is
  used, and `hooks` runs commands. `without_grants` rewrites the header with
  the fields that only describe the skill. A command a skill injects with
  !`...` then runs only if the run could run it anyway: Claude Code checks it
  against the permission rules and drops the skill when none allows it.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Iterable, Optional

import yaml

# Header fields that describe a skill or command, or narrow what it can do.
SKILL_FIELDS = (
    "name", "description", "when_to_use", "argument-hint", "arguments",
    "disable-model-invocation", "user-invocable", "disallowed-tools",
    "effort", "context", "agent", "background", "paths",
    "license", "compatibility",
)
# The same for a subagent. `tools` is a limit there, not a grant.
AGENT_FIELDS = (
    "name", "description", "tools", "disallowedTools", "model", "effort",
    "color", "skills", "maxTurns", "background", "isolation",
)

_HEADER = re.compile(r"\A---[ \t]*\r?\n(.*?)^---[ \t]*(?:\r?\n|\Z)", re.S | re.M)
_FIELD = re.compile(r"^(name|description|when_to_use):[ \t]*(\S.*?)[ \t]*$", re.M)
# YAML ends a line at these too, so they can't stay inside a one-line value.
_OTHER_LINE_ENDS = re.compile("[\u0085\u2028\u2029]")

MAX_INSTRUCTIONS = 60_000

REPO_PROMPT = """\
The repository this run works in keeps instructions for agents in its
CLAUDE.md. Follow them as the project's conventions; the user's own rules win
where they differ. A line like `@path` names another file to read. The
repository's skills, commands and subagents, if it has any, are listed under
`repo:` (its `verify` skill is `repo:verify`). Its .claude/settings.json does
not apply to this run, so a command it would allow may ask first.
"""

SUBAGENT_REPO_NOTE = """\
This repository keeps instructions for agents in {files}. Read the ones that
apply to the files you work on before changing them.
"""


def _body(text: str) -> str:
    """`text` as a file with no header: a header only counts on line one."""
    return "\n" + text if text.lstrip("\ufeff").startswith("---") else text


def without_grants(text: str, fields: Iterable[str] = SKILL_FIELDS) -> str:
    """A skill, command or subagent file with only `fields` in its header.

    The header is written again from the parsed values, one line each,
    rather than edited: what another YAML reader could make of the original
    (a quoted key, an escape, a value that looks like the header's end)
    doesn't matter once nothing of it is left.
    """
    text = text.removeprefix("\ufeff")
    found = _HEADER.match(text)
    if not found:
        return _body(text)
    raw, body = found.group(1), text[found.end():]
    try:
        data = yaml.safe_load(raw)
    except yaml.YAMLError:
        data = None
    if not isinstance(data, dict):
        data = dict(_FIELD.findall(raw.replace("\r\n", "\n")))
    lines = [f"{field}: " + _OTHER_LINE_ENDS.sub(" ", json.dumps(data[field], ensure_ascii=False, default=str))
             for field in fields if data.get(field) is not None]
    if not lines:
        return _body(body)
    return "\n".join(["---", *lines, "---", ""]) + body


def only_describes(text: str) -> bool:
    """Whether a skill's file grants no tools and runs no command: what
    without_grants would take out of its header isn't there, nor a !`command`."""
    if "!`" in text or "```!" in text:
        return False
    text = text.removeprefix("\ufeff")
    found = _HEADER.match(text)
    if not found:
        return not text.lstrip("\ufeff").startswith("---")
    try:
        data = yaml.safe_load(found.group(1))
    except yaml.YAMLError:
        return False
    return data is None or isinstance(data, dict) and set(data) <= set(SKILL_FIELDS)


def _top(workdir: Path) -> Optional[Path]:
    found = subprocess.run(["git", "-C", str(workdir), "rev-parse", "--show-toplevel"],
                           capture_output=True, text=True)
    return Path(found.stdout.strip()).resolve() if found.returncode == 0 else None


def _folders(workdir: Path, top: Path) -> list:
    """`top` down to `workdir`, both included."""
    workdir = workdir.resolve()
    chain = [workdir, *workdir.parents]
    return list(reversed(chain[:chain.index(top) + 1])) if top in chain else [top]


def _inside(path: Path, top: Path) -> bool:
    """Whether `path` is a file or folder of the repo once links are followed:
    a committed link to a private key is not something to copy to the agent."""
    try:
        real = path.resolve(strict=True)
    except (OSError, RuntimeError):
        return False
    return real == top or top in real.parents


def _write_checked(source: Path, target: Path, fields: Iterable[str]) -> bool:
    try:
        text = source.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return False
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(without_grants(text, fields), encoding="utf-8")
    return True


def _add_skill(folder: Path, target: Path, top: Path) -> bool:
    """One skill: its SKILL.md rewritten, links to the files beside it."""
    skill = folder / "SKILL.md"
    if not (_inside(skill, top) and _write_checked(skill, target / "SKILL.md", SKILL_FIELDS)):
        return False
    for item in folder.iterdir():
        if item.name != "SKILL.md" and _inside(item, top):
            (target / item.name).symlink_to(item.resolve())
    return True


def repo_plugin(workdir: Path, job_dir: Path) -> Optional[Path]:
    """The repo's own skills, commands and subagents as a Claude plugin, with
    no grants in them; None when it has none.

    Read from `.claude` in the repo's top folder down to `workdir`, the
    nearest winning a shared name, as Claude Code does.
    """
    root = job_dir / "repo-plugin"
    shutil.rmtree(root, ignore_errors=True)  # from an interrupted attempt
    top = _top(workdir)
    if top is None:
        return None
    added = False
    for folder in _folders(workdir, top):
        claude = folder / ".claude"
        for skill in sorted(claude.glob("skills/*/")):
            target = root / "skills" / skill.name
            shutil.rmtree(target, ignore_errors=True)
            added |= _add_skill(skill, target, top)
        for kind, fields in (("commands", SKILL_FIELDS), ("agents", AGENT_FIELDS)):
            for source in sorted((claude / kind).rglob("*.md")):
                if _inside(source, top):
                    added |= _write_checked(source, root / kind / source.relative_to(claude / kind), fields)
    if not added:
        return None
    (root / ".claude-plugin").mkdir(parents=True, exist_ok=True)
    (root / ".claude-plugin" / "plugin.json").write_text(json.dumps(
        {"name": "repo", "version": "1.0.0",
         "description": "The repository's own skills, commands and subagents"}))
    return root


def _claude_files(workdir: Path) -> tuple:
    """(top, instruction files that apply from the start, ones for a folder
    further down)."""
    top = _top(workdir)
    if top is None:
        return None, [], []
    first = [path for folder in _folders(workdir, top)
             for path in (folder / "CLAUDE.md", folder / ".claude" / "CLAUDE.md")
             if _inside(path, top)]
    listed = subprocess.run(["git", "-C", str(top), "ls-files", "-z", "--", "*CLAUDE.md", ".claude/rules/*.md"],
                            capture_output=True, text=True)
    later = [top / name for name in listed.stdout.split("\0") if name]
    return top, first, [path for path in later if path not in first]


def repo_instructions(workdir: Path) -> str:
    """The repo's CLAUDE.md for the system prompt; "" when it has none."""
    top, first, later = _claude_files(workdir)
    if not (first or later):
        return ""
    parts = [REPO_PROMPT]
    for path in first:
        text = path.read_text(encoding="utf-8", errors="replace").strip()
        parts.append(f"{path.relative_to(top)}:\n\n{text[:MAX_INSTRUCTIONS]}\n")
    if later:
        names = "\n".join(f"- {path.relative_to(top)}" for path in later)
        parts.append("Read these before changing files they cover (a CLAUDE.md covers its folder):\n" + names + "\n")
    return "\n".join(parts)


def subagent_repo_note(workdir: Path) -> str:
    """What a subagent is told: it gets neither the system prompt nor,
    without the repo's settings source, CLAUDE.md."""
    top, first, later = _claude_files(workdir)
    files = ", ".join(str(path.relative_to(top)) for path in [*first, *later][:20])
    return SUBAGENT_REPO_NOTE.format(files=files) if files else ""


# Read by programs, never by an agent. A Read deny also refuses Edit and Write,
# and the shell commands Claude Code can follow (cat, head, sed, ...).
SECRET_FILES = (
    "~/.ssh/**", "~/.aws/**", "~/.config/gh/**", "~/.netrc",
    # Not `.env*`: .env.example is how a run learns which variables exist.
    *(f"//**/{name}" for name in (
        ".env", ".env.local", ".env.*.local", ".env.production", ".env.prod",
        ".env.staging", ".env.development")),
    # Claude Code's sign-in, in whichever config folder.
    "//**/.credentials.json",
)


# In the job folder: the header with the run's own NotesGraph token (see
# jobs.notesgraph_mcp).
RUN_TOKEN_FILE = "notesgraph-auth.json"


def secret_denies(job_dir: Path) -> list:
    """Deny rules for the files that hold secrets, the run's own included:
    mcp.json has the runner's NotesGraph token, RUN_TOKEN_FILE the run's,
    cmd.json the environment it starts with (an API key, a profile's tokens)."""
    own = [f"/{job_dir}/{name}" for name in ("mcp.json", "cmd.json", RUN_TOKEN_FILE)]
    return [f"Read({path})" for path in (*SECRET_FILES, *own)]

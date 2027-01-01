"""Claude Code skills written as notes.

A runbook is easier to keep in NotesGraph than in a repo: it is read and
edited where the rest of the knowledge lives, and agents find it by search.
But Claude Code loads skills from SKILL.md files. This bridges the two:

    wf skill from-notes

finds every note titled "Skill: <name>" and writes it as
`.claude/skills/<name>/SKILL.md` in the repo, with the frontmatter Claude
Code wants. Run it again after editing a note and the file follows; a file
that already matches is left alone. The note stays the source; the file
says so in a comment, so nobody edits the copy.

`--check` compares each file with what its note would write, byte for byte,
and writes nothing: a missing file, a stale one (the note changed, or the
copy was edited) and an orphan (its note was renamed or deleted) fail it.

NotesGraph renders the same notes for its own runs, in skill-notes.ts of the
notes-graph repo; the "Description:", "When to use:" and "Paths:" lines are
read by the same rules in both.
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional

from workflow.deploy.notes import NotesReader

SKILL_TITLE_PREFIX = "Skill:"
# Claude Code reads a project's skills from here.
DEFAULT_SKILLS_DIR = Path(".claude") / "skills"
# Claude Code picks a skill by its description and cuts it at 1,536
# characters in its listing; the Agent Skills spec allows 1,024. The smaller
# keeps the file valid for any agent. Longer is cut at a word.
MAX_DESCRIPTION_CHARS = 1024
# What that listing shows of the description and when_to_use together.
MAX_LISTING_CHARS = 1536
# The Agent Skills spec's limit on a name, which is also the directory's.
MAX_NAME_CHARS = 64
# The comment render_skill writes under the frontmatter: the note's title and id.
_SOURCE_COMMENT = re.compile(r'^<!-- From the NotesGraph note "(.*)" \(([^()\s]+)\)\. ', re.MULTILINE)


@dataclass
class SkillNote:
    doc_id: str
    title: str          # the note's full title, "Skill: Deploy steps"
    name: str           # the skill's name, "deploy-steps"


@dataclass
class SyncResult:
    skill: SkillNote
    path: Path
    status: str         # created | updated | unchanged


def skill_name(title: str) -> str:
    """"Skill: Deploy to prod!" -> "deploy-to-prod": what Claude Code allows
    as a skill name, and the directory it lives in."""
    rest = title.strip()
    if rest[:len(SKILL_TITLE_PREFIX)].casefold() == SKILL_TITLE_PREFIX.casefold():
        rest = rest[len(SKILL_TITLE_PREFIX):]
    slug = re.sub(r"[^a-z0-9]+", "-", rest.casefold()).strip("-")
    if len(slug) > MAX_NAME_CHARS:
        head = slug[:MAX_NAME_CHARS + 1]
        slug = head.rsplit("-", 1)[0] if "-" in head else slug[:MAX_NAME_CHARS]
    return slug


def is_skill_title(title: str) -> bool:
    return (title or "").strip()[:len(SKILL_TITLE_PREFIX)].casefold() == SKILL_TITLE_PREFIX.casefold() \
        and bool(skill_name(title))


def list_skill_notes(reader: NotesReader) -> list:
    """Every "Skill: …" note in the workspace, by title."""
    found, seen = [], set()
    for hit in reader.search(SKILL_TITLE_PREFIX):
        title = hit.get("title") or ""
        if not is_skill_title(title) or hit["docId"] in seen:
            continue
        seen.add(hit["docId"])
        found.append(SkillNote(doc_id=hit["docId"], title=title.strip(), name=skill_name(title)))
    return sorted(found, key=lambda s: s.name)


def _field_line(label: str) -> re.Pattern:
    """A "<label>: …" line, its label bold or not. Emphasis after the colon is
    the label's only when it closes what opened before it: in "Paths:**/*.ts"
    it is the glob's."""
    return re.compile(rf"^\s*([*_]{{0,2}}){label}(?:\1\s*:|\s*:\1|\s*:)\s*(.*)$", re.IGNORECASE)


_DESCRIPTION_LINE = _field_line("description")
_WHEN_TO_USE_LINE = _field_line("when to use")
_PATHS_LINE = _field_line("paths")


def _take_field(lines: list, pattern: re.Pattern, read: Callable):
    """Take the first line outside code that matches `pattern` out of `lines`
    and return what `read` makes of its text. A line `read` makes nothing of
    stays where it is."""
    fence = False
    for at, line in enumerate(lines):
        if re.match(r"\s*(```|~~~)", line):
            fence = not fence
        match = None if fence else pattern.match(line)
        value = read(match.group(2)) if match else None
        if value:
            del lines[at]
            return value
    return None


def _read_paths(value: str) -> list:
    """The globs of a "Paths:" line, split at the commas outside braces.

    Empty for prose ("Paths: see below"), told by a space inside an entry:
    Claude Code offers a skill with `paths` only for files that match, so
    prose read as a glob would hide the skill for good."""
    globs = [g.strip() for g in re.split(r",(?![^{}]*\})", value.replace("`", ""))]
    globs = [g for g in globs if g]
    return [] if any(re.search(r"\s", g) for g in globs) else globs


def _plain(text: str) -> str:
    """Inline markdown as plain text."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\*\*|__|~~|`", "", text)
    text = re.sub(r"(^|\W)[*_]([^*_]+)[*_](?=\W|$)", r"\1\2", text)
    return _square_placeholders(" ".join(text.split()))


def _square_placeholders(line: str) -> str:
    """Claude Code shows < and > in its listing as &lt; and &gt;; "<name>"
    reads as "[name]"."""
    return re.sub(r"<(\w[^<>]{0,40})>", r"[\1]", line)


def _cut_at_word(line: str, room: int) -> str:
    """The first `room` characters, back to a whole word, and an ellipsis."""
    return line[:room].rsplit(" ", 1)[0].rstrip(" ,;:") + "…"


def _clip_description(line: str) -> str:
    return line if len(line) <= MAX_DESCRIPTION_CHARS else _cut_at_word(line, MAX_DESCRIPTION_CHARS)


def description_of(markdown: str) -> str:
    """The first paragraph of prose: what Claude Code shows for the skill."""
    for block in re.split(r"\n\s*\n", markdown.strip()):
        line = " ".join(block.split())
        if not line or line.startswith(("#", "```", "---", "|", "<!--")):
            continue
        return _clip_description(_square_placeholders(re.sub(r"^[-*>]\s+", "", line)))
    return ""


def _yaml_text(value: str) -> str:
    """A string as a YAML scalar, quoted when it would otherwise be read
    as something else (a colon, a leading quote or dash)."""
    if re.search(r"[:#\"'\[\]{}&*!|>%@`]|^[-?]|^\s|\s$", value) or not value:
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
    return value


def render_skill(skill: SkillNote, markdown: str) -> str:
    """The SKILL.md for a note: frontmatter, a where-it-came-from note, the text.

    A "Description:" line wins over the first paragraph; "When to use:" becomes
    `when_to_use` and "Paths:" `paths`. Those lines leave the text.
    `allowed-tools` is never written: a skill describes work, it doesn't widen
    what a run may do."""
    lines = re.sub(r"\r\n?", "\n", markdown).split("\n")
    paths = _take_field(lines, _PATHS_LINE, _read_paths)
    when_to_use = _take_field(lines, _WHEN_TO_USE_LINE, _plain)
    described = _take_field(lines, _DESCRIPTION_LINE, _plain)
    body = "\n".join(lines).strip()
    description = _clip_description(described) if described else description_of(body) or skill.title
    header = [f"name: {skill.name}", f"description: {_yaml_text(description)}"]
    # JSON strings and arrays are YAML too, so any text is safe here.
    if when_to_use:
        left = MAX_LISTING_CHARS - len(description)
        if len(when_to_use) > left:
            when_to_use = _cut_at_word(when_to_use, left - 1)
        header.append(f"when_to_use: {json.dumps(when_to_use, ensure_ascii=False)}")
    if paths:
        header.append(f"paths: {json.dumps(paths, ensure_ascii=False)}")
    return (
        "---\n" + "\n".join(header) + "\n---\n"
        f"<!-- From the NotesGraph note \"{skill.title}\" ({skill.doc_id}). "
        "Edit the note, then run `wf skill from-notes`; edits here are overwritten. -->\n\n"
        f"{body}\n"
    )


def sync_skills(reader: NotesReader, dest: Path, names: Optional[Iterable[str]] = None,
                write: bool = True) -> list:
    """Write each skill note under `dest/<name>/SKILL.md`; returns what happened.

    `names` limits it to those skills; a name with no note raises so a typo
    isn't a silent no-op. With `write` off nothing is written, and a file
    that would be created is "missing", one that would be rewritten "stale".
    """
    notes = list_skill_notes(reader)
    if names is not None:
        wanted = {skill_name(n) for n in names}
        by_name = {s.name: s for s in notes}
        missing = sorted(wanted - by_name.keys())
        if missing:
            raise LookupError(
                f"no note titled \"{SKILL_TITLE_PREFIX} …\" for: {', '.join(missing)}")
        notes = [by_name[n] for n in sorted(wanted)]

    results = []
    for skill in notes:
        rendered = render_skill(skill, reader.read(skill.doc_id))
        path = dest / skill.name / "SKILL.md"
        if path.exists():
            if path.read_text(encoding="utf-8") == rendered:
                status = "unchanged"
            else:
                status = "updated" if write else "stale"
        else:
            status = "created" if write else "missing"
        if write and status != "unchanged":
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(rendered, encoding="utf-8")
        results.append(SyncResult(skill=skill, path=path, status=status))
    return results


def written_from(path: Path) -> Optional[tuple]:
    """(note title, docId) a SKILL.md says it was written from; None for one
    written by hand."""
    try:
        found = _SOURCE_COMMENT.search(path.read_text(encoding="utf-8"))
    except OSError:
        return None
    return (found.group(1), found.group(2)) if found else None


def find_orphans(reader: NotesReader, notes: list, dest: Path) -> list:
    """SKILL.md files under `dest` written from a note that is no longer the
    skill by that name: renamed, retitled or deleted. Hand-written skills
    are not looked at."""
    current = {(s.doc_id, s.name) for s in notes}
    orphans = []
    for path in sorted(Path(dest).glob("*/SKILL.md")):
        source = written_from(path)
        if not source or (source[1], path.parent.name) in current:
            continue
        # `notes` comes from one keyword search, which can stop short; look
        # the note up by its own title before calling it gone.
        title, doc_id = source
        if any(hit.get("docId") == doc_id and is_skill_title(hit.get("title") or "")
               and skill_name(hit["title"]) == path.parent.name
               for hit in reader.search(title)):
            continue
        orphans.append(path)
    return orphans


def run_from_notes(names: Iterable[str], dest: Optional[Path], list_only: bool,
                   reader: Optional[NotesReader] = None, echo=print, check: bool = False) -> int:
    """`wf skill from-notes`: sync (or with `list_only`, show) the skill notes.

    With `check`, write nothing and fail when a file differs from its note,
    is missing, or is an orphan. Returns the exit code. `reader` defaults to
    the configured workspace.
    """
    from workflow.deploy.registry.notesgraph import NotesGraphError

    try:
        if reader is None:
            from workflow.config import load_effective_config
            from workflow.deploy.notes import reader_from_config
            reader = reader_from_config(load_effective_config())
        if list_only:
            notes = list_skill_notes(reader)
            if not notes:
                echo(f'No notes titled "{SKILL_TITLE_PREFIX} <name>" in the workspace.')
                return 0
            for skill in notes:
                echo(f"{skill.name:24} {skill.title}  ({skill.doc_id})")
            return 0
        dest = Path(dest) if dest else default_skills_dir()
        names = list(names)
        results = sync_skills(reader, dest, names or None, write=not check)
        # Only a full run knows every skill there should be.
        orphans = [] if names else find_orphans(reader, [r.skill for r in results], dest)
    except (NotesGraphError, LookupError) as e:
        echo(f"❌ {e}")
        return 1
    if not results and not orphans:
        echo(f'No notes titled "{SKILL_TITLE_PREFIX} <name>" in the workspace. '
             "Title a note that way and run this again.")
        return 0
    marks = {"created": "+", "updated": "~", "unchanged": "=", "missing": "-", "stale": "~"}
    for result in results:
        if check and result.status == "unchanged":
            continue
        echo(f"{marks[result.status]} {result.skill.name:24} {result.status:9} {result.path}")
    for path in orphans:
        echo(f"! {path.parent.name:24} {'orphan':9} {path}")
    if check:
        drift = sum(r.status != "unchanged" for r in results)
        if not drift and not orphans:
            echo(f"{len(results)} skill(s) match their notes")
            return 0
        found = [f"{drift} of {len(results)} skill(s) differ from their notes"] if drift else []
        found += [f"{len(orphans)} orphan(s) whose note is gone or renamed"] if orphans else []
        fix = ["Run `wf skill from-notes` to rewrite them"] if drift else []
        fix += ["delete the orphans by hand" if drift else "Delete them by hand"] if orphans else []
        echo("; ".join(found) + ". " + "; ".join(fix) + ".")
        return 1
    changed = sum(r.status != "unchanged" for r in results)
    echo(f"{len(results)} skill(s), {changed} written to {dest}")
    if orphans:
        echo(f"{len(orphans)} orphan(s): written from a note that is gone or renamed. "
             "Nothing deletes them; delete them by hand.")
    return 0


def default_skills_dir(cwd: Optional[Path] = None) -> Path:
    """`.claude/skills` at the root of the repo `cwd` is in, else under `cwd`."""
    import subprocess

    cwd = Path(cwd or Path.cwd())
    top = subprocess.run(["git", "-C", str(cwd), "rev-parse", "--show-toplevel"],
                         capture_output=True, text=True)
    root = Path(top.stdout.strip()) if top.returncode == 0 and top.stdout.strip() else cwd
    return root / DEFAULT_SKILLS_DIR

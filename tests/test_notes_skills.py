"""Tests for `wf skill from-notes`: "Skill: …" notes written as SKILL.md files."""

from pathlib import Path

import pytest
import yaml

from workflow import notes_skills as ns
from workflow.deploy.registry.notesgraph import NotesGraphError


class FakeReader:
    """A NotesReader over a dict of notes; no network."""

    def __init__(self, notes):
        self.notes = notes
        self.reads = 0

    def search(self, query):
        return [{"docId": doc_id, "title": note["title"]} for doc_id, note in self.notes.items()
                if query.casefold() in note["title"].casefold()]

    def read(self, doc_id):
        self.reads += 1
        return self.notes[doc_id]["markdown"]


DEPLOY = """\
# Deploying to prod

Deploy the notes app to production: build, push, verify. Never on a Friday.

1. `scripts/deploy-prod.sh`
2. Open https://app.notesgraph.com/ and check the version in the footer.
"""

BOARD_LOOP = "Work the board top to bottom.\n\nPull one card, finish it, report."


def notes():
    return {
        "d-deploy": {"title": "Skill: Deploy to prod", "markdown": DEPLOY},
        "d-loop": {"title": "skill: Board loop", "markdown": BOARD_LOOP},
        "d-plain": {"title": "Skills I want to learn", "markdown": "piano"},
        "d-empty": {"title": "Skill:", "markdown": "nothing"},
    }


def test_a_skill_note_is_known_by_its_title_prefix():
    assert ns.skill_name("Skill: Deploy to prod!") == "deploy-to-prod"
    assert ns.skill_name("skill:  Board / loop") == "board-loop"
    assert ns.is_skill_title("Skill: Deploy")
    assert not ns.is_skill_title("Skills I want to learn")
    assert not ns.is_skill_title("Skill:"), "a prefix with no name is no skill"


def test_a_long_title_makes_a_name_of_at_most_64_characters_cut_at_a_word():
    """The Agent Skills spec allows a name (and so its directory) 64 characters."""
    name = ns.skill_name("Skill: " + "Deploy the notes app to production and check the footer version twice")
    assert len(name) <= ns.MAX_NAME_CHARS
    assert name == "deploy-the-notes-app-to-production-and-check-the-footer-version"
    assert ns.skill_name("Skill: " + "x" * 80) == "x" * ns.MAX_NAME_CHARS


def test_only_skill_notes_are_listed_sorted_by_name():
    found = ns.list_skill_notes(FakeReader(notes()))
    assert [(s.name, s.doc_id) for s in found] == [("board-loop", "d-loop"), ("deploy-to-prod", "d-deploy")]


def test_the_description_is_the_first_prose_paragraph():
    assert ns.description_of(DEPLOY) == \
        "Deploy the notes app to production: build, push, verify. Never on a Friday."
    assert ns.description_of("# Only a heading") == ""
    long = "word " * 300
    cut = ns.description_of(long)
    assert len(cut) <= ns.MAX_DESCRIPTION_CHARS + 1 and cut.endswith("…")


def test_a_description_keeps_its_when_to_use_part():
    """Claude Code picks a skill by its description, so the part after the
    first sentence (when to use it) has to survive. The listing allows 1,536
    characters and the Agent Skills spec 1,024; a few hundred is no reason to cut."""
    para = ("Use when asked for a retrospective on a session or on the notes: read what "
            "actually happened, then suggest changes to the agent's environment. "
            + "Skip it for a one-line fix or a question about the code. " * 6).strip()
    assert 400 < len(para) < 1024
    assert ns.description_of(para) == para


def test_placeholders_in_a_description_use_square_brackets():
    """Claude Code shows < and > in a description as &lt; and &gt;."""
    assert ns.description_of('Files "Skill: <name>" notes into <repo>/.claude/skills. a -> b') == \
        'Files "Skill: [name]" notes into [repo]/.claude/skills. a -> b'


def test_the_file_has_claude_codes_frontmatter_and_says_where_it_came_from():
    skill = ns.SkillNote(doc_id="d-deploy", title="Skill: Deploy to prod", name="deploy-to-prod")
    text = ns.render_skill(skill, DEPLOY)
    head, body = text.split("---\n", 2)[1:]
    assert head == ('name: deploy-to-prod\n'
                    'description: "Deploy the notes app to production: build, push, verify. '
                    'Never on a Friday."\n')
    assert body.startswith('<!-- From the NotesGraph note "Skill: Deploy to prod" (d-deploy).')
    assert body.rstrip().endswith("check the version in the footer.")


def test_a_description_without_yaml_specials_is_left_bare():
    skill = ns.SkillNote(doc_id="d", title="Skill: Board loop", name="board-loop")
    assert "description: Work the board top to bottom.\n" in ns.render_skill(skill, BOARD_LOOP)


def rendered(markdown):
    """(frontmatter as YAML reads it, the note's text) of a rendered skill."""
    skill = ns.SkillNote(doc_id="d", title="Skill: Migrations", name="migrations")
    head, rest = ns.render_skill(skill, markdown).split("---\n", 2)[1:]
    return yaml.safe_load(head), rest.split("-->\n\n", 1)[1]


def test_paths_and_when_to_use_lines_become_frontmatter_and_leave_the_body():
    """The same note as NotesGraph's own exporter is tested with (skill-notes.spec.ts)."""
    fields, body = rendered(
        "Paths: `db/**/*.sql`, src/*.{ts,tsx}, **/__tests__/**\n"
        '**When to use:** "add a column", or a *new* table: any schema change.\n\n'
        "Write the migration first.\n\nThen run it.")
    assert fields == {
        "name": "migrations",
        "description": "Write the migration first.",
        "when_to_use": '"add a column", or a new table: any schema change.',
        "paths": ["db/**/*.sql", "src/*.{ts,tsx}", "**/__tests__/**"],
    }
    assert body == "Write the migration first.\n\nThen run it.\n"


def test_a_description_line_wins_over_the_first_paragraph_and_leaves_the_body():
    fields, body = rendered("Some words.\n\n**Description:** Use for <name>, see [docs](http://x).\n\nSteps.")
    assert fields["description"] == "Use for [name], see docs."
    assert "Description" not in body and body.startswith("Some words.") and body.endswith("Steps.\n")


@pytest.mark.parametrize("line, globs", [
    ("**Paths:** **/*.ts", ["**/*.ts"]),
    ("**Paths**: src/**", ["src/**"]),
    ("paths:**/*.ts", ["**/*.ts"]),
])
def test_a_paths_label_may_be_bold_and_a_glob_may_follow_it_with_no_space(line, globs):
    assert rendered(line)[0]["paths"] == globs


def test_prose_an_empty_label_and_code_are_not_read_as_frontmatter():
    markdown = ("Paths: see the table below.\n\nWhen to use:\n\n- After a merge\n\n"
                "```yaml\npaths: src/**\nwhen to use: never\ndescription: not this\n```")
    fields, body = rendered(markdown)
    assert fields == {"name": "migrations", "description": "Paths: see the table below."}
    assert body == markdown + "\n"


def test_an_allowed_tools_line_grants_nothing_and_stays_in_the_body():
    fields, body = rendered("Look around.\n\nAllowed-tools: Bash(rm:*)")
    assert list(fields) == ["name", "description"]
    assert "Allowed-tools: Bash(rm:*)" in body


def test_a_long_when_to_use_is_cut_to_what_the_skill_listing_has_left():
    fields, _ = rendered("When to use: " + "case " * 400 + "\n\n" + "word " * 400)
    assert fields["when_to_use"].endswith("case…")
    assert len(fields["description"]) + len(fields["when_to_use"]) <= 1536
    fits = ("case " * 200).strip()
    assert rendered(f"When to use: {fits}\n\nShort.")[0]["when_to_use"] == fits


def test_sync_writes_each_skill_and_leaves_a_matching_file_alone(tmp_path):
    reader = FakeReader(notes())
    first = ns.sync_skills(reader, tmp_path)
    assert [(r.skill.name, r.status) for r in first] == \
        [("board-loop", "created"), ("deploy-to-prod", "created")]
    assert (tmp_path / "deploy-to-prod" / "SKILL.md").read_text().endswith("footer.\n")

    again = ns.sync_skills(reader, tmp_path)
    assert [r.status for r in again] == ["unchanged", "unchanged"]

    reader.notes["d-loop"]["markdown"] = BOARD_LOOP + "\n\nThen stop."
    third = ns.sync_skills(reader, tmp_path)
    assert [(r.skill.name, r.status) for r in third] == \
        [("board-loop", "updated"), ("deploy-to-prod", "unchanged")]
    assert (tmp_path / "board-loop" / "SKILL.md").read_text().endswith("Then stop.\n")


def test_sync_can_be_limited_to_named_skills_and_a_typo_is_an_error(tmp_path):
    reader = FakeReader(notes())
    done = ns.sync_skills(reader, tmp_path, ["Deploy to prod"])
    assert [r.skill.name for r in done] == ["deploy-to-prod"]
    assert not (tmp_path / "board-loop").exists()
    with pytest.raises(LookupError, match="deploy-to-prd"):
        ns.sync_skills(reader, tmp_path, ["deploy-to-prd"])


def test_check_compares_each_file_with_its_note_byte_for_byte_and_writes_nothing(tmp_path):
    reader = FakeReader(notes())
    lines = []
    assert ns.run_from_notes([], tmp_path, False, reader=reader, echo=lines.append, check=True) == 1
    assert lines[:2] == ["- board-loop               missing   " + str(tmp_path / "board-loop" / "SKILL.md"),
                         "- deploy-to-prod           missing   " + str(tmp_path / "deploy-to-prod" / "SKILL.md")]
    assert "wf skill from-notes" in lines[-1]
    assert not list(tmp_path.iterdir()), "a check writes nothing"

    ns.sync_skills(reader, tmp_path)
    lines.clear()
    assert ns.run_from_notes([], tmp_path, False, reader=reader, echo=lines.append, check=True) == 0
    assert lines == ["2 skill(s) match their notes"]

    hand_edited = tmp_path / "deploy-to-prod" / "SKILL.md"
    hand_edited.write_text(hand_edited.read_text() + "One more line.\n")
    lines.clear()
    assert ns.run_from_notes([], tmp_path, False, reader=reader, echo=lines.append, check=True) == 1
    assert lines[0] == "~ deploy-to-prod           stale     " + str(hand_edited)
    assert hand_edited.read_text().endswith("One more line.\n"), "a check leaves a drifted file alone"


def test_a_skill_file_whose_note_was_renamed_or_deleted_is_an_orphan(tmp_path):
    reader = FakeReader(notes())
    ns.sync_skills(reader, tmp_path)
    reader.notes["d-loop"]["title"] = "Skill: Card loop"
    del reader.notes["d-deploy"]
    (tmp_path / "hand-written").mkdir()
    (tmp_path / "hand-written" / "SKILL.md").write_text("---\nname: hand-written\n---\nMine.\n")

    lines = []
    assert ns.run_from_notes([], tmp_path, False, reader=reader, echo=lines.append, check=True) == 1
    assert "! board-loop               orphan    " + str(tmp_path / "board-loop" / "SKILL.md") in lines
    assert "! deploy-to-prod           orphan    " + str(tmp_path / "deploy-to-prod" / "SKILL.md") in lines
    assert not any("hand-written" in line for line in lines), "a skill not made from a note is not ours"

    lines.clear()
    assert ns.run_from_notes([], tmp_path, False, reader=reader, echo=lines.append) == 0
    assert "+ card-loop                created   " + str(tmp_path / "card-loop" / "SKILL.md") in lines
    assert any(line.startswith("! board-loop") and "orphan" in line for line in lines)
    assert (tmp_path / "board-loop" / "SKILL.md").exists(), "an orphan is reported, never deleted"
    assert "delete" in lines[-1]

    lines.clear()
    assert ns.run_from_notes([], tmp_path, False, reader=reader, echo=lines.append, check=True) == 1
    assert lines[-1] == "2 orphan(s) whose note is gone or renamed. Delete them by hand.", \
        "with only orphans left there is nothing for from-notes to rewrite"


def test_the_default_destination_is_the_repos_claude_skills(tmp_path):
    import subprocess
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    inner = tmp_path / "a" / "b"
    inner.mkdir(parents=True)
    assert ns.default_skills_dir(inner) == tmp_path / ".claude" / "skills"
    plain = tmp_path.parent / f"{tmp_path.name}-plain"
    plain.mkdir()
    assert ns.default_skills_dir(plain) == plain / ".claude" / "skills"


def test_the_command_reports_what_it_wrote(tmp_path):
    lines = []
    code = ns.run_from_notes([], tmp_path, False, reader=FakeReader(notes()), echo=lines.append)
    assert code == 0
    assert lines[0].startswith("+ board-loop") and "created" in lines[0]
    assert lines[-1] == f"2 skill(s), 2 written to {tmp_path}"

    lines.clear()
    assert ns.run_from_notes([], None, True, reader=FakeReader(notes()), echo=lines.append) == 0
    assert lines == ["board-loop               skill: Board loop  (d-loop)",
                     "deploy-to-prod           Skill: Deploy to prod  (d-deploy)"]


def test_the_command_says_when_there_is_nothing_or_notesgraph_is_down(tmp_path):
    lines = []
    assert ns.run_from_notes([], tmp_path, False, reader=FakeReader({}), echo=lines.append) == 0
    assert "Title a note that way" in lines[0]

    class Down:
        def search(self, q):
            raise NotesGraphError("NotesGraph unreachable")
    lines.clear()
    assert ns.run_from_notes([], tmp_path, False, reader=Down(), echo=lines.append) == 1
    assert lines == ["❌ NotesGraph unreachable"]
    assert not list(Path(tmp_path).iterdir())

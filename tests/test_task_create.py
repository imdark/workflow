"""`wf task create` creates the task in the project's own backend, under that backend's key.

A Linear project's task is a Linear issue in its team (PEN-7), a markdown project's a file keyed by the project's
name. The project comes from --project, else the session's (WF_PROJECT), else the folder's, else the current one.
"""
from __future__ import annotations

import json
from datetime import date

import pytest
import yaml
from typer.testing import CliRunner

from workflow import cli, projects
from workflow.backends.base import Issue

runner = CliRunner()


class FakeBackend:
    """Records what the command asked of the backend; the key prefix tells which store it went to."""

    def __init__(self, cfg, templates=False):
        self.cfg, self.created, self.updated = cfg, [], []
        if templates:                         # only the markdown backend has templates and update_task
            self.create_from_template = lambda template, title, project=None: Issue(f"{project}-T", title, "")
            self.update_task = self._update_task

    def create_issue(self, summary, description, issue_type="Task", project_key=None):
        self.created.append({"summary": summary, "description": description, "issue_type": issue_type,
                             "project_key": project_key})
        return Issue(f"{(project_key or 'TASK').upper()}-7", summary, description)

    def _update_task(self, key, updates):
        self.updated.append((key, updates))
        return True


@pytest.fixture
def world(tmp_path, monkeypatch):
    cfg_path = tmp_path / "config.yaml"
    monkeypatch.setattr("workflow.config.CFG", cfg_path)
    robots = tmp_path / "robots"
    robots.mkdir()
    (tmp_path / "elsewhere").mkdir()
    cfg_path.write_text(yaml.dump({
        "task_backend": "markdown",
        "projects": {
            "work": {"name": "PEN", "task_backend": "linear", "linear": {"team": "PEN"},
                     "repositories": {str(robots): {"base_branch": "main"}}},
            "personal": {"name": "PERSONAL", "task_backend": "markdown", "repositories": {}},
        },
    }))
    state = tmp_path / "state.yaml"
    monkeypatch.setattr("workflow.state.STATE", state)
    state.write_text(yaml.dump({"current_project": "personal"}))
    monkeypatch.delenv(projects.PROJECT_ENV, raising=False)
    for name in ("NOTESGRAPH_WORKSPACE", "NOTESGRAPH_URL", "NOTESGRAPH_TOKEN",    # never the real workspace
                 "NOTESGRAPH_RUN", "NOTESGRAPH_RUN_URL", "NOTESGRAPH_RUN_TITLE"):   # nor this session's own run
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path / "elsewhere")
    made = []

    def get_backend(cfg, force_type=None):
        b = FakeBackend(cfg, templates=(force_type or cfg.get("task_backend")) == "markdown")
        made.append((force_type or cfg.get("task_backend"), b))
        return b

    monkeypatch.setattr(cli, "get_backend", get_backend)
    return type("W", (), {"root": tmp_path, "made": made})()


def _create(*args):
    return runner.invoke(cli.task_app, ["create", "E2E harness", "-d", "why", *args])


def test_project_option_creates_in_that_projects_backend_under_its_team_key(world):
    r = _create("--project", "work")
    assert r.exit_code == 0, r.output
    kind, backend = world.made[-1]
    assert kind == "linear" and backend.cfg["linear"]["team"] == "PEN"
    assert backend.created == [{"summary": "E2E harness", "description": "why", "issue_type": "Task",
                                "project_key": "PEN"}]
    assert "Created task: PEN-7" in r.output and "Project: work (linear)" in r.output


def test_the_sessions_project_is_used_in_any_folder(world, monkeypatch):
    monkeypatch.setenv(projects.PROJECT_ENV, "work")               # what wf ai / claude put in the session
    r = _create()
    assert r.exit_code == 0, r.output
    assert world.made[-1][0] == "linear" and world.made[-1][1].created[0]["project_key"] == "PEN"
    assert "PEN-7" in r.output


def test_the_folders_project_is_used_over_the_current_one(world, monkeypatch):
    monkeypatch.chdir(world.root / "robots")
    r = _create()
    assert r.exit_code == 0, r.output
    assert world.made[-1][0] == "linear" and "PEN-7" in r.output


def test_a_markdown_project_keeps_its_name_as_the_key_and_takes_labels(world):
    r = _create("--project", "personal", "--labels", "a, b", "--priority", "High")
    assert r.exit_code == 0, r.output
    kind, backend = world.made[-1]
    assert kind == "markdown" and backend.created[0]["project_key"] == "personal"
    assert backend.updated == [("PERSONAL-7", {"labels": ["a", "b"], "priority": "High"})]


def test_labels_on_a_linear_project_are_said_to_be_unsupported_not_dropped_silently(world):
    r = _create("--project", "work", "--labels", "x")
    assert r.exit_code == 0 and "labels and priority are set on markdown tasks only" in r.output


def test_an_unknown_project_is_refused_before_anything_is_created(world):
    r = _create("--project", "nope")
    assert r.exit_code == 1 and "No project named 'nope'" in r.output and world.made == []


class FakeNotes:
    """A NotesGraph workspace of notes keyed by title.

    With `journals`, it has the server's ensure_journal, which makes a missing
    day with the app's outline; without it, the tool is unknown, as on a
    server from before it. With `append` (the default) it has
    append_to_section, applied here to the note's markdown the way the server
    adds blocks. Rewriting an existing note with update_document fails the
    test: that is what lost content on real journal pages.
    """

    def __init__(self, notes=None, journals=False, outline="## Work\n\n- [ ] \n\n## Inbox\n\n- [ ] \n",
                 append=True):
        self.notes = dict(notes or {})
        self.calls = []
        self.journals, self.outline, self.append = journals, outline, append

    def find(self, title):
        return {"docId": title, "title": title} if title in self.notes else None

    def read(self, doc_id):
        return self.notes[doc_id]

    def call(self, tool, args):
        self.calls.append(tool)
        if tool == "ensure_journal":
            if not self.journals:
                from workflow.deploy.notes import NotesGraphError
                raise NotesGraphError("Unknown tool: ensure_journal")
            created = args["date"] not in self.notes
            if created:
                self.notes[args["date"]] = self.outline
            return json.dumps({"docId": args["date"], "title": args["date"], "created": created})
        if tool == "create_document":
            self.notes[args["title"]] = args["content"]
            return json.dumps({"docId": args["title"]})
        if tool == "append_to_section":
            from workflow.deploy.notes import NotesGraphError
            from workflow.journal import insert_task
            if not self.append:
                raise NotesGraphError("Unknown tool: append_to_section")
            for line in args["lines"]:
                self.notes[args["docId"]] = insert_task(
                    self.notes[args["docId"]], args["heading"], f"- [ ] {line}")
            return json.dumps({"success": True})
        raise AssertionError(f"{tool} would rewrite note {args.get('docId')!r}")


@pytest.fixture
def notes(monkeypatch):
    fake = FakeNotes({date.today().isoformat(): "## Work\n\n- [ ] \n\n## workflow\n\n- [ ] older\n\n### todos:\n"})
    monkeypatch.setattr("workflow.cli_notes.reader_from_env", lambda: fake)
    return fake


def test_a_task_made_in_a_wf_ai_session_is_listed_in_todays_journal_under_its_repo(world, notes, monkeypatch):
    workflow_repo = world.root / "workflow"
    workflow_repo.mkdir()
    cfg = yaml.safe_load((world.root / "config.yaml").read_text())
    cfg["projects"]["personal"]["repositories"] = {str(workflow_repo): {}}
    (world.root / "config.yaml").write_text(yaml.dump(cfg))
    monkeypatch.chdir(workflow_repo)
    monkeypatch.setenv(projects.PROJECT_ENV, "personal")
    r = _create()
    assert r.exit_code == 0, r.output
    assert notes.notes[date.today().isoformat()] == (
        "## Work\n\n- [ ] \n\n## workflow\n\n- [ ] older\n- [ ] PERSONAL-7 E2E harness\n\n### todos:\n")
    assert "Journal: under 'workflow'" in r.output


def test_outside_a_session_the_journal_is_left_alone_unless_asked(world, notes):
    assert _create("--project", "personal").exit_code == 0
    assert notes.calls == []
    r = _create("--project", "personal", "--journal")
    assert r.exit_code == 0, r.output
    assert "- [ ] PERSONAL-7 E2E harness" in notes.notes[date.today().isoformat()]


def test_a_session_task_with_no_reachable_notesgraph_is_still_created(world, monkeypatch):
    monkeypatch.setenv(projects.PROJECT_ENV, "personal")
    r = _create()
    assert r.exit_code == 0 and "Created task: PERSONAL-7" in r.output
    assert "Not added to today's journal" in r.output


def test_a_template_on_a_linear_project_is_refused(world):
    r = _create("--project", "work", "--template", "bug")
    assert r.exit_code == 1 and "Templates exist for markdown projects only" in r.output
    r = _create("--project", "personal", "--template", "bug")
    assert r.exit_code == 0 and "personal-T" in r.output


@pytest.fixture
def two_repos(world):
    """personal owns notes-graph and workflow, like the real config: one wf project, two journal headings."""
    for name in ("notes-graph", "workflow"):
        (world.root / name).mkdir()
    cfg = yaml.safe_load((world.root / "config.yaml").read_text())
    cfg["projects"]["personal"]["repositories"] = {str(world.root / "notes-graph"): {},
                                                   str(world.root / "workflow"): {}}
    (world.root / "config.yaml").write_text(yaml.dump(cfg))
    return world


def test_repo_files_the_task_under_that_repos_heading_and_tags_it_to_start_there(two_repos, notes, monkeypatch):
    # Filed from a notes-graph session, for the workflow repo of the same project.
    monkeypatch.chdir(two_repos.root / "notes-graph")
    monkeypatch.setenv(projects.PROJECT_ENV, "personal")
    r = _create("--repo", "workflow")
    assert r.exit_code == 0, r.output
    day = notes.notes[date.today().isoformat()]
    assert "## workflow\n\n- [ ] older\n- [ ] PERSONAL-7 E2E harness #repo:workflow\n" in day
    assert "Journal: under 'workflow'" in r.output
    created = two_repos.made[-1][1].created[0]
    assert created["description"] == "why\n\n#repo:workflow"     # so `wf start` goes to that repo too


def test_repo_alone_picks_the_project_that_owns_it(two_repos, notes, monkeypatch):
    monkeypatch.chdir(two_repos.root / "robots")                  # a work-project folder
    r = _create("--repo", "workflow", "--journal")
    assert r.exit_code == 0, r.output
    assert two_repos.made[-1][0] == "markdown" and "PERSONAL-7" in r.output


def test_a_repo_that_isnt_configured_or_isnt_the_projects_is_refused_before_anything_is_created(two_repos):
    r = _create("--repo", "nope")
    assert r.exit_code == 1 and "No configured repo named 'nope'" in r.output
    r = _create("--repo", "workflow", "--project", "work")
    assert r.exit_code == 1 and "'workflow' belongs to project 'personal', not 'work'" in r.output
    assert two_repos.made == []


def test_a_day_with_no_journal_gets_its_page_made_first(world, monkeypatch):
    fake = FakeNotes(journals=True, outline="## Work\n\n- [ ] \n\n## workflow\n\n- [ ] \n\n## Inbox\n\n- [ ] \n")
    monkeypatch.setattr("workflow.cli_notes.reader_from_env", lambda: fake)
    workflow_repo = world.root / "workflow"
    workflow_repo.mkdir()
    cfg = yaml.safe_load((world.root / "config.yaml").read_text())
    cfg["projects"]["personal"]["repositories"] = {str(workflow_repo): {}}
    (world.root / "config.yaml").write_text(yaml.dump(cfg))

    r = _create("--project", "personal", "--journal")

    assert r.exit_code == 0, r.output
    # Made by ensure_journal with the day's outline, not as a bare page holding the line.
    assert fake.calls == ["ensure_journal", "append_to_section"]
    assert fake.notes[date.today().isoformat()] == (
        "## Work\n\n- [ ] \n\n## workflow\n\n- [ ] PERSONAL-7 E2E harness\n\n## Inbox\n\n- [ ] \n")


def test_the_journal_page_is_added_to_never_rewritten(world, notes):
    r = _create("--project", "personal", "--journal")

    assert r.exit_code == 0, r.output
    assert "update_document" not in notes.calls and "append_to_section" in notes.calls


def test_a_server_without_append_to_section_leaves_the_journal_alone(world, monkeypatch):
    day = date.today().isoformat()
    fake = FakeNotes({day: "## Work\n\n- [ ] \n\n## Inbox\n"}, journals=True, append=False)
    monkeypatch.setattr("workflow.cli_notes.reader_from_env", lambda: fake)

    r = _create("--project", "personal", "--journal")

    assert r.exit_code == 0 and "Created task: PERSONAL-7" in r.output
    assert "Not added to today's journal" in r.output
    assert fake.notes[day] == "## Work\n\n- [ ] \n\n## Inbox\n"
    assert "update_document" not in fake.calls


def test_with_no_journal_tool_and_no_page_the_day_is_made_with_the_line(world, monkeypatch):
    fake = FakeNotes()
    monkeypatch.setattr("workflow.cli_notes.reader_from_env", lambda: fake)

    r = _create("--project", "personal", "--journal")

    assert r.exit_code == 0, r.output
    assert "create_document" in fake.calls and "append_to_section" not in fake.calls
    assert "- [ ] PERSONAL-7 E2E harness" in fake.notes[date.today().isoformat()]


# THE KEY IS THE LAST LINE (2026-12-11): an agent ran `wf task create ... | tail -3`, the key was on the first line of
# the output, and it had to find its own task again by title. The key now closes the output, and --quiet prints it alone.

def test_the_key_is_the_last_line_after_the_journal_line(world, notes, monkeypatch):
    monkeypatch.setenv(projects.PROJECT_ENV, "personal")
    r = _create()
    assert r.exit_code == 0, r.output
    lines = r.stdout.strip().splitlines()
    assert any(l.strip().startswith("Journal:") for l in lines[:-1])
    assert lines[-1] == "Key: PERSONAL-7"


def test_quiet_prints_only_the_key_and_still_journals(world, notes, monkeypatch):
    monkeypatch.setenv(projects.PROJECT_ENV, "personal")
    r = _create("-q")
    assert r.exit_code == 0, r.output
    assert r.stdout == "PERSONAL-7\n"
    assert "- [ ] PERSONAL-7 E2E harness" in notes.notes[date.today().isoformat()]


def test_quiet_keeps_stdout_to_the_key_when_the_journal_is_unreachable(world, monkeypatch):
    monkeypatch.setenv(projects.PROJECT_ENV, "personal")
    r = _create("--quiet")
    assert r.exit_code == 0, r.output
    assert r.stdout == "PERSONAL-7\n"
    assert "Not added to today's journal" in r.stderr


def test_quiet_from_a_template_prints_only_the_key(world):
    r = _create("--project", "personal", "--template", "bug", "-q")
    assert r.exit_code == 0, r.output
    assert r.stdout == "personal-T\n"


# THE BACKEND'S OWN NOTICES (2026-12-12): the Linear backend prints "Assigned ticket ... to current user", "Added
# ticket ... to active cycle" and "... to project ..." as it creates the issue, so KEY=$(wf task create ... -q) held
# four lines. Under --quiet whatever a backend prints goes to stderr.

class ChattyBackend(FakeBackend):
    """Prints the way the Linear backend does: typer.echo for its notices, print for a failure."""

    fail = False

    def create_issue(self, summary, description, issue_type="Task", project_key=None):
        import typer

        if self.fail:
            print("❌ Failed to create Linear issue: boom")
            return None
        issue = super().create_issue(summary, description, issue_type, project_key)
        typer.echo(f"👤 Assigned ticket {issue.key} to current user")
        typer.echo(f"🏃 Added ticket {issue.key} to active cycle")
        print(f"📁 Added ticket {issue.key} to project Robots")
        return issue


def test_quiet_keeps_a_backends_own_notices_off_stdout(world, monkeypatch):
    monkeypatch.setattr(cli, "get_backend", lambda cfg, force_type=None: ChattyBackend(cfg))
    r = _create("--project", "work", "-q")
    assert r.exit_code == 0, r.output
    assert r.stdout == "PEN-7\n"
    assert "Assigned ticket PEN-7" in r.stderr and "to project Robots" in r.stderr


def test_without_quiet_a_backends_notices_stay_on_stdout_above_the_key(world, monkeypatch):
    monkeypatch.setattr(cli, "get_backend", lambda cfg, force_type=None: ChattyBackend(cfg))
    r = _create("--project", "work")
    assert r.exit_code == 0, r.output
    assert "Assigned ticket PEN-7" in r.stdout and r.stdout.strip().splitlines()[-1] == "Key: PEN-7"


# WHICH RUN FILED IT (2026-12-13, PERSONAL-499): a run on a notes-graph task filed PERSONAL-498 for the workflow repo.
# The journal line read "PERSONAL-498 wf summarizer: ... #repo:workflow" and nothing else, so the user couldn't tell
# which run filed it or whether that run meant to work on it. A task filed inside an agent run now links the run, in
# its description and on its journal line, and --start marks it in progress for a run that takes it on itself.

RUN_URL = "https://app.notesgraph.com/workspace/ws-1/agents?job=job-42"


@pytest.fixture
def in_a_run(monkeypatch):
    from workflow import run_origin

    monkeypatch.setenv(projects.PROJECT_ENV, "personal")
    monkeypatch.setenv(run_origin.RUN_ENV, "job-42")
    monkeypatch.setenv(run_origin.RUN_URL_ENV, RUN_URL)
    monkeypatch.setenv(run_origin.RUN_TITLE_ENV, "the retro agent keeps saying [even though] we create a lot of tasks")


def test_a_task_filed_in_an_agent_run_links_the_run_in_its_description_and_journal_line(world, notes, in_a_run):
    r = _create()
    assert r.exit_code == 0, r.output
    description = world.made[-1][1].created[0]["description"]
    assert description.startswith("why\n\n")
    assert f"Filed by agent run \"the retro agent keeps saying [even though] we create a lot of tasks\": {RUN_URL}" \
        in description
    day = notes.notes[date.today().isoformat()]
    line = next(l for l in day.splitlines() if "PERSONAL-7" in l)
    # The run's title is the link text, cut short, with no brackets to break the link.
    assert line == f"- [ ] PERSONAL-7 E2E harness · from run [the retro agent keeps saying (even though) we…]({RUN_URL})"


def test_the_run_link_goes_before_the_repo_tag_so_starting_still_finds_the_repo(two_repos, notes, in_a_run, monkeypatch):
    monkeypatch.chdir(two_repos.root / "notes-graph")
    r = _create("--repo", "workflow")
    assert r.exit_code == 0, r.output
    line = next(l for l in notes.notes[date.today().isoformat()].splitlines() if "PERSONAL-7" in l)
    assert line.startswith("- [ ] PERSONAL-7 E2E harness · from run [") and line.endswith(f"({RUN_URL}) #repo:workflow")
    assert two_repos.made[-1][1].created[0]["description"].endswith("\n\n#repo:workflow")


def test_outside_a_run_nothing_is_added(world, notes, monkeypatch):
    monkeypatch.setenv(projects.PROJECT_ENV, "personal")
    r = _create()
    assert r.exit_code == 0, r.output
    assert world.made[-1][1].created[0]["description"] == "why"
    assert "from run" not in notes.notes[date.today().isoformat()]


class StartableBackend(FakeBackend):
    def __init__(self, cfg):
        super().__init__(cfg)
        self.started = []

    def move_to_in_progress(self, issue, custom_fields=None):
        self.started.append(issue.key)


class MarkingNotes(FakeNotes):
    """FakeNotes whose block search finds the line just added, and whose update_task records the move."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.updates = []

    def call(self, tool, args):
        if tool == "search_blocks":
            self.calls.append(tool)
            return json.dumps({"blocks": [{"docId": "d", "blockId": "b", "flavour": "notesgraph:list",
                                           "text": "PERSONAL-7 E2E harness", "status": "todo"}]})
        if tool == "update_task":
            self.calls.append(tool)
            self.updates.append(args)
            return json.dumps({"success": True})
        return super().call(tool, args)


def test_start_marks_the_task_in_progress_in_its_backend_and_on_its_journal_line(world, in_a_run, monkeypatch):
    backends = []
    monkeypatch.setattr(cli, "get_backend",
                        lambda cfg, force_type=None: backends.append(StartableBackend(cfg)) or backends[-1])
    fake = MarkingNotes({date.today().isoformat(): "## Work\n\n- [ ] \n"})
    monkeypatch.setattr("workflow.cli_notes.reader_from_env", lambda: fake)

    r = _create("--start")

    assert r.exit_code == 0, r.output
    assert backends[-1].started == ["PERSONAL-7"]
    assert [u["status"] for u in fake.updates] == ["in-progress"]
    assert RUN_URL in fake.updates[0]["note"]
    assert "In progress: PERSONAL-7" in r.output
    assert r.stdout.strip().splitlines()[-1] == "Key: PERSONAL-7"


def test_without_start_a_run_is_told_the_task_is_left_for_someone_else(world, notes, in_a_run):
    r = _create()
    assert r.exit_code == 0, r.output
    assert "Left as a to-do" in r.output and "--start" in r.output
    assert "update_task" not in notes.calls


def test_quiet_prints_nothing_on_stdout_when_the_backend_fails(world, monkeypatch):
    monkeypatch.setattr(ChattyBackend, "fail", True)
    monkeypatch.setattr(cli, "get_backend", lambda cfg, force_type=None: ChattyBackend(cfg))
    r = _create("--project", "work", "-q")
    assert r.exit_code == 1
    assert r.stdout == ""
    assert "Failed to create Linear issue" in r.stderr and "was not created in linear" in r.stderr

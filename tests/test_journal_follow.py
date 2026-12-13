"""A task's line in the NotesGraph journal follows the task.

`wf task create` adds `- [ ] PERSONAL-485 Title` to the day's note, and nothing moved it afterwards: the task was
started and its PR opened while the note still showed it untouched (2026-12-12). `wf start` now marks the line in
progress and each shipping stage marks it too.
"""
from __future__ import annotations

import json

import pytest

from workflow import journal, projects


class Notes:
    """The two MCP tools the journal uses, over a list of blocks."""

    def __init__(self, blocks, empty_answers=0, broken=False):
        self.blocks, self.calls, self.empty_answers, self.broken = blocks, [], empty_answers, broken

    def call(self, tool, arguments=None):
        self.calls.append((tool, arguments))
        if self.broken:
            raise RuntimeError("NotesGraph can't be reached")
        if tool == "search_blocks":
            if self.empty_answers:
                self.empty_answers -= 1
                return json.dumps({"blocks": []})
            return json.dumps({"blocks": self.blocks})
        if tool == "update_task":
            block = next(b for b in self.blocks if b["blockId"] == arguments["blockId"])
            block["status"] = arguments["status"]
            return json.dumps({"success": True})
        raise AssertionError(tool)

    def updates(self):
        return [arguments for tool, arguments in self.calls if tool == "update_task"]


def line(text, status="todo", block="b1", flavour="notesgraph:list", doc="day"):
    return {"docId": doc, "blockId": block, "flavour": flavour, "text": text, "status": status}


def test_starting_a_task_marks_its_line_in_progress():
    notes = Notes([line("  PERSONAL-485 Chat: a tool to list notes  ")])
    moved = journal.mark_task(notes, "PERSONAL-485", "in-progress", agent="Claude")
    assert [m["blockId"] for m in moved] == ["b1"]
    assert notes.updates() == [{"docId": "day", "blockId": "b1", "status": "in-progress", "agent": "Claude"}]


def test_only_the_tasks_own_to_do_line_moves():
    notes = Notes([
        line("PERSONAL-48 Another task", block="short"),                     # a key this one merely starts with
        line("PERSONAL-4850 And another", block="long"),
        line("(decision) moved into PERSONAL-485", block="mention"),         # a note naming it
        line("PERSONAL-485 is merged", block="para", flavour="notesgraph:paragraph"),
        line("[PERSONAL-485](https://linear.app/x) Linked", block="linked"),
        line("personal-485 lower case", block="lower"),
    ])
    moved = journal.mark_task(notes, "PERSONAL-485", "committed")
    assert [m["blockId"] for m in moved] == ["linked", "lower"]


def test_a_line_never_moves_back():
    notes = Notes([line("PERSONAL-485 Chat", status="committed")])
    assert journal.mark_task(notes, "PERSONAL-485", "in-progress") == []
    assert journal.mark_task(notes, "PERSONAL-485", "committed") == []
    assert notes.updates() == []
    assert len(journal.mark_task(notes, "PERSONAL-485", "merged")) == 1


def test_a_keyword_of_the_users_own_gives_way_to_a_real_stage():
    notes = Notes([line("PERSONAL-485 Chat", status="blocked")])
    assert len(journal.mark_task(notes, "PERSONAL-485", "in-progress")) == 1


def test_the_pr_goes_in_as_a_note():
    notes = Notes([line("PERSONAL-485 Chat", status="in-progress")])
    journal.mark_task(notes, "PERSONAL-485", "committed", note="PR open: https://github.com/o/r/pull/550")
    assert notes.updates()[0]["note"] == "PR open: https://github.com/o/r/pull/550"


def test_a_line_added_a_moment_ago_is_looked_for_again():
    notes = Notes([line("PERSONAL-485 Chat")], empty_answers=2)
    assert len(journal.mark_task(notes, "PERSONAL-485", "in-progress", tries=3, wait=0)) == 1
    notes = Notes([line("PERSONAL-485 Chat")], empty_answers=2)
    assert journal.mark_task(notes, "PERSONAL-485", "in-progress", tries=1, wait=0) == []


def test_a_status_that_is_not_one_is_refused():
    with pytest.raises(ValueError):
        journal.mark_task(Notes([]), "PERSONAL-485", "shipped")


def test_follow_does_nothing_outside_a_wf_session(monkeypatch):
    monkeypatch.delenv(projects.PROJECT_ENV, raising=False)
    assert journal.follow("PERSONAL-485", "in-progress") == []             # and builds no reader to ask


def test_follow_turns_a_failure_into_a_warning():
    warnings = []
    assert journal.follow("PERSONAL-485", "committed", reader=Notes([], broken=True), warn=warnings.append) == []
    assert "PERSONAL-485's journal line was not marked committed" in warnings[0]


def test_follow_says_nothing_when_the_task_has_no_line():
    warnings = []
    assert journal.follow("PERSONAL-485", "committed", reader=Notes([]), warn=warnings.append, tries=1) == []
    assert warnings == []

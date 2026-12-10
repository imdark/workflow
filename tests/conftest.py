import pytest


@pytest.fixture(autouse=True)
def _no_real_journal_blocks(tmp_path, monkeypatch):
    """Keep tests off ~/.wf/journal_blocks.json: a task key found there would
    make `wf start` or `wf done` set a real journal to-do's status."""
    monkeypatch.setattr("workflow.journal.BLOCKS", tmp_path / "journal_blocks.json")

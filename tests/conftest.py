"""Shared by every test."""
import pytest

from workflow import projects


@pytest.fixture(autouse=True)
def _outside_a_wf_session(monkeypatch):
    """Tests run as outside a `wf ai` session, wherever pytest was started.

    A session sets WF_PROJECT, and inside one `wf start` / `wf done` write to the real NotesGraph journal; an agent
    running the suite from its session must not. A test that wants a session sets the variable itself.
    """
    monkeypatch.delenv(projects.PROJECT_ENV, raising=False)

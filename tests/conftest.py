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


@pytest.fixture(autouse=True)
def _no_real_credit_marker(monkeypatch, tmp_path):
    """The "API key is out of credit" marker is the test's own, not the one in ~/.wf that the real runner reads."""
    from workflow.deploy import api_key
    monkeypatch.setattr(api_key, "OUT_OF_CREDIT_FILE", tmp_path / "agent-api-key-out-of-credit")

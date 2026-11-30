"""`wf project add --linear-project`: scope a wf project to one Linear project."""
import pytest
from typer.testing import CliRunner

from workflow import cli

runner = CliRunner()
URL = "https://linear.app/acme/project/security-724445b7e39e/overview"


class FakeBackend:
    def __init__(self, teams=("PAN",), error=None):
        self.teams = list(teams)
        self.error = error
        self.asked = []

    def resolve_project(self, ref):
        self.asked.append(ref)
        if self.error:
            raise self.error
        return {"id": "proj-uuid", "name": "Security", "teams": self.teams}


@pytest.fixture
def added(monkeypatch):
    """Capture what would be written instead of touching ~/.wf."""
    saved = {}
    monkeypatch.setattr(cli, "add_project", lambda name, config: saved.update({name: config}))
    monkeypatch.setattr(cli, "load_effective_config", lambda: {})
    return saved


def use_backend(monkeypatch, backend):
    monkeypatch.setattr(cli, "get_backend", lambda cfg, force_type=None: backend)
    return backend


def test_takes_the_team_from_the_project(monkeypatch, added):
    backend = use_backend(monkeypatch, FakeBackend())
    result = runner.invoke(cli.app, ["project", "add", "security", "--linear-project", URL])
    assert result.exit_code == 0, result.output
    assert backend.asked == [URL]
    assert added["security"]["task_backend"] == "linear"
    assert added["security"]["name"] == "PAN"
    assert added["security"]["linear"] == {"team": "PAN", "project": "Security", "project_id": "proj-uuid"}
    assert "Linear Project: Security" in result.output


def test_a_multi_team_project_needs_linear_team(monkeypatch, added):
    use_backend(monkeypatch, FakeBackend(teams=("PAN", "OPS")))
    result = runner.invoke(cli.app, ["project", "add", "security", "--linear-project", URL])
    assert "spans 2 teams (PAN, OPS)" in result.output
    assert added == {}

    result = runner.invoke(cli.app, ["project", "add", "security", "--linear-project", URL, "--linear-team", "ops"])
    assert added["security"]["linear"]["team"] == "OPS"


def test_a_team_the_project_is_not_in_is_rejected(monkeypatch, added):
    use_backend(monkeypatch, FakeBackend())
    result = runner.invoke(cli.app, ["project", "add", "security", "--linear-project", URL, "--linear-team", "OPS"])
    assert "is not in team OPS" in result.output
    assert added == {}


def test_an_unknown_project_adds_nothing(monkeypatch, added):
    use_backend(monkeypatch, FakeBackend(error=RuntimeError("No Linear project matches 'x'")))
    result = runner.invoke(cli.app, ["project", "add", "security", "--linear-project", "x"])
    assert "Could not find the Linear project" in result.output
    assert added == {}


def test_linear_team_alone_still_adds_an_unscoped_project(monkeypatch, added):
    result = runner.invoke(cli.app, ["project", "add", "teleop", "--linear-team", "pan"])
    assert result.exit_code == 0, result.output
    assert added["teleop"]["linear"] == {"team": "PAN"}

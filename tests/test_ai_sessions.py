"""`wf ai` reports its session to NotesGraph's Sessions list."""
from workflow import ai_sessions
from workflow.ai_sessions import (
    SESSION_ENV, SessionReport, clean_title, start_report, transcript_title)


class FakeClient:
    workspace = "ws"
    token = "t"

    def __init__(self, fail=False):
        self.sent = []
        self.fail = fail

    def _request(self, method, path, payload=None):
        if self.fail:
            raise RuntimeError("unreachable")
        self.sent.append((method, path, payload))
        return {}


def test_a_title_is_cleaned_to_one_line():
    assert clean_title("◐ Fix the flaky test") == "Fix the flaky test"
    assert clean_title("✳  REA agent\tsetup ") == "REA agent setup"
    assert clean_title("⠂ ") is None
    assert len(clean_title("x" * 200)) == 80


def test_the_title_is_the_last_one_the_harness_set(tmp_path):
    transcript = tmp_path / "transcript.txt"
    assert transcript_title(transcript) is None  # not written yet
    assert transcript_title(None) is None
    transcript.write_bytes(
        b"hello\x1b]0;\xe2\x9c\xb3 Claude Code\x07 output \x1b[31mred\x1b[0m"
        b"\x1b]2;\xe2\x97\x90 Fix the flaky test\x1b\\ more"
        b"\x1b]0;cut off before its end")
    assert transcript_title(transcript) == "Fix the flaky test"
    transcript.write_bytes(b"no titles here")
    assert transcript_title(transcript) is None


def test_a_session_is_reported_with_its_machine_and_title_then_ended():
    client = FakeClient()
    titles = iter([None, "Fix the flaky test"])
    report = SessionReport(client, {"id": "abc12345", "harness": "claude", "cwd": "/r"},
                           title=lambda: next(titles), device_key=lambda: "mac")
    assert report.report_once()
    assert report.report_once()
    report.stop()
    path = "/api/registry/workspaces/ws/ai-sessions"
    assert client.sent == [
        ("POST", path, {"id": "abc12345", "harness": "claude", "cwd": "/r",
                        "deviceKey": "mac"}),
        ("POST", path, {"id": "abc12345", "harness": "claude", "cwd": "/r",
                        "deviceKey": "mac", "title": "Fix the flaky test"}),
        ("POST", path, {"id": "abc12345", "ended": True}),
    ]


def test_a_report_that_fails_is_dropped():
    client = FakeClient(fail=True)
    report = SessionReport(client, {"id": "abc12345"}, device_key=lambda: "mac")
    assert report.report_once() is False
    # Never listed, so there is nothing to end.
    client.fail = False
    report.stop()
    assert client.sent == []


def test_the_thread_reports_until_stopped():
    client = FakeClient()
    report = SessionReport(client, {"id": "abc12345"}, device_key=lambda: "mac",
                           interval=0.01).start()
    for _ in range(200):
        if len(client.sent) >= 2:
            break
        report._stop.wait(0.01)
    report.stop()
    report._thread.join(timeout=2)
    assert not report._thread.is_alive()
    assert len(client.sent) >= 3
    assert client.sent[-1][2] == {"id": "abc12345", "ended": True}


def _configured(monkeypatch, cfg):
    monkeypatch.setattr("workflow.config.load_effective_config", lambda project=None: cfg)
    monkeypatch.setattr("workflow.deploy.jobs.load_token", lambda: "t")
    monkeypatch.setattr(ai_sessions.SessionReport, "start", lambda self: self)
    monkeypatch.delenv(SESSION_ENV, raising=False)


def test_nothing_is_reported_without_a_workspace_or_when_turned_off(monkeypatch):
    _configured(monkeypatch, {})
    assert start_report("claude", "/r") is None
    workspace = {"deploy": {"notesgraph": {"workspace": "ws"}}}
    _configured(monkeypatch, {**workspace, "ai": {"report_sessions": False}})
    assert start_report("claude", "/r") is None

    _configured(monkeypatch, workspace)
    report = start_report("claude", "/r", task_key="P-1", task_title="Fix it")
    assert report.client.workspace == "ws"
    assert {k: report.session[k] for k in ("harness", "cwd", "task", "taskTitle")} == {
        "harness": "claude", "cwd": "/r", "task": "P-1", "taskTitle": "Fix it"}
    assert len(report.session["id"]) == 32


def test_a_terminal_session_from_notesgraph_does_not_report_itself(monkeypatch):
    _configured(monkeypatch, {"deploy": {"notesgraph": {"workspace": "ws"}}})
    monkeypatch.setenv(SESSION_ENV, "some-session")
    assert start_report("claude", "/r") is None

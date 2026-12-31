"""Inside a NotesGraph agent run, wf's own NotesGraph calls name the run, so the server's edit stamps link it."""
from __future__ import annotations

import io
import json

import pytest

from workflow import run_origin
from workflow.deploy.notes import NotesReader


@pytest.fixture
def sent(monkeypatch):
    requests = []

    def urlopen(request, timeout=None):
        requests.append(request)
        reply = {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": "ok"}]}}
        response = io.BytesIO(json.dumps(reply).encode())
        response.__enter__ = lambda *a: response
        response.__exit__ = lambda *a: None
        return response

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    for name in (run_origin.RUN_ENV, run_origin.RUN_URL_ENV, run_origin.RUN_TITLE_ENV):
        monkeypatch.delenv(name, raising=False)
    return requests


def _call():
    NotesReader(url="https://app.test", workspace="ws", token="pat").call("search_blocks", {"query": "x"})


def test_a_call_from_inside_a_run_names_the_run(sent, monkeypatch):
    monkeypatch.setenv(run_origin.RUN_ENV, "job-42")
    _call()
    assert sent[-1].get_header("X-notesgraph-run") == "job-42"


def test_a_call_outside_a_run_names_none(sent):
    _call()
    assert sent[-1].get_header("X-notesgraph-run") is None


def test_a_run_without_its_link_is_not_an_origin(monkeypatch):
    monkeypatch.setenv(run_origin.RUN_ENV, "job-42")
    monkeypatch.delenv(run_origin.RUN_URL_ENV, raising=False)
    assert run_origin.current() is None


def test_a_short_title_is_kept_whole_and_a_long_one_cut_at_a_word():
    assert run_origin.short_title("Pick a show") == "Pick a show"
    assert run_origin.short_title("word " * 20) == ("word " * 9).strip() + "…"

"""A research run's log of every search and fetch (workflow/deploy/query_log.py).

The parsing tests are the cloud runner's (notes-graph
tools/agent-runner/src/__tests__/query-log.spec.ts), so the two stay alike."""

import io
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from workflow.deploy import agent_mcp, jobs, query_log
from workflow.deploy.query_log import lookups_of

ROOT = Path(__file__).parent.parent


@pytest.fixture(autouse=True)
def this_tree(monkeypatch):
    """A worktree borrows the main checkout's python, whose installed `workflow` is that checkout."""
    monkeypatch.setenv("PYTHONPATH", str(ROOT))


def fire(job_dir, event="PostToolUse", **payload):
    """One hook, as Claude Code starts it."""
    return query_log.main([str(job_dir)],
                          io.StringIO(json.dumps({"hook_event_name": event, **payload})))


# What a call looked up

def test_a_web_search_counts_its_links_not_the_summary_beside_them():
    response = {"query": "q", "results": [
        {"tool_use_id": "s", "content": [{"url": "a"}, {"url": "b"}]}, "Two pages about q."]}
    assert lookups_of("WebSearch", {"query": "q"}, response) == [
        {"kind": "search", "source": "web", "query": "q", "hits": 2}]
    [only] = lookups_of("WebSearch", {"query": "q", "allowed_domains": ["a.com"]},
                        {"results": [{"content": []}]})
    assert (only["source"], only["hits"]) == ("web: a.com", 0)
    [failed] = lookups_of("WebSearch", {"query": "q"}, {"results": ["Web search error: max uses"]})
    assert (failed["hits"], failed["failed"]) == (None, "Web search error: max uses")


def test_a_count_the_result_does_not_give_is_unknown_not_zero():
    assert lookups_of("WebSearch", {"query": "q"}, "odd")[0]["hits"] is None
    assert lookups_of("mcp__omniseek__omniseek_search", {"query": "q"}, "odd")[0]["hits"] is None


def test_a_page_that_answers_with_an_error_status_is_a_failed_fetch():
    def fetched(code):
        return lookups_of("WebFetch", {"url": "https://a.com"}, {"code": code})[0]
    assert fetched(404)["failed"] == "HTTP 404"
    assert fetched(200) == {"kind": "fetch", "source": "web", "query": "https://a.com", "hits": None}


def seek_search(args, result):
    return lookups_of("mcp__omniseek__omniseek_search", args, json.dumps(result))[0]


def test_an_omniseek_search_names_its_sources_and_those_that_failed():
    assert seek_search({"query": "q", "sources": ["arxiv", "reddit"]}, {
        "count": 3, "documents": [{}, {}, {}],
        "_meta": {"timed_out": ["reddit"], "errored": {}, "disabled": []}}) == {
            "kind": "search", "source": "omniseek: arxiv, reddit", "query": "q", "hits": 3,
            "note": "timed out: reddit"}
    # Raw buckets: a list per source and one total.
    raw = seek_search({"query": "q"}, {"results": {"a": [{}]}, "total_count": 1})
    assert (raw["source"], raw["hits"]) == ("omniseek: all sources", 1)


def test_a_source_turned_off_is_a_sentence_for_one_and_a_list_for_a_sweep():
    one = seek_search({"query": "q", "sources": ["x"], "raw": True},
                      {"count": 0, "documents": [], "_meta": {"disabled": "x is OFF"}})
    assert (one["hits"], one["failed"]) == (None, "x is OFF")
    result = {"count": 1, "_meta": {"disabled": ["x"], "empty": ["y"]}}
    assert seek_search({"query": "q", "sources": ["x", "y"]}, result)["note"] == "empty: y; turned off: x"
    assert "note" not in seek_search({"query": "q"}, result)


def test_a_gather_is_one_row_per_call_inside_it():
    rows = lookups_of("mcp__omniseek__omniseek_gather", {"calls": [
        {"tool": "omniseek_search", "args": {"query": "one"}},
        {"tool": "omniseek_read", "args": {"target": "https://a.com"}},
        {"tool": "omniseek_search", "args": {"query": "slow"}},
        {"tool": "omniseek_search", "args": {"query": "bad"}},
        {"tool": "omniseek_sources", "args": {}},
    ]}, json.dumps({"results": [
        {"index": 0, "status": "ok", "result": {"count": 0, "documents": []}},
        {"index": 1, "status": "ok", "result": {"matched": False, "reason": "walled"}},
        {"index": 2, "status": "warming"},
        {"index": 3, "status": "errored", "error": "no such source"},
        {"index": 4, "status": "ok", "result": {"count": 90}},
    ]}))
    assert [(r["kind"], r["query"], r["hits"], r.get("failed")) for r in rows] == [
        ("search", "one", 0, None),
        ("fetch", "https://a.com", None, "walled"),
        ("search", "slow", None, "still running when the gather returned"),
        ("search", "bad", None, "no such source")]


def test_a_gather_that_failed_whole_still_lists_what_it_was_asked():
    calls = [{"tool": "omniseek_search", "args": {"query": "one"}}]
    [row] = lookups_of("mcp__omniseek__omniseek_gather", {"calls": calls}, None, "gone")
    assert (row["query"], row["failed"]) == ("one", "gone")


def test_note_searches_are_counted_and_other_note_tools_are_not_lookups():
    none = [{"type": "text", "text": "No matching notes found."}]
    [row] = lookups_of("mcp__notesgraph__keyword_search", {"query": "q"}, none)
    assert (row["source"], row["hits"]) == ("notes: keyword_search", 0)
    two = [{"type": "text", "text": '{"docId": "a"}'}, {"type": "text", "text": '{"docId": "b"}'}]
    assert lookups_of("mcp__notesgraph__semantic_search", {"query": "q"}, two)[0]["hits"] == 2
    listed = [{"type": "text", "text": '{"blocks": [{}, {}, {}]}'}]
    assert lookups_of("mcp__notesgraph__search_blocks", {"tag": "x"}, listed) == [
        {"kind": "search", "source": "notes: search_blocks", "query": '{"tag":"x"}', "hits": 3}]
    assert lookups_of("mcp__notesgraph__read_document", {}, none) == []
    assert lookups_of("Read", {"file_path": "/a"}, "") == []


def test_curl_is_a_fetch_of_each_url_and_other_commands_are_not():
    def curl(command, stdout):
        return lookups_of("Bash", {"command": command}, {"stdout": stdout})
    assert curl("curl -sI 'https://a.com/x' | head", "HTTP/2 404 \r\n") == [
        {"kind": "fetch", "source": "curl", "query": "https://a.com/x", "hits": None,
         "failed": "HTTP 404"}]
    assert curl("curl -so /dev/null -w '%{http_code}' https://a.com", "403")[0]["failed"] == "HTTP 403"
    assert curl("curl -s https://a.com 2>/dev/null", "")[0]["note"] == "printed nothing"
    for download in ("curl -sSLo a.pdf", "curl -s > a.pdf", "wget -q"):
        assert "note" not in curl(f"{download} https://a.com", "")[0], download
    assert curl("echo https://a.com", "https://a.com") == []
    # Which of two answered 404 isn't known.
    two = curl("curl -sI https://a.com https://b.com", "HTTP/2 404 \n")
    assert [(r["query"], r.get("failed")) for r in two] == [
        ("https://a.com", None), ("https://b.com", None)]


def test_a_download_that_failed_says_why():
    [row] = lookups_of("mcp__automation__fetch_source", {"url": "https://a.com/x.pdf"},
                       [{"type": "text", "text": "exit code 1\nrefused"}])
    assert (row["source"], row["failed"]) == ("fetch_source", "exit code 1 refused")


@pytest.mark.parametrize("url, logged", [
    ("https://me:p@ss;w0rd@a.com/x", "https://a.com/x"),
    ("https://ghp_abc@a.com/x", "https://a.com/x"),
    ("https://a.com/x?q=film&api_key=sk-1;2&page=2", "https://a.com/x?q=film&api_key=REDACTED&page=2"),
    ("https://a.com/?apiKey=s1&X-Amz-Signature=s2&X-Amz-Credential=s3&AWSAccessKeyId=s4",
     "https://a.com/?apiKey=REDACTED&X-Amz-Signature=REDACTED&X-Amz-Credential=REDACTED"
     "&AWSAccessKeyId=REDACTED"),
    ("https://a.com/cb#access_token=s1", "https://a.com/cb#access_token=REDACTED"),
    # Not secrets: what was looked up must stay readable.
    ("https://medium.com/@someone?keywords=film&author=ann", "https://medium.com/@someone?keywords=film&author=ann"),
])
def test_the_secrets_in_a_url_are_not_logged(url, logged):
    gather = {"calls": [{"tool": "omniseek_read", "args": {"target": url}}]}
    for tool, args in [("Bash", {"command": f"curl -s '{url}' | head"}),
                       ("WebFetch", {"url": url}),
                       ("mcp__automation__fetch_source", {"url": url}),
                       ("mcp__omniseek__omniseek_read", {"target": url}),
                       ("mcp__omniseek__omniseek_gather", gather)]:
        [row] = lookups_of(tool, args, {"stdout": "page"})
        assert row["query"] == logged, tool
    # Nor in a tool's other arguments, a search, or what an error repeats.
    [other] = lookups_of("mcp__omniseek__omniseek_feed", {"url": url}, None)
    assert other["query"] == json.dumps({"url": logged}, separators=(",", ":"))
    assert lookups_of("WebSearch", {"query": f"what is {url}"}, {})[0]["query"] == f"what is {logged}"
    assert lookups_of("WebFetch", {"url": "u"}, None, f"GET {url} refused")[0]["failed"] == f"GET {logged} refused"


# The log

def test_the_log_lists_gaps_first_numbered_as_they_ran_helpers_marked(tmp_path):
    fire(tmp_path, tool_name="WebSearch", tool_input={"query": "found | th\\is"},
         tool_response={"results": [{"content": [{}]}]})
    fire(tmp_path, "PostToolUseFailure", tool_name="WebFetch",
         tool_input={"url": "https://slow.com"}, error="timeout\nof 60s", agent_id="a1")
    assert query_log.render(query_log.read(tmp_path)) == "\n".join([
        "1 search and 1 fetch, numbered in the order they finished.",
        "",
        "## Found nothing, failed or incomplete",
        "",
        "| # | Source | Query or URL | Result |",
        "| --- | --- | --- | --- |",
        "| 2 | web (helper) | https://slow.com | failed: timeout of 60s |",
        "",
        "## Returned something",
        "",
        "| # | Source | Query or URL | Result |",
        "| --- | --- | --- | --- |",
        "| 1 | web | found \\| th\\\\is | 1 hit |",
        "",
        "Still open: 2.",
    ])
    assert stat.S_IMODE((tmp_path / query_log.FILE_NAME).stat().st_mode) == 0o600


def test_a_result_claude_code_saved_to_a_file_is_counted_from_it(tmp_path):
    saved = tmp_path / "tool-results" / "mcp-omniseek-1.txt"
    saved.parent.mkdir()
    saved.write_text(json.dumps({"count": 1500, "documents": []}))
    fire(tmp_path, tool_name="mcp__omniseek__omniseek_search", tool_input={"query": "big"},
         tool_response="Error: result (512,017 characters) exceeds maximum allowed tokens. "
                       f"Output has been saved to {saved}.\nFormat: JSON")
    assert query_log.read(tmp_path)[0]["hits"] == 1500


def test_calls_that_finish_together_all_get_whole_rows(tmp_path):
    """Each hook is its own process, so real ones write here."""
    # Long enough that a row split over writes would interleave.
    calls = [{"tool": "omniseek_search", "args": {"query": f"{'q' * 250}{i}"}} for i in range(40)]
    payload = json.dumps({"hook_event_name": "PostToolUse", "tool_response": "{}",
                          "tool_name": "mcp__omniseek__omniseek_gather", "tool_input": {"calls": calls}})
    command = [sys.executable, "-m", "workflow.deploy.query_log", str(tmp_path)]
    with ThreadPoolExecutor(8) as pool:
        done = list(pool.map(lambda _: subprocess.run(command, input=payload, text=True,
                                                      capture_output=True), range(8)))
    assert [(d.returncode, d.stdout, d.stderr) for d in done] == [(0, "", "")] * 8
    lines = (tmp_path / query_log.FILE_NAME).read_text().splitlines()
    assert len(lines) == 320 and all(json.loads(line) for line in lines)


@pytest.mark.parametrize("sent", ["not json", "[]", '{"hook_event_name": "PostToolUse"}'])
def test_a_hook_that_cannot_record_never_fails_the_tool_call(tmp_path, sent):
    assert query_log.main([str(tmp_path)], io.StringIO(sent)) == 0
    assert query_log.main([str(tmp_path / "gone")], io.StringIO(json.dumps(
        {"hook_event_name": "PostToolUse", "tool_name": "WebFetch", "tool_input": {"url": "u"}}))) == 0
    assert query_log.read(tmp_path) == []


def test_it_says_when_the_run_began_on_another_device():
    assert "before the move is not listed" in query_log.render([], moved=True)
    assert query_log.render([]) == "No searches or fetches yet."


def test_an_empty_log_is_not_sent(tmp_path):
    sent = []
    assert query_log.save(tmp_path, sent.append) is None
    assert sent == []


def test_the_hook_starts_only_for_tools_that_can_look_something_up():
    for tool in ("WebSearch", "WebFetch", "Bash", "mcp__automation__fetch_source",
                 "mcp__omniseek__omniseek_gather",
                 *(f"mcp__notesgraph__{name}" for name in query_log.NOTE_SEARCHES)):
        assert re.search(query_log.MATCHER, tool), tool
    for tool in ("Read", "BashOutput", "mcp__notesgraph__read_document", "mcp__run__query_log"):
        assert not re.search(query_log.MATCHER, tool), tool


# On a run

# Claude Code as far as this goes: runs the hooks its settings name for each
# call, asks the `run` server for its tools and the log, and ends as told once
# no Stop hook sends it back. Each time one does, it makes the next calls in
# `then` and stops again.
CLAUDE = """#!{python}
import json, os, re, subprocess, sys
argv = sys.argv
settings = json.loads(argv[argv.index("--settings") + 1])
servers = json.load(open(argv[argv.index("--mcp-config") + 1]))["mcpServers"]
plan = json.load(open({plan!r}))
def fire(call):
    call = json.loads(json.dumps(call).replace("$CWD", os.getcwd()))
    said = [subprocess.run(group["hooks"][0]["command"], shell=True, input=json.dumps(call), text=True,
                           check=True, capture_output=True).stdout
            for group in settings["hooks"].get(call["hook_event_name"], [])
            if re.search(group.get("matcher") or "", call.get("tool_name", ""))]
    return [json.loads(out) for out in said if out]
for call in plan["calls"]:
    fire(call)
sent_back = []
while len(sent_back) < 10:
    said = fire({{"hook_event_name": "Stop", "last_assistant_message": plan["answer"]}})
    if not said:
        break
    sent_back.append(said[0]["reason"])
    for call in plan["then"].pop(0) if plan["then"] else []:
        fire(call)
run = servers["run"]
asks = [{{"jsonrpc": "2.0", "id": 1, "method": "tools/list"}},
        {{"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {{"name": "query_log"}}}}]
server = subprocess.Popen([run["command"], *run["args"]], env={{**os.environ, **run["env"]}},
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
answers = []
for ask in asks:
    server.stdin.write(json.dumps(ask) + "\\n")
    server.stdin.flush()
    answers.append(json.loads(server.stdout.readline())["result"])
server.stdin.close()
server.wait()
json.dump({{"tools": [t["name"] for t in answers[0]["tools"]], "log": answers[1]["content"][0]["text"],
           "hooks": json.dumps(settings["hooks"]), "sent_back": sent_back}}, open({seen!r}, "w"))
print(json.dumps({{"type": "system", "subtype": "init", "session_id": "s-1"}}), flush=True)
ok = plan["end"] == "done"
print(json.dumps({{"type": "result", "subtype": "success" if ok else "error_during_execution",
                  "is_error": not ok, "result": plan["answer"] if ok else "boom", "num_turns": 1,
                  "total_cost_usd": 0.5}}), flush=True)
sys.exit(0 if ok else 1)
"""

EMPTY_SEARCH = {"hook_event_name": "PostToolUse", "tool_name": "WebSearch",
                "tool_input": {"query": "lost film 1927"},
                "tool_response": {"results": [{"content": []}]}}
DEAD_PAGE = {"hook_event_name": "PostToolUseFailure", "tool_name": "WebFetch",
             "tool_input": {"url": "https://gone.example"}, "error": "ENOTFOUND", "agent_id": "a1"}


class NotesGraph:
    """The jobs API and OmniSeek's health route: takes files only while the
    job runs, as the real one does."""

    def __init__(self):
        self.reports, self.files, self.refuse = [], [], False
        api = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self, status, payload):
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                self.answer(200, {})

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"] or 0))
                where = urlsplit(self.path)
                if where.path.endswith("/report"):
                    api.reports.append(json.loads(body))
                    self.answer(200, {"job": {"status": api.reports[-1]["status"]}})
                elif where.path.endswith("/artifacts"):
                    ended = api.reports and api.reports[-1]["status"] != "running"
                    if ended or api.refuse:
                        self.answer(400, {"message": "not taking files"})
                        return
                    api.files.append((parse_qs(where.query)["name"][0], body.decode()))
                    self.answer(200, {"artifact": {"id": "a"}})
                else:
                    self.answer(200, {})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


@pytest.fixture
def ng():
    api = NotesGraph()
    yield api
    api.server.shutdown()


@pytest.fixture
def run(ng, tmp_path, monkeypatch):
    """Runs a claimed job on the stand-in; returns what its agent saw."""
    plan, seen, bin_dir = tmp_path / "plan.json", tmp_path / "seen.json", tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "claude").write_text(CLAUDE.format(python=sys.executable, plan=str(plan), seen=str(seen)))
    (bin_dir / "claude").chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir), prepend=":")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    token = tmp_path / "omniseek.json"
    token.write_text('{"token": "seek"}')
    monkeypatch.setattr(jobs, "OMNISEEK_TOKEN_PATH", token)
    monkeypatch.setattr(jobs, "JOB_ROOT", tmp_path / "jobs")
    monkeypatch.setattr(jobs, "load_agent_rules", lambda client, scope=None: "")
    monkeypatch.setattr(jobs, "job_home", lambda job, strict=False: None)
    real_which = jobs.shutil.which
    monkeypatch.setattr(jobs.shutil, "which", lambda name, *a, **kw:
                        None if name == "tmux" else real_which(name, *a, **kw))
    real_run_job = jobs.run_job
    monkeypatch.setattr(jobs, "run_job", lambda *a, **kw: real_run_job(*a, tick_seconds=0.05, **kw))
    monkeypatch.chdir(tmp_path)

    def go(model="research", end="done", calls=(EMPTY_SEARCH, DEAD_PAGE), then=(), answer="the answer",
           **payload):
        plan.write_text(json.dumps({"calls": list(calls), "then": list(then), "end": end, "answer": answer}))
        job = jobs.Job.from_payload({"id": "job-1", "model": model, "instructions": "Survey X", **payload})
        client = jobs.JobClient(ng.url, "ws-1", token="pat")
        jobs._run_claimed(client, job, {"agent": {"omniseek": {"url": ng.url}}}, lambda *a: None)
        assert seen.exists(), ng.reports[-1]
        return json.loads(seen.read_text())
    go.job_dir = tmp_path / "jobs" / "job-1"
    return go


ROWS = ("| 2 | web (helper) | https://gone.example | failed: ENOTFOUND |", "| 1 | web | lost film 1927 | 0 hits |")


def test_a_research_run_reads_its_log_and_leaves_it_as_a_file(run, ng):
    seen = run()
    assert "query_log" in seen["tools"]
    assert all(row in seen["log"] for row in ROWS)
    [(name, body)] = ng.files
    assert name == "query-log.md" and body.startswith("# Query log\n\n1 search and 1 fetch")
    assert all(row in body for row in ROWS)
    assert ng.reports[-1]["status"] == "done"


def test_a_research_run_with_open_gaps_is_sent_back_three_times_then_says_so(run, ng):
    seen = run()
    assert len(seen["sent_back"]) == 3
    assert "1. web: lost film 1927 (0 hits)" in seen["sent_back"][0]
    assert "2. web: https://gone.example (failed: ENOTFOUND)" in seen["sent_back"][0]
    left = "Open gaps: 2 searches or fetches still unanswered after 3 more rounds of searching (see query-log.md)"
    assert ng.reports[-1]["result"] == f"the answer\n\n{left}."
    assert f"! {left}" in ng.reports[-1]["logAppend"]


def test_a_research_run_ends_once_its_searches_are_answered(run, ng):
    found = {**EMPTY_SEARCH, "tool_response": {"results": [{"content": [{}]}]}}
    page = {**DEAD_PAGE, "hook_event_name": "PostToolUse", "tool_response": {"code": 200}}
    seen = run(then=[[found, page]])
    assert len(seen["sent_back"]) == 1
    assert ng.reports[-1]["result"] == "the answer"


EDIT = {"hook_event_name": "PostToolUse", "tool_name": "Edit",
        "tool_input": {"file_path": "$CWD/src/a.py"}, "tool_response": {}}
RED = {"hook_event_name": "PostToolUseFailure", "tool_name": "Bash",
       "tool_input": {"command": "pytest tests/test_a.py"}, "error": "Exit code 1"}
GREEN = {**RED, "hook_event_name": "PostToolUse", "tool_response": {"stdout": "3 passed"}}


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """What a claude-code job works in: a folder of its own, not the job's."""
    path = tmp_path / "repo"
    path.mkdir()
    monkeypatch.setattr(jobs, "job_workdir", lambda *a: path)


def test_a_run_done_with_a_red_test_is_sent_back_and_the_fourth_stop_ends_it(run, ng, repo):
    seen = run(model="claude-code", calls=[EDIT, RED])
    assert [f"round {n} of 3" in why for n, why in enumerate(seen["sent_back"], 1)] == [True] * 3
    assert "`pytest tests/test_a.py` failed and has not passed since" in seen["sent_back"][0]
    assert ng.reports[-1]["status"] == "done"
    assert ng.reports[-1]["result"].startswith(
        "the answer\n\nNot verified: `pytest tests/test_a.py` failed and has not passed since")
    assert "! Not verified: `pytest tests/test_a.py`" in ng.reports[-1]["logAppend"]


def test_a_run_with_a_green_test_ends_at_its_first_stop(run, ng, repo):
    seen = run(model="claude-code", calls=[EDIT, GREEN])
    assert seen["sent_back"] == [] and ng.reports[-1]["result"] == "the answer"


def test_a_run_that_fixes_the_test_ends_with_nothing_added_to_its_answer(run, ng, repo):
    seen = run(model="claude-code", calls=[EDIT, RED], then=[[EDIT, GREEN]])
    assert len(seen["sent_back"]) == 1 and ng.reports[-1]["result"] == "the answer"


@pytest.fixture
def merges(tmp_path, monkeypatch):
    """A checkout, and the `work` of a plan step that reads it with one commit merged in."""
    for who in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{who}_NAME", "t")
        monkeypatch.setenv(f"GIT_{who}_EMAIL", "t@example.invalid")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    origin, path = tmp_path / "origin.git", tmp_path / "repo"

    def git(*args):
        subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)

    def write(name):
        (path / name).parent.mkdir(exist_ok=True)
        (path / name).write_text(f"{name}\n")
        git("add", "-A")
        git("commit", "-q", "-m", name)

    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(path)], check=True)
    git("remote", "add", "origin", str(origin))
    write("README.md")
    git("push", "-q", "origin", "main")
    monkeypatch.setattr(jobs, "job_workdir", lambda *a: path)

    def of(name, **work):
        git("checkout", "-q", "-b", "plan/r/build")
        write(name)
        git("push", "-q", "origin", "plan/r/build")
        git("checkout", "-q", "main")
        return {"branch": None, "merge": ["plan/r/build"], "writablePaths": [], **work}
    return of


PASS = "Looks good.\n\nVERDICT: PASS"


def test_a_review_that_passes_code_it_never_checked_is_sent_back_then_fails(run, ng, merges):
    seen = run(model="claude-code", calls=[], answer=PASS, work=merges("src/a.py"))
    assert [f"round {n} of 3" in why for n, why in enumerate(seen["sent_back"], 1)] == [True] * 3
    assert "your verdict is PASS but no test, typecheck or lint command has passed" in seen["sent_back"][0]
    assert ng.reports[-1]["status"] == "error"
    assert "the review passed code it did not check" in ng.reports[-1]["error"]
    assert ng.reports[-1]["costUsd"] == 0.5


def test_a_review_that_ran_a_passing_check_may_pass_the_code(run, ng, merges):
    seen = run(model="claude-code", calls=[], then=[[GREEN]], answer=PASS, work=merges("src/a.py"))
    assert len(seen["sent_back"]) == 1
    assert (ng.reports[-1]["status"], ng.reports[-1]["result"]) == ("done", PASS)


@pytest.mark.parametrize("answer, file, work", [
    ("It breaks.\n\nVERDICT: FAIL", "src/a.py", {}),
    (PASS, "docs/guía.md", {}),  # nothing to run on prose
    (PASS, "src/a.py", {"branch": "plan/r/next", "writablePaths": None}),  # it builds, not reviews
    (PASS, "src/a.py", {"merge": []}),
])
def test_other_plan_steps_need_no_check_of_their_own(run, ng, merges, answer, file, work):
    seen = run(model="claude-code", calls=[], answer=answer, work=merges(file, **work))
    assert seen["sent_back"] == []
    assert (ng.reports[-1]["status"], ng.reports[-1]["result"]) == ("done", answer)


@pytest.mark.parametrize("file, ends", [("src/a.py", "error"), ("docs/guide.md", "done")])
def test_a_review_started_over_on_the_merged_work_still_knows_what_was_merged(run, ng, merges, file, ends):
    """Its worktree is kept: the merge is already there when it starts again."""
    work = merges(file)
    for _ in range(2):
        seen = run(model="claude-code", calls=[], answer=PASS, work=work)
        assert len(seen["sent_back"]) == (3 if ends == "error" else 0)
        assert ng.reports[-1]["status"] == ends


def test_the_log_is_kept_when_the_run_fails(run, ng):
    run(end="error")
    assert ng.reports[-1]["status"] == "error"
    assert [name for name, _ in ng.files] == ["query-log.md"]


def test_a_log_that_cannot_be_sent_never_costs_the_run_its_answer(run, ng):
    ng.refuse = True
    run()
    assert ng.reports[-1]["status"] == "done" and ng.reports[-1]["result"].startswith("the answer")
    assert "Query log: not sent to the run (HTTP 400: not taking files)" in ng.reports[-1]["logAppend"]


def test_other_runs_keep_no_log(run, ng):
    seen = run(model="claude-code")
    assert "query_log" not in seen["tools"] and "unknown tool" in seen["log"]
    assert "workflow.deploy.query_log" not in seen["hooks"]
    assert ng.reports[-1]["status"] == "done" and ng.files == []


def test_a_run_moved_here_says_its_log_starts_at_the_move(run, ng):
    seen = run(movedFrom="job-0")
    assert "before the move is not listed" in seen["log"]
    assert "before the move is not listed" in ng.files[0][1]


@pytest.mark.parametrize("resumed", [True, False])
def test_the_log_goes_on_when_the_run_resumes_and_starts_over_when_it_does(run, ng, monkeypatch, resumed):
    run.job_dir.mkdir(parents=True)
    query_log.append(run.job_dir, lookups_of("WebFetch", {"url": "https://earlier.example"}, {"code": 200}))
    monkeypatch.setattr(jobs.checkpoint, "resumable", lambda *a: "s-0" if resumed else None)
    assert ("https://earlier.example" in run()["log"]) is resumed


def test_the_agent_may_read_the_log_without_asking_and_is_told_to():
    assert "mcp__run__query_log" in jobs.RESEARCH_ALLOWED_TOOLS
    assert "mcp__run__query_log" in jobs.RESEARCH_SYSTEM_PROMPT
    assert agent_mcp.QUERY_LOG_TOOL["name"] == "query_log"


def test_the_hook_command_records_from_any_folder(tmp_path, monkeypatch):
    settings = json.loads(jobs.run_settings(tmp_path / "mcp.json", log_queries=True))
    [steer, logged] = settings["hooks"]["PostToolUse"]
    assert "steer_hook" in steer["hooks"][0]["command"]
    assert settings["hooks"]["PostToolUseFailure"] == [steer, logged]
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    subprocess.run(shlex.split(logged["hooks"][0]["command"]), input=json.dumps(EMPTY_SEARCH),
                   text=True, cwd=elsewhere, check=True)
    assert query_log.read(tmp_path)[0]["query"] == "lost film 1927"

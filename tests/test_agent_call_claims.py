"""Every write a run makes to its job says which claim it is from.

Reports are covered by test_agent_job_claims.py. These are the other calls:
the runner's checkpoint upload, and those of the processes the agent starts
(the `run` MCP server, the steer hook, the push guard), which learn the claim
from the job directory. The server here is a real local one that keeps
notes-graph's rule (runners/runner-protocol): a write whose claim is not the
job's current one is answered 409 and changes nothing.
"""

import io
import json
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from workflow.deploy import agent_mcp, jobs, push_guard, steer_hook
from workflow.deploy.jobs import JobClient, claude_code_argv
from workflow.deploy.registry.notesgraph import NotesGraphError

JOB = "/api/registry/workspaces/ws-1/jobs/job-1"


class Server:
    def __init__(self):
        self.seq, self.holder = 0, None
        self.old = False  # from before claims: gives no claimSeq
        self.unreadable = False
        self.taken, self.refused, self.reads = [], [], 0
        self.steers = []
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, payload, status=200):
                body = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                url = urllib.parse.urlsplit(self.path)
                query = dict(urllib.parse.parse_qsl(url.query))
                if url.path.endswith("/jobs/claim"):
                    server.give_to(json.loads(body)["runnerId"])
                    self._send({"job": server.job()})
                    return
                call = url.path[len(JOB) + 1:]
                raw = call in ("artifacts", "checkpoint")
                claim = query.get("claim") if raw else json.loads(body).get("claim")
                if claim is not None and int(claim) != server.seq:
                    server.refused.append((call, int(claim)))
                    self._send({"message": "Another runner has claimed this job"}, 409)
                    return
                server.taken.append((call, None if claim is None else int(claim)))
                self._send({
                    "steer/take": lambda: {"steers": server.steers},
                    "title": lambda: {"job": {"title": json.loads(body)["title"]}},
                    "questions": lambda: {"question": {"id": "q1", "answeredAt": 1.0,
                                                       "answer": push_guard.APPROVE, "allowed": True}},
                    "artifacts": lambda: {"artifact": {"key": "k", "name": query["name"],
                                                       "size": len(body), "url": "/k"}},
                    "checkpoint": lambda: {"checkpoint": {"seq": int(query["seq"])}},
                    "report": lambda: {"job": server.job()},
                }[call]())

            def do_GET(self):
                server.reads += 1
                if server.unreadable:
                    self._send({"message": "broken"}, 500)
                else:
                    self._send({"job": server.job()})

        self.http = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        threading.Thread(target=self.http.serve_forever, daemon=True).start()

    def give_to(self, runner):
        self.seq += 1
        self.holder = runner

    def job(self):
        job = {"id": "job-1", "agentId": "a1", "agentName": "shows", "instructions": "x",
               "context": "", "status": "running", "claimedBy": self.holder}
        return job if self.old else {**job, "claimSeq": self.seq}


@pytest.fixture
def server():
    made = Server()
    yield made
    made.http.shutdown()


@pytest.fixture
def run(server, tmp_path):
    """A job claimed by runner `mine`, set up as run_job sets one up."""
    return start(server, tmp_path)


def start(server, tmp_path):
    client = JobClient(server.url, "ws-1", token="pat")
    client.take_automations = False
    job = client.claim("laptop", "mine")
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    claude_code_argv(job, "go", job_dir, client)
    mcp = job_dir / "mcp.json"
    env = json.loads(mcp.read_text())["mcpServers"]["run"]["env"]
    clip = tmp_path / "clip.png"
    clip.write_bytes(b"png")
    # As the MCP server's own process and the hooks each make one.
    return SimpleNamespace(client=client, job_dir=job_dir, mcp=mcp, env=env, clip=clip,
                           questions=steer_hook.questions_for(mcp))


CALLS = {
    "steer/take": lambda r: r.questions.take_steers(),
    "title": lambda r: r.questions.set_title("Shows"),
    "questions": lambda r: r.questions.ask("question", "Go on?"),
    "artifacts": lambda r: r.questions.upload_artifact(str(r.clip)),
    "checkpoint": lambda r: r.client.upload_checkpoint("job-1", 3, r.clip),
}
each_call = pytest.mark.parametrize("call", CALLS)


@each_call
def test_the_call_carries_the_claim_held(server, run, call):
    CALLS[call](run)
    assert server.taken == [(call, 1)]


@each_call
def test_a_stale_call_changes_nothing_and_ends_the_run(server, run, call):
    server.give_to("other")
    with pytest.raises((agent_mcp.JobCancelled, jobs.ClaimLost)):
        CALLS[call](run)
    assert server.taken == []
    assert server.refused == [(call, 1)]


@each_call
def test_a_job_claimed_again_here_uses_the_new_claim(server, run, call):
    """The processes are running already: they pick it up from the job directory."""
    CALLS[call](run)
    run.client.claim("laptop", "mine")
    CALLS[call](run)
    assert server.taken == [(call, 1), (call, 2)]
    assert server.refused == [] and server.reads == 0


@each_call
def test_a_call_that_beats_the_answer_to_the_new_claim_is_sent_again(server, run, call):
    server.give_to("mine")
    CALLS[call](run)
    assert server.refused == [(call, 1)]
    assert server.taken == [(call, 2)]


def test_the_claim_of_a_second_runner_here_is_not_taken_for_ones_own(server, run, monkeypatch):
    """Two runners on one machine use one job folder: the second can put its
    claim there while a call of the first is under way."""
    send = run.questions._request

    def taken_over_meanwhile(method, url, *args, **kwargs):
        if server.seq == 1:
            second = JobClient(server.url, "ws-1", token="pat")
            second.claim("laptop", "second")
            second.share_claim("job-1", run.job_dir / jobs.CLAIM_FILE)
        return send(method, url, *args, **kwargs)
    monkeypatch.setattr(run.questions, "_request", taken_over_meanwhile)
    with pytest.raises(agent_mcp.JobCancelled):
        run.questions.set_title("Shows")
    assert server.taken == [] and server.refused == [("title", 1)]


@each_call
def test_a_server_without_claims_is_sent_none(server, tmp_path, call):
    server.old = True
    CALLS[call](start(server, tmp_path))
    assert server.taken == [(call, None)]


def test_an_older_servers_job_leaves_no_earlier_claim_behind(server, tmp_path):
    client = JobClient(server.url, "ws-1", token="pat")
    path = tmp_path / "claim.json"
    path.write_text(json.dumps({"claim": 9, "runner": "mine"}))
    client.share_claim("job-1", path)
    assert not path.exists()


def test_a_report_that_learns_the_new_claim_shares_it(server, run):
    server.give_to("mine")
    run.client.report("job-1", status="running")
    run.questions.set_title("Shows")
    assert server.taken == [("report", 2), ("title", 2)]
    assert server.refused == [("report", 1)]


def test_the_mcp_server_is_told_where_the_claim_is(server, run, monkeypatch):
    for key, value in run.env.items():
        monkeypatch.setenv(key, value)
    asked = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
    made = []
    monkeypatch.setattr(agent_mcp, "handle", lambda questions, *a: made.append(questions))
    monkeypatch.setattr(agent_mcp.sys, "stdin", io.StringIO(json.dumps(asked) + "\n"))
    agent_mcp.main()
    made[0].set_title("Shows")
    assert server.taken == [("title", 1)]


# --- what a lost claim does to the run ------------------------------------------


@pytest.mark.parametrize("tool, args", [
    ("set_title", {"title": "Shows"}),
    ("ask_user", {"question": "Go on?"}),
    ("approve", {"tool_name": "Bash", "input": {"command": "ls"}}),
    ("upload_artifact", {}),
])
def test_the_runs_tools_tell_the_agent_to_stop(server, run, tool, args):
    server.give_to("other")
    result = agent_mcp.call_tool(run.questions, tool, args or {"path": str(run.clip)})
    assert result["isError"]
    assert result["content"][0]["text"] == (
        "Stop: another runner has claimed this run. Do not continue the task.")


def hook(run, event):
    out = io.StringIO()
    steer_hook.main([str(run.mcp)], io.StringIO(json.dumps({"hook_event_name": event})), out)
    return out.getvalue()


def test_the_hook_ends_the_agent_and_takes_no_messages(server, run):
    server.steers = [{"text": "Skip tests"}]
    assert "Skip tests" in hook(run, "PostToolUse")
    server.give_to("other")
    told = json.loads(hook(run, "PostToolUse"))
    assert told["continue"] is False and "another runner" in told["stopReason"]
    assert hook(run, "Stop") == "", "it is ending already: not sent back to work"
    assert [c for c, _ in server.taken] == ["steer/take"]


def test_a_push_is_refused_once_the_run_is_another_runners(server, run, monkeypatch):
    monkeypatch.setattr(push_guard, "changes", lambda push, uncommitted: ({".github/x.yml": {"1"}}, "+x"))
    assert push_guard.refusal([None], False, run.mcp) is None
    (run.job_dir / push_guard.APPROVED_FILE).unlink()
    server.give_to("other")
    assert push_guard.refusal([None], False, run.mcp) == (
        "Not pushed, and stop here: another runner has claimed this run.")


def test_a_refused_checkpoint_stops_the_run(server, run, monkeypatch):
    monkeypatch.setattr(jobs.checkpoint, "newest_seq", lambda job_dir: 3)
    monkeypatch.setattr(jobs.checkpoint, "pack",
                        lambda job_dir, dest: dest.write_bytes(b"tar") and 3)
    uploader = jobs._CheckpointUploader(run.client, "job-1", run.job_dir)
    reporter = jobs._Reporter(run.client, "job-1", None, uploader)
    server.give_to("other")
    assert uploader.flush() is False
    assert reporter("more\n") is True
    assert reporter.stop_reason == "lost"
    assert not uploader.flush()
    assert server.refused == [("checkpoint", 1)], "told once, then silent"
    assert server.taken == []


@each_call
def test_a_refusal_that_cannot_be_checked_is_not_a_lost_claim(server, run, call):
    """The call fails as it would on any server error; the run goes on."""
    server.give_to("mine")
    server.unreadable = True
    try:
        CALLS[call](run)
    except (agent_mcp.JobCancelled, jobs.ClaimLost):
        pytest.fail("called lost")
    except (OSError, NotesGraphError):
        pass
    server.unreadable = False
    CALLS[call](run)
    assert server.taken == [(call, 2)]

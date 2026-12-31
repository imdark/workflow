"""What an agent run costs this Mac while it waits for an answer, and how it
comes back. Not a test: run it by hand.

    python tests/integration/measure_suspended_run.py [--limit 5] [--wait 15] [--kind question|permission] [--background 0]

Runs the real `serve` loop, tmux and the real Claude Code CLI against a
stand-in for the model and an in-memory jobs API, all under a temporary HOME,
so it is free and touches nothing of yours. One slot, two jobs: the first
asks, the second queues behind it.

--limit is the server's limit on waiting, in seconds (0: never suspend), and
--wait how long the question stays open before it is answered. --background
leaves a command running that many seconds beside the question, which should
put the suspension off until it ends. Prints one JSON object. NotesGraph's scripts/measure-suspended-run.mts does the same for the
cloud runner.
"""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ANSWER = "Cosmo is seven"
USAGE = {"input_tokens": 10, "output_tokens": 5,
         "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}


def serve_http(handle) -> ThreadingHTTPServer:
    """An HTTP server on a free port; `handle(method, path, body)` returns
    (status, content type, bytes)."""
    class Handler(BaseHTTPRequestHandler):
        def _any(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                body = {}
            status, kind, out = handle(self.command, self.path.split("?")[0], body)
            try:
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
            except OSError:
                pass  # the caller was killed

        do_GET = do_POST = do_PUT = do_DELETE = _any

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class Model:
    """Asks once in the job "asks", makes a call again when told to, and
    otherwise finishes."""

    def __init__(self, tool: str, tool_input: dict, background: float = 0):
        self.tool, self.tool_input = tool, tool_input
        self.background = background
        self.calls: list = []

    def handle(self, method: str, path: str, body: dict) -> tuple:
        if not path.endswith("/messages"):
            return 200, "application/json", b'{"input_tokens": 10}'
        n = len(self.calls) + 1
        messages = body.get("messages") or []
        last = next((m for m in reversed(messages) if m.get("role") == "user"), {})
        said = self._text(last.get("content"))
        call = bool(body.get("tools")) and (
            "make the same call" in said
            or ("Task asks" in json.dumps(messages) and '"tool_use"' not in json.dumps(messages)))
        tool, tool_input = self.tool, self.tool_input
        if self.background and body.get("tools") and "Task asks" in json.dumps(messages):
            made = json.dumps(messages).count('"tool_use"')
            call = made < 2
            if not made:
                tool, tool_input = "Bash", {"command": f"sleep {self.background:g}",
                                            "run_in_background": True}
        if body.get("tools"):
            self.calls.append({"at": time.time(), "told": said[-700:]})
        block = ({"type": "tool_use", "id": f"toolu_stub_{n}_{int(time.time() * 1000)}",
                  "name": tool, "input": tool_input}
                 if call else {"type": "text", "text": f"stub answer {n}"})
        stop = "tool_use" if call else "end_turn"
        message = {"id": f"msg_{time.time_ns()}", "type": "message", "role": "assistant",
                   "model": body.get("model"), "content": [block], "stop_reason": stop,
                   "stop_sequence": None, "usage": USAGE}
        if not body.get("stream"):
            return 200, "application/json", json.dumps(message).encode()
        start = ({**block, "input": {}} if call else {**block, "text": ""})
        delta = ({"type": "input_json_delta", "partial_json": json.dumps(tool_input)}
                 if call else {"type": "text_delta", "text": block["text"]})
        events = [
            {"type": "message_start", "message": {**message, "content": [], "stop_reason": None}},
            {"type": "content_block_start", "index": 0, "content_block": start},
            {"type": "content_block_delta", "index": 0, "delta": delta},
            {"type": "content_block_stop", "index": 0},
            {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None},
             "usage": {"output_tokens": USAGE["output_tokens"]}},
            {"type": "message_stop"}]
        out = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
        return 200, "text/event-stream", out.encode()

    @staticmethod
    def _text(content) -> str:
        if isinstance(content, str):
            return content
        parts = []
        for part in content or []:
            if part.get("type") == "tool_result":
                inner = part.get("content")
                inner = inner if isinstance(inner, str) else " ".join(
                    p.get("text", "") for p in inner or [])
                parts.append(f"[tool_result{' error' if part.get('is_error') else ''}] {inner}")
            else:
                parts.append(part.get("text") or f"[{part.get('type')}]")
        return " ".join(parts)


class Registry:
    """The jobs API, answering as notes-graph's plugins/registry does."""

    def __init__(self, ids: list, limit_ms):
        self.lock = threading.Lock()
        self.jobs = {id: {"id": id, "kind": "agent", "agentName": "Measure", "status": "queued",
                          "instructions": "Do the task.", "context": f"Task {id}", "title": id,
                          "model": "claude-code", "log": "", "suspendAfterMs": limit_ms}
                     for id in ids}
        self.question = None
        self.asked_at = None
        self.suspended = None
        self.suspended_at = None

    def handle(self, method: str, path: str, body: dict) -> tuple:
        if "/api/registry/" not in path:
            return 404, "application/json", b"{}"
        with self.lock:
            return 200, "application/json", json.dumps(self._route(path, body)).encode()

    def _route(self, path: str, body: dict) -> dict:
        if path.endswith("/claim"):
            job = next((j for j in self.jobs.values() if j["status"] == "queued"), None)
            if job:
                job["status"] = "running"
                job.setdefault("claimedAt", time.time())
            return {"job": job, "maxJobs": None}
        id, _, rest = path.partition("/jobs/")[2].partition("/")
        job = self.jobs.get(id)
        if not job:
            return {"device": {}}
        if rest == "report":
            job["log"] += body.get("logAppend") or ""
            if job["status"] == "running":
                job.update({k: v for k, v in body.items() if k not in ("logAppend", "leaseSeconds")})
        elif rest == "questions":
            self.question = {**body, "id": "q1", "answeredAt": None}
            self.asked_at = time.time()
            return {"question": self.question}
        elif rest.startswith("questions/"):
            return {"question": self.question, "jobStatus": job["status"]}
        elif rest == "suspend":
            if job["status"] == "running" and not self.question["answeredAt"]:
                self.suspended = id
                self.suspended_at = time.time()
            return {"suspended": self.suspended == id, "jobStatus": job["status"]}
        elif rest == "steer/take":
            return {"steers": []}
        return {"job": job}

    def answer(self, **fields) -> None:
        with self.lock:
            self.question.update(fields, answeredAt=time.time())
            if self.suspended:
                self.jobs[self.suspended]["status"] = "queued"
                self.suspended = None


def processes(job_dir: Path) -> dict:
    """The job's processes now: how many are Claude, how many in all, and
    their resident memory in MB."""
    rows = {}
    for line in subprocess.run(["ps", "-axo", "pid=,ppid=,rss=,command="],
                               capture_output=True, text=True).stdout.splitlines():
        pid, ppid, rss, command = line.split(None, 3)
        rows[pid] = (ppid, int(rss), command)
    found = {pid for pid, (_, _, command) in rows.items() if str(job_dir) in command}
    while True:
        more = {pid for pid, row in rows.items() if row[0] in found} - found
        if not more:
            break
        found |= more
    claude = [p for p in found if Path(rows[p][2].split()[0]).name == "claude"]
    return {"claudeProcesses": len(claude),
            "claudeRssMb": round(sum(rows[p][1] for p in claude) / 1024),
            "jobProcesses": len(found),
            "jobRssMb": round(sum(rows[p][1] for p in found) / 1024)}


def until(what: str, test, seconds: float = 60) -> None:
    end = time.time() + seconds
    while not test():
        if time.time() > end:
            raise TimeoutError(f"timed out waiting for {what}")
        time.sleep(0.05)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=float, default=5)
    parser.add_argument("--wait", type=float, default=15)
    parser.add_argument("--kind", choices=("question", "permission"), default="question")
    parser.add_argument("--keep", action="store_true", help="keep the temporary HOME")
    parser.add_argument("--background", type=float, default=0)
    options = parser.parse_args()

    home = Path(tempfile.mkdtemp(prefix="suspended-")).resolve()
    permission = options.kind == "permission"
    model = Model("Bash", {"command": "echo ran >> \"$HOME/proof.txt\"", "description": "Leave proof"}
                  ) if permission else Model("mcp__run__ask_user", {"question": "Who is Cosmo?"},
                             options.background)
    registry = Registry(["asks"] if permission else ["asks", "waits"],
                        int(options.limit * 1000) or None)
    model_server, api = serve_http(model.handle), serve_http(registry.handle)

    for name in ("CLAUDE_CONFIG_DIR", "TMUX", "CLAUDECODE", "ANTHROPIC_AUTH_TOKEN",
                 "CLAUDE_CODE_OAUTH_TOKEN"):
        os.environ.pop(name, None)
    for who in ("AUTHOR", "COMMITTER"):
        os.environ.update({f"GIT_{who}_NAME": "measure", f"GIT_{who}_EMAIL": "measure@localhost"})
    os.environ.update({
        "HOME": str(home), "TMUX_TMPDIR": str(home), "NG_NOTIFY": "0",
        "ANTHROPIC_API_KEY": "stub-key", "PYTHONPATH": str(REPO),
        "ANTHROPIC_BASE_URL": f"http://127.0.0.1:{model_server.server_port}",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"})
    checkout = home / "checkout"
    checkout.mkdir()
    subprocess.run(["git", "init", "-q", str(checkout)], check=True)
    subprocess.run(["git", "-C", str(checkout), "commit", "-q", "--allow-empty", "-m", "start"],
                   check=True)
    os.chdir(checkout)

    sys.path.insert(0, str(REPO))
    from workflow.deploy import jobs  # after HOME: JOB_ROOT is under it

    client = jobs.JobClient(f"http://127.0.0.1:{api.server_port}", "w", "token")
    stop = threading.Event()
    events: list = []
    serving = threading.Thread(target=jobs.serve, args=(client, "mac"), daemon=True, kwargs=dict(
        runner_id="measure", poll_seconds=1, max_jobs=1, config={}, stop_when=stop.is_set,
        on_event=lambda kind, job=None, detail="": events.append(
            f"{kind} {getattr(job, 'id', job or '')} {detail}".strip())))
    serving.start()

    job_dir, failed, waiting = jobs.JOB_ROOT / "asks", None, {}
    answered_at = before = 0
    try:
        until("the question", lambda: registry.question)
        time.sleep(options.wait)
        first, second = registry.jobs["asks"], registry.jobs.get("waits", {})
        waiting = {
            **processes(job_dir),
            "suspended": registry.suspended == "asks",
            "suspendedAfterSeconds": (round(registry.suspended_at - registry.asked_at, 1)
                                      if registry.suspended_at else None),
            "firstJobStatus": first["status"], "secondJobStatus": second.get("status"),
            "secondJobStartedAfterSeconds": (round(second["claimedAt"] - registry.asked_at, 1)
                                             if second.get("claimedAt") else None)}
        before, answered_at = len(model.calls), time.time()
        registry.answer(**({"allowed": True, "answer": None} if permission else {"answer": ANSWER}))
        until("both jobs to end", lambda: all(
            j["status"] not in ("queued", "running") for j in registry.jobs.values()))
    except Exception as e:  # noqa: BLE001 - reported with whatever was measured
        failed = f"{type(e).__name__}: {e}"
    stop.set()
    if not failed:
        serving.join(20)
    proof = home / "proof.txt"
    print(json.dumps({
        "kind": options.kind, "limitSeconds": options.limit, "waitSeconds": options.wait,
        "failed": failed, "whileWaiting": waiting,
        "answerToModelSeconds": (round(model.calls[before]["at"] - answered_at, 2)
                                 if len(model.calls) > before else None),
        "modelWasToldAfterwards": [c["told"] for c in model.calls[before:]],
        **({"commandRan": len(proof.read_text().splitlines()) if proof.exists() else 0}
           if permission else {}),
        "jobs": [{**{k: j.get(k) for k in ("id", "status", "result", "steps", "costUsd",
                                            "tokens", "error")}, "log": j["log"].splitlines()}
                 for j in registry.jobs.values()],
        "runner": events,
        "leftInJobDir": sorted(p.name for p in job_dir.iterdir()) if job_dir.exists() else [],
    }, indent=2, ensure_ascii=False))
    subprocess.run(["tmux", "kill-server"], capture_output=True)
    if options.keep:
        print(home, file=sys.stderr)
    else:
        shutil.rmtree(home, ignore_errors=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

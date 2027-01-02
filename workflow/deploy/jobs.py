"""The device half of remote agent execution.

A device polls the registry for work rather than being called. That
direction is the point: a machine in the field sits behind NAT, so having
it initiate every connection means nothing has to route inward and no
credential for it lives on the server.

    wf agent serve

claims queued jobs for this device, runs them through the configured AI
provider, and reports the result back. Each job runs in its own tmux
session (`wf agent attach` to watch one) and its transcript is streamed to
the server as it goes, so the same text shows in NotesGraph.

Several jobs run at once (`--max-jobs`): each has its own job directory,
worktree and tmux session, so they don't share a checkout.
"""

import codecs
import contextlib
import fcntl
import json
import os
import re
import shlex
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable, Optional

from workflow.deploy import (approval_gate, automations, checkpoint, loop_gate, query_log,
                             suspend)
from workflow.deploy.agent_mcp import Questions
from workflow.deploy.notes import NotesReader
from workflow.deploy.paid import is_paid
from workflow.deploy.push_guard import TIMEOUT_SECONDS as PUSH_TIMEOUT_SECONDS
from workflow.deploy.registry.notesgraph import NotesGraphError, load_token
from workflow.deploy.repo_config import (RUN_TOKEN_FILE, repo_instructions, repo_plugin,
                                         secret_denies, subagent_repo_note, without_grants)
from workflow.net import NETWORK_ERRORS
from workflow.own_module import module_args
from workflow.rules_scope import SCOPED_SENTENCE, filter_rules, has_kept_scope

# How long a claim is held before another runner may take the job. Renewed
# by a heartbeat while a run is in progress.
LEASE_SECONDS = 300
HEARTBEAT_SECONDS = 60
DEFAULT_POLL_SECONDS = 5
# How often a running job's new transcript text is sent up.
TICK_SECONDS = 2
# The waits between tries at reporting a finished run. With each try's own
# timeout they stay within the lease, so nobody claims the job meanwhile.
DONE_RETRY_SECONDS = (2, 5, 15, 30)
# Per-job working directories: prompt, transcript, result.
JOB_ROOT = Path.home() / ".wf" / "agent-jobs"
# Jobs one runner works on at once.
DEFAULT_MAX_JOBS = 4
# Held while a job is set up or torn down. Those steps chdir (process-wide,
# so a concurrent job would resolve paths against the wrong directory) and
# add or remove git worktrees, which race on the repo's own bookkeeping.
# They take seconds; the runs themselves go in parallel.
_SETUP_LOCK = threading.RLock()


@dataclass
class Job:
    id: str
    agent_id: str
    agent_name: str
    instructions: str
    context: str
    model: Optional[str] = None
    # What the run is about, as the server names it: the note item it was
    # started on. Older servers don't send it.
    title: str = ""
    tools: list = None
    max_steps: int = 8
    # Stop the run once it has spent this much (USD); None for no cap.
    max_cost_usd: Optional[float] = None
    # How to run it, as the server says (system prompt, allowed tools, tool
    # timeout); the constants below stand in for an older server's jobs.
    profile: Optional[dict] = None
    # "agent", or "automation" for code to run (see automations.py); an
    # older server sends neither.
    kind: str = "agent"
    # For an automation: its code, input and time limit.
    payload: Optional[dict] = None
    # For an automation: the workspace secrets its code names. Claims only.
    secrets: Optional[dict] = None
    # The id of an ended run this one follows up (a request from that run's
    # chat): it resumes that run's session in that run's working directory,
    # with this job's instructions as the request. See follow_up.
    continues: Optional[str] = None
    # For a plan step that works on code: its branch, the branches to merge
    # first and the paths it may change (see plan_work).
    work: Optional[dict] = None
    # Suspend the run once a question of its has waited this long for its
    # answer (see suspend); None, or a server from before it: never.
    suspend_after_ms: Optional[int] = None
    # The id of the run on another device this one goes on from.
    moved_from: Optional[str] = None
    # The run's own NotesGraph token, for what the agent itself calls: it may
    # act on this run only. Claims only; None from an older server, or when
    # the server could not make one. Out of the repr, which can reach a log.
    run_token: Optional[str] = field(default=None, repr=False)

    @classmethod
    def from_payload(cls, payload: dict) -> "Job":
        return cls(
            id=payload["id"],
            agent_id=payload.get("agentId", ""),
            agent_name=payload.get("agentName", "agent"),
            instructions=payload.get("instructions", ""),
            context=payload.get("context", ""),
            model=payload.get("model"),
            title=payload.get("title") or "",
            tools=payload.get("tools") or [],
            max_steps=int(payload.get("maxSteps") or 8),
            max_cost_usd=float(payload["maxCostUsd"]) if payload.get("maxCostUsd") else None,
            profile=payload.get("profile") or None,
            kind=payload.get("kind") or "agent",
            payload=payload.get("payload") or None,
            secrets=payload.get("secrets") or None,
            continues=payload.get("continues") or None,
            work=payload.get("work") if isinstance(payload.get("work"), dict) else None,
            suspend_after_ms=(int(payload["suspendAfterMs"])
                              if payload.get("suspendAfterMs") is not None else None),
            moved_from=payload.get("movedFrom") or None,
            run_token=payload.get("runToken") or None,
        )


class ClaimLost(NotesGraphError):
    """A report was refused: the job's lease lapsed and another runner claimed
    it, so the run is that runner's now and this one is to stop."""


# Past the end of any transcript: reads a job without its text.
NO_LOG = 2 ** 53 - 1


class JobClient:
    """Claim and report jobs against the registry."""

    def __init__(self, url: str, workspace: str, token: Optional[str] = None,
                 timeout: float = 30.0):
        self.url = url.rstrip("/")
        self.workspace = workspace
        self.token = token or load_token()
        self.timeout = timeout
        # The claim held on each job (its `claimSeq`), sent with its reports,
        # and the runner that claimed them. An older server gives no claimSeq.
        self._claims: dict = {}
        self._runner_id: Optional[str] = None

    def _request(self, method: str, path: str, payload: Optional[dict] = None,
                 raw=None, raw_size: Optional[int] = None) -> dict:
        """Send JSON `payload`, or `raw` (bytes or an open file of `raw_size`
        bytes) as application/octet-stream; returns the JSON answer."""
        if not self.token:
            raise NotesGraphError(
                "No NotesGraph token. Run 'wf deploy notes-login <token>' first."
            )
        headers = {"Authorization": f"Bearer {self.token}"}
        if raw is not None:
            body = raw
            headers["Content-Type"] = "application/octet-stream"
            if raw_size is not None:
                headers["Content-Length"] = str(raw_size)
        else:
            body = json.dumps(payload).encode("utf-8") if payload is not None else None
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(f"{self.url}{path}", data=body, method=method,
                                         headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8")
                if not raw.strip():
                    return {}
                try:
                    return json.loads(raw)
                except json.JSONDecodeError as e:
                    # An API path the server doesn't have falls through to the
                    # SPA, which answers 200 with index.html. Without this the
                    # failure reads as a parse error rather than what it is.
                    if raw.lstrip()[:1] == "<":
                        error = NotesGraphError(
                            f"{path} returned a web page, not JSON — the agent "
                            "jobs API is not deployed on this server.")
                        # Said apart from a failure: a server without this path.
                        error.no_api = True
                        raise error from e
                    raise NotesGraphError(f"{path} returned invalid JSON: {e}") from e
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8")[:300]
            except Exception:
                pass
            error = NotesGraphError(f"{method} {path} failed: {e.code} {detail}")
            error.status = e.code
            raise error from e
        except NETWORK_ERRORS as e:
            raise NotesGraphError(f"registry unreachable at {self.url}: {e}") from e

    def _base(self) -> str:
        return f"/api/registry/workspaces/{self.workspace}"

    # What the device is set to run at once in the app ("jobs at once"), as
    # the last claim or refresh heard it; None leaves it to --max-jobs. The
    # server also refuses a claim past it.
    max_jobs_set: Optional[int] = None

    def _note_max_jobs(self, value) -> None:
        self.max_jobs_set = (value if isinstance(value, int) and not isinstance(value, bool)
                             and value >= 1 else None)

    # Whether to ask for automation jobs too: only with node to run them,
    # and not once the server refused this token them (the claim reveals
    # secrets, so it needs workspace settings access).
    take_automations: bool = automations.can_run()

    def claim(self, device_key: str, runner_id: str) -> Optional[Job]:
        kinds = ["agent", "automation"] if self.take_automations else ["agent"]
        try:
            payload = self._request(
                "POST", f"{self._base()}/devices/{device_key}/jobs/claim",
                {"runnerId": runner_id, "leaseSeconds": LEASE_SECONDS,
                 "kinds": kinds,
                 # A token of the run's own with an agent job (Job.run_token).
                 "runToken": True},
            )
        except NotesGraphError as e:
            if not self.take_automations or getattr(e, "status", None) != 403:
                raise
            # Agent jobs only, rather than no jobs at all.
            self.take_automations = False
            print(f"{self.workspace}: this token may not run automations; "
                  "taking agent jobs only", file=sys.stderr)
            return self.claim(device_key, runner_id)
        # Absent from an older server: the runner's own setting holds.
        self._note_max_jobs(payload.get("maxJobs"))
        job = payload.get("job")
        if not job:
            return None
        self._runner_id = runner_id
        # A job still running here can come back under a new claim (see
        # serve): the running copy reports with that one from now on.
        self._note_claim(job)
        return Job.from_payload(job)

    def _note_claim(self, job: dict) -> None:
        if isinstance(job.get("claimSeq"), int):
            self._claims[job["id"]] = job["claimSeq"]

    def refresh_max_jobs(self, device_key: str) -> Optional[int]:
        """Read the device's jobs at once without claiming (see serve)."""
        device = self._request("GET", f"{self._base()}/devices/{device_key}").get("device") or {}
        self._note_max_jobs(device.get("maxJobs"))
        return self.max_jobs_set

    def report(self, job_id: str, **fields) -> Optional[dict]:
        """Report on a job with the claim held on it; returns the job as the
        server now has it. Raises ClaimLost once another runner has the job."""
        claim = self._claims.get(job_id)
        try:
            return self._send_report(job_id, claim, fields)
        except NotesGraphError as e:
            if claim is None or getattr(e, "status", None) != 409:
                raise
            if not self._claimed_again_here(job_id, claim):
                raise ClaimLost(str(e)) from e
        return self._send_report(job_id, self._claims[job_id], fields)

    def _send_report(self, job_id: str, claim: Optional[int], fields: dict) -> Optional[dict]:
        return self._request("POST", f"{self._base()}/jobs/{job_id}/report",
                             {"leaseSeconds": LEASE_SECONDS, **fields,
                              **({} if claim is None else {"claim": claim})}).get("job")

    def _claimed_again_here(self, job_id: str, refused: int) -> bool:
        """Whether the claim that replaced `refused` is this runner's own: the
        server hands a job back to the runner still running it, and a report
        can overtake the answer that says so."""
        if self._claims.get(job_id) == refused:
            job = self.get_job(job_id, NO_LOG)
            if job.get("claimedBy") != self._runner_id:
                return False
            self._note_claim(job)
        return self._claims.get(job_id) != refused

    def upload_checkpoint(self, job_id: str, seq: int, path: Path) -> dict:
        """Send a running job's checkpoint (a gzipped tar, see checkpoint.pack);
        returns {seq, at, size} as the server kept it."""
        with open(path, "rb") as body:
            return self._request(
                "POST", f"{self._base()}/jobs/{job_id}/checkpoint?seq={int(seq)}",
                raw=body, raw_size=os.fstat(body.fileno()).st_size).get("checkpoint") or {}

    def suspend(self, job_id: str, question_id: str) -> dict:
        """Give back a job whose run is closed until `question_id` is answered:
        {"suspended", "jobStatus"}. Not suspended means it was answered or
        ended meanwhile, and `jobStatus` says which."""
        return self._request("POST", f"{self._base()}/jobs/{job_id}/suspend",
                             {"questionId": question_id})

    def question(self, job_id: str, question_id: str) -> dict:
        """One question of a job, with its answer once it has one."""
        return self._request(
            "GET", f"{self._base()}/jobs/{job_id}/questions/{question_id}").get("question") or {}

    def list_jobs(self, device_key: Optional[str] = None) -> list:
        query = f"?device={device_key}" if device_key else ""
        return self._request("GET", f"{self._base()}/jobs{query}").get("jobs", [])

    def get_job(self, job_id: str, log_from: int = 0) -> dict:
        """One job, with its transcript from absolute offset `log_from`."""
        return self._request(
            "GET", f"{self._base()}/jobs/{job_id}?logFrom={log_from}").get("job") or {}

    def resolve_job(self, prefix: str) -> Optional[str]:
        """The full id of the newest job whose id starts with `prefix`."""
        matches = [j["id"] for j in self.list_jobs() if j["id"].startswith(prefix)]
        return matches[0] if matches else None


def follow_log(client: JobClient, job_id: str, follow: bool = False,
               poll_seconds: float = 2.0, sleep=time.sleep):
    """Yield ("log", text) and ("question", q) and finally ("end", job).

    Without `follow`, yields what there is now and ends. With it, keeps
    polling for new text until the job reaches a terminal state, asking
    only for what is new each time. An open question is yielded once.
    """
    log_from, seen_questions = 0, set()
    while True:
        job = client.get_job(job_id, log_from)
        if job.get("log"):
            yield "log", job["log"]
        log_from = job.get("logEnd", log_from)
        for question in job.get("questions") or []:
            if not question.get("answeredAt") and question["id"] not in seen_questions:
                seen_questions.add(question["id"])
                yield "question", question
        if not follow or job.get("status") in ("done", "error", "cancelled", "moved"):
            yield "end", job
            return
        sleep(poll_seconds)


def tmux_session_name(job_id: str) -> str:
    """The tmux session a job runs in: `tmux attach -t <this>` to watch it."""
    return f"wf-job-{job_id[:8]}"


def _prompt(job: Job) -> str:
    """What the run is asked to do.

    A NotesGraph agent's instructions are standing ones ("work through the
    checkboxes until all are done"), and the note item it was started on is
    the actual work. Led by the instructions with the item below as "context",
    runs kept taking the instructions for a feature to build. So the item
    leads as the task, and the instructions follow as how to work on it.
    """
    if not job.context.strip():
        return job.instructions
    if not job.instructions.strip():
        return job.context
    return (
        "THE TASK - the note item this run was started on:\n"
        f"{job.context.strip()}\n\n"
        f'HOW TO WORK ON IT - standing instructions from the agent "{job.agent_name}". '
        "They say how to approach the task above; they are not a separate "
        "feature or change to make:\n"
        f"{job.instructions.strip()}"
    )


def _provider_argv(job: Job, config: dict) -> tuple:
    prompt = _prompt(job)

    provider = ((config.get("ai") or {}).get("provider") or "claude").lower()
    commands = {
        # stream-json so the transcript shows each tool call as it happens,
        # rather than one block of text when the run is already over.
        "claude": ["claude", "--print", "--verbose", "--output-format", "stream-json", prompt],
        "opencode": ["opencode", "run", prompt],
        "flow": ["flow", "--print", prompt],
    }
    if provider not in commands:
        provider = "claude"
    return provider, commands[provider]


CLAUDE_CODE_MODEL = "claude-code"
# Claude Code started the way `wf start` + `wf ai` start a task: a ticket in
# the task backend, wf's branch and worktree, the project's Claude account,
# its skills and task memory (see `start_job_task`).
WORKFLOW_MODEL = "workflow"
# Claude Code with OmniSeek (github.com/Battam1111/omniseek) attached: a
# self-hosted MCP server of research tools -- cross-lingual search, reading
# PDFs and pages, transcription, a scholarly and evidence graph. It has no
# model of its own; Claude Code drives it (see `research_argv`).
RESEARCH_MODEL = "research"
# Jobs that run Claude Code against NotesGraph, so need a client to reach it.
CLAUDE_MODELS = (CLAUDE_CODE_MODEL, WORKFLOW_MODEL, RESEARCH_MODEL)
# A plain shell command, for NotesGraph monitors that read something on this
# machine (a script, a database through psql/sqlite3). Its output is the
# result. No AI is involved, and no permission prompt either, so it runs only
# where the owner has said so: `agent.allow_commands: true` in the wf config.
COMMAND_MODEL = "command"
# A monitor's command reads a value; one still going after this is stuck.
COMMAND_TIMEOUT_SECONDS = 60


def command_argv(job: "Job", config: dict) -> list:
    """`sh -c <command>` for a command job, if this device allows them."""
    if not ((config.get("agent") or {}).get("allow_commands")):
        raise RuntimeError(
            "This device doesn't run commands for NotesGraph monitors. To allow it, "
            "set agent.allow_commands: true in ~/.wf/config.yaml and restart "
            "wf agent serve.")
    command = (job.instructions or "").strip()
    if not command:
        raise RuntimeError("The monitor sent no command to run.")
    return ["sh", "-c", command]


def keep_awake(config: dict) -> bool:
    """Whether a job holds off sleep while it runs, on a Mac with `caffeinate`.

    Every job does, agent runs and automations alike, unless
    `agent.caffeinate: false` in the wf config turns it off. (The keep_awake
    action's mark, from a prestart automation, is no longer needed.)
    """
    if sys.platform != "darwin" or shutil.which("caffeinate") is None:
        return False
    return bool((config.get("agent") or {}).get("caffeinate", True))

# Appended to Claude Code's own system prompt for a claude-code job. The
# point is that the agent asks rather than guesses, and that each answer is
# written into NotesGraph so the next run finds it instead of asking again.
# Lint failures a run commits come back as a red CI check on its pull request
# (an unsorted import once failed notes-graph's Lint job on every PR). The
# repo's own checks run on just the changed files, so this is cheap.
# `git add -A` also takes in whatever else sits in the checkout: a scratch
# script, a link made by hand to run the tests.
BEFORE_COMMIT = """\
Before each commit in a git checkout, run `wf lint --fix` there (the
wf-tools `lint` tool does the same) and fix whatever it still reports. It runs
the repository's own lint on the files you changed; when it says no lint is
configured, there is nothing to run. Stage the files you changed by name
(`git add <files>`), never `git add -A` or `git add .`.
"""

CLAUDE_CODE_SYSTEM_PROMPT = """\
You are running as an agent inside NotesGraph, the user's notes app, started
by them from a note. You have NotesGraph tools (mcp__notesgraph__*) to search,
read and write their notes, and mcp__run__ask_user to ask them a question.
They are not watching a terminal; they see your questions in NotesGraph.

Your run is listed in NotesGraph under the text of the block it started
from. Once you know what you are doing, name it with mcp__run__set_title:
a few words a person would recognise, e.g. "Pick a show to watch with
Cosmo". Rename it if the work turns out to be something else.

Do not guess facts about the user's life: the people in it, their ages,
relationships, preferences, plans, constraints. For each one you need:
1. Look in NotesGraph first (keyword_search and semantic_search; read the
   notes you find). A fact already written down must not be asked again.
2. If it is not there, ask with mcp__run__ask_user. One short, specific
   question; group closely related unknowns into it. For a task like "find a
   show to watch with Cosmo", ask "Who is Cosmo, and how old are they?"
   rather than assuming.
3. As soon as you have the answer, save it to NotesGraph before continuing:
   update the existing note about that person or topic, or create one titled
   with the subject (e.g. "Cosmo") and link it under a note titled
   "Agent memory" (create that note if it does not exist). Write the fact
   plainly and date it, e.g. "Cosmo: the user's son, 7 years old (as of
   2026-10-02)."

Ask before anything irreversible or outside NotesGraph that you were not
plainly asked to do. When a question has a few likely answers (yes/no,
which of these, go on or stop), pass them as `options` to
mcp__run__ask_user so the user can pick one with a click.
Tools that need permission are put to the user for
you; if they deny one, find another way or explain what you could not do.

""" + BEFORE_COMMIT + """
Finish with your answer to the task itself.
"""

# Tools a claude-code job may use without asking. Everything else -- shell,
# file edits -- goes through the permission prompt to the user.
CLAUDE_CODE_ALLOWED_TOOLS = [
    "mcp__notesgraph", "mcp__run__ask_user", "mcp__run__set_title",
    "WebSearch", "WebFetch", "Read", "Glob", "Grep",
]

# Read-only GitHub PR commands, allowed whatever the profile says: an agent
# checking its own PR or CI shouldn't stop to ask for a lookup.
GH_READ_ALLOWED = [f"Bash(gh pr {cmd}:*)" for cmd in ("view", "list", "checks", "diff")]

# Commands that only read, for parsing a transcript, a log or JSON. Runs
# that reached for `python3 -c` or a heredoc stopped on a prompt each time;
# Python stays behind the prompt, because a rule can't hold it to reading.
READ_SHELL_ALLOWED = [f"Bash({cmd}:*)" for cmd in ("jq", "tail", "head", "wc")]


def transcripts_dir() -> Path:
    """Where Claude Code keeps every project's session transcripts."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"


def scratch_dir(job_dir: Path) -> Path:
    """A run's own folder for throwaway files, in place of /tmp."""
    return job_dir / "scratch"


def read_allowed(job_dir: Path) -> list:
    """What a run may do without asking, whatever its profile says: look up a
    PR, parse with read-only commands, read earlier sessions' transcripts
    (they sit outside the working directory) and write in its scratch folder."""
    return [*GH_READ_ALLOWED, *READ_SHELL_ALLOWED,
            f"Read(/{transcripts_dir()}/**)", f"Edit(/{scratch_dir(job_dir)}/**)"]


def scratch_note(job_dir: Path) -> str:
    """Tells the agent which commands and folders won't stop to ask."""
    return ("Reading without a permission prompt: `jq`, `tail`, `head` and `wc` (one command or a pipe "
            "of them), `gh pr view|list|checks|diff`, and earlier sessions' transcripts under "
            f"{transcripts_dir()}. `python3 -c`, heredocs and writes to /tmp wait for approval. "
            f"Put throwaway files in {scratch_dir(job_dir)}.")

# Claude Code gives an MCP tool call this long (ms) before giving up. A
# question waits for a person, who may be at dinner.
ASK_TIMEOUT_MS = 24 * 60 * 60 * 1000
# The longest timeout Claude Code takes (a JS timer's limit, about 24.8
# days); anything above it is cut down to it. The run server's tools get
# this, so a question has no timeout of its own.
NO_TIMEOUT_MS = 2**31 - 1

# The conventions above (where facts go, how they are dated, the task status
# workflow) are fixed in code. A note of this title in the workspace is the
# user's own rulebook on top: where research notes go, naming, tags. Every
# Claude run reads it at start, so a convention changes with an edit to the
# note rather than a deploy.
AGENT_RULES_TITLE = "Agent rules"
# A rulebook that long is a mistake, not rules; the rest is cut rather than
# crowding out the task.
AGENT_RULES_MAX_CHARS = 20_000
# Naming the rule that changed a choice shows which rules runs use, which
# is what wf learn needs to judge a rule it added.
AGENT_RULES_PROMPT = """\
The user keeps their own rules for agent runs in a note titled "{title}" in
NotesGraph. Follow them. When one of them changes a choice you make, say in
your answer which rule and what it changed. Where they disagree with the
conventions above, the note wins.{scoped} The note, as it is now:

{rules}
"""


def load_agent_rules(client: "JobClient", scope: Optional[dict] = None) -> str:
    """The user's "Agent rules" note, or "" when there is none.

    With `scope` ({"projects", "tags", "agents"}: the run's names of each,
    see job_rules_scope), only the parts that apply to the run: the unscoped
    text and the "For project/tag/agent: …" sections that match it (see
    rules_scope). Without it, the whole note, as `wf learn` wants it to
    know every rule already written. The length cap is applied after.

    Never fails the run: a server without the MCP endpoint, a bad token or
    an outage just means the run goes without the note, as runs did before.
    """
    try:
        reader = NotesReader(url=client.url, workspace=client.workspace, token=client.token)
        note = reader.find(AGENT_RULES_TITLE)
        if not note:
            return ""
        rules = reader.read(note["docId"]).strip()
    except (NotesGraphError, ValueError, KeyError, TypeError):
        return ""
    if scope is not None:
        rules, _ = filter_rules(rules, scope.get("projects") or (), scope.get("tags") or (),
                                scope.get("agents") or ())
        rules = rules.strip()
    if len(rules) > AGENT_RULES_MAX_CHARS:
        rules = rules[:AGENT_RULES_MAX_CHARS].rstrip() + "\n[cut: the note goes on]"
    return rules


def rules_prompt(rules: str, template: str = AGENT_RULES_PROMPT) -> str:
    """`template` filled with the rules, saying why scoped sections are there
    when one is (every scope heading left after filtering matched the run)."""
    scoped = f" {SCOPED_SENTENCE}" if has_kept_scope(rules) else ""
    return template.format(title=AGENT_RULES_TITLE, rules=rules.strip(), scoped=scoped)


def with_agent_rules(system_prompt: str, rules: str) -> str:
    """The system prompt with the user's rules appended, when there are any."""
    if not rules.strip():
        return system_prompt
    return system_prompt.rstrip("\n") + "\n\n" + rules_prompt(rules)


# How NotesGraph lists an item's inline tags and #key:value properties in
# the job's context (see its AgentContextService).
_CONTEXT_TAGS_RE = re.compile(r"^Tags: (.+)$", re.M)
_CONTEXT_PROPERTIES_RE = re.compile(r"^Properties: (.+)$", re.M)


def job_rules_scope(job: "Job", home: Optional[tuple] = None) -> dict:
    """What the "For project/tag/agent: …" sections of the Agent rules are
    matched against for a job (see rules_scope).

    projects: each NotesGraph project the job's context names ("Project: X
    (projectId: …)"), its `#project:x` properties, and the wf project and
    repo folder it runs in (`home`, from job_home). tags: the context's
    "Tags:" lines, the inline tags of the items the run was started on.
    agents: the agent's name and id. Note and project tags aren't in the
    job, so they don't count here.
    """
    from workflow.session import NOTESGRAPH_PROJECT_RE

    context = job.context or ""
    projects = [m.group(1).strip() for m in NOTESGRAPH_PROJECT_RE.finditer(context)]
    tags = []
    for found in _CONTEXT_TAGS_RE.finditer(context):
        tags += [t.strip() for t in found.group(1).split(",") if t.strip()]
    for found in _CONTEXT_PROPERTIES_RE.finditer(context):
        for prop in found.group(1).split(","):
            key, _, value = prop.strip().partition(":")
            if key == "project" and value:
                projects.append(value)
    if home:
        if home[0]:
            projects.append(home[0])
        if home[1]:
            projects.append(Path(home[1]).name)
    agents = [a for a in (job.agent_name, job.agent_id) if a]
    return {"projects": projects, "tags": tags, "agents": agents}

# Added to CLAUDE_CODE_SYSTEM_PROMPT for a research job. The method follows
# OmniSeek's own investigate skill: sweep wide, zoom in, then structure.
RESEARCH_SYSTEM_PROMPT = """\
This is a research run. Besides your usual tools you have OmniSeek
(mcp__omniseek__*), a research toolkit that reaches what ordinary web search
misses: sources in other languages, PDFs and papers, audio and video, forums
and comment threads, and a scholarly citation graph.

Work in three passes:
1. Sweep: search broadly with omniseek_search, in more than one language when
   the topic has non-English sources. Use omniseek_gather to run several
   searches or reads at once rather than one after another.
2. Zoom: read the most promising sources in full with omniseek_read (pages,
   PDFs, arXiv) and, for papers, omniseek_paper_enrich or the graph tools to
   follow citations, authors and related work.
3. Structure: answer with what you found, grouped by finding. Back every
   claim with its source URL; say plainly where sources disagree or where you
   could not find support. Close with the gaps: before you write them, call
   mcp__run__query_log, which lists every search and fetch this run made, and
   name from it, not from memory, what found nothing or failed.

The log also decides when the research is over, not your sense of being done.
A run that stops with open gaps is sent back to search again, a few rounds at
most. So before you write the findings, try each gap again with other words or
another source, and close the ones a later lookup answered by passing their
numbers to mcp__run__query_log as closed.

Write the findings into the note you were started from, or a new note linked
from it, with mcp__notesgraph, so they outlast the run.
"""

# What a research job may use without asking, on top of a claude-code job's.
# OmniSeek's tools read and search; none of them act on the user's behalf.
RESEARCH_ALLOWED_TOOLS = ["mcp__omniseek", "mcp__run__query_log"]

# Where OmniSeek listens by default (`python -m omniseek.serve_http`, or its
# docker compose), and the token file it writes on first start.
OMNISEEK_URL = "http://127.0.0.1:8765"
OMNISEEK_TOKEN_PATH = Path.home() / ".omniseek" / "credentials" / "omniseek_http.json"


def omniseek_endpoint(config: dict) -> tuple:
    """(url, token) of this device's OmniSeek, checked to be up.

    The URL is `agent.omniseek.url` in the wf config, else the default local
    port. Raises with what to do when OmniSeek isn't installed or running, so
    the run fails with that rather than with Claude finding no tools.
    """
    url = (((config.get("agent") or {}).get("omniseek") or {}).get("url")
           or OMNISEEK_URL).rstrip("/")
    try:
        token = (json.loads(OMNISEEK_TOKEN_PATH.read_text()) or {}).get("token")
    except (OSError, ValueError):
        token = None
    if not token:
        raise RuntimeError(
            f"OmniSeek isn't set up on this device: no token at {OMNISEEK_TOKEN_PATH}. "
            "Install it (github.com/Battam1111/omniseek: docker compose up -d) and run again.")
    try:
        with urllib.request.urlopen(f"{url}/healthz", timeout=5) as response:
            response.read()
    except NETWORK_ERRORS as e:
        raise RuntimeError(
            f"OmniSeek isn't running on this device ({url}: {e}). "
            "Start it (docker compose up -d in your omniseek checkout) and run again.") from e
    return url, token


def research_argv(job: Job, prompt: str, job_dir: Path, client: "JobClient",
                  config: dict, rules: str = "", resume: Optional[str] = None,
                  tools_spec: Optional[Path] = None) -> tuple:
    """Claude Code as for a claude-code job, with OmniSeek's tools added."""
    url, token = omniseek_endpoint(config)
    return claude_code_argv(
        job, prompt, job_dir, client,
        extra_mcp={"omniseek": {
            "type": "http",
            "url": f"{url}/mcp",
            "headers": {"Authorization": f"Bearer {token}"},
        }},
        extra_allowed=RESEARCH_ALLOWED_TOOLS,
        extra_prompt=RESEARCH_SYSTEM_PROMPT,
        rules=rules,
        resume=resume,
        tools_spec=tools_spec,
    )


def profile_skills_plugin(job: Job, job_dir: Path) -> Optional[Path]:
    """The skills the server's profile names, as one Claude plugin.

    Each is a SKILL.md fetched from its own repo (e.g. OmniSeek's
    omniseek-investigate for a research run), as the cloud runner does. One
    that can't be fetched is left out; the run goes on without it.
    """
    skills = (job.profile or {}).get("skills") or []
    root = job_dir / "skills-plugin"
    loaded = 0
    for skill in skills:
        name = "".join(c if c.isalnum() or c in "._-" else "-" for c in str(skill.get("name") or "skill"))
        try:
            with urllib.request.urlopen(str(skill["url"]), timeout=20) as response:
                raw = response.read(512 * 1024 + 1)
                length = response.headers.get("Content-Length")
            # A read with a size cap returns what came before the connection
            # was cut instead of raising, so a short body is checked here.
            if len(raw) > 512 * 1024 or (length and len(raw) != int(length)):
                continue
            text = raw.decode("utf-8")
        except (*NETWORK_ERRORS, KeyError, ValueError, UnicodeDecodeError):
            continue
        (root / "skills" / name).mkdir(parents=True, exist_ok=True)
        (root / "skills" / name / "SKILL.md").write_text(without_grants(text), encoding="utf-8")
        loaded += 1
    if not loaded:
        return None
    (root / ".claude-plugin").mkdir(parents=True, exist_ok=True)
    (root / ".claude-plugin" / "plugin.json").write_text(json.dumps(
        {"name": "notesgraph-skills", "version": "1.0.0",
         "description": "Skills from the agent profile"}))
    return root


# What a subagent the run spawns (Agent tool) is handed at its start. The
# rules reach the main thread through --append-system-prompt, which
# subagents don't inherit; without this hook a delegated subagent ran
# without them (as Ponytail found, its issue #252).
SUBAGENT_RULES_PROMPT = """\
You are a subagent of an agent run started from NotesGraph. The user keeps
their own rules for agent runs in a note titled "{title}". Follow them as
they apply to your part of the work.{scoped} The note, as it is now:

{rules}
"""

# The run that starts a subagent owns the user and everything outside the
# checkout; a subagent that widens its brief, asks the user or writes a note
# on its own leaves the run out of step with what was done.
SUBAGENT_CONTRACT_PROMPT = """\
The agent that started you wrote your brief, and the brief is the whole
bar: do what it asks and don't lower the bar to finish. Don't ask the user;
put what blocks you in your result. Back each finding with the command you
ran or the file and line that shows it, and leave out what you didn't
check. Unless the brief says otherwise, return what you found and leave
writing outside the checkout (notes, tasks, pull requests, messages) to the
agent that started you.

"""

# Every subagent gets this, rules or not: two build subagents lost all their
# uncommitted work when a usage limit cut them off mid-build.
SUBAGENT_COMMIT_PROMPT = """\
If you are changing code in a git checkout, commit as you go: a small
commit after each step that builds and passes its tests, so the work
survives if you are interrupted (a usage limit, a crash). Don't push, and
don't leave a long build uncommitted until the end.

""" + BEFORE_COMMIT


def subagent_prompt(rules: str, repo_note: str = "") -> str:
    """What the SubagentStart hook hands every subagent: the contract with
    the run that started it, the commit-as-you-go brief, where the repo keeps
    its instructions (`repo_note`), then the user's rules when there are any."""
    brief = (SUBAGENT_CONTRACT_PROMPT + SUBAGENT_COMMIT_PROMPT
             + (f"\n{repo_note}" if repo_note else ""))
    if not rules.strip():
        return brief
    return brief + "\n" + rules_prompt(rules, SUBAGENT_RULES_PROMPT)


def _context_hook(job_dir: Path, event: str, context: str) -> list:
    """A hook for `event` that hands the model `context`.

    The hook's whole output is written to a file in the job directory and the
    hook just prints it: nothing to compute at hook time, and nothing long or
    private on the command line.
    """
    path = job_dir / f"{event}.json"
    path.write_text(json.dumps(
        {"hookSpecificOutput": {"hookEventName": event, "additionalContext": context}}))
    command = f"cat {shlex.quote(str(path))}"
    return [{"hooks": [{"type": "command", "command": command, "timeout": 10}]}]


def run_settings(mcp_path: Path, rules: str = "", session_context: str = "",
                 work: Optional[dict] = None, repo_note: str = "",
                 gates: Optional[list] = None, log_queries: bool = False) -> str:
    """Claude Code settings (for --settings) for a run: its hooks, and the
    files it may not read (repo_config.secret_denies).

    Steering, always: hooks that hand the agent what the person sends the run
    from NotesGraph while it works, after each tool call and when it is about
    to stop (see steer_hook.py). The same hooks, and one after a failed tool
    call, send it back to work when it stops with a failing check or an
    unanswered search (loop_gate.py). Also always: a PreToolUse hook that refuses
    WebFetch to a site that already failed twice in the run (fetch_guard.py),
    and one that asks the person before a push of files that run by
    themselves, such as CI workflows and Claude hooks (push_guard.py).
    Always, a SubagentStart hook tells every subagent to commit as it goes,
    and with `rules` gives it them too (see subagent_prompt). With
    `session_context` (a task run's code map), a SessionStart hook adds it
    to the conversation. With `work` (a plan step's, see plan_work), a
    PreToolUse hook refuses an edit outside the paths the step may change.
    With `gates` (the agent profile's, see approval_gate), one refuses each
    gated tool until the person picked the option that opens it.
    With `log_queries` (a research run), hooks after each search and fetch,
    failed ones too, write it to the run's query log (query_log.py).
    """
    command = shlex.join([sys.executable, *module_args("workflow.deploy.steer_hook", str(mcp_path))])
    hook = [{"hooks": [{"type": "command", "command": command, "timeout": 30}]}]
    # Longer: asking NotesGraph can take 30 seconds by itself, and a hook that
    # runs out of time lets a run with a failing check end.
    stop = [{"hooks": [{"type": "command", "command": command, "timeout": 60}]}]
    guard = shlex.join([sys.executable, *module_args("workflow.deploy.fetch_guard")])
    push = shlex.join([sys.executable, *module_args("workflow.deploy.push_guard", str(mcp_path))])
    hooks = {"PostToolUse": hook, "PostToolUseFailure": hook, "Stop": stop,
             "PreToolUse": [{"matcher": "WebFetch",
                             "hooks": [{"type": "command", "command": guard, "timeout": 10}]},
                            # Waits for the person's answer. One that fails or runs
                            # out of time refuses the command, not the other way round.
                            {"matcher": "Bash",
                             "hooks": [{"type": "command", "command": push,
                                        "timeout": PUSH_TIMEOUT_SECONDS, "onFailure": "block"}]}]}
    job_dir = mcp_path.parent
    if work is not None:
        from workflow.deploy.plan_work import hook_settings
        work_file = job_dir / "work.json"
        work_file.write_text(json.dumps(work))
        hooks["PreToolUse"] += hook_settings(work_file)
    if log_queries:
        record = shlex.join([sys.executable, *module_args("workflow.deploy.query_log", str(job_dir))])
        logged = [{"matcher": query_log.MATCHER,
                   "hooks": [{"type": "command", "command": record, "timeout": 30}]}]
        hooks["PostToolUse"] = hook + logged
        hooks["PostToolUseFailure"] = hook + logged
    hooks["PreToolUse"] += approval_gate.hook_settings(mcp_path, gates or [])
    hooks["SubagentStart"] = _context_hook(job_dir, "SubagentStart", subagent_prompt(rules, repo_note))
    if session_context.strip():
        hooks["SessionStart"] = _context_hook(job_dir, "SessionStart", session_context)
    return json.dumps({"hooks": hooks, "permissions": {"deny": secret_denies(job_dir)}})


WF_TOOLS = "wf-tools"
# Read-only, so allowed without asking; the rest still go through approve.
WF_TOOLS_ALLOWED = [f"mcp__{WF_TOOLS}__{name}" for name in
                    ("search_task_facts", "search_past_conversations",
                     # Pull requests and CI, read through `gh` (workflow/pr.py).
                     "pr_status", "pr_list", "pr_checks", "ci_runs", "ci_run",
                     "pr_review_context", "ci_workflows",
                     # NotesGraph runs and what starts them (workflow/agent_runs.py).
                     "agent_runs", "agent_templates")]


def wf_tools_mcp() -> Optional[dict]:
    """{"wf-tools": server} for a task run's MCP config, or None when the
    server cannot load on this runner (the prompt then leaves it out)."""
    from workflow.ai_context import wf_tools_server
    server = wf_tools_server()
    return {WF_TOOLS: server} if server else None


ROUTE_EFFORTS = ("low", "medium", "high", "xhigh", "max")


def model_route(job: Job) -> Optional[dict]:
    """The model and effort the server picked for this run (its
    profile.routing), or None when it sent none (an older server) or one
    this runner can't use; Claude Code's own defaults then stand."""
    route = (job.profile or {}).get("routing")
    if not isinstance(route, dict):
        return None
    model, effort = route.get("model"), route.get("effort")
    if not isinstance(model, str) or not model.strip() or effort not in ROUTE_EFFORTS:
        return None
    fallback = route.get("fallbackModel")
    reasons = route.get("reasons")
    return {
        "model": model.strip(), "effort": effort,
        "fallbackModel": fallback.strip() if isinstance(fallback, str) and fallback.strip() else None,
        "reasons": [str(r) for r in reasons] if isinstance(reasons, list) else [],
    }


def route_line(route: dict) -> str:
    """The transcript line that says which model the run is on, and why."""
    reasons = f" ({'; '.join(route['reasons'])})" if route["reasons"] else ""
    return f"  Model: {route['model']}, effort {route['effort']}{reasons}."


def write_run_token(job_dir: Path, token: str) -> Path:
    """Put the Authorization header the agent sends NotesGraph in its file.

    Swapped in whole: Claude Code may be reading it (see notesgraph_mcp)."""
    from workflow.deploy.profile_automation import write_private
    path = job_dir / RUN_TOKEN_FILE
    new = path.with_suffix(".new")
    write_private(new, {"Authorization": f"Bearer {token}"})
    os.replace(new, path)
    return path


def renew_run_token(job: Job, client: "JobClient") -> None:
    """Hand a run going on here the token its new claim came with: that claim
    revoked the one it had. A run that started without one is left as it is."""
    job_dir = JOB_ROOT / job.id
    if (job_dir / RUN_TOKEN_FILE).exists():
        write_run_token(job_dir, job.run_token or client.token)


def notesgraph_mcp(job: Job, job_dir: Path, client: "JobClient") -> dict:
    """NotesGraph's own MCP endpoint, for the agent: with the run's own token,
    which may act on this run only, or as the runner's user when the claim
    brought none. The run header makes each edit's "Edited via MCP" stamp link
    this run.

    The run's token is read from its file by a headersHelper, not given as a
    header: a token can be replaced while the run goes on (renew_run_token).
    On a 401 Claude Code runs the helper again and retries the call, where a
    fixed header leaves every later call refused. It tries once: a call made
    after the old token is revoked and before the new one is in the file
    disconnects NotesGraph for the rest of the run (both seen on 2.1.358)."""
    from workflow import run_origin
    server = {"type": "http",
              "url": f"{client.url}/api/workspaces/{client.workspace}/mcp",
              "headers": {run_origin.RUN_HEADER: job.id}}
    if job.run_token:
        path = write_run_token(job_dir, job.run_token)
        server["headersHelper"] = f"cat {shlex.quote(str(path))}"
    else:
        server["headers"]["Authorization"] = f"Bearer {client.token}"
    return server


def claude_code_argv(job: Job, prompt: str, job_dir: Path,
                     client: "JobClient", plugin_dir: Optional[Path] = None,
                     extra_mcp: Optional[dict] = None,
                     extra_allowed: Optional[list] = None,
                     extra_prompt: str = "", rules: str = "",
                     session_context: str = "", resume: Optional[str] = None,
                     tools_spec: Optional[Path] = None,
                     workdir: Optional[Path] = None) -> tuple:
    """Claude Code with NotesGraph's tools and a way to ask the user.

    Returns (argv, env). The MCP config carries the runner's NotesGraph token
    (for the `run` server and the hooks, the runner's side of the run), so it
    is written owner-only and removed when the run ends (see run_job). The
    agent's own calls to NotesGraph use the run's token (see notesgraph_mcp).
    `plugin_dir` carries the task's wf skills, as `wf ai` passes them.
    `extra_mcp`, `extra_allowed` and `extra_prompt` add MCP servers,
    pre-approved tools and system prompt for a variant (see research_argv).
    `rules` is the user's "Agent rules" note (see load_agent_rules); it goes
    on the end of the system prompt, the server's or the built-in one alike,
    and to each subagent through a hook. `session_context` is added at
    session start (see run_settings). `resume` is the session id of an
    interrupted attempt to carry on (see checkpoint.resumable); `prompt` is
    then what to tell it, not the task again. `tools_spec` is the file the
    profile's automation tools were written to (see prepare_automation);
    with it the agent gets them as mcp__automation__<name>. `workdir` is the
    checkout the run works in: its settings file is left out, its CLAUDE.md,
    skills, commands and subagents come along (see repo_config).
    """
    mcp_path = job_dir / "mcp.json"
    # What a server of ours needs to ask the person who started the run. A
    # question waits as long as they take: Claude Code caps a timeout at
    # this, and its idle timeout is kept off by the progress the server sends
    # while a question waits.
    ask_env = {"NG_URL": client.url, "NG_WORKSPACE": client.workspace,
               "NG_JOB": job.id, "NG_TOKEN": client.token or "",
               "NG_JOB_DIR": str(job_dir)}
    # A tool that costs money asks from inside its own server (see paid.py).
    asks = any(is_paid(t) for t in ((job.profile or {}).get("automation") or {}).get("tools") or []
               if isinstance(t, dict))
    automation_mcp = {
        "automation": {
            "type": "stdio",
            "command": sys.executable,
            "args": module_args("workflow.deploy.automation_mcp"),
            "env": {"NG_AUTOMATION_TOOLS": str(tools_spec), **(ask_env if asks else {})},
            **({"timeout": NO_TIMEOUT_MS} if asks else {}),
        },
    } if tools_spec else {}
    # As the cloud runner decides it: a run that has OmniSeek is research.
    log_queries = "omniseek" in (extra_mcp or {})
    from workflow import run_origin

    # Raises on a gate it can't read: before a token is on disk, as only a
    # run that started removes it.
    gates = approval_gate.gates_of(job.profile)
    mcp_config = {"mcpServers": {
        "notesgraph": notesgraph_mcp(job, job_dir, client),
        "run": {
            "type": "stdio",
            "command": sys.executable,
            "args": module_args("workflow.deploy.agent_mcp"),
            "env": {**ask_env,
                    **({"NG_QUERY_LOG": "moved" if job.moved_from else "1"} if log_queries else {})},
            "timeout": NO_TIMEOUT_MS,
        },
        **automation_mcp,
        **(extra_mcp or {}),
    }}
    fd = os.open(mcp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(mcp_config, f)

    # The server's profile for the job's model is the whole agent: its prompt
    # already has the research part, its tools the research ones.
    profile = job.profile or {}
    if not resume:
        approval_gate.forget_answers(job_dir)
    system_prompt = profile.get("systemPrompt") or (
        CLAUDE_CODE_SYSTEM_PROMPT + (f"\n{extra_prompt}" if extra_prompt else ""))
    repo_text = repo_instructions(workdir) if workdir else ""
    if repo_text:
        system_prompt = f"{system_prompt.rstrip()}\n\n{repo_text}"
    system_prompt = with_agent_rules(system_prompt, rules)
    allowed = list(profile.get("allowedTools") or [*CLAUDE_CODE_ALLOWED_TOOLS, *(extra_allowed or [])])
    # wf-tools' read-only searches, whatever the profile allows: the task
    # prompt tells the agent to start with them.
    if WF_TOOLS in (extra_mcp or {}):
        allowed += [tool for tool in WF_TOOLS_ALLOWED if tool not in allowed]
    allowed += [tool for tool in read_allowed(job_dir) if tool not in allowed]
    scratch_dir(job_dir).mkdir(parents=True, exist_ok=True)
    session_context = "\n\n".join(part for part in (session_context, scratch_note(job_dir)) if part)
    # The automation's tools are the profile owner's own commands: allowed
    # without asking, like NotesGraph's (the cloud runner does the same). A
    # paid one asks from inside.
    if tools_spec and "mcp__automation" not in allowed:
        allowed.append("mcp__automation")
    tool_timeout = int(profile.get("toolTimeoutMs") or ASK_TIMEOUT_MS)
    skills_dir = profile_skills_plugin(job, job_dir)
    repo_dir = repo_plugin(workdir, job_dir) if workdir else None
    route = model_route(job)
    argv = [
        "claude", "--print", "--verbose", "--output-format", "stream-json",
        *(["--model", route["model"], "--effort", route["effort"]] if route else []),
        *(["--fallback-model", route["fallbackModel"]]
          if route and route["fallbackModel"] else []),
        "--mcp-config", str(mcp_path), "--strict-mcp-config",
        "--append-system-prompt", system_prompt,
        # `=` form: --allowedTools is variadic and would otherwise swallow
        # the prompt that follows it.
        f"--allowedTools={','.join(allowed)}",
        "--permission-prompt-tool", "mcp__run__approve",
        # Not the repo's own settings file (see repo_config).
        "--setting-sources", "user",
        "--settings", run_settings(mcp_path, rules, session_context, job.work,
                                   subagent_repo_note(workdir) if workdir else "", gates, log_queries),
        *(["--plugin-dir", str(plugin_dir)] if plugin_dir else []),
        *(["--plugin-dir", str(skills_dir)] if skills_dir else []),
        *(["--plugin-dir", str(repo_dir)] if repo_dir else []),
        *(["--max-budget-usd", f"{job.max_cost_usd:g}"] if job.max_cost_usd else []),
        # No --max-turns: Claude Code counts every tool call as a turn, so an
        # agent's step limit (sized for the in-tab loop) ended real work a
        # couple of dozen calls in. The run's time limit bounds it instead.
        *(["--resume", resume] if resume else []),
        prompt,
    ]
    # Which run this is, for what the agent files (`wf task create` links it).
    return argv, {"MCP_TOOL_TIMEOUT": str(tool_timeout),
                  **run_origin.env_for(job.id, job.title, client.url, client.workspace)}


def is_profiled_claude_job(job: Job) -> bool:
    """A job the server has a Claude Code profile for (a system prompt and
    tools) under a model this runner has no handling of its own for -- a
    video editor, say. It runs as a claude-code job in the job directory,
    with whatever automation the profile brings; the profile is the whole
    agent, so nothing here has to know the model."""
    profile = job.profile or {}
    return (job.model not in (*CLAUDE_MODELS, COMMAND_MODEL, None, "")
            and bool(profile.get("systemPrompt")))


def _runner_repo(cwd: Path) -> tuple:
    """(origin URL, base branch) of the repo the runner was started in, for
    a profile's {repo} and {base_branch}; ("", "main") outside one."""
    origin = _git("-C", str(cwd), "config", "--get", "remote.origin.url")
    repo = origin.stdout.strip() if origin.returncode == 0 else ""
    head = _git("-C", str(cwd), "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    base = head.stdout.strip().split("/", 1)[-1] if head.returncode == 0 else "main"
    return repo, base or "main"


def prepare_automation(job: Job, job_dir: Path, cwd: Path,
                       agent_cwd: Optional[Path] = None) -> tuple:
    """The profile's automation, made ready for this job.

    Returns (spec for cmd.json or None, tools file or None, agent cwd). The
    spec carries the setup and teardown steps rendered, for job_exec to run
    around the agent; the tools file is what automation_mcp serves.

    A profile that works in a repo (`workdir: 'repo'`, claude-code and
    workflow jobs) gets no setup or teardown here: wf prepares the worktree
    itself, which is what the server's steps would do (agent-profiles.ts
    says a Mac runner may skip them). Its tools still come along and work
    in that worktree. A profile that works in the job directory
    (`workdir: 'job'`) gets all three, and the agent starts where the
    profile says (`automation.cwd`, default the job directory).
    """
    from workflow.deploy import profile_automation as pa

    profile = job.profile or {}
    automation = profile.get("automation") or {}
    tools = [t for t in (automation.get("tools") or []) if isinstance(t, dict) and t.get("name")]
    in_repo = profile.get("workdir") == "repo"
    setup = [] if in_repo else list(automation.get("setup") or [])
    teardown = [] if in_repo else list(automation.get("teardown") or [])
    if not (tools or setup or teardown):
        return None, None, agent_cwd
    pa.CACHE_DIR.mkdir(parents=True, exist_ok=True)
    repo, base_branch = _runner_repo(cwd)
    prompt_file = job_dir / "prompt.md"
    prompt_file.write_text(_prompt(job))
    if (job.title or "").strip():
        (job_dir / "title.txt").write_text(job.title.strip())
    values = pa.placeholders(job.id, job_dir, pa.CACHE_DIR, repo, base_branch, prompt_file)
    if agent_cwd is None:
        agent_cwd = Path(pa.render(str(automation.get("cwd") or "{job_dir}"), values))
    env = pa.shell_env(job.id, job_dir, str(agent_cwd))
    tools_file = pa.write_tools_spec(job_dir, tools, values, str(agent_cwd), env) if tools else None
    spec = {"setup": setup, "teardown": teardown, "values": values, "env": env}
    return spec, tools_file, agent_cwd


def _resume_workdir(job_dir: Path, workdir: Path, interrupted, automation) -> Path:
    """Where an interrupted attempt's agent worked: the directory its setup
    handed over (automation.json), if it did, rather than the profile's
    default. Resuming is decided against it, and a resumed run skips setup
    (see job_exec), so the session carries on in what it left."""
    if not (interrupted and automation and automation.get("setup")):
        return workdir
    from workflow.deploy.profile_automation import handed_over
    moved = handed_over(job_dir).get("cwd")
    return Path(moved) if moved else workdir


def follow_up(job: Job) -> Optional[tuple]:
    """(the earlier run's job directory, the session it ended with) for a job
    that follows one up; None for any other job.

    The follow-up runs where that run did, with its session resumed, so it
    has the run's tools and permissions and its work to build on. That is
    only here on the device the run ran on; elsewhere the job fails saying so.
    """
    if not job.continues:
        return None
    if Path(job.continues).name != job.continues or job.continues in (".", ".."):
        raise RuntimeError(f"not a run id: {job.continues!r}")
    source = JOB_ROOT / job.continues
    if not source.is_dir():
        raise RuntimeError(
            "the run this follows up didn't run on this device, or its files are "
            "gone: follow it up on the device it ran on")
    return source, checkpoint.ended_session(source)


def _follow_up_prompt(job: Job, resume: Optional[str]) -> str:
    """The follow-up's request (the item it is about, else its instructions),
    as the run whose session it carries on is told it."""
    return checkpoint.follow_up_prompt(job.context.strip() or job.instructions,
                                       resumed=bool(resume))


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True)


def job_workdir(job_dir: Path, cwd: Path) -> Path:
    """Where a claude-code job runs.

    Inside a git repo, that is a worktree of it under the job directory, at
    the runner's HEAD: the agent can branch and commit there without moving
    the checkout someone is working in. Branches it makes are ordinary
    branches of the repo. Outside a repo, the job directory itself.
    """
    top = _git("-C", str(cwd), "rev-parse", "--show-toplevel")
    if top.returncode != 0:
        return job_dir
    root = Path(top.stdout.strip())
    tree = job_dir / "repo"
    # A re-claimed job carries on in the worktree its first attempt left.
    if not tree.exists():
        # Made again for a follow-up: on the branch the run left it on, when
        # that branch is free (no other worktree has it checked out).
        added = None
        left = _left_branch(job_dir)
        if left:
            added = _git("-C", str(root), "worktree", "add", str(tree), left)
        if added is None or added.returncode != 0:
            added = _git("-C", str(root), "worktree", "add", "--detach", str(tree), "HEAD")
        if added.returncode != 0:
            raise RuntimeError(f"could not make a worktree: {added.stderr.strip()[:300]}")
    return tree / cwd.resolve().relative_to(root.resolve())


# The branch a job's worktree was on when it was removed (see job_workdir).
LEFT_BRANCH = "worktree.json"


def _left_branch(job_dir: Path) -> Optional[str]:
    try:
        return json.loads((job_dir / LEFT_BRANCH).read_text()).get("branch") or None
    except (OSError, ValueError, AttributeError):
        return None


# A file in the folder of the job whose worktree it is, for each run that works
# there or will again: the job itself and its follow-ups, until they end. A
# suspended or interrupted run's stays, with no process there to show it.
IN_USE = "in-use-by-"


def _use_worktree(tree_dir: Path, job_dir: Path) -> None:
    (tree_dir / f"{IN_USE}{job_dir.name}").touch()


def _leave_worktree(tree_dir: Path, job_dir: Path) -> None:
    (tree_dir / f"{IN_USE}{job_dir.name}").unlink(missing_ok=True)


def _drop_worktree_if_empty(job_dir: Path, by: Optional[Path] = None) -> None:
    """Remove a job's worktree unless removing it would lose work.

    `by` is the run that is over with it (default: the job itself). The
    worktree stays while another run uses it, when it has uncommitted changes,
    or commits on a detached HEAD that no branch holds; commits on a branch
    outlive the worktree. Called with _SETUP_LOCK held, so no run is starting
    in it meanwhile.
    """
    _leave_worktree(job_dir, by or job_dir)
    tree = job_dir / "repo"
    if not tree.exists() or any(job_dir.glob(f"{IN_USE}*")):
        return
    status = _git("-C", str(tree), "status", "--porcelain")
    if status.returncode != 0 or status.stdout.strip():
        return
    branch = _git("-C", str(tree), "symbolic-ref", "-q", "--short", "HEAD")
    on_branch = branch.returncode == 0
    if not on_branch:
        held = _git("-C", str(tree), "branch", "-a", "--contains", "HEAD")
        if not held.stdout.strip():
            # Commits made on the detached HEAD: nothing else points at them.
            return
    if _git("-C", str(tree), "worktree", "remove", str(tree)).returncode == 0 and on_branch:
        # So a follow-up gets the worktree back on the same branch.
        (job_dir / LEFT_BRANCH).write_text(json.dumps({"branch": branch.stdout.strip()}))


def _drop_task_worktree(workdir: Path) -> None:
    """Remove a workflow job's task worktree once its PR is up.

    Only after the session has ended (the agent runs `wf done` from inside
    it), and only when nothing would be lost: see worktree_prune. The branch
    stays, so a later run on the task gets the worktree back.
    """
    from workflow.worktree_prune import prune_task_worktree

    try:
        prune_task_worktree(str(workdir))
    except Exception:
        pass


def _task_title(job: Job) -> str:
    """A ticket title for a job: the note item it is about, as the server
    names it, else the first line of its instructions.

    Not the instructions first: they are the agent's standing ones, the same
    for every run, and a ticket titled with them read as the task itself.
    """
    for line in (job.title or job.instructions or "").splitlines():
        if line.strip():
            line = " ".join(line.split())
            return line if len(line) <= 72 else line[:71] + "…"
    return job.agent_name or f"Agent job {job.id[:8]}"


def job_home(job: Job, strict: bool = False) -> Optional[tuple]:
    """The (wf project, repo) the job's item belongs in (`session.task_home`):
    the repo its `#repo:<name>` field names, else the one matching its
    NotesGraph project; None when neither matches.

    Without it a job ran in whichever repo the runner was started in, so a
    NotesGraph task filed under "notes graph" was worked on in wf's repo.
    `strict` (a job that works in a repo) raises session.RepoNotHere when
    the item names a repo this machine doesn't have, so the job fails
    saying which repo instead of running, and stopping, in the wrong one.
    """
    from workflow.session import RepoNotHere, task_home

    try:
        return task_home(job.context, job.instructions)
    except RepoNotHere:
        if strict:
            raise
        return None
    except Exception:
        return None


_LEADING_KEY_RE = re.compile(r"\s*([A-Z][A-Z0-9]*-\d+)\b")


def _filed_task(backend, title: Optional[str]):
    """The task a job's item already names, else None.

    `wf task create --journal` (and the file-task-elsewhere flow) writes the
    to-do with its key in front, "PERSONAL-512 verify ...". A run started on
    that line is the task's run; creating another gave every refiled task a
    twin, and the PR carried the twin's key (PERSONAL-520). Only a key the
    job's backend has, answered as that same key, counts.
    """
    match = _LEADING_KEY_RE.match(title or "")
    if not match:
        return None
    key = match.group(1)
    try:
        issue = backend.get(key)
    except Exception:
        return None
    if issue is None or str(getattr(issue, "key", "")).upper() != key:
        return None
    return issue


def start_job_task(job: Job, job_dir: Path, cwd: Path) -> tuple:
    """Start a workflow job the way `wf start` starts a task.

    Returns (issue, workdir, repo_path). The job becomes a task in the
    configured backend, moved to In Progress; it is created once and its
    key kept in the job directory, so a re-claimed job keeps its ticket.
    An item that starts with a key the backend has is that task already,
    and the job takes it instead (`_filed_task`). In a configured repo the task's branch goes in a worktree beside the
    repo (`session.start_in_worktree`) -- never the checkout the runner
    was started in. Outside one, the job runs in its job directory.

    The repo, and the wf project whose backend files the ticket, are the
    ones matching the job's NotesGraph project (`job_home`) when one does;
    otherwise the repo `cwd` resolves to, in the current project.

    Unlike `wf start` it leaves this machine's current task alone: a job
    in the background must not change what the terminal is working on.
    """
    from contextlib import chdir

    from workflow.backends import get_backend
    from workflow.config import is_git_enabled, load_effective_config
    from workflow.session import (TaskBlocked, base_branch_for, configured_repos,
                                  is_blocked, resolve_repo, start_in_worktree)

    # A BLOCKED item or ticket waits for a person; refused before it moves.
    if is_blocked(item=job.title):
        raise TaskBlocked(_task_title(job))
    project, home_repo = job_home(job, strict=True) or (None, None)
    backend = get_backend(load_effective_config(project))
    task_file = job_dir / "task.json"
    issue = None
    if task_file.exists():
        try:
            issue = backend.get(json.loads(task_file.read_text())["key"])
        except Exception:
            issue = None
    if issue is None:
        issue = _filed_task(backend, job.title)
        if issue is not None:
            task_file.write_text(json.dumps({"key": issue.key}))
    if issue is not None and is_blocked(issue):
        raise TaskBlocked(issue.key)
    if issue is None:
        issue = backend.create_issue(_task_title(job), _prompt(job), "Task")
        if issue is None:
            raise RuntimeError("the task backend could not create a task for this job")
        task_file.write_text(json.dumps({"key": issue.key}))
    backend.move_to_in_progress(issue, custom_fields={})

    repo_path = None
    if is_git_enabled():
        repos = configured_repos(project)
        if home_repo:
            repo_path = home_repo
        else:
            with chdir(cwd):
                repo_path, _ = resolve_repo(repos)
        if repo_path:
            workdir = Path(start_in_worktree(issue, repo_path, base_branch_for(repo_path, repos)))
            return issue, workdir, str(workdir)
    return issue, job_dir, repo_path


def _job_context(issue, job: Job, workdir: Path, wf_tools: bool = False) -> str:
    """The prompt `wf ai` would build for the task, or the job's own.
    `wf_tools` says the agent has the wf-tools server (see wf_tools_mcp)."""
    try:
        from workflow.ai_context import build_context
        return build_context(issue, repo_path=str(workdir), wf_tools=wf_tools)
    except Exception:
        return _prompt(job)


def _save_session(issue, job_dir: Path, workdir: Path) -> None:
    """File the run's transcript in the task's memory, as `wf ai` does."""
    from contextlib import chdir

    from workflow.memory import save_meta, save_session

    log = job_dir / "log.txt"
    if not log.exists():
        return
    try:
        save_session(issue, log.read_text(encoding="utf-8", errors="replace"))
        # save_meta reads the branch from the current directory.
        with chdir(workdir):
            save_meta(issue, CLAUDE_CODE_MODEL)
    except Exception:
        pass


class _JobFolder:
    """A job's folder, as one attempt at the job sees it.

    Two runners on one machine (two `wf agent serve` for the same device) use
    the same folder and tmux session name for a job. When a lease lapses
    while its run is alive, the second runner claims the job and takes the
    folder over with `take`, which ends the first one's process; from then on
    `taken_over` is true for the first, and it leaves the folder alone.
    """

    def __init__(self, path: Path):
        self.path = path
        # None until this attempt took the folder.
        self.token: Optional[str] = None

    @contextlib.contextmanager
    def locked(self):
        """Keep other runners out of the folder. Never entered while holding
        _SETUP_LOCK, which is taken inside it."""
        self.path.mkdir(parents=True, exist_ok=True)
        fd = os.open(self.path / "runner.lock", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def take(self) -> None:
        """Make the folder this attempt's, and end the process an earlier
        attempt left in it. Called with the folder locked."""
        pid = _read_runner(self.path).get("pid")
        self.token = uuid.uuid4().hex
        _write_runner(self.path, {"token": self.token})
        if isinstance(pid, int):
            _end_process(pid, self.path)

    def taken_over(self) -> bool:
        token = _read_runner(self.path).get("token")
        return self.token is not None and token is not None and token != self.token


def _read_runner(job_dir: Path) -> dict:
    """Which attempt has the folder ("token") and its process ("pid")."""
    try:
        runner = json.loads((job_dir / "runner.json").read_text())
    except (OSError, ValueError):
        return {}
    return runner if isinstance(runner, dict) else {}


def _write_runner(job_dir: Path, runner: dict) -> None:
    tmp = job_dir / "runner.json.tmp"
    tmp.write_text(json.dumps(runner))
    os.replace(tmp, job_dir / "runner.json")


def _runs_job(pid: int, job_dir: Path) -> bool:
    """Whether `pid` is (still) the job_exec of this folder, and not a
    process that got its number since."""
    try:
        if Path("/proc/self").exists():
            command = Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="replace")
        else:
            command = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(pid)],
                                     capture_output=True, text=True).stdout
    except OSError:
        return False
    return "workflow.deploy.job_exec" in command and job_dir.name in command


def _end_process(pid: int, job_dir: Path) -> None:
    """End an earlier attempt's job_exec and wait until it is gone: until then
    it writes to the folder, and its agent and teardown work where the next
    attempt will."""
    deadline = time.monotonic() + STOP_WAIT_SECONDS
    sig = signal.SIGTERM
    while _runs_job(pid, job_dir):
        # With exit_code written it only keeps its tmux session open.
        if (job_dir / "exit_code").exists() or time.monotonic() > deadline:
            sig = signal.SIGKILL
        if sig is not None:
            try:
                os.kill(pid, sig)
            except OSError:
                return
            sig = None
        time.sleep(0.1)


def _launch(job_dir: Path, session: Optional[str]) -> Optional[subprocess.Popen]:
    """Start job_exec, inside a detached tmux session when there is one.

    Returns the process when it runs without tmux; with tmux the session owns
    it and the runner only watches files. The process is noted in the folder,
    for a runner that takes the job over.
    """
    argv = [sys.executable, "-m", "workflow.deploy.job_exec", str(job_dir)]
    with _SETUP_LOCK:
        # Not while another job's setup has chdir'd somewhere else.
        cwd = os.getcwd()
    if session:
        # A runner that died can leave the previous attempt's session behind
        # when the job is re-claimed; replace it rather than failing.
        subprocess.run(["tmux", "kill-session", "-t", session],
                       capture_output=True)
        # exec: the pane's process is job_exec itself, not a shell around it.
        pane = subprocess.run(
            ["tmux", "new-session", "-d", "-P", "-F", "#{pane_pid}",
             "-s", session, "-x", "200", "-y", "50",
             "-c", cwd, "exec " + shlex.join(argv)],
            check=True, capture_output=True, text=True,
        ).stdout.strip()
        if pane.isdigit():
            _write_runner(job_dir, {**_read_runner(job_dir), "pid": int(pane)})
        return None
    proc = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)
    _write_runner(job_dir, {**_read_runner(job_dir), "pid": proc.pid})
    return proc


# How long a stopped run gets to take down its agent and run its teardown.
STOP_WAIT_SECONDS = 60


def _stop(session: Optional[str], proc: Optional[subprocess.Popen],
          folder: _JobFolder) -> None:
    """Stop the run, and wait for it to wind down (its agent ended, its
    teardown run): it says so with a `stopped` file. Until then a job claimed
    again could start in the same directory as a teardown still running.

    Once another runner has taken the folder over, the session and the files
    are that runner's, and it has ended this run's process itself."""
    job_dir = folder.path
    with folder.locked():
        if folder.taken_over():
            return
        if session:
            subprocess.run(["tmux", "kill-session", "-t", session], capture_output=True)
        elif proc and proc.poll() is None:
            proc.terminate()
    deadline = time.monotonic() + STOP_WAIT_SECONDS
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            return
        if any((job_dir / name).exists() for name in
               ("stopped", "exit_code", suspend.SUSPENDED_FILE)):
            return
        if folder.taken_over():
            return
        time.sleep(0.2)


class JobCancelled(Exception):
    """The job was stopped from NotesGraph while it ran: `reason` is
    "cancelled", or "move"/"moved"/"lost" for a run going on elsewhere (see
    _Reporter)."""

    def __init__(self, reason: str = "cancelled"):
        super().__init__(reason)
        self.reason = reason

    @property
    def keeps_work(self) -> bool:
        """Its worktree and checkpoint stay: they may hold more than the run
        that goes on elsewhere started from."""
        return self.reason in ("move", "moved", "lost")


class RunSuspended(Exception):
    """The run is closed until `question_id` is answered; the job is to be
    given back (see _give_back), with the transcript not sent yet."""

    def __init__(self, question_id: str):
        super().__init__(f"waiting for the answer to {question_id}")
        self.question_id = question_id
        self.pending = ""


def _says_gone(error: NotesGraphError, what: str) -> bool:
    """Whether NotesGraph itself says it has no such job or question. Another
    404 (the API switched off, a proxy's page) says nothing about it."""
    return getattr(error, "status", None) == 404 and f"No {what} '" in str(error)


def _answer_to(client: Optional["JobClient"], job: Job, saved: dict) -> Optional[dict]:
    """The answer a suspended run waited for; None when its question is gone.
    Raises RunSuspended when there is none yet, or NotesGraph can't say."""
    question_id = saved["question"]["id"]
    if client is None:
        raise RunSuspended(question_id)
    try:
        answer = client.question(job.id, question_id)
    except NotesGraphError as e:
        if _says_gone(e, "question"):
            return None
        raise RunSuspended(question_id) from e
    if not answer.get("answeredAt"):
        raise RunSuspended(question_id)
    return answer


def _let_through(job_dir: Path, saved: dict, answer: Optional[dict], again: bool = False) -> None:
    """Approved while the run was suspended: the agent makes the call again,
    and is not asked about it a second time. An answer to ask_user counts for
    the profile's gates, as it does when ask_user gets it itself. `again`: the
    run was cut off since, and what it was let through is there, or used up."""
    question = saved["question"]
    if answer is None:
        return
    if question.get("kind") == "question" and not question.get("approvals"):
        approval_gate.record_answer(job_dir, answer.get("answer"), question.get("to"))
    if again or not suspend.approved(question, answer):
        return
    if question.get("approvals"):
        from workflow.deploy.push_guard import approve
        approve(job_dir, question["approvals"])
    elif question.get("tool"):
        suspend.write_owner_only(job_dir / suspend.GRANTED_FILE, question["tool"])


def _end_suspended(job_dir: Path) -> None:
    """A suspended run that won't go on: the teardown its suspension put off,
    and its saved state gone. Never raises."""
    from workflow.deploy import profile_automation as pa

    try:
        spec = json.loads((job_dir / "cmd.json").read_text())
    except (OSError, ValueError):
        spec = {}
    automation = spec.get("automation") or {}
    if automation.get("teardown"):
        cwd = pa.handed_over(job_dir).get("cwd") or spec.get("cwd")
        # The tokens were scrubbed from the saved environment.
        env = {**(automation.get("env") or {}), **pa.shell_env(job_dir.name, job_dir, cwd)}
        try:
            with open(job_dir / "log.txt", "a", encoding="utf-8") as log:
                pa.run_steps("teardown", automation["teardown"], automation.get("values") or {},
                             cwd if cwd and os.path.isdir(cwd) else str(job_dir), env,
                             lambda text: log.write(text + "\n"))
        except Exception:
            pass
    (job_dir / suspend.GRANTED_FILE).unlink(missing_ok=True)
    suspend.forget(job_dir)


def discard_suspended(job_dir: Path, status: str) -> bool:
    """Clean up after a suspended run that ended without going on: stopped,
    or moved to another device ("moved": its worktree and checkpoint stay, as
    for any moved run). A failed one keeps its checkpoint too, to be
    continued from. False when it is suspended no more: another runner on
    this machine went on with it, or cleaned it up."""
    with _JobFolder(job_dir).locked():
        if suspend.read_suspended(job_dir) is None:
            return False
        _clean_up_suspended(job_dir, status)
        return True


def _clean_up_suspended(job_dir: Path, status: str) -> None:
    """discard_suspended's work, with the folder locked."""
    try:
        spec = json.loads((job_dir / "cmd.json").read_text())
    except (OSError, ValueError):
        spec = {}
    _end_suspended(job_dir)
    followed = spec.get("followsUp")
    tree_dir = JOB_ROOT / followed if followed else job_dir
    if status == "moved":
        _leave_worktree(tree_dir, job_dir)
        return
    with _SETUP_LOCK:
        if spec.get("provider") == CLAUDE_CODE_MODEL:
            _drop_worktree_if_empty(tree_dir, job_dir)
        elif spec.get("provider") == WORKFLOW_MODEL and spec.get("cwd") not in (None, str(job_dir)):
            _drop_task_worktree(Path(spec["cwd"]))
    if status != "error":
        checkpoint.discard(job_dir)


def sweep_suspended(client: "JobClient", busy: Callable[[str], bool]) -> int:
    """Clean up suspended runs that were stopped, or moved, while they waited:
    nobody claims those again. Returns how many. Runs `busy` here, and those
    of another server or workspace, are left alone."""
    swept = 0
    for path in JOB_ROOT.glob(f"*/{suspend.SUSPENDED_FILE}"):
        job_dir = path.parent
        saved = suspend.read_suspended(job_dir)
        if saved is None or (saved.get("url"), saved.get("workspace")) != (client.url, client.workspace):
            continue
        try:
            status = client.get_job(job_dir.name).get("status")
        except NotesGraphError as e:
            if not _says_gone(e, "job"):
                continue
            status = "gone"
        if status in ("done", "error", "cancelled", "moved", "gone") and not busy(job_dir.name):
            swept += bool(discard_suspended(job_dir, status))
    return swept


def run_job(job: Job, config: Optional[dict] = None, timeout: Optional[int] = None,
            on_tick: Optional[Callable[[str], bool]] = None,
            use_tmux: Optional[bool] = None,
            tick_seconds: float = TICK_SECONDS,
            client: Optional["JobClient"] = None,
            cwd: Optional[Path] = None,
            folder: Optional[_JobFolder] = None) -> dict:
    """Execute one job through the configured AI provider.

    Runs non-interactively, in a tmux session named by `tmux_session_name`
    when tmux is installed, so anyone on the machine can attach and watch.
    Every `tick_seconds` the transcript produced since the last tick is
    passed to `on_tick`; it returns True to stop the run, which then raises
    JobCancelled with the tick's `stop_reason`, if it has one. A run stopped
    to move keeps its worktree, for the checkpoint taken after it.

    A job whose model is "claude-code" runs Claude Code with NotesGraph's
    tools and can ask the user questions (`client` is then required, to
    reach NotesGraph). There is no time limit unless `timeout` (seconds)
    is given; time spent waiting for an answer does not count toward it. It runs in its own worktree of the repo at `cwd`
    (default: the runner's), never in that checkout (see `job_workdir`).

    A "workflow" job is the same Claude Code, started as a task the way
    `wf start` and `wf ai` start one -- ticket, branch, worktree, Claude
    account, skills, task memory -- in the repo `cwd` resolves to; see
    `start_job_task`.

    A claude-code or workflow job whose item is in a NotesGraph project runs
    in the configured repo (and wf project) matching it instead of `cwd`'s;
    see `job_home`.

    A "research" job is Claude Code with this device's OmniSeek attached,
    in the job directory; see `research_argv`. It fails up front if
    OmniSeek isn't installed or running.

    A Claude job claimed again after an attempt that never finished (the
    runner stopped, or lost contact long enough for the lease to lapse)
    resumes that attempt's session in the same working directory, rather
    than starting over; see checkpoint. If that attempt's process is still
    alive, under another runner on this machine, it is ended first; the other
    runner's run_job then raises JobCancelled("lost") and leaves the job's
    `folder` alone.

    A run whose question has waited past the job's limit is suspended: its
    process ends, its files stay, and RunSuspended is raised. Claimed again
    with the answer, it resumes there; see suspend. Cut off after that, it goes
    on with the same answer and what it had spent, told the answer again only
    when its session never got it.

    Returns {"result", "steps", "session"}. When the capture proxy is
    reachable -- directly or down a reverse tunnel -- the conversation is
    recorded and billed to the account that owns the tunnel, so nothing
    about the agent's identity has to live on this machine.
    """
    if config is None:
        from workflow.config import load_effective_config
        config = load_effective_config()
    if use_tmux is None:
        use_tmux = shutil.which("tmux") is not None

    folder = folder or _JobFolder(JOB_ROOT / job.id)
    job_dir = folder.path
    with folder.locked():
        folder.take()
        # Before its files are cleared: an earlier attempt that never finished.
        interrupted = checkpoint.interrupted_session(job_dir)
        saved = suspend.read_suspended(job_dir)
    # Raises, with the run's files left as they are, when it isn't answered
    # yet. Asked with the folder open: the server can take its time.
    answer = _answer_to(client, job, saved) if saved else None
    told: list = []
    with folder.locked():
        if folder.taken_over():
            raise JobCancelled("lost")
        # It went on after a suspension and was cut off: it has its answer.
        going = None if saved else suspend.read_resuming(job_dir)
        if going:
            saved, answer, told = going["saved"], going.get("answer"), list(going.get("told") or [])
        for stale in ("log.txt", "result.json", "exit_code", "stopped",
                      # Still there after a cut: the allowed call wasn't made yet.
                      *(() if going else (suspend.GRANTED_FILE,)),
                      *job_dir.glob("waiting-*")):
            (job_dir / stale).unlink(missing_ok=True)
    before = (saved.get("before") or {}) if saved else None
    # The run's cap is for all of it, so this go gets what is left.
    capped = job
    if before and job.max_cost_usd:
        capped = replace(job, max_cost_usd=max(
            job.max_cost_usd - (before.get("costUsd") or 0), MIN_COST_LEFT_USD))
    resume: Optional[str] = None

    env: dict = {}
    workdir: Optional[Path] = None
    issue = repo_path = None
    rules = ""
    # The profile's setup and teardown, run by job_exec around the agent,
    # and its tools, served to the agent (see prepare_automation).
    automation = tools_spec = None
    profiled = is_profiled_claude_job(job)
    followed = None
    # Where a claude-code job's worktree is: a follow-up's is the earlier run's.
    tree_dir = job_dir

    def first_turn(workdir: Optional[Path], default,
                   claude_env: Optional[dict] = None) -> tuple:
        """(session to resume, prompt): this job's own interrupted attempt
        first, then the run it follows up, else a fresh start on `default`
        (the prompt, or what makes it). A run that was suspended is told
        the answer it waited for, whichever it is, once."""
        def telling(prompt: str) -> str:
            told.append(prompt)
            return prompt

        own = checkpoint.resumable(interrupted, job_dir, workdir, claude_env)
        if own:
            if not saved or checkpoint.session_heard(interrupted, told, claude_env):
                return own, checkpoint.RESUME_PROMPT
            return own, telling(suspend.resume_prompt(saved, answer))
        prior = None
        if followed:
            prior = checkpoint.resumable(followed[1], followed[0], workdir, claude_env)
            prompt = _follow_up_prompt(job, prior)
        else:
            prompt = default() if callable(default) else default
        if saved:
            prompt = telling(f"{prompt}\n\n{suspend.start_over_note(saved, answer)}")
        return prior, prompt

    with folder.locked(), _SETUP_LOCK:
        if folder.taken_over():
            raise JobCancelled("lost")
        claude_job = job.model in CLAUDE_MODELS or profiled
        found_home = job_home(job, strict=job.model == CLAUDE_CODE_MODEL) if claude_job else None
        if claude_job:
            if client is None:
                raise RuntimeError(f"a {job.model} job needs a NotesGraph connection")
            provider = job.model
            # Only the parts of the rules for this run's project, tags and agent.
            rules = load_agent_rules(client, job_rules_scope(job, found_home))
            followed = follow_up(job)
        home = found_home if job.model in (CLAUDE_CODE_MODEL, WORKFLOW_MODEL) else None
        if job.model == CLAUDE_CODE_MODEL:
            if followed:
                tree_dir = followed[0]
            workdir = job_workdir(tree_dir, Path(home[1]) if home else cwd or Path.cwd())
            automation, tools_spec, _ = prepare_automation(job, job_dir, cwd or Path.cwd(), workdir)
            resume, prompt = first_turn(workdir, _prompt(job))
            argv, env = claude_code_argv(
                capped, prompt, job_dir, client,
                rules=rules, resume=resume, tools_spec=tools_spec, workdir=workdir)
        elif job.model == RESEARCH_MODEL:
            # Research reads the world, not a repo: the job directory, no worktree.
            automation, tools_spec, workdir = prepare_automation(job, job_dir, cwd or Path.cwd())
            workdir = _resume_workdir(job_dir, workdir or job_dir, interrupted, automation)
            resume, prompt = first_turn(workdir, _prompt(job))
            argv, env = research_argv(
                capped, prompt, job_dir, client,
                config, rules=rules, resume=resume, tools_spec=tools_spec)
            if not resume:
                # An agent starting over hasn't seen what those lookups found.
                query_log.clear(job_dir)
        elif profiled:
            # The server's profile is the whole agent (prompt, tools, skills,
            # automation); it works in the job directory, or where its
            # automation says. Setup may be what creates that directory.
            automation, tools_spec, workdir = prepare_automation(job, job_dir, cwd or Path.cwd())
            workdir = _resume_workdir(job_dir, workdir or job_dir, interrupted, automation)
            resume, prompt = first_turn(workdir, _prompt(job))
            argv, env = claude_code_argv(
                capped, prompt, job_dir, client,
                rules=rules, resume=resume, tools_spec=tools_spec)
        elif job.model == COMMAND_MODEL:
            provider, argv = COMMAND_MODEL, command_argv(job, config)
            workdir = job_dir
            if timeout is None:
                timeout = COMMAND_TIMEOUT_SECONDS
        elif job.model == WORKFLOW_MODEL:
            if followed and not (job_dir / "task.json").exists() \
                    and (followed[0] / "task.json").exists():
                # The earlier run's ticket, so its branch and worktree too.
                shutil.copyfile(followed[0] / "task.json", job_dir / "task.json")
            issue, workdir, repo_path = start_job_task(job, job_dir, cwd or Path.cwd())
            from workflow.ai_providers.claude import skills_plugin_dir
            from workflow.session import apply_claude_env
            plugin_dir = skills_plugin_dir(issue, issue.key.lower(),
                                           Path.home() / ".wf" / "tasks" / issue.key.lower(),
                                           repo_path)
            from workflow.code_map import map_context
            # Same Claude account and capture proxy as `wf ai`.
            claude_env = apply_claude_env(dict(os.environ), home[0] if home else None)
            automation, tools_spec, _ = prepare_automation(job, job_dir, cwd or Path.cwd(), workdir)
            wf_tools = wf_tools_mcp()
            resume, prompt = first_turn(
                workdir, lambda: _job_context(issue, job, workdir, wf_tools=bool(wf_tools)),
                claude_env)
            argv, env = claude_code_argv(
                capped, prompt,
                job_dir, client, plugin_dir, rules=rules,
                extra_mcp=wf_tools, session_context=map_context(workdir), resume=resume, tools_spec=tools_spec,
                workdir=workdir)
            env.update(claude_env)
            # This run, not one the runner's own environment may have carried in.
            from workflow import run_origin
            env.update(run_origin.env_for(job.id, job.title, client.url, client.workspace))
        else:
            provider, argv = _provider_argv(job, config)
        if claude_job:
            # Task runs are billed to the API key when there is one (it
            # wins over the subscription); wf ai sessions never get it.
            from workflow.deploy.api_key import ENV_VAR, task_api_key
            api_key = task_api_key(config)
            if api_key:
                env[ENV_VAR] = api_key
        from workflow.deploy.profile_automation import write_private
        # Owner-only: its env and a profile's steps carry tokens.
        write_private(job_dir / "cmd.json", (
            {"argv": argv, "provider": provider, "env": env,
             "cwd": str(workdir) if workdir else None,
             **({"claude": True} if job.model in CLAUDE_MODELS or profiled else {}),
             **({"automation": automation} if automation else {}),
             **({"resumed": True} if resume else {}),
             **({"followsUp": job.continues} if followed else {}),
             **({"work": job.work} if job.work is not None else {}),
             **({"route": route_line(model_route(job))}
                if "--model" in argv and model_route(job) else {}),
             **({"caffeinate": True} if keep_awake(config) else {}),
             **({"suspend": {"afterMs": job.suspend_after_ms, "url": client.url,
                             "workspace": client.workspace,
                             # So _watch knows this go's suspension from an older one's.
                             "attempt": uuid.uuid4().hex}}
                if claude_job and job.suspend_after_ms is not None else {}),
             **({"before": before} if before else {}),
             **({"restarted": True} if going else {}),
             # What its checkpoints name it by.
             "job": {"id": job.id, "agentId": job.agent_id, "agentName": job.agent_name,
                     "title": job.title, "model": job.model,
                     "maxCostUsd": job.max_cost_usd}}))
        if claude_job:
            loop_gate.start(job_dir, workdir, resumed=bool(resume))
        if repo_path:
            from workflow.pid_manager import create_ai_pid_file
            from workflow.session import task_branch_name
            # So `wf start` sees this repo is busy, as it does for `wf ai`.
            create_ai_pid_file(repo_path, issue.key, task_branch_name(issue))
        if job.model == CLAUDE_CODE_MODEL:
            _use_worktree(tree_dir, job_dir)
        if saved:
            _let_through(job_dir, saved, answer, again=bool(going))
            suspend.go_on(job_dir, saved, answer, told)
    # Going on later, here or elsewhere: the worktree stays.
    kept = lost = False
    try:
        return _watch(job, job_dir, timeout, on_tick, use_tmux, tick_seconds, folder)
    except JobCancelled as stopped:
        kept, lost = stopped.keeps_work, stopped.reason == "lost"
        # Lost: another runner goes on with it, or this one should it be
        # claimed here again, so what was saved and the mark on the worktree stay.
        if not lost:
            with folder.locked():
                if not folder.taken_over():
                    if kept:
                        _leave_worktree(tree_dir, job_dir)
                    if suspend.read_suspended(job_dir):
                        _end_suspended(job_dir)
        raise
    except RunSuspended:
        kept = True
        raise
    finally:
        with folder.locked():
            # Another runner's now: the files, the worktree and the mark on
            # the repo are in use by its run.
            if not folder.taken_over():
                # They hold NotesGraph tokens; nothing needs them once the run is over.
                for name in ("mcp.json", RUN_TOKEN_FILE):
                    (job_dir / name).unlink(missing_ok=True)
                if not lost:
                    (job_dir / suspend.GRANTED_FILE).unlink(missing_ok=True)
                if not kept:
                    suspend.forget(job_dir)
                with _SETUP_LOCK:
                    if job.model == CLAUDE_CODE_MODEL and not kept:
                        _drop_worktree_if_empty(tree_dir, job_dir)
                    if issue is not None:
                        _save_session(issue, job_dir, workdir)
                    if repo_path:
                        from workflow.pid_manager import remove_ai_pid_file
                        remove_ai_pid_file(repo_path)
                    if (job.model == WORKFLOW_MODEL and workdir is not None
                            and workdir != job_dir and not kept):
                        _drop_task_worktree(workdir)


def _attempt(job_dir: Path) -> Optional[str]:
    try:
        return (json.loads((job_dir / "cmd.json").read_text()).get("suspend") or {}).get("attempt")
    except (OSError, ValueError):
        return None


def _watch(job: Job, job_dir: Path, timeout: Optional[int],
           on_tick: Optional[Callable[[str], bool]], use_tmux: bool,
           tick_seconds: float, folder: Optional[_JobFolder] = None) -> dict:
    """Launch the prepared job and follow it to the end (see run_job)."""
    folder = folder or _JobFolder(job_dir)
    session = tmux_session_name(job.id) if use_tmux else None
    try:
        with folder.locked():
            if folder.taken_over():
                raise JobCancelled("lost")
            proc = _launch(job_dir, session)
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"could not start tmux: {(e.stderr or '')[:300]}") from e

    attempt = _attempt(job_dir)

    def suspension() -> Optional[dict]:
        """This go's own. One that the runner had lost, and that _launch ended,
        may still have left its suspended.json as it went."""
        left = suspend.read_suspended(job_dir)
        if left and left.get("attempt") != attempt:
            with folder.locked():
                # Taken over: it is the other runner's, and so is its file.
                if not folder.taken_over():
                    (job_dir / suspend.SUSPENDED_FILE).unlink(missing_ok=True)
            return None
        return left

    log_path, exit_path = job_dir / "log.txt", job_dir / "exit_code"
    offset = 0
    # Incremental, so a multi-byte character split across two reads is held
    # back until its second half arrives instead of being mangled.
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    # No timeout: the run goes until it finishes or is cancelled.
    deadline = time.monotonic() + timeout if timeout is not None else None

    def drain() -> str:
        nonlocal offset
        if not log_path.exists():
            return ""
        with open(log_path, "rb") as f:
            f.seek(offset)
            chunk = f.read()
        offset += len(chunk)
        return decoder.decode(chunk)

    while True:
        ended = proc is not None and proc.poll() is not None
        suspended = suspension()
        done = exit_path.exists() or ended or suspended is not None
        text = drain()
        if folder.taken_over():
            # Asked after reading: what was read may be the other run's.
            raise JobCancelled("lost")
        if on_tick and on_tick(text) and (suspended or not done):
            if not suspended:
                _stop(session, proc, folder)
            raise JobCancelled(getattr(on_tick, "stop_reason", None) or "cancelled")
        if suspended:
            raise RunSuspended(suspended["question"]["id"])
        if done:
            break
        if deadline is None:
            pass
        elif any(job_dir.glob("waiting-*")):
            # Waiting on the user: their thinking time is not the run's.
            deadline += tick_seconds
        elif time.monotonic() > deadline:
            _stop(session, proc, folder)
            raise RuntimeError(f"the run exceeded {timeout}s")
        time.sleep(tick_seconds)

    try:
        outcome = json.loads((job_dir / "result.json").read_text())
    except (OSError, json.JSONDecodeError):
        outcome = {"result": None, "steps": 1,
                   "error": "the run ended without writing a result"}
    if folder.taken_over():
        raise JobCancelled("lost")
    usage = _usage(outcome)
    changes = outcome.get("changes") if isinstance(outcome.get("changes"), dict) else None
    if outcome.get("error") or outcome.get("result") is None:
        raise RunFailed(outcome.get("error") or "the run produced no result", usage,
                        changes)
    done = {"result": outcome["result"], "steps": int(outcome.get("steps") or 1),
            "session": session, "usage": usage}
    if changes:
        done["changes"] = changes
    return done


class RunFailed(RuntimeError):
    """A run that ended in an error, with what it spent and changed getting there."""

    def __init__(self, message: str, usage: dict, changes: Optional[dict] = None):
        super().__init__(message)
        self.usage = usage
        self.changes = changes


def _usage(outcome: dict) -> dict:
    """What a run cost, as report fields; empty when the provider didn't say."""
    usage = {}
    if isinstance(outcome.get("costUsd"), (int, float)):
        usage["costUsd"] = outcome["costUsd"]
    if isinstance(outcome.get("tokens"), int):
        usage["tokens"] = outcome["tokens"]
    return usage


# The most a checkpoint upload may weigh: the server keeps none bigger.
MAX_UPLOAD_BYTES = 100 * 1024 * 1024


class _CheckpointUploader:
    """Sends a running job's newest checkpoint to the server (docs/MOBILE_AGENTS.md).

    `tick` runs on every reporter tick. When the job directory holds a
    checkpoint newer than the last one sent, it is packed and posted on a
    thread of its own, so the transcript never waits on it, and one at a
    time, so they arrive in order. An upload that fails on the network is
    tried again on a later tick, by then perhaps with a newer checkpoint in
    its place. A server from before checkpoints (404) is not asked again for
    this job; one that refuses a checkpoint (400: too big, or the job has
    stopped running) is not sent that one again.
    """

    def __init__(self, client: JobClient, job_id: str, job_dir: Path):
        self.client, self.job_id, self.job_dir = client, job_id, job_dir
        self.sent = 0
        self.unsupported = False
        self.thread: Optional[threading.Thread] = None

    def tick(self) -> bool:
        """Start sending a newer checkpoint if there is one; True if started."""
        if self.unsupported or (self.thread is not None and self.thread.is_alive()):
            return False
        if checkpoint.newest_seq(self.job_dir) <= self.sent:
            return False
        self.thread = threading.Thread(target=self._send, name=f"upload-{self.job_id[:8]}",
                                       daemon=True)
        self.thread.start()
        return True

    def wait(self) -> None:
        if self.thread is not None:
            self.thread.join()
            self.thread = None

    def flush(self) -> bool:
        """Send the newest checkpoint now, after any upload in flight; True
        if the server has it."""
        self.wait()
        if self.unsupported:
            return False
        newest = checkpoint.newest_seq(self.job_dir)
        if not newest:
            return False
        return newest <= self.sent or self._send()

    def _send(self) -> bool:
        dest = self.job_dir / checkpoint.UPLOAD_FILE
        seq = None
        try:
            seq = checkpoint.pack(self.job_dir, dest)
            if seq is None or seq <= self.sent:
                return False
            if dest.stat().st_size > MAX_UPLOAD_BYTES:
                # Never kept: the run goes on, and so do its next checkpoints.
                self.sent = seq
                return False
            self.client.upload_checkpoint(self.job_id, seq, dest)
            self.sent = seq
            return True
        except NotesGraphError as e:
            status = getattr(e, "status", None)
            if status == 404 or getattr(e, "no_api", False):
                self.unsupported = True
            elif status in (400, 413) and seq is not None:
                self.sent = seq
            return False
        except Exception:
            return False
        finally:
            dest.unlink(missing_ok=True)


class _Reporter:
    """Ships a running job's transcript and renews its lease.

    Called on every tick of `run_job`. Text is sent as it arrives; with
    nothing new, a bare report still goes out every HEARTBEAT_SECONDS so a
    long quiet run is not re-claimed. Single-threaded on purpose: reports
    for one job then can never arrive out of order. Checkpoints go up beside
    the reports, through `uploader`, never holding them up.

    Returns True to stop the run, and says why in `stop_reason`: the job was
    "cancelled", it already "moved" to another device (the server moved it
    without waiting), the person asked to "move" it (`move_to`, the
    device), which this runner hands over (see _hand_over), or its claim was
    "lost" to another runner, after which no report of this run is taken.
    """

    def __init__(self, client: JobClient, job_id: str, session: Optional[str],
                 uploader: Optional[_CheckpointUploader] = None):
        self.client, self.job_id, self.session = client, job_id, session
        self.uploader = uploader
        self.pending = ""
        self.last = 0.0
        self.stop_reason: Optional[str] = None
        self.move_to: Optional[str] = None
        self.moved_to: Optional[str] = None

    def __call__(self, text: str) -> bool:
        if self.uploader is not None:
            self.uploader.tick()
        self.pending += text
        if not self.pending and time.monotonic() - self.last < HEARTBEAT_SECONDS:
            return False
        fields = {"status": "running"}
        if self.pending:
            fields["logAppend"] = self.pending
        if self.session and not self.last:
            fields["tmuxSession"] = self.session
        try:
            job = self.client.report(self.job_id, **fields)
        except ClaimLost:
            self.stop_reason = "lost"
            return True
        except NotesGraphError:
            # Keep the text for the next tick. A lost heartbeat is survivable:
            # the lease lapses and the job becomes claimable again, which is
            # the correct outcome if this runner has actually died.
            return False
        self.pending, self.last = "", time.monotonic()
        job = job or {}
        if job.get("status") == "cancelled":
            self.stop_reason = "cancelled"
        elif job.get("status") == "moved":
            self.stop_reason, self.moved_to = "moved", job.get("movedTo")
        elif job.get("moveTo"):
            self.stop_reason, self.move_to = "move", job["moveTo"]
        return self.stop_reason is not None


def _report_done(client: JobClient, job_id: str, **fields) -> None:
    """Report a run that finished, trying again while the server can't be
    reached or fails: its work is done, and one lost report must not turn it
    into an error. An answer that refuses the report is final."""
    for wait in (*DONE_RETRY_SECONDS, None):
        try:
            client.report(job_id, status="done", **fields)
            return
        except ClaimLost:
            raise
        except NotesGraphError as e:
            if wait is None or getattr(e, "status", 500) < 500:
                raise
        time.sleep(wait)


def _run_automation(client: JobClient, job: Job, config, emit) -> bool:
    """Run an automation job's code and report how it ended."""
    emit("claimed", job, "")
    reporter = _Reporter(client, job.id, None)
    try:
        result = automations.run_automation(job.payload or {}, job.secrets,
                                             on_tick=reporter,
                                             caffeinate=keep_awake(config or {}))
        _report_done(client, job.id, result=result,
                     **({"logAppend": reporter.pending} if reporter.pending else {}))
        emit("done", job)
        return True
    except automations.AutomationCancelled:
        emit("lost" if reporter.stop_reason == "lost" else "cancelled", job)
    except ClaimLost:
        emit("lost", job)
    except Exception as e:
        _report_failure(client, job, reporter, e, emit)
    return False


def _report_failure(client: JobClient, job: Job, reporter: _Reporter, error: Exception,
                    emit, **fields) -> None:
    """Report a run that ended in `error`, unless it is another runner's now."""
    if reporter.stop_reason == "lost":
        emit("lost", job)
        return
    try:
        client.report(job.id, status="error", error=str(error)[:2000], **fields,
                      **({"logAppend": reporter.pending} if reporter.pending else {}))
    except ClaimLost:
        emit("lost", job)
        return
    except NotesGraphError:
        pass
    emit("failed", job, str(error))


def _discard(folder: _JobFolder) -> None:
    """Drop a run's checkpoint, unless it is another runner's now."""
    with folder.locked():
        if not folder.taken_over():
            checkpoint.discard(folder.path)


def _hand_over(client: JobClient, job: Job, reporter: _Reporter, reason: str,
               folder: _JobFolder) -> None:
    """A run stopped because it is going on on another device.

    Asked to move ("move"), with its agent now stopped: take a last
    checkpoint, send it, and report `moved` with the transcript not yet
    sent, which tells the server the hand-over is done. A checkpoint that
    can't be taken or sent doesn't hold that up: the server moves the run
    from the newest one it has. Already moved ("moved"): there is nothing
    to hand over; the server has stopped taking this run's reports.
    """
    if reason != "move":
        return
    reporter.uploader.wait()
    with folder.locked():
        if folder.taken_over():
            reporter.stop_reason = "lost"
            return
        checkpoint.take_last(folder.path, "move")
    reporter.uploader.flush()
    try:
        client.report(job.id, status="moved",
                      **({"logAppend": reporter.pending} if reporter.pending else {}))
        reporter.pending = ""
    except ClaimLost:
        reporter.stop_reason = "lost"
    except NotesGraphError:
        # The server moves it anyway once it has waited long enough.
        pass


def _send_query_log(client: JobClient, job: Job, reporter: _Reporter) -> None:
    """Put a research run's query log with its files, however the run ended.

    Before the final report: the server takes no files once the run has
    ended. One that can't be sent gets a line in the transcript."""
    def upload(path: str) -> None:
        Questions(client.url, client.workspace, job.id, client.token or "").upload_artifact(
            path, timeout=query_log.UPLOAD_TIMEOUT_SECONDS)

    refused = query_log.save(JOB_ROOT / job.id, upload, moved=bool(job.moved_from))
    if refused:
        reporter.pending += f"\n  Query log: not sent to the run ({refused}).\n"


def _with_left_over(job: Job, reporter: _Reporter, result: str) -> str:
    """The run's result, with what its loops left open (loop_gate.py) added to
    it and to the transcript."""
    for label, what in loop_gate.left_over(JOB_ROOT / job.id, result):
        reporter.pending += f"\n! {label}: {what}\n"
        result += f"\n\n{label}: {what}."
    return result


def _run_claimed(client: JobClient, job: Job, config, emit) -> bool:
    """Run a claimed job and report how it ended. True if it finished; raises
    RunSuspended for one to give back until its question is answered."""
    if job.kind == "automation":
        return _run_automation(client, job, config, emit)
    session = tmux_session_name(job.id) if shutil.which("tmux") else None
    emit("claimed", job, session or "")
    folder = _JobFolder(JOB_ROOT / job.id)
    uploader = _CheckpointUploader(client, job.id, folder.path)
    reporter = _Reporter(client, job.id, session, uploader)
    suspended = False
    try:
        try:
            outcome = run_job(job, config, on_tick=reporter,
                              use_tmux=session is not None, client=client, folder=folder)
        except RunSuspended:
            suspended = True
            raise
        finally:
            # Suspended: it goes on, and sends the whole log when it ends.
            # Lost: the folder and the run's files are another runner's by now.
            if not suspended and reporter.stop_reason != "lost" and not folder.taken_over():
                _send_query_log(client, job, reporter)
        # The plan would take the verdict and go on: it has to fail here.
        unbacked = loop_gate.unbacked_pass(JOB_ROOT / job.id, outcome["result"])
        if unbacked:
            raise RunFailed(f"the review passed code it did not check: {unbacked}",
                            outcome.get("usage", {}), outcome.get("changes"))
        result = _with_left_over(job, reporter, outcome["result"])
        _report_done(client, job.id, result=result,
                     steps=outcome["steps"], **outcome.get("usage", {}),
                     **({"changes": outcome["changes"]} if outcome.get("changes") else {}),
                     **({"logAppend": reporter.pending} if reporter.pending else {}))
        # Done and reported: nothing will continue it. A failed run keeps its
        # checkpoint, to be continued from.
        _discard(folder)
        emit("done", job)
        return True
    except JobCancelled as stopped:
        if stopped.keeps_work:
            # It goes on elsewhere from its checkpoint; the worktree and the
            # checkpoint ref stay, for whatever this run got further than that.
            _hand_over(client, job, reporter, stopped.reason, folder)
            if "lost" in (stopped.reason, reporter.stop_reason):
                emit("lost", job)
            else:
                emit("moved", job, reporter.moved_to or reporter.move_to or "")
        else:
            # Stopped on purpose: nothing will continue it.
            _discard(folder)
            emit("cancelled", job)
    except ClaimLost:
        # The run ended, but another runner has the job: that one reports it.
        emit("lost", job)
    except RunSuspended as waiting:
        # So it can go on elsewhere, should this device be gone by then.
        uploader.flush()
        waiting.pending = reporter.pending
        raise
    except Exception as e:
        if reporter.stop_reason != "lost":
            # The checkpoint job_exec took as it failed, so Continue elsewhere
            # starts from the latest; the server takes none once the job ended.
            uploader.flush()
        _report_failure(client, job, reporter, e, emit,
                        **(e.usage if isinstance(e, RunFailed) else {}),
                        **({"changes": e.changes}
                           if isinstance(e, RunFailed) and e.changes else {}))
    return False


# The least a resumed run may still spend: the CLI takes no cap of nothing.
MIN_COST_LEFT_USD = 0.01
# Tries at giving a suspended job back, each waiting longer than the last.
GIVE_BACK_TRIES = 5
# How often suspended runs are checked for having been stopped meanwhile.
SWEEP_SECONDS = 600


def _give_back(client: JobClient, job: Job, waiting: RunSuspended,
               pause: float = DEFAULT_POLL_SECONDS) -> str:
    """Tell the server the run is suspended; returns where that leaves the
    job: "suspended", "lost" when another runner has it by now, or its status
    if it was answered or ended meanwhile. A report goes first, also with no
    transcript left to send: it carries the claim, which /suspend does not,
    and renews the lease for as long as the tries take.
    With the server out of reach it counts as suspended: the lease lapses, the
    job is claimed again, and the run goes on or is given back then."""
    reported = False
    for attempt in range(1, GIVE_BACK_TRIES + 1):
        try:
            if not reported:
                client.report(job.id, status="running",
                              **({"logAppend": waiting.pending} if waiting.pending else {}))
                waiting.pending, reported = "", True
            reply = client.suspend(job.id, waiting.question_id)
            return "suspended" if reply.get("suspended") else str(reply.get("jobStatus") or "suspended")
        except ClaimLost:
            return "lost"
        except NotesGraphError:
            if attempt < GIVE_BACK_TRIES:
                time.sleep(pause * attempt)
    return "suspended"


def serve(client: JobClient, device_key: str, runner_id: Optional[str] = None,
          poll_seconds: int = DEFAULT_POLL_SECONDS, once: bool = False,
          on_event=None, config=None, max_jobs: int = DEFAULT_MAX_JOBS,
          stop_when=None) -> int:
    """Claim and run jobs until interrupted. Returns how many ran.

    Up to `max_jobs` run at once, each on its own thread -- or what the
    device is set to run at once in the app ("jobs at once"), when it is;
    see JobClient.max_jobs_set. With every slot taken nothing more is
    claimed, so the rest stay queued on the server for another runner. A
    slot that frees up is filled straight away, and jobs queued together
    start together rather than one per poll. `once` runs at most one job,
    here, and returns.

    A run suspended while it waits for an answer gives its slot up; the
    answer queues the job again, and it is claimed like any other.

    The threads are daemons: Ctrl-C ends the runner without waiting for
    them, as it always ended mid-job. Their leases lapse and the jobs are
    claimed again.

    `stop_when`, asked before each claim, ends the runner gracefully: once it
    says so nothing more is claimed, the running jobs finish, and serve
    returns. `--exit-on-update` passes a watch on wf's own code, so a runner
    under a supervisor comes back on new code without dropping a job.
    """
    runner_id = runner_id or f"{socket.gethostname()}-{int(time.time())}"
    # Failed runs' checkpoints past their keep: their refs pin objects in the
    # user's repos.
    checkpoint.prune(JOB_ROOT)
    emit = on_event or (lambda *a, **k: None)
    completed = 0
    # Slots taken: jobs running, and a claim in flight.
    running = 0
    # Ids of the jobs running here. A missed heartbeat can lapse a live job's
    # lease and the server hands it back to this runner; a second copy would
    # kill the first's tmux session and delete its mcp.json on the way out.
    live: set = set()
    slots = threading.Condition()

    def limit() -> int:
        return client.max_jobs_set or max(1, max_jobs)

    def release() -> None:
        nonlocal running
        with slots:
            running -= 1
            slots.notify_all()

    def work(job: Job) -> None:
        nonlocal completed
        held = True
        try:
            while True:
                try:
                    if _run_claimed(client, job, config, emit):
                        with slots:
                            completed += 1
                    return
                except RunSuspended as waiting:
                    # Before it is given back: the answer can queue it at
                    # once, and that claim must not look like a duplicate.
                    with slots:
                        live.discard(job.id)
                        held = False
                    status = _give_back(client, job, waiting, poll_seconds)
                if status in ("suspended", "queued"):
                    emit("suspended", job)
                    return
                if status == "lost":
                    emit("lost", job)
                    return
                if status != "running":
                    # Stopped, or moved, just as it was suspended.
                    discard_suspended(JOB_ROOT / job.id, status)
                    emit("moved" if status == "moved" else "cancelled", job)
                    return
                # Answered just as it was suspended: still ours, so go on.
                with slots:
                    if job.id in live:
                        return
                    live.add(job.id)
                    held = True
                time.sleep(min(poll_seconds, 1))
        finally:
            with slots:
                if held:
                    live.discard(job.id)
            release()

    def busy(job_id: str) -> bool:
        with slots:
            return job_id in live

    def sweep() -> None:
        while True:
            try:
                sweep_suspended(client, busy)
            except Exception as e:  # noqa: BLE001 - try again next time
                emit("error", detail=f"checking suspended runs failed: {e}")
            time.sleep(SWEEP_SECONDS)

    if not once:
        threading.Thread(target=sweep, name="sweep-suspended", daemon=True).start()

    while True:
        if stop_when is not None and stop_when():
            emit("stopping", detail=f"{running} job(s) still running")
            with slots:
                while running:
                    slots.wait(1)
            return completed
        with slots:
            full = running >= limit()
            if full:
                slots.wait(poll_seconds)
            else:
                running += 1
        if full:
            # While full, the app may give the device more; notice without
            # claiming, since a claim would take a job.
            with slots:
                still_full = running >= limit()
            if still_full:
                try:
                    client.refresh_max_jobs(device_key)
                except NotesGraphError as e:
                    emit("error", f"reading jobs at once failed: {e}")
            continue
        try:
            job = client.claim(device_key, runner_id)
        except NotesGraphError as e:
            release()
            emit("error", f"claim failed: {e}")
            if once:
                return completed
            time.sleep(min(poll_seconds * 4, 60))
            continue

        if not job:
            release()
            if once:
                return completed
            time.sleep(poll_seconds)
            continue

        with slots:
            duplicate = job.id in live
            if not duplicate:
                live.add(job.id)
        if duplicate:
            # The copy already running keeps reporting, now with the new claim
            # (see JobClient.claim), which renews the lease.
            release()
            try:
                renew_run_token(job, client)
            except OSError as e:
                emit("error", f"{job.id[:8]} did not get its new NotesGraph token: {e}")
            emit("error", f"{job.id[:8]} was claimed again while running here; left running")
            continue
        if once:
            work(job)
            return completed
        threading.Thread(target=work, args=(job,), name=f"job-{job.id[:8]}",
                         daemon=True).start()

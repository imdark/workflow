"""Run one agent job and narrate it, so a person can watch.

    python -m workflow.deploy.job_exec <job-dir>

This is what runs inside a job's tmux session. It reads the prompt and
command the runner wrote into <job-dir>, runs the provider, and prints a
human-readable transcript -- to the terminal for whoever attached, and to
log.txt, which the runner tails up to the server so the same text shows in
NotesGraph.

Files in <job-dir>:
    cmd.json     written by the runner: {"argv": [...], "provider": "...",
                 "env": {...extra environment}, "cwd": "where to run" | null,
                 "proxiedKey"?: the API key for the run's credential proxy,
                     taken out of the file before anything runs,
                 "resumed"?: true when it resumes an interrupted attempt,
                     or the session of the run it follows up,
                 "followsUp"?: the id of the ended run it follows up,
                 "route"?: the line saying which model and effort the
                     server picked for it,
                 "caffeinate"?: true to keep the Mac awake while it runs,
                     setup and teardown included,
                 "job"?: {...what the checkpoint manifest names it by},
                 "suspend"?: {"afterMs", "url", "workspace", "attempt"}:
                     suspend it once a question has waited that long (see
                     suspend); `attempt` marks what this go leaves,
                 "before"?: {"steps", "costUsd", "tokens", "changes"} from
                     before it was suspended, added to what this go does,
                 "restarted"?: true when the go after the suspension was
                     itself cut off, and this is another}
    log.txt      the transcript, appended as the run goes
    result.json  {"result": str, "steps": int, "error": str|null,
                  "costUsd": float|null, "tokens": int|null,
                  "changes"?: what the run changed (see run_changes)}
    exit_code    written last; its presence means the run is over
    suspended.json  written last instead of exit_code by a run that was
                 suspended: the question it waits on, and "before" above

and base.json, session.json and checkpoint/, which say where the run started
and carry it if it has to start again (see checkpoint).
"""

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional, TextIO

from workflow.deploy.checkpoint import Checkpointer, run_base
from workflow.deploy.api_key import (
    ENV_VAR as API_KEY_ENV, agent_env, is_out_of_credit, mark_out_of_credit)
from workflow.deploy.credential_proxy import CredentialProxy, ProxyError
from workflow.deploy.profile_automation import (SECRET_ENV, TOOLS_FILE, handed_over,
                                                kill_running, retarget_tools, run_steps,
                                                write_private)
from workflow.deploy import loop_gate, plan_work, push_guard, suspend
from workflow.deploy.run_changes import ChangeRecorder, git_changes

# How long a finished session stays open for someone to read. The runner
# does not wait for this; it reads exit_code.
LINGER_SECONDS = 600
TOOL_RESULT_CHARS = 400
# What this process exits with when the run was suspended.
SUSPENDED = 75


def _short(value, limit: int = 160) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _tool_result_text(content) -> str:
    if isinstance(content, list):
        content = "\n".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )
    return str(content or "")


class Narrator:
    """Turns provider output into transcript lines.

    Claude's stream-json is rendered event by event; any other provider's
    output, and any line that isn't JSON, passes through as it is.

    A subagent's events (they carry `parent_tool_use_id`) are indented under
    a ↳ and do not count as the run's own turns. Claude can emit more than
    one `result` -- the main turn ends, background agents report back, and
    it carries on -- so the outcome is the last one, said once by `finish`.

    `before` is what the run had done when it was suspended, if it was: its
    steps and spend count on from there.
    """

    def __init__(self, out: TextIO, log: TextIO, cwd: Optional[str] = None,
                 before: Optional[dict] = None):
        self.out, self.log = out, log
        self.recorder = ChangeRecorder(cwd)
        self.result: Optional[str] = None
        self.error: Optional[str] = None
        self.before = before or {}
        # What of `before` the resumed session counts itself (see `counted`).
        self.base: dict = {}
        self.steps = int(self.before.get("steps") or 0)
        self.cost: Optional[float] = self.before.get("costUsd")
        self.tokens: Optional[int] = self.before.get("tokens")
        # Claude's session id, from its first init: what a resume needs.
        self.session_id: Optional[str] = None
        self.started = False
        self.plain: list = []

    def say(self, text: str, sub: bool = False) -> None:
        if sub:
            text = "\n".join(f"    ↳ {line}" for line in text.split("\n"))
        line = text if text.endswith("\n") else text + "\n"
        self.log.write(line)
        self.log.flush()
        if self.out is None:
            return
        try:
            self.out.write(line)
            self.out.flush()
        except (OSError, ValueError):
            # The terminal went (tmux kill-session): the log is still kept.
            self.out = None

    def counted(self, spent: Optional[dict]) -> None:
        """What a resumed session says it has spent before doing anything. A
        killed one starts again from nothing; whatever it does still count
        is in `before` already."""
        self.base = spent or {}

    def spend(self, cost=None, tokens=None) -> None:
        """The session's totals so far, on top of what came before."""
        if isinstance(cost, (int, float)):
            self.cost = (self.before.get("costUsd") or 0) + cost - (self.base.get("costUsd") or 0)
        if tokens is not None:
            self.tokens = (self.before.get("tokens") or 0) + tokens - (self.base.get("tokens") or 0)

    def feed(self, line: str) -> None:
        stripped = line.strip()
        if not stripped:
            return
        try:
            event = json.loads(stripped)
        except json.JSONDecodeError:
            event = None
        if not isinstance(event, dict) or "type" not in event:
            self.plain.append(line.rstrip("\n"))
            self.say(line.rstrip("\n"))
            return
        self._event(event)

    def _event(self, event: dict) -> None:
        kind = event.get("type")
        sub = bool(event.get("parent_tool_use_id"))
        if kind == "system" and event.get("subtype") == "init":
            if sub:
                return
            if self.started:
                # The same run picking up again after background work.
                self.say("▶ continuing")
                return
            self.started = True
            if isinstance(event.get("session_id"), str):
                self.session_id = event["session_id"]
            model = event.get("model") or "?"
            self.say(f"▶ {'going on' if self.before else 'started'} · model {model} · {event.get('cwd', '')}")
        elif kind == "assistant":
            if not sub:
                self.steps += 1
            for part in (event.get("message") or {}).get("content") or []:
                if part.get("type") == "text" and part.get("text", "").strip():
                    self.say(part["text"].rstrip(), sub)
                elif part.get("type") == "tool_use":
                    self.recorder.tool_use(part)
                    name = part.get("name", "tool")
                    if name.endswith("__ask_user"):
                        # The question is the event worth seeing, not the call.
                        question = (part.get("input") or {}).get("question", "")
                        self.say(f"? asking you: {question}  (answer in NotesGraph)", sub)
                    else:
                        self.say(f"→ {name}  {_short(part.get('input', {}))}", sub)
        elif kind == "user":
            for part in (event.get("message") or {}).get("content") or []:
                if isinstance(part, dict) and part.get("type") == "tool_result":
                    self.recorder.tool_result(part)
                    text = _tool_result_text(part.get("content"))
                    mark = "✗" if part.get("is_error") else "←"
                    self.say(f"  {mark} {_short(text, TOOL_RESULT_CHARS)}", sub)
        elif kind == "result" and not sub:
            if event.get("num_turns"):
                self.steps = int(self.before.get("steps") or 0) + int(event["num_turns"])
            # modelUsage covers subagents too; `usage` is the main loop only.
            self.spend(event.get("total_cost_usd"), suspend.tokens_of(event.get("modelUsage")))
            if event.get("is_error") or event.get("subtype") != "success":
                self.result = None
                if event.get("subtype") == "error_max_budget_usd":
                    spent = f"${self.cost:.2f}" if self.cost is not None else "$?"
                    self.error = f"stopped at its cost cap ({spent} spent)"
                else:
                    self.error = str(event.get("result") or event.get("subtype") or "failed")
            else:
                self.result, self.error = str(event.get("result") or ""), None

    def finish(self) -> None:
        """Say how the run ended, once, from its last result."""
        tail = f" · ${self.cost:.4f}" if self.cost is not None else ""
        if self.error is not None:
            self.say(f"✗ failed after {self.steps} turns{tail}: {_short(self.error, 300)}")
        elif self.result is not None:
            self.say(f"✓ finished in {self.steps} turns{tail}")


OUT_OF_CREDIT_LINE = (
    "! Billing: the Anthropic API key is out of credit, so this run goes on with "
    "the Claude subscription. Add credit in the Anthropic Console to bill runs "
    "to the key again.")

NO_PROXY_LINE = (
    "! Billing: the proxy that keeps the API key out of the run could not start "
    "({why}), so this run uses the Claude subscription.")

OUT_OF_CREDIT_PROMPT = (
    "The run was cut off by a billing error, not by anything you did. It is "
    "sorted out: go on with the task from where you stopped.")


def _after_credit_argv(argv: list, narrator: "Narrator") -> list:
    """The command for the run's second go, on the subscription. A Claude run
    that had got somewhere resumes its session, so its work is kept; one
    refused on its first turn has nothing to resume and is started again."""
    if not (argv[0] == "claude" and "--print" in argv
            and narrator.session_id and narrator.steps > 1):
        return argv
    argv = list(argv[:-1])  # The prompt is last (jobs.claude_code_argv).
    if "--resume" in argv:
        argv[argv.index("--resume") + 1] = narrator.session_id
    else:
        argv += ["--resume", narrator.session_id]
    return argv + [OUT_OF_CREDIT_PROMPT]


class _SetupFailed(Exception):
    """A setup step failed; the agent is not run (see run)."""


class _Stopped(Exception):
    """The runner stopped the job: SIGTERM, or SIGHUP when it kills the
    job's tmux session."""


# How long a stopped agent gets to exit before it is killed.
STOP_GRACE_SECONDS = 10


class _StopHandler:
    """Turns a stop into _Stopped while setup or the agent runs, after taking
    down whatever step or tool is running; later (teardown, writing the
    result) it only records it, so the run still ends properly."""

    def __init__(self):
        self.requested = False
        self.armed = False

    def __call__(self, signum, frame) -> None:
        if self.requested:
            return
        self.requested = True
        kill_running()
        if self.armed:
            raise _Stopped()

    def install(self) -> None:
        for sig in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, self)


def _end_agent(proc: Optional[subprocess.Popen]) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=STOP_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def _scrub(job_dir: Path) -> None:
    """Once the run is over: the tools' spec goes, and cmd.json keeps no
    token a step was given, nor the API key the agent ran on."""
    (job_dir / TOOLS_FILE).unlink(missing_ok=True)
    path = job_dir / "cmd.json"
    try:
        spec = json.loads(path.read_text())
    except (OSError, ValueError):
        return
    env = (spec.get("automation") or {}).get("env") or {}
    agent = spec.get("env") or {}
    if any(key in env for key in SECRET_ENV) or API_KEY_ENV in agent:
        for key in SECRET_ENV:
            env.pop(key, None)
        agent.pop(API_KEY_ENV, None)
        write_private(path, spec)


def keep_awake(pid: int) -> None:
    """Hold off idle and system sleep until the process `pid` exits.

    `caffeinate -w` watches the process and lets go when it ends, however it
    ends, so nothing has to stop it.
    """
    try:
        subprocess.Popen(["caffeinate", "-ims", "-w", str(pid)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except FileNotFoundError:
        pass


def _automation_steps(spec: dict, phase: str, cwd: Optional[str], say) -> None:
    """Run the profile's `phase` steps (setup or teardown), as cmd.json carries
    them: {"setup": [...], "teardown": [...], "values": {...}, "env": {...}}.
    Raises StepFailed for a non-optional step that fails (see profile_automation)."""
    steps = spec.get(phase) or []
    if not steps:
        return
    env = dict(spec.get("env") or {})
    if cwd:
        env["AGENT_CWD"] = cwd
    # Setup runs in the job directory (what it prepares may not exist yet);
    # teardown where the agent worked, as its tools did -- unless setup
    # never got that far, when the job directory is all there is.
    where = cwd if phase == "teardown" and cwd and os.path.isdir(cwd) else env["JOB_DIR"]
    run_steps(phase, steps, spec.get("values") or {}, where, env, say)


def run(job_dir: Path, out: TextIO = sys.stdout) -> int:
    spec = json.loads((job_dir / "cmd.json").read_text())
    proxied_key = spec.pop("proxiedKey", None)
    if proxied_key:
        write_private(job_dir / "cmd.json", spec)
    argv = spec["argv"]
    cwd = spec.get("cwd") or None
    automation = spec.get("automation") or {}
    if automation:
        automation.setdefault("env", {}).setdefault("JOB_DIR", str(job_dir))
    # A stop takes the running step, tool or agent with it, then the run
    # still ends properly: teardown, result.json, exit_code.
    stop = _StopHandler()
    stop.install()
    proc = None
    if spec.get("caffeinate"):
        # This process, not the agent's: setup and teardown steps count too.
        keep_awake(os.getpid())

    with open(job_dir / "log.txt", "a", encoding="utf-8") as log:
        before = spec.get("before") or None
        # Going on after a suspension is silent; after an interruption it isn't.
        silent = before and not spec.get("restarted")
        limit = spec.get("suspend") or {}
        talk = None
        narrator = Narrator(out, log, cwd or os.getcwd(), before)
        if not silent:
            # Said already by a run that goes on after it was suspended.
            narrator.say(f"$ {argv[0]} … ({spec.get('provider', argv[0])}, job {job_dir.name})")
            if spec.get("claude") or spec.get("provider") in ("claude-code", "workflow", "research"):
                narrator.say("  Claude can read and write your notes, and will ask you in "
                             "NotesGraph when it needs something.")
            if spec.get("provider") == "research":
                narrator.say("  Researching with OmniSeek: cross-lingual search, papers, "
                             "PDFs and media.")
            if spec.get("route"):
                narrator.say(spec["route"])
        if before and not spec.get("resumed"):
            narrator.say("↻ the session from before the question could not be restored; "
                         "starting again with the answer")
        elif silent:
            pass
        elif spec.get("resumed") and spec.get("followsUp"):
            narrator.say(f"↻ following up run {spec['followsUp'][:8]}: its session "
                         "resumed, in the worktree it left")
        elif spec.get("followsUp"):
            narrator.say(f"↻ following up run {spec['followsUp'][:8]}, in the worktree "
                         "it left (its session could not be restored)")
        elif spec.get("resumed"):
            narrator.say("↻ resuming the interrupted attempt's session, in the "
                         "worktree it left")
        code = 1
        prepared = True
        stop.armed = True
        if automation.get("setup") and spec.get("resumed"):
            # The interrupted attempt's setup made what it works in; running
            # it again could rebuild it under the session being resumed.
            if not silent:
                narrator.say("⚙ setup skipped: resuming where the last attempt left it")
        elif automation.get("setup"):
            try:
                _automation_steps(automation, "setup", cwd, narrator.say)
            except _Stopped:
                narrator.error = "stopped during setup"
                narrator.say(f"✗ {narrator.error}")
                prepared, code = False, 143
            except Exception as e:  # StepFailed, or a step it couldn't run
                # Nothing to run the agent in: the run ends here, saying why.
                narrator.error = str(e) or type(e).__name__
                narrator.say(f"✗ {narrator.error}")
                prepared = False
        if cwd and prepared:
            # Setup may be what makes the agent's directory, or may say where
            # it is (automation.json, as `wf agent prepare-task` writes).
            moved = handed_over(job_dir).get("cwd")
            if moved and moved != cwd:
                retarget_tools(job_dir, moved)
                if spec.get("claude"):
                    loop_gate.works_in(job_dir, Path(moved))
            cwd = moved or cwd
            Path(cwd).mkdir(parents=True, exist_ok=True)
            narrator.recorder = ChangeRecorder(cwd)
        if before:
            narrator.recorder.load(before.get("changes") or {})
        # A plan step's code: its own branch, the earlier steps' work merged.
        # Before the base is taken, so the run's changes are its own alone.
        # Not when resuming: the interrupted attempt already stands there.
        work = None
        if prepared:
            try:
                work = plan_work.work_of(spec.get("work"))
                if work and not spec.get("resumed"):
                    repo = cwd or os.getcwd()
                    unmerged = plan_work.merge_start(job_dir, repo)
                    plan_work.prepare(repo, work, narrator.say)
                    plan_work.merges_done(job_dir, repo, unmerged)
                    # Only Claude Code runs the hooks that see a check pass.
                    if (spec.get("claude") and work.merge and not work.branch
                            and plan_work.merged_code(repo, unmerged)):
                        loop_gate.reviews_code(job_dir)
            except plan_work.WorkError as e:
                narrator.error = str(e)
                narrator.say(f"✗ {narrator.error}")
                prepared, work = False, None
        # No cwd: the runner's own checkout, not the job's.
        start = run_base(job_dir, cwd)
        extra_env = own_env = spec.get("env") or {}
        proxy = None
        checkpoints = Checkpointer(job_dir, cwd, start, own_env, spec.get("job"))
        try:
            if not prepared:
                raise _SetupFailed()
            if stop.requested:
                raise _Stopped()
            base_env = dict(os.environ)
            if proxied_key:
                proxy = CredentialProxy(proxied_key)
                try:
                    extra_env = {**own_env, **proxy.start(job_dir, {**base_env, **own_env})}
                except ProxyError as e:
                    # Never with the key itself: the setting says not to.
                    narrator.say(NO_PROXY_LINE.format(why=e))
                    base_env.pop(API_KEY_ENV, None)
            while True:
                if limit:
                    talk = suspend.ClaudeTalk(job_dir, limit["afterMs"] / 1000)
                proc = subprocess.Popen(
                    suspend.streamed_argv(argv) if talk else argv,
                    stdin=subprocess.PIPE if talk else None,
                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                    text=True, bufsize=1, env=agent_env(base_env, extra_env),
                    cwd=cwd,
                )
                if talk:
                    talk.start(proc, argv[-1], narrator.counted if before else None)
                for line in proc.stdout:
                    if talk:
                        talk.feed(line)
                    narrator.feed(line)
                    checkpoints.note_session(narrator.session_id)
                    checkpoints.maybe(narrator)
                code = proc.wait()
                if talk:
                    talk.end()
                    if talk.question:
                        break
                narrator.finish()
                if not (extra_env.get(API_KEY_ENV) and is_out_of_credit(narrator.error)):
                    break
                # The key's balance is its own: the subscription may still
                # work, so the run goes on with it, and the next ones start
                # on it (api_key.task_api_key).
                mark_out_of_credit()
                narrator.say(OUT_OF_CREDIT_LINE)
                # Without the proxy's variables either: it stops here.
                extra_env = {k: v for k, v in own_env.items() if k != API_KEY_ENV}
                if proxy:
                    proxy.close()
                # The runner's own environment may be where the key came from.
                base_env.pop(API_KEY_ENV, None)
                argv = _after_credit_argv(argv, narrator)
                narrator.error = None
        except FileNotFoundError:
            narrator.error = f"'{argv[0]}' is not on PATH on this device"
            narrator.say(f"✗ {narrator.error}")
            code = 127
        except _SetupFailed:
            pass
        except _Stopped:
            narrator.error = narrator.error or "stopped"
            narrator.say("✗ stopped")
            code = 143
        finally:
            stop.armed = False
            if talk:
                talk.end()
            # Teardown must not run under an agent still writing there.
            _end_agent(proc)
            if proxy:
                proxy.close()
            suspended = bool(talk and talk.question and not stop.requested)
            if work and not stop.requested and not suspended:
                _hand_on(work, cwd or os.getcwd(), narrator, code, job_dir)
            if automation.get("teardown") and not suspended:
                # However the run ended; a failing teardown is said, not fatal.
                try:
                    _automation_steps(automation, "teardown", cwd, narrator.say)
                except Exception as e:
                    narrator.say(f"⚙ teardown did not finish: {e or type(e).__name__}")
            _scrub(job_dir)

        if suspended:
            _leave_suspended(job_dir, limit, talk, narrator, checkpoints)
            return SUSPENDED

        if stop.requested:
            # Stopped, not ended: no exit_code, which would mark the attempt
            # finished (checkpoint.interrupted_session) and keep it from being
            # resumed. `stopped` tells the runner the agent is down and
            # teardown done (jobs._stop waits for it).
            checkpoints.wait()
            (job_dir / "stopped").write_text(narrator.error or "stopped")
            return 143

        result = narrator.result
        if result is None and code == 0 and not narrator.error:
            # A provider without structured output: its output is the answer.
            result = "\n".join(narrator.plain).strip()
        error = narrator.error
        if code != 0 and not error:
            error = ("\n".join(narrator.plain[-20:]).strip()[:500]
                     or f"{argv[0]} exited {code}")

    if error:
        # The last one, so a failed run can be continued from where it ended.
        checkpoints.take(narrator, "error")
    else:
        # A finished run's checkpoint is dropped; just let one in flight end.
        checkpoints.wait()
    outcome = {"result": result, "steps": max(1, narrator.steps), "error": error,
               "costUsd": narrator.cost, "tokens": narrator.tokens}
    try:
        changes = narrator.recorder.changes(git_changes(cwd, start))
    except Exception:
        changes = None
    if changes:
        outcome["changes"] = changes
    (job_dir / "result.json").write_text(json.dumps(outcome))
    # Written last, and by rename, so the runner never sees a partial file.
    tmp = job_dir / "exit_code.tmp"
    tmp.write_text(str(code))
    os.replace(tmp, job_dir / "exit_code")
    return code


def _leave_suspended(job_dir: Path, limit: dict, talk: "suspend.ClaudeTalk",
                     narrator: Narrator, checkpoints: Checkpointer) -> None:
    """Leave what the run's next go needs. No teardown has run and nothing is
    reported ended; suspended.json is written last, so the runner reads the
    rest whole."""
    spent = talk.spent_at_end
    if spent:
        narrator.spend(spent["costUsd"], spent["tokens"])
    narrator.steps = int(narrator.before.get("steps") or 0) + len(talk.turns)
    checkpoints.take(narrator, "suspended")
    # The kill left them; nothing waits here now.
    for marker in job_dir.glob("waiting-*"):
        marker.unlink(missing_ok=True)
    suspend.write_owner_only(job_dir / suspend.SUSPENDED_FILE, {
        "version": suspend.VERSION, "url": limit.get("url"), "workspace": limit.get("workspace"),
        "attempt": limit.get("attempt"),
        "question": talk.question, "suspendedAt": time.time(),
        "before": {"steps": narrator.steps, "costUsd": narrator.cost, "tokens": narrator.tokens,
                   "changes": narrator.recorder.dump()}})


def _hand_on(work, cwd: str, narrator, code: int, job_dir: Path) -> None:
    """A plan step's work, left where the next step finds it: what the agent
    left uncommitted is committed (the run's changes count commits), and the
    branch of a run that ended well is pushed, once the person agrees where
    push_guard has to ask. A push that fails fails the run: the step would be
    marked done with work nobody else can get."""
    try:
        plan_work.commit_leftovers(cwd, work, narrator.say)
        if code == 0 and not narrator.error:
            if work.branch:
                held = push_guard.refusal([push_guard.Push(Path(cwd), [])], False, job_dir / "mcp.json")
                if held:
                    raise plan_work.WorkError(held)
            plan_work.push(cwd, work, narrator.say)
    except plan_work.WorkError as e:
        narrator.error = str(e)
        narrator.say(f"✗ {narrator.error}")
    except Exception as e:  # noqa: BLE001 - never lose the run's result to this
        narrator.say(f"⚙ couldn't hand on the step's work: {e or type(e).__name__}")


def _record_crash(job_dir: Path, error: str) -> None:
    """A run that died before its end still says how it ended, so the runner
    watching for exit_code never waits on it forever."""
    if (job_dir / "exit_code").exists():
        return
    (job_dir / "result.json").write_text(json.dumps(
        {"result": None, "steps": 1, "error": error, "costUsd": None, "tokens": None}))
    tmp = job_dir / "exit_code.tmp"
    tmp.write_text("1")
    os.replace(tmp, job_dir / "exit_code")


def main() -> None:
    job_dir = Path(sys.argv[1])
    try:
        code = run(job_dir)
    except BaseException as e:
        _record_crash(job_dir, f"the job's process failed: {type(e).__name__}: {e}"[:500])
        raise
    if code in (143, SUSPENDED):
        # Stopped, or to go on later: nobody is left to read the session.
        sys.exit(code)
    if os.environ.get("TMUX"):
        print(f"\n── job finished (exit {code}). This session closes in "
              f"{LINGER_SECONDS // 60} min; Ctrl-C to close it now.")
        try:
            time.sleep(LINGER_SECONDS)
        except KeyboardInterrupt:
            pass
    sys.exit(code)


if __name__ == "__main__":
    main()

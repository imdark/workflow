"""End a run on what its checks and searches said, not on the model saying "done".

Called by steer_hook: `record` after every tool call, `sent_back` when the
run is about to stop. It is sent back to work when

- it edited code (or passes a review) and a test, typecheck or lint command
  that failed has not passed since;
- it edited code in its checkout and no such command passed after the last
  edit;
- its answer passes code of other steps ("VERDICT: PASS") that no such
  command passed on in this run;
- its last tool call that changes something failed (once only);
- a search or fetch of a research run got nothing and nothing has answered it
  since (query_log.open_gaps).

After MAX_ROUNDS, counted over all of these, the stop is let through, and
`left_over` has what is still open for the run's result. "Not verified:
<why>" ends the first three sooner, but only once sent back and with no
check failing: that is for checks that can't run here. It does not end a
review that passes code unchecked. Such a run fails instead (`unbacked_pass`):
its plan would take the verdict and go on.

A check left running in the background counts when it ends, with the exit
code Claude Code gives it, not when it starts.

The rules are the cloud runner's (tools/agent-runner/src/verify-gate.ts and
query-log.ts); keep the two alike. There each loop counts its own rounds.
Here every hook is a process of its own, and two can run at once, so the
state is a file in the job directory, changed under a lock.
"""

import fcntl
import json
import os
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Optional

from workflow.deploy import query_log
from workflow.deploy.check_command import Check, checks_in, covers

FILE_NAME = "gate.json"
MAX_ROUNDS = 3
# Gaps named in one message; the rest are in the query log.
MAX_LISTED = 20

FILE_TOOLS = {"Edit", "MultiEdit", "Write", "NotebookEdit"}

# Files whose edits need no test run: prose, data and logs.
NOT_CODE = {"", ".md", ".mdx", ".markdown", ".txt", ".rst", ".csv", ".tsv", ".log",
            ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp"}

# Output that says a check failed though the command exited 0 (a pipe to `tail`).
FAILED_OUTPUT = re.compile(r"\bFAIL(ED)?\b|\berror TS\d+|\b[1-9]\d* (failed|failing)\b")

# Shell commands whose non-zero exit is an answer, not a failure (no match, no file).
LOOKUP_COMMAND = re.compile(
    r"\s*(rg|grep|egrep|fgrep|find|ls|test|\[|which|command -v"
    r"|git (grep|diff|log|show|status|ls-files|rev-parse|merge-base|cat-file))\b")

# MCP tools that write something, by the verb they start with.
WRITE_VERB = re.compile(
    r"(create|update|append|link|delete|file|write|upload|set|draw|reply|start|report|move|add"
    r"|remove|send|post)(_|$)")

# A tool that is a check itself: the automation's run_tests, typecheck, lint.
CHECK_TOOL = re.compile(r"__(run_tests|typecheck|lint|test)$")

NOT_VERIFIED = re.compile(r"\bnot verified\b\W*:", re.I)
VERDICT = re.compile(r"^\W*VERDICT:\s*(PASS|FAIL)\b", re.I | re.M)
# The check never ran: its tool isn't installed here.
NOT_INSTALLED = re.compile(r"\bcommand not found\b|\bexit code 127\b", re.I)

# How Claude Code tells of a background command that ended.
TASK_ID = re.compile(r"<task-id>([^<]+)</task-id>")
TASK_PASSED = re.compile(r"<status>completed</status>[\s\S]*\(exit code 0\)")
TASK_FAILED = re.compile(r"<status>failed</status>")

START = {
    "checkout": None,  # where an edit to code needs a check; None for a run without one
    "edited": False,  # whether the run changed code at all
    "edited_since_check": None,  # the last code file edited since a check last passed
    "failing": [],  # checks that failed and have not passed since
    "reviews": False,  # whether it is a plan step judging code of other steps
    "checked": False,  # whether any check passed in this run
    "background": {},  # checks still running, by task: {checks, output, edited}
    "last_failure": None,  # [tool, error] when the last call that matters failed
    "rounds": 0,  # times it was sent back
    "fixes": 0,  # of those, over its checks
    "searches": 0,  # and over its open gaps
}


def _short(text: str, limit: int = 200) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else f"{flat[:limit - 1]}…"


def _load(job_dir: Path) -> dict:
    try:
        state = json.loads((job_dir / FILE_NAME).read_text())
        state = {**START, **state}
        return {**state, "failing": [Check(*check) for check in state["failing"]]}
    except (OSError, ValueError, TypeError):
        return {**START, "failing": [], "background": {}}


@contextmanager
def _changing(job_dir: Path) -> Iterator[dict]:
    """The state, to change; saved when the block ends."""
    # Owner-only, as is the state: commands can hold what is private.
    lock = os.open(job_dir / "gate.lock", os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = _load(job_dir)
        before = json.dumps(state)
        yield state
        after = json.dumps(state)
        if after != before:
            # Swapped in whole: a hook killed mid-write must not lose the rest.
            draft = job_dir / f"{FILE_NAME}.tmp"
            fd = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w") as f:
                f.write(after)
            draft.replace(job_dir / FILE_NAME)
    finally:
        os.close(lock)


def start(job_dir: Path, workdir: Optional[Path], resumed: bool = False) -> None:
    """Ready the gate for a run that works in `workdir`. A run resumed after
    an interruption keeps its failing checks and the rounds it has used."""
    if not resumed:
        (job_dir / FILE_NAME).unlink(missing_ok=True)
    with _changing(job_dir) as state:
        # In the job directory itself there is no project to check, only scratch files.
        own = workdir is None or workdir.resolve() == job_dir.resolve()
        state["checkout"] = None if own else str(workdir)
        state["background"] = {}  # these ended with the process that started them


def reviews_code(job_dir: Path) -> None:
    """Note that this run judges code other steps wrote, so a PASS needs a check."""
    with _changing(job_dir) as state:
        state["reviews"] = True


def is_code(path: str) -> bool:
    return Path(path).suffix.lower() not in NOT_CODE


def _text(response: Any) -> str:
    """A tool's output as hooks get it: a string, a shell result or an MCP one."""
    if isinstance(response, dict) and ("stdout" in response or "stderr" in response):
        return f"{response.get('stdout') or ''}\n{response.get('stderr') or ''}"
    parts = response.get("content") if isinstance(response, dict) else response
    if isinstance(parts, list):
        return "\n".join(str(part.get("text") or "") for part in parts if isinstance(part, dict))
    return response if isinstance(response, str) else json.dumps(response)


def _command(tool_input: dict) -> str:
    return str(tool_input.get("command") or "")


def _checks_of(tool: str, tool_input: dict) -> list:
    if tool == "Bash":
        return checks_in(_command(tool_input))
    if not CHECK_TOOL.search(tool):
        return []
    values = [v for value in tool_input.values() for v in (value if isinstance(value, list) else [value])]
    return [Check(tool, [v for v in values if isinstance(v, str)], [], tool)]


def _code_file(tool_input: dict, checkout: Optional[str]) -> Optional[str]:
    """The path in the checkout of an edited file that needs a test run, else None."""
    path = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not checkout or not isinstance(path, str):
        return None
    root = Path(checkout).resolve()
    full = (root / path).resolve()
    if not full.is_relative_to(root) or not is_code(str(full)):
        return None
    return str(full.relative_to(root))


def _failure_counts(tool: str, tool_input: dict) -> bool:
    if tool == "Bash":
        return not LOOKUP_COMMAND.match(_command(tool_input))
    if tool in FILE_TOOLS:
        return True
    return tool.startswith("mcp__") and bool(WRITE_VERB.match(tool.split("__")[-1]))


def _drop_covered(state: dict, checks: list) -> None:
    state["failing"] = [old for old in state["failing"] if not any(covers(now, old) for now in checks)]


def _passed(state: dict, checks: list) -> None:
    _drop_covered(state, checks)
    state["edited_since_check"], state["checked"] = None, True


def _ended_tasks(transcript: str, tasks: dict) -> Iterator[tuple]:
    """(task, what was said of it) for each of `tasks` that has ended, in order.

    Claude Code queues a notice with the exit code for the model; the
    transcript has it whether the run was waiting or at work."""
    with open(transcript, "rb") as f:
        for line in f:
            if b"<task-notification>" not in line or b'"queue-operation"' not in line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue  # half written
            told = str(row.get("content") or "") if row.get("type") == "queue-operation" else ""
            task = TASK_ID.search(told)
            if task and task[1] in tasks:
                yield task[1], told


def _settle(state: dict, transcript: Any) -> None:
    """Count the background checks that have ended since the last hook."""
    if not state["background"] or not isinstance(transcript, str):
        return
    try:
        ended = dict(_ended_tasks(transcript, state["background"]))
    except OSError:
        return
    for task, told in ended.items():
        run = state["background"].pop(task)
        checks = [Check(*check) for check in run["checks"]]
        try:
            printed = Path(run["output"] or "").read_text(errors="replace")
        except OSError:
            printed = ""
        passed = TASK_PASSED.search(told)
        if (passed and FAILED_OUTPUT.search(printed)) or (
                TASK_FAILED.search(told) and not NOT_INSTALLED.search(told)):
            _drop_covered(state, checks)
            state["failing"] += checks
        elif passed and not run["edited"]:
            _passed(state, checks)


def _succeeded(state: dict, tool: str, tool_input: dict, response: Any, helper: bool) -> None:
    checks = _checks_of(tool, tool_input)
    task = response.get("backgroundTaskId") if isinstance(response, dict) else None
    if tool in FILE_TOOLS:
        edited = _code_file(tool_input, state["checkout"])
        if edited:
            state["edited_since_check"], state["edited"] = edited, True
            for run in state["background"].values():
                run["edited"] = True  # it may have read the code before this edit
    elif checks and task:
        state["background"][task] = {"checks": checks, "edited": False,
                                     "output": response.get("backgroundOutputPath")}
    elif checks and FAILED_OUTPUT.search(_text(response)):
        _drop_covered(state, checks)
        state["failing"] += checks
    elif checks:
        _passed(state, checks)
    # A subagent's calls don't say how the main run's last step went.
    if not helper:
        state["last_failure"] = None


def _failed(state: dict, tool: str, tool_input: dict, error: str, helper: bool) -> None:
    checks = _checks_of(tool, tool_input)
    if checks and not NOT_INSTALLED.search(error):
        _drop_covered(state, checks)
        state["failing"] += checks
        if state["edited"]:
            # Said once, as the failing check.
            if not helper:
                state["last_failure"] = None
            return
    if helper:
        return
    if not _failure_counts(tool, tool_input):
        state["last_failure"] = None
    elif not error.startswith("Stop:"):  # stopped from NotesGraph: not the model's to fix
        state["last_failure"] = [tool, error]


def record(job_dir: Path, hook_input: dict) -> None:
    """Note what a tool call in a hook's input edited or checked."""
    event, tool = hook_input.get("hook_event_name"), str(hook_input.get("tool_name") or "")
    tool_input = hook_input.get("tool_input")
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    helper = bool(hook_input.get("agent_id"))
    if not tool or hook_input.get("is_interrupt"):
        return
    with _changing(job_dir) as state:
        _settle(state, hook_input.get("transcript_path"))
        if event == "PostToolUse":
            _succeeded(state, tool, tool_input, hook_input.get("tool_response"), helper)
        elif event == "PostToolUseFailure":
            _failed(state, tool, tool_input, str(hook_input.get("error") or ""), helper)


def _passes_review(answer: str) -> bool:
    """A plan's check step passing the work: its last verdict, as the server reads it."""
    verdicts = VERDICT.findall(answer)
    return bool(verdicts) and verdicts[-1].upper() == "PASS"


def _unbacked(state: dict, answer: str) -> bool:
    """Whether `answer` passes code no check of this run has passed on."""
    return state["reviews"] and not state["checked"] and _passes_review(answer)


def _red(state: dict, answer: str) -> list:
    """Failing checks that count: the run's own once it changed code, and a
    reviewer's when it passes the work. A run that only reports on failing
    tests has done its job."""
    return state["failing"] if state["edited"] or _passes_review(answer) else []


def _problems(state: dict, answer: str) -> str:
    """What is unchecked right now; "" when nothing is."""
    found = [f"`{_short(check.command)}` failed and has not passed since" for check in _red(state, answer)]
    if state["edited_since_check"]:
        found.append(f"you edited {state['edited_since_check']} and no test, typecheck or lint "
                     "command has passed since your last code edit")
    if _unbacked(state, answer):
        found.append("your verdict is PASS but no test, typecheck or lint command has passed in this run")
    if state["last_failure"]:
        tool, error = state["last_failure"]
        found.append(f"your last {tool} call failed ({_short(error)})")
    return "; ".join(found)


def _fix_note(state: dict, answer: str) -> str:
    """What to send the run back with over its checks; "" to let it stop."""
    problems, red, unbacked = _problems(state, answer), _red(state, answer), _unbacked(state, answer)
    cap = MAX_ROUNDS if red or unbacked or state["edited_since_check"] else 1
    cannot_check = not red and not unbacked and state["fixes"] > 0 and NOT_VERIFIED.search(answer)
    if not problems or state["fixes"] >= cap or cannot_check:
        return ""
    if red:
        return (f"{problems}. Fix the cause and run the failed command again, the same way: another "
                "check passing does not count for it. Do not weaken or skip a test to get there. If "
                "you cannot fix it, your answer must say what still fails.")
    if unbacked:
        return (f"{problems}. Run the checks for this work yourself and wait for them to end. If one "
                "fails because of the work, the verdict is FAIL. If none can run here, do not pass the "
                "work: say why.")
    return (f"{problems}. Run the tests or typecheck for what you changed and fix what fails, or retry "
            "the failed step. If it can't be checked here, say so plainly in your answer "
            '("Not verified: <why>") and stop.')


def _gaps_note(job_dir: Path) -> str:
    """What to send the run back with over its searches; "" when none is open."""
    gaps = query_log.open_gaps(query_log.read(job_dir), query_log.closed(job_dir))
    if not gaps:
        return ""
    listed = [f"- {n}. {query_log.describe(lookup)}" for n, lookup in gaps[:MAX_LISTED]]
    if len(gaps) > MAX_LISTED:
        listed.append(f"- and {len(gaps) - MAX_LISTED} more in the query log")
    return ("these lookups got nothing and are still open:\n" + "\n".join(listed) + "\n"
            "Try each again with other words, another source or another copy of the page. When a "
            "later lookup answered one, close it: call mcp__run__query_log with closed: "
            "[{gap, by}], the two numbers from the log. Then bring the findings and the gap ledger "
            "up to date. Do not close a gap with a lookup that does not answer it: a gap left open "
            "is reported, not a failure.")


def sent_back(job_dir: Path, hook_input: dict) -> str:
    """Why a run about to stop has to go on; "" to let it end. Uses up a round."""
    # Paused for background work or helpers, not done.
    if hook_input.get("background_tasks"):
        return ""
    answer = str(hook_input.get("last_assistant_message") or "")
    with _changing(job_dir) as state:
        _settle(state, hook_input.get("transcript_path"))
        if state["rounds"] >= MAX_ROUNDS:
            return ""
        fix, gaps = _fix_note(state, answer), _gaps_note(job_dir)
        if not fix and not gaps:
            return ""
        state["rounds"] += 1
        state["fixes"] += bool(fix)
        state["searches"] += bool(gaps)
        notes = "\n\nAlso, ".join(note for note in (fix, gaps) if note)
        # Only its last message is the run's result.
        return (f"Before you stop (round {state['rounds']} of {MAX_ROUNDS}): {notes}\n\n"
                "Then give your full answer again.")


def unbacked_pass(job_dir: Path, answer: str) -> str:
    """What is wrong with a review that ended passing code it never checked; "" when nothing is."""
    state = _load(job_dir)
    return _problems(state, answer) if _unbacked(state, answer) else ""


def left_over(job_dir: Path, answer: str) -> list:
    """What a run that ended leaves open, as (label, text): put with its result.

    Worked out from the state, not noted at the last stop, so a stop hook
    that never got to run leaves nothing unsaid."""
    state, left = _load(job_dir), []
    gaps = query_log.open_gaps(query_log.read(job_dir), query_log.closed(job_dir))
    if gaps:
        rounds = state["searches"]
        after = f" after {rounds} more round{'' if rounds == 1 else 's'} of searching" if rounds else ""
        what = "1 search or fetch" if len(gaps) == 1 else f"{len(gaps)} searches or fetches"
        left.append(("Open gaps", f"{what} still unanswered{after} (see {query_log.ARTIFACT_NAME})"))
    problems = _problems(state, answer)
    if problems:
        left.append(("Not verified", problems))
    return left

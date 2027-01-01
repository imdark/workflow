"""Paid tools: a run's first call of a profile tool tagged `paid` is put to the
person with what it is expected to cost, and their answer goes in the run's
decision log.

`paid` is {usdPerMin, minutes}: the provider's price for a minute of input,
and a command that prints how many minutes the call would be billed for. The
cloud runner (notes-graph tools/agent-runner/src/paid.ts) does the same and
words it the same.

The yeses are kept in memory, not in the job directory, where the agent could
write one itself. An interrupted run that is resumed therefore asks again.
"""

import json
import re
import sys
import threading
from concurrent.futures import Future, wait
from typing import Callable, Optional

from workflow.deploy.agent_mcp import MAX_DETAIL, JobCancelled, Questions
from workflow.net import NETWORK_ERRORS

# How often a call waiting on another's answer sends its own heartbeat.
WAIT_SECONDS = 1.0

# Runs a tool's `minutes` command: (command) -> (ok, output).
CountMinutes = Callable[[str], tuple]
Heartbeat = Optional[Callable[[], None]]


def is_paid(spec: dict) -> bool:
    """Whether a tool is tagged as costing money. A malformed tag counts:
    the gate then refuses the call rather than letting it spend unasked."""
    return spec.get("paid") not in (None, False)


def estimate_line(minutes: float, usd_per_min: float) -> str:
    """"about $0.10 (30.0 min at $0.20/hour)" """
    amount = minutes * usd_per_min
    usd = "under $0.01" if amount < 0.01 else f"about ${amount:.2f}"
    return f"{usd} ({minutes:.1f} min at ${usd_per_min * 60:.2f}/hour)"


def parse_minutes(output: str) -> Optional[float]:
    """The minutes a command printed, on its last line; None for anything else."""
    last = output.strip().split("\n")[-1].strip()
    return float(last) if re.fullmatch(r"[0-9]+(\.[0-9]+)?", last) else None


class PaidGate:
    """One per run: a yes covers that tool for the rest of the run."""

    def __init__(self, questions: Questions):
        self.questions = questions
        self._approved: set = set()
        # Calls made while the first one waits share its answer.
        self._waiting: dict = {}
        self._lock = threading.Lock()

    def check(self, spec: dict, args: dict, count: CountMinutes,
              heartbeat: Heartbeat = None) -> Optional[str]:
        """None when the call may go on, else what to tell the agent."""
        name = spec["name"]
        while True:
            with self._lock:
                if name in self._approved:
                    return None
                first = self._waiting.get(name)
                if first is None:
                    mine = self._waiting[name] = Future()
                    break
            refusal = self._wait(first, heartbeat)
            if refusal is not None:
                return refusal
            # Either a yes, or the first call was free, which says nothing
            # about this one: look again.
        try:
            refusal = self._ask(spec, args, count, heartbeat)
        except BaseException as e:
            self._settle(name)
            mine.set_exception(e)
            raise
        self._settle(name)
        mine.set_result(refusal)
        return refusal

    def _settle(self, name: str) -> None:
        with self._lock:
            del self._waiting[name]

    @staticmethod
    def _wait(first: Future, heartbeat: Heartbeat) -> Optional[str]:
        while not wait([first], timeout=WAIT_SECONDS).done:
            if heartbeat:
                heartbeat()
        return first.result()

    def _ask(self, spec: dict, args: dict, count: CountMinutes,
             heartbeat: Heartbeat) -> Optional[str]:
        name, paid = spec["name"], spec["paid"]
        try:
            usd_per_min, command = float(paid["usdPerMin"]), str(paid["minutes"])
        except (KeyError, TypeError, ValueError):
            return f"Not run: {name} costs money and its profile does not say how much."
        ok, output = count(command)
        minutes = parse_minutes(output) if ok else None
        if minutes is None:
            return f"Not run: could not work out what {name} would cost.\n{output.strip()}"
        # Nothing billable (every clip cached): free, and no yes for later calls.
        if minutes == 0:
            return None

        estimate = estimate_line(minutes, usd_per_min)
        # `description` is what the question card and the phone lead with.
        detail = json.dumps({
            **args,
            "description": f"First paid use of {name} in this run: {estimate}. "
                           "A yes covers its later calls in this run too.",
        }, ensure_ascii=False)
        try:
            answer = self.questions.ask("permission", f"Allow mcp__automation__{name}?",
                                        detail[:MAX_DETAIL], heartbeat=heartbeat)
        except JobCancelled as e:
            return f"Stop: {e}. Do not continue the task."
        except (*NETWORK_ERRORS, KeyError, ValueError) as e:
            return f"Not run: could not ask about the cost ({e})."

        allowed = answer.get("allowed") is True
        note = (answer.get("answer") or "").strip()
        said = "approved" if allowed else "denied"
        try:
            self.questions.log_decision(
                f"{'Use' if allowed else 'Do not use'} the paid tool {name}: {estimate}",
                f"Its first paid call in this run was put to the user, who {said} it"
                + (f": {note}" if note else ""),
                f"Estimate: {minutes:.1f} billable minutes at ${usd_per_min:.5f} a minute")
        except (*NETWORK_ERRORS, ValueError) as e:
            # The answer stands whether or not the log could be written.
            print(f"Could not log the paid-tool decision: {e}", file=sys.stderr)
        if allowed:
            with self._lock:
                self._approved.add(name)
            return None
        return (f"Not run: the user denied paying for {name} ({estimate})."
                + (f" They said: {note}" if note else ""))

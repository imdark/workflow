"""What a check's output says of how it went, for when its exit code doesn't.

`pytest | tail -3` exits with tail's code. Then only the summary the check
prints tells: nothing is taken as a pass without one.
"""

import re

from workflow.deploy.check_command import Check

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
# The counts before one in a summary line: "3 passed, 1 skipped, ".
# One way to match each: a long list of counts would otherwise take forever.
COUNTS = r"^[= \t]*(?:\d+ [a-z]+[ \t]*[,|][ \t]*)*"

# A count of failures, as the summary of a whole run gives it.
FAILED_TESTS = re.compile("|".join([
    COUNTS + r"[1-9]\d* (?:failed|failing|failures?|fail|errors?)\b(?:\s*$|\s*[,|=]|\s+in\b|\s+\()",
    r"^[ \t]*(?:Test Suites|Test Files|Tests)[: ].*\b[1-9]\d* failed\b", r"^INTERNALERROR",
    r"^[ \t]*Errors:?\s+[1-9]\d* errors?\b",
    r"^[ \t]*\d+ examples?, [1-9]\d* failures?\b",
    r"\bInterrupted: [1-9]\d* errors?\b",
    r"^FAILED \((?:failures|errors)=", r"^test result: FAILED", r"^FAILURES!$",
    r"^(?:#|ℹ) fail [1-9]", r"\*\* TEST FAILED \*\*", r"^BUILD (?:FAILED|FAILURE)", r"^Failed!  - ",
    r"\bwith [1-9]\d* failures?\b",
]), re.M)
# Looser: one test's line, which a passing run may also print as text.
FAILED_TEST_LINE = re.compile(
    r"^[ \t]*(?:--- )?FAIL(?:ED)?\b|^\S+::.* FAILED\b|^.* (?:\.{3} )?(?:FAIL|FAILED|ERROR)\s*$"
    r"|^error(?:\[E\d+\])?: ", re.M)
FAILED_LINT = re.compile("|".join([
    r"\berror TS\d+", r"^Found [1-9]\d* errors?\b(?!.*\b0 remaining)", r"✖ \d+ problems? \([1-9]\d* errors?",
    r"^[ \t]*[1-9]\d* errors?, \d+ warnings?\b", r"^Found \d+ warnings? and [1-9]\d* errors?\b",
    r"\bfound [1-9]\d* errors?\b", r"^error(?:\[E\d+\])?: ", r"^[1-9]\d* files? would be reformatted",
    r"^BUILD (?:FAILED|FAILURE)",
]), re.M)

PASSED_TESTS = re.compile("|".join([
    COUNTS + r"[1-9]\d* (?:passed|passing|pass)\b",
    # jest and vitest: the line for the files. The one for the tests stands
    # below it, and says nothing of a file that failed to load.
    r"^[ \t]*(?:Test Suites|Test Files)[: ][ \t]*(?:\d+ [a-z]+[ \t]*[,|][ \t]*)*[1-9]\d* passed\b",
    r"^[ \t]*[1-9]\d* tests? passed\b",
    r"^ok \| [1-9]\d* passed",
    r"^Ran [1-9]\d* tests? in .*\n+OK\b", r"^OK \([1-9]\d* tests?", r"^(?:#|ℹ) pass [1-9]",
    r"^[ \t]*[1-9]\d* examples?, 0 failures", r"\bExecuted [1-9]\d* tests?, with 0 failures",
    r"\bTest run with [1-9]\d* tests? passed", r"\*\* TEST SUCCEEDED \*\*", r"^BUILD SUCCESS", r"^Passed!  - ",
    r"^[ \t]*congratulations :\)",
]), re.M)
PASSED_LINT = re.compile("|".join([
    r"^All checks passed!", r"^Found \d+ errors? \(\d+ fixed, 0 remaining\)", r"^Success: no issues found",
    r"^0 errors, ", r"^Checked \d+ files? in .*\. (?:No fixes applied|Fixed \d+ files?)\.",
    r"^Found \d+ warnings? and 0 errors", r"\bfound 0 errors\b", r"^Found 0 errors\b",
    r"^[1-9]\d* files? already formatted", r"^[ \t]*Finished (?:`?\w+`?) .*\btarget", r"^BUILD SUCCESS",
    r"^Build succeeded",
]), re.M)

TESTS = re.compile(r"(pytest|unittest|tox|nox|jest|vitest|mocha|ava|phpunit|rspec|playwright|cypress|node --test"
                   r"|(cargo|go|swift|dotnet|deno|bun|xcodebuild|mvn|make|gradle) (test|nextest)|tests?\b.* script"
                   r"|.*run-tests?)\b", re.I)
LINTS = re.compile(r"(ruff|mypy|pyright|eslint|oxlint|biome|tsc|vue-tsc|svelte-check|py_compile"
                   r"|(cargo|go|swift|dotnet|deno) \w+|make lint|(lint|type-?check)\S* script"
                   r"|.*(lint\.sh|typecheck|check-syntax))", re.I)
# These report on each package by itself: one that passed is no word on the rest.
MANY_RUNS = re.compile(r"^(go|cargo) (test|nextest)\b| in every workspace\b")

# A shell's own word on a `cd` that failed.
CD_FAILED = re.compile(r"^(?:\S+:[ \t]*)?(?:line \d+: )?cd:(?:\d+:)? .*(?:no such file or directory|not a directory)",
                       re.I | re.M)

# The check never ran: its program, script or target isn't here.
NEVER_RAN = re.compile("|".join([
    r"\Aexit code 127\b", r"\bexit code 127</summary>", CD_FAILED.pattern,
    r"^\S*python[\d.]*(?:\.exe)?: No module named \S+$", r"\bFailed to spawn: ",
    r"\bMissing script: ", r"^error Command \"[^\"]+\" not found", r"^Usage Error: Couldn't find a script",
    r"\bno tests ran\b", r"^No tests? (?:files? )?found", r"^Ran 0 tests", r"\bcould not determine executable",
]), re.I | re.M)


def plain(text: str) -> str:
    return ANSI.sub("", text).replace("\r\n", "\n")


def _shows(patterns: tuple, text: str) -> bool:
    return any(pattern.search(text) for pattern in patterns)


def _family(kind: str) -> tuple:
    """(what says it failed, what says it passed) for a kind of check."""
    if TESTS.match(kind):
        return (FAILED_TESTS,), (PASSED_TESTS,)
    if LINTS.match(kind):
        return (FAILED_LINT,), (PASSED_LINT,)
    return (FAILED_TESTS, FAILED_LINT), (PASSED_TESTS, PASSED_LINT)


def verdicts(checks: list, succeeded: bool, text: str) -> list:
    """How each check of one call went, as (check, verdict): "passed",
    "failed", "never ran" when it couldn't start or had nothing to check, or
    "hidden" when neither the exit code nor the output says."""
    text = plain(text)
    return [(check, _verdict(check, checks, succeeded, text)) for check in checks]


def _verdict(check: Check, checks: list, succeeded: bool, text: str) -> str:
    failure, success = _family(check.kind)
    alike = sum(_family(other.kind) == (failure, success) for other in checks)
    summaries = sum(len(pattern.findall(text)) for pattern in success)
    shows_failure = _shows(failure, text)
    # Each run prints one summary: with fewer than there were runs, one is missing.
    shows_pass = not shows_failure and summaries >= alike and not MANY_RUNS.search(check.kind)
    never_ran = bool(NEVER_RAN.search(text))

    printed = re.findall(check.prints, text, re.M) if check.prints else []
    if printed:
        code = int(printed[-1])
        return "passed" if code == 0 else "never ran" if code == 127 else "failed"
    if succeeded and check.passes:
        if FAILED_TESTS in failure and FAILED_TESTS.search(text):
            return "failed"  # a script that hid its own failure
        return "never ran" if never_ran and not summaries else "passed"
    if not succeeded and check.fails:
        if never_ran and not shows_failure:
            return "never ran"
        if not shows_failure and any(
                _shows(_family(other.kind)[0], text) for other in checks if other is not check):
            # Another on the line is what failed: this passed before it, or was never reached.
            return "passed" if shows_pass else "never ran"
        return "failed"
    if shows_failure:
        return "failed"
    if shows_pass:
        return "passed"
    return "failed" if FAILED_TEST_LINE.search(text) and FAILED_TESTS in failure else "hidden"

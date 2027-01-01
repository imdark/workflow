"""When a run that says it is done is sent back (workflow/deploy/loop_gate.py).

Mostly the cloud runner's tests (notes-graph tools/agent-runner/src/__tests__/
verify-gate.spec.ts and the research loop in query-log.spec.ts), so the two
stay alike. Whole runs are in test_query_log.py."""

import io
import json
import stat
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from workflow.deploy import agent_mcp, loop_gate, query_log, steer_hook
from workflow.deploy.check_command import checks_in, covers

ROOT = Path(__file__).parent.parent
GREEN = {"stdout": " Test Files  1 passed (1)\n      Tests  3 passed (3)"}


class Gate:
    """A run's hooks, called as Claude Code calls them."""

    def __init__(self, job_dir, checkout):
        self.job_dir, self.checkout = job_dir, checkout
        loop_gate.start(job_dir, checkout)
        self.edit = {"file_path": str(checkout / "src" / "a.py")}

    def fire(self, event, **fields):
        out = io.StringIO()
        sent = json.dumps({"hook_event_name": event, **fields})
        assert steer_hook.main([str(self.job_dir / "mcp.json")], io.StringIO(sent), out) == 0
        if fields.get("tool_name"):
            query_log.main([str(self.job_dir)], io.StringIO(sent))
        return json.loads(out.getvalue() or "{}")

    def ok(self, tool, tool_input, response="", **more):
        self.fire("PostToolUse", tool_name=tool, tool_input=tool_input, tool_response=response, **more)

    def fail(self, tool, tool_input, error="Exit code 1", **more):
        said = self.fire("PostToolUseFailure", tool_name=tool, tool_input=tool_input, error=error, **more)
        assert said == {}

    def search(self, query, hits):
        self.ok("WebSearch", {"query": query}, {"results": [{"content": [{}] * hits}]})

    def stop(self, answer="Done: the feature is built and tested.", **more):
        """Why it was sent back; "" when it may end."""
        said = self.fire("Stop", last_assistant_message=answer, **more)
        assert said == {} or said["decision"] == "block"
        return said.get("reason", "")

    def left(self, answer="Done."):
        return dict(loop_gate.left_over(self.job_dir, answer))

    def state(self):
        return json.loads((self.job_dir / loop_gate.FILE_NAME).read_text())


@pytest.fixture
def gate(tmp_path, monkeypatch):
    monkeypatch.setattr(steer_hook, "questions_for", lambda path: None)
    for name in ("job", "repo"):
        (tmp_path / name).mkdir()
    return Gate(tmp_path / "job", tmp_path / "repo")


# What a command checks

@pytest.mark.parametrize("command, kinds", [
    ("npx vitest run tools/agent-runner", ["vitest"]),
    ("scripts/typecheck.sh --changed packages/x", ["scripts/typecheck.sh"]),
    ("scripts/lint.sh --fix packages/x", ["scripts/lint.sh"]),
    ("CI=1 yarn test", ["test script"]),
    ("cargo test -p y-octo", ["cargo test"]),
    ("/x/.venv/bin/python -m pytest -q tests && ruff check .", ["pytest", "ruff"]),
    ("git status", []),
    ('rg -n "jest|vitest" src', []),
    ('git commit -m "fix vitest; yarn test"', []),
    ("cat > a.sh <<'EOF'\nyarn test\nEOF", []),
    ("yarn dev & yarn test", ["test script"]),
    ("tsc; yarn test && yarn lint & mypy .", ["tsc", "mypy"]),
    ("yarn test |& tail -5", ["test script"]),
    ("cat > a.py <<'EOF'\nit's\nEOF\npytest -q", ["pytest"]),
    ("# don't\npytest", ["pytest"]),
    ("yarn workspace a test", ["test script in a"]),
    ("pnpm --filter a test", ["test script in a"]),
    ("npm --prefix a test", ["test script"]),
    ("docker exec app pytest", ["pytest in app"]),
    ("OUT=$(pytest -q)", ["pytest"]),
    ("timeout 60 uv run pytest", ["pytest"]),
    ("pip install pytest ruff", []),
    ("ruff --version && pytest --help", []),
    ("pytest --collect-only -q", []),
    ("# run pytest later\nls", []),
    ("sort pytest.log; which pytest", []),
    ("chmod +x scripts/typecheck.sh", []),
])
def test_a_check_is_a_command_that_runs_one_not_one_that_names_it(command, kinds):
    assert [check.kind for check in checks_in(command)] == kinds


@pytest.mark.parametrize("red, green, covered", [
    ("npx vitest run a.ts 2>&1 | tail -5", "npx vitest run a.ts", True),
    ("npx vitest run src/a.ts", "npx vitest run src", True),
    ("pytest t/a.py::test_x", "pytest t/a.py", True),
    ("npx vitest run a.ts b.ts", "npx vitest run a.ts", False),
    ("npx vitest run", "npx vitest run a.ts", False),
    ("npx vitest run a.ts", "npx vitest run a.ts -t one", False),
    ("npx vitest run a.ts -t one", "npx vitest run a.ts", True),
    ("yarn test", "yarn lint", False),
    ("pytest tests", "pytest tests --ignore=tests/test_bad.py", False),
    ("pytest tests", "pytest tests --deselect tests/test_bad.py::x", False),
    ("pytest tests", "pytest tests --lf", False),
    ("cd a && yarn test", "cd b && yarn test", False),
    ("cd a && yarn test", "yarn --cwd a test", True),
    ("yarn workspace a test", "yarn workspace b test", False),
    ("cd tests && pytest test_a.py", "pytest tests", True),
    ("tsc -p a", "tsc -p b", False),
    ("python -m pytest tests", "uv run pytest tests", True),
    ("pytest tests/a.py", ".venv/bin/python -m pytest tests/a.py", True),
    ("pytest -n 4 tests", "pytest tests", True),
    ("pytest tests/a.py", "pytest -n auto --tb short", True),
    ("npm test", "yarn test", True),
    ("npx jest", "npx jest --bail src/a.ts", False),
    ("npx eslint .", "npx eslint --color src", False),
])
def test_a_failed_check_is_covered_by_the_same_one_as_wide_or_wider(red, green, covered):
    assert covers(checks_in(green)[0], checks_in(red)[0]) is covered


# The fix loop

def test_a_run_that_edited_no_code_may_stop(gate):
    gate.ok("Read", gate.edit)
    gate.ok("Edit", {"file_path": str(gate.checkout / "notes.md")})
    gate.ok("Write", {"file_path": str(gate.checkout.parent / "scratch.py")})
    assert gate.stop() == "" and gate.left() == {}


def test_a_failed_test_is_not_made_good_by_another_check_passing(gate):
    gate.ok("Edit", gate.edit)
    gate.fail("Bash", {"command": "npx vitest run src/a.spec.ts 2>&1"})
    gate.ok("Bash", {"command": "scripts/typecheck.sh packages/x"})
    gate.ok("Bash", {"command": "npx vitest run src/b.spec.ts"}, GREEN)
    assert "npx vitest run src/a.spec.ts" in gate.stop("Done, all tests pass.")
    # The whole suite passing covers the file that failed.
    gate.ok("Bash", {"command": "npx vitest run | tail -5"}, GREEN)
    assert gate.stop() == "" and gate.left() == {}


def test_a_red_run_is_sent_back_three_times_whatever_it_says_then_ends(gate):
    gate.ok("Edit", gate.edit)
    gate.fail("Bash", {"command": "yarn test"})
    for n, answer in enumerate(("Done.", "Not verified: flaky.", "I could not test it."), 1):
        assert f"round {n} of 3" in gate.stop(answer)
    assert gate.stop() == "" and gate.stop() == ""
    assert "`yarn test` failed" in gate.left()["Not verified"]


def test_checks_that_pass_after_a_send_back_end_the_loop(gate):
    gate.ok("Edit", gate.edit)
    gate.fail("Bash", {"command": "yarn test"})
    assert gate.stop()
    gate.ok("Edit", gate.edit)
    gate.ok("Bash", {"command": "yarn test"}, GREEN)
    assert gate.stop() == "" and gate.left() == {}


def test_a_reviewer_may_report_a_failing_test_but_not_pass_the_work_on_it(gate):
    gate.fail("Bash", {"command": "yarn test"})
    gate.ok("Read", gate.edit)
    assert gate.stop("It breaks.\n\nVERDICT: FAIL") == ""
    assert "yarn test" in gate.stop("Looks good.\n\nVERDICT: PASS")


PASS = "Looks good.\n\nVERDICT: PASS"


@pytest.fixture
def review(gate):
    """The gate of a plan step that reads code merged in for it."""
    loop_gate.reviews_code(gate.job_dir)
    return gate


def test_a_review_passing_code_it_never_saw_a_check_pass_on_is_sent_back_each_time(review):
    review.ok("Read", review.edit)
    for n, answer in enumerate((PASS, f"Not verified: no docker here.\n\n{PASS}", PASS), 1):
        said = review.stop(answer)
        assert f"round {n} of 3" in said
        assert "your verdict is PASS but no test, typecheck or lint command has passed in this run" in said
    assert review.stop(PASS) == ""
    assert "your verdict is PASS" in loop_gate.unbacked_pass(review.job_dir, PASS)
    assert loop_gate.unbacked_pass(review.job_dir, "VERDICT: FAIL") == ""


def test_a_review_may_pass_the_code_once_a_check_of_its_own_passed(review):
    run = Background(review, "yarn test")
    assert "your verdict is PASS" in run.stop(PASS)
    run.ends("completed", "completed (exit code 0)", "12 passed")
    assert run.stop(PASS) == "" and loop_gate.unbacked_pass(review.job_dir, PASS) == ""


def test_a_check_that_passed_before_the_review_was_interrupted_still_counts(review):
    review.ok("Bash", {"command": "pytest"}, GREEN)
    loop_gate.start(review.job_dir, review.checkout, resumed=True)
    assert review.stop(PASS) == "" and review.state()["reviews"]


def test_a_reviews_last_verdict_is_the_one_that_counts_as_the_server_reads_it(review):
    was_passed = "The last review said:\nVERDICT: PASS\n\nIt breaks now.\n\nVERDICT: FAIL"
    assert review.stop(was_passed) == ""
    review.fail("Bash", {"command": "yarn test"})
    review.ok("Read", review.edit)
    assert review.stop(was_passed) == ""
    assert "yarn test" in review.stop("I first wrote VERDICT: FAIL.\nVERDICT: FAIL\n\nVERDICT: PASS")


def test_a_run_that_is_no_review_of_code_may_pass_without_a_check(gate):
    assert gate.stop(PASS) == "" and loop_gate.unbacked_pass(gate.job_dir, PASS) == ""


def test_code_edited_since_the_last_passing_check_is_sent_back_then_marked(gate):
    gate.ok("Bash", {"command": "pytest"}, GREEN)
    gate.ok("Edit", gate.edit)
    for _ in range(3):
        assert "you edited src/a.py" in gate.stop()
    assert gate.stop() == "" and "src/a.py" in gate.left()["Not verified"]


@pytest.mark.parametrize("response", [
    {"stdout": " FAIL  src/a.spec.ts\n Tests  1 failed | 4 passed"},
    [{"type": "text", "text": "exit code 0\nFAILED tests/test_a.py"}],
    "2 failed, 3 passed",
])
def test_a_check_that_printed_failures_did_not_pass(gate, response):
    gate.ok("Edit", gate.edit)
    gate.ok("Bash", {"command": "pytest 2>&1 | tail -5"}, response)
    assert "failed and has not passed" in gate.stop()


PLAINLY = "did not count"


@pytest.mark.parametrize("command, printed", [
    ("pytest -q 2>&1 | tail -3", "!!! Interrupted: 1 error during collection !!!\n1 error in 0.10s"),
    ("pytest 2>&1 | tail -3", "=== 12 passed, 2 errors in 0.10s ==="),
    ("mypy . | tail -5", "Found 3 errors in 1 file (checked 9 source files)"),
    ("ruff check . || true", "Found 3 errors."),
    ("npx eslint . | tail", "✖ 3 problems (3 errors, 0 warnings)"),
    ("cargo check 2>&1 | tail", "error: could not compile `x` (bin \"x\") due to 1 previous error"),
    ("npx vitest run | tail -4", " Tests  9 passed (9)\n Errors  1 error"),
    ('pytest > o.txt 2>&1; echo "exit=$?"', "exit=1"),
])
def test_a_check_whose_exit_code_is_hidden_failed_if_its_output_says_so(gate, command, printed):
    gate.ok("Edit", gate.edit)
    gate.ok("Bash", {"command": command}, {"stdout": printed})
    assert "failed and has not passed since" in gate.stop()


@pytest.mark.parametrize("command, printed", [
    ("pytest -q | tail -3", ""),
    ("pytest -q | tail -3", "zsh: command not found: pytest"),
    ("pytest -q | tail -3", "no tests ran in 0.01s"),
    ("go build ./... ; true", "./a.go:3:2: undefined: x"),
    ("npx tsc --noEmit\nls", "src"),
    ("pytest || echo bad", "bad"),
    ("npx jest | tail -3", "Tests:       9 passed, 9 total\nSnapshots:   0 total\nTime:        1 s"),
    ("go test ./... | head -1", "ok  \tx/a\t0.1s"),
    ("pytest && echo good || echo bad", "bad"),
])
def test_a_check_that_shows_no_result_did_not_pass_and_is_to_be_run_plainly(gate, command, printed):
    gate.ok("Edit", gate.edit)
    gate.ok("Bash", {"command": command}, {"stdout": printed})
    said = gate.stop()
    assert "you edited src/a.py" in said and "has not passed since" not in said
    assert PLAINLY in said and "on its own" in said
    gate.ok("Bash", {"command": "pytest"})
    assert gate.stop() == "" and gate.left() == {}


@pytest.mark.parametrize("command, printed", [
    ("pytest -q 2>&1 | tail -3", "........ [100%]\n12 passed in 0.10s"),
    ("pytest > o.txt 2>&1; tail -3 o.txt", "=== 12 passed, 1 warning in 0.10s ==="),
    ("npx vitest run | tail -4", "\x1b[32m Test Files  2 passed (2)\n      Tests  9 passed (9)\x1b[0m"),
    ("ruff check . | tail -1", "All checks passed!"),
    ('npx tsc --noEmit; echo "exit: $?"', "exit: 0"),
    ("set -o pipefail; npx tsc | tail", ""),
    ("cd x && pytest", ""),
    ("cd x; pytest", ""),
    ("pytest || exit 1", ""),
    ("(pytest)", ""),
    ("set -- ''; pytest", ""),
    ("pytest | tail -2", "logs/x.py::test_it prints FAIL\n3 passed in 0.1s"),
])
def test_a_pass_the_exit_code_or_the_output_shows_counts(gate, command, printed):
    gate.ok("Edit", gate.edit)
    gate.ok("Bash", {"command": command}, {"stdout": printed})
    assert gate.stop() == ""


def test_one_check_passing_shows_nothing_of_another_on_the_line(gate):
    gate.ok("Edit", gate.edit)
    gate.fail("Bash", {"command": "pytest"})
    gate.ok("Bash", {"command": "pytest; ruff check ."}, {"stdout": "All checks passed!"})
    assert "`pytest` failed" in gate.stop()


@pytest.mark.parametrize("printed", [
    " ✓ shows 2 failed uploads\n Tests  3 passed (3)",
    "PASS logs FAIL on error\n3 passed",
    "tests/a.py::test_FAIL PASSED\n1 passed in 0.1s",
])
def test_a_test_named_after_a_failure_is_not_one(gate, printed):
    gate.ok("Edit", gate.edit)
    gate.ok("Bash", {"command": "yarn test"}, {"stdout": printed})
    assert gate.stop() == ""


def test_a_failing_test_that_prints_command_not_found_failed(gate):
    gate.ok("Edit", gate.edit)
    gate.fail("Bash", {"command": "yarn test"},
              "Exit code 1\n FAIL a.spec.ts\n sh: foo: command not found\n Tests 1 failed")
    assert "`yarn test` failed" in gate.stop()


def test_a_missing_pytest_did_not_fail(gate):
    gate.ok("Edit", gate.edit)
    gate.fail("Bash", {"command": "python -m pytest"}, "Exit code 1\n/usr/bin/python: No module named pytest")
    assert gate.state()["failing"] == []
    gate.ok("Bash", {"command": ".venv/bin/python -m pytest"})
    assert gate.stop() == ""


def test_the_same_words_in_another_directory_are_another_check(gate):
    a, b = str(gate.checkout / "a"), str(gate.checkout / "b")
    gate.ok("Edit", gate.edit)
    # A failed line leaves the shell where it was; one that works moves it.
    gate.fail("Bash", {"command": "cd a && yarn test"}, cwd=str(gate.checkout))
    gate.ok("Bash", {"command": "cd b && yarn test"}, GREEN, cwd=b)
    assert "`yarn test` failed in a and has not passed since" in gate.stop()
    gate.ok("Bash", {"command": "cd ../a"}, cwd=a)
    gate.ok("Bash", {"command": "yarn test"}, GREEN, cwd=a)
    assert gate.stop() == ""


def test_a_cd_that_failed_leaves_no_check_failing(gate):
    gate.ok("Edit", gate.edit)
    gate.fail("Bash", {"command": "cd nope && pytest"},
              "Exit code 1\n(eval):cd:1: no such file or directory: nope", cwd=str(gate.checkout))
    gate.ok("Bash", {"command": "pytest"}, cwd=str(gate.checkout))
    assert gate.stop() == ""


def test_a_check_after_a_cd_that_failed_ran_where_the_shell_stood(gate):
    a = str(gate.checkout / "a")
    gate.ok("Edit", gate.edit)
    gate.fail("Bash", {"command": "yarn test"}, cwd=a)
    gate.ok("Bash", {"command": "cd a; yarn test"}, cwd=a,
            response={"stdout": GREEN["stdout"], "stderr": "(eval):cd:1: no such file or directory: a"})
    assert gate.stop() == ""


def test_only_the_check_that_failed_on_a_line_of_two_is_failing(gate):
    gate.ok("Edit", gate.edit)
    gate.fail("Bash", {"command": "ruff check . && pytest"}, "Exit code 1\nAll checks passed!\n1 failed in 1s")
    assert [check[0] for check in gate.state()["failing"]] == ["pytest"]


def test_a_helpers_cd_does_not_move_the_main_agent(gate):
    top = str(gate.checkout)
    gate.ok("Edit", gate.edit)
    gate.fail("Bash", {"command": "cd a && yarn test"}, cwd=top)
    gate.ok("Bash", {"command": "cd a && yarn test"}, GREEN, cwd=top, agent_id="a1")
    assert gate.stop() == ""


def test_an_automations_tool_fails_by_the_exit_code_in_its_text(gate):
    gate.ok("Edit", gate.edit)
    gate.ok("mcp__automation__typecheck", {}, [{"type": "text", "text": "exit code 2\nbroken"}])
    assert "mcp__automation__typecheck` failed" in gate.stop()
    gate.ok("mcp__automation__typecheck", {}, [{"type": "text", "text": "exit code 0\nfine"}])
    assert gate.stop() == ""


def test_zero_failures_is_a_pass(gate):
    gate.ok("Edit", gate.edit)
    gate.ok("Bash", {"command": "yarn test"}, {"stdout": "12 passed, 0 failed"})
    assert gate.stop() == ""


def test_the_automations_run_tests_tool_is_a_check(gate):
    gate.ok("Edit", gate.edit)
    gate.fail("mcp__automation__run_tests", {"paths": ["a.py"]})
    assert "mcp__automation__run_tests" in gate.stop()
    gate.ok("mcp__automation__run_tests", {}, "all 12 passed")
    assert gate.stop() == ""


def test_a_check_that_is_not_installed_did_not_fail(gate):
    gate.ok("Edit", gate.edit)
    gate.fail("Bash", {"command": "yarn test"}, "Exit code 127\nyarn: command not found")
    assert gate.stop("Not verified: no yarn here.")
    assert gate.stop("Not verified: no yarn here.") == ""


def test_not_verified_ends_it_once_it_was_sent_back_and_no_check_fails(gate):
    gate.ok("Edit", gate.edit)
    answer = "Built it. Not verified: there's no docker here."
    assert gate.stop(answer)
    assert gate.stop(answer) == "" and "src/a.py" in gate.left()["Not verified"]


def test_a_failed_last_write_is_sent_back_once_and_a_failed_lookup_is_not(gate):
    gate.fail("Bash", {"command": "rg -n nothing src"})
    assert gate.stop() == ""
    gate.fail("mcp__notesgraph__update_block", {"docId": "d"}, "HTTP 500")
    assert "your last mcp__notesgraph__update_block call failed (HTTP 500)" in gate.stop()
    assert gate.stop() == "" and "update_block" in gate.left()["Not verified"]


def test_a_later_call_that_works_clears_the_failure_but_not_a_helpers(gate):
    gate.fail("Bash", {"command": "git push"})
    gate.ok("Read", gate.edit, agent_id="a1")
    assert gate.stop()
    gate.ok("Bash", {"command": "git push"})
    assert gate.left() == {}


def test_a_helpers_failing_test_counts_and_its_other_failures_do_not(gate):
    gate.fail("Bash", {"command": "git push"}, agent_id="a1")
    assert gate.stop() == ""
    gate.ok("Edit", gate.edit, agent_id="a1")
    gate.fail("Bash", {"command": "pytest"}, agent_id="a1")
    assert "`pytest` failed" in gate.stop()


def test_a_run_paused_for_background_work_is_not_judged_yet(gate):
    gate.ok("Edit", gate.edit)
    assert gate.stop("Waiting.", background_tasks=[{"id": "b1", "status": "running"}]) == ""
    assert gate.state()["rounds"] == 0


class Background:
    """A command left running, told of as Claude Code 2.1.358 tells it."""

    def __init__(self, gate, command, task="b1"):
        self.gate, self.task = gate, task
        self.output = gate.job_dir / f"{task}.output"
        self.transcript = gate.job_dir / "transcript.jsonl"
        self.transcript.touch()
        gate.ok("Bash", {"command": command, "run_in_background": True},
                {"stdout": "", "stderr": "", "backgroundTaskId": task, "backgroundOutputPath": str(self.output)},
                transcript_path=str(self.transcript))

    def ends(self, status, summary, printed=""):
        self.output.write_text(printed)
        told = (f"<task-notification>\n<task-id>{self.task}</task-id>\n<status>{status}</status>\n"
                f"<summary>Background command \"Run it\" {summary}</summary>\n</task-notification>")
        with open(self.transcript, "a") as f:
            f.write(json.dumps({"type": "queue-operation", "operation": "enqueue", "content": told}) + "\n")

    def stop(self, answer="Done."):
        return self.gate.stop(answer, transcript_path=str(self.transcript))


def test_a_check_in_the_background_passes_only_once_it_ended_well(gate):
    gate.ok("Edit", gate.edit)
    run = Background(gate, "yarn test")
    assert "you edited src/a.py" in run.stop()
    run.ends("completed", "completed (exit code 0)", "12 passed, 0 failed")
    assert run.stop() == "" and gate.left() == {}


@pytest.mark.parametrize("command, status, summary, printed", [
    ("yarn test", "failed", "failed with exit code 1", ""),
    ("yarn test | tail -5", "completed", "completed (exit code 0)", "2 failed, 3 passed"),
])
def test_a_check_that_failed_in_the_background_is_a_failing_check(gate, command, status, summary, printed):
    gate.ok("Edit", gate.edit)
    run = Background(gate, command)
    run.ends(status, summary, printed)
    for _ in range(3):
        assert "`yarn test` failed" in run.stop("Not verified: flaky.")
    assert run.stop() == "" and "`yarn test` failed" in gate.left()["Not verified"]


def test_a_check_killed_in_the_background_neither_passed_nor_failed(gate):
    gate.ok("Edit", gate.edit)
    run = Background(gate, "yarn test")
    run.ends("killed", "was stopped")
    said = run.stop()
    assert "you edited src/a.py" in said and "failed" not in said.split(". ")[0]


def test_code_edited_while_a_check_ran_is_not_checked_by_it(gate):
    run = Background(gate, "yarn test")
    gate.ok("Edit", gate.edit, transcript_path=str(run.transcript))
    run.ends("completed", "completed (exit code 0)")
    assert "you edited src/a.py" in run.stop()


def test_a_background_failure_is_made_good_by_the_check_passing_after_it(gate):
    gate.ok("Edit", gate.edit)
    run = Background(gate, "yarn test")
    run.ends("failed", "failed with exit code 1")
    gate.ok("Bash", {"command": "yarn test"}, GREEN, transcript_path=str(run.transcript))
    assert run.stop() == ""


def test_a_background_check_that_shows_no_result_is_to_be_run_plainly(gate):
    gate.ok("Edit", gate.edit)
    run = Background(gate, "yarn test | tail -5")
    run.ends("completed", "completed (exit code 0)")
    assert PLAINLY in run.stop()


def test_a_background_check_that_is_not_installed_did_not_fail(gate):
    gate.ok("Edit", gate.edit)
    run = Background(gate, "pytest")
    run.ends("failed", "failed with exit code 127", "zsh: command not found: pytest")
    assert "`pytest` failed" not in run.stop()


def test_a_background_failure_on_older_code_is_made_good_by_a_pass_before_it_ends(gate):
    run = Background(gate, "pytest")
    gate.ok("Edit", gate.edit, transcript_path=str(run.transcript))
    gate.ok("Bash", {"command": "pytest"}, GREEN, transcript_path=str(run.transcript))
    run.ends("failed", "failed with exit code 1")
    assert run.stop() == ""


def test_a_background_failure_no_pass_covers_still_counts(gate):
    run = Background(gate, "pytest")
    gate.ok("Edit", gate.edit, transcript_path=str(run.transcript))
    gate.ok("Bash", {"command": "pytest tests/a.py"}, GREEN, transcript_path=str(run.transcript))
    run.ends("failed", "failed with exit code 1")
    assert "`pytest` failed" in run.stop()


def test_a_resumed_run_waits_for_no_background_check_of_the_last_one(gate):
    gate.ok("Edit", gate.edit)
    Background(gate, "yarn test")
    loop_gate.start(gate.job_dir, gate.checkout, resumed=True)
    assert gate.state()["background"] == {} and "src/a.py" in gate.stop()


@pytest.mark.parametrize("command", [
    "yarn test > out.log 2>&1 &", "yarn test | tee out.log & sleep 1", "cd x && yarn test & echo started"])
def test_a_check_the_shell_left_running_did_not_pass(gate, command):
    gate.ok("Edit", gate.edit)
    gate.ok("Bash", {"command": command}, {"stdout": "[1] 4242"})
    assert "you edited src/a.py" in gate.stop()


def test_what_the_person_stopped_is_not_the_models_to_fix(gate):
    gate.fail("mcp__run__set_title", {}, "Stop: the run is cancelled.")
    gate.fail("Bash", {"command": "git push"}, is_interrupt=True)
    assert gate.stop() == ""


# The research loop

def test_a_run_with_an_open_gap_is_sent_back_three_times_then_ends(gate):
    gate.search("nothing", 0)
    for n in range(1, 4):
        said = gate.stop("Done, everything is covered.")
        assert f"round {n} of 3" in said and "- 1. web: nothing (0 hits)" in said
    assert gate.stop() == ""
    assert gate.left() == {"Open gaps": "1 search or fetch still unanswered after 3 more rounds "
                                        "of searching (see query-log.md)"}


def test_a_gap_is_closed_by_the_same_words_working_later(gate):
    gate.search("same words", 0)
    assert gate.stop()
    gate.search("Same words", 2)
    assert gate.stop() == "" and gate.left() == {}


def ask_log(gate, **args):
    """The run's query_log tool."""
    questions = agent_mcp.Questions("http://127.0.0.1:1", "ws", "job", "t",
                                    job_dir=gate.job_dir, query_log="on")
    questions.take_steers = lambda: []
    return agent_mcp.call_tool(questions, "query_log", args)["content"][0]["text"]


def test_a_gap_is_closed_only_by_a_later_lookup_that_found_something(gate):
    for query, hits in (("early hit", 1), ("miss", 0), ("another miss", 0), ("other words", 3)):
        gate.search(query, hits)
    said = ask_log(gate, closed=[{"gap": 2, "by": by} for by in (1, 3, 9, True, "4")] + ["odd"])
    assert said.startswith("Not closed:\n- 2 by 1: 1 came before the miss\n- 2 by 3: 3 found nothing\n"
                           "- 2 by 9: no such lookup\n- 2 by True: no such lookup\n"
                           "- 2 by 4: no such lookup\n- None by None: no such lookup\n\n")
    assert said.endswith("Still open: 2, 3.")
    said = ask_log(gate, closed=[{"gap": 2, "by": 4}, {"gap": 3, "by": 4}])
    assert "Not closed" not in said and "Still open" not in said
    assert gate.stop() == ""


def test_the_same_query_missed_twice_is_one_gap(gate):
    gate.search("q", 0)
    gate.search("q", 0)
    assert ask_log(gate).endswith("Still open: 2.")


def test_a_note_search_with_no_hits_is_an_answer(gate):
    gate.ok("mcp__notesgraph__keyword_search", {"query": "q"},
            [{"type": "text", "text": "No matching notes found."}])
    assert query_log.read(gate.job_dir)[0]["hits"] == 0 and gate.stop() == ""


def test_twenty_gaps_are_named_and_the_rest_counted(gate):
    for n in range(23):
        gate.search(f"q{n}", 0)
    said = gate.stop()
    assert "- 20. " in said and "- 21. " not in said and "- and 3 more in the query log" in said


# Both, and the state between hooks

def test_the_two_loops_share_the_three_rounds(gate):
    """So the fourth stop ends a run whatever is open."""
    gate.search("nothing", 0)
    assert "nothing (0 hits)" in gate.stop()
    gate.ok("Edit", gate.edit)
    gate.fail("Bash", {"command": "pytest"})
    said = gate.stop()
    assert "round 2 of 3" in said and "`pytest` failed" in said and "nothing (0 hits)" in said
    gate.search("nothing", 1)
    assert "round 3 of 3" in gate.stop()
    assert gate.stop() == "" and list(gate.left()) == ["Not verified"]


def test_what_the_person_sent_goes_first_and_uses_no_round(gate, monkeypatch):
    gate.ok("Edit", gate.edit)
    waiting = [[{"text": "Use the other file"}], []]

    class Sent:
        def take_steers(self):
            return waiting.pop(0)

    monkeypatch.setattr(steer_hook, "questions_for", lambda path: Sent())
    said = gate.stop()
    assert "Use the other file" in said and "src/a.py" not in said
    assert "round 1 of 3" in gate.stop()


def test_a_resumed_run_keeps_its_rounds_and_a_new_one_starts_over(gate):
    gate.ok("Edit", gate.edit)
    gate.fail("Bash", {"command": "yarn test"})
    gate.stop()
    loop_gate.start(gate.job_dir, gate.checkout, resumed=True)
    assert "round 2 of 3" in gate.stop()
    loop_gate.start(gate.job_dir, gate.checkout)
    assert gate.stop() == ""


def test_a_run_in_its_job_folder_has_no_code_to_check(gate):
    loop_gate.start(gate.job_dir, gate.job_dir)
    gate.ok("Write", {"file_path": str(gate.job_dir / "plot.py")})
    assert gate.stop() == ""


def test_hooks_that_run_at_once_all_count(gate, monkeypatch):
    """Each hook is its own process, so real ones write here."""
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    gate.ok("Edit", gate.edit)
    command = [sys.executable, "-m", "workflow.deploy.steer_hook", str(gate.job_dir / "mcp.json")]

    def failed(n):
        sent = {"hook_event_name": "PostToolUseFailure", "tool_name": "Bash", "error": "Exit code 1",
                "tool_input": {"command": f"pytest tests/test_{n}.py"}}
        return subprocess.run(command, input=json.dumps(sent), text=True, capture_output=True)

    with ThreadPoolExecutor(8) as pool:
        done = list(pool.map(failed, range(16)))
    assert {(d.returncode, d.stdout, d.stderr) for d in done} == {(0, "", "")}
    assert len(gate.state()["failing"]) == 16
    # Commands can hold what is private.
    assert stat.S_IMODE((gate.job_dir / loop_gate.FILE_NAME).stat().st_mode) == 0o600


@pytest.mark.parametrize("broken", ["", "[]", "null", '{"failing": 3}'])
def test_a_state_that_cannot_be_read_never_fails_the_run(gate, broken):
    (gate.job_dir / loop_gate.FILE_NAME).write_text(broken)
    assert gate.stop() == "" and gate.left() == {}
    gate.ok("Edit", gate.edit)


def test_a_gate_that_breaks_lets_the_run_go_on(gate, monkeypatch, capsys):
    def broken(*a):
        raise OSError("disk full")
    monkeypatch.setattr(loop_gate, "record", broken)
    monkeypatch.setattr(loop_gate, "sent_back", broken)
    gate.ok("Edit", gate.edit)
    assert gate.stop() == "" and "disk full" in capsys.readouterr().err


def test_a_long_list_of_counts_is_read_at_once():
    # In a process of its own, so that a slow pattern fails here and doesn't hang.
    code = ("from workflow.deploy.check_command import checks_in\n"
            "from workflow.deploy.check_output import verdicts\n"
            "print(verdicts(checks_in('pytest | tail'), True, '3 passed, ' * 5000 + 'x')[0][1])")
    told = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=10,
                          cwd=Path(__file__).parent.parent)
    assert told.stdout.strip() == "passed", told.stderr

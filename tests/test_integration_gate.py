"""The browser integration tests start only when the command names them."""

import importlib.util
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INTEGRATION = ROOT / "tests" / "integration"


def _gate():
    spec = importlib.util.spec_from_file_location(
        "integration_conftest", INTEGRATION / "conftest.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_whole_suite_run_does_not_ask_for_them():
    asked_for = _gate().asked_for
    assert not asked_for([], here=INTEGRATION, cwd=ROOT)
    assert not asked_for(["tests"], here=INTEGRATION, cwd=ROOT)
    assert not asked_for(["."], here=INTEGRATION, cwd=ROOT)
    assert not asked_for(["tests/test_journal.py"], here=INTEGRATION, cwd=ROOT)


def test_naming_the_folder_or_a_test_in_it_asks_for_them():
    asked_for = _gate().asked_for
    assert asked_for(["tests/integration"], here=INTEGRATION, cwd=ROOT)
    assert asked_for(["tests/integration/"], here=INTEGRATION, cwd=ROOT)
    assert asked_for(["tests/integration/test_open.py"], here=INTEGRATION, cwd=ROOT)
    assert asked_for(
        ["tests/integration/test_open.py::TestOpen::test_it"], here=INTEGRATION, cwd=ROOT
    )
    assert asked_for(["integration"], here=INTEGRATION, cwd=ROOT / "tests")
    assert asked_for([str(INTEGRATION)], here=INTEGRATION, cwd="/")


def test_running_the_tests_folder_skips_every_integration_test():
    # Collection only: nothing in the folder is run either way.
    listed = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/integration", "tests/test_integration_gate.py",
         "--collect-only", "-q", "-k", "not test_running_the_tests_folder"],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert "tests/integration/test_health.py" in listed.stdout

    whole = subprocess.run(
        [sys.executable, "-m", "pytest", "tests", "-q", "-rs",
         "-k", "integration and health and not gate"],
        cwd=ROOT, capture_output=True, text=True,
    )
    assert " passed" not in whole.stdout and " failed" not in whole.stdout, whole.stdout
    assert "run only when named" in whole.stdout, whole.stdout

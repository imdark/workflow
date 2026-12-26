"""Start one of wf's own modules in a folder that isn't wf's.

`python -m` looks for modules in the current folder first. wf's hooks and MCP
servers start in whatever repo is being worked on, so a `json.py` committed
there ran in place of Python's own, at the first tool call and unasked.
"""

import sys

# Leaves the current folder off the import path. Python has -P from 3.11 on;
# -I does it before that, and skips PYTHONPATH and the user's own packages too.
SAFE_PATH = "-P" if sys.version_info >= (3, 11) else "-I"


def module_args(module: str, *args: str) -> list:
    """What follows the interpreter on the command line to run `module`."""
    return [SAFE_PATH, "-m", module, *args]

"""The "Available here" block that ends a Claude run's system prompt: what the
run has to work with, checked on this machine once setup is done, so the agent
plans around a missing tool or secret instead of finding out half way.

The server sends what it knows (the device, and the commands and secrets the
run's skills declare) as the claimed profile's `surroundings`. The runner puts
it in cmd.json (`facts`), and job_exec, which runs setup, checks it and adds
the block (`look`, `block`). The cloud runner has the same block: notes-graph
tools/agent-runner/src/available.ts.

It holds names only. A secret's value is never read into it.
"""

import json
import re
import threading
import urllib.request
from pathlib import Path
from typing import Optional

from workflow.deploy.profile_automation import run_command
from workflow.net import NETWORK_ERRORS

PROBE_SECONDS = 10
TOOL_LIST_SECONDS = 10
PROMPT_FLAG = "--append-system-prompt"
# The same names the server accepts; these go into a shell.
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9@._+-]{0,63}")
AUTOMATION_PREFIX = "automation_"
# What a looked-for command runs with: enough to find it, no secrets.
PROBE_ENV = ("PATH", "HOME", "LANG", "TMPDIR")


def _line(text, limit: int = 120) -> str:
    return " ".join(str(text).split())[:limit]


def _dicts(value) -> list:
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _names(value) -> str:
    return ", ".join(_line(v) for v in value) if isinstance(value, list) else ""


def facts(profile: Optional[dict], with_tools: bool) -> dict:
    """What cmd.json carries for the block, from the job's profile.
    `with_tools`: the run is given the profile's own commands."""
    profile = profile or {}
    automation = profile.get("automation") or {}
    return {"surroundings": profile.get("surroundings"),
            "requires": automation.get("requires"),
            "tools": [t["name"] for t in _dicts(automation.get("tools")) if t.get("name")]
            if with_tools else []}


def at_least(found: str, needed: str) -> bool:
    """Whether version `found` is `needed` or later, number by number."""
    a, b = ([int(n) for n in re.findall(r"\d+", v)] for v in (found, needed))
    size = max(len(a), len(b))
    return a + [0] * (size - len(a)) >= b + [0] * (size - len(b))


def probe_tools(requires, commands, env: dict, cwd: Optional[str] = None) -> list:
    """Look for each command the profile requires and the run's skills call.

    Each is {"command", "for", "present"}, `present` None when the looking
    itself failed, plus "too_old" (found, needed) for one older than the
    profile needs. Only a command the profile requires in a minimum version
    is run, to ask for its version; a skill's is only looked up.
    """
    wanted: dict = {}
    for need in _dicts(requires):
        also = need.get("also") if isinstance(need.get("also"), list) else []
        for command in (need.get("command"), *also):
            wanted[str(command)] = (need.get("for") or "",
                                    need.get("minVersion") if command == need.get("command") else None)
    for item in _dicts(commands):
        wanted.setdefault(str(item.get("command")), (f"skill {_names(item.get('skills'))}", None))
    names = [name for name in wanted if NAME.fullmatch(name)]
    if not names:
        return []
    env = {key: env[key] for key in PROBE_ENV if env.get(key)}
    code, output, _ = run_command(
        f'for c in {" ".join(names)}; do command -v "$c" >/dev/null 2>&1 && echo "$c"; done; true',
        PROBE_SECONDS, cwd, env)
    found = set(output.splitlines())
    tools = []
    for name in names:
        why, needed = wanted[name]
        tool = {"command": name, "for": why,
                "present": name in found if code == 0 else None}
        if tool["present"] and needed:
            _, said, _ = run_command(f"{name} --version", PROBE_SECONDS, cwd, env)
            version = re.search(r"\d+(?:\.\d+)+", said)
            if not version or not at_least(version[0], str(needed)):
                tool["too_old"] = (version[0] if version else None, str(needed))
        tools.append(tool)
    return tools


def list_notes_tools(server: dict, timeout: float = TOOL_LIST_SECONDS) -> Optional[list]:
    """The names of the tools NotesGraph offers this run, asked of the server
    itself: they depend on the token and which automations can run now. None
    when it can't say within `timeout` seconds."""
    names: list = []

    def ask() -> None:
        request = urllib.request.Request(
            server["url"], method="POST",
            data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).encode(),
            headers={**(server.get("headers") or {}), "Content-Type": "application/json",
                     "Accept": "application/json, text/event-stream"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                tools = json.loads(response.read())["result"]["tools"]
            names.append([t["name"] for t in _dicts(tools) if isinstance(t.get("name"), str)])
        except (*NETWORK_ERRORS, ValueError, KeyError, TypeError):
            pass

    # urlopen's timeout is for each read, so an answer that trickles in could
    # hold the run up for longer.
    thread = threading.Thread(target=ask, daemon=True)
    thread.start()
    thread.join(timeout)
    return names[0] if names else None


def look(known: dict, mcp_path: Path, env: dict, cwd: Optional[str] = None) -> dict:
    """Check what `facts` named against this machine. `env` is the
    environment the agent gets."""
    around = known.get("surroundings")
    around = around if isinstance(around, dict) else {}
    try:
        servers = json.loads(mcp_path.read_text())["mcpServers"]
    except (OSError, ValueError, KeyError):
        servers = {}
    return {
        "device": around.get("device"),
        "tools": probe_tools(known.get("requires"), around.get("commands"), env, cwd),
        "servers": list(servers),
        "notes_tools": list_notes_tools(servers["notesgraph"]) if "notesgraph" in servers else None,
        "profile_tools": known.get("tools") or [],
        "secrets": [{**secret, "set": bool(env.get(str(secret.get("name"))))}
                    for secret in _dicts(around.get("secrets"))],
    }


def _tool_text(tool: dict) -> str:
    name, why = tool["command"], f"({_line(tool['for'])})"
    if tool["present"] is None:
        return f"{name} could not be checked {why}"
    if not tool["present"]:
        return f"{name} MISSING {why}"
    if "too_old" in tool:
        found, needed = tool["too_old"]
        return f"{name} TOO OLD: {found or 'version unknown'}, needs {_line(needed)} or later {why}"
    return f"{name} present"


def _secret_text(secret: dict) -> str:
    name, who = _line(secret.get("name")), f"({_names(secret.get('skills'))})"
    if secret["set"]:
        return f"{name} set {who}"
    saved = (": saved in the workspace, but agent runs are not given workspace secrets"
             if secret.get("saved") else "")
    return f"{name} NOT SET {who}{saved}"


def _server_text(server: str, notes_tools: Optional[list]) -> str:
    if server != "notesgraph":
        return server
    if notes_tools is None:
        return "notesgraph (its tool list could not be read)"
    return f"notesgraph ({len(notes_tools)} tools)"


def block(here: dict) -> str:
    """The block, as the agent reads it. A line with nothing to say is left out."""
    device = here["device"] if isinstance(here["device"], dict) else {}
    key, name = _line(device.get("key") or ""), _line(device.get("name") or "")
    rows = [
        ("Device", [f"{name} ({key})" if name and name != key else key] if key else [], ", "),
        ("Command-line tools", [_tool_text(t) for t in here["tools"]], "; "),
        ("MCP servers", [_server_text(s, here["notes_tools"]) for s in here["servers"]], ", "),
        ("This agent's own commands", [f"mcp__automation__{_line(t)}" for t in here["profile_tools"]], ", "),
        ("Workspace automations you can start",
         [f"mcp__notesgraph__{_line(t)}" for t in here["notes_tools"] or []
          if t.startswith(AUTOMATION_PREFIX) and t != "automation_run_status"], ", "),
        ("Secrets your skills read", [_secret_text(s) for s in here["secrets"]], "; "),
    ]
    return "\n".join([
        "## Available here", "",
        "Checked on this device as the run started. Plan around anything missing before you "
        "begin: use another way, or say what is needed.", "",
        *(f"- {label}: {separator.join(items)}" for label, items, separator in rows if items)])


def missing_line(here: dict) -> Optional[str]:
    """One transcript line naming what is missing, or None when nothing is."""
    missing = [f"{t['command']} (too old)" if t["present"] else t["command"]
               for t in here["tools"] if t["present"] is False or "too_old" in t]
    missing += [f"{_line(s.get('name'))} (not set)" for s in here["secrets"] if not s["set"]]
    return f"  Missing here: {', '.join(missing)}" if missing else None


def with_block(argv: list, text: str) -> list:
    """`argv` with `text` on the end of its appended system prompt."""
    at = argv.index(PROMPT_FLAG) + 1
    return [*argv[:at], f"{argv[at].rstrip()}\n\n{text}", *argv[at + 1:]]

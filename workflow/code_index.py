"""`find_references` and `find_definition` on the wf-tools MCP server.

Every agent's copy of wf-tools is a thin client of one daemon
(workflow/code_index.mjs), which keeps a repo's TypeScript loaded and answers
for every worktree of it. The daemon starts on first use and
stops after 20 idle minutes. Its files are under ~/.wf/code-index; `WF_CODE_INDEX_DIR`
moves them.
"""

import fcntl
import json
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path
from typing import Annotated, List

SCRIPT = Path(__file__).with_name("code_index.mjs")
# A tool call that stays open long takes the server down when it is interrupted (see ssh_mcp.MAX_WAIT_SECONDS).
MAX_WAIT_SECONDS = 100
MAX_REFERENCES = 200
HEAP_MB = 6144
MAX_DEFINITION_LINES = 80


class CodeIndexError(Exception):
    pass


def state_dir() -> Path:
    return Path(os.environ.get("WF_CODE_INDEX_DIR") or Path.home() / ".wf" / "code-index")


class _Dropped(OSError):
    pass


def _request(payload: dict, timeout: float) -> dict:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
        sock.settimeout(timeout)
        sock.connect(str(state_dir() / "daemon.sock"))
        sock.sendall((json.dumps(payload) + "\n").encode())
        chunks = []
        while chunk := sock.recv(65536):
            chunks.append(chunk)
    if not chunks:
        raise _Dropped(f"it stopped before answering; see {state_dir() / 'daemon.log'}")
    return json.loads(b"".join(chunks))


def _running() -> bool:
    try:
        return _request({"op": "ping"}, 5).get("ok", False)
    except (OSError, ValueError):
        return False


def start_daemon(wait_seconds: float = 10.0) -> None:
    node = shutil.which("node")
    if not node:
        raise CodeIndexError("the code index needs `node` on PATH; search with rg instead")
    folder = state_dir()
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Agents often start together; the lock lets one of them start it.
    with open(folder / "start.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if _running():
            return
        with open(folder / "daemon.log", "ab") as log:
            subprocess.Popen([node, f"--max-old-space-size={HEAP_MB}", str(SCRIPT), str(folder)],
                             stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True, cwd=str(folder))
        deadline = time.time() + wait_seconds
        while time.time() < deadline:
            time.sleep(0.05)
            if _running():
                return
    raise CodeIndexError(f"the code index did not start; see {folder / 'daemon.log'}")


def call(op: str, wait: float = MAX_WAIT_SECONDS, **args) -> dict:
    payload = {"op": op, **{k: v for k, v in args.items() if v is not None}}
    began = time.time()
    try:
        try:
            response = _request(payload, wait)
        except (FileNotFoundError, ConnectionRefusedError, ConnectionResetError, BrokenPipeError, _Dropped):
            # Not running, or it was just quitting. One that died at work is not asked the same thing again.
            if time.time() - began > 2:
                raise
            start_daemon()
            response = _request(payload, wait)
    except socket.timeout:
        raise CodeIndexError(f"no answer in {wait:.0f} s. The index may still be loading the repo (up to a minute) or "
                             "answering other agents: ask again shortly, or use rg")
    except OSError as e:
        raise CodeIndexError(f"the code index can't be reached: {e}")
    if not response.pop("ok", False):
        raise CodeIndexError(response.get("error", "unknown error"))
    return response


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"


def _declaration_lines(declarations: List[dict], total: int) -> List[str]:
    lines = [f"  {d['file']}:{d['line']}  {d['kind']} {d['path']}" for d in declarations]
    if total > len(declarations):
        lines.append(f"  ... and {total - len(declarations)} more")
    return lines


def format_references(symbol: str, result: dict) -> str:
    if "references" not in result:
        listed = _declaration_lines(result["declarations"], result["total"])
        if result["matched"]:
            return "\n".join([f"{symbol} matches {result['total']} declarations, so nothing was looked up. Ask again "
                              "with Class/member, or with file as path:line:", *listed])
        if listed:
            return "\n".join([f"{symbol} is not declared on that line. It is declared at:", *listed])
        return f"No declaration of {symbol} in this repo's TypeScript or JavaScript."
    refs, at = result["references"], result["declaration"]
    kinds = {}
    for ref in refs:
        kinds[ref["kind"]] = kinds.get(ref["kind"], 0) + 1
    files = {ref["file"] for ref in refs}
    lines = [f"{at['path']} ({at['kind']}, {at['file']}:{at['line']}): {_count(len(refs), 'reference')} in "
             f"{_count(len(files), 'file')}; " + ", ".join(f"{n} {kind}" for kind, n in sorted(kinds.items()))]
    current = None
    for ref in refs[:MAX_REFERENCES]:
        if ref["file"] != current:
            current = ref["file"]
            lines.append(current)
        lines.append(f"  {ref['line']} [{ref['kind']}] {ref['text']}")
    if len(refs) > MAX_REFERENCES:
        lines.append(f"... and {len(refs) - MAX_REFERENCES} more references, not listed")
    return "\n".join(lines)


def format_definitions(symbol: str, result: dict) -> str:
    if not result["total"]:
        return f"No declaration of {symbol} in this repo's TypeScript or JavaScript."
    lines = _declaration_lines(result["declarations"], result["total"])
    text = result.get("text")
    if text:
        start = result["declarations"][0]["startLine"]
        lines += [f"{start + i}\t{line}" for i, line in enumerate(text[:MAX_DEFINITION_LINES])]
        if len(text) > MAX_DEFINITION_LINES:
            lines.append(f"... {len(text) - MAX_DEFINITION_LINES} more lines")
    return "\n".join(lines)


def find_references(symbol: str, file: str = None, repo_path: str = None) -> str:
    return format_references(symbol, call("references", symbol=symbol, file=file,
                                          repo_path=os.path.abspath(repo_path or os.getcwd())))


def find_definition(symbol: str, file: str = None, repo_path: str = None) -> str:
    return format_definitions(symbol, call("definitions", symbol=symbol, file=file,
                                           repo_path=os.path.abspath(repo_path or os.getcwd())))


async def _off_loop(fn, *args) -> str:
    import anyio

    def answer():
        try:
            return fn(*args)
        except CodeIndexError as e:
            return f"Error: {e}"
    return await anyio.to_thread.run_sync(answer, abandon_on_cancel=True)


Symbol = Annotated[str, "Name, or Class/member for a method or property, e.g. DocsService/createDoc"]
File = Annotated[str, "Where it is declared, as path or path:line, when the name alone is ambiguous (optional)"]
RepoPath = Annotated[str, "Any folder in the checkout to search (optional; defaults to the current one)"]


def register(mcp) -> None:
    @mcp.tool(name="find_references")
    async def _find_references(symbol: Symbol, file: File = None, repo_path: RepoPath = None) -> str:
        """Every use of one TypeScript/JavaScript symbol, resolved by the type checker: calls, imports, types, tests. Leaves out other things with the same name, so the list needs no rg check. Includes uncommitted edits. Use it for "who calls X" and before changing a signature; use rg for text, comments and other languages"""
        return await _off_loop(find_references, symbol, file, repo_path)

    @mcp.tool(name="find_definition")
    async def _find_definition(symbol: Symbol, file: File = None, repo_path: RepoPath = None) -> str:
        """Where a TypeScript/JavaScript class, function, method, type or variable is declared, with its source when there is only one. Includes uncommitted edits"""
        return await _off_loop(find_definition, symbol, file, repo_path)

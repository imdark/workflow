"""The ssh MCP tools must never hold a request open long, and a cancelled call must end at once: Claude Code drops
the whole server when an answer arrives for a call it already abandoned (2026-12-04)."""

import time

import anyio
import pytest

from workflow import ssh_mcp


def test_cancelled_call_returns_at_once_without_waiting_for_the_daemon(monkeypatch):
    monkeypatch.setattr(ssh_mcp, "_tool", lambda op, wait, **a: (time.sleep(3), "late")[1])

    async def go():
        t0 = time.monotonic()
        with anyio.move_on_after(0.2):
            await ssh_mcp._atool("exec", 10)
        return time.monotonic() - t0

    assert anyio.run(go) < 1.0


def test_exec_and_read_wait_at_most_the_cap(monkeypatch):
    seen = []
    monkeypatch.setattr(ssh_mcp, "_tool", lambda op, wait, **a: (seen.append((op, a.get("timeout"))), "{}")[1])
    server = ssh_mcp.build_server()

    async def go():
        await server.call_tool("ssh_exec", {"session_id": "s-x", "command": "sleep 600", "timeout": 600})
        await server.call_tool("ssh_read", {"session_id": "s-x", "timeout": 600})

    anyio.run(go)
    assert seen == [("exec", ssh_mcp.MAX_WAIT_SECONDS), ("read", ssh_mcp.MAX_WAIT_SECONDS)]

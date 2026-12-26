"""sculta's MCP server, for wf's own Claude sessions."""
from workflow.ai_context import SCULTA_PACKAGE, agent_servers, sculta_server


def test_sculta_runs_from_npx_pinned_in_its_own_folder(tmp_path, monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: "/bin/npx" if name == "npx" else None)
    server = sculta_server({"ai": {"sculta_root": str(tmp_path / "models")}})
    assert server == {"type": "stdio", "command": "/bin/npx",
                      "args": ["-y", "-p", SCULTA_PACKAGE, "sculta-mcp", "--root", str(tmp_path / "models")]}
    assert (tmp_path / "models").is_dir()
    assert "@" in SCULTA_PACKAGE, "a version that has been looked at, not whatever npm has"
    assert sculta_server({"ai": {"sculta": False}}) is None
    assert "sculta" in agent_servers({"ai": {"sculta_root": str(tmp_path)}})


def test_no_npx_no_sculta(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert sculta_server({}) is None
    assert "sculta" not in agent_servers({})

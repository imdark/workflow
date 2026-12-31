"""`wf screen` -- the `screen` MCP server: capture and control of windows on this Mac.

See workflow/screen_mcp.py for the tools and workflow/screen.py for how
capture and input work.
"""

import json
import shutil
import sys
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from workflow import screen, screen_mcp
from workflow.cli_ssh import _claude, claude_config_dirs
from workflow.own_module import module_args

console = Console()

screen_app = typer.Typer(help="Screen capture and control for Claude (the `screen` MCP server)",
                         no_args_is_help=True)

SERVER_NAME = "screen"


@screen_app.command("install")
def install():
    """Register the `screen` MCP server at user scope in every Claude config directory."""
    if not shutil.which("claude"):
        console.print("❌ `claude` is not on PATH")
        raise typer.Exit(1)
    server = json.dumps({"type": "stdio", "command": sys.executable,
                         "args": module_args("workflow.screen_mcp")})
    failed = False
    for config_dir in claude_config_dirs():
        name = config_dir or "~/.claude (default)"
        _claude(["remove", "-s", "user", SERVER_NAME], config_dir)
        result = _claude(["add-json", "-s", "user", SERVER_NAME, server], config_dir)
        if result.returncode == 0:
            console.print(f"✅ {name}")
        else:
            failed = True
            console.print(f"❌ {name}: {(result.stderr or result.stdout).strip()}")
    console.print("New Claude sessions get the screen_* tools; running ones need a restart.")
    console.print("They need Screen Recording and Accessibility for your terminal: `wf screen permissions`.")
    if failed:
        raise typer.Exit(1)


@screen_app.command("uninstall")
def uninstall():
    """Remove the `screen` MCP server from every Claude config directory."""
    for config_dir in claude_config_dirs():
        result = _claude(["remove", "-s", "user", SERVER_NAME], config_dir)
        state = "removed" if result.returncode == 0 else "not registered"
        console.print(f"{config_dir or '~/.claude (default)'}: {state}")


def _fail(error: screen.ScreenError):
    console.print(f"❌ {error}")
    raise typer.Exit(1)


@screen_app.command("permissions")
def permissions(request: bool = typer.Option(False, "--request", help="Ask macOS to show its prompts")):
    """Show whether this terminal may capture the screen and send input."""
    try:
        state = screen.permissions(request)
    except screen.ScreenError as e:
        _fail(e)
    console.print(f"{'✅' if state['screen_recording'] else '❌'} Screen Recording (capture)")
    console.print(f"{'✅' if state['post_events'] and state['accessibility'] else '❌'} Accessibility (keys and mouse)")
    if not (state["screen_recording"] and state["post_events"]):
        console.print(state["where"])


@screen_app.command("windows")
def windows(app: Optional[str] = typer.Argument(None, help="Only applications whose name contains this")):
    """List on-screen windows, front to back."""
    try:
        found = screen.list_windows()
    except screen.ScreenError as e:
        _fail(e)
    table = Table("Id", "App", "Pid", "Title", "Position", "Size")
    for w in found:
        if app and app.lower() not in w.app.lower():
            continue
        table.add_row(str(w.id), w.app, str(w.pid), w.title, f"{w.x:.0f}, {w.y:.0f}", f"{w.width:.0f} x {w.height:.0f}")
    console.print(table)


@screen_app.command("capture")
def capture(
    target: Optional[str] = typer.Argument(None, help="Window id, or part of an application name; omit for the display"),
    output: Path = typer.Option(Path("capture.png"), "--output", "-o", help="PNG to write"),
    max_size: int = typer.Option(0, "--max-size", help="Shrink so the longest edge is at most this many pixels"),
):
    """Save a picture of a window or of the main display."""
    try:
        window = None
        if target:
            window = (screen.find_window(window_id=int(target)) if target.isdigit()
                      else screen.find_window(app=target))
        info = screen.capture(output, window=window, max_size=max_size or None)
    except screen.ScreenError as e:
        _fail(e)
    console.print(f"{info['path']}  {info['width']} x {info['height']}")


@screen_app.command("mcp")
def serve_mcp():
    """Run the MCP server on stdio (what `wf screen install` registers)."""
    screen_mcp.main()

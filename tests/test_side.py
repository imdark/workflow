"""Tests for `wf side`, which forks a Claude conversation into a new tab.

Nothing here opens a tab: `subprocess.run` is replaced wherever open_side()
would reach the terminal.
"""

import subprocess

import pytest

from workflow import side


@pytest.fixture(autouse=True)
def no_gale(monkeypatch):
    """No Gale is open unless a test says so."""
    def fork(session_id, cwd):
        raise RuntimeError("no Gale is open")
    monkeypatch.setattr(side, "gale_fork", fork)


def test_fork_command_quotes_the_directory():
    assert side.fork_command("abc-123", "/tmp/my dir") == \
        "cd '/tmp/my dir' && claude --resume abc-123 --fork-session"


@pytest.mark.parametrize("env, expected", [
    ({"TMUX": "/tmp/tmux-501/default,1,0", "TERM_PROGRAM": "tmux"}, "tmux"),
    ({"TERM_PROGRAM": "iTerm.app"}, "iterm"),
    ({"TERM_PROGRAM": "Apple_Terminal"}, "terminal"),
    ({"TERM_PROGRAM": "vscode"}, None),
    ({}, None),
])
def test_detect_terminal(env, expected):
    assert side.detect_terminal(env) == expected


def test_terminal_script_targets_the_tty_and_escapes_the_command():
    script = side.terminal_script('cd "/x" && claude', "/dev/ttys001")
    assert 'if tty of t is "/dev/ttys001" then' in script
    assert 'keystroke "t" using command down' in script
    assert 'do script "cd \\"/x\\" && claude" in selected tab of front window' in script


def test_terminal_script_without_tty_uses_the_front_window():
    assert "tty of" not in side.terminal_script("claude", None)


def test_iterm_script_creates_a_tab():
    script = side.iterm_script("claude", "/dev/ttys002")
    assert 'if tty of s is "/dev/ttys002" then set target to w' in script
    assert "create tab with default profile" in script
    assert 'write text "claude"' in script


def _record(monkeypatch, returncode=0, stderr=""):
    calls = []

    def run(cmd, **kwargs):
        calls.append((cmd, kwargs))
        if cmd[0] == "ps":
            return subprocess.CompletedProcess(cmd, 0, stdout="ttys001\n", stderr="")
        return subprocess.CompletedProcess(cmd, returncode, stdout="", stderr=stderr)

    monkeypatch.setattr(side.subprocess, "run", run)
    return calls


def test_open_side_in_tmux_opens_a_window_after_the_current_one(monkeypatch):
    calls = _record(monkeypatch)
    assert side.open_side("abc", "/repo", "tmux") == "tmux"
    assert calls[-1][0] == ["tmux", "new-window", "-a", "-c", "/repo",
                            "cd /repo && claude --resume abc --fork-session"]


def test_open_side_in_terminal_finds_the_sessions_tab(monkeypatch):
    calls = _record(monkeypatch)
    side.open_side("abc", "/repo", "terminal", pid=42)
    assert calls[0][0] == ["ps", "-o", "tty=", "-p", "42"]
    cmd, kwargs = calls[1]
    assert cmd == ["osascript", "-"]
    assert '"/dev/ttys001"' in kwargs["input"]


def test_open_side_reports_failures(monkeypatch):
    _record(monkeypatch, returncode=1, stderr="not allowed assistive access")
    with pytest.raises(RuntimeError, match="assistive access"):
        side.open_side("abc", "/repo", "terminal")


def _process_tree(monkeypatch, tree):
    """Answer `ps -o ppid=,comm=` from {pid: (ppid, comm)}; record other calls."""
    calls = []

    def run(cmd, **kwargs):
        if cmd[:3] == ["ps", "-o", "ppid=,comm="]:
            row = tree.get(int(cmd[-1]))
            out = f"{row[0]:>5} {row[1]}\n" if row else ""
            return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")
        calls.append((cmd, kwargs))
        if cmd[0] == "ps":
            return subprocess.CompletedProcess(cmd, 0, stdout="ttys001\n", stderr="")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(side.subprocess, "run", run)
    return calls


@pytest.mark.parametrize("app, expected", [
    ("/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal", "terminal"),
    ("/Applications/iTerm.app/Contents/MacOS/iTerm2", "iterm"),
    ("tmux", "tmux"),
    ("/Applications/Visual Studio Code.app/Contents/MacOS/Electron", None),
])
def test_terminal_of_walks_up_to_the_terminal(monkeypatch, app, expected):
    _process_tree(monkeypatch, {42: (41, "claude"), 41: (40, "-zsh"), 40: (30, "login"),
                                30: (1, app)})
    assert side.terminal_of(42) == expected


def test_terminal_of_a_missing_process_is_none(monkeypatch):
    _process_tree(monkeypatch, {})
    assert side.terminal_of(42) is None


def test_open_side_without_terminal_env_uses_the_process_tree(monkeypatch):
    monkeypatch.delenv("TERM_PROGRAM", raising=False)
    monkeypatch.delenv("TMUX", raising=False)
    calls = _process_tree(monkeypatch, {
        42: (40, "claude"),
        40: (30, "login"),
        30: (1, "/System/Applications/Utilities/Terminal.app/Contents/MacOS/Terminal"),
    })
    assert side.open_side("abc", "/repo", pid=42) == "terminal"
    assert calls[-1][0] == ["osascript", "-"]


def test_open_side_needs_a_known_terminal(monkeypatch):
    monkeypatch.setenv("TERM_PROGRAM", "vscode")
    monkeypatch.delenv("TMUX", raising=False)
    _process_tree(monkeypatch, {42: (1, "/Applications/Code.app/Contents/MacOS/Electron")})
    with pytest.raises(RuntimeError, match="--terminal"):
        side.open_side("abc", "/repo", pid=42)


def test_terminal_script_skips_a_window_that_has_no_tabs():
    # Settings and inspector windows have none, and "tabs of" errors on them.
    lines = side.terminal_script("claude", "/dev/ttys001").splitlines()
    loop = lines.index("    repeat with w in windows".replace("    ", "  ", 1))
    assert lines[loop + 1].strip() == "try"
    assert "tabs of w" in lines[loop + 2]
    assert "    end try" in lines


def test_open_side_prefers_an_open_gale(monkeypatch):
    asked = []
    monkeypatch.setattr(side, "gale_fork", lambda sid, cwd: asked.append((sid, cwd)) or "laptop")
    calls = _record(monkeypatch)
    assert side.open_side("abc", "/repo") == "gale (laptop)"
    assert asked == [("abc", "/repo")]
    assert calls == []


def test_open_side_falls_back_to_the_terminal_without_gale(monkeypatch):
    monkeypatch.setenv("TMUX", "/tmp/tmux-501/default,1,0")
    calls = _record(monkeypatch)
    assert side.open_side("abc", "/repo") == "tmux"
    assert calls[-1][0][:2] == ["tmux", "new-window"]


def test_a_named_terminal_skips_gale(monkeypatch):
    monkeypatch.setattr(side, "gale_fork", lambda sid, cwd: pytest.fail("asked Gale"))
    _record(monkeypatch)
    assert side.open_side("abc", "/repo", "tmux") == "tmux"


def test_terminal_gale_says_why_it_could_not(monkeypatch):
    _record(monkeypatch)
    with pytest.raises(RuntimeError, match="no Gale is open"):
        side.open_side("abc", "/repo", "gale")

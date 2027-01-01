"""`wf ai -- <claude flags>` forwards everything after `--` to the claude CLI."""
from pathlib import Path
from unittest import mock

from typer.testing import CliRunner

from workflow.ai_providers.claude import claude_command, resumes_session


def test_resumes_session_detects_resume_and_continue_flags():
    assert resumes_session(["-r"])
    assert resumes_session(["--resume", "abc"])
    assert resumes_session(["--", "-c"])
    assert resumes_session(["--from-pr=12"])
    assert not resumes_session([])
    assert not resumes_session(["--model", "opus", "-p", "hi"])


def test_claude_command_pipes_prompt_and_quotes_args():
    cmd = claude_command(Path("/t/x y.txt"), Path("/t/p.prompt"), ["--model", "opus", "-p", "say hi"])
    import shlex
    words = shlex.split(cmd)
    assert words[words.index("--transcript") + 1] == "/t/x y.txt"
    assert words[words.index("--"):] == ["--", "bash", "-c", "cat /t/p.prompt | claude --model opus -p 'say hi'"]


def test_claude_command_without_prompt_keeps_stdin_free():
    cmd = claude_command(Path("/t/x.txt"), None, ["-r"])
    assert "cat" not in cmd
    assert cmd.endswith("bash -c 'claude -r'")


class _Provider:
    name = "claude"

    def __init__(self):
        self.calls = []

    def run(self, context, issue=None, args=None, project=None):
        self.calls.append((context, args))
        self.projects = getattr(self, "projects", []) + [project]
        return ""

    def loads_wf_tools(self, args=None):
        return False


def test_claude_loads_wf_tools_unless_mcp_is_strict():
    from workflow.ai_providers.claude import ClaudeProvider

    assert ClaudeProvider().loads_wf_tools(["-c"])
    assert not ClaudeProvider().loads_wf_tools(["--strict-mcp-config", "--mcp-config", "x.json"])
    with mock.patch("workflow.ai_context.wf_tools_server", return_value=None):
        assert not ClaudeProvider().loads_wf_tools()


def _invoke(provider, argv, task=None, config=None):
    import workflow.cli as cli
    def pick(project=None):
        provider.picked = project
        return provider

    with mock.patch("workflow.ai.get_ai_provider", side_effect=pick), \
         mock.patch("workflow.deploy.job_exec.keep_awake") as provider.keep_awake, \
         mock.patch("workflow.cli.sys.platform", "darwin"), \
         mock.patch("workflow.cli.load_effective_config", return_value=config or {}), \
         mock.patch("workflow.cli.get_current_task", return_value=task), \
         mock.patch("workflow.cli.build_context", return_value="CTX", create=True), \
         mock.patch("workflow.ai_context.build_context", return_value="CTX"):
        return CliRunner().invoke(cli.app, ["ai", *argv])


def test_cli_forwards_args_after_double_dash():
    p = _Provider()
    r = _invoke(p, ["--", "-r", "abc", "--model", "opus"])
    assert r.exit_code == 0, r.output
    assert p.calls == [(None, ["-r", "abc", "--model", "opus"])]


def test_cli_keeps_the_mac_awake_for_the_session_unless_configured_off():
    import os

    p = _Provider()
    r = _invoke(p, [])
    assert r.exit_code == 0, r.output
    p.keep_awake.assert_called_once_with(os.getpid())
    r = _invoke(p, [], config={"ai": {"caffeinate": False}})
    assert r.exit_code == 0, r.output
    p.keep_awake.assert_not_called()


def test_cli_resume_skips_task_context_but_prompt_wins():
    task = mock.Mock(key="T-1")
    p = _Provider()
    with mock.patch("workflow.cli.create_ai_pid_file", create=True), \
         mock.patch("workflow.pid_manager.create_ai_pid_file"), \
         mock.patch("workflow.pid_manager.remove_ai_pid_file"), \
         mock.patch("workflow.memory.save_session"), mock.patch("workflow.memory.save_meta"):
        r = _invoke(p, ["--", "-c"], task=task)
        assert r.exit_code == 0, r.output
        assert p.calls[-1] == (None, ["-c"])
        r = _invoke(p, ["--prompt", "hello", "--", "-c"], task=task)
        assert r.exit_code == 0, r.output
        assert p.calls[-1] == ("hello", ["-c"])
        r = _invoke(p, [], task=task)
        assert r.exit_code == 0, r.output
        assert p.calls[-1] == ("CTX", [])


def test_cli_without_task_explains_tasks_except_in_print_mode():
    p = _Provider()
    with mock.patch("workflow.projects.get_current_project", return_value="acme"):
        r = _invoke(p, ["--", "-p", "hi"])
        assert r.exit_code == 0, r.output
        assert p.calls == [(None, ["-p", "hi"])]  # one answer: no task talk
        r = _invoke(p, [])
        assert r.exit_code == 0, r.output
    context, args = p.calls[-1]
    assert args == [] and context.startswith("NO ACTIVE TASK")
    assert "No wf task is in progress" in context and "--project acme" in context


def test_cli_here_uses_the_folder_project_and_drops_foreign_task(tmp_path):
    task = mock.Mock(key="OTHER-7")
    p = _Provider()
    with mock.patch("workflow.cli.project_for_path", return_value="acme", create=True), \
         mock.patch("workflow.projects.project_for_path", return_value="acme"), \
         mock.patch("workflow.projects.get_project_key", return_value="ACME"), \
         mock.patch("workflow.projects.get_default_repo", return_value=None):
        r = _invoke(p, ["--here", "--", "--model", "opus"], task=task)
    assert r.exit_code == 0, r.output
    assert p.picked == "acme"
    assert p.projects == ["acme"]
    (context, args), = p.calls
    assert args == ["--model", "opus"]
    assert "belongs to another project" in r.output
    # OTHER-7 is not acme's task: the agent is told to make its own instead.
    assert context.startswith("NO ACTIVE TASK")
    assert "OTHER-7 belongs to another project" in context
    assert "wf task create" in context and "--project acme" in context
    assert "wf done --task <KEY>" in context


def test_cli_project_flag_rejects_unknown_and_excludes_here():
    p = _Provider()
    with mock.patch("workflow.projects.get_project", return_value=None):
        r = _invoke(p, ["--project", "nope"])
    assert r.exit_code == 2 and "Unknown project" in r.output
    r = _invoke(p, ["--here", "--project", "x"])
    assert r.exit_code == 2
    assert p.calls == []


def test_runs_command_looks_only_at_the_first_argument():
    from workflow.ai_providers.claude import runs_command

    assert runs_command(["remote-control", "--name", "x"])
    assert runs_command(["--", "mcp", "list"])
    assert not runs_command([])
    assert not runs_command(["--model", "opus"])
    assert not runs_command(["-p", "doctor"])  # the prompt, not the verb
    assert not runs_command(["fix the mcp server"])


def test_cli_runs_a_claude_verb_untouched_under_the_project_account():
    task = mock.Mock(key="T-1")
    p = _Provider()
    with mock.patch("subprocess.call", return_value=3) as call, \
         mock.patch("workflow.session.apply_claude_env") as env, \
         mock.patch("workflow.projects.get_project", return_value={"name": "acme"}):
        r = _invoke(p, ["--project", "acme", "--", "remote-control", "--name", "x"], task=task)
    assert r.exit_code == 3, r.output
    call.assert_called_once_with(["claude", "remote-control", "--name", "x"])
    env.assert_called_once_with(project="acme")
    assert p.calls == []  # no session: nothing piped, no wf-tools config


def test_a_resume_of_a_conversation_without_a_transcript_is_left_out(tmp_path):
    from workflow.ai_providers.claude import without_lost_resume
    lost, kept = "ab849e0c-18bb-48f4-8b0e-35cae5ba6805", "e633a1cb-419e-4975-a999-a3c3cb59d8cf"
    (tmp_path / "projects" / "-code-app").mkdir(parents=True)
    (tmp_path / "projects" / "-code-app" / f"{kept}.jsonl").write_text("{}")
    assert without_lost_resume(["--model", "opus", "--resume", lost], tmp_path) == (["--model", "opus"], lost)
    assert without_lost_resume(["-r", lost, "--fork-session", "hi"], tmp_path) == (["hi"], lost)
    assert without_lost_resume([f"--resume={lost}"], tmp_path) == ([], lost)
    # One it has, the picker, a search term, and no resume at all: as they are.
    for args in (["--resume", kept], ["-r"], ["--resume", "the login bug"], ["-c"], []):
        assert without_lost_resume(args, tmp_path) == (args, None)

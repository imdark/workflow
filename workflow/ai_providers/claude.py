import json
import subprocess
import os
import re
import uuid
import sys
import threading
import time
import shutil
from datetime import datetime
from pathlib import Path
from workflow.ai_providers.base import AIProvider, apply_proxy_env


def get_skills_for_session(issue=None, repo_path=None, project=None):
    """Get skills from config and return as a dict"""
    from workflow.ai_context import get_ai_skills
    return get_ai_skills(issue, repo_path, project)


def skills_plugin_dir(issue, task_key, task_dir: Path, repo_path=None, project=None):
    """Write the session's wf skills as a Claude plugin; returns its directory.

    None when there are no skills or no task to file them under. Shared with
    agent jobs (see deploy.jobs), which pass it to `claude --plugin-dir`.
    """
    skills = get_skills_for_session(issue, repo_path, project)
    if not (skills and task_key):
        return None
    try:
        # Create or reuse plugin directory
        plugin_dir = task_dir / "claude-plugin"
        plugin_dir.mkdir(parents=True, exist_ok=True)

        # Create or update skills subdirectory
        skills_dir = plugin_dir / "skills"
        skills_dir.mkdir(parents=True, exist_ok=True)

        # Write plugin.json if not exists or update
        plugin_json = {
            "name": "workflow-skills",
            "version": "1.0.0",
            "skills": ["./skills/"]
        }
        import json
        plugin_json_file = plugin_dir / "plugin.json"
        plugin_json_file.write_text(json.dumps(plugin_json, indent=2))

        # Track existing skill files to detect deletions
        existing_skills = set(f.name for f in skills_dir.glob("*.md"))
        current_skills = set()

        # Create/update skill files
        for skill in skills:
            skill_filename = skill['name'].lower().replace(' ', '-').replace('/', '-') + ".md"
            current_skills.add(skill_filename)
            skill_file = skills_dir / skill_filename
            new_content = f"""---
name: {skill['name']}
description: Workflow skill - {skill['scope']} scope
---

{skill['content']}
"""
            # Only write if content changed
            if not skill_file.exists() or skill_file.read_text() != new_content:
                skill_file.write_text(new_content)

        # Remove skills that are no longer in config
        for old_skill in existing_skills - current_skills:
            (skills_dir / old_skill).unlink()

        print(f"DEBUG: Using plugin at {plugin_dir}", file=sys.stderr)
        return plugin_dir
    except Exception as e:
        print(f"DEBUG: Failed to setup plugin: {e}", file=sys.stderr)
        return None


# Claude flags that pick up an existing session. With one of these the task
# context is not piped in again: the session already has it, and a piped
# stdin would also keep `claude -r` from showing its interactive picker.
RESUME_FLAGS = {"-r", "--resume", "-c", "--continue", "--from-pr", "--desktop"}


def resumes_session(args) -> bool:
    """True when `args` (claude CLI arguments) resume or continue a session."""
    for arg in args or ():
        if arg == "--":
            continue
        if arg in RESUME_FLAGS or arg.split("=", 1)[0] in RESUME_FLAGS:
            return True
    return False


CONVERSATION_ID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", re.IGNORECASE)


def without_lost_resume(args, config_dir=None) -> tuple:
    """(args, lost): `args` without resuming a conversation that Claude has no
    transcript of, and that conversation's id; (args, None) when there is
    nothing to leave out.

    Claude writes a transcript from the first message on, so a session nobody
    wrote to has an id that `--resume` refuses ("No conversation found with
    session ID"). Only a full id is looked up: `--resume` takes a search term
    too. `config_dir` is the account's CLAUDE_CONFIG_DIR (none: ~/.claude).
    """
    args = list(args or [])
    for i, arg in enumerate(args):
        flag, eq, value = arg.partition("=")
        if flag not in ("-r", "--resume"):
            continue
        end = i + 1
        if not eq:
            value = args[end] if end < len(args) else ""
            end += 1
        if not CONVERSATION_ID.fullmatch(value):
            return args, None
        config = Path(config_dir).expanduser() if config_dir else Path.home() / ".claude"
        if any((config / "projects").glob(f"*/{value}.jsonl")):
            return args, None
        return [a for a in args[:i] + args[end:] if a != "--fork-session"], value
    return args, None


# Verbs of the claude CLI (`claude --help`, plus remote-control, which it
# does not list). They are their own programs, not sessions: remote-control
# refuses to start with --mcp-config before it, and none reads a piped prompt.
CLAUDE_COMMANDS = {
    "agents", "attach", "auth", "auto-mode", "doctor", "gateway", "import",
    "install", "kill", "logs", "mcp", "plugin", "plugins", "purge", "rc",
    "remote-control", "respawn", "rm", "setup-token", "stop", "ultrareview",
    "update", "upgrade",
}


def runs_command(args) -> bool:
    """True when `args` start with a claude verb, e.g. ["remote-control", "--name", "x"].

    Only the first argument counts: after a flag, a word may be that flag's
    value or the prompt.
    """
    args = [a for a in args or () if a != "--"]
    return bool(args) and args[0] in CLAUDE_COMMANDS


def prints_once(args) -> bool:
    """True when `args` run claude in print mode: one answer, no session to track."""
    return any(a in ("-p", "--print") or a.startswith("--print=") for a in args or ())


def claude_command(transcript_file: Path, prompt_file=None, args=None,
                   attach_socket=None) -> str:
    """The shell line that runs claude on a terminal of its own, for the
    transcript.

    `args` go to the claude CLI verbatim (after wf's own --plugin-dir).
    With a `prompt_file` its content is piped in as the first message.
    It runs under workflow.ai_attach, which passes on this terminal's later
    changes of size: `script` keeps the size it started with, so a session in
    a resizable pane went on drawing for a width the pane no longer had.
    With an `attach_socket` the session can also be seen and typed into from
    this machine.
    """
    import shlex
    from workflow.own_module import module_args
    claude = shlex.join(["claude", *(args or [])])
    if prompt_file is not None:
        inner = f"cat {shlex.quote(str(prompt_file))} | {claude}"
    else:
        inner = claude
    command = [sys.executable, *module_args("workflow.ai_attach"), "--transcript", str(transcript_file)]
    if attach_socket is not None:
        command += ["--socket", str(attach_socket)]
    return shlex.join([*command, "--", "bash", "-c", inner])


def attach_socket_for(project=None):
    """Where this session's viewers connect, when it is one NotesGraph lists
    (so there is something to click) and `ai.attach` is not turned off."""
    from workflow.ai_sessions import ID_ENV, SESSION_ENV
    session_id = os.environ.get(ID_ENV)
    # (In a terminal session NotesGraph started, which it is seen through: its id is that session's, for its hooks.)
    if not session_id or os.environ.get(SESSION_ENV) or not sys.stdin.isatty():
        return None
    try:
        from workflow.config import load_effective_config
        if (load_effective_config(project).get("ai") or {}).get("attach", True) is False:
            return None
        from workflow.ai_attach import socket_path
        return socket_path(session_id)
    except Exception:
        return None


def state_hooks_file(task_dir: Path, args, project=None):
    """A settings file with the hooks that say what this session's agent is
    doing (see workflow.ai_state); None when the session is not reported,
    `ai.report_state` is off, or the caller gives settings of their own."""
    from workflow.ai_sessions import ID_ENV
    if not os.environ.get(ID_ENV) or any(a == "--settings" or a.startswith("--settings=") for a in args or ()):
        return None
    try:
        from workflow.config import load_effective_config
        if (load_effective_config(project).get("ai") or {}).get("report_state", True) is False:
            return None
        from workflow.ai_state import hook_settings
        path = task_dir / "wf-state-hooks.json"
        path.write_text(json.dumps(hook_settings()))
        return path
    except Exception:
        return None


class ClaudeProvider(AIProvider):
    name = "claude"

    def loads_wf_tools(self, args=None) -> bool:
        # --strict-mcp-config means only the caller's own servers load.
        from workflow.ai_context import wf_tools_server
        return "--strict-mcp-config" not in (args or ()) and wf_tools_server() is not None

    def run(self, context, issue=None, args=None, project=None):
        """Run an interactive Claude session; returns the terminal transcript.

        `context` is piped in as the first message; None starts Claude with
        nothing piped (its stdin stays the terminal). `args` are passed to
        the claude CLI as given, e.g. ["-r"] or ["--model", "opus"].
        `project` picks the Claude account and skills (default: the current
        project's).
        """
        args = list(args or [])
        # Determine task directory - prefer issue key, fallback to current task or prompt-based name
        current_issue = None
        repo_path = None
        
        if issue and hasattr(issue, 'key'):
            task_dir = Path.home() / ".wf" / "tasks" / issue.key.lower()
        else:
            # Try to get current task from state
            from workflow.state import get_current_task
            current_issue = get_current_task()
            if current_issue and hasattr(current_issue, 'key'):
                task_dir = Path.home() / ".wf" / "tasks" / current_issue.key.lower()
            else:
                # Fallback: use a prompt-based hash for non-task prompts
                import hashlib
                prompt_hash = hashlib.md5((context or "").encode()).hexdigest()[:8]
                task_dir = Path.home() / ".wf" / "tasks" / f"prompt_{prompt_hash}"
        
        # Get task key for plugin naming
        task_key = None
        if issue and hasattr(issue, 'key'):
            task_key = issue.key.lower()
        elif current_issue and hasattr(current_issue, 'key'):
            task_key = current_issue.key.lower()
        
        # Try to get repo path from current working directory
        try:
            result = subprocess.run(
                ["git", "rev-parse", "--show-toplevel"],
                capture_output=True,
                text=True,
                cwd=os.getcwd()
            )
            if result.returncode == 0:
                repo_path = result.stdout.strip()
        except:
            pass
        
        plugin_dir = skills_plugin_dir(issue or current_issue, task_key, task_dir, repo_path, project)
        if plugin_dir:
            args = ["--plugin-dir", str(plugin_dir), *args]

        task_dir.mkdir(parents=True, exist_ok=True)

        # wf-tools, added to the servers Claude already has, so the prompt's
        # search_task_facts / search_past_conversations are really there; and
        # sculta, for building 3D models (shown in Gale with gale_scene).
        if "--strict-mcp-config" not in args:
            from workflow.ai_context import agent_servers
            from workflow.config import load_effective_config
            try:
                config = load_effective_config(project)
            except Exception:
                config = {}
            servers = agent_servers(config)
            if servers:
                mcp_file = task_dir / "wf-tools-mcp.json"
                mcp_file.write_text(json.dumps({"mcpServers": servers}))
                args = [f"--mcp-config={mcp_file}", *args]

        # What the agent is doing (working, waiting on the person, done) goes
        # with the session's report, for its row and for notifications.
        hooks = state_hooks_file(task_dir, args, project)
        if hooks:
            args = ["--settings", str(hooks), *args]

        # Clean up any existing prompt file from previous runs
        prompt_file = task_dir / "current.prompt"
        if prompt_file.exists():
            prompt_file.unlink()
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        transcript_file = task_dir / f"transcript_{timestamp}.txt"
        # Where the running session's terminal output goes; `wf ai` reads the
        # window title from it for NotesGraph's Sessions list.
        self.transcript_file = transcript_file
        
        try:
            if context is not None:
                prompt_file.write_text(context)

            # Route this session's model traffic through the capture proxy so
            # the real conversation is recorded, rather than the ANSI terminal
            # transcript recorded below; log it in as the current
            # project's Claude account.
            from workflow.session import apply_claude_env
            for name, value in apply_claude_env(project=project).items():
                print(f"DEBUG: {name}={value}", file=sys.stderr)

            script_cmd = claude_command(
                transcript_file,
                prompt_file if context is not None else None,
                args,
                attach_socket=attach_socket_for(project),
            )
            print(f"DEBUG: Running: {script_cmd}", file=sys.stderr)
            os.system(script_cmd)
            
            # Read the transcript from file
            transcript = ""
            if transcript_file.exists():
                transcript = transcript_file.read_text()
            
            # Generate summary in background
            if transcript and (issue or current_issue):
                target_issue = issue or current_issue
                try:
                    from workflow.memory import save_summary
                    
                    def generate_summary():
                        try:
                            prompt = f"Summarize durable decisions from this session:\n\n{transcript[:50000]}"
                            result = subprocess.run(
                                ["claude", "--print", prompt],
                                capture_output=True,
                                text=True,
                                timeout=120
                            )
                            if result.returncode == 0 and result.stdout:
                                summary_file = task_dir / "summary.txt"
                                summary_file.write_text(result.stdout)
                                print(f"DEBUG: Background summary generated", file=sys.stderr)
                        except Exception as e:
                            print(f"DEBUG: Background summary failed: {e}", file=sys.stderr)
                    
                    threading.Thread(target=generate_summary, daemon=True).start()
                except Exception as e:
                    print(f"DEBUG: Summary setup failed: {e}", file=sys.stderr)
            
            try:
                prompt_file.unlink()
            except:
                pass
            return transcript
        except Exception as e:
            print(f"DEBUG: Claude provider error: {e}", file=sys.stderr)
            return ""

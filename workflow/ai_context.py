import sys
from pathlib import Path
from typing import Optional

from workflow.recall import memory_block
from workflow.git_utils import get_repo
from workflow.rag import get_rag
from workflow.config import load_config
from workflow.own_module import module_args


def get_ai_instructions(issue, repo_path=None):
    """Get AI instructions based on scope (global, project, repo, task)"""
    from workflow.projects import get_current_project
    
    cfg = load_config()
    ai_instructions = cfg.get("ai_instructions", {})
    
    instructions = []
    
    # Global/cross-project instructions
    if "global" in ai_instructions:
        instructions.append(ai_instructions["global"])
    
    # Project-specific instructions (current project)
    current_project = get_current_project()
    if current_project and "projects" in ai_instructions:
        if current_project in ai_instructions["projects"]:
            instructions.append(ai_instructions["projects"][current_project])
    
    # Repo-level instructions
    if repo_path and "repos" in ai_instructions:
        if repo_path in ai_instructions["repos"]:
            instructions.append(ai_instructions["repos"][repo_path])
    
    # Task-level instructions
    if issue and hasattr(issue, 'key') and "tasks" in ai_instructions:
        if issue.key in ai_instructions["tasks"]:
            instructions.append(ai_instructions["tasks"][issue.key])
    
    return instructions


def get_ai_skills(issue, repo_path=None, project=None):
    """Get AI skills based on scope (global, project, repo, task).

    `project` names the project whose skills apply (default: the current one).
    """
    from workflow.projects import get_current_project
    
    cfg = load_config()
    ai_skills = cfg.get("ai_skills", {})
    
    skills = []
    
    # Global/cross-project skills
    if "global" in ai_skills:
        for name, content in ai_skills["global"].items():
            skills.append({"name": name, "content": content, "scope": "global"})
    
    # Project-specific skills (current project unless one is given)
    current_project = project or get_current_project()
    if current_project and "projects" in ai_skills:
        if current_project in ai_skills["projects"]:
            for name, content in ai_skills["projects"][current_project].items():
                skills.append({"name": name, "content": content, "scope": "project"})
    
    # Repo-level skills
    if repo_path and "repos" in ai_skills:
        if repo_path in ai_skills["repos"]:
            for name, content in ai_skills["repos"][repo_path].items():
                skills.append({"name": name, "content": content, "scope": "repo"})
    
    # Task-level skills
    if issue and hasattr(issue, 'key') and "tasks" in ai_skills:
        if issue.key in ai_skills["tasks"]:
            for name, content in ai_skills["tasks"][issue.key].items():
                skills.append({"name": name, "content": content, "scope": "task"})
    
    return skills


MEASURE_FIRST = """
MEASURE BEFORE CALLING IT DONE:
A change that claims to make something faster, smaller, cheaper or more
reliable is finished only when it is measured. Before changing anything,
record the baseline with a method you can repeat (the same command, test or
CI job; several runs when the numbers vary). After the change, measure the
same way. Put both sets of numbers, and how you took them, in the PR
description and in the task's note. A result inside the old range is
inconclusive: say so rather than calling it an improvement.

When it can't be measured here (no docker, no device, no access), ship the PR
as usual, write "Not measured" and the exact measurement still needed in its
description, then set the task to BLOCKED naming that measurement, so it
isn't counted as done until someone records the numbers.
"""

VERIFY_FIRST = """
VERIFY BEFORE CALLING IT DONE:
A check proves nothing until you have seen it fail. For each test or check
you add, break the code it covers on a scratch change, watch the check go
red, then undo the break. For a bug, name the right and the wrong end state
and see the wrong one happen before you fix it; after the fix, see the right
one the same way (for UI, through the UI, not only a unit test).

In the PR description, mark each thing you checked verified, not verified
or inconclusive. Inconclusive is not a pass. Don't loosen the bar to finish:
a skipped or disabled test, a raised limit or a new allowlist entry goes in
the PR description with its reason.
"""


def build_context(issue, query: str = None, repo_path: str = None, wf_tools: bool = False):
    """Build context using RAG for project information.

    `wf_tools` says the session has the wf-tools MCP server loaded (see
    wf_tools_server); only then does the prompt mention its tools.
    """
    rag = get_rag()
    
    # Get AI instructions
    ai_instructions = get_ai_instructions(issue, repo_path)
    
    # Note: Skills are now passed via Claude's skills system (see claude.py provider)
    # Skills are dynamically created and linked to ~/.claude/skills/ during AI sessions
    
    # Start with task information
    context_parts = []
    
    # Add AI instructions at the top
    if ai_instructions:
        context_parts.append("""
CUSTOM INSTRUCTIONS:
""")
        for i, instruction in enumerate(ai_instructions, 1):
            context_parts.append(f"{i}. {instruction}")
        context_parts.append("")
    
    # Note: Skills are now passed via Claude's skills system (see claude.py provider)
    # Skills are dynamically created and linked to ~/.claude/skills/ during AI sessions
    
    context_parts.append(f"""
TASK: {issue.key}
TITLE: {issue.title}

DESCRIPTION:
{issue.description}
""")
    
    # Get relevant project context using RAG
    if query and query.strip():
        # Use the query to retrieve relevant context
        relevant_chunks = rag.retrieve_context(query, max_chunks=5)
        if relevant_chunks:
            context_parts.append(f"""
RELEVANT PROJECT CONTEXT:
{format_retrieved_context(relevant_chunks)}
""")

    # Small, stable memory goes in the prompt; transcripts and the full fact
    # set stay behind the search_* MCP tools listed below.
    from workflow.projects import get_current_project
    memory = memory_block(issue.key, project=get_current_project(), wf_tools=wf_tools)
    if memory:
        context_parts.append(f"""
MEMORY (from earlier sessions on this task):
{memory}
""")
    
    # Runs started in the wrong repo's worktree searched, found nothing and
    # ended with no code and a task left in-progress.
    context_parts.append(f"""
BEFORE YOU START:
{_repo_check(repo_path)}
""")

    # A title-only Jira ticket (PAN-1194) ran four sessions that each ended at
    # orientation with no code: there was nothing to build from.
    if not has_description(issue.description):
        context_parts.append(f"""
THIS TASK HAS NO DESCRIPTION:
The title alone is not a spec. Unless the memory above says what to build,
don't guess from the title and don't search for code. Set the task to
BLOCKED (`wf task transition {issue.key} Blocked`, or update_task if this
task lives in NotesGraph) with a comment asking for a spec: what should
change, and how to tell it is done (`wf task comment add {issue.key} "..."`).
Say so in your answer and stop. There is nothing for `wf done` to ship.
""")
    # An unmeasured "faster build" PR was merged and its task treated as done.
    context_parts.append(MEASURE_FIRST)
    # Runs called UI work done that they never saw work (port 8080 served
    # another checkout); a test that never went red may test nothing.
    context_parts.append(VERIFY_FIRST)

    # Agents used to stop once the code worked, leaving the branch unshipped.
    context_parts.append(f"""
WHEN YOU ARE DONE:
Once the implementation is complete and verified, ship it: commit all your
changes on this branch, then run
`wf done --task {issue.key} --title "<title>" --body "<description>"`.
That pushes the branch, opens a PR and moves the task to Committed. Don't
stop before this.

Make `wf done` your last step in this checkout. Once the PR is up and the
branch has no uncommitted or unpushed work, the worktree is removed: by the
job runner when a background session ends, or by `wf prune` (run by hand
from the main checkout, or on a schedule). The branch stays. Don't
leave anything you need in the worktree that isn't committed and pushed.

The title and description are for a reviewer who hasn't seen this task or
your session. The title says what the change does, in under 70 characters
(the task key is added in front). The description says what changed and
why, how you verified it, and anything left undone, in a few short
paragraphs or bullets. Never paste the task text, your instructions or your
session log into either.

If the task needs no code change (it is only a question, or the work was all
in notes), there is nothing to commit and `wf done` leaves the task where it
is. Answer it, then end your answer with this line, so the task isn't left
open unnoticed:
"{issue.key} needs no PR: close it by hand."

If you set the task BLOCKED instead (it belongs in another repo, it has no
spec, or it waits on someone), the work is still owed, so don't use that
line. End your answer with this one, followed by what it needs (the repo
to run it in, or the answer to wait for):
"{issue.key} is blocked: do not close it."
""")

    # Only when the launcher loaded the server: sessions told about tools
    # they did not have fell back to greps and missed the task's spec.
    if wf_tools:
        context_parts.append(wf_tools_section(issue.key))

    return "\n".join(context_parts)


WF_TOOLS = "wf-tools"


def wf_tools_server() -> Optional[dict]:
    """The wf-tools MCP server as an mcpServers entry, run by this Python;
    None when it cannot load here (its MCP library is missing, say)."""
    try:
        import workflow.mcp  # noqa: F401  (same interpreter the server runs on)
    except Exception:
        return None
    return {"type": "stdio", "command": sys.executable, "args": module_args("workflow.mcp")}


# sculta (github.com/wrong-nebula/sculta): 3D modelling for agents, its MCP server run as a process of its
# own (it is GPL-3.0; nothing of it is linked into wf, Gale or NotesGraph). Pinned: a new version is taken
# when it has been looked at, not whenever npm has one.
SCULTA = "sculta"
SCULTA_PACKAGE = "sculta-3d@0.5.1"
SCULTA_ROOT = Path.home() / ".wf" / "3d"


def sculta_server(config: Optional[dict] = None) -> Optional[dict]:
    """sculta's MCP server as an mcpServers entry, its files (scripts it reads, models it exports) in
    `ai.sculta_root` (default ~/.wf/3d); None when `ai.sculta` is false or there is no npx to run it with."""
    import shutil
    ai = (config or {}).get("ai") or {}
    if ai.get("sculta", True) is False:
        return None
    npx = shutil.which("npx")
    if not npx:
        return None
    root = Path(str(ai.get("sculta_root") or SCULTA_ROOT)).expanduser()
    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError:
        return None
    return {"type": "stdio", "command": npx, "args": ["-y", "-p", SCULTA_PACKAGE, "sculta-mcp", "--root", str(root)]}


def agent_servers(config: Optional[dict] = None) -> dict:
    """The MCP servers wf adds to a Claude session of its own: wf-tools and sculta, those that can run here."""
    servers = {WF_TOOLS: wf_tools_server(), SCULTA: sculta_server(config)}
    return {name: server for name, server in servers.items() if server}


def wf_tools_section(task_key: str) -> str:
    return f"""
AVAILABLE MCP TOOLS:
The wf-tools MCP server is loaded in this session (tools named
mcp__wf-tools__<name>). Pass task_key="{task_key}" to the search tools.
- search_task_facts: Search durable facts (decisions, constraints, preferences) recorded for this task; with a query, also why things were decided in this repository's merged PRs and commits
- search_past_conversations: Full-text search over earlier captured agent sessions
- pr_status: A pull request in one call (repo_path, pr?: number, branch or task key): mergeable, review, checks, its task, and a one-line verdict. Use it instead of several `gh pr view`s
- pr_checks: Why a pull request's checks fail: each failing job, the step that failed, the end of its log
- pr_review_context: Everything a review reads at once: the task, the description, the discussion, the files and the diff
- pr_list: The repository's pull requests, each with its checks and its task
- ci_runs / ci_run: Recent GitHub Actions runs (builds, deploys), and one run's jobs with the failed step and log
- ci_workflows: The repository's CI workflows: file, what starts each, how its last run went
- agent_runs / agent_templates: NotesGraph agent and automation runs on every device (status, device, agent, since), and the templates, automations and agents they start from
- get_current_task_info: Get the current active task
- list_configured_projects: List all configured projects
- get_current_project: Get the current active project
- list_git_branches: List available git branches
- get_current_git_branch: Get the current git branch
- list_assigned_tasks: List Jira tasks assigned to you
- create_task: Create a task in a project's backend (title, description?, project?, start? when you will work on it yourself), as `wf task create` does
- list_hooks: List all configured hooks
- add_hook: Add a new hook (name, trigger, action, success_hook?, fail_hook?, condition?)
- remove_hook: Remove a hook
- execute_hook: Execute a specific hook
- list_actions: List all registered actions
- get_action_types: Get available action types
- test_notification: Send a test notification (title, message)
- get_wf_commands: Get list of available wf commands
- get_config_value: Get a configuration value
- set_config_value: Set a configuration value
- gale_scene / gale_scene_look: Build a live 3D scene in the person's Gale editor (things, models,
  lights, ground, sky, camera), changed in place call after call; they can orbit, fly or walk in it.
  For a real part or prop, model it with the sculta MCP server (mcp__sculta__eval, Z-up, metres),
  export a .glb (out: ["name.glb"], written in ~/.wf/3d or ai.sculta_root), and add it to the
  scene with "model": "<that file's full path>".

Before redoing an investigation, search past conversations: an earlier
session may already have the answer.
"""

def repo_name(repo_path: str = None):
    """The repo's name from its origin remote, else its folder; None without a path."""
    if not repo_path:
        return None
    import subprocess
    from pathlib import Path
    try:
        url = subprocess.run(["git", "-C", repo_path, "remote", "get-url", "origin"],
                             capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        url = ""
    if url:
        name = url.rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1]
        return name[:-4] if name.endswith(".git") else name
    return Path(repo_path).name


def has_description(description) -> bool:
    """True when the text says something beyond whitespace and bare markdown headings.

    Task templates seed an empty "## Description\\n\\n## Notes" skeleton.
    """
    return any(line.strip() and not line.lstrip().startswith("#")
               for line in (description or "").splitlines())


def _repo_check(repo_path: str = None) -> str:
    name = repo_name(repo_path)
    where = (f"This session runs in a checkout of the {name} repo." if name else
             "Find out which repo this checkout is (`git remote get-url origin`).")
    return f"""{where} Before searching for
code, check that the task's feature belongs to this repo. If it, or a
subtask it needs, plainly belongs to another repo or project (say, an app
feature in a tooling repo), use the file-task-elsewhere skill: it asks the
user, files the task there with `wf task create --repo <name>` and lists it
in today's journal. When the whole task was elsewhere, this branch has
nothing to ship: skip `wf done`, say so in your answer, and stop."""


def format_retrieved_context(chunks: list) -> str:
    """Format retrieved chunks for context"""
    if not chunks:
        return "No specific project context available."
    
    context_parts = []
    for chunk in chunks:
        context_parts.append(f"""
### {chunk['title']} (Category: {chunk['category']}, Relevance: {chunk.get('similarity_score', 0):.2f})
{chunk['content']}
""")
    
    return "\n".join(context_parts)


def no_task_context(project=None, dropped_task=None) -> str:
    """What to tell an agent that starts with no task of its own.

    `dropped_task` is the key of a current task that belongs to another
    project, so the session runs without it. The agent is told how work is
    tracked here: a task per piece of work, `wf start` it, `wf done` it
    before moving on.
    """
    project_opt = f" --project {project}" if project else ""
    where = f"Project: {project}." if project else "No wf project is set."
    if dropped_task:
        why = (f"The current wf task {dropped_task} belongs to another project, "
               f"so this session does not work on it.")
    else:
        why = "No wf task is in progress."
    return f"""NO ACTIVE TASK
{where} {why}

Work here is tracked as wf tasks, one per piece of work. When the user gives
you something to build or fix (not a question or a quick answer):
1. Create a task for it and keep its key:
   `KEY=$(wf task create "<title>" -d "<what and why>"{project_opt} -q)`
   (--quiet prints only the key; without it the key is the last line, `Key: <KEY>`).
   Never trim its output with head/tail before you have the key; say the key in
   your next message so it is in the conversation.
2. Start it: `wf start <KEY>` moves it to In Progress and creates the branch.
3. When the work is done and verified, commit on that branch and run
   `wf done --task <KEY> --title "<title>" --body "<description>"`: that
   pushes, opens a PR and moves the task to Committed.
4. Before taking on a different piece of work, finish the current one with
   `wf done` first (or `wf switch <KEY>` to pick up an existing task).
The title says what the change does, in under 70 characters; the body says
what changed, why, and how you verified it. Never paste the task text or your
session log into either.
"""

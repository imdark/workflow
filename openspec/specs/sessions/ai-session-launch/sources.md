# ai-session-launch: sources

## Code

- `workflow/cli.py`: the `wf ai` command (`ai`): its options, the session's project, the choice of first message, the PID file, saving the session; and when it may ask for a project (`asks_project`).
- `workflow/ai.py`: the provider for `ai.provider` (`get_ai_provider`), and the older start used by the `open_ai_console` action (`launch_ai_session`).
- `workflow/ai_context.py`: the task context and its sections (`build_context`, `MEASURE_FIRST`, `VERIFY_FIRST`, `_repo_check`, `repo_name`, `has_description`, `wf_tools_section`), the no-task text (`no_task_context`), and wf's MCP servers (`wf_tools_server`, `sculta_server`, `agent_servers`, `SCULTA_PACKAGE`, `SCULTA_ROOT`).
- `workflow/ai_providers/base.py`: the provider interface (`AIProvider`, `loads_wf_tools`) and the proxy variables (`apply_proxy_env`).
- `workflow/ai_providers/claude.py`: the Claude provider (`ClaudeProvider.run`): the session folder, the arguments wf adds, the command line (`claude_command`); which arguments resume, print once or are a verb (`RESUME_FLAGS`, `resumes_session`, `prints_once`, `CLAUDE_COMMANDS`, `runs_command`); dropping a lost resume (`without_lost_resume`).
- `workflow/ai_providers/opencode.py`: the opencode provider, started in a new tmux session.
- `workflow/ai_providers/flow.py`: the flow provider, run under `script`.
- `workflow/session.py`: the session's environment (`apply_claude_env`).
- `workflow/ai_sessions.py`: the `x-wf-session` header line (`tag_requests`, `SESSION_HEADER`, `CUSTOM_HEADERS_ENV`).
- `workflow/project_ask.py`: the question about a folder no project has, and the new project made from it (`ask_project`, `too_wide`, `folder_of`, `base_branch`, `new_project`).
- `workflow/git_utils.py`: which local branch an added repository's `base_branch` is (`get_default_branch`, `get_available_branches`).
- `workflow/projects.py`: the project whose repositories hold a folder (`project_for_path`), the session's pinned project (`PROJECT_ENV`, `session_project`) and a project's key (`get_project_key`).
- `workflow/pid_manager.py`: the PID file (`create_ai_pid_file`, `remove_ai_pid_file`, `get_pid_file_path`).
- `workflow/memory.py`: `session.md`, `summary.md` and `meta.json` under `~/.wf/memory/<KEY>/` (`save_session`, `save_summary`, `save_meta`).
- `workflow/deploy/job_exec.py`: the `caffeinate` call (`keep_awake`).
- `workflow/actions/ai.py`: the `open_ai_console` action (`AIConsoleAction`).
- `workflow/rag.py`: the project index the older start retrieves from (`ContextRAG.retrieve_context`, `update_rag_with_session`).
- `workflow/own_module.py`: how wf's own Python is told to run a wf module (`module_args`).

## Tests

- `tests/test_ai_passthrough.py`: arguments after `--`, resume flags, the choice of first message, `--here` and `--project`, a foreign task, claude verbs, keeping the Mac awake, a resume with no transcript, the command line with and without a context.
- `tests/test_recall.py`: the task context: memory, the wf-tools section only when loaded, the repository check, a task with no description, the measure and verify rules, the closing lines, and the wf-tools server entry.
- `tests/test_project_ask.py`: the question, the folder added, a new project, folders too wide to ask about, and who is asked.
- `tests/test_session_project.py`: `WF_PROJECT` set for the session's project.
- `tests/test_sculta_server.py`: the `sculta` server entry, its folder, and when it is left out.
- `tests/test_agent_watch.py`: the `x-wf-session` line in `ANTHROPIC_CUSTOM_HEADERS` (`test_the_harness_names_the_session_in_its_requests`).

## Related specs

- `sessions/ai-instructions-and-skills`: the `CUSTOM INSTRUCTIONS` section's content and the skills plugin passed with `--plugin-dir`.
- `sessions/ai-session-sharing`: the session's id, its report to NotesGraph, the state hooks passed with `--settings`, and the shared terminal that replaces `script`.
- `sessions/claude-accounts`: which `CLAUDE_CONFIG_DIR` a project gets.
- `memory/conversation-capture`: the proxy variables set for a session and what the proxy does with the `x-wf-session` header.
- `memory/memory-recall`: the content of the `MEMORY` section.
- `tasks/project-resolution`: how `WF_PROJECT`, the folder and the current project rank for every other wf command.
- `tools/wf-tools-mcp`: the wf-tools server and its tools; `wf ai-mcp-config` and `wf ai-mcp-status`.
- `setup/install-and-config`: the `claude` shell alias (`wf ai --here --`) and `~/.wf/config.yaml`.
- `setup/monitors-and-actions`: actions, of which `open_ai_console` is one.
- `branches/task-start`: `wf start`, which sets the current task and reads the PID file.
- `branches/worktree-prune`: which reads the PID file before removing a worktree.
- `shipping/shipping-stages`: `wf done`, which the context tells the agent to run.
- `runner/agent-job-runner`: agent jobs, which build the same task context and keep the Mac awake the same way.
- `safety/run-hardening`: the flag wf's Python gets when it runs a wf module.

## Requirements with no test

- The command's status lines go to standard error.
- A session's exit code is not passed on.
- The session's project is the one named, the folder's, or the current one: `--here` in a folder no project has.
- A session at a terminal in a folder no project has asks for its project: that `wf ai` itself asks, `-h`, `--help`, `-v`, and a session whose `WF_PROJECT` is set.
- The answer puts the folder in a project: the two messages.
- The added folder's base branch is taken from its local branches: the order `main`, `master`, `develop`, `dev`, `development`, and `main` when the branches cannot be read.
- The Mac stays awake while the command runs: the `caffeinate` arguments, a claude verb, and a machine with no `caffeinate`.
- The provider is chosen by ai.provider.
- The task context has fixed sections in a fixed order: only the place of the measure and verify sections before `WHEN YOU ARE DONE` is tested.
- The agent is told to ship with wf done and how to end its answer: the `wf done` line and the 70 characters.
- A session with no task is told how work is tracked: "No wf project is set." and the `wf start` step.
- A Claude session gets wf's MCP servers: writing `wf-tools-mcp.json` and passing `--mcp-config`.
- wf's own arguments come before the caller's.
- A session's files are kept in a folder named for its task.
- Claude is run through a shell with the context piped in: only the command line is tested, not the run.
- The session's environment names its account, proxy, project and session: the proxy variables and `CLAUDE_CONFIG_DIR` in this call (each is tested on its own in its capability).
- A session on a task is tracked in a PID file.
- The session is saved under its task when it ends.
- The opencode and flow providers take only the context.
- The open_ai_console action starts a session with retrieved project context.

## Open questions

- The Claude provider starts a background summary when a session on a task ends (`claude --print` on the first 50,000 characters of the transcript, 120 second limit, written to `summary.txt` in the session's folder). It runs on a daemon thread and `wf ai` exits right after, so the file is normally not written, and `wf ai` never reads it. `wf ai` still prints "Summary will be generated in background...". Whether this summary is still wanted beside the memory ladder is undecided, so it is not a requirement.
- When `--here` or `--project` leaves out a current task of another project, the Claude provider still falls back to the current wf task for the session's folder and its task-scoped skills. Whether the session's files should then go under `prompt_<hash>` is undecided.
- `wf ai --project <name>` builds the context before `WF_PROJECT` is set, so the project-scoped instructions and the project's memory are those of the current project, while skills, account and provider are the named project's. Should the context follow the session's project too?
- A `wf ai` with no current task removes the PID file of a session on a task that runs in the same repository (see the requirement). Should it remove only a file it wrote?
- `OPENCODE_INTEGRATION.md` documents `wf ai-provider opencode` and `wf set-config ai.provider`. Neither command exists in `workflow/cli.py`; the setting is `ai.provider` in the config file. Which is meant?
- The opencode and flow providers do not handle a missing context (a resume, or print mode with no task): opencode is started with no prompt value and fails, and flow fails to write the prompt and returns nothing. Both are untested. Should they start with no first message, as Claude does?
- The opencode provider starts opencode in the session's folder under `~/.wf/tasks/`, not in the repository. Whether that is wanted is unclear.
- After its session, the `open_ai_console` path runs the provider a second time with the whole transcript and a request for "learnings", and adds what comes back to the project index. With the Claude provider that is a second interactive session. It is left out of the requirements until someone says it is meant.
- The Claude provider prints its own `DEBUG:` lines (the variables it set, the command it runs, the plugin folder) on standard error whether or not `WF_DEBUG` is set. Should they follow `WF_DEBUG` as the command's own do?
- The lines printed while a session is saved ("Starting session save for <KEY>...", "Session saved successfully for <KEY>"), the unknown-provider warning and the capture proxy warning go to standard output, so `wf ai -- -p` on a task does not give the provider's answer alone there. The command's own comment says status goes to standard error for that reason. Should these lines move?
- The unknown-provider warning is printed twice for a session on a task, because the provider is looked up once for the context and once to run it.
- `build_context` loads or builds the project index (`~/.wf/rag_context`) on every call, although `wf ai` gives no query and so retrieves nothing from it. Is that load still needed?
- The older start (`launch_ai_session`) is also called from `commands/ai.py` and `workflow/cli_clean.py`, neither of which `workflow/cli.py` mounts as a command. Only the `open_ai_console` action is specified here. Are those two files still in use?

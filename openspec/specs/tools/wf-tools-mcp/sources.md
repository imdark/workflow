# wf-tools-mcp: sources

## Code

- `workflow/mcp.py`: the server and every tool in this spec; the `install` argument; the `Error:` wrappers (`_pr_tool`, `_runs_tool`).
- `workflow/agent_runs.py`: run and template listings, the `since` ages, the trigger phrases, the text the commands print (`agent_runs`, `agent_templates`, `since_iso`, `format_runs`, `format_templates`, `client_from_config`).
- `workflow/cli_agent.py`: `wf agent runs` and `wf agent templates` (`agent_runs_cmd`, `agent_templates_cmd`, `_runs_call`).
- `workflow/ai_context.py`: the server entry wf offers (`wf_tools_server`, `agent_servers`).
- `workflow/own_module.py`: the arguments that start one of wf's modules (`module_args`).
- `workflow/deploy/jobs.py`: the tools a run may call without asking (`WF_TOOLS_ALLOWED`, `wf_tools_mcp`, `claude_code_argv`), and the NotesGraph client whose errors the run tools return (`JobClient._request`).
- `workflow/cli.py`: `wf ai-mcp-config` and `wf ai-mcp-status` (`ai_mcp_config`, `ai_mcp_status`).
- `workflow/recall.py`: what the two search tools call (`search_facts`, `search_conversations`).
- `workflow/git_facts.py`: the key of the repository the server runs in (`repo_key`).
- `workflow/state.py`: the current task, in `~/.wf/state.yaml` (`get_current_task`).
- `workflow/projects.py`: the `projects` map (`list_projects`), and the function the `get_current_project` tool hides (`get_current_project`).
- `workflow/hooks.py`: what the hook tools call (`HookManager`), with the skip on a condition and the chain.
- `workflow/actions/registry.py`: what `list_actions` and `test_notification` call (`ActionRegistry`).
- `workflow/actions/notification.py`: the notification `test_notification` sends.
- `workflow/actions/base.py`: the action types wf defines (`ActionType`).
- `workflow/config.py`: the config file the config tools read and write (`load_config`, `save_config`, `get_custom_fields`).
- `workflow/backends/__init__.py`: which task backend `list_assigned_tasks` asks (`get_backend`).
- `workflow/git_utils.py`: the local branch list (`get_available_branches`).
- `workflow/lint.py`: what the `lint` tool calls (`lint_repo`, `LintError`).
- `workflow/pr.py`: what the pull request and CI tools call (`pr_summary`, `pr_list`, `pr_checks`, `pr_review`, `ci_runs`, `ci_run`, `ci_workflows`, `PrError`).
- `workflow/gale_mcp.py`: the `gale_*` tools, registered on this server.
- `workflow/code_index.py`: `find_references` and `find_definition`, registered on this server.

## Tests

- `tests/test_agent_runs.py`: run listings, filters, `since`, templates, agents in use, trigger phrases, the commands' text and JSON, exit code 2, and three names on the allowed list.
- `tests/test_pr.py`: `pr_status` and `pr_checks` through the server, and the pull request readers on the allowed list.
- `tests/test_lint.py`: the `lint` tool's report and its error.
- `tests/test_git_facts.py`: `search_task_facts` searching the repository the server runs in.
- `tests/test_recall.py`: the server entry runs on wf's own Python.
- `tests/test_own_module.py`: the server started beside a planted module runs nothing from that folder.
- `tests/test_ai_passthrough.py`: wf has no server to offer when its module cannot load.
- `tests/test_agent_claude_code.py`: a workflow job's allowed tools hold the two search tools.

## Related specs

- `tools/gale-control`: the `gale_*` tools registered on this server.
- `tools/code-index`: `find_references` and `find_definition`, registered on this server.
- `notes-graph: runners/gale-bridge`: the gateway the `gale_*` tools call through.
- `gale: platform/remote-control`: what a Gale does for each call the `gale_*` tools make.
- `memory/memory-recall`: what a fact search and a conversation search match and return.
- `shipping/pull-requests-and-ci`: what the pull request and CI answers hold, and the `wf pr` commands.
- `shipping/lint-and-second-opinion`: how lint steps are configured and run.
- `tasks/task-management`: `wf task create`, which `create_task` runs.
- `tasks/task-backends`: where assigned tasks come from.
- `setup/aliases-hooks-variables`: what a hook is, how its condition is judged and how one runs.
- `setup/monitors-and-actions`: actions and notifications.
- `setup/install-and-config`: the keys of `~/.wf/config.yaml`.
- `sessions/ai-session-launch`: `wf ai` adding the server to a session, and the prompt section that names its tools.
- `runner/agent-job-runner`: a workflow job being given the server.
- `safety/run-hardening`: starting the server without importing from the folder it runs in.
- `notes-graph: agents/agent-run-lifecycle`: the workspace's run listing that `agent_runs` reads.
- `notes-graph: automations/automations`: the automation and template listings that `agent_templates` reads.
- `notes-graph: platform/access-tokens`: the token both listings are read with.

## Requirements with no test

- The install argument prints a config entry and serves nothing.
- get_current_task_info returns the current task.
- search_past_conversations searches captured sessions: the tool itself; the search it calls is tested under `memory/memory-recall`.
- Projects and custom fields are listed from the config.
- Branch tools read a repository's local branches.
- list_assigned_tasks lists at most 20 tasks from the task backend.
- create_task files a task through wf task create.
- Hook tools read and change the hooks file.
- execute_hook runs a hook and returns what happened.
- execute_hook skips a hook whose condition is not met.
- Action tools report the server's own actions and a fixed list of types.
- test_notification sends a desktop notification.
- get_wf_commands returns a fixed command list.
- get_config_value reads one top-level config key.
- set_config_value writes one top-level config key.
- Pull request tools answer in JSON or with the error: only `pr_status` and `pr_checks` are called through the server.
- CI tools answer in JSON or with the error: none is called through the server; what they call is tested under `shipping/pull-requests-and-ci`.
- A run listing that cannot be read says why: the tools' `Error:` answer; the commands' exit code is tested.
- wf ai-mcp-config prints a config entry for the server.
- wf ai-mcp-status says whether the server loads.

## Open questions

- The `get_current_project` tool is registered but cannot answer: its own name hides the function it means to call, so it calls itself (or, with an MCP library that wraps tools, an object that cannot be called) and fails. It is left out of the requirements. The prompt section in `workflow/ai_context.py` and `wf ai-mcp-config` both advertise it. Should it be fixed or removed?
- `wf ai-mcp-config` prints a path to `mcp.py` beside the `workflow` package folder, where no such file is. The server is `workflow/mcp.py`. Should the command print the entry wf itself uses?
- `wf ai-mcp-config` lists 17 tools; the server has more (the search, lint, pull request, CI, run and Gale tools are missing from the list).
- `wf ai-mcp-status` and both printed config entries use the `python` on `PATH`, while wf starts the server with its own interpreter. Which is meant for a client outside wf?
- `list_assigned_tasks` is described to the agent as "from Jira" but uses whichever backend `task_backend` names, and it reads the global config, so a project that sets its own backend is not followed. Is that wanted?
- `get_action_types` describes seven action types; `workflow/actions/base.py` defines thirteen.
- `list_actions` shows only what was registered inside the server's own process, which is nothing until `test_notification` has been called. Whether it was meant to list configured actions is unclear.
- `add_hook` on a name that exists also prints a line to standard output (from `workflow/hooks.py`), which in this server is the MCP channel.
- `get_current_task_info`, `list_configured_projects` and `get_custom_fields_list` do not turn a failure into `Error:` (a missing config file, say); the MCP library reports it instead. `lint`, the pull request tools and the run tools turn only their own kind of error into `Error:`.
- Mismatch with `notes-graph: agents/agent-run-lifecycle`: the run tools and `wf agent runs` have no mark for the statuses `held` and `moved`, so such a run is listed with `?`.

# run-hardening: sources

## Code

- `workflow/deploy/fetch_guard.py`: the fetch guard: the site of a URL (`site`), the count from the transcript (`failures_by_site`), the limit (`MAX_FAILURES`) and the answer (`decision`, `main`).
- `workflow/own_module.py`: the flag (`SAFE_PATH`) and the command for one of wf's modules (`module_args`).
- `wf`: the launcher script, which picks `-P` or `-I` itself.
- `workflow/deploy/jobs.py`: attaches the fetch guard to every run (`run_settings`) and starts a run's hooks and MCP servers with the flag; starts the job executor without it (`_launch`).
- `workflow/deploy/plan_work.py`: the plan step's path hook command (`hook_settings`).
- `workflow/ai_state.py`: the state hook command (`hook_settings`).
- `workflow/ai_context.py`: the `wf-tools` server entry (`wf_tools_server`).
- `workflow/mcp.py`: the `wf task create` the tools server runs when `wf` is not on `PATH`.
- `workflow/cli_ssh.py`: registers the `ssh` MCP server.
- `workflow/cli_screen.py`: registers the `screen` MCP server.
- `workflow/browser_client.py`: starts the browser daemon.
- `workflow/cli.py`: starts the browser daemon from `wf browser`.
- `workflow/proxy/daemon.py`: starts the capture proxy daemon.
- `workflow/ai_providers/claude.py`: the wrapper that shares a `wf ai` session's terminal.
- `workflow/deploy/supervisor.py`: the installed services' commands, with a plain `-m` (`serve_command`, `terminal_command`).
- `workflow/ssh_mcp.py`: starts the SSH daemon in `~/.wf/ssh`, with a plain `-m` (`start_daemon`).

## Tests

- `tests/test_fetch_guard.py`: the site of a URL, the count, the refusal, never failing, running as a module.
- `tests/test_own_module.py`: the hooks, the tools server and the launcher beside a planted `json.py`; the list of starts without the flag; argument order.

## Related specs

- `safety/push-guard`: the other `PreToolUse` hook every run has.
- `runner/agent-run-interaction`: the steering hooks of a run.
- `runner/multi-agent-plans`: the plan step's path hook.
- `runner/agent-job-runner`: how a run's settings and MCP servers are put together, and the job executor.
- `runner/agent-service`: the installed services and the folder they start in.
- `sessions/ai-session-sharing`: the state hook and the shared terminal of a `wf ai` session.
- `tools/wf-tools-mcp`, `tools/ssh-sessions`, `tools/screen-control`, `tools/browser-control`: the servers and daemons started this way.
- `memory/conversation-capture`: the capture proxy daemon.

## Requirements with no test

- Every agent run has the fetch guard on WebFetch: the matcher and the 10 second timeout.
- Failed fetches are counted per site from the run's transcript: that a success does not lower the count, and a failed fetch of a URL with no host.
- A fetch to a site that failed twice is refused: the wording of the reason beyond the site's name.
- Other fetches go ahead unasked: a URL with no host.
- The fetch guard never stops a fetch by failing: input that is JSON but not an object, and input that names no transcript.
- wf starts its own modules with the current folder off the import path: which flag is used on which Python version.
- wf's MCP servers and background helpers do not run the repository's Python: only the `wf-tools` server is run beside a planted module; the others are covered by the source search alone.

## Open questions

- The test that lists the starts without the flag says they start "in a folder of wf's own: the runner's, or ~/.wf". The runner's folder is the one given to `wf agent install --cwd` or `wf terminal install --cwd`, which is where runs and harnesses work and can be a project's checkout. Whether the installed services and the job executor should use the flag too is undecided.
- The fetch guard counts only hosts that match after `www.` is taken off, so `shop.example.com` and `example.com` are counted apart. Whether subdomains of one site should share a count is undecided.

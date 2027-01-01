# conversation-capture: sources

## Code

- `workflow/proxy/server.py`: the proxy (`CaptureProxy`): routes, forwarding, header lists, capture, the one-system-prompt rule, the idle loop and the backfill timer.
- `workflow/proxy/protocols.py`: which path is which protocol (`detect_protocol`), requests into turns (`normalize_request`), replies rebuilt from the body (`ResponseAssembler`).
- `workflow/proxy/identity.py`: the session id (`resolve_session_id`), the agent's name (`resolve_agent`), the task, project and repository (`resolve_workflow_context`).
- `workflow/proxy/daemon.py`: start, stop and status of the background process, the pid and log files, the exports (`env_for_agents`).
- `workflow/cli_proxy.py`: the `wf proxy` commands (`proxy_start`, `proxy_stop`, `proxy_status`, `proxy_env`, `proxy_logs`).
- `workflow/agent_watch.py`: the answers behind `/_wf/watch` (`Watch`), the limits of each op, where transcripts are looked for (`config_dirs`, `transcript_path`), and the link file (`record_link`).
- `workflow/ai_providers/base.py`: routing a session wf starts through the proxy (`apply_proxy_env`).
- `workflow/session.py`: where that routing is applied to a Claude launch (`apply_claude_env`).
- `workflow/deploy/jobs.py`: an agent run's Claude gets the same environment (`apply_claude_env`).
- `workflow/deploy/terminal_serve.py`: a served Claude terminal gets the same environment (`apply_claude_env`).
- `workflow/ai_sessions.py`: the `x-wf-session` header and how a harness is told to send it (`SESSION_HEADER`, `tag_requests`).
- `workflow/projects.py`: the current project's repository that holds a folder (`get_cwd_repo`).
- `workflow/conversation_store/base.py`: the turn and session records the proxy writes, and the comparison of turns (`reconcile`).
- `docs/CONVERSATION_CAPTURE.md`: the user guide; its first part describes the proxy.

## Tests

- `tests/test_proxy_capture.py`: protocols, turns, the rebuilt reply, forwarding and capture through a fake provider, the changing system prompt.
- `tests/test_ssh_files.py`: the `fetch` op.
- `tests/test_agent_watch.py`: the watch ops, the link file, the `x-wf-session` header kept from the provider, `/_wf/watch` through the proxy.
- `tests/test_ladder_calls.py`: the background proxy's environment (`test_the_daemon_does_not_inherit_its_own_address`).
- `tests/test_credential_proxy.py`: the variables a process that outlives a task run loses (`test_a_process_that_outlives_the_run_gets_none_of_it`).

## Related specs

- `memory/conversation-stores`: where the turns go, and how two turns are judged the same.
- `memory/memory-ladder`: what the summarizer does with a session the proxy hands over, and the cleaned copy of a transcript it reads (`workflow/proxy/sanitize.py`).
- `sessions/ai-session-launch`: `wf ai`, which starts sessions with the proxy's address and the `x-wf-session` header.
- `sessions/claude-accounts`: the Claude config folders whose transcripts the watch ops read.
- `terminals/direct-terminal-channel`: the same watch ops over a data channel, limited to one wf session.
- `runner/device-registry`: `wf deploy tunnel`, which refuses to open a tunnel when the proxy is not running.
- `setup/install-and-config`: `~/.wf/config.yaml`, which holds the `proxy` keys.
- `gale: terminals/agent-watch-board`: the editor's board of watched agent sessions, which reads `/_wf/watch`.

## Requirements with no test

- The proxy listens on a local address and forwards what it does not serve itself: the 1 GiB limit, and methods and paths other than `POST /v1/messages`.
- The provider is chosen from the path: the tests use one address for both providers.
- An agent-name prefix is taken off the path.
- Request headers pass through, except connection headers and the wf session header: only `x-wf-session` is tested.
- The reply is passed back as it arrives: the dropped response headers, redirects and the connect limit.
- A provider that cannot be reached gives a 502.
- Only successful model calls are recorded: a status of 400 or more, and a body that is not a JSON object.
- An Anthropic request is split into turns in the order it was sent: `thinking` and `image` blocks, and blocks of other types.
- OpenAI requests map to the same turns: the `developer` role and a string `input`.
- The reply is rebuilt from the response body: streamed `openai-chat` and `openai-responses` replies, buffered Anthropic and Responses bodies, and thinking text.
- A client that hangs up does not lose the reply.
- A failure to record never fails the request.
- A conversation is known by the agent's own session id: the order of the headers and the derived id.
- The agent is named from the path or the user agent.
- A session carries the task, project and repository that were current.
- /_wf/health reports the proxy's state.
- /_wf/sessions lists captured sessions.
- /_wf/watch answers questions about agent sessions: the 400 for a body that is not JSON, and the wording of the errors.
- An error while answering a watch request is an answer.
- A conversation's transcript is found in the Claude config folders: the list of folders (the tests pass their own).
- The sessions op lists a wf session's conversations: the list without `wf`.
- The transcript op returns whole lines from a byte offset: a `from` past the end of the file.
- The changes op lists the repositories a session works in: the limit of 400 paths, and a session with no repository.
- Each changed file comes with its kind and line counts: renamed files and null counts.
- Large and binary files are not sent by the file op.
- The log op lists the commits made in a time span: the limit of 200 commits.
- The peek and pasted ops are asked by wf session: the wording of the errors.
- The peek op shows a file or folder the session has to do with: the 8 MiB and 500 entry limits.
- wf proxy start runs the proxy as a background process: the test starts a process that exits and checks only its environment.
- wf proxy start --foreground runs the proxy in the terminal.
- wf proxy stop ends the proxy.
- wf proxy status shows what is running.
- wf proxy env prints the settings that route an agent through the proxy.
- wf proxy logs shows the end of the log.
- Sessions that wf starts go through the proxy.
- Quiet sessions are handed to the summarizer.
- Summaries that were missed are retried on a timer.
- A retry pass is reported in the log.

## Open questions

- `docs/CONVERSATION_CAPTURE.md` says history is matched as a prefix and that everything after the point where it diverges counts as new. The code counts how often each turn occurs and adds the ones the store has fewer of, wherever they are. Should the document be brought in line?
- The same document says `wf proxy stop` waits so that open sessions are summarized before exit. The code waits 10 seconds and then kills the process, and one summary call may take up to 180 seconds, so a summary can be cut off. Is 10 seconds the wait that is wanted?
- A streamed Anthropic reply has its thinking text joined into the one `assistant` turn. When the next request sends that reply back, the thinking is a turn of its own. The two do not compare as the same, so a reply with thinking is stored twice. Is that wanted?
- The task, project and repository of a session are those of the proxy process, not of the agent that made the call: the repository is where the proxy was started. A proxy that serves sessions in several repositories records the same one for all of them. Is that wanted?
- `system` turns are taken only from the first request of a session that has one. For OpenAI clients this also drops system or developer messages added later in a conversation. Is that meant?
- An `openai-chat` message of role `developer` is recorded with the role `developer`, while an `openai-responses` one is recorded as `system`. Should the two agree?
- A path `/<name>/messages` with no `/v1` names the agent and is recorded, but is forwarded with its prefix, which a provider does not serve. Should the prefix be taken off there too?
- With `--foreground`, `wf proxy start` prints that it is listening and returns at once when a proxy is already running, without saying that it did not start. Should it say so?

# memory-ladder: sources

## Code

- `workflow/ladder.py`: the three steps (`summarize_session`, `extract_facts`, `build_rollup`), their prompts, the provider call and its accounts (`_run_llm`, `_claude_config_dirs`, `_env`), the sign-in check (`_SIGNED_OUT`), the status file, the ladder's own calls (`is_own_call`), missed sessions (`missed_sessions`, `summarize_missed`), parsing facts (`_parse_facts`, `_normalize`).
- `workflow/proxy/sanitize.py`: the cleaned copy of a transcript (`clean_text`, `clean_turns`, `render_transcript`) and the harness prompts that are left out (`is_internal_prompt`).
- `workflow/cli_proxy.py`: `wf mem summarize`, `wf mem facts`, `wf mem rollup`, and the summarizer line of `wf proxy status` (`_print_summarizer_status`).
- `workflow/proxy/server.py`: where the proxy calls the ladder: quiet sessions, shutdown and the backfill timer.
- `workflow/proxy/daemon.py`: the proxy's own address, which a ladder call must not use (`base_url`).
- `workflow/claude_accounts.py`: a project's Claude account (`config_dir_for_project`).
- `docs/CONVERSATION_CAPTURE.md`: the user guide: "The summarization ladder".

## Tests

- `tests/test_ladder_calls.py`: the call's environment, model and arguments, the ladder's own calls, the system prompt left out of the transcript.
- `tests/test_credential_proxy.py`: a call made in a task run with a credential proxy (`test_a_ladder_call_in_the_run_is_not_captured`).
- `tests/test_ladder_signin.py`: accounts tried in order, the messages for a failed call, the status file, missed sessions and catching up.
- `tests/test_proxy_capture.py`: the cleaning of text, harness prompts, the cut of a long tool result.

## Related specs

- `memory/conversation-capture`: the proxy, which hands quiet sessions to the ladder and retries missed ones on a timer.
- `memory/conversation-stores`: where summaries are saved, and publishing a conversation to NotesGraph.
- `memory/memory-recall`: puts the briefing and the facts into a session, and reads facts from git history with the same provider call.
- `memory/learn-from-runs`: uses the same provider call for its proposals.
- `sessions/claude-accounts`: a Claude login per project.
- `setup/install-and-config`: `~/.wf/config.yaml`, which holds `ai.provider` and the `proxy.ladder` keys.

## Requirements with no test

- A session is summarized once, when it is long enough: the `enabled` switch and the skip of a session that already has a summary.
- A user turn the harness wrote is not part of the transcript: every pattern but `[SUGGESTION MODE` and the recap prompt.
- Harness wrappers and wf's own memory are cut out of the text: every wrapper but `system-reminder` and `wf-memory`, and data URIs.
- A very long transcript loses its middle.
- Each step is one provider call with no tools: `opencode`, `flow` and the 180 second limit.
- Claude accounts are tried in order until one is signed in: the current project's account for a session with no project.
- A call with every account signed out says how to sign in: every wording but "Not logged in".
- A failed call says why: a provider that is not installed, one that runs out of time, and one that prints nothing.
- The summarizer's last outcome is kept in a file: the line in `wf proxy status`.
- A session summary is also appended to the task's memory folder.
- Facts are extracted after the summary: the tests see the call made, but no fact saved.
- A fact has a type, a text and a confidence.
- A fact the task already has is not saved again.
- The task briefing is rebuilt every few sessions.
- The conversation is published after its summary.
- wf mem summarize runs the ladder by hand.
- wf mem summarize --missed catches up: the command; catching up itself is tested.
- wf mem facts lists a task's facts.
- wf mem rollup shows or rebuilds a task's briefing.

## Open questions

- For a session with no task, the facts it is compared with are those of every task in the store, and its own are saved with no task. `wf mem facts` with no task given and none current lists every fact in the store. Is either meant?
- A forced summary adds a second `session` summary and does not replace the first, and it counts towards `proxy.ladder.rollup_every`. Should it replace the first?
- For `opencode` and `flow` the whole prompt is a command argument, up to about 120,000 characters of transcript. For `claude` it is sent on standard input. Can the other two take a prompt that long?
- A summary's model is saved as `claude:<model>` only when `ai.provider` is exactly `claude`. For a provider name wf does not know, the call is made with Claude but the summary is labelled with that name. Should the label follow the command that ran?
- The guide's list of `proxy.ladder` keys leaves out `model`, `claude_config_dir`, `backfill_every`, `backfill_batch` and `backfill_days`, which the code reads. Should the guide list them?

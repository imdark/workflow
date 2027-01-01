# slack-and-teleop: sources

## Code

- `workflow/slack.py`: webhook notices, their templates and placeholders (`post_message`, `post_pr`, `post_task_complete`, `format_message`; `post_task_start` and `post_error` have no caller).
- `workflow/slackdump.py`: the Slack Web API client, history paging, the channel export, file downloads, and where cookies and the token come from (`SlackDumper`, `get_browser_cookies`, `get_slack_cookies`, `get_slack_token`, `set_slack_token`, `dump_to_keychain`, `get_token_from_keychain`).
- `workflow/teleop_issues.py`: what a tele-op report is, the converted check, title parsing, the reply text and channel lookup, through the API (`is_teleop_new_issue`, `thread_has_linear_conversion`, `find_new_issue_messages`, `parse_new_issue`, `build_linear_mention_comment`, `resolve_channel_id`).
- `workflow/teleop_linear_sync.py`: the same job through a logged-in Slack tab: the search, the results parser, the conversion steps and their checks (`scan_new_issue_status`, `parse_search_results_page`, `convert_new_issue`, `thread_has_linear_reply`, `build_linear_mention_body`, `AlreadyConverted`).
- `workflow/cli.py`: the `wf slack` commands (`message`, `notify`, `slack_config_cmd`, `set_channel_cmd`, `set_template_cmd`, `add_user_cmd`, `slack_dump_init`, `slack_channels`, `slack_dump`, `slack_dump_all`, `teleop_scan_cmd`, `teleop_convert_cmd`, `slack_connect`, `teleop_linear_sync_cmd`, `_discover_slack_team_id`), and the Slack part at the end of `done`.
- `workflow/config.py`: the config file's path, and saving the channel, templates and user mapping at its top level (`CFG`, `load_config`, `set_slack_channel`, `set_slack_message_template`, `add_slack_user_mapping`, `get_slack_config`).
- `workflow/projects.py`: the project settings, which treat `slack_webhook` and `slack` as a project's keys and move a top-level `slack_webhook` into the project (`migrate_to_project_config`, `get_effective_config`); the Slack code does not read them.
- `workflow/git_utils.py`: what `wf done` gets for a pull request that is already open, the word `existing` as its URL (`create_pr`).
- `workflow/backends/base.py`: a task's fields, `title` and no `summary` (`Issue`).
- `workflow/browser_client.py`: the client the browser path drives Slack with (`BrowserClient`, `is_daemon_running`, `start_daemon`).
- `workflow/browser_daemon.py`: how a script's result comes back as text, which the browser path's checks compare against (`eval_handler`).
- `docs/LINEAR_BACKEND.md`: a short note that the Slack `@Linear` flow is separate from the Linear task backend.

## Tests

- `tests/test_slackdump.py`: the API client's headers and errors, channel and history reads, paging, thread replies, permalinks, the bot lookup, file downloads, the channel export, and the token's order between config and environment. HTTP is replaced.
- `tests/test_teleop_issues.py`: what counts as a report, the converted check, scanning with and without permalinks, title parsing, the reply text and its mention, channel lookup.
- `tests/test_teleop_linear_sync.py`: the search results parser and the text after the mention.

## Related specs

- `tools/browser-control`: the daemon and client that supply Slack's cookies and drive the Slack tab.
- `tasks/task-backends`: the Linear backend, which files issues through Linear's own API and does not use this flow.
- `shipping/shipping-stages`: the rest of `wf done`.
- `shipping/pull-requests-and-ci`: how `wf done` creates a pull request or finds one already open.
- `setup/install-and-config`: `~/.wf/config.yaml`, project settings, and `wf init`, which asks for the webhook.

## Requirements with no test

- Notices are posted to the configured webhook.
- wf slack message posts a custom message.
- wf slack notify posts the current task.
- wf done posts the pull request and the completion.
- wf done offers to set the webhook up when there is none.
- Notices are built from templates.
- Placeholders are filled from the task and the pull request.
- A template with an unknown placeholder falls back to a plain line.
- wf slack set-channel saves the default channel.
- wf slack set-template saves a template for a known notice type.
- wf slack add-user saves an email to Slack name mapping.
- wf slack config shows the Slack settings.
- Slack's API is called with a token, a browser session, or both: the cookies' two sources and the keychain; the config and environment order is tested.
- With no way to sign in, the API commands say what to run.
- wf slack dump-init stores the API token: the command and the keychain; saving to the config is tested.
- wf slack connect only says what to run.
- wf slack channels lists the channels the session can see: the command's table; the API read is tested.
- wf slack dump exports one channel to a JSON file: the command's options and printed counts; the export is tested.
- A history that cannot be read still gives an export.
- wf slack dump takes a channel id or a channel name.
- An export keeps people's messages, their threads and their files: the list of files; threads and bot messages are tested.
- Attached files are downloaded after the export file is written: the order and the files folder; a single download and a refusal are tested.
- A thread's replies are read as one page: a thread that fails inside an export; the read is tested.
- wf slack dump-all exports every channel, or the ones named.
- wf slack teleop-scan lists the reports and which are converted: the command's table and totals; the scan is tested.
- wf slack teleop-convert replies with a mention of the Linear app: the command and its post; the reply text is tested.
- teleop-convert has defaults for everything but team and project.
- teleop-convert finds the Linear app to mention: the fall back to `@Linear` and a user list that cannot be read; the lookup is tested.
- teleop-convert does not post twice.
- teleop-convert can show the reply without posting it.
- A failure in a Slack API command is printed, with exit code 0.
- wf slack teleop-linear-sync scans through a logged-in Slack tab.
- A scan that cannot run exits 1 with the reason.
- A search result is a report when the workflow sent it, converted when it has a checkmark: the order and one result per timestamp across pages; the parser is tested.
- teleop-linear-sync reports what it found before it posts.
- teleop-linear-sync converts the pending reports with its own defaults.
- A report is converted in the browser by a typed mention and a pasted body: every browser step; only the text after the mention is tested.
- A thread that already shows Linear is not posted to from the browser.
- A browser conversion that does not check out counts as failed.
- One failed conversion does not stop the rest.

## Open questions

- The Slack code reads `slack_webhook` and `slack` from the top level of the config only. The project settings treat both as a project's keys, and moving an old single-project config into a project takes `slack_webhook` away from the top level, after which notices say the webhook is not configured. Should notices read the project in effect?
- `{task_title}` is always empty in a notice: the template code reads a `summary` field, and a task has `title`. The default completion notice therefore reads `✅ Completed <key>: ` with nothing after the colon, while `wf slack set-template` tells the user `{task_title}` is the task's title. Is `title` what was meant?
- `{reviewers_section}` is always empty: the reviewer lookup returns no one, so `slack.user_mapping` (written by `wf slack add-user`) is never used. Is the lookup still planned?
- `task_start` is a valid template type, but nothing posts a task-start notice. The functions for it and for an error notice have no caller. Should `wf start` post one?
- When `wf done` finds a pull request that already exists, the completion notice reads `🔗 PR: existing`. The real URL is held under another key. Should the notice use it?
- Only an unknown placeholder name falls back to the plain line. A template with an unmatched brace or a numbered placeholder raises at the very end of `wf done`. Should `wf slack set-template` refuse such a template?
- When the HTTP library cannot be imported, a notice is printed to the terminal and counted as posted. The library is a declared dependency, so this cannot happen in a normal install. Is the branch still wanted?
- Nothing writes `slack.cookies`; the function that would is imported by the CLI and never called. Is a command to save the cookies missing, or is the key dead?
- The channel list is read from the first page of `conversations.list` only, so in a large workspace a channel can be missing from `wf slack channels`, from `dump-all`, and from lookups by name. Thread replies are read as one page of 200. Should both follow Slack's cursor as the history read does?
- The export file is written before attached files are downloaded, so where a file was saved is never recorded in the JSON. Is the order meant?
- A channel export drops `bot_message` messages, which is what a workflow's posts are; the tele-op scan reads history itself for that reason. Should an export keep them?
- The module note in `workflow/teleop_linear_sync.py` says Slack's API rejects the browser's session cookie for reading history and posting, which is why the browser path exists. The API commands still go on with those cookies when no token is saved. Should they refuse instead?
- `docs/LINEAR_BACKEND.md` says both `teleop-linear-sync` and `teleop-convert` drive Slack. In the code only `teleop-linear-sync` drives a Slack tab; `teleop-convert` calls Slack's Web API.
- In the browser path, the check that `@Linear` became a real mention looks for the word `resolved` in an answer that reads `unresolved:<text>` when it did not, so it passes either way and a reply with a plain-text `@Linear` is sent. The error `@Linear did not resolve to a real mention` can only appear when the reply box is gone. Is the check meant to stop the send?
- A search result counts as converted when `white_check_mark` appears anywhere in the 6,000 characters after its timestamp, which can reach into the next result on the page. Can a short pending report be read as converted because the one after it has a checkmark?
- The checkmark is a team habit, not something the Linear app sets. The scan trusts it for the table; the conversion checks the thread itself before posting. Should the scan check the thread too?
- The browser path's description says the report came from `#teleop` whatever `--channel-name` is, and its default `--priority` is `Medium` where `teleop-convert`'s is `High`. Are both differences meant?
- The defaults for `--team` and `--project` in `teleop-linear-sync` are one team's names, written into the command, while `teleop-convert` requires both. Should they come from the config?
- The API commands exit 0 after a failure they print; `teleop-linear-sync` exits 1 when its scan cannot run, and 0 when conversions fail. Should a script be able to tell failure from the exit code?

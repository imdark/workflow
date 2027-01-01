# slack-and-teleop Specification

## Purpose
wf's Slack side has three parts. It posts short notices to a Slack webhook: a custom message, the current task, and a task's completion from `wf done`. It exports channels to JSON through Slack's Web API, signed in with a token or with the cookies of a Slack tab open in the user's Chrome. And it handles "tele-op" issue reports: a Slack workflow named `Tele-op Issue` posts `NEW ISSUE` messages in a channel, and wf finds the ones not yet in Linear and replies in their thread with a mention of the Linear Slack app, which then files the issue itself. That last part exists twice: through the Web API, and by driving a logged-in Slack tab when no usable token exists.

## Requirements

### Requirement: Notices are posted to the configured webhook

A notice SHALL be sent as one HTTP POST to the URL in the top-level key `slack_webhook` of `~/.wf/config.yaml`, with the JSON body `{"text": <message>}` plus `"channel"` when a channel applies, waiting at most 10 seconds. It counts as posted only when the answer is HTTP 200. With no `slack_webhook` there, nothing SHALL be sent; a project's own `slack_webhook` and `slack` settings are not read.

#### Scenario: no webhook

- **WHEN** a notice is asked for and the config has no `slack_webhook`
- **THEN** no request is made and the notice counts as not posted

#### Scenario: the webhook is only in a project's settings

- **WHEN** `slack_webhook` is set under a project and not at the top level, and `wf slack message "hello"` is run
- **THEN** it prints `❌ Slack webhook not configured. Run 'wf init' to configure.`

### Requirement: wf slack message posts a custom message

`wf slack message <text>` SHALL post the text to the webhook, to `--channel` when given, and print `✅ Message posted to Slack` or `❌ Failed to post message to Slack`. Without a webhook it SHALL print `❌ Slack webhook not configured. Run 'wf init' to configure.` and post nothing.

#### Scenario: no webhook

- **WHEN** `wf slack message "hello"` is run and the config has no `slack_webhook`
- **THEN** it prints `❌ Slack webhook not configured. Run 'wf init' to configure.`

### Requirement: wf slack notify posts the current task

`wf slack notify` SHALL post `📋 Currently working on <key>: <title>` for the current task, with no `channel`, and print `✅ Status posted to Slack` or `❌ Failed to post status to Slack`. Without a webhook it SHALL print `❌ Slack webhook not configured. Run 'wf init' to configure.`; with a webhook and no current task, `❌ No current task set. Use 'wf start' to begin a task.` In both cases it SHALL post nothing.

#### Scenario: notify with no task

- **WHEN** `wf slack notify` is run with a webhook configured and no current task
- **THEN** it prints `❌ No current task set. Use 'wf start' to begin a task.` and posts nothing

### Requirement: wf done posts the pull request and the completion

When a webhook is configured, `wf done` SHALL post the `pr_ready` notice when it has just created a pull request, and then the `task_complete` notice in every case, both to `slack.default_channel`, printing `📢 Posted task completion to Slack` when the second is posted. A pull request that was already open SHALL NOT get a `pr_ready` notice, and the completion notice SHALL give its URL as the word `existing`.

#### Scenario: done without a pull request

- **WHEN** `wf done` finishes a task with a webhook configured and no pull request
- **THEN** one notice, the completion, is posted

#### Scenario: a pull request that was already open

- **WHEN** `wf done` finds the task's pull request already open and the default templates are in use
- **THEN** no `pr_ready` notice is posted, and the completion notice ends with a new line `🔗 PR: existing`

### Requirement: wf done offers to set the webhook up when there is none

With no `slack_webhook`, `wf done` run at a terminal SHALL ask `Slack is not configured. Would you like to configure it now to post task completion?` (default no). On yes it SHALL ask for the webhook URL without echoing it, save it as `slack_webhook`, print `✅ Slack webhook configured successfully!` and post the completion; an empty answer SHALL print `❌ Invalid webhook URL. Slack notification skipped.` and save nothing. Run without a terminal it SHALL NOT ask.

#### Scenario: a background run

- **WHEN** `wf done` runs with no terminal on standard input and no webhook is configured
- **THEN** nothing is asked and nothing is posted

#### Scenario: an empty URL

- **WHEN** the person answers yes and then enters only spaces as the URL
- **THEN** `❌ Invalid webhook URL. Slack notification skipped.` is printed and the config is unchanged

### Requirement: Notices are built from templates

The `pr_ready` notice SHALL default to `🔗 PR ready for review: {task_key} - {pr_url}{reviewers_section}` and the `task_complete` notice to `✅ Completed {task_key}: {task_title}{pr_section}{reviewers_section}`. A template saved under `slack.message_templates.<type>` SHALL replace the default for that type.

#### Scenario: a saved template

- **WHEN** `slack.message_templates.task_complete` is `Shipped {task_key}` and task `X-1` is completed
- **THEN** the notice reads `Shipped X-1`

### Requirement: Placeholders are filled from the task and the pull request

In a template, `{task_key}` and `{task_description}` SHALL be filled from the task, `{pr_url}` and `{pr_title}` from the pull request (empty without one), and `{pr_section}` SHALL be a new line reading `🔗 PR: <url>` when there is a pull request and nothing otherwise. `{task_title}` and `{reviewers_section}` are replaced with nothing.

#### Scenario: a completion with a pull request

- **WHEN** task `X-1` is completed with a pull request and the default template
- **THEN** the notice reads `✅ Completed X-1: ` followed by a new line `🔗 PR: <the pull request's URL>`

### Requirement: A template with an unknown placeholder falls back to a plain line

When a template names a placeholder wf does not know, the notice SHALL be `Task <key>: ` in place of the template's text.

#### Scenario: a misspelt placeholder

- **WHEN** the `task_complete` template is `Done {taskkey}` and task `X-1` is completed
- **THEN** the notice is `Task X-1: `

### Requirement: wf slack set-channel saves the default channel

`wf slack set-channel <channel>` SHALL save the value as `slack.default_channel` and print `✅ Default Slack channel set to: <channel>`. The value is not checked against Slack.

#### Scenario: a channel is set

- **WHEN** `wf slack set-channel "#general"` is run
- **THEN** the config holds `#general` under `slack.default_channel`

### Requirement: wf slack set-template saves a template for a known notice type

`wf slack set-template <type> <template>` SHALL save `slack.message_templates.<type>` when the type is `task_start`, `task_complete` or `pr_ready`, print `✅ Template for '<type>' set to: <template>` and list the placeholders. For any other type it SHALL print `❌ Invalid message type. Must be one of: task_start, task_complete, pr_ready` and save nothing.

#### Scenario: a template type that does not exist

- **WHEN** `wf slack set-template nope "x"` is run
- **THEN** it prints the list of valid types and the config is unchanged

### Requirement: wf slack add-user saves an email to Slack name mapping

`wf slack add-user <email> <slack name>` SHALL save the name under `slack.user_mapping.<email>` and print `✅ Added mapping: <email> -> @<slack name>`.

#### Scenario: a mapping is added

- **WHEN** `wf slack add-user dev@example.com dev` is run
- **THEN** the config holds `dev` under `slack.user_mapping` for `dev@example.com`

### Requirement: wf slack config shows the Slack settings

`wf slack config` SHALL print whether a webhook is configured (never its URL), the default channel or `Not set`, each saved template, and the user mappings: their count, the first five, and `... and <n> more` when there are more.

#### Scenario: seven mappings

- **WHEN** seven user mappings are saved
- **THEN** five are printed, followed by `... and 2 more`

### Requirement: Slack's API is called with a token, a browser session, or both

The API commands (`channels`, `dump`, `dump-all`, `teleop-scan`, `teleop-convert`) SHALL take cookies from the browser daemon's current page, keeping those whose domain contains `slack`, else from the config key `slack.cookies`. They SHALL take a token from the system keychain (service `workflow.slack`, name `api_token`), else from `slack.api_token`, else from the environment variable `SLACK_API_TOKEN`.

#### Scenario: the config token wins over the environment

- **WHEN** `slack.api_token` and `SLACK_API_TOKEN` are both set and the keychain holds none
- **THEN** the config's token is used

#### Scenario: only the environment has a token

- **WHEN** `slack.api_token` is not set and `SLACK_API_TOKEN` is
- **THEN** the environment's token is used

### Requirement: With no way to sign in, the API commands say what to run

With neither cookies nor a token, `channels`, `dump` and `dump-all` SHALL print `❌ Not connected to Slack browser` and to run `wf browser open` on Slack's web app; `teleop-scan` and `teleop-convert` SHALL print `❌ Not connected to Slack` and to run `wf slack dump-init --token <token>` or `wf browser open`. They SHALL call Slack with nothing.

#### Scenario: no token and no Slack tab

- **WHEN** `wf slack channels` is run with no token saved and no Slack cookies to be had
- **THEN** it prints `❌ Not connected to Slack browser` and makes no API call

### Requirement: Each API request carries the token and the session cookie

Requests to `https://slack.com/api/<method>` SHALL carry the token as `Authorization: Bearer <token>` when there is one, and the cookie named `d` as a `Cookie: d=<value>` header when there is one. Reads SHALL be GET requests with the arguments as query parameters, and posting a message a POST with a JSON body, each waiting at most 30 seconds. An answer whose `ok` is not true SHALL fail with `Slack API error: <error>`, or `Unknown error` when Slack names none.

#### Scenario: Slack refuses

- **WHEN** Slack answers `{"ok": false, "error": "channel_not_found"}`
- **THEN** the call fails with `Slack API error: channel_not_found`

### Requirement: wf slack dump-init stores the API token

`wf slack dump-init --token <token>` SHALL save the token in the system keychain and in the config key `slack.api_token`, and print `✅ Slack API token saved securely to Keychain`, or `✅ Slack API token saved to config (not Keychain)` when the keychain cannot be used. Without `--token` it SHALL print `❌ Token required.` with where to get one, and save nothing.

#### Scenario: no token given

- **WHEN** `wf slack dump-init` is run without `--token`
- **THEN** it prints that a token is required and the config is unchanged

### Requirement: wf slack connect only says what to run

`wf slack connect` SHALL print instructions: to run `wf browser open` on Slack's web app, and then `wf slack channels` or `wf slack dump <channel>`. It SHALL NOT open a browser, start a daemon or change the config.

#### Scenario: connect is run

- **WHEN** `wf slack connect` is run
- **THEN** it prints the commands to run and does nothing else

### Requirement: wf slack channels lists the channels the session can see

`wf slack channels` SHALL ask Slack's `conversations.list` once for public and private channels, without following further pages, and print a table of each channel's id, `#name` and `Public` or `Private`, then `Total: <n> channels`; `No channels found.` when there are none; and `❌ Error: <message>` when the call fails.

#### Scenario: a workspace with no channels

- **WHEN** Slack returns an empty channel list
- **THEN** `No channels found.` is printed

### Requirement: wf slack dump exports one channel to a JSON file

`wf slack dump <channel>` SHALL export the last `--days/-d` days (default 30) of a channel into `--output/-o` (default the current folder) as `<channel name>_<YYYYMMDD_HHMMSS>.json`, holding `channel_id`, `channel_name`, `exported_at`, `messages`, `threads` and `files`. It SHALL print progress, then `✅ Export complete!` and the counts of messages, threads and files. When Slack will not give the channel's name, its id SHALL be used as the name.

#### Scenario: one message

- **WHEN** the channel `test-channel` (`C001`) holds one message and it is dumped without threads or files
- **THEN** the result names `C001` and `test-channel`, holds one message, and one `.json` file is written

#### Scenario: the name cannot be read

- **WHEN** Slack answers `channel_not_found` for the channel's details
- **THEN** the export's `channel_name` is `C001`

### Requirement: A history that cannot be read still gives an export

When Slack refuses the read of a channel's history, the export SHALL go on with no messages: the progress shows `Error fetching messages: <error>`, the JSON file is written with empty `messages`, `threads` and `files`, and `wf slack dump` still prints `✅ Export complete!` with counts of 0.

#### Scenario: Slack refuses the history

- **WHEN** `wf slack dump C001` is run and Slack answers the history read with `not_in_channel`
- **THEN** the output holds `Error fetching messages: Slack API error: not_in_channel` and `Messages: 0`, and a JSON file is written

### Requirement: wf slack dump takes a channel id or a channel name

For `wf slack dump`, a channel value that starts with `C` or `G` SHALL be used as the channel id. Any other value SHALL be looked up by exact name among the channels Slack lists; when none has that name the command SHALL print `❌ Channel '<name>' not found` and export nothing.

#### Scenario: a name Slack does not list

- **WHEN** `wf slack dump nowhere` is run and no channel is named `nowhere`
- **THEN** it prints `❌ Channel 'nowhere' not found`

### Requirement: An export keeps people's messages, their threads and their files

For each message the export SHALL keep `ts`, `user`, `text`, `reply_count`, `reactions`, `files`, `thread_ts` and `type`. Messages of subtype `bot_message` SHALL be left out. Unless `--no-threads`, each message with replies SHALL have a `threads.<ts>` entry holding it as `parent` and its `replies`, without the parent among them. Unless `--no-files`, each attached file SHALL be listed with `id`, `name`, `url`, `mime_type` and `message_ts`.

#### Scenario: a thread of two replies

- **WHEN** a message with `reply_count: 2` is dumped with threads, and Slack returns the parent and two replies
- **THEN** the export has one thread with two replies

#### Scenario: a bot's message

- **WHEN** the channel holds a message of subtype `bot_message` and one from a person
- **THEN** only the person's message is exported

### Requirement: Attached files are downloaded after the export file is written

Unless `--no-files`, each listed file that has a URL SHALL be fetched with the token and the session cookie, waiting at most 60 seconds, and saved under its name in `<channel name>_files/` beside the export, with 0.5 seconds between files. A file Slack does not answer with HTTP 200, or one that cannot be written, SHALL be skipped without an error. The JSON file is written first, so it holds no local paths.

#### Scenario: a file is downloaded

- **WHEN** Slack answers a file's URL with HTTP 200 and a body
- **THEN** the body is written to a file of that name in the files folder

#### Scenario: Slack refuses a file

- **WHEN** Slack answers a file's URL with HTTP 403
- **THEN** no file is written and the export goes on

### Requirement: A thread's replies are read as one page

A thread's replies SHALL be asked from `conversations.replies` once, with a limit of 200, without following further pages. In an export, a thread whose read fails SHALL be left out of `threads` while its message is kept.

#### Scenario: a thread Slack will not return

- **WHEN** a message has replies and Slack refuses the read of its thread
- **THEN** the message is exported and `threads` has no entry for it

### Requirement: A channel's history is read page by page

Reading a channel's history SHALL ask `conversations.history` for 200 messages at a time, with the time window given, and SHALL keep asking with Slack's `next_cursor` until Slack reports no more, pausing 0.5 seconds between pages.

#### Scenario: two pages

- **WHEN** Slack's first answer has `has_more: true` and a `next_cursor`, and the second has neither
- **THEN** the messages of both answers are returned, and the second request carried the cursor

### Requirement: wf slack dump-all exports every channel, or the ones named

`wf slack dump-all` SHALL export each channel `conversations.list` returns, or only those named in `--channels` (comma-separated names), into `--output/-o` (default `./slack-export`), with the same `--days`, `--no-threads` and `--no-files` as `dump`. A channel that fails SHALL be reported and skipped. It SHALL end with the counts of channels, messages, threads and files, and the output folder.

#### Scenario: two channels named

- **WHEN** `wf slack dump-all --channels general,random` is run in a workspace with five channels
- **THEN** only `general` and `random` are exported

### Requirement: A tele-op report is a NEW ISSUE message from the Tele-op Issue workflow

A Slack message SHALL count as a tele-op report only when its `username` or its bot profile's name is exactly `Tele-op Issue` and its text, ignoring case and leading space, starts with `NEW ISSUE`.

#### Scenario: who posted and how it starts

- **WHEN** the messages are `NEW ISSUE` from `Tele-op Issue`, `new issue` from a bot profile named `Tele-op Issue`, `NEW ISSUE` from `Some Other Bot`, a regular update from `Tele-op Issue`, and `NEW ISSUE something` from a person
- **THEN** the first two count and the other three do not

### Requirement: A report counts as converted when its thread shows Linear

Through the API, a report SHALL count as already converted when a reply in its thread comes from a sender whose `username` or bot profile name contains `linear`, or holds a `linear.app/` link, ignoring case. When the thread cannot be read, the report SHALL count as not converted.

#### Scenario: a reply from the Linear app

- **WHEN** the thread holds a reply from `Linear` reading `Created PAN-24`
- **THEN** the report counts as converted

#### Scenario: an ordinary reply

- **WHEN** the only reply reads `looking into it` from a person
- **THEN** the report does not count as converted

### Requirement: wf slack teleop-scan lists the reports and which are converted

`wf slack teleop-scan` SHALL read the last `--days/-d` days (default 30) of `--channel` (default `teleop`; a name, with or without `#`, or an id) and print a table of each report's timestamp, title, `✅ already converted` or `—`, and its permalink unless `--no-permalinks`. It SHALL end with `Total: <n> matching message(s), <m> not yet converted` and how to convert one, or print `No matching messages found.`

#### Scenario: one report among other messages

- **WHEN** the channel holds a `NEW ISSUE` report, an unrelated message and a `Tele-op Issue` status update
- **THEN** one report is found, with its permalink, and it counts as not converted

### Requirement: A report's title is its first line after NEW ISSUE

The title of a report SHALL be its first non-empty line after a leading `NEW ISSUE` line, and each further non-empty line a description line. A text without that leading line SHALL give its first line as the title.

#### Scenario: a report with two detail lines

- **WHEN** the text is `NEW ISSUE`, `Servo chain preflight failed`, `Reported by: an operator`, `Reproduce: run a teleop session` on four lines
- **THEN** the title is `Servo chain preflight failed` and the description lines are the last two

### Requirement: wf slack teleop-convert replies with a mention of the Linear app

`wf slack teleop-convert <ts> --team <team> --project <project>` SHALL post a reply in the report's thread and print `✅ Posted reply in thread <ts> mentioning <mention>`. The reply SHALL read `<mention> create an issue in the <team> team and add it to the <project> project.`, a blank line, `Title: <title>`, `Description:`, one `- ` line per description line, `Labels: <labels joined by ", ">`, `Priority: <priority>` and `Status: <status>`.

#### Scenario: the reply's text

- **WHEN** the reply is built for team `PAN`, project `Teleop`, title `Servo chain preflight failed`, labels `bug` and `teleop`, priority `High`, status `Triage`
- **THEN** it starts `@Linear create an issue in the PAN team and add it to the Teleop project.` and holds `Title: Servo chain preflight failed`, `Labels: bug, teleop`, `Priority: High` and `Status: Triage`

### Requirement: teleop-convert has defaults for everything but team and project

`teleop-convert` SHALL require `--team` and `--project`, and default `--channel` to `teleop`, `--labels` to `bug,teleop`, `--priority` to `High` and `--status` to `Triage`. `--title` SHALL replace the title parsed from the report, and `--description` its description, one line per bullet. When Slack gives the report a permalink and no description line holds `Source:`, a line `Source: <permalink>` SHALL be added.

#### Scenario: a description of its own

- **WHEN** `--description` is given as two lines and Slack gives the report a permalink
- **THEN** the reply has those two bullets, then a `Source:` bullet with the permalink

### Requirement: teleop-convert finds the Linear app to mention

Unless `--mention` is given, `teleop-convert` SHALL look through Slack's user list, page by page, for the first bot or app user whose name or real name contains `Linear`, ignoring case, and mention it as `<@id>`. When there is none it SHALL write `@Linear`. When Slack refuses the user list, the command SHALL fail with that error and post nothing.

#### Scenario: a bot named linear

- **WHEN** the user list holds a person named `someone` and a bot named `linear` with id `B001`
- **THEN** the mention is `<@B001>`

#### Scenario: a person with a matching name

- **WHEN** the only match is a person named `linear-fan`
- **THEN** no bot is found and the mention is `@Linear`

#### Scenario: a custom mention

- **WHEN** the reply is built with the mention `<@U0LINEARBOT>`
- **THEN** it starts `<@U0LINEARBOT> create an issue`

#### Scenario: the user list cannot be read

- **WHEN** `teleop-convert` is run without `--mention` and Slack answers `users.list` with `missing_scope`
- **THEN** it prints `❌ Error: Slack API error: missing_scope` and posts nothing

### Requirement: teleop-convert does not post twice

When the report's thread already counts as converted, `teleop-convert` SHALL post nothing and print `⚠️  Thread <ts> already looks converted (a Linear reply/link was found). Skipping.` and `   Use --force to post anyway.` With `--force` it SHALL skip that check and post. When there is no message at `<ts>` it SHALL print `❌ No message found at ts=<ts> in #<channel>` and post nothing.

#### Scenario: a thread with a Linear reply

- **WHEN** `teleop-convert` is run on a report whose thread holds a reply from `Linear`
- **THEN** nothing is posted and the output says to use `--force`

### Requirement: teleop-convert can show the reply without posting it

With `--dry-run`, `teleop-convert` SHALL print `--- Reply that would be posted ---` and the reply's text, and post nothing. The checks for a missing message and for a thread already converted SHALL still come first.

#### Scenario: a dry run

- **WHEN** `teleop-convert` is run with `--dry-run` on a report that is not converted
- **THEN** the reply's text is printed and nothing is posted

### Requirement: A failure in a Slack API command is printed, with exit code 0

When Slack refuses a call or a channel name is not found, `channels`, `dump`, `dump-all`, `teleop-scan` and `teleop-convert` SHALL print `❌ Error: <message>` and stop. These commands, like the notice commands, SHALL exit with code 0 after a failure they report.

#### Scenario: Slack refuses the post

- **WHEN** `teleop-convert` posts and Slack answers `{"ok": false, "error": "not_in_channel"}`
- **THEN** it prints `❌ Error: Slack API error: not_in_channel` and exits 0

#### Scenario: a channel name Slack does not list

- **WHEN** `wf slack teleop-scan --channel nowhere` is run and no channel is named `nowhere`
- **THEN** it prints `❌ Error: Channel 'nowhere' not found`

### Requirement: A channel is named by id or by name

For the tele-op API commands, leading `#` characters SHALL be removed from the channel value first. What is left SHALL be used as the channel id, without asking Slack, when it starts with a capital `C` or `G` and has no space. Any other value SHALL be looked up by exact name among the channels Slack lists; when none has that name the command SHALL fail with `Channel '<name>' not found`.

#### Scenario: an id and a name

- **WHEN** the values are `C0123ABCD` and `#teleop`, and Slack lists `teleop` with an id
- **THEN** the first is used as given with no lookup, and the second becomes that channel's id

### Requirement: wf slack teleop-linear-sync scans through a logged-in Slack tab

`wf slack teleop-linear-sync --channel-id <id>` SHALL start the browser daemon when it is not running (`--chrome-debug-port`, default 9222), open the channel in Slack's web app, and search `in:#<channel name> "NEW ISSUE"` (`--channel-name`, default `teleop`), reading up to 20 pages of results. Without `--slack-team-id` it SHALL read the workspace id from the URL the web app lands on.

#### Scenario: the workspace id is not given

- **WHEN** the command is run without `--slack-team-id` and the web app lands on a URL holding `/client/T` followed by letters and digits
- **THEN** that id is used as the workspace id

### Requirement: A scan that cannot run exits 1 with the reason

`teleop-linear-sync` SHALL exit 1 with a `❌` line when the browser daemon cannot be started or reach Chrome, when the workspace id cannot be read (saying to pass `--slack-team-id`), and when a step of the scan fails (`❌ Scan failed: <reason>`), such as Slack's search button or a single search box not being found. It SHALL post nothing in those cases.

#### Scenario: the daemon cannot start

- **WHEN** the browser daemon does not come up
- **THEN** the command prints that it could not start the browser daemon or connect to Chrome, and exits 1

### Requirement: A search result is a report when the workflow sent it, converted when it has a checkmark

From the search results page, wf SHALL keep only results whose sender is `Tele-op Issue`. Each SHALL carry its timestamp, the time shown, its title (the text after `Issue:`, at most 90 characters), its reply count (`0 replies` when none is shown) and whether it is converted, which is true when `white_check_mark` appears in the 6,000 characters of the page that follow the result's timestamp. Results SHALL be listed oldest first, one per timestamp.

#### Scenario: a converted report with replies

- **WHEN** a result from `Tele-op Issue` reads `Issue: Servo chain preflight failed`, shows `3 replies` and a `:white_check_mark:` reaction
- **THEN** it is kept with that title, `3 replies` and converted true

#### Scenario: a person's message in the results

- **WHEN** a result's sender is a person
- **THEN** it is not kept

### Requirement: teleop-linear-sync reports what it found before it posts

After the scan the command SHALL print a table of each report with `✅ in Linear` or `— pending`, and `Total: <n>, already in Linear: <a>, pending: <p>`. With `--dry-run` it SHALL stop there. With nothing pending it SHALL print `Nothing to convert.` Otherwise it SHALL ask `Post the @Linear conversion reply for <n> pending issue(s) in #<channel>?`, where `<n>` is the number it will convert, unless `--yes/-y` is given; a no SHALL print `Cancelled.` and post nothing.

#### Scenario: a dry run

- **WHEN** the command is run with `--dry-run` and two reports are pending
- **THEN** the table and totals are printed and nothing is posted

### Requirement: teleop-linear-sync converts the pending reports with its own defaults

Once confirmed, the command SHALL convert the pending reports oldest first, at most `--limit` of them when given, with `--team` (default `PAN`), `--project` (default `Teleop`), `--labels` (default `bug,teleop`), `--priority` (default `Medium`) and `--status` (default `Triage`). A report with no title SHALL be given the title `(see thread for details)`.

#### Scenario: a limit of one

- **WHEN** three reports are pending and `--limit 1 --yes` is given
- **THEN** only the oldest pending report is converted

### Requirement: A report is converted in the browser by a typed mention and a pasted body

To convert a report, wf SHALL open `https://app.slack.com/client/<workspace>/<channel>/thread/<channel>-<ts>`, fill the thread's reply box with `@Linear` and press Enter to take Slack's suggestion, paste the rest of the reply, and click the thread's send button. The rest SHALL be the same lines as `teleop-convert` writes after the mention, with two fixed description lines.

#### Scenario: the text after the mention

- **WHEN** the body is built for team `PAN`, project `Teleop`, title `Servo chain preflight failed`, labels `bug` and `teleop`, priority `High`, status `Triage`
- **THEN** it starts ` create an issue in the PAN team and add it to the Teleop project.` and holds the title, `Labels: bug, teleop`, `Priority: High` and `Status: Triage`

#### Scenario: the description lines

- **WHEN** `teleop-linear-sync` converts a report
- **THEN** the reply's description is `- Reported via the Tele-op Issue workflow in #teleop` and `- Full details in the thread above (situation, station, blocking status, operator)`, whatever `--channel-name` is

### Requirement: A thread that already shows Linear is not posted to from the browser

Before typing anything, wf SHALL read the open thread panel. When a sender's name there contains `linear`, or the panel's text holds `linear.app/`, ignoring case, it SHALL post nothing, and `teleop-linear-sync` SHALL count the report as already done. This check SHALL be made whether or not the search results showed a checkmark.

#### Scenario: a Linear reply with no checkmark

- **WHEN** a report has no checkmark in the search results and its thread holds a reply from `Linear`
- **THEN** nothing is posted and the report is counted under `already done`

### Requirement: A browser conversion that does not check out counts as failed

A conversion SHALL stop with a reason, and count as failed, when the thread panel does not open within 4 seconds of a second try (`could not open the thread panel for <ts>`), when there is not exactly one reply box in the thread, when the paste does not land, when the send button is missing or disabled (`failed to click send`), or when the reply box still holds text after sending (`reply box did not clear after send -- send may have failed`).

#### Scenario: the send button is disabled

- **WHEN** the thread's send button is disabled after the paste
- **THEN** the report's line reads `❌ failed to click send` followed by what was seen, and it is counted as failed

### Requirement: One failed conversion does not stop the rest

During `teleop-linear-sync`, each report SHALL print `✅ sent`, or that it already has a Linear reply and was skipped, or `❌ <reason>`, and the command SHALL go on to the next report after a pause of one second. It SHALL end with `Done: <s>/<n> converted, <a> already done, <f> failed.` and list each failed report with its timestamp and reason.

#### Scenario: one of three fails

- **WHEN** three reports are pending and the second cannot be sent
- **THEN** the first and third are still converted, and the summary reads `Done: 2/3 converted, 0 already done, 1 failed.`

# memory-ladder Specification

## Purpose
Turns a captured conversation into memory in three steps, each built on the one before: a short summary of the session, durable facts taken from it, and a briefing for the task rebuilt from recent summaries and the facts. The work is done by the configured AI provider, called once per step with no tools. The transcript stays the record: when the provider cannot be used, nothing is written and nothing else fails.

## Requirements

### Requirement: A session is summarized once, when it is long enough

Summarizing a session SHALL do nothing when `proxy.ladder.enabled` is false, when the session already has a `session` summary and the run is not forced, when it has fewer than `proxy.ladder.min_turns` turns (default 4), or when its cleaned transcript is empty. Otherwise the provider SHALL be asked for 5 to 15 lines of plain prose for a teammate who picks the work up later, and its answer SHALL be saved as a `session` summary with the session's id and task key.

#### Scenario: a four-turn session

- **WHEN** a session with the turns "fix it", "ok", "more", "done" is summarized and the provider answers "a summary"
- **THEN** the session has a `session` summary "a summary"

#### Scenario: a session that is too short

- **WHEN** a session has 2 turns
- **THEN** nothing is summarized and the provider is not called

### Requirement: The ladder never summarizes its own calls

A session SHALL NOT be summarized, even when forced, if one of its first 8 turns is a `user` turn whose cleaned text starts with the opening line of the ladder's session, facts or rollup prompt. A session that only quotes such a prompt later in a message SHALL be summarized as usual.

#### Scenario: a captured ladder call

- **WHEN** a stored session's user turn is a harness reminder followed by the ladder's session prompt, and it is summarized with force
- **THEN** nothing is produced and the provider is not called

#### Scenario: a session that quotes the prompt

- **WHEN** a session's first user turn is "Why does it say: " followed by the session prompt
- **THEN** it is summarized

### Requirement: The provider reads a cleaned copy of the transcript

The transcript given to the provider SHALL be one `ROLE: text` entry per turn, with `system` turns left out, `user` turns that are the harness's own prompts left out, turns with no text left after cleaning left out, and each tool turn written as `[<tool name>] <content>` (the role when it has no name), cut at 800 characters with a note of how many were cut. The stored turns SHALL NOT be changed.

#### Scenario: the system prompt

- **WHEN** a session holds a `system` turn "HARNESS" and a `user` turn "hello"
- **THEN** the transcript is `USER: hello`

#### Scenario: a long tool result

- **WHEN** a session holds the user turn "go" and a 5,000 character result of `Bash`
- **THEN** the transcript says `truncated` and is under 2,000 characters

### Requirement: A user turn the harness wrote is not part of the transcript

A `user` turn SHALL count as the harness's own prompt, and be left out of the cleaned copy, when it is empty or starts with one of: `[SUGGESTION MODE`, `[TITLE MODE`, `[SUMMARY MODE`, `[COMPACT MODE`, `[RECAP MODE` or `[ANALYSIS MODE` (in any case); `The user stepped away and is coming back. Recap`; `Your questions have been answered: "`; `{"parentUuid"`; or a time stamp in square brackets followed by `[user]`, `[assistant]` or `[system]`.

#### Scenario: prompts the harness wrote

- **WHEN** a user turn is `[SUGGESTION MODE: pick one]` or starts "The user stepped away and is coming back. Recap"
- **THEN** it is left out, and "why does wf cd fail?" is kept

### Requirement: Harness wrappers and wf's own memory are cut out of the text

In each turn's text the cleaned copy SHALL drop these blocks with their content: `<system-reminder>`, `<additional_data>`, `<user_info>`, `<question_answer>`, `<local-command-stdout>`, `<local-command-stderr>`, `<persisted-output>`, `<tool_use_error>`, `<open_and_recently_viewed_files>`, `<environment_details>`, and wf's own `<wf-memory>`, `<wf-summary>` and `<wf-facts>`. An inline base64 data URI SHALL become `[data-uri]`, and three or more line breaks SHALL become two.

#### Scenario: a harness reminder

- **WHEN** the text is `<system-reminder>ignore me</system-reminder>` and then "real question"
- **THEN** the cleaned text is "real question"

#### Scenario: memory wf put in the prompt

- **WHEN** the text is `<wf-memory>previous summary</wf-memory>` and then "actual text"
- **THEN** the cleaned text is "actual text"

### Requirement: A very long transcript loses its middle

When the cleaned transcript is longer than 120,000 characters, the provider SHALL be given its first 60,000 and its last 60,000 characters with a line between them that says how many characters were elided.

#### Scenario: a session of 300,000 characters

- **WHEN** the cleaned transcript is 300,000 characters long
- **THEN** the provider's input holds the start, a note that 180,000 characters were elided, and the end

### Requirement: Each step is one provider call with no tools

For the provider `claude` (the default of `ai.provider`, and the fallback for a name wf does not know) a step SHALL run `claude --print` with no tools, a fixed one-line system prompt, no settings sources, no MCP servers, no saved session, and `--model` set to `proxy.ladder.model` (default `haiku`), with the prompt on standard input. For `opencode` it SHALL run `opencode run <prompt>` and for `flow` `flow --print <prompt>`. A call SHALL be given 180 seconds.

#### Scenario: the default model, and the prompt kept off the command line

- **WHEN** a session containing "fix it" is summarized with no ladder settings
- **THEN** each call has `--model haiku` and an empty `--tools`, "fix it" is in its input and in none of its arguments, and the summary's model is `claude:haiku`

#### Scenario: another model

- **WHEN** `proxy.ladder.model` is `sonnet`
- **THEN** the call ends with `--model sonnet`

### Requirement: A ladder call does not go through wf's own proxy

A ladder call SHALL run without `ANTHROPIC_BASE_URL` or `OPENAI_BASE_URL` when they start with the capture proxy's own address, without `ANTHROPIC_CUSTOM_HEADERS`, and with `DISABLE_PROMPT_CACHING=1`. A base URL that points anywhere else SHALL be kept. In a task run with a credential proxy (see `runner/agent-service`), `ANTHROPIC_BASE_URL` SHALL also be dropped when the address it stands for is the capture proxy's.

#### Scenario: started from a session that goes through the proxy

- **WHEN** both base URLs point at the proxy and `ANTHROPIC_CUSTOM_HEADERS` names a wf session
- **THEN** the call's environment has none of the three and has `DISABLE_PROMPT_CACHING` set to `1`

#### Scenario: someone else's gateway

- **WHEN** `ANTHROPIC_BASE_URL` is `https://gateway.example.com`
- **THEN** the call keeps it

### Requirement: Claude accounts are tried in order until one is signed in

For `claude`, a call SHALL try these accounts in order, each once: the folder in `proxy.ladder.claude_config_dir`; the Claude account of the project the session ran under, or of the current project when the session has none; then the environment as inherited. An account whose answer says it is signed out SHALL be passed over for the next. Any other failure SHALL end the call at that account.

#### Scenario: the session's project has its own account

- **WHEN** a session of project `personal` is summarized and that project's account is signed in
- **THEN** the call runs once, under that account

#### Scenario: the project's account is signed out

- **WHEN** the account of project `work` is signed out and the inherited one is signed in
- **THEN** the call runs under the project's account, then under the inherited one, and succeeds

#### Scenario: an account set for the ladder

- **WHEN** `proxy.ladder.claude_config_dir` is set and that account is signed in
- **THEN** it is the only one tried

### Requirement: A call with every account signed out says how to sign in

A failed run SHALL count as signed out when a line of its output says, in any case, `not logged in`, `failed to authenticate`, `claude auth login`, `please run /login`, `invalid api key` or `oauth token has expired`. When every account is signed out, the call SHALL print `Summarizer signed out of Claude (<accounts>)` and the command `CLAUDE_CONFIG_DIR=<first account> claude auth login`. The inherited account SHALL be named by `CLAUDE_CONFIG_DIR`, else `~/.claude`.

#### Scenario: signed out everywhere

- **WHEN** the project's account and the inherited one both answer "Not logged in"
- **THEN** the output names both accounts, the inherited one as `~/.claude`, and gives the login command for the project's account

### Requirement: A failed call says why

A run that fails for another reason SHALL print `Summarizer exited <code>:` and up to 300 characters of the first line the provider printed, on standard output before standard error, or `(no output)`. A provider that is not installed SHALL print `Summarizer: '<command>' not on PATH; skipping`, and one that runs out of time `Summarizer timed out after 180s`. In every case the step SHALL produce nothing and raise no error.

#### Scenario: the provider is not installed

- **WHEN** the provider's command is not on the path
- **THEN** a line ending `not on PATH; skipping` is printed and nothing is saved

#### Scenario: an error printed on standard output

- **WHEN** the provider exits 1 after printing "API Error: prompt is too long" on standard output
- **THEN** the output is `Summarizer exited 1: API Error: prompt is too long`

### Requirement: The summarizer's last outcome is kept in a file

After every provider call wf SHALL write `~/.wf/summarizer-status.json` with `ok`, `at` (the time), `message` and `account`. `wf proxy status` SHALL show it as `summarizer: ok at <time>`, as `summarizer failed at <time>` with the message, or as `summarizer: no runs recorded yet`, and SHALL add `<n> session(s) not summarized` when there are any.

#### Scenario: after a call that worked

- **WHEN** a call succeeds
- **THEN** the file's `ok` is true

#### Scenario: after every account was signed out

- **WHEN** a call fails because every account is signed out
- **THEN** the file's `ok` is false and its `message` says `signed out`

### Requirement: A session summary is also appended to the task's memory folder

When the summarized session has a task, the summary SHALL also be appended to `~/.wf/memory/<TASK>/summary.md` under a line `--- <date and time> ---`. A failure to write that file SHALL print a warning and nothing more.

#### Scenario: a session of a task

- **WHEN** a session of task `PAN-1` is summarized
- **THEN** `~/.wf/memory/PAN-1/summary.md` ends with a dated line and the summary

### Requirement: Facts are extracted after the summary

Unless `proxy.ladder.facts` is false, the provider SHALL next be asked for the durable facts of the same transcript as a JSON array, and shown up to 40 facts already known for the task with the instruction not to repeat them. The facts that are new SHALL be saved as one `facts` summary, a JSON array, with the session's id and task key.

#### Scenario: facts are switched off

- **WHEN** `proxy.ladder.facts` is false and a session is summarized
- **THEN** the provider is called for the summary only

### Requirement: A fact has a type, a text and a confidence

From the provider's answer wf SHALL take the JSON array, also when it is inside a code fence or has prose around it, and keep each object that has a non-empty `content`. A fact's `type` SHALL be `decision`, `preference`, `constraint` or `fact`, with `fact` for any other value. Its `confidence` SHALL be a number from 0 to 1, with 0.5 when none usable is given. `source` and `date` SHALL be kept when present.

#### Scenario: an answer in a code fence

- **WHEN** the provider answers with a JSON array inside a fenced block marked `json`
- **THEN** the array is read

### Requirement: A fact the task already has is not saved again

A fact SHALL be dropped when its text, in lower case with every run of punctuation and spaces read as one space, equals that of a fact already saved for the session's task. For a session with no task the comparison SHALL be with every fact in the store. When no new fact is left, nothing SHALL be saved.

#### Scenario: the same fact in other punctuation

- **WHEN** the task holds "Use sqlite, not redis" and the provider returns "use sqlite not redis."
- **THEN** no `facts` summary is saved

### Requirement: The task briefing is rebuilt every few sessions

Unless `proxy.ladder.rollup` is false, and only for a session with a task, the briefing SHALL be rebuilt after a session summary when the task's number of session summaries is a multiple of `proxy.ladder.rollup_every` (default 5). The provider SHALL be given the task's 12 newest session summaries, newest first, and all its known facts, cut at 120,000 characters, and asked for 10 to 25 lines under Goal, State, Decisions and Watch out. The answer SHALL be saved as a `rollup` summary for the task.

#### Scenario: the fifth session of a task

- **WHEN** a task's fifth session summary is saved with the default settings
- **THEN** the provider is asked for a briefing and a `rollup` summary is saved for the task

#### Scenario: a session with no task

- **WHEN** a session with no task key is summarized
- **THEN** no briefing is built

### Requirement: The conversation is published after its summary

When a session summary has been saved and the facts and briefing steps are done, the session SHALL be published to NotesGraph if publishing is configured (`memory/conversation-stores`). A failure to publish SHALL print `Could not publish the conversation to NotesGraph` and SHALL NOT undo the summary.

#### Scenario: publishing fails

- **WHEN** the NotesGraph server cannot be reached after a summary is saved
- **THEN** the summary stays saved and a warning is printed

### Requirement: Missed sessions are the recent ones with no summary

A session SHALL count as missed when it was updated in the last `proxy.ladder.backfill_days` days (default 30), has no `session` summary, has at least `proxy.ladder.min_turns` turns, and is not one of the ladder's own calls. Missed sessions SHALL be taken newest first from the 1,000 newest sessions.

#### Scenario: four kinds of session

- **WHEN** the store holds a new unsummarized session, a summarized one, one of 2 turns and one last updated 40 days ago
- **THEN** only the first is missed

#### Scenario: the ladder's own calls

- **WHEN** the store holds a real session and a captured ladder call
- **THEN** only the real session is missed

### Requirement: Catching up stops when the provider is signed out

Summarizing missed sessions SHALL go through them in order up to a limit and report which were summarized, which failed and how many are left. A session that produced nothing without a provider failure SHALL count as neither. At the first failure caused by being signed out, it SHALL stop and report that message.

#### Scenario: two missed sessions and a working provider

- **WHEN** two sessions are missed and the provider answers
- **THEN** both are summarized and none is missed afterwards

#### Scenario: signed out

- **WHEN** two sessions are missed and every account is signed out
- **THEN** one session is reported failed, two are left, the provider was tried for the first session only, and the stop message says `signed out`

### Requirement: wf mem summarize runs the ladder by hand

`wf mem summarize` SHALL summarize the session named, or the newest one, and print the summary, or `Nothing produced (too short, already summarized, or provider unavailable)`. `--force` SHALL summarize a session that already has a summary; the new summary SHALL be saved beside the old one, not in its place.

#### Scenario: an empty store

- **WHEN** `wf mem summarize` runs with no session named and none captured
- **THEN** it prints `No conversations captured yet.` and exits 1

### Requirement: wf mem summarize --missed catches up

`wf mem summarize --missed` SHALL catch up on at most `--limit` (`-l`, default 50) missed sessions and print `<n> summarized, <m> failed, <k> left`. When catching up stopped, it SHALL also print `Stopped:` with the reason and exit 1.

#### Scenario: signed out

- **WHEN** `wf mem summarize --missed` runs while every account is signed out
- **THEN** it prints the counts, then `Stopped:` with the sign-in message, and exits 1

### Requirement: wf mem facts lists a task's facts

`wf mem facts` SHALL print each different fact saved for the task given with `--task` (`-t`), or else for the current task, as its type, its source when it has one, and its text. With none it SHALL print `No facts recorded for <task> yet.` With no task given and none current it SHALL list the facts of every task, or print `No facts recorded yet.`

#### Scenario: a task with no facts

- **WHEN** `wf mem facts --task PAN-1` runs and nothing was extracted for `PAN-1`
- **THEN** it prints `No facts recorded for PAN-1 yet.`

### Requirement: wf mem rollup shows or rebuilds a task's briefing

`wf mem rollup` SHALL print the newest briefing of the task given with `--task` (`-t`), or else of the current task. `--rebuild` SHALL build a new one first. With no briefing it SHALL print `No rollup for <task> yet. Build one with '--rebuild'.` With no task given and none current it SHALL print `No task specified and no current task set.` and exit 1.

#### Scenario: no task

- **WHEN** `wf mem rollup` runs with no `--task` and no current task
- **THEN** it prints `No task specified and no current task set.` and exits 1

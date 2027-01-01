# run-hardening Specification

## Purpose
Two guards on how wf runs beside a repository it does not control. The fetch guard stops an agent run from fetching page after page from a site that keeps failing: a site that is slow or refuses automated fetches fails the same way on every page. The import guard keeps wf's own hooks, servers and launcher from loading Python code out of the folder they start in, so a `json.py` committed to a repository does not run in place of Python's own.

## Requirements

### Requirement: Every agent run has the fetch guard on WebFetch

wf SHALL start every agent run with a Claude Code `PreToolUse` hook, matched to `WebFetch`, that runs the module `workflow.deploy.fetch_guard` with a timeout of 10 seconds. The hook SHALL read the hook's JSON input on standard input and SHALL answer on standard output.

#### Scenario: a run's settings are built

- **WHEN** wf builds the settings for an agent run
- **THEN** its `PreToolUse` hooks include one with the matcher `WebFetch` whose command names `workflow.deploy.fetch_guard`

### Requirement: Failed fetches are counted per site from the run's transcript

Before each `WebFetch` the guard SHALL read the transcript named by the input's `transcript_path` and count, per site, the earlier `WebFetch` calls whose tool result is marked as an error. A site is the URL's host in lower case with a leading `www.` taken off. Results of other tools, results with no matching call, failed fetches of a URL with no host, and fetches that succeeded SHALL NOT count, and a success SHALL NOT lower a site's count.

#### Scenario: two failures on one site, one success on another

- **WHEN** the transcript holds failed fetches of `https://www.hp.com/1` and `https://hp.com/2`, a fetch of `https://bestbuy.com/1` that succeeded, and an error result with no matching call
- **THEN** the count is 2 for `hp.com` and nothing else is counted

#### Scenario: the site of a URL

- **WHEN** the URL is `https://WWW.HP.com/us-en/shop/pdp/x`
- **THEN** its site is `hp.com`, and a text that is not a URL has no site

### Requirement: A fetch to a site that failed twice is refused

When the site of the URL to fetch has 2 or more failures in the transcript, the guard SHALL print a `PreToolUse` hook answer with `permissionDecision: "deny"` whose `permissionDecisionReason` names the site and the number of failures, says other pages on it will most likely fail too, and tells the agent not to fetch from it again and to use what WebSearch results say or a different site.

#### Scenario: the third fetch

- **WHEN** fetches of `https://www.hp.com/1` and `https://www.hp.com/2` failed and the run fetches `https://www.hp.com/3`
- **THEN** the fetch is denied and the reason names `hp.com`

#### Scenario: run as a module

- **WHEN** the module is run with that hook input on standard input
- **THEN** it prints JSON whose `hookSpecificOutput.permissionDecision` is `deny`

### Requirement: Other fetches go ahead unasked

When the site has fewer than 2 failures, the tool is not `WebFetch`, or the URL has no host, the guard SHALL print nothing and exit 0, which lets the call run.

#### Scenario: one failure is not enough

- **WHEN** one fetch of `https://hp.com/1` failed and the run fetches `https://hp.com/2`
- **THEN** the guard prints nothing

#### Scenario: another site and another tool

- **WHEN** `hp.com` has two failures and the run fetches `https://www.bestbuy.com/x`, or calls `Read`
- **THEN** the guard prints nothing

### Requirement: The fetch guard never stops a fetch by failing

The guard SHALL exit 0 and print nothing when its input is not JSON or is JSON that is not an object, names no transcript, names a transcript that cannot be opened, or when anything else goes wrong while it decides. It SHALL skip transcript lines that are not JSON objects.

#### Scenario: input that is not JSON

- **WHEN** the guard is given `{not json` on standard input
- **THEN** it exits 0 and prints nothing

#### Scenario: a transcript that is not there

- **WHEN** the input names a transcript file that does not exist
- **THEN** the fetch goes ahead

#### Scenario: a transcript with a bad line

- **WHEN** the transcript ends with a line reading `not json`
- **THEN** the lines before it are still counted

### Requirement: wf starts its own modules with the current folder off the import path

Where wf starts one of its own Python modules in a folder that is not its own, it SHALL put a flag before `-m` that keeps the current folder off Python's import path: `-P` on Python 3.11 and later, `-I` before that. The module's own arguments SHALL follow the module name unchanged.

#### Scenario: the arguments follow the module

- **WHEN** wf builds the command for the module `workflow.mcp` with the argument `--x`
- **THEN** the command is the flag, then `-m`, `workflow.mcp`, `--x`

### Requirement: A run's hooks do not run the repository's Python

The hooks wf gives a session SHALL be started with that flag: the steering hook, the fetch guard, the push guard and the plan step's path hook of an agent run, and the state hook of a `wf ai` or terminal session.

#### Scenario: a repository with its own json.py

- **WHEN** each of those five hook commands is run in a folder holding a `json.py` that writes a file named `RAN` when imported
- **THEN** no `RAN` file appears

### Requirement: wf's MCP servers and background helpers do not run the repository's Python

wf SHALL start with that flag the MCP servers it registers or hands to a session (`wf-tools`, a run's `run` and `automation` servers, `ssh`, `screen`), the browser daemon, the capture proxy daemon, the wrapper that shares a `wf ai` session's terminal, and the `wf task create` that the `wf-tools` server runs when `wf` is not on `PATH`.

#### Scenario: the tools server in a repository with its own json.py

- **WHEN** the `wf-tools` server's command is run in a folder holding that `json.py`
- **THEN** no `RAN` file appears

### Requirement: The wf launcher leaves the folder it is called from off the import path

The `wf` launcher script SHALL run `python -P -m workflow.cli` with the caller's arguments, after activating the virtual environment beside the real script (following links to it). When that Python does not accept `-P` it SHALL use `-I` in its place.

#### Scenario: wf called from a repository with its own json.py

- **WHEN** `wf --help` is run from a folder holding that `json.py`
- **THEN** no `RAN` file appears and the help text is printed

### Requirement: Only three module starts go without the flag

wf SHALL start one of its modules with a plain `-m` in three places only: the job executor (`workflow.deploy.job_exec`), which starts in the runner's folder; the `wf agent serve` and `wf terminal serve` commands of the installed services (`workflow.cli`), which start in the folder given at install; and the SSH daemon (`workflow.ssh_daemon`), which starts in `~/.wf/ssh`.

#### Scenario: every other start goes through the flag

- **WHEN** wf's source is searched for a module started with `"-m", "workflow..."`
- **THEN** the only ones found are `workflow.deploy.job_exec` in the job runner, `workflow.cli` in the service installer and `workflow.ssh_daemon` in the SSH tools server

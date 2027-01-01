# agent-run-loops Specification

## Purpose
The query log of a research run: its searches and fetches, which the agent reads to see what is unanswered and the person gets as a file.

## Requirements

### Requirement: A research run keeps a query log

For every search and fetch a `research` run makes, its subagents' included, a hook SHALL add a row to `query-log.jsonl` in the job's folder: the kind, source, query or URL, and the number of hits or why it failed. It covers web searches and fetches, `curl` and `wget`, `fetch_source`, searches of the notes and OmniSeek, with one row for each call in a gather. A number the result does not give SHALL be shown as unknown. Other runs SHALL keep no log.

#### Scenario: a page that answers 404

- **WHEN** a fetch returns HTTP 404
- **THEN** its row says it failed with "HTTP 404"

#### Scenario: another kind of run

- **WHEN** a `claude-code` run ends
- **THEN** it has no `query-log.jsonl`, and its settings have no hook for one

### Requirement: The log holds no secrets from a URL

Before a row is written, the user and password of every URL in it SHALL be taken out, and the value of every query or fragment parameter whose name ends like a credential's (such as `api_key`, `access_token`, `password` or `X-Amz-Signature`) SHALL be replaced with `REDACTED`. This holds for the query, for why a lookup failed and for its note. A secret elsewhere, such as in a URL's path, is not recognised.

#### Scenario: a key and a password

- **WHEN** the run fetches `https://me:pw@a.com/x?q=film&api_key=sk-1`
- **THEN** its row names `https://a.com/x?q=film&api_key=REDACTED`

### Requirement: The agent reads the log and the person gets it as a file

The `run` server SHALL offer a `research` run the `query_log` tool, allowed without asking, which lists the log as tables, what found nothing first. When the run ends, well or not, the runner SHALL upload the same text as `query-log.md` to the run's files. A failed upload SHALL be noted in the transcript and SHALL NOT change how the run ended. An empty log is not sent, nor is one of a run that lost its claim to another runner.

#### Scenario: a run that fails

- **WHEN** a research run fails after a search
- **THEN** `query-log.md` is among its files

#### Scenario: a run moved from another device

- **WHEN** a research run was moved here
- **THEN** the log says that what was looked up before the move is not listed

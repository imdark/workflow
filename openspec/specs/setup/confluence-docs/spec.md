# confluence-docs Specification

## Purpose
`wf doc` reads and writes Confluence pages from a shell: search, list a space, view a page, create, edit, comment, and list child pages. It uses the Atlassian site and login already set up for Jira, so there is nothing more to configure.

## Requirements

### Requirement: The Confluence address is derived from the Jira address

`wf doc` SHALL call the Confluence REST API under `<base>/rest/api/`, where `<base>` is `jira.url` from the top level of `~/.wf/config.yaml` with `atlassian.net` replaced by `atlassian.net/wiki` and any trailing `/` removed. An address without `atlassian.net` SHALL be used as it is, with no `/wiki` added. A project's own `jira` block SHALL NOT be read. With no `jira.url` the command MUST fail with `Jira/Confluence URL not configured`.

#### Scenario: the address is derived from the Jira one

- **WHEN** `jira.url` is `https://<site>.atlassian.net` and `wf doc list DOCS` runs
- **THEN** the request goes to `https://<site>.atlassian.net/wiki/rest/api/search`

#### Scenario: no Jira address

- **WHEN** the top level of the config has no `jira.url`
- **THEN** the command prints `❌ Error: Jira/Confluence URL not configured` and exits 1

#### Scenario: the Jira settings are only in a project

- **WHEN** the config has `jira.url` under a project and no top-level `jira` block
- **THEN** the command prints `❌ Error: Jira/Confluence URL not configured` and exits 1

#### Scenario: no config file

- **WHEN** `~/.wf/config.yaml` does not exist
- **THEN** the command prints `❌ Error: Run wf init first` and exits 1

### Requirement: Confluence is signed in to with the Jira email and the Keychain token

`wf doc` SHALL sign in with basic authentication as the top-level `jira.email` with the Jira token from the system Keychain (service `workflow.jira`, account `api_token`), and SHALL send and accept JSON. A token in the config file SHALL NOT be used. With no email or no Keychain token the command MUST fail with `Jira credentials not configured`.

#### Scenario: the token is only in the config file

- **WHEN** the Keychain holds no Jira token and the config file has `jira.token`
- **THEN** the command prints `❌ Error: Jira credentials not configured` and exits 1

### Requirement: A failure prints an error line and exits 1

When a `wf doc` command fails, for a missing setting, a refused login, an HTTP error status or no connection, it MUST print `❌ Error: <reason>` and exit with code 1.

#### Scenario: Confluence answers with an error status

- **WHEN** `wf doc view 12345` runs and Confluence answers HTTP 404
- **THEN** the command prints `❌ Error:` with the HTTP error and exits 1

### Requirement: wf doc with no subcommand prints its help

`wf doc` run with no subcommand SHALL print the list of its subcommands (`search`, `list`, `view`, `create`, `edit`, `comment`, `children`) and call nothing.

#### Scenario: no subcommand

- **WHEN** `wf doc` runs
- **THEN** the help with the seven subcommands is printed and no request is sent

### Requirement: wf doc search finds pages by text

`wf doc search <query>` SHALL search with the CQL `text ~ '<query>' AND type=page`, adding `AND space.key='<key>'` for `--space/-s <key>`, and ask for at most 25 results. It SHALL print `Found <n> page(s):` and, for each, its title (`Untitled` when it has none) and a link, or `No results found.`

#### Scenario: a search in one space

- **WHEN** `wf doc search "release checklist" -s DOCS` runs
- **THEN** the CQL sent is `text ~ 'release checklist' AND type=page AND space.key='DOCS'` with limit 25

#### Scenario: nothing found

- **WHEN** the search returns no result
- **THEN** the command prints `No results found.` and exits 0

### Requirement: A search result's link comes from Confluence when it gives one

For each search result, the link SHALL be the site's wiki address followed by the result's own web link when it has one. Otherwise it SHALL be `<wiki>/spaces/<space key>/pages/<id>/<title>`, with the title URL-encoded and the space key taken from the result, else from `--space`; and `<wiki>/pages/<id>` when no space key is known.

#### Scenario: a result with its own link

- **WHEN** a result has the web link `/spaces/DOCS/pages/12345/Release+checklist`
- **THEN** the printed link is the wiki address followed by that path

#### Scenario: a result with no link and no space

- **WHEN** a result has no web link and no space key, and `--space` was not given
- **THEN** the printed link is `<wiki>/pages/<id>`

### Requirement: wf doc list lists the pages of a space

`wf doc list <space>` SHALL search with the CQL `space.key='<space>' AND type=page` for at most `--limit/-l` results (default 25) and print `Pages in <space>:` with each page's title and the link `<wiki>/pages/<id>/<title>`, the title URL-encoded. With no page it SHALL print `No pages found in space <space>`.

#### Scenario: a limit

- **WHEN** `wf doc list DOCS -l 5` runs
- **THEN** the CQL sent is `space.key='DOCS' AND type=page` with limit 5

#### Scenario: an empty space

- **WHEN** the space has no page
- **THEN** the command prints `No pages found in space DOCS`

### Requirement: Search text, space keys and titles go into the CQL as typed

`wf doc` SHALL put the query, the space key and the page title into the CQL between single quotes exactly as given, with no escaping.

#### Scenario: a title with a single quote

- **WHEN** `wf doc view "DOCS:What's new"` runs
- **THEN** the CQL sent is `space.key='DOCS' AND title='What's new' AND type=page`

### Requirement: A page is named by its id or by space and title

`wf doc view`, `edit`, `comment` and `children` SHALL take a page id, or `<space>:<title>` for any argument that contains a colon, split at the first colon. A title SHALL be looked up with the CQL `space.key='<space>' AND title='<title>' AND type=page`, asking for one result. When there is none the command MUST print `❌ Page '<title>' not found in space <space>`, then a `❌ Error:` line with no reason, and exit 1 without changing anything.

#### Scenario: a page by title

- **WHEN** `wf doc view "DOCS:Release checklist"` runs and the space has that page with id `12345`
- **THEN** page `12345` is fetched and shown

#### Scenario: no page with that title

- **WHEN** `wf doc edit "DOCS:Nope" -c "<p>x</p>"` runs and the space has no page titled `Nope`
- **THEN** the command prints `❌ Page 'Nope' not found in space DOCS` and an empty `❌ Error:` line, exits 1 and sends no update

### Requirement: wf doc view prints a page's storage-format body

`wf doc view <page>` SHALL fetch the page with its body and version (`content/<id>?expand=body.storage,version`) and print the title between two rules of 60 `=`, `Page ID: <id>`, `Version: <number>` (1 when Confluence gives none), and the body in Confluence storage format, that is HTML, as stored.

#### Scenario: a page by id

- **WHEN** `wf doc view 12345` runs and the page is titled `Release checklist` at version 7
- **THEN** the output has `Release checklist`, `Page ID: 12345`, `Version: 7` and the page's HTML

### Requirement: wf doc create makes a page in a space

`wf doc create <title> --space/-s <key>` SHALL create a page of that title in the space, with `--content/-c` as its storage-format body (default empty) and, with `--parent/-p <id>`, under that page. It SHALL print `Created page: <title>` and the link `<wiki>/pages/<id>/<title>`, the title URL-encoded. `--space` is required.

#### Scenario: a child page

- **WHEN** `wf doc create "Runbook" -s DOCS -p 12345 -c "<p>Steps</p>"` runs
- **THEN** a page is posted with title `Runbook`, space `DOCS`, the body `<p>Steps</p>` and ancestor `12345`, and the command prints `Created page: Runbook` and its link

### Requirement: wf doc edit replaces a page's body as the next version

`wf doc edit <page> --content/-c <html>` SHALL read the page's current version number and send the new body as version number plus one. The title SHALL stay as it is unless `--title/-t` gives a new one, and `--minor` SHALL mark the change a minor edit. It SHALL print `Updated page`. `--content` is required; when it is empty the page's current body is sent again as a new version.

#### Scenario: a minor edit

- **WHEN** `wf doc edit 12345 -c "<p>New</p>" --minor` runs and the page is at version 7 with title `Release checklist`
- **THEN** the update carries version 8, `minorEdit: true`, the title `Release checklist` and the new body

#### Scenario: a new title

- **WHEN** `-t "Release checklist 2"` is added
- **THEN** the update carries that title

#### Scenario: empty content

- **WHEN** `wf doc edit 12345 -c ""` runs and the page is at version 7
- **THEN** the page's current body is sent again as version 8

### Requirement: wf doc comment adds a comment to a page

`wf doc comment <page> <html>` SHALL add a comment with that storage-format body to the page and print `Added comment to page`.

#### Scenario: a comment

- **WHEN** `wf doc comment 12345 "<p>Checked</p>"` runs
- **THEN** a comment is posted whose container is page `12345`, and the command prints `Added comment to page`

### Requirement: wf doc children lists a page's child pages

`wf doc children <page>` SHALL list at most 25 direct child pages under `Child pages:`, each with its title and the link `<wiki>/pages/<id>/<title>`, the title URL-encoded, or print `No child pages`.

#### Scenario: a page with children

- **WHEN** `wf doc children 12345` runs and the page has two child pages
- **THEN** both titles are printed, each with its link

#### Scenario: a page with none

- **WHEN** the page has no child page
- **THEN** the command prints `No child pages`

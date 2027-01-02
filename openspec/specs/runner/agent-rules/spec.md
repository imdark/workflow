# agent-rules Specification

## Purpose
A person keeps their own rules for agent runs in one NotesGraph note titled "Agent rules": where notes go, naming, tags, what to leave alone. Every Claude Code run on a device reads it at its start, so a rule changes with an edit to the note and no deploy. Some rules only matter for some runs, so a section of the note can be scoped to a project, a tag or an agent, and a run gets only the sections that match it.

## Requirements

### Requirement: The rules are the note titled exactly "Agent rules"

The runner SHALL find the note through the workspace's MCP endpoint (`<url>/api/workspaces/<workspace>/mcp`, the tools `keyword_search` then `read_document`, with the run's NotesGraph token) and SHALL take only a note whose title is "Agent rules", ignoring case and extra spaces. It SHALL drop the "Edited via MCP by …" trailer from the text.

#### Scenario: a note with a longer title also matches the search

- **WHEN** the workspace has the notes "Agent rules", "Agent rules for the robot lab" and "Agent memory"
- **THEN** the rules are the text of "Agent rules", without its "Edited via MCP" trailer

### Requirement: Every Claude Code run reads the note once at its start

The runner SHALL read the note once when it prepares a `claude-code`, `workflow` or `research` job, or a job run on a server profile, and SHALL NOT read it for a command job or a job run through a plain provider.

#### Scenario: a claude-code job

- **WHEN** a claude-code job is prepared and the workspace has the note
- **THEN** the note is read with `read_document` exactly once and its text is in the job's appended system prompt

### Requirement: A run goes on without the note when it cannot be read

When there is no such note, the server has no MCP endpoint, the token is refused or the server cannot be reached, the run SHALL start with no rules. Reading the note SHALL never fail a run.

#### Scenario: no note

- **WHEN** the workspace has no note titled "Agent rules"
- **THEN** the run has no rules

#### Scenario: a server without the endpoint

- **WHEN** the endpoint answers 404, or nothing listens at the server's address
- **THEN** the run has no rules and does not fail

### Requirement: The rules go on the end of the system prompt

When there are rules, the runner SHALL add them after the system prompt, whether that is the built-in one or the server profile's, under words that name the note, tell the agent to follow it, to say in its answer which rule changed a choice and what it changed, and that the note wins where it disagrees with the conventions above. With no rules the system prompt SHALL be unchanged.

#### Scenario: after the built-in prompt

- **WHEN** a claude-code job has the rules "Research notes go under the folder `research`. Tag people notes #person."
- **THEN** the appended system prompt starts with the built-in prompt and its last words are "#person."

#### Scenario: after the server's prompt

- **WHEN** the profile's system prompt is "Be the agent the server says." and there are rules
- **THEN** the appended system prompt starts with that sentence and a blank line, and its last words are the rules'

#### Scenario: no rules

- **WHEN** the rules are empty and the prompt is "Be helpful."
- **THEN** the prompt is unchanged

#### Scenario: what is available goes after the rules

- **WHEN** a Claude Code job with rules starts
- **THEN** its process adds the "Available here" block after them (see `runner/agent-job-runner`)

### Requirement: Subagents get the rules too

When there are rules, the context every subagent is handed at its start (the `SubagentStart` hook, kept in `SubagentStart.json` in the job folder) SHALL end with the same rules, under words that say the user keeps them in a note titled "Agent rules" and to follow them as they apply to the subagent's part of the work. With no rules that context SHALL NOT mention the note.

#### Scenario: a run with rules

- **WHEN** the rules are "Tag tasks #work." and a subagent starts
- **THEN** its context holds "commit as you go" and "Tag tasks #work."

#### Scenario: a run without rules

- **WHEN** there are no rules and a subagent starts
- **THEN** its context does not hold "Agent rules"

### Requirement: An overlong note is cut

After scoping, rules longer than 20,000 characters SHALL be cut there and end with a new line reading "[cut: the note goes on]".

#### Scenario: a note 500 characters too long

- **WHEN** the note is 20,500 characters of unscoped text
- **THEN** the rules end with "[cut: the note goes on]" and are shorter than 20,100 characters

#### Scenario: the long part is for another run

- **WHEN** the note is a "## For tag: other" section of 20,500 characters, then "## Kept" and "short", and the run has no tags
- **THEN** the rules are "## Kept" and "short", uncut

### Requirement: A scope heading names a project, tag or agent

A Markdown heading (one to six `#` at the start of the line, then a space, outside a fenced code block) SHALL be a scope heading when its text is `For project:`, `For tag:` or `For agent:`, in any case and with or without a plural `s`, followed by values separated by commas. Each value SHALL be trimmed, lose a leading `#`, and be dropped when empty. Trailing `#` on the heading line SHALL be ignored. A scope heading left with no values SHALL match no run.

#### Scenario: headings that are scopes

- **WHEN** the heading text is "For tags:  mobile ,  ", "for PROJECTS: #a, b" or "For agents :Researcher"
- **THEN** they read as tag `mobile`, projects `a` and `b`, and agent `Researcher`

#### Scenario: headings that are not

- **WHEN** the heading text is "Formatting" or "For example: x", or "For tag:" with nothing after the colon, or the line is indented or has no space after its `#`
- **THEN** it is an ordinary heading or plain text, and its lines are kept like any unscoped text

#### Scenario: a scope with only empty values

- **WHEN** the note has "## For tag: ," with a rule under it
- **THEN** no run gets that section, whatever its tags

### Requirement: A scoped section runs to the next heading of its rank

A scope heading's section SHALL run to the next heading of the same or a higher rank. Deeper headings SHALL stay inside it.

#### Scenario: a deeper heading inside a section

- **WHEN** the note has "## For project: notes-graph", "* p1", "### Details", "* p1-detail", then "## For tag: mobile, #android", and the run's project is "Notes Graph"
- **THEN** the run gets the project heading, "* p1", "### Details" and "* p1-detail", and nothing of the tag section

#### Scenario: a higher heading closes it

- **WHEN** the note is "# Rules", "## For tag: x ##", "* x", "# Other", "* o" and the run has no tags
- **THEN** the run gets "# Rules", "# Other" and "* o"

### Requirement: A section matches a run by name

A scoped section SHALL match when any of its values equals any of the run's names of that kind after both are normalized: lower case, trimmed, a leading `#` removed, and each run of spaces, `-` and `_` turned into one `-`. A run with no names of a kind SHALL match no section of that kind.

#### Scenario: names that are the same

- **WHEN** the names are "Notes Graph", "notes-graph" and "notes_graph"
- **THEN** all three normalize to `notes-graph`; "#Mobile" normalizes to `mobile` and "a -_ b" to `a-b`

#### Scenario: any value matches

- **WHEN** the section is "## For tag: mobile, #android" and the run's tag is "Android"
- **THEN** the section is kept

#### Scenario: a run with no names

- **WHEN** the run has no project, tag or agent names
- **THEN** only the unscoped parts are kept

### Requirement: A nested scope applies only inside a matching one

A scope heading inside another scoped section SHALL apply only when it matches and every scoped section around it matches too.

#### Scenario: both match

- **WHEN** "### For agent: Researcher" sits inside "## For tag: mobile, #android" and the run has the tag `mobile` and the agent `researcher`
- **THEN** the nested section is kept with its parent

#### Scenario: only the nested one matches

- **WHEN** the run has the agent "Researcher" and no tags
- **THEN** the nested section is dropped, and a top-level "## For agent: Researcher" section is kept

#### Scenario: only the parent matches

- **WHEN** the run has the tag "Android" and no agent
- **THEN** the parent's own lines are kept and the nested section is dropped

### Requirement: A heading inside a code block is plain text

A line that starts, after any indent, with three backticks or three tildes SHALL open a code block, and the next line that starts, after any indent, with the same three characters SHALL close it. Lines in between SHALL NOT be read as headings; they are kept or dropped with the section they sit in. A block that is never closed SHALL run to the end of the note.

#### Scenario: a scope heading in a fence

- **WHEN** the note has a fenced block holding "## For tag: mobile" and "* in fence", then a real "## For tag: mobile" section, and the run has no tags
- **THEN** the fenced block is kept whole and the real section is dropped

### Requirement: Unmatched sections are dropped whole and the rest is tidied

The run SHALL get the unscoped text and the matching sections, heading lines included, in the note's order. Three or more blank lines left in a row SHALL become two, and blank lines at the start and end SHALL be removed. When nothing is left the run SHALL have no rules.

#### Scenario: blank lines left behind

- **WHEN** the note is "a", a blank line, an unmatched "## For tag: x" section, then "## B", four blank lines, "b" and two blank lines
- **THEN** the rules are "a", a blank line, "## B", two blank lines and "b"

#### Scenario: only other runs' sections

- **WHEN** the note is only a "## For tag: mobile" section and the run's tag is "web"
- **THEN** the run has no rules

### Requirement: A run's names come from its item, its repository and its agent

For a job, the project names SHALL be each "Project: <name> (projectId: …)" line of its context, each `project:<value>` on its "Properties:" lines, and the wf project and repository folder name its item is routed to. The folder the runner was started in SHALL add no name when the item is routed nowhere. The tag names SHALL be the comma-separated values on its "Tags:" lines. The agent names SHALL be the agent's name and id.

#### Scenario: a job with two items

- **WHEN** the context has "Project: Notes Graph (projectId: p-1)", "Tags: mobile, bug", "Properties: project:workflow, due:2026-11-12", then "Project: Other (projectId: p-2)" and "Tags: web", the item routes to the wf project `ng` in a folder named `notes-graph`, and the agent is "Researcher" with id `ag-1`
- **THEN** the projects are Notes Graph, Other, workflow, ng and notes-graph, the tags are mobile, bug and web, and the agents are Researcher and ag-1

#### Scenario: a job with an empty context

- **WHEN** the job has no context and its agent is "shows" with id `a`
- **THEN** it has no project or tag names, and the agents are shows and a

### Requirement: The prompt says why a scoped section is there

When the rules a run gets hold a scope heading, the words around them, for the run and for its subagents, SHALL add: 'Sections headed "For project/tag/agent: …" were included because they match this run; sections for other projects, tags or agents were left out.' Otherwise that sentence SHALL NOT appear.

#### Scenario: a job started on a mobile item

- **WHEN** the note has sections for project notes-graph, tag mobile and agent Researcher, and the job's context has "Tags: mobile"
- **THEN** its system prompt and its subagents' context hold the mobile section's rule, the system prompt holds that sentence, and neither holds the project's or the agent's rule

#### Scenario: unscoped rules only

- **WHEN** the rules are "Always rules."
- **THEN** the sentence is not in the prompt

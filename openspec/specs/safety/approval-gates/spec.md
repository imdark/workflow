# approval-gates Specification

## Purpose
An agent profile from NotesGraph can name tools that wait for the person's approval, such as a video render. A prompt that asks the agent to wait is only a request, so wf keeps its own record of the person's answers and refuses a gated tool until the approving one is there.

## Requirements

### Requirement: A gated tool is refused until the person approves

A profile's `gates` is a list of `{"tool", "answer"}`. In a run with gates, each call of a gated tool SHALL be refused until an `ask_user` question of that run has been answered with the gate's `answer`. That one answer SHALL open every gate that names it, for the rest of the run. Tools that no gate names, and runs whose profile has no gates, SHALL NOT be held by it.

#### Scenario: a render before and after the approval

- **WHEN** `mcp__automation__render` and `mcp__automation__render_clips` are gated on "Approve", and the person answers a question with "Approve"
- **THEN** both tools are refused before the answer and go ahead after it

#### Scenario: a tool with no gate

- **WHEN** the same run calls `mcp__automation__transcribe`
- **THEN** the gate does not apply to it

### Requirement: The refusal says how to get the approval

The refusal SHALL name the tool, tell the agent to say what it will do and ask with `mcp__run__ask_user`, with the gate's answer, worded exactly so, as one of the options, and to call the tool again once the person has picked it.

#### Scenario: the reason given to the agent

- **WHEN** `mcp__automation__render` is refused for want of "Approve"
- **THEN** the reason holds the tool's name, `mcp__run__ask_user` and "Approve" in quotes

### Requirement: Only the approving option counts

An answer SHALL open a gate when it equals the gate's `answer` after both are trimmed and compared without regard to case, a "(Recommended)" at the end, or a full stop or exclamation mark at the end. Any other answer, an empty one, and an answer to a question put to another agent SHALL leave the gate as it is.

#### Scenario: the option written in other ways

- **WHEN** the gate's answer is "Approve" and the person's is "approve", "Approve (Recommended)", " APPROVE. " or "Approve!"
- **THEN** the gate opens

#### Scenario: other answers

- **WHEN** the answer is "Revise", "Don't approve", "Approve the script, not the render" or empty
- **THEN** the tool stays refused

#### Scenario: an instruction sent with the answer

- **WHEN** the person answers "Approve" and an instruction they sent meanwhile is added to the result
- **THEN** the gate opens

### Requirement: An approval lasts through a resume, not a fresh start

The person's answers SHALL be kept in `answers.json` in the job's folder. A run resumed on the same machine after an interruption SHALL keep them, so an approval given before still counts. A run that starts over in the same folder SHALL forget them and ask again.

#### Scenario: resumed, then started over

- **WHEN** the person approved, and the run is resumed, and later started from the beginning
- **THEN** the gated tool goes ahead in the resumed run and is refused in the one that started over

### Requirement: A gate that cannot be checked stays shut

The gate's hook SHALL refuse the tool when it cannot read its gates or its input, and when `answers.json` is missing or cannot be read. It SHALL have a limit of 10 seconds and be set to block the call when the hook itself fails.

#### Scenario: a broken record

- **WHEN** the person has approved and `answers.json` then holds text that is not JSON
- **THEN** the gated tool is refused

#### Scenario: gates the hook cannot read

- **WHEN** the hook is given gates that are not JSON
- **THEN** it answers with a deny

### Requirement: An answer that cannot be recorded still reaches the agent

When `answers.json` cannot be written, `ask_user` SHALL still return the person's answer, and SHALL write "Could not record the answer for the approval gate: <error>" to standard error. The gate SHALL stay as it was.

#### Scenario: the record cannot be written

- **WHEN** the person answers "Approve" and writing the record fails
- **THEN** the result of `ask_user` is "Approve" with `isError` false, and the gated tool is still refused

### Requirement: A gate wf cannot read stops the run

Spaces around a gate's `tool` and `answer` SHALL be taken off. When `gates` is not a list, or one of them has no `tool` or no `answer` with text in it, the run SHALL fail with an error that says so, before `mcp.json` is written and before Claude Code is started.

#### Scenario: a gate without an answer

- **WHEN** a profile's gates are "render", or hold a gate with no `answer` or a blank one
- **THEN** preparing the run fails with an error that mentions the gate, and the job's folder has no `mcp.json`

#### Scenario: spaces around the names

- **WHEN** a gate is written as `" mcp__automation__render "` and `" Approve "`
- **THEN** `mcp__automation__render` is refused until the person answers "Approve"

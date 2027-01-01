# jira-custom-fields Specification

## Purpose
Jira issues carry fields beyond the basics, such as a team, story points or a sprint, and each Jira site names and types them differently. wf can read a site's field list, keep named field settings with default values in its config, fill those defaults when it creates an issue, and put a new issue in the active sprint, chosen by the user's board preferences.

## Requirements

### Requirement: The Jira field list is read and looked up by name

wf SHALL read the Jira site's full field list (name, id, custom or not, schema type, allowed values) and look fields up by name ignoring case. `wf config discover-fields` SHALL read it again and print `Discovered <n> Jira fields`. A read that fails SHALL print `Failed to fetch Jira fields: <reason>` and count as an empty list.

#### Scenario: refreshing the list

- **WHEN** `wf config discover-fields` runs against a site with 140 fields
- **THEN** wf prints `Discovered 140 Jira fields` and the hint to use `wf config search-fields <query>`

#### Scenario: Jira cannot be read

- **WHEN** the field list cannot be fetched
- **THEN** wf prints `Failed to fetch Jira fields` with the reason, and every lookup finds nothing

### Requirement: Fields can be searched by name

`wf config search-fields [query]` SHALL print every field whose name contains the query, ignoring case, or all fields when the query is empty. The list is sorted by name under `Found <n> fields:`, each line as `<name>: <id> [<type>]`, with ` (custom)` after a custom field. With no match it SHALL print `No fields found.`

#### Scenario: a query

- **WHEN** `wf config search-fields point` runs and the site has a custom number field `Story Points` with id `customfield_10016`
- **THEN** the output has `Story Points: customfield_10016 [number] (custom)`

#### Scenario: nothing matches

- **WHEN** no field name contains the query
- **THEN** wf prints `No fields found.`

### Requirement: The field commands ask the tracker of the global config

`wf config add-field`, `search-fields`, `discover-fields`, `field-values`, `field-options` and `test-field` SHALL ask the tracker named by `task_backend` at the top level of `~/.wf/config.yaml` (default `jira`), whatever the active project's tracker is. On Linear they answer from Linear's built-in attributes (`tasks/task-backends`); on Markdown there are no fields. `discover-fields` SHALL print `Discovered <n> Jira fields` on every tracker.

#### Scenario: a Linear setup

- **WHEN** `task_backend` is `linear` and `wf config add-field priority --default High` runs
- **THEN** wf saves `custom_fields.priority` with `field_id: priority` and `default_value: High`

#### Scenario: a Markdown setup

- **WHEN** `task_backend` is `markdown` and `wf config search-fields` runs
- **THEN** wf prints `No fields found.`

### Requirement: add-field saves a field setting and resolves its id

`wf config add-field <name> [field]` SHALL save `custom_fields.<name>` in the global config with `field_id`, `project_key` (`--project-key`, default empty) and, with `--default`, `default_value`. A `field` starting with `customfield_` is the id. Otherwise the field (default: `<name>`) SHALL be resolved by exact name, else by the only name containing it. With no single match it SHALL print up to 5 fields containing the text, or `No field found matching '<field>'`, and exit 1 without saving.

#### Scenario: a field found by name

- **WHEN** `wf config add-field points "Story Points" --default 3` runs and the site has that field as `customfield_10016`
- **THEN** wf prints `Resolved 'Story Points' → Story Points (customfield_10016)` and saves `custom_fields.points` with `field_id: customfield_10016`, an empty `project_key` and `default_value: '3'`

#### Scenario: an id given directly

- **WHEN** `wf config add-field team customfield_10100 --project-key ACME` runs
- **THEN** the setting is saved with that id and `project_key: ACME`, and Jira is not asked about the field

#### Scenario: several fields contain the text

- **WHEN** `wf config add-field sprint` runs and three field names contain `sprint`, none of them exactly
- **THEN** wf prints `Multiple fields match`, lists them as similar fields, exits 1 and saves nothing

#### Scenario: no field contains the text

- **WHEN** `wf config add-field nope` runs and no field name contains `nope`
- **THEN** wf prints `No field found matching 'nope'` and the hint to use `wf config search-fields`, exits 1 and saves nothing

### Requirement: Field settings can be listed and removed

`wf config list-fields` SHALL print each saved setting as `<name>: <field_id>`, with ` (project: <key>)` and ` (default: <value>)` when those are set, or `No custom fields configured.` `wf config remove-field <name>` SHALL delete the setting, or print `Custom field '<name>' not found.`

#### Scenario: a setting with a project and a default

- **WHEN** `wf config list-fields` runs with `custom_fields.team` holding `field_id: customfield_10100`, `project_key: ACME` and `default_value: Core`
- **THEN** it prints `team: customfield_10100 (project: ACME) (default: Core)`

#### Scenario: removing an unknown setting

- **WHEN** `wf config remove-field nope` runs
- **THEN** wf prints `Custom field 'nope' not found.` and the config is unchanged

### Requirement: A setting's default can be set and cleared

`wf config set-default <name> <value>` SHALL set the setting's `default_value`, and `wf config clear-default <name>` SHALL remove it. For a name with no setting each SHALL print `Error: Custom field '<name>' not found` and change nothing.

#### Scenario: a default is set

- **WHEN** `wf config set-default team Core` runs and `custom_fields.team` exists
- **THEN** its `default_value` is `Core` and wf prints `Set default value for 'team' to 'Core'`

#### Scenario: no such setting

- **WHEN** `wf config set-default nope x` runs
- **THEN** wf prints the error, with the hint to use `wf config add-field` first

### Requirement: A field's allowed values can be shown

`wf config field-values <name>` SHALL print the field's id, its type, its allowed values with their ids (or `This field accepts any text value`) and the current default. `wf config field-options <name>` SHALL print the allowed values only, or that the field has no predefined options. Both SHALL refuse a name with no saved setting with `Field '<name>' not configured`.

#### Scenario: an option field

- **WHEN** `wf config field-options team` runs and the field's options are `Core` and `Platform`
- **THEN** wf prints `Available options for 'team':` and the two values

#### Scenario: a name that is not configured

- **WHEN** `wf config field-values nope` runs
- **THEN** wf prints `Field 'nope' not configured` and the hint to use `wf config list-fields`

#### Scenario: a setting whose field the tracker does not list

- **WHEN** `wf config field-values team` runs and the tracker lists no field with the setting's id
- **THEN** wf prints `Could not fetch metadata for field 'team' (<id>)`

### Requirement: Options of a Jira option field are looked for in three places

For a Jira option field, wf SHALL ask `/rest/api/2/customFieldOption/<id>`, then `/rest/api/2/customFieldOption/<id>/search`, and then take the distinct values of that field from up to 50 issues of `jira.project` where it is not empty. With none of these the field SHALL count as having no options.

#### Scenario: options only seen on issues

- **WHEN** both option endpoints answer with an error and issues of the project carry the values `Core` and `Platform` in that field
- **THEN** the options are `Core` and `Platform`, each with its option id

### Requirement: test-field converts a value without touching an issue

`wf config test-field <name> <value>` SHALL print the field's id and type and the value converted by that type, and SHALL NOT create or change an issue. For an option field it SHALL also list up to 10 options, marking the one equal to the value with `← TESTED`. It SHALL refuse a name with no saved setting, and print `Could not find field info` when Jira does not list the field.

#### Scenario: a number field

- **WHEN** `wf config test-field points 3` runs and the field's type is `number`
- **THEN** wf prints `Type: number` and `Processed value: 3`

#### Scenario: an option field

- **WHEN** `wf config test-field team Core` runs and the field's type is `option`
- **THEN** wf prints two warnings (`Error fetching field metadata`, `Error fetching field options`), then `Processed value: {'value': 'Core'}` and the options, with `Core ← TESTED`; the option's id is not looked up as it is at creation

### Requirement: Defaults are added to a new Jira issue

When wf creates a Jira issue it SHALL add, for each `custom_fields` entry that has a `default_value` in the config the command runs with, that value under the entry's `field_id`. An entry with a `project_key` SHALL apply only to issues of that project, ignoring case; one without applies to every project. When any default applies wf SHALL print `Applying default field values:` and each id and value.

#### Scenario: a default for one project

- **WHEN** `custom_fields.team` has `project_key: ACME` and `default_value: Core`, and issues are created in projects `acme` and `OPS`
- **THEN** the `acme` issue is created with the field set and the `OPS` issue without it

#### Scenario: no defaults

- **WHEN** no entry has a `default_value`
- **THEN** the issue is created with project, summary, description and issue type only

#### Scenario: a setting in the global config while a project is active

- **WHEN** `custom_fields.team` with a default was saved by `wf config add-field`, and an issue is created under a wf project that has no `custom_fields` of its own
- **THEN** the issue is created without the field, because a project's settings replace the global `custom_fields`

### Requirement: A default may hold variables and be translated by a mapping

Before a default is sent, wf SHALL replace `{variable}` placeholders in it, `{project_key}` standing for the issue's project, and then, when `custom_fields.<name>.value_mapping` in the global config has the resulting text as a key, send the mapped value instead.

#### Scenario: a mapped value

- **WHEN** the default is `core` and `value_mapping` has `core: Core Platform Team`
- **THEN** `Core Platform Team` is sent

#### Scenario: a variable

- **WHEN** the default is `{active_sprint_id}` and that variable resolves to `412`
- **THEN** `412` is what is converted and sent

### Requirement: A default is converted by the field's Jira type

A default SHALL be converted by the field's Jira schema type: `string` as text; `number` as a number; `array` as its comma-separated items; `user` as an account id when it contains `@`, else a user name; `option` as the id of the allowed option with that value, ignoring case, else the value itself; `issuetype` and `priority` as a name. Dates and other types are sent as written, as is the value for a field Jira does not list.

#### Scenario: an array

- **WHEN** the field's type is `array` and the default is `backend, infra`
- **THEN** the list `backend`, `infra` is sent

#### Scenario: an option given in another case

- **WHEN** the field's type is `option`, its options include `Core` with id `10200`, and the default is `core`
- **THEN** the option id `10200` is sent

#### Scenario: an option that is not allowed

- **WHEN** the default matches no allowed option
- **THEN** the value itself is sent as the option's value

#### Scenario: a value that cannot be converted

- **WHEN** the field's type is `number` and the default is `three`
- **THEN** wf prints `Could not process field value 'three' for type 'number'` and sends `three` as written

### Requirement: A new Jira issue is added to the active sprint unless turned off

After creating a Jira issue, wf SHALL add it to the project's active sprint unless `auto_assign_sprint` is false (the default is true). `wf config auto-assign-sprint true|false` SHALL write that key to the global config. When no active sprint is found or the issue cannot be added, wf SHALL print a warning, and for a failed add the hint `wf config auto-assign-sprint false`; the issue stays created.

#### Scenario: turned off

- **WHEN** `wf config auto-assign-sprint false` has been run and an issue is created
- **THEN** no board or sprint is asked for

#### Scenario: no active sprint

- **WHEN** the project has no active sprint
- **THEN** wf prints `Could not find active sprint to assign ticket <KEY>` and returns the new issue

### Requirement: Active sprints are read from one configured board or all of the project's

With `sprint_preferences.board_id` set, wf SHALL read active sprints from that board only (`/rest/agile/1.0/board/<id>/sprint?state=active`) and find none when the board cannot be read or has no active sprint. Otherwise it SHALL collect the active sprints of every board of the project (`/rest/agile/1.0/board?projectKeyOrId=<key>`), skipping a board that does not answer; when the board list cannot be read or is empty it finds none.

#### Scenario: a configured board with no sprint

- **WHEN** `board_id` is `42` and board 42 has no active sprint
- **THEN** wf prints `No active sprints on configured board` and no other board is asked

#### Scenario: a board without sprints

- **WHEN** no board is configured and one of the project's boards answers its sprint request with an error
- **THEN** wf prints that the board does not support sprints and goes on to the next

### Requirement: Among several active sprints the preferences decide

With one active sprint wf SHALL use it. With several it SHALL take the first that fits, in this order: its board is named `sprint_preferences.board_name`, ignoring case; its name contains one of `sprint_preferences.sprint_keywords`, tried in order; its board's name contains one; its name or its board's name contains `core`; else the first found. It SHALL print the name and id of the sprint it chose.

#### Scenario: a preferred board

- **WHEN** boards `Platform` and `Mobile` each have an active sprint and `board_name` is `mobile`
- **THEN** the sprint on `Mobile` is used

#### Scenario: a keyword

- **WHEN** no board name is preferred, `sprint_keywords` is `payments`, and one sprint is named `Payments 12`
- **THEN** that sprint is used

#### Scenario: no preference fits

- **WHEN** nothing is preferred and no name contains `core`
- **THEN** the first sprint found is used and wf prints `Using first available sprint`

### Requirement: With no sprint on any board, an open-sprint search is tried

When no board is configured and the project has boards but none reports an active sprint, wf SHALL search `project = <key> AND sprint in openSprints() ORDER BY created DESC` and use the sprint of the first issue found. With none it SHALL print `No active sprints found for project <key>`.

#### Scenario: a sprint found through an issue

- **WHEN** no board reports an active sprint and the newest issue in an open sprint belongs to sprint `Sprint 9`
- **THEN** wf prints `Found active sprint via JQL: Sprint 9` and uses it

#### Scenario: a configured board with no active sprint

- **WHEN** `sprint_preferences.board_id` is set and that board has no active sprint
- **THEN** the open-sprint search is not tried and no sprint is found

### Requirement: The issue is added to the sprint in two ways before giving up

wf SHALL add the issue to the sprint through Jira's agile sprint call and, when that fails, by writing the sprint id to the issue's `sprint` field. When both fail it SHALL print `Sprint assignment failed with both methods` and the first 100 characters of each error.

#### Scenario: the agile call is refused

- **WHEN** the agile call fails and the field update succeeds
- **THEN** wf prints `Added ticket <KEY> to active sprint: <name>`

#### Scenario: both are refused

- **WHEN** both fail
- **THEN** wf prints both errors, `Could not add ticket <KEY> to sprint (permission issue)` and the hint to turn sprint assignment off

### Requirement: Sprint preferences are saved by wf config sprint-preferences

`wf config sprint-preferences` SHALL save to `sprint_preferences` in the global config: `--board-id <n>` as `board_id`, else `--board-name <text>` as `board_name`; and `--keywords a,b` as the list `sprint_keywords`. With no option it SHALL print the current preferences and save nothing. `--clear` SHALL remove them all.

#### Scenario: a board id and keywords

- **WHEN** `wf config sprint-preferences --board-id 42 --keywords "core, team"` runs
- **THEN** the config has `board_id: 42` and `sprint_keywords` of `core` and `team`

#### Scenario: both a board id and a board name

- **WHEN** `--board-id 42 --board-name Mobile` is given
- **THEN** only `board_id` is saved

#### Scenario: clearing

- **WHEN** `wf config sprint-preferences --clear` runs
- **THEN** `sprint_preferences` is gone from the config and wf prints `Cleared all sprint preferences`

### Requirement: wf config list-boards shows the project's boards and sprints

`wf config list-boards` SHALL print a table of the Jira boards of `jira.project` (default `DEV`): id, name, type, whether the board has sprints and whether one is active (it asks each board for at most 1 active sprint), with the preferred board marked. Below it SHALL print the active sprints, and the saved preferences or how to set them. On a tracker other than Jira it SHALL say that boards are a Jira concept and ask Jira nothing.

#### Scenario: a Linear setup

- **WHEN** `wf config list-boards` runs with `task_backend: linear`
- **THEN** wf prints `Boards are a Jira concept` and points to `wf config linear-status`

#### Scenario: the preferred board

- **WHEN** `sprint_preferences.board_name` is `mobile` and the project has a board `Mobile Team`
- **THEN** that board's row is marked as the target

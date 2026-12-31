# jira-custom-fields: sources

## Code

- `workflow/cli.py`: the `wf config` commands `add-field`, `search-fields`, `discover-fields`, `list-fields`, `set-default`, `clear-default`, `remove-field`, `field-values`, `field-options`, `test-field`, `auto-assign-sprint`, `list-boards` and `sprint-preferences`; `start`, where field values from the command line are switched off.
- `workflow/config.py`: `add_custom_field`, `set_field_default`, `clear_field_default`, `get_custom_fields` and `get_field_value_mapping`, which read and write `custom_fields` in the global config.
- `workflow/backends/jira.py`: the field list and lookups (`_get_fields`, `find_field_by_name`, `search_fields`, `get_field_metadata`), options (`get_field_options`, `_get_field_options_for_id`), conversion by type (`_process_field_value`, `_process_option_field`), defaults at creation (`_get_default_fields_for_project`, `create_issue`), and sprints (`get_active_sprint`, `_select_best_sprint`, `_get_active_sprint_via_jql`, `_add_issue_to_sprint`).
- `workflow/backends/__init__.py`: `get_backend`, which builds the tracker the field commands ask.
- `workflow/variables.py`: replaces `{variable}` placeholders in a default.
- `workflow/projects.py`: `get_effective_config`, which decides whose `custom_fields` a command runs with.

## Tests

- `tests/test_linear_backend.py`: the same `custom_fields` defaults and `auto_assign_sprint: false` on the Linear tracker only, and Linear's answers to field lookups. No test runs the Jira code or the `wf config` field commands.

## Related specs

- `tasks/task-backends`: creating a Jira issue, how the same `custom_fields` settings map onto Linear's own attributes and cycles, and how long the field list and the active sprint are reused.
- `setup/aliases-hooks-variables`: the `{active_sprint}`, `{active_sprint_id}` and `{active_sprint_state}` variables a default can hold.
- `setup/install-and-config`: the config file, and how a project's settings override the global ones.
- `branches/task-start`: `wf start`, which creates a missing task.
- `tools/wf-tools-mcp`: the MCP tool that lists the saved field settings.

## Requirements with no test

- All of them. The Jira field list, the field settings commands, conversion by type, defaults at creation, the sprint search, the choice among sprints, adding the issue to a sprint, `sprint-preferences` and `list-boards` have no test.

## Open questions

- The field commands read and write `custom_fields` in the global config, while an active project's own `custom_fields` replace the global ones at creation and `value_mapping` is still read from the global config. Which of the two places is meant to hold field settings is undecided.
- No command writes `value_mapping`; it can only be added by editing the config file. Whether a command should is undecided.
- `wf start` documents `--field-name=value` and `wf config add-field` says a field name is "used in --field-name=value", but reading field values from the command line is commented out. Field values are set through defaults only.
- `wf config test-field` converts an option value without the field's id, so it shows `{'value': ...}` after two warnings where creation would send the option's id. Whether the test should match creation is undecided.
- Whether `wf config discover-fields` should say "Jira fields" on a Linear or Markdown setup, and whether the field commands should follow the active project's tracker.
- A sprint that was found is reused for 5 minutes whatever project is asked for next (see `tasks/task-backends`). Whether the reuse should be per project is undecided.
- `wf config list-boards` asks each board for one active sprint, so its "and N more" line can never show.
- Whether the open-sprint search should also run when a configured board has no active sprint.

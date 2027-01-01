# task-backends: sources

## Code

- `workflow/backends/__init__.py`: `get_backend`, the `task_backend` values and the setup hints.
- `workflow/backends/base.py`: `Issue` and the operations every tracker answers (`TaskBackend`).
- `workflow/backends/jira.py`: `JiraBackend`: find or create, the picker, listing, transitions by name, creation, comments, the browse link.
- `workflow/backends/linear.py`: `LinearClient` (transport and errors) and `LinearBackend`: teams, states, project scope, issue creation, field mapping, field lookups (`_get_fields`, `get_field_options`), `is_in_review`, cycles, comments, links; `LinearTask` for how an issue is shown.
- `workflow/backends/markdown.py`: `MarkdownBackend` and `MarkdownTask`: the file layout, keys, statuses, comments, the default workflow table, and the empty answers to field lookups.
- `workflow/config.py`: `get_jira_config`, `get_linear_config` and the Keychain helpers for both tokens.
- `workflow/cli.py`: `wf task backend`, `wf config linear-token`, `linear-token-delete`, `linear-migrate-token`, `linear-teams`, `linear-status`, the three Jira token commands, `_issue_link`, and `status`, which asks whether a task is done or in review.
- `workflow/variables.py`: the caller of the active-sprint question (`_resolve_jira_sprint`).
- `docs/LINEAR_BACKEND.md`: the user guide for the Linear tracker; checked against the code.

## Tests

- `tests/test_linear_backend.py`: the Linear tracker against fakes: transport errors, state and team resolution, reads, links, moves, the done and in-review checks, creation, field mapping, field lookups, cycles, comments, project scope.
- `tests/test_task_commands_backend.py`: Linear's get, update, move, close and reject; Markdown's close, reject and default workflow table.
- `tests/test_project_add_linear_project.py`: a Linear project reference used by `wf project add --linear-project`.
- `tests/test_projects.py`: a project's `linear` block kept beside the global one when it is changed.

## Related specs

- `tasks/task-management`: the `wf task` commands that call these operations.
- `tasks/jira-custom-fields`: Jira field defaults and sprint assignment at creation, and the `wf config` field commands.
- `tasks/project-resolution`: which project's settings a command runs with; `wf project add --linear-team` and `--linear-project`.
- `setup/install-and-config`: the layout of `~/.wf/config.yaml`, `wf init` and `wf config set`.
- `setup/aliases-hooks-variables`: the `{active_sprint}` variables that read the active sprint or cycle.
- `branches/task-start`: `wf start`, which finds or creates the task and moves it to in progress.
- `shipping/shipping-stages`: `wf done`, which moves a task to review or done.
- `setup/slack-and-teleop`: the Slack route that has the Linear app file issues; it does not use this tracker.

## Requirements with no test

- The tracker is chosen by task_backend.
- Missing tracker settings are reported with setup hints (only the missing-key error that triggers it on Linear is tested).
- wf task backend shows and switches the tracker.
- Jira credentials come from the global config and the Keychain.
- The Linear API key comes from the environment, the Keychain or the config.
- wf config stores, checks and removes the Linear key.
- wf config shows Linear teams, states and what moves resolve to.
- Linear reads are bounded: the paging of teams and states.
- Jira and Linear find an issue by key or create one from text: all of the Jira side, and creation for a missing key on Linear.
- Markdown finds a task by key or creates one from text.
- The user picks a task from a completion prompt.
- Each tracker lists the user's open assigned work: the Jira and Markdown parts.
- A Jira issue is moved through a transition matched by name.
- Each tracker says when a task is done: the Jira and Markdown parts.
- A new Jira issue is created in the project and assigned to the user.
- Markdown tasks are files with front matter under ~/.wf/tasks: the front matter keys and the `TASK-<n>` key.
- A Jira listing filters by project and status.
- A Markdown listing reads one project folder.
- Field names from custom_fields map to Linear's own attributes: `project`, `due_date`, an assignee by name, and the aliases `priority_label`, `self`, `currentuser` and `current_user`.
- Linear answers field lookups with its built-in attributes: the `labels` and `project` options, and the Markdown answers.
- Only Linear reports a task as in review: the Jira and Markdown side, and what `wf status` prints.
- custom_fields defaults are applied to a new Linear issue: `{variables}` and `value_mapping`.
- Comments are read and written in every tracker: the Jira and Markdown parts.
- Each tracker gives a task's web link when it has one: the Jira link.
- A tracker reuses what it fetched within one process: the Jira and Markdown parts, and the times themselves.

## Open questions

- The Jira tracker signs in with the global `jira` block only. `wf project add --jira-url ... --jira-token ...` stores a URL, email and token on the project, and migrating to projects moves the global `jira` block into a project, but neither is read when signing in. A migrated or per-project Jira setup then reports `Jira configuration incomplete`. Only `jira.project` is taken from the project.
- Free text on the Markdown tracker makes a `TASK-<n>` key inside the current project's folder, while `wf task create` in the same project makes `<PROJECT>-<n>`. Whether the two should agree is undecided.
- A Markdown comment's id is one more than the number of comments, so after a delete a new comment can get an id that is already in use.
- A Markdown task's reachable statuses are read from the current project's workflow table, not from the table of the project that holds the task.
- `docs/LINEAR_BACKEND.md` lists six field names (`priority`, `labels`, `project`, `estimate`, `assignee`, `due_date`). The code also takes `state` or `status` and several aliases, and the "no field" message lists only the six.
- `wf config linear-status` labels the review state `wf review`. There is no `wf review` command; `wf done` moves a task to review.
- `docs/LINEAR_BACKEND.md` says a workspace with no review-like state name "leaves the issue on the in-progress state". The code moves it to the first state of type `started`, which is the in-progress state only when that one comes first.
- The Jira tracker has no single-task lookup, update, move by status, close or reject for the `wf task` commands, so those commands refuse Jira projects.
- A Jira listing with a project or a status has no assignee filter and no ordering; with neither it lists the user's issues of any status.
- The Jira active sprint is cached without regard to the project key, so within one process a second project gets the first project's sprint for 5 minutes.
- Only a missing setting gives the setup hints. A Jira address or login that is refused is not caught where the tracker is built, so the command ends with the Jira library's own error. Whether it should give the hints too is undecided.
- The state options Linear gives for a field lookup are the default team's, whatever team the field setting names in `project_key`.
- Whether Jira and Markdown should report a task as in review, so `wf status` can show it.

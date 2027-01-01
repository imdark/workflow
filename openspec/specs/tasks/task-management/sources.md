# task-management: sources

## Code

- `workflow/cli.py`: the `wf task` command group (`task_create` to `task_comment_delete`), `_project_backend`, `_find_task`, `_journal_task`, `_start_filed_task`, `autocomplete_tasks`, and the top-level `create` and `get-tasks` commands.
- `workflow/run_origin.py`: the run's id, link and title from the environment, and the `Filed by agent run` line.
- `workflow/backends/markdown.py`: templates (`get_task_templates`, `save_task_template`, `create_from_template`), the workflow table (`get_workflow`, `save_workflow`), `delete_task`, `create_project`, `get_projects`, and the folder a command with no project name reads (`_get_project_dir`).
- `workflow/backends/linear.py`: what `show`, `update`, `transition`, `done` and `reject` do on Linear (`get_task`, `update_task`, `transition_task`, `complete_task`, `reject_task`).
- `workflow/backends/jira.py`: `list_tasks`, the only way `wf task show` finds a Jira issue; the Jira tracker has no update, move, close or reject for these commands.
- `workflow/backends/__init__.py`: `get_backend`, which gives a command no tracker when its settings are incomplete.
- `workflow/journal.py`: `in_wf_session`, `record_created_task` and `mark_task`, called after a task is created.
- `workflow/projects.py`: `get_project_for_cwd`, `get_project_key`, `get_current_project` and `repo_for_notesgraph_project`, used to find the project, its key prefix and the owner of `--repo`.
- `wf_completion.zsh`: the completion script that fills `~/.wf/task_cache` from `wf get-tasks`.
- `_wf`: the second completion script, which fills the same cache the same way.

## Tests

- `tests/test_task_create.py`: `wf task create`: the project and key prefix, labels and priority, `--repo`, the journal, `--quiet` and the last line, the run link, `--start`, templates.
- `tests/test_task_commands_backend.py`: `show`, `update`, `transition`, `done`, `close`, `reject` and `comment` in the project's own tracker, with fakes; the Markdown default workflow table; Linear's side of each.
- `tests/test_run_origin.py`: a run with an id but no link does not count as a run; how a run's title is cut for a journal line.
- `tests/test_session_project.py`: the order `--project`, session, folder, current project.
- `tests/test_linear_backend.py`: Linear's listing, comments by number and update, which the `list`, `comment` and `update` commands call.

## Related specs

- `tasks/project-resolution`: which project a command acts on when `--project` is not given, and how `--repo` is matched to a repository.
- `tasks/task-backends`: what each tracker does for create, update, move, comment and list; `wf task backend`; the setup hints for a tracker that is not set up.
- `notes/journal-tasks`: the journal line a new task gets and how it is marked in progress.
- `branches/task-start`: `wf start`, which moves a task and makes its branch.
- `shipping/shipping-stages`: `wf done`, which ships a task; `wf task done` only closes it.
- `runner/agent-job-runner`: sets `NOTESGRAPH_RUN`, `NOTESGRAPH_RUN_URL` and `NOTESGRAPH_RUN_TITLE` for a run.
- `tools/wf-tools-mcp`: the MCP tools that create and list tasks.

## Requirements with no test

- Task commands act in one project's tracker: no project at all, and a tracker that is not set up.
- Labels and priority are set after creation where the tracker allows: the real Linear and Jira trackers (tests use fakes with and without an update).
- Templates are kept per Markdown project: the file and the built-in three (tests reach templates only through a fake at create time).
- wf task template lists, shows and adds templates.
- Jira and Linear tasks are listed grouped by key prefix.
- Listed tasks are ordered by status.
- Markdown tasks are listed by project folder.
- A task is shown with its fields and next statuses: the optional lines (assignee, reporter, labels, components, fix versions, due date, description, transitions).
- wf task show reports a missing task or an error and exits 0: the folder searched on Markdown, the Jira case and the `Error:` line.
- A task's title, description, priority and labels can be updated: labels for a task that is not found.
- Comments can be listed and added: the tracker giving back no comment.
- Comments are edited and deleted by number: at the command level (Linear's own edit and delete are tested in `tests/test_linear_backend.py`).
- Markdown task files can be deleted and opened.
- The Markdown workflow table can be shown and extended: the `show` and `set-transition` commands (the default table is tested).
- wf task project lists and creates task folders.
- wf task project switch sets the current project.
- wf create files a task without starting it.
- wf task with no subcommand prints its help.
- wf get-tasks prints open assigned tasks for completion.
- A tracker that cannot do an operation says so: the `update` and `transition` messages, and the real Jira tracker (tests use a fake with the operation missing).
- A task filed in an agent run links the run: the form without a title, `Filed by agent run: <url>`.
- --start marks a filed task in progress: a step that fails being only a warning.

## Open questions

- `wf task create --template` passes only the template name, title and project to the store. The `--description`, the `Filed by agent run` line, the `#repo:` tag, `--labels`, `--priority` and `--type` are not stored on the task. The journal line still gets the tag. Whether that is wanted is undecided.
- `wf task show`, and the label read of `wf task update`, look in the session's or current project's folder on Markdown, not in the `--project` folder, and among the user's assigned issues on Jira. Whether they should find any task of the named project is undecided.
- `wf task create --priority <name>` on Linear with a name Linear does not know raises after the issue was created, so the command ends with a traceback and never prints the key. Whether the priority should be checked first is undecided.
- The notice `labels and priority are set on markdown tasks only` names Markdown, but Linear takes them too. The wording predates Linear's update.
- `wf task transition` passes the status as typed. A Markdown task moved with `done` gets the status `done`, which the workflow table (keyed `Done`) does not know, so every later move is then allowed.
- The trackers report a failed comment by printing and returning nothing, not by raising. `wf task done --note` and `wf task reject --reason` then print `Note:` or `Reason:` and exit 0 although the comment was not saved.
- `wf create` and `wf get-tasks` do not check that a tracker was built; with incomplete tracker settings they end in a traceback after the setup hints.
- `wf task list --all` ignores `--status`, and `--all` does nothing for Jira or Linear. Any `--on` value other than `jira` or `linear` lists the Markdown store.
- `wf task list` takes its tracker from the effective config and does not accept a wf project name: its `--project` is the tracker's own project, team or folder. The other `wf task` commands take a wf project.
- `wf task show` and the `wf task comment` commands exit 0 when the task or comment is not found; `update`, `transition`, `done` and `reject` exit 1. Whether the exit codes should agree is undecided.
- Adding the first template writes a `templates.yaml` with that template only, so the three built-in templates stop being offered for that project. Whether the built-in three should be kept is undecided.
- `wf task project switch` to a name that is only a task folder says `Switched to markdown project` but changes nothing.
- The command group's help text reads "Task management with Markdown backend", which no longer describes it.
- Key completion for `wf task` arguments reads the Markdown store only.
- `wf task delete` and `wf task edit` act on Markdown files only, with no `--project`; there is no delete for a Jira or Linear task.

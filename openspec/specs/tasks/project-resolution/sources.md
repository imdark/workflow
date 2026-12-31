# project-resolution: sources

## Code

- `workflow/projects.py`: the session project (`session_project`, `PROJECT_ENV`), the folder's project (`get_project_for_cwd`, `project_for_path`), the current project, `get_project_key`, add, update and remove, `migrate_to_project_config`, `get_effective_config`, `repo_for_notesgraph_project`, `set_default_repo`, `get_cwd_repo`.
- `workflow/project_ask.py`: the question `wf ai` asks about a folder no project has (`ask_project`), what is added (`folder_of`, `base_branch`), which folders are never asked about (`too_wide`), and a new project's settings.
- `workflow/session.py`: `configured_repos`, `resolve_repo`, `needed_repo`, `task_home` and `RepoNotHere` for the repository a task is started in; `apply_claude_env`, which sets `WF_PROJECT` for a session.
- `workflow/cli.py`: the `wf project` commands (`add`, `set-linear-team`, `remove`, `list`, `change`, `current`, `migrate`, `set-default-repo`, `add-repo`), `_resolve_linear_project`, `asks_project` and the project choice at the top of `ai`, and the repository choice in `start`.
- `workflow/config.py`: `load_effective_config`, which migrates a single-project config on first read.
- `workflow/state.py`: reads and writes `~/.wf/state.yaml`, where `current_project` is kept.
- `workflow/git_utils.py`: `get_default_branch`, the base branch given to a folder added from the question.
- `workflow/ai_providers/claude.py`: `runs_command` and `prints_once`, the claude commands and flags for which `wf ai` does not ask.

## Tests

- `tests/test_session_project.py`: the order option, session, folder, current project; the saved state left alone inside a session; `WF_PROJECT` set for a session wf starts.
- `tests/test_project_for_path.py`: which project has a folder or subfolder, a shared repository, and the key prefix for each tracker.
- `tests/test_projects.py`: changing a project's settings without losing its other ones; matching a NotesGraph project or repository name to a configured repository.
- `tests/test_project_ask.py`: the folder question: adding to a project, Enter, a new Linear or Markdown project with its login, folders never asked about, and when `wf ai` asks.
- `tests/test_project_add_linear_project.py`: `wf project add --linear-project` and `--linear-team`.
- `tests/test_task_repo_routing.py`: the three ways a task names its repository, the refusal when it is not configured, and `wf start` going to the named repository.
- `tests/test_task_create.py`: `wf task create --repo`, which uses the same name matching to find the owning project.

## Related specs

- `setup/install-and-config`: the config file, and how a project's settings are laid over the global ones.
- `tasks/task-management`: the `wf task` commands, their `--project` option, and `wf task project switch`.
- `tasks/task-backends`: the tracker a project's settings select, and how a Linear project reference is looked up.
- `branches/task-start`: the rest of `wf start`: the blocked check, the branch name, the base branch and the worktree.
- `sessions/ai-session-launch`: the rest of `wf ai`, which runs the session as the chosen project.
- `sessions/claude-accounts`: the Claude login a project's `claude_config_dir` selects.
- `runner/agent-job-runner`: agent jobs, which route a job to a repository by the same task text.

## Requirements with no test

- wf ai --here and --project choose the session's project without switching: the two options themselves and the exit code 2 (the folder lookup behind `--here` is tested).
- wf ai asks which project a folder belongs to when no project has it: the case of a session with `WF_PROJECT` set, and the `--help` flags.
- A folder is added to the project the user picks: the order of branch names tried for `base_branch` (a repository whose only branch is `trunk` is tested).
- wf project add saves a project with one tracker: `--markdown`, the Jira options, more than one tracker, `--default-repo` and a name already taken.
- wf project set-linear-team points a project at another Linear team: the command, its check against Linear and `--force` (the merge of settings is tested).
- Projects can be listed, shown and removed.
- wf project change sets the current project and refreshes the task cache.
- wf project add-repo adds a repository to a project.
- wf project set-default-repo picks the current project's default repository.
- wf project commands print their errors and exit 0.
- A single-project config is migrated to a project.
- wf start picks the task's own repository, then the folder's, the default, the first on disk: the folder, default and first-on-disk choices, the default that is not configured, and the message for no repository.
- Outside a session, a folder in another project's repository switches the current project: the folder nobody has and the sibling folder.

## Open questions

- Reading the config switches the saved current project when the working folder is in another project's repository. `wf project change <name>` run in such a folder is therefore undone by the next command there, and by its own background cache refresh. Whether a read should write is undecided.
- The folder match that switches projects, and the folder match of `wf start`, compare path text, so a sibling folder such as `app-old` counts as inside repository `app`. `wf ai --here` uses real path containment. Whether the two should agree is undecided.
- Migration moves the global `jira` block (URL, email, token) into the project, and `wf project add --jira-*` stores those per project, but the Jira tracker signs in from the global block only. See `tasks/task-backends`.
- Whether `wf project` commands should exit non-zero on an error, as the `wf task` commands do.
- `wf project add --jira-*` keeps the Jira token in the config file in plain text, while the global setup keeps it in the Keychain. Whether it should go to the Keychain is undecided.
- Whether `wf start` should fall back to the first repository on disk when the project's `default_repo` is not a configured repository.
- Whether `wf start` should look for a repository before it moves the task to in progress and makes it the current task.
- `wf project change` refills `~/.wf/task_cache` on a background thread that the command does not wait for, so the refill may not finish before the command ends.
- Whether `wf project add-repo` should make a project's first repository its default, as the folder question of `wf ai` does.

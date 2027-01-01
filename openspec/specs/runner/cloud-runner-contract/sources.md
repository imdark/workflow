# cloud-runner-contract: sources

## Code

- `pyproject.toml`: the package name, the `wf` command, the packages and data files a pip install carries.
- `workflow/cli_agent.py`: `wf agent prepare-task`: its options, reading `title.txt`, and the JSON it writes (`agent_prepare_task`).
- `workflow/deploy/jobs.py`: making a job a task: the title, a keyed item, `task.json`, the BLOCKED and repository refusals, In Progress, the worktree, the prompt (`start_job_task`, `_task_title`, `_filed_task`, `job_home`, `_job_context`).
- `workflow/session.py`: the branch name, the worktree, the base branch, repository fields in a prompt and the BLOCKED rule (`task_branch_name`, `start_in_worktree`, `base_branch_for`, `needed_repo`, `task_home`, `resolve_repo`, `is_blocked`).
- `workflow/git_utils.py`: the worktree's folder name, reusing a worktree, the repository's setup script, the base as origin has it (`create_worktree`, `get_worktree_path`, `run_worktree_setup`, `base_ref`).
- `workflow/projects.py`: the current project, `WF_PROJECT`, a project's settings and repositories, matching a repository by `notesgraph_project`, folder or project name (`get_current_project`, `get_effective_config`, `repo_for_notesgraph_project`).
- `workflow/config.py`: reading `~/.wf/config.yaml` and the top-level `git_enabled` (`load_config`, `is_git_enabled`).
- `workflow/state.py`: `~/.wf/state.yaml`.
- `workflow/backends/__init__.py`: choosing the task backend from `task_backend`, `jira` when it is missing (`get_backend`).
- `workflow/backends/markdown.py`: markdown tasks, their files and keys (`create_issue`, `_get_next_key`).
- `workflow/ai_providers/claude.py`: the task's skills as a Claude plugin folder (`skills_plugin_dir`).
- `workflow/ai_context.py`: the prompt `wf ai` builds for a task (`build_context`).
- `workflow/deploy/terminal_serve.py`: `serve`, its attach, its events and defaults, overrides, the shell rule and the start folder (`serve`, `harness_argv`, `Device`).
- `workflow/deploy/push_guard.py`: `pushes`, `Push`, `changes`, `GitError`.
- `workflow/deploy/repo_config.py`: `without_grants`, and `SECRET_FILES`, which the cloud runner copies.

## Tests

- `tests/test_agent_claude_code.py`: `wf agent prepare-task` for a new and a keyed item, a job becoming a task on its own branch, kept across runs, a job with no configured repository, and a job routed by its project line.
- `tests/test_agent_jobs.py`: the task's title from the item or the instructions, and its cut.
- `tests/test_blocked_tasks.py`: a blocked item or task refused before anything moves.
- `tests/test_task_repo_routing.py`: repository fields in a task's text, and the refusal for a repository that is not configured.
- `tests/test_projects.py`: matching a repository by `notesgraph_project`, folder name or project name.
- `tests/test_base_branch.py`: the base branch from the checkout's setting, and the error when none is set.
- `tests/test_pr_base_branch.py`: a base that only origin has.
- `tests/test_worktree_setup.py`: a new worktree running the repository's setup script, and a failing script.
- `tests/test_terminal_serve.py`: `serve` against a stand-in gateway, overrides, the shell rule, the start folder.
- `tests/test_push_guard.py`: which commands push, what a push changes, git errors, a folder outside a repository.
- `tests/test_repo_config.py`: `without_grants` on skill headers.

## Related specs

- `runner/agent-job-runner`: the same task start for a workflow job on a wf device.
- `runner/device-automations`: the `automation.json` handover a setup step writes, and profile steps on a wf device.
- `branches/task-start`: branch and worktree rules of `wf start`, which this command shares.
- `tasks/task-backends`: the markdown backend and the other backends.
- `tasks/project-resolution`: which project and repository a command acts on.
- `setup/install-and-config`: `~/.wf/config.yaml`, `~/.wf/state.yaml` and their other keys.
- `terminals/remote-terminal`: the terminal protocol behind `serve`: sessions, output, exit, updates, and what a session's environment holds.
- `terminals/direct-terminal-channel`: the direct channel `serve` also offers.
- `safety/push-guard`: which files run by themselves, and the rules built on `pushes` and `changes`.
- `safety/repo-trust-limits`: the skill header fields that are kept, and the secret file list.
- `sessions/ai-instructions-and-skills`: the prompt `wf ai` builds and the task's skills.
- `notes-graph: runners/cloud-agent-runner`: the caller: the image that installs wf (`tools/agent-runner/Dockerfile`), the terminal server script (`tools/agent-runner/terminal-serve.py`), and the push and skill checks (`tools/agent-runner/src/wf-rules.ts`).
- `notes-graph: agents/agent-definitions`: the agent profiles whose setup steps write the wf config and run `wf agent prepare-task` (`packages/backend/server/src/plugins/registry/agent-profiles.ts`).
- `notes-graph: runners/runner-credentials-and-guards`: the cloud runner's own guards, which use the push and skill rules.
- `notes-graph: runners/remote-terminal`: the gateway `serve` attaches to.

## Requirements with no test

- A plain pip install gives the wf command and the modules.
- prepare-task turns a job into a task and writes what the agent needs: the options being required, and the printed line.
- The job becomes a task that is moved to In Progress: the machine's current task staying as it was.
- A job that is prepared again keeps its task: a `task.json` that names a task the backend no longer has.
- The task's branch goes in a worktree beside the repository: the 50-character cut of the folder name, and git turned off.
- The branch starts from the repository's base branch: through this command; a recorded base winning over the config here.
- A new worktree runs the repository's setup script: the 600-second limit, and a worktree that was there already.
- The repository is chosen from the prompt, then from --repo: the `default_repo` and first-on-disk steps, and the title not being read.
- wf reads the project layout the server writes: no test uses the layout as the server writes it; the parts are tested on their own. `WF_PROJECT` here.
- Keys of the layout that wf does not read change nothing.
- A repository with no base branch is refused: through this command, and the task being In Progress by then.
- A prepare-task that fails writes no output.
- serve can be imported and called with the device's connection: trying again while the server cannot be reached, and the attach after a reconnect.
- A refused attach gives no attached event.
- serve tells its caller when it attaches and when a session is asked for: `attached` and `spawn`.
- Options the caller leaves out keep wf's defaults.
- An override is the caller's own command, run as written: no token being added, and the resume option after an override.
- A session inherits the environment of the process that called serve: the caller's other variables reaching the session.
- push_guard gives the pushes in a command: the pair `pushes` returns, and a `Push` the caller builds itself.
- changes says which pushed files run by themselves: `changes` and `GitError` are tested through the guard's own entry point, not called directly as the cloud runner calls them.
- The imports work in a bare environment.

## Open questions

- `pyproject.toml` says Python 3.9 or later, but prepare-task needs `contextlib.chdir`, which Python has from 3.11, and the cloud runner starts Python with `-P`, also from 3.11. Which is the lowest Python wf supports?
- A refused prepare-task ends with an uncaught error and a traceback; the message is in it. Should it print one line and exit with a set code?
- The check for a missing `base_branch` comes after the task is created and moved to In Progress (`start_job_task` in `workflow/deploy/jobs.py`). Should it come first, as the BLOCKED and repository checks do?
- A refused attach raises an error inside the socket library's connect handler (`announce` in `workflow/deploy/terminal_serve.py`). With the python-socketio version read, nothing passes that error to the caller of `serve`, which goes on running without being attached. Should `serve` end, or tell its caller with an event? Mismatch with `notes-graph: runners/cloud-agent-runner`: its start script starts terminals again only when `serve` ends, so after a refused attach the cloud device serves no terminal and logs nothing about it.
- Mismatch with `notes-graph: runners/cloud-agent-runner`: wf runs the repository's `scripts/worktree-setup.sh` for up to 600 seconds inside prepare-task, while the cloud profile gives the whole step 300 seconds, up to 240 of them waiting for the git lock. Past 300 seconds the run fails with the task already In Progress. Should prepare-task run that script at all on a cloud runner?
- Mismatch with `notes-graph: runners/cloud-agent-runner`: wf keeps `task.json` in the job's folder so a job prepared again keeps its task, but the cloud runner empties that folder at every start that does not resume a suspended run. A job claimed again there gets a second task and branch, and the first task stays In Progress. Where should the job's key be kept?
- Mismatch with `notes-graph: runners/cloud-agent-runner`: the cloud profiles let the agent run `wf notes` commands unasked, but the run's environment has no `NOTESGRAPH_WORKSPACE` and the config the server writes has no `deploy.notesgraph`, so each one ends with "No NotesGraph workspace configured." Should the runner set the variables?
- Mismatch with `notes-graph: runners/cloud-agent-runner` (no effect on a run): the NotesGraph server writes a top-level `backend: markdown`, and `name`, `git_enabled` and `github_enabled` inside the project. wf reads none of them. Should the server stop writing them, or should wf read the project's `git_enabled`?
- Nothing in wf marks `serve`, `pushes`, `changes`, `Push`, `GitError` and `without_grants` as used from outside. The cloud runner pins a wf commit, so a rename shows only when the pin moves. Should a test import them as the cloud runner does?
- The cloud runner keeps its own copy of `SECRET_FILES` instead of importing it. The two lists match at this commit. Should it import the list?
- The cloud runner runs one `serve` per workspace at the same time in one process. wf has no test with two at once. Is that use supported?
- The cloud profiles also let the agent run many `wf` commands (`wf task ...`, `wf notes ...`, `wf mem ...` and others). They are specified in their own capabilities and are not listed here. Should this contract list them?

# task-start: sources

## Code

- `workflow/cli.py`: the commands `start`, `switch`, `shelve`, `unshelve` and `branch`; who counts as an agent (`run_by_agent`), the worktree decision (`worktree_for_checkout`) and question (`ask_worktree`).
- `workflow/session.py`: the steps `wf start` shares with agent jobs: the repository a task names (`needed_repo`, `task_home`, `RepoNotHere`), the fallback order (`resolve_repo`), the BLOCKED check (`is_blocked`, `TaskBlocked`), the branch name (`task_branch_name`), the base branch (`base_branch_for`, `remember_base`, `recorded_base`, `BASE_KEY`), and the worktree start (`start_in_worktree`).
- `workflow/git_utils.py`: fetching the base (`fetch_base`), the ref a branch starts from (`base_ref`), the branch in place (`create_branch`, `select_base_branch`, `branch_exists`), worktrees (`create_worktree`, `get_worktree_path`, `safe_branch_dirname`), what a new worktree gets (`add_claude_trust`, `run_worktree_setup`, `link_venv`), the commit prefix (`set_commit_prefix`), the counts of uncommitted changes (`get_uncommitted_changes_summary`), checkout with unshelve (`checkout_branch`), and the stash (`shelve_changes`, `unshelve_changes`).
- `workflow/state.py`: `~/.wf/state.yaml`: the current and previous task, and the shelved branch per repository.
- `workflow/pid_manager.py`: the record of live AI sessions that `wf start` reads (`get_active_ai_sessions`, `is_ai_active`).
- `workflow/terminal.py`: the AppleScript that makes the Terminal app's tab `cd` for `wf switch`.
- `workflow/projects.py`: the repository of the current folder (`get_cwd_repo`) and the project's `default_repo` (`get_default_repo`), which the fallback order reads.

## Tests

- `tests/test_blocked_tasks.py`: the BLOCKED check on a status and on a note item's text, `wf start` refusing and `--force`.
- `tests/test_task_repo_routing.py`: the `#repo:` field and its other spellings, the refusal before the task moves, and the start in the repository the task names.
- `tests/test_base_branch.py`: the base from the setting, from a worktree, from `--base`, recorded on the branch, and the error when none is set.
- `tests/test_start_dirty_checkout.py`: the worktree decision for agents and people, fetching the base, and a dirty checkout refused in place without a terminal.
- `tests/test_worktree_branch.py`: the worktree question answered by the flag or by yes; the branch read from a worktree, not from the current folder.
- `tests/test_worktree_setup.py`: `scripts/worktree-setup.sh` run in a new worktree, failing, and absent.
- `tests/test_worktree_venv.py`: the `.venv` link and the exclude line.
- `tests/test_agent_claude_code.py`: the branch name rules, the same name in place as in a job, a job's task worktree beside the repository with its commit prefix, and a second start reusing it.
- `tests/test_worktree_prune.py`: the worktree folder name for a branch with a slash and a dot.
- `tests/test_pr_base_branch.py`: a base that exists only on origin, and the error without a terminal when it exists nowhere.

## Related specs

- `tasks/project-resolution`: which project a command acts on, and how a NotesGraph project or a `#repo:` name is matched to a configured repository.
- `tasks/task-backends`: fetching or creating the task, the picker, and what In Progress means in Jira, Linear and Markdown.
- `runner/agent-job-runner`: agent jobs, which start their task through the same branch, base and worktree steps.
- `sessions/ai-session-launch`: `wf ai`, which records the live AI sessions that `wf start` looks for.
- `notes/journal-tasks`: the task's line in the day's note, marked in progress by `wf start`.
- `branches/worktree-prune`: removing a task's worktree once its work is on GitHub.
- `shipping/shipping-stages`: `wf done`, which reads the base recorded on the branch.
- `setup/install-and-config`: the `repositories`, `base_branch`, `default_repo` and `git_enabled` settings.

## Requirements with no test

- wf start moves the task to In Progress and makes it current: the `current` and `previous` entries in `~/.wf/state.yaml`, the picker, and the three failure messages.
- Without a named repository the choice follows a fixed order.
- A start with no repository configured stops after moving the task.
- The base is fetched from origin before branching: the warning `wf start` prints when the fetch fails.
- A start run by an agent gets a worktree: the `CLAUDECODE` check and the printed line.
- A checkout with uncommitted changes asks for a worktree: the printed counts, the question's text, and the question skipped after an AI session's question.
- A live AI session asks for a worktree.
- The worktree question is answered by a flag, by yes, or by the person: the prompt on a terminal.
- A task's worktree sits beside its repository: the cut at 50 characters and the `-1` suffix.
- The worktree's branch starts from origin's base, and an existing worktree is reused: the start from `origin/<base>`, and a branch that exists without a worktree.
- A new worktree is trusted by Claude Code.
- A new worktree runs the repository's setup script: the 600 second limit, and a reused worktree not running it again.
- Without a worktree the branch is created in the checkout from a local base: the checkout of the base and the printed line.
- A start in place does not find a base that origin has: `wf start` passing `origin/<base>` on; the picker on a terminal.
- A branch name that is taken is asked about.
- A start in place does not carry uncommitted changes along unasked: the question on a terminal and its three answers.
- The commit prefix is set to the task's key: `wf switch`, and a start in place.
- The branch remembers its base: when `wf start` records and when it does not.
- A start whose branch cannot be made leaves the task In Progress.
- wf start says where the work is.
- With git off wf start only moves the task: the printed line.
- wf switch makes another task the current one.
- wf switch checks out the task's branch.
- With git off wf switch only changes the current task.
- wf shelve stashes the changes and records their branch.
- wf unshelve restores the shelved changes.
- Checking out the shelved branch restores its changes.
- wf branch checks out a branch by name or by search.

## Open questions

- A start in place passes the base on as `origin/<base>` when the remote has it, and then looks for a branch of that name. The spec states what happens today: it fails without a terminal and asks for a local branch on one. The comment in `workflow/cli.py` says the branch is meant to start "from the base as origin has it", as the worktree path does. No test covers the two steps together. Should the start in place branch from `origin/<base>`?
- `commit.template` is set to the text `[<KEY>] `. Git reads that setting as the path of a template file, so `git commit` without `-m` may fail to find a file of that name. Was a commit message prefix meant?
- The commit prefix is written to the repository's shared git config, so a start in a worktree also changes it for the main checkout and every other worktree. Is one prefix per repository meant?
- `wf unshelve` with no `--repo-path` looks the record up under no path and always prints "No shelved changes found.", while `wf shelve` with no `--repo-path` records under the repository's folder. Should `wf unshelve` find the repository of the current folder?
- `wf shelve` counts untracked files as changes, but `git stash push` leaves them. With only untracked files it records a shelf although nothing was stashed, and a later unshelve pops whatever stash is on top. `wf unshelve` also pops the top stash, not the one named `wf-shelved-<branch>`. Should it stash untracked files and pop by name?
- Without `--base`, the base recorded on the branch that is checked out in the repository comes before the repository's `base_branch`. A new task started from a checkout that sits on a task branch with another base is therefore branched from that base. Is that meant, or should only `wf done` read the recorded base?
- `wf switch` sets the commit prefix before it picks the repository, in the repository of the current folder when `--repo-path` is not given. Run outside a git repository it fails there, after the current task has changed. Should the prefix go to the repository it picks?
- `wf switch` checks the branch out in the main checkout and never looks for the task's worktree; when a worktree holds the branch, git refuses the checkout. The note in `workflow/worktree_prune.py` says `wf switch` brings a pruned worktree back. Which is meant?
- `--takeover` is passed to the backend's picker as "include other people's tasks", and no backend reads it. Should the flag go or be made to work?
- The fallback order returns no repository when the project's `default_repo` is not among its configured repositories, even if others exist, and when no configured repository is on disk. `wf start` then goes on with no repository chosen, so its git steps act on the current folder. Should it fall through to the first repository on disk, or stop?
- Only some failures to make the branch are reported as "Failed to create branch". Another git error in the start in place, or an end of input at a prompt without a terminal (a branch name that is taken, started with `--no-worktree` by an agent), is not caught. Should every failure end with that message?
- `docs/github-setup.md` says `wf start` "opens terminal tabs". It sends one `cd` to the front tab of the Terminal app and opens none. Should the doc change?

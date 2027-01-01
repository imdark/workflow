# worktree-prune: sources

## Code

- `workflow/worktree_prune.py`: why a worktree stays (`keep_reason`), where `wf start` would have put it (`made_by_wf`), the pull request's state (`gh_pr_state`), pruning one repository (`prune_repo`), one worktree (`prune_task_worktree`) or every configured repository (`prune`, `all_repo_paths`).
- `workflow/cli.py`: the `prune` command, its flags and what it prints.
- `workflow/git_utils.py`: listing a repository's worktrees (`list_worktrees`), finding the main checkout (`main_checkout`), and the folder name `wf start` gives a branch (`safe_branch_dirname`, `get_worktree_path`).
- `workflow/pid_manager.py`: whether an AI session is recorded as running in a folder (`is_ai_active`).

## Tests

- `tests/test_worktree_prune.py`: removal with the branch kept, ignored files, uncommitted and unpushed work, a branch never pushed, no pull request and a closed one, a merged one, a running AI session, the current folder, a hand-made worktree with and without `--all`, a branch with a slash, the main checkout, a repository named twice, and a dry run.

## Related specs

- `branches/task-start`: `wf start`, which makes the worktrees and decides their folder names, and makes one again when a task is picked up.
- `runner/agent-job-runner`: the end of a `workflow` job, which prunes that job's task worktree by these rules, without `--all`.
- `runner/agent-run-records`: `wf agent worktrees`, for the worktrees that `claude-code` jobs leave under the job folders; those are not looked at here.
- `sessions/ai-session-launch`: where a running AI session is recorded.
- `setup/install-and-config`: the `repositories` settings that say which repositories exist.

## Requirements with no test

- Every configured repository is pruned, each once: reading the repositories from the wf config, and skipping a path that is not in a git repository.
- The main checkout and a worktree with no branch always stay: a detached HEAD.
- Uncommitted and untracked files keep a worktree: `git status` failing.
- A branch without an open or merged pull request keeps its worktree: the `gh` call itself and its 30 second limit (the tests pass the state in).
- A worktree whose folder is gone is reported, not cleaned up.
- The reason given is the first that holds: the order.
- Removal is never forced.
- --dry-run removes nothing: the printed lines.
- wf prune prints what it removed, and with -v what it kept.

## Open questions

- The unpushed check needs `origin/<branch>` in the repository. When GitHub deletes the branch after a merge and a fetch with pruning drops the remote ref, the worktree is kept as "branch not pushed" although its pull request is merged. Should a merged pull request be enough?
- The comparison uses the remote branch as last fetched; nothing fetches first. A worktree can look fully pushed against an old ref. Is a fetch wanted?
- The main checkout is found from a git folder named `.git`. A repository kept as a bare folder with another name (`repo.git`) and worktrees beside it is skipped whole, as if it were not a git repository, so the "bare" reason in the code is never given. Should its worktrees be pruned?
- The module's note says `wf start` and `wf switch` recreate a pruned worktree. `wf start` does; `wf switch` only checks the branch out in the main checkout. See `branches/task-start`.
- `wf done` prints that the worktree "goes once the session ends (agent jobs) or with 'wf prune'", and the command's help calls it safe for a nightly job. Nothing in this repo runs `wf prune` on a schedule. Should wf set one up, or is that left to the person?

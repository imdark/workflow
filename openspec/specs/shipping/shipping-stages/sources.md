# shipping-stages: sources

## Code

- `workflow/ship.py`: the four stages (`STAGES`), the statuses that wait for a merge (`AWAITING_MERGE`), moving a task forward only (`advance`, `stage_index`, `current_status`), whether a branch landed (`is_merged`, `pr_state`), and moving groups of tasks (`promote_merged`, `promote`).
- `workflow/cli.py`: the `done` command: the task, the repositories, the existing pull request, the push, the pull request, the move to Committed and the lines it prints.
- `workflow/cli_deploy.py`: the `cloud` command of `wf deploy` (`deploy_cloud`), which moves tasks to Merged, Deployed and Done around a deploy, and which tasks it takes (`_project_tasks`).
- `workflow/git_utils.py`: what `wf done` pushes and opens: `unpushed_commits`, `has_diff_with_base`, `base_ref`, `push_branch`, `create_pr`, `pr_text`, `commit_summary`, `AGENT_PROMPT_PREFIX`, `check_existing_prs_for_issue`, `current_branch`.
- `workflow/session.py`: the base a pull request goes into (`base_branch_for`, `recorded_base`) and the branch name a task's merge is looked up by (`task_branch_name`).
- `workflow/backends/markdown.py`: a backend that stores any status by name (`transition_task`).
- `workflow/backends/linear.py`: `transition_task` for Linear, which moves to a workflow state matched by name, and `list_tasks`, which gives a deploy the issues assigned to the person.
- `workflow/backends/jira.py`: a backend with only `move_to_review` and `move_to_done`.

## Tests

- `tests/test_ship.py`: the stage order, no step back, the status looked up, the mapping onto review and done, a non-stage refused, which tasks move to Merged and to the next stage, and when a branch has landed.
- `tests/test_done_existing_pr.py`: which pull request counts as the branch's own for the task, and the count of unpushed commits.
- `tests/test_pr_text.py`: the pull request's title and body for a person's task, an agent's task with one or several commits, and a given title and body.
- `tests/test_pr_base_branch.py`: a base that exists only on origin, the comparison with it, and the error for a base that exists nowhere.
- `tests/test_base_branch.py`: the base from `--base`, from the branch's record and from the repository's setting, and the error when none is set.
- `tests/test_worktree_branch.py`: the branch taken from the path given, not from the current folder.

## Related specs

- `shipping/cloud-deploy`: the deploy itself: the project's deploy settings, bringing the checkout up to date, the deploy command and the verify URL.
- `shipping/pull-requests-and-ci`: reading a pull request, its checks and CI runs after `wf done` opened it.
- `branches/task-start`: `wf start`, which names the branch and records its base.
- `branches/worktree-prune`: `wf prune`, which removes the worktree once the pull request is up.
- `notes/journal-tasks`: the task's line in the day's note, which follows each stage.
- `setup/slack-and-teleop`: the Slack posts `wf done` makes after the pull request.
- `tasks/task-backends`: what review and done mean in Jira, Linear and Markdown, and how statuses are stored.
- `safety/push-guard`: what may be pushed when an agent runs `wf done`.
- `runner/agent-job-runner`: agent jobs, whose agents run `wf done --task` at the end of their work.

## Requirements with no test

- A stage is stored the way the task backend can hold it: Linear's matching of a state by name.
- wf done finishes the current task, or the one --task names.
- wf done works in the repository it is run from: the choice between `--repo-path`, the current folder and every configured repository.
- The pull request goes into the branch's base: the exit of `wf done`.
- The base is compared as origin has it, and a base that exists nowhere is an error: the exit of `wf done`.
- wf done pushes what origin lacks, then opens the pull request: the pushes, the question on a terminal and the lines printed.
- The pull request is opened with gh, titled with the task's key: the `gh pr create` call and `--reviewers`.
- A branch that already has the task's pull request only gets its new commits pushed: the push and the two lines printed.
- gh saying a pull request exists is not a failure when it is the task's.
- wf done moves the task to Committed and never to Done.
- wf done leaves the worktree and the branch in place.
- wf deploy cloud first moves landed tasks to Merged: the command itself, `--plan`, and the branch name used.
- A branch has landed when its pull request is merged, else when the base holds its tip: the `gh` call and its 30 second limit.
- Only backends that hold stage names take part in a deploy's moves.
- A deploy that succeeds moves the Merged tasks to Deployed: the command, its exit code and `--plan`.
- A deploy that is verified moves its tasks to Done.

## Open questions

- The notes in `workflow/ship.py` and `workflow/cli_deploy.py` say that only the Markdown backend stores stage names and that Jira and Linear map every stage short of Done to their review state. The Linear backend now sets a status by name, so on Linear a stage is looked up as a workflow state called "Committed", "Merged" or "Deployed", and `wf deploy cloud` takes Linear issues into its moves. A team without such states gets no move at all, and wf still prints "Task <KEY> → Committed" or "<KEY> merged → Merged" because the answer is not read. Which is meant for Linear?
- The check for no step back reads the status by name. A Linear or Jira task whose status is not one of the four names (for instance "In Review" after `wf done` on Jira) counts as before every stage, so a repeated `wf done` asks the tracker for review again. Is that meant?
- `docs/LINEAR_BACKEND.md` says `wf done` moves a Linear issue to review when it opened a pull request and to done otherwise. The code never moves a task to done from `wf done`, and for Linear it asks for a state named "Committed".
- With `--plan`, `wf deploy cloud` still moves landed tasks to Merged before it prints "--plan: nothing was deployed". After a failed deploy it prints "no task statuses changed" although the moves to Merged of that run stay. Is a plan meant to change nothing?
- Tasks are moved to Done only when they were at Merged when this deploy began. A task left at Deployed by an earlier deploy, because the verify URL failed or was not set, is never moved to Done by a later one. What moves it?
- `--reviewers a,b` becomes `--reviewer a b` in the `gh pr create` call, so every name after the first is passed as a separate argument, which `gh` is likely to refuse. Was `--reviewer a,b` meant?
- A task filed by an agent job is recognised by a description that starts with "THE TASK - ", and its commits are read from `origin/<base>..HEAD` even when the base exists only locally; the body is then empty. Should the local base be read then?
- When a branch is not on origin and its base exists nowhere, `wf done` counts no unpushed commits and prints "No differences with base branch" in place of the error it gives for a pushed branch. Should both cases give the error?
- `wf done` asks about Slack on a terminal and posts the task as complete to a configured Slack webhook even when nothing was committed. See `setup/slack-and-teleop`. Is a post wanted for a task that did not move?

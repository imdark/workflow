# pull-requests-and-ci: sources

## Code

- `workflow/pr.py`: the readers (`pr_summary`, `pr_list`, `pr_checks`, `ci_runs`, `ci_workflows`, `ci_run`, `pr_review`), the `gh` wrapper and its errors (`gh`, `PrError`), naming a pull request (`resolve_pr`), the task (`task_key`, `linked_task`, `find_task`), counting checks (`summarize_checks`), the verdict (`verdict`), logs and annotations (`_failed_log`, `_annotations`, `_tail`), workflow triggers (`_workflow_triggers`), the limits (`LOG_TAIL`, `DIFF_LIMIT`, `MAX_FAILED_LOGS`, `MAX_ANNOTATIONS`, `WORKFLOW_RUN_SCAN`), and the text each command prints (`format_summary`, `format_list`, `format_checks`, `format_runs`, `format_workflows`, `format_run`, `format_review`).
- `workflow/cli.py`: the `wf pr` commands `show`, `list`, `checks`, `runs`, `workflows`, `run` and `review`, their options, `--json`, and the exit codes (`_pr_call`).

## Tests

- `tests/test_pr.py`: the task key and the task of a pull request, the verdicts, the counted checks, naming a pull request by key, number or branch, failing checks with steps, annotations and logs, the log through the API, the first three logs, a long log's end, listing runs, one run's jobs, the review with its discussion and diff, the list's marks, `gh`'s errors, and workflows with their triggers and last run.

## Related specs

- `tools/wf-tools-mcp`: the tools `pr_status`, `pr_list`, `pr_checks`, `pr_review_context`, `ci_runs`, `ci_run` and `ci_workflows`, which give the same answers to an agent as JSON, and which of them an agent run may use without asking.
- `shipping/shipping-stages`: `wf done`, which opens the pull request and titles it with the task's key that is read back here.
- `shipping/release-and-backup`: the release commands, which watch a deploy's run through the same run readers.
- `branches/task-start`: the branch name `<key>-<title>` that the task key is read from.
- `tasks/project-resolution`: which project owns a repository path.
- `tasks/task-backends`: looking a task up by its key in Jira, Linear or Markdown.

## Requirements with no test

- wf pr reads GitHub through gh and changes nothing: the commands and `--repo-path` (the tests call the readers, and cover `--repo`).
- wf pr without a command prints its help.
- Answers are text, or JSON with --json: the `--json` output of the commands.
- What gh complains of is what the caller is told: the "❌" line, exit 2, the time limits and the two other messages.
- Every pull request answer names its task: which backend is asked (the tests pass the lookup in), and the task's `url`.
- wf pr show prints the summary as lines.
- The printed summary ends with the task: "(not in the tracker)" and "none found in the branch or title".
- wf pr list lists the repository's pull requests with checks and task: `--state` and `--limit`.
- wf pr checks says why each failing check failed: the exit code.
- A failing check names the files and lines it pointed at: the limit of 20.
- The end of a failing job's log is given for the first three jobs: the 4,000 character default, and a cancelled check getting no log.
- wf pr checks prints failing checks first, then the ones still running: the "still running" line.
- wf pr run shows one run's jobs and why the failed ones failed: the exit code, `--no-logs` and the limit of 3 logs.
- wf pr run prints the run, then each job: a run still going, the second line and the job lines (the tests cover the first line and "failed at").
- A pull request is named by number, URL, branch or task key, or left out: a result whose branch names another key.
- Failing and running checks are named, with their run and job: a URL with a run and no job, and a check with no conclusion.
- The verdict is the first thing in the way of merging: "merged" with no merge commit.
- What starts a workflow is read from its file in the checkout: "after <workflows>", a file that cannot be parsed, and a file with no events.
- The diff is given up to 60,000 characters: the default limit, and a diff that cannot be read.

## Open questions

- An argument made only of a word, a dash and a number is always taken as a task key. A branch named like that (`release-2`, `hotfix-12`) cannot be given as a branch: it is searched for as a task and ends in "No pull request for RELEASE-2 in this repository". Should a branch of that name be tried when the search finds nothing?
- The task key is read from any branch that starts with a word, a dash and a number, so `release-2024-notes` gives the key `RELEASE-2024`, which is then looked up and shown as "not in the tracker". Should the key be limited to the project's own prefixes?
- A cancelled check counts as failed: the verdict says "check failing" and `wf pr checks` exits 1, though a run cancelled because a newer push replaced it is not a failure of the change. Likewise `wf pr run` exits 1 for a cancelled run. Is that meant?
- `wf pr list` looks each pull request's task up in the tracker, one lookup a row. With a remote tracker and the default limit of 30 that is up to 30 calls. The reader has a keys-only mode, but no command or flag reaches it. Is a flag wanted?
- A workflow's last run is matched by the workflow's name among the newest 100 runs of the repository. Two workflows with the same name share one last run, and a workflow that ran before those 100 shows "none in the last 100 runs". Should the runs be asked for per workflow?

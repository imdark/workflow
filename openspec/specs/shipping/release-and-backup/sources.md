# release-and-backup: sources

## Code

- `workflow/release.py`: finding the repository's section (`main_checkout`, `find_release`, `save_release`), the two kinds (`kind`, `machines`), the command release (`command_line`, `command_cwd`, `sync`, `run_command`, `latest_run`, `watch_run`), the machines release (`shell_for`, `machine_state`, `released_sha`, `shipping`, `plan`, `roll`, `wait_for_restart`, `release`) and the printed lines (`format_plan`, `format_outcome`).
- `workflow/cli_release.py`: `wf release`, `wf release status`, `wf release config`, `wf release add`, `wf release remove`: options, questions, exit codes.
- `workflow/backup.py`: the backup's name (`backup_name`), the bash script and its checks (`_script`, `take`), listing (`list_backups`), retention (`prune`), copying (`fetch`) and the printed lines (`format_taken`, `format_list`, `size`).
- `workflow/cli_backup.py`: `wf backup`, `wf backup list`, `wf backup fetch`, `wf backup config`.
- `workflow/deploy/cloud.py`: `sync_checkout` and `verify`, which a command release uses for its `checkout` and its `verify_url`.
- `workflow/cli.py`: where the `release` and `backup` command groups are attached.

## Tests

- `tests/test_release.py`: which release a folder has, the command release (list, confirm, release, URL, failure, watch, status), the machines release (plan, skips, roll, requirements, runner wait, exit codes), and config, add and remove. Machines answer through a fake shell; the release command, `gh` and the URL check are replaced.
- `tests/test_backup.py`: a backup's name and content, each failed check, retention, list, fetch, the command's exit codes, config, and the same script over ssh. The bash script really runs on a temporary folder.

## Related specs

- `shipping/cloud-deploy`: how a checkout is brought to its branch, and how a URL is checked.
- `shipping/pull-requests-and-ci`: how workflow runs are listed, read and printed (`wf release --watch` uses it).
- `runner/device-registry`: the ssh settings a machine's `ssh` name is looked up in.
- `runner/agent-service`: the agent runner that restarts itself on new code once its jobs are done.
- `tasks/project-resolution`: projects and their `repositories`.
- `setup/install-and-config`: `~/.wf/config.yaml`.

## Requirements with no test

- A command release that fails exits with the command's code: a `verify_url` that does not answer (exit 1).
- A release checkout is brought to its branch before the command runs: no release test sets `checkout`.
- --watch follows the run a release started: the `gh run watch` command line, and `--json`.
- Watching exits by the run's result: a run that completed without success, no run yet, no `watch` set, and runs that cannot be read.
- The plan for machines says what each one would get: the fetch of the branch, the count of commits, the pull request lines and the changed requirement files are replaced in the tests, so reading them from git is untested. The "<branch> is at <commit>" line.
- A released branch that cannot be fetched stops the release.
- A machine that cannot take the release is left alone: "skip: has commits main doesn't", and a machine at the released commit that is on another branch or has changes.
- A release to machines fast-forwards each checkout: the "Release to <names>?" question (the tests pass `--yes`), and a merge that fails.
- wf waits for each runner to restart, and does not interrupt it: the "waiting for its runner" line, and a runner that is gone and not replaced.
- A release to machines exits by whether it landed everywhere: `--watch` and `wf release status` on machines, and "nothing released".
- A machine is this one, or one wf reaches over ssh: the ssh lookup, the unknown name, the connect limit.
- A command sent over ssh has a time limit.
- wf release config, add and remove write the repository's release: removing a machine that is not there.
- A backup is the command's output, compressed and named: the `gzip` fallback and the default extension.
- A backup counts only when it passes every check: a damaged archive, a compressor that fails, and the default of 5 GB.
- A backup that fails without a reason of its own reports the machine's last line: "exit <code>", and "cannot use <dir>".
- wf backup reports what it took: the "==> backing up" line.
- Only wf's own old backups are removed: the default of 10, and a removal or listing that fails.
- wf backup list shows every file in the folder: `--json`, and a folder that does not exist.
- wf backup fetch copies a backup to this machine for its owner only: a copy over ssh, and the message when there is no wf backup.

## Open questions

- A command run on this machine (no `ssh`) has the same time limits as one sent over ssh, but reaching one while a checkout is moved, a runner is waited for or a backup is taken ends `wf release` or `wf backup` with an uncaught error. Should it be reported as over ssh (exit 124, "timed out after <n>s")?
- `wf backup fetch` over ssh has a 3,600 second limit that, when reached, ends the command with an uncaught error and leaves the partial copy. Should it remove the copy and exit 1 like a failed copy?
- When the checkout's requirement files change, only `requirements.txt` is installed, also when the file that changed is `pyproject.toml`. Is that enough for a change to `pyproject.toml`?
- A runner that exited and was not replaced within the wait is reported as "still on the old code". Should it be told apart from a runner that is busy?
- When removing old backups fails after a good backup, `wf backup` exits 1 although the backup exists, so `wf backup && wf release` does not release. Is that wanted?
- The skip reason "has commits main doesn't" says `main` whatever `branch` is. Should it name the branch?
- `wf backup list` on a folder that exists and is empty fails with "exit 1", where "No backups." was probably meant: the listing loop's exit status is that of its last file test. For the same reason a folder whose last entry by name is not a regular file fails the listing, and so the removal of old backups after a good backup. Is this a bug to fix?
- A `release` whose `machines` map has only entries without a `path` counts as a release to machines with no machine: `wf release` prints the branch line and "nothing to release" and exits 0. Should it say that no machine is set?

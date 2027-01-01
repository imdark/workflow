# cloud-deploy: sources

## Code

- `workflow/deploy/cloud.py`: the project's target (`CloudTarget`, `target_from`, `find_target`), bringing the checkout to its branch (`sync_checkout`), running the command (`run_deploy`, `head_revision`) and checking the URL (`verify`).
- `workflow/cli_deploy.py`: `wf deploy cloud-config` and `wf deploy cloud` (`deploy_cloud_config`, `deploy_cloud`): options, printed lines, the question, exit codes, and when tasks are moved.
- `workflow/actions/deploy.py`: the `cloud_deploy` action (`CloudDeployAction`).
- `workflow/net.py`: which errors count as a network error for the URL check (`NETWORK_ERRORS`).

## Tests

- `tests/test_ship.py`: a target needs `repo` and `command`; the checkout is fast-forwarded; another branch and a dirty tree are refused.
- `tests/test_cloud_deploy_action.py`: which project the action deploys, its result, and a checkout that cannot be synced.
- `tests/test_dropped_connection.py`: a server that does not answer with HTTP fails the URL check.

## Related specs

- `shipping/shipping-stages`: Merged, Deployed and Done, and which tasks can hold them.
- `shipping/release-and-backup`: `wf release`, which uses the same checkout sync and URL check.
- `notes/journal-tasks`: the task's line in the day's note, moved along with each stage.
- `setup/monitors-and-actions`: the action types, of which `cloud_deploy` is one.
- `runner/device-automations`: automations written as actions, which is how `cloud_deploy` is run.
- `tasks/project-resolution`: the current project and its default repository.
- `notes-graph: platform/release-and-deploy`: `scripts/release.sh`, the command NotesGraph's cloud deploy runs.

## Requirements with no test

- wf deploy cloud-config shows or sets the current project's deploy: no test runs the command.
- wf deploy cloud says what would ship, and --plan stops there: no test runs the command.
- The checkout is brought to the branch as the remote has it: a detached checkout.
- A checkout that cannot be brought there is not deployed, and nothing is discarded: a failed fetch, a failed move, ending on another commit, and an untracked file.
- wf deploy cloud asks before it runs the command: no test runs the command.
- The deploy command runs in the checkout and its exit code decides: no test runs the command.
- The verify URL must answer without an error status: a passing status, an HTTP error status, the 30 second limit, and what `wf deploy cloud` prints and exits with.
- The cloud_deploy action deploys without asking and reports the commit: a failing command, and a URL that fails.

## Open questions

- `wf deploy cloud --plan` moves merged tasks to Merged before it stops, so a plan changes task statuses. A failed deploy prints "no task statuses changed" after the same move. Whether the move belongs before the plan is undecided.
- The `cloud_deploy` action reports `success` true when the command exited 0 and the URL check failed (`verified` false), so an automation's step counts as passed. `wf deploy cloud` exits 1 in the same case. Should the action fail too?
- `wf deploy cloud` deploys the current project only; the action also falls back to the only project that has a cloud deploy. Should the command fall back the same way?
- Mismatch with `notes-graph: platform/release-and-deploy`: wf brings the checkout to `origin/<branch>`, names that commit and picks the tasks to move before it runs the command, but NotesGraph's `scripts/release.sh` moves `main` to `stage` itself. With `branch: main`, the commit wf asks about and reports is the one before the release, and tasks merged only into `stage` are not moved to Deployed in that run. Should wf read the commit and the tasks again after the command?
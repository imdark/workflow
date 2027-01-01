# multi-agent-plans: sources

## Code

- `workflow/cli_plan.py`: the `wf plan` commands (`templates`, `check`, `start`, `status`, `answer`, `stop`), their options, exit codes and the default template.
- `workflow/plans.py`: the calls to the plans API, the repo's lanes file (`repo_lanes`), naming the repo in the goal (`start_plan`), finding a run and a gate (`resolve_run`, `waiting_gate`, `pick_option`), and what is printed (`format_runs`, `format_run`).
- `workflow/deploy/plan_work.py`: a step's `work` (`work_of`), its branch and merges (`prepare`), the glob matching and the edit hook (`in_lane`, `refusal`, `decision`, `main`, `hook_settings`), committing leftovers and pushing (`commit_leftovers`, `push`), and the time each git command gets (`GIT_TIMEOUT`).
- `workflow/deploy/job_exec.py`: when the step's branch is prepared, and the commit and push after the agent ends (`run`, `_hand_on`).
- `workflow/deploy/jobs.py`: `work` read from the job (`Job.from_payload`), written to `cmd.json` and `work.json`, and the hook added to the run's settings (`run_settings`).
- `workflow/agent_runs.py`: the NotesGraph client for the configured workspace (`client_from_config`) and its error.
- `workflow/cli.py`: registers `wf plan`.
- `docs/PLANS.md`: the commands, lanes and what the device runner does for a step, as documented.

## Tests

- `tests/test_plans.py`: starting a run with the repo and its lanes, the lanes file, answering a gate, finding a run, what a run prints, and the commands end to end against a stub server.
- `tests/test_plan_work.py`: reading `work`, glob matching, refused edits, branches and merges against a real origin, the hook as a module, the hook in a run's settings, the job process on a stand-in agent, and the push held for a yes.

## Related specs

- `safety/push-guard`: the question asked before wf pushes a step's branch that holds files that run by themselves.
- `runner/agent-job-runner`: the job, its worktree, its settings and its other hooks.
- `runner/agent-run-records`: the record of what a run changed.
- `runner/agent-run-checkpoints`: a resumed attempt, which does not prepare the step's branch again.
- `shipping/lint-and-second-opinion`: `wf second-opinion`, which `docs/PLANS.md` also describes.
- `setup/install-and-config`: `deploy.notesgraph.workspace`, `deploy.notesgraph.url` and the NotesGraph token.
- `tasks/project-resolution`: how `#repo:<name>` in a task picks the repo a device runner works in.
- `notes-graph: agents/plans`: plans, their steps, gates, templates and lanes, the `/api/plans` routes, and the server's check of every path a step changed.
- `notes-graph: runners/runner-protocol`: the claim that hands a runner a step's job with its `work`, and the report that ends it.
- `notes-graph: runners/cloud-agent-runner`: the cloud runner's own handling of a step's `work`, which matches globs the same way.

## Requirements with no test

- wf plan talks to the plans API of the configured workspace: a missing token, `deploy.notesgraph.url`, and the help printed with no command.
- wf plan templates lists the plans the server ships: "No templates." and `--json`.
- wf plan start runs one plan: a template, a plan note or a plan file: exit 2 from the command when more than one is given.
- wf plan start prints the run and how to follow it: `--json`.
- The lanes file maps each lane to its path globs: the exit code and the file named in the error.
- A run is named by its id or the start of it: the limit of 50 runs.
- wf plan status shows one run with its steps: the goal cut to 70 characters, the run's error, and `--waiting` and `--limit` having no effect.
- A step's line says how it stands: `run <job id>` on a running step.
- wf plan answer finds the gate to answer: more than one waiting gate.
- The answer is sent with the person's words: `--json`.
- wf plan stop stops a run: `--json`.
- A plan step's job says where its code goes: that the run fails before the agent starts (only the reading of `work` is tested).
- The step starts on its own branch: the log lines.
- A step with no checkout or no way onto its branch fails in words: git failing to check the branch out.
- The earlier steps' work is merged in before the agent starts: the committer's name and the log line.
- A step's git commands are given five minutes each.
- A run with work gets a hook on its edits: the 10 second timeout.
- An edit the lane does not cover goes ahead: a call that names no file, a folder that is not in a git repository, and a link that leads out of the repository.
- What the agent left uncommitted is committed on the step's branch: the commit of a run that ended in an error, the skip when the run was stopped, the message and the committer.
- The branch of a step that ended well is pushed: a push that fails.

## Open questions

- A `work` that is not an object (a string, say) is dropped when the job is read, so the job runs as an ordinary one with no branch and no lane, though the reader of `work` would refuse it. Should such a job fail?
- The lanes file is read from under a top-level `lanes` key when there is one, so a repo cannot name a lane `lanes` at the top level beside other lanes. Is the `lanes` key form wanted?
- `docs/PLANS.md` says the hook refuses "an Edit or Write"; the code also covers `MultiEdit` and `NotebookEdit`. The doc is behind the code.
- `docs/PLANS.md` leaves a change made through a shell command to the server's check. A device runner's hook lets it by, and so it lets by every edit when its working folder is not in a git repository. Is the server's check enough for both?
- Starting a run can carry a note and block (`docId`, `blockId`) in the request, but no command passes them. Should `wf plan start` take them?
- An error wf does not expect while it commits or pushes a step's work is only logged (`⚙ couldn't hand on the step's work: …`) and the run still ends well, so a step can be reported done with its branch not pushed. Should that fail the run, as a failed push does?
- The edit hook is added only for jobs that run Claude Code. A step run by another provider is put on its branch and pushed, with no hook on its edits. Does the server ever send `work` to such a job?
- Mismatch with `notes-graph: agents/plans`: `wf plan answer` with no `--run` reads `/runs/waiting` without `mine` and takes the first run. When someone else started it the server refuses the answer with 403, though the person has a gate of their own waiting.
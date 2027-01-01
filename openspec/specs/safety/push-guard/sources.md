# push-guard: sources

## Code

- `workflow/deploy/push_guard.py`: the hook, which commands push, which files count, the question.
- `workflow/deploy/jobs.py` (`run_settings`): attaches the hook to every run, with its timeout.
- `workflow/deploy/jobs.py` (`_let_through`): records an approval given while the run was suspended.
- `workflow/deploy/job_exec.py` (`_hand_on`): the check before wf pushes a plan step's branch.
- `workflow/deploy/repo_config.py` (`only_describes`): whether a skill's file grants or runs anything.
- `workflow/deploy/steer_hook.py` (`questions_for`): the connection the question is asked over.

## Tests

- `tests/test_push_guard.py`: which commands push, which files count, what the question shows, the answers.
- `tests/test_agent_suspend.py`: an approval given while the run is suspended.
- `tests/test_plan_work.py`: the check before wf pushes a plan step's branch.

## Related specs

- `safety/repo-trust-limits`: what a skill's header may grant.
- `runner/agent-run-interaction`: how a question reaches the person and how the answer comes back.
- `runner/cloud-runner-contract`: the names NotesGraph's cloud runner imports from this module (`pushes`, `changes`, `Push`, `GitError`).
- `notes-graph: runners/runner-credentials-and-guards`: the cloud runner's own push guard, which shares these rules.

## Requirements with no test

- The person is asked as a question and shown the change: the cut at 12,000 characters, and marking the run as waiting for a person.

## Open questions

- `hooks.json` counts anywhere in the tree, by name alone. Whether that is wanted for a `hooks.json` that no tool reads is undecided.

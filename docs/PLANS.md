# Plans: several agents on one task

A NotesGraph plan has several agents work one task, each in a role: a
researcher, a story writer, a planner, builders, a verifier, a validator.
The server's conductor runs it, one agent run per step, and stops at each
gate for the person who started it. What a plan is and how to write one is
in the notes-graph repo, `docs/reference/plans.md`. This is wf's side.

## Commands

```bash
wf plan templates                       # the plans the server ships
wf plan start "Invoice reminders"       # run the software factory on a task
wf plan start "..." --note <docId>      # run a plan written in a note
wf plan start "..." --file plan.yml     # run a plan file
wf plan check plan.yml                  # is it a plan, or what is wrong
wf plan status                          # recent runs
wf plan status <run> --documents        # one run, its steps and documents
wf plan answer Approve                  # answer the newest waiting gate
wf plan answer 2 -m "Shorter."          # by number, with words for the step sent back
wf plan stop <run>
```

`<run>` is a run's id or the start of it. `--device` on `start` says where
steps run unless a role names its own (default `cloud`).

Run `wf plan start` from the repo the task is in. The repo's name goes with
the task (`#repo:<name>`), so a device runner works in that repo.

## Lanes

A plan's building roles may each change only their own part of the repo: a
lane, a list of path globs. A repo gives its own in `.wf/lanes.yml`, sent
with every run started from it, where they replace the plan's lanes of the
same name:

```yaml
backend:
  - packages/backend/**
frontend:
  - packages/frontend/**
```

`--no-lanes` leaves them out.

## What the device runner does for a plan step

A step's job carries `work`: its branch, the branches to merge first, and
the paths it may change (`workflow/deploy/plan_work.py`).

- Before the agent starts, the job's worktree is put on the step's branch
  (`plan/<run>/<step>`) and the earlier steps' branches are fetched and
  merged. Branches that don't merge fail the run, naming the branch.
- While it works, a PreToolUse hook refuses an Edit or Write outside the
  step's paths.
- When it ends, what it left uncommitted is committed, and the branch of a
  run that ended without an error is pushed to `origin`. A push that fails
  fails the run.

The server checks every path the run changed again, so a change made
through a shell command is still caught.

## A second opinion from Codex

A validator that is Claude reviews work Claude wrote. `wf second-opinion`
adds a reviewer from another vendor: it runs OpenAI's Codex CLI headless in
the repo (`codex exec --sandbox read-only`) on the change since the branch
left its base, and prints one finding per line or PASS.

```bash
wf second-opinion                               # this branch against the remote's default branch
wf second-opinion --spec story.md --spec spec.md --json
```

It exits 0 on PASS, 1 with findings and 2 when it could not run (no Codex,
not signed in, no answer). It needs `codex` installed and `codex login` done
on the device. API keys are kept out of Codex's environment, so the review
runs on that login. It isn't pre-approved for agent runs, so a run that
calls it asks first.

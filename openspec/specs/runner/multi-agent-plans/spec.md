# multi-agent-plans Specification

## Purpose
wf's side of a NotesGraph plan: several agents work one task, each in a role, one agent run per step, with a gate where the person who started it decides. NotesGraph's server runs the plan. wf gives two things: the `wf plan` commands, which start a plan run, show how it stands, answer its gates and stop it; and, on the device runner, the code side of a step: the step's own branch, the earlier steps' branches merged in, and the paths (its lane) the step may change.

## Requirements

### Requirement: wf plan talks to the plans API of the configured workspace

Every `wf plan` command SHALL call NotesGraph (the server in `deploy.notesgraph.url`) under `/api/plans/workspaces/<workspace>` for the workspace in `deploy.notesgraph.workspace`, with the saved NotesGraph token. When no workspace or token is configured, or the server refuses or cannot be reached, the command SHALL print `❌ <message>` on standard error and exit 2. `wf plan` with no command SHALL print its help.

#### Scenario: no workspace configured

- **WHEN** `wf plan status` runs with no NotesGraph workspace configured
- **THEN** it exits 2

### Requirement: wf plan templates lists the plans the server ships

`wf plan templates` SHALL read `GET …/templates` and print one line per template: its id and its description, or its name when it has no description. With none it SHALL print "No templates." `--json` SHALL print the list as JSON.

#### Scenario: the software factory

- **WHEN** the server ships a template with id `software-factory`
- **THEN** the output holds `software-factory`

### Requirement: wf plan check says whether a file is a plan

`wf plan check <file>` SHALL send the file's text to `POST …/check` as `{"plan": <text>}`. When the server answers that it is a plan, the command SHALL print `✓ <name>: <n> steps, <m> roles`. Otherwise it SHALL print `❌ <the server's error>` on standard error and exit 1.

#### Scenario: a plan with two steps and one role

- **WHEN** the server accepts the file as plan "P" with 2 steps and 1 role
- **THEN** the output starts `✓ P: 2 steps, 1 roles`

#### Scenario: a file with no name

- **WHEN** the server answers that the plan has no name
- **THEN** the command exits 1

### Requirement: wf plan start runs one plan: a template, a plan note or a plan file

`wf plan start <goal>` SHALL send `POST …/runs` with the goal and exactly one of `template` (`--template` or `-t`), `planDocId` (`--note` or `-n`, a plan note's id) or `plan` (`--file` or `-f`, the file's text). With none of the three it SHALL use the template `software-factory`. With more than one it SHALL send nothing and fail, exit 2, with "Say which plan: one of a template, a plan note or a plan file."

#### Scenario: no plan named

- **WHEN** `wf plan start "Invoice reminders"` runs
- **THEN** the request body has `"template": "software-factory"`

#### Scenario: a template and a note together

- **WHEN** a run is started with both a template and a note
- **THEN** it fails with "Say which plan"

### Requirement: wf plan start prints the run and how to follow it

`wf plan start` SHALL print the run that was started, in the form `wf plan status <run>` prints it, and then `wf plan status <first 8 characters of its id>   to see how it stands`. With `--json` it SHALL print the run as JSON and no such line.

#### Scenario: a run is started

- **WHEN** the server starts run `new00000-1`
- **THEN** the output holds `wf plan status new00000`

### Requirement: The run's device is cloud unless --device says otherwise

`wf plan start` SHALL send `deviceKey` with the value of `--device` (or `-d`), which is `cloud` when not given. It is where the plan's steps run unless a role names its own device.

#### Scenario: a device is named

- **WHEN** `wf plan start x --file plan.yml --device laptop --no-lanes` runs
- **THEN** the request body has `"deviceKey": "laptop"` and `"plan"` with the file's text

### Requirement: The task names the repo it was started from

When `wf plan start` runs inside a git repository, it SHALL add a blank line and `#repo:<name of the repo's top folder>` to the end of the goal it sends, so a device runner works in that repo. A goal that already holds `#repo:` SHALL be sent as it is.

#### Scenario: started from a repo

- **WHEN** a run is started with the goal "Invoice reminders" from the repo `notes-graph`
- **THEN** the goal sent is "Invoice reminders", a blank line, then `#repo:notes-graph`

#### Scenario: the goal already names a repo

- **WHEN** the goal is "Fix it #repo:workflow"
- **THEN** it is sent unchanged

### Requirement: A repo's lanes go with every run started from it

When the repository's top folder has `.wf/lanes.yml`, `wf plan start` SHALL send its lanes as `lanes` in the request, a mapping of lane name to a list of path globs. `--no-lanes` SHALL leave them out. A repo with no such file, or an empty one, SHALL send none.

#### Scenario: a repo with a backend lane

- **WHEN** `.wf/lanes.yml` is `backend: [server/**]` and a run is started
- **THEN** the request body has `"lanes": {"backend": ["server/**"]}`

#### Scenario: --no-lanes

- **WHEN** the same repo starts a run with `--no-lanes`
- **THEN** the request body has no `lanes`

### Requirement: The lanes file maps each lane to its path globs

`.wf/lanes.yml` SHALL be read as a mapping from a lane's name to a list of globs or to one glob as a string, either at the top level or under a top-level `lanes` key. A file that is not valid YAML, is not such a mapping, or has a lane with no globs or with globs that are not strings SHALL stop the command with an error that names the file, and exit 2.

#### Scenario: a list and a single string

- **WHEN** the file is `backend:` with the list `server/**`, and `frontend: web/**`
- **THEN** the lanes are `{"backend": ["server/**"], "frontend": ["web/**"]}`

#### Scenario: under a lanes key

- **WHEN** the file is `lanes:` holding `backend: [server/**]`
- **THEN** the lanes are `{"backend": ["server/**"]}`

#### Scenario: files that are not lanes

- **WHEN** the file is a YAML list, `backend: 3`, `backend: []` or broken YAML
- **THEN** reading it fails

### Requirement: wf plan status lists recent runs

`wf plan status` with no run SHALL read `GET …/runs?limit=<n>` (`--limit`, 20 when not given), or `GET …/runs/waiting` with `--waiting`, and print one line per run: the first 8 characters of its id, its status, `<steps done>/<steps>`, its name, and the first line of its goal cut to 50 characters. With none it SHALL print "No plan runs." `--json` SHALL print the runs as JSON.

#### Scenario: one waiting run

- **WHEN** the server has the run `aaaa1111-0000`, waiting, with one of three steps done, named "Software factory", whose goal starts "Invoice reminders"
- **THEN** the line is `aaaa1111  waiting  1/3  Software factory: Invoice reminders`

### Requirement: A run is named by its id or the start of it

Where a command takes a run, wf SHALL look for it among the 50 most recent runs by the start of its id. When several match it SHALL fail with "'<what was given>' is the start of <n> plan runs: give more of it." When none match it SHALL send what was given to the server as the id.

#### Scenario: a prefix

- **WHEN** the recent runs are `aaaa1111-0000`, `aaab2222-0000` and `cccc3333-0000`
- **THEN** `cccc` names `cccc3333-0000`, `aaa` fails as the start of 2 plan runs, and `zzzz-not-recent` is sent as given

### Requirement: wf plan status shows one run with its steps

`wf plan status <run>` SHALL print the run's name, the first 8 characters of its id and its status, then the first line of its goal cut to 70 characters, the run's error after `✗` when it has one, one line per step, and the steps not run after "Not run, nothing to do:". `--json` SHALL print the run as JSON. `--waiting` and `--limit` SHALL have no effect when a run is named.

#### Scenario: a waiting run with a skipped step

- **WHEN** the run `aaaa1111-0000` named "Software factory" is waiting, its goal starts "Invoice reminders", and `build-frontend` was skipped
- **THEN** the first line is `Software factory  aaaa1111  waiting`, the next holds `Invoice reminders`, and the output holds `Not run, nothing to do: build-frontend`

#### Scenario: as JSON

- **WHEN** `wf plan status aaaa --json` runs and `aaaa1111-0000` is a recent run
- **THEN** the output is JSON whose `id` is `aaaa1111-0000`

### Requirement: A step's line says how it stands

Each step's line SHALL hold a mark (`✓` done, `✗` failed, `…` running, `?` waiting, `·` for any other status), the step's id, its role (`you` for a gate), its status, and where they apply `attempt <n>` (above 1), `sent work back <rounds>/<max>`, its branch, and `run <first 8 characters of its job id>` while it is running. A step's error SHALL follow on a line of its own after `✗`, its first line cut to 100 characters.

#### Scenario: a run with a failed step and a branch

- **WHEN** a run has `spec` done on attempt 2, `build` done on branch `plan/aaaa1111/build`, `verify` failed after 2 of 2 rounds with the error "Still failing after 2 rounds" and a second line, and the gate `approve` waiting
- **THEN** the output holds `✓ spec`, `attempt 2`, `plan/aaaa1111/build`, `sent work back 2/2`, `✗ Still failing after 2 rounds` without the second line, and `? approve` with `you`

### Requirement: A waiting gate shows its question, its numbered options and what to read

For a gate that is waiting, `wf plan status <run>` SHALL print its question, its options numbered from 1, and, when the gate names documents to read, `Read first: <steps> (wf plan status <short id> --documents)`. A step's document SHALL be printed only with `--documents`.

#### Scenario: a gate that asks "Build it?"

- **WHEN** the gate `approve` waits with the question "Build it?", the options Approve and Stop, and shows `spec`
- **THEN** the output holds the question, `1. Approve`, `2. Stop` and `Read first: spec (wf plan status aaaa1111 --documents)`, and the text of `spec` only with `--documents`

### Requirement: wf plan answer finds the gate to answer

`wf plan answer <option>` SHALL answer the run given by `--run` (or `-r`), else the newest run waiting at a gate, failing with "No plan run is waiting at a gate." when there is none. In that run it SHALL answer the gate named by `--step` (or `-s`), else the only waiting gate. It SHALL fail when the run is not waiting at a gate (saying the run's status), and when more than one gate waits and none is named (listing them).

#### Scenario: no run is waiting

- **WHEN** the only run is done
- **THEN** the command fails with "No plan run is waiting"

#### Scenario: the run is running

- **WHEN** the run has no waiting gate and its status is `running`
- **THEN** it fails with "not waiting at a gate (it is running)"

#### Scenario: a gate that is not waiting is named

- **WHEN** `--step ship` is given and `ship` is not a waiting gate
- **THEN** it fails with "not waiting at the gate ship"

### Requirement: An option is picked by its text, the start of it, or its number

The option given SHALL be matched against the gate's options: a number from 1 picks by position; otherwise the whole label or the start of it, ignoring case, when exactly one option matches. Anything else SHALL fail with "'<what was given>' is not one of the options: <the options>." and exit 2.

#### Scenario: three ways to say it

- **WHEN** the options are Approve, Change the spec and Stop
- **THEN** `approve` picks Approve, `2` picks Change the spec, and `sto` picks Stop

#### Scenario: not an option

- **WHEN** the answer is `maybe`
- **THEN** it fails with "not one of the options: Approve, Change the spec, Stop"

### Requirement: The answer is sent with the person's words

`wf plan answer` SHALL send `POST …/runs/<run id>/steps/<gate id>/answer` with `{"option": <the option's label>}`, adding `"text"` when `--text` (or `-m`) is given (what to tell the step that is sent back), and SHALL print the run as it then stands, as JSON with `--json`.

#### Scenario: sending a step back

- **WHEN** `wf plan answer "Change the spec" -m "Shorter."` runs and the gate `approve` of run `aaaa1111-0000` waits
- **THEN** the request goes to `…/runs/aaaa1111-0000/steps/approve/answer` with `{"option": "Change the spec", "text": "Shorter."}`

### Requirement: wf plan stop stops a run

`wf plan stop <run>` SHALL send `POST …/runs/<run id>/stop` with an empty JSON object and print the run as it then stands, as JSON with `--json`.

#### Scenario: stopping by the start of an id

- **WHEN** `wf plan stop aaaa` runs and `aaaa1111-0000` is a recent run
- **THEN** the request is `POST /api/plans/workspaces/<workspace>/runs/aaaa1111-0000/stop`

### Requirement: A plan step's job says where its code goes

A plan step's job carries `work`: `branch` (or null), `merge` (branches to merge first), `writablePaths` (globs it may change; null for no limit) and `fresh`. A branch name MUST start with a letter, digit or underscore, hold only those and `.`, `/`, `-`, be at most 201 characters and have no `..`. Otherwise, or when the paths are not a list of strings, the run SHALL fail before the agent starts with "The job's plan work is not something this runner reads."

#### Scenario: work that is read

- **WHEN** a job's `work` is branch `plan/a/b`, merge `["plan/a/c"]`, writablePaths `["server/**"]` and fresh true
- **THEN** the runner follows all four

#### Scenario: names that are refused

- **WHEN** the branch is `--upload-pack=x`, or a merge branch is `a..b` or `a b`, or `writablePaths` is the string `server`
- **THEN** the work is refused

### Requirement: The step starts on its own branch

Before the agent starts, wf SHALL fetch the step's branch from `origin` and check it out in the job's working folder: from origin's copy when it exists and `fresh` is false, else new from the commit checked out. The branch SHALL be taken even when another worktree still holds it. The run's log SHALL say `On <branch>, going on from its earlier work.` or `On a new branch, <branch>.`

#### Scenario: a later attempt goes on from the branch

- **WHEN** an earlier attempt pushed `one.ts` on `plan/abc/backend` and a new attempt starts on that branch
- **THEN** its checkout has `one.ts`

#### Scenario: a fresh start

- **WHEN** the step starts with `fresh` true, writes `two.ts` and ends well
- **THEN** origin's `plan/abc/backend` holds `two.ts` and not `one.ts`

#### Scenario: another worktree holds the branch

- **WHEN** an earlier worktree of the same repository is still on `plan/abc/backend`
- **THEN** the new worktree is put on `plan/abc/backend` all the same

### Requirement: A step with no checkout or no way onto its branch fails in words

When the job's working folder is not in a git repository, the run SHALL fail before the agent starts with "This plan step works on code, but the runner has no checkout of the repo here." When git cannot check the branch out, it SHALL fail with "Couldn't start the branch <branch>:" and the end of git's output.

#### Scenario: no repository

- **WHEN** the step's folder is not in a git repository
- **THEN** it fails with "no checkout"

### Requirement: The earlier steps' work is merged in before the agent starts

After the branch is set, wf SHALL fetch each branch in `merge` from `origin` and merge it, in order, as the committer "NotesGraph plan", saying `Merged <branch>.` in the log. A branch that cannot be fetched SHALL fail the run with "Couldn't fetch <branch>, the work of a step before this one." A merge that fails SHALL be aborted and SHALL fail the run with "The work of the steps before this one doesn't merge: <branch> conflicts with the rest." In both cases the agent SHALL NOT be started.

#### Scenario: the next step gets the first step's file

- **WHEN** a step on `plan/abc/web` merges `plan/abc/backend`, which added `server.ts`
- **THEN** its checkout is on `plan/abc/web` and has `server.ts`

#### Scenario: two branches that conflict

- **WHEN** `plan/abc/a` and `plan/abc/b` both changed `README.md`
- **THEN** the run fails with "plan/abc/b conflicts", and the checkout is left clean

#### Scenario: a branch that is not there

- **WHEN** `merge` names `plan/abc/gone`, which origin does not have
- **THEN** the run's error holds "Couldn't fetch plan/abc/gone" and the agent wrote nothing

### Requirement: A step's git commands are given five minutes each

Each git command wf runs for a step's branch (fetch, checkout, merge, commit, push) SHALL be given 300 seconds. One that runs out of time SHALL be treated as that command failing in any other way.

#### Scenario: a fetch that hangs

- **WHEN** the fetch of a branch in `merge` is still running after 300 seconds
- **THEN** the run fails with "Couldn't fetch <branch>, the work of a step before this one." and the agent is not started

### Requirement: A reading step gets the code and no branch

When `branch` is null, wf SHALL leave the checkout where it is, merge the `merge` branches into it, and at the end SHALL NOT commit or push anything.

#### Scenario: a verifier

- **WHEN** a step with no branch and `writablePaths` `[]` merges `plan/abc/backend` and then leaves `stray.txt`
- **THEN** it has the backend's file, is still on `main`, and `stray.txt` is left uncommitted

### Requirement: A run with work gets a hook on its edits

For a job with `work` that runs Claude Code, wf SHALL write it to `work.json` in the job's folder and add a Claude Code `PreToolUse` hook on `Edit`, `Write`, `MultiEdit` and `NotebookEdit` that runs the Python module `workflow.deploy.plan_work` with `<job folder>/work.json` as its argument, with a 10 second timeout. A job with no `work` SHALL get neither.

#### Scenario: with and without work

- **WHEN** settings are built for a job with `work` and for one without
- **THEN** the first has a hook whose command names `workflow.deploy.plan_work` and a `work.json` equal to the job's work, and the second has only its `WebFetch` and `Bash` hooks

### Requirement: An edit outside the step's paths is refused as it is made

The hook SHALL deny (`permissionDecision: "deny"`) an edit of a file in the repository that matches none of `writablePaths`, with the reason "<path> is outside the paths this step may change (<globs>)" and that changing it another way gets the whole step rejected. With an empty list it SHALL deny every edit in the repository with "This step only reads the code: it may not change <path>." A relative path SHALL be read from the hook's working folder.

#### Scenario: inside and outside the lane

- **WHEN** `writablePaths` is `["server/**"]` and the agent edits `server/a.ts`, then `web/a.ts`, then the notebook `web/n.ipynb`
- **THEN** the first goes ahead, and the other two are denied, the second with "web/a.ts is outside"

#### Scenario: a relative path that leaves the lane

- **WHEN** `writablePaths` is `["server/**"]` and the agent, working in `server/`, edits `../a.ts`
- **THEN** it is denied, and the reason names `a.ts`

#### Scenario: a read-only step

- **WHEN** `writablePaths` is `[]` and the agent writes `a.ts`
- **THEN** it is denied with "only reads"

### Requirement: An edit the lane does not cover goes ahead

The hook SHALL print nothing, which lets the edit go ahead, when `writablePaths` is null, when the file is outside the repository (links followed), when the call names no file, and when the hook's working folder is not in a git repository. It does not see changes made any other way, such as through a shell command.

#### Scenario: no limit

- **WHEN** `writablePaths` is null
- **THEN** an edit of `web/a.ts` goes ahead

#### Scenario: a scratch file elsewhere

- **WHEN** the agent edits `/elsewhere/scratch.txt`, outside the repository
- **THEN** it goes ahead

### Requirement: A lane that cannot be read lets nothing by

When the hook cannot read or understand `work.json`, it SHALL deny the edit with "Couldn't read which paths this step may change (<why>)." The hook SHALL exit 0 in every case and say its decision in its JSON output.

#### Scenario: a broken work file

- **WHEN** `work.json` is not JSON and the agent edits `server/a.ts`
- **THEN** the edit is denied

### Requirement: Globs match whole paths from the repository's top

A path, relative to the repository's top folder with `/` between parts, SHALL match a glob as a whole: `**/` matches any number of folders, none included; `**` elsewhere matches anything; `*` and `?` match within one folder name; every other character matches itself.

#### Scenario: the matches the server makes

- **WHEN** paths are tested against `server/**`, `docs/*.md`, `tools/**/*.spec.ts` and `a.b`
- **THEN** `server/src/a.ts` matches and `serverX/a.ts` does not; `docs/a.md` matches and `docs/deep/a.md` does not; `tools/x.spec.ts` and `tools/a/b/x.spec.ts` both match; `aXb` does not match `a.b`

### Requirement: What the agent left uncommitted is committed on the step's branch

When the agent has ended and the run was not stopped, wf SHALL commit everything left uncommitted in a step that has a branch (new files too, ignored ones left out), as "NotesGraph plan", without running commit hooks, with the message `<branch>: work left uncommitted`, and the log SHALL say "Committed what the agent left uncommitted." It SHALL do so whether the run ended well or in an error.

#### Scenario: the agent wrote a file and did not commit

- **WHEN** a step on `plan/abc/backend` writes `server.ts` and ends
- **THEN** the checkout is clean and the run's changes hold one commit

### Requirement: The branch of a step that ended well is pushed

When the run ended without an error, wf SHALL push the step's branch to `origin` as `refs/heads/<branch>`, replacing an earlier attempt's, and the log SHALL say `Pushed <branch>.` A push that fails SHALL fail the run with "Couldn't push <branch>, so the next step can't get this work". A run that ended in an error SHALL NOT be pushed.

#### Scenario: a step that ended well

- **WHEN** a step on `plan/abc/backend` writes `server.ts` and ends well
- **THEN** origin's `plan/abc/backend` holds `server.ts`

#### Scenario: a step that failed

- **WHEN** the agent writes `half.ts` and exits with code 3
- **THEN** the run has an error and origin has no `plan/abc/backend`

### Requirement: A step's recorded changes are its own

wf SHALL put the step on its branch and merge the earlier steps' work before it takes the starting point the run's changes are counted from, so the record of what the run changed holds this step's work and not the work merged in.

#### Scenario: the second step

- **WHEN** a step merges `plan/abc/backend`, which added `server.ts`, and writes `web.ts`
- **THEN** its changes list `web.ts` only

# cloud-deploy Specification

## Purpose
A cloud deploy ships a project's merged code to the service it runs as. It is set per project: a checkout to deploy from, the branch that is deployed, the project's own deploy command, and a URL that must answer afterwards. wf brings the checkout to the branch as the remote has it, so what goes live is what was merged, then runs the command and checks the URL. `wf deploy cloud` does this for a person and moves the project's tasks along their shipping stages; the `cloud_deploy` action does it for an automation.

## Requirements

### Requirement: A project's cloud deploy needs a checkout and a command

A project SHALL have a cloud deploy only when `projects.<name>.cloud_deploy` in `~/.wf/config.yaml` has both `repo` (the checkout to deploy from) and `command` (run in that checkout). `branch` SHALL default to `main`, and `verify_url` is optional.

#### Scenario: a section with no command

- **WHEN** a project's `cloud_deploy` has only `repo`, or the project has no `cloud_deploy`
- **THEN** the project has no cloud deploy

#### Scenario: defaults

- **WHEN** `cloud_deploy` has `repo`, `command: deploy` and a `verify_url`
- **THEN** the branch is `main` and the URL is the one given

### Requirement: wf deploy cloud-config shows or sets the current project's deploy

`wf deploy cloud-config` SHALL print the current project's `repo`, `branch`, `command` and `verify_url`, or that it has no cloud deploy and how to set one. With any of `--command` (`-c`), `--repo`, `--branch` (`-b`) and `--verify-url` it SHALL first save those; a `repo` not yet set SHALL become the project's default repository and a `branch` not yet set `main`. With no current project it SHALL exit 1 with "No current project. Use 'wf project change <name>'."

#### Scenario: a first command

- **WHEN** `wf deploy cloud-config --command scripts/deploy.sh` is run for a project that has a default repository and no cloud deploy
- **THEN** the project's `cloud_deploy` has that command, the default repository as `repo` and `main` as `branch`

### Requirement: wf deploy cloud says what would ship, and --plan stops there

`wf deploy cloud` SHALL act on the current project and exit 1 with "This project has no cloud deploy" when it has none. Before anything else it SHALL move the project's tasks whose branch has merged to Merged (see `shipping/shipping-stages`), then print the checkout, `origin/<branch>` and the command, and "ships: <keys>" for the tasks at Merged, or that none is waiting on a deploy. With `--plan` it SHALL print "--plan: nothing was deployed" and stop, exit 0.

#### Scenario: a plan

- **WHEN** `wf deploy cloud --plan` is run for a project with one task at Merged
- **THEN** it prints the checkout, the branch, the command and the task's key, and does not touch the checkout or run the command

### Requirement: The checkout is brought to the branch as the remote has it

Before a deploy, wf SHALL fetch `<branch>` from `origin` in the checkout. On that branch it SHALL fast-forward to `origin/<branch>`; with no branch checked out (detached) it SHALL check out `origin/<branch>` detached. The deploy SHALL go on only when the checkout's commit is then `origin/<branch>`'s.

#### Scenario: the remote moved on

- **WHEN** `origin`'s `main` has a commit "merged later" that the checkout, on `main`, lacks
- **THEN** the checkout is brought to that commit and no problem is reported

### Requirement: A checkout that cannot be brought there is not deployed, and nothing is discarded

wf SHALL NOT reset or stash a checkout, or take it off the branch it is on. It SHALL report a problem and deploy nothing when the fetch fails ("git fetch origin <branch> failed: ..."), when tracked files have uncommitted changes ("<checkout> has uncommitted changes; commit or move them before deploying"), when the checkout is on another branch ("<checkout> is on '<other>', not '<branch>'"), or when it cannot be moved or ends on another commit. `wf deploy cloud` SHALL then exit 1.

#### Scenario: another branch

- **WHEN** the checkout is on the branch `feature` and the deploy branch is `main`
- **THEN** the problem holds "is on 'feature'"

#### Scenario: a staged change

- **WHEN** the checkout is on `main` with a new file added to the index
- **THEN** the problem holds "uncommitted changes"

#### Scenario: an untracked file

- **WHEN** the checkout is on `main` and its only change is a file git does not track
- **THEN** no problem is reported for it

### Requirement: wf deploy cloud asks before it runs the command

After the checkout is at the branch, `wf deploy cloud` SHALL ask "Deploy <short commit> to the cloud?", with yes as the default answer, unless `--yes` (`-y`) is given. On no it SHALL print "skipped" and exit 0 without running the command.

#### Scenario: an answer of no

- **WHEN** the person answers no
- **THEN** the deploy command does not run and no task moves to Deployed

### Requirement: The deploy command runs in the checkout and its exit code decides

The deploy SHALL run `command` through the shell in the checkout, with its output shown as it comes. When it exits with a code other than 0, `wf deploy cloud` SHALL print "Deploy exited <code>; no task statuses changed" and exit with that code. When it exits 0, it SHALL print "Deployed <short commit>" and move the tasks that were at Merged to Deployed.

#### Scenario: a failing deploy script

- **WHEN** the deploy command exits 3
- **THEN** `wf deploy cloud` exits 3 and the tasks at Merged stay there

### Requirement: The verify URL must answer without an error status

After a deploy that exited 0, wf SHALL request `verify_url` with a 30 second limit. A status below 400 passes; an HTTP error status, a network error or an answer that is not HTTP fails. `wf deploy cloud` SHALL then print "<url> answered <result>", and on a pass move the deployed tasks to Done; on a failure it SHALL say the tasks stay Deployed and exit 1. With no `verify_url` it SHALL say the tasks stay Deployed until checked, and exit 0.

#### Scenario: something that is not HTTP

- **WHEN** the URL's server answers with bytes that are not an HTTP response
- **THEN** the check fails

### Requirement: The cloud_deploy action picks the project to deploy

The `cloud_deploy` action SHALL deploy the project named by its `project` setting; else the current project when it has a cloud deploy; else the only project that has one. Otherwise its result SHALL be `success` false with `error` "project '<name>' has no cloud deploy", "no project has a cloud deploy; set one with 'wf deploy cloud-config'", or "several projects have a cloud deploy; name one with 'project': <names>".

#### Scenario: a named project

- **WHEN** projects `a` and `b` both have a cloud deploy, `b` is current, and the action names `a`
- **THEN** `a` is deployed

#### Scenario: the current one, then the only one

- **WHEN** no project is named
- **THEN** with `a` and `b` configured and `b` current, `b` is deployed; with only `a` configured and another project current, `a` is deployed

#### Scenario: several, and none

- **WHEN** no project is named, the current project has no cloud deploy, and two others, or no other, have one
- **THEN** the action fails with "several projects ... a, b", or with "no project has a cloud deploy"

### Requirement: The cloud_deploy action deploys without asking and reports the commit

The action SHALL bring the checkout to its branch, print "Deploying <short commit> <subject> from <checkout>", run the command and check the URL, without asking and without moving tasks. Its result SHALL hold `success` (whether the command exited 0), `project`, `commit` (the full hash), `subject` and `return_code`; after a failed command also `error` as "`<command>` exited <code>"; after a command that exited 0 with a verify URL also `verified` and `verify` ("<url> answered <result>").

#### Scenario: a deploy that verifies

- **WHEN** project `a`'s checkout is at commit `abc123` "Ship it", its command exits 0 and its URL answers 200
- **THEN** the result is `success` true, `project` "a", `commit` "abc123", `subject` "Ship it", `return_code` 0, `verified` true and `verify` "<url> answered HTTP 200"

### Requirement: The cloud_deploy action does not deploy from a checkout it could not sync

When the checkout cannot be brought to its branch, the action SHALL NOT run the deploy command. Its result SHALL be `success` false, the problem as `error`, and `project`.

#### Scenario: a dirty checkout

- **WHEN** the checkout cannot be brought to its branch because "it is dirty"
- **THEN** the result is `success` false with `error` "it is dirty" and `project` "a", and nothing is deployed

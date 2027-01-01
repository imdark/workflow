# shipping-stages Specification

## Purpose
A task is Done only when its work is live. Between In Progress and Done it climbs four shipping stages: Committed (a pull request is up), Merged (the branch landed on the base branch), Deployed (a cloud deploy shipped it) and Done (the deploy was checked). `wf done` pushes the branch, opens the pull request and moves the task to Committed, never further. `wf deploy cloud` moves tasks through the other three. A stage only moves forward: running a step again never takes a task back.

## Requirements

### Requirement: The stages are Committed, Merged, Deployed and Done, and a task only moves forward

The shipping stages SHALL be `Committed`, `Merged`, `Deployed` and `Done`, in that order. Moving a task to a stage SHALL change nothing when its status, compared without letter case, is already that stage or a later one. A status that is not a stage, such as `In Progress`, SHALL count as before all of them. Asking for a stage that is not one of the four SHALL be an error.

#### Scenario: a step run again

- **WHEN** a task is `Deployed` and is moved to `Committed`, and then to `Done`
- **THEN** the first changes nothing and the second sets it to `Done`

#### Scenario: not a stage

- **WHEN** a task is moved to `Shipped`
- **THEN** it is an error

### Requirement: The task's status is looked up when the caller does not have it

When the task handed over carries no status, wf SHALL take the status of the task with the same key from the tasks the backend lists, before deciding whether a move would be a step back.

#### Scenario: an issue with only a key

- **WHEN** an issue with the key `P-1` and no status is moved to `Committed`, and the backend lists `P-1` as `Merged`
- **THEN** nothing is changed

### Requirement: A stage is stored the way the task backend can hold it

A backend that sets a status by name SHALL be asked for the stage's own name: the Markdown backend stores it as the task's status, and Linear moves the issue to the team's workflow state whose name is, or contains, the stage's name, and moves nothing when the team has none. A backend that cannot, which is Jira, SHALL move the task to its review state for `Committed`, `Merged` and `Deployed`, and to its done state for `Done`.

#### Scenario: a backend that stores any status

- **WHEN** a task of a backend that stores status names moves to `Done`
- **THEN** the backend is asked to set the status `Done`

#### Scenario: a tracker with only review and done

- **WHEN** a task of a backend with only review and done states moves to `Merged` and then to `Done`
- **THEN** it is moved to review, and then to done

### Requirement: wf done finishes the current task, or the one --task names

`wf done` SHALL act on the task recorded as current in `~/.wf/state.yaml`, or on the task `--task <KEY>` names, for agents that run with no current task. With no current task it SHALL print "No current task set. Use 'wf start' to begin a task.", and with a `--task` the backend does not have, "Task <KEY> not found.". In both cases it SHALL do nothing else.

#### Scenario: an agent names its task

- **WHEN** `wf done --task PERSONAL-201` runs in a shell with no current task
- **THEN** the task `PERSONAL-201` is the one finished

### Requirement: wf done works in the repository it is run from

wf done SHALL work in `--repo-path` when given, else in the git checkout that holds the current folder, else in every configured repository. The branch it pushes and opens the pull request for SHALL be the one checked out at that path, so that a task's worktree gives its own branch whatever folder wf done was run from. With git off or no repository configured it SHALL open no pull request.

#### Scenario: a worktree named from the main checkout

- **WHEN** the path is a worktree on `task-1-fix` and the command runs from the main checkout, which is on `main`
- **THEN** the branch taken is `task-1-fix`

#### Scenario: no branch to take

- **WHEN** the path's HEAD is detached, or the path is not a git repository
- **THEN** no branch is found there

### Requirement: The pull request goes into the branch's base

wf done SHALL open the pull request against `--base` when given, else the base recorded on the branch by `wf start`, else the repository's `base_branch`, which for a worktree is its main checkout's. With none of them it SHALL print "No base_branch is set for <checkout>. Set the branch its PRs go into: wf config repo-add <checkout> --base-branch <branch>" and exit 1.

#### Scenario: a base recorded at the start

- **WHEN** the branch was started with `--base origin/team/trunk` in a repository whose `base_branch` is `stage`
- **THEN** the base is `team/trunk` without `--base` being given again

#### Scenario: no base anywhere

- **WHEN** the repository has branches `main` and `stage`, no `base_branch` setting and no `--base`
- **THEN** it is an error that names the main checkout, and `main` is not assumed

### Requirement: The base is compared as origin has it, and a base that exists nowhere is an error

wf done SHALL compare the branch with `origin/<base>` when the remote has that branch, else with the local `<base>`. When the branch is on origin and the base exists neither as `origin/<base>` nor locally, it SHALL print "Base branch '<base>' exists neither as origin/<base> nor locally in <repo>; fetch it, or name the branch the PR goes into with --base" and exit 1, not report "no differences".

#### Scenario: a base that exists only on origin

- **WHEN** the base `team/trunk` has no local branch and `origin/team/trunk` exists
- **THEN** it counts as existing, and the branch's commits are compared with `origin/team/trunk`

#### Scenario: a base that exists nowhere

- **WHEN** the branch is pushed and the base is `nope`
- **THEN** it is an error that names `origin/nope` and `--base`

### Requirement: wf done pushes what origin lacks, then opens the pull request

When the branch as pushed has commits the base lacks, wf done SHALL push any newer commits with `git push --set-upstream origin <branch>` and open the pull request. When it does not, but commits are unpushed, it SHALL push and open it too, asking "Push commits and create PR for <repo>?" first only on a terminal. Otherwise it SHALL print "No differences with base branch '<base>' in <repo>. Skipping PR creation.". It SHALL NOT commit anything itself.

#### Scenario: nothing past the base

- **WHEN** `wf done` runs on a branch with no commits past its base, pushed or not
- **THEN** nothing is pushed, no pull request is opened, and wf prints "No differences with base branch"

#### Scenario: an agent's branch that was never pushed

- **WHEN** `wf done --task <KEY>` runs without a terminal on a branch with two commits that origin does not have
- **THEN** wf prints "Branch '<branch>' has 2 unpushed commit(s).", pushes without asking, prints "Pushed branch '<branch>'" and opens the pull request

#### Scenario: the person declines the push

- **WHEN** the person answers no to "Push commits and create PR for <repo>?"
- **THEN** wf prints "Skipping PR creation." and nothing is pushed

#### Scenario: the push or the pull request fails

- **WHEN** git refuses the push of a branch that was never pushed
- **THEN** wf prints "Failed to push or create PR: <reason>" and the task is not moved

### Requirement: Unpushed commits are counted from origin's copy of the branch, else from the base

wf done SHALL count the branch's unpushed commits as those past `origin/<branch>`, fetched first, when the branch is on origin, and otherwise as those past `origin/<base>`. When neither can be read the count SHALL be 0, not an error.

#### Scenario: a branch never pushed

- **WHEN** the branch has one commit past `origin/trunk` and is not on origin
- **THEN** one unpushed commit is counted

#### Scenario: a pushed branch with newer commits

- **WHEN** the branch was pushed and two commits were made since
- **THEN** two unpushed commits are counted; right after the push there were none

#### Scenario: no base to count from

- **WHEN** the branch is not on origin and no base is known
- **THEN** no unpushed commits are counted, and it is not an error

### Requirement: The pull request is opened with gh, titled with the task's key

wf done SHALL open the pull request with `gh pr create --title <title> --body <body> --base <base> --head <branch>`, run in the repository, adding `--reviewer` and the names of `--reviewers`, split at commas. The title SHALL be `<KEY> <title>` on one line. `--title` and `--body`, when given, SHALL be the title and body; otherwise they SHALL be the task's title and description.

#### Scenario: a person's task

- **WHEN** the task is `PERSONAL-201` "Blue button" with the description "Make the button blue."
- **THEN** the pull request is titled "PERSONAL-201 Blue button" with that description as its body

#### Scenario: a title given on the command line

- **WHEN** `--title` is "a", a line break and "  b"
- **THEN** the title is "PERSONAL-201 a b"

### Requirement: A task filed by an agent job is described by its commits

When the task's description begins with "THE TASK - ", which is the prompt an agent job was given, and `--title` or `--body` is missing, wf done SHALL take the missing one from the branch's commits past `origin/<base>`, merges left out: the subject of a lone commit as the title, else the task's title; and as the body the lone commit's message body, or for several commits a list of `- <subject>` each followed by its body. Lines starting `Co-Authored-By:` SHALL be left out.

#### Scenario: one commit

- **WHEN** the branch has the lone commit "feat(x): hand a capture to agents" with the body "Picks agents from a list." and a `Co-Authored-By:` line
- **THEN** the title is "PERSONAL-201 feat(x): hand a capture to agents" and the body is "Picks agents from a list.", with nothing of the prompt in it

#### Scenario: several commits

- **WHEN** the branch has "feat: first" with the body "Why first." and "fix: second", and the task's title is "Short item"
- **THEN** the title is "PERSONAL-201 Short item" and the body is "- feat: first", "Why first." and "- fix: second", a blank line between each

#### Scenario: the agent's own summary

- **WHEN** `--title "Add the thing"` and `--body "It adds the thing."` are given
- **THEN** they are used as they are, with the key in front of the title

### Requirement: A branch that already has the task's pull request only gets its new commits pushed

When the branch checked out in the repository has an open pull request whose title holds the task's key, in any letter case, wf done SHALL open no second one. It SHALL push the branch's unpushed commits and print "Pushed <n> commit(s) of '<branch>' to its PR <url>", or print "'<branch>' already has its PR, nothing to push: <url>". Only that branch's pull requests SHALL count: a pull request of another branch that names the task SHALL NOT.

#### Scenario: another branch's pull request names the task

- **WHEN** the checkout is on `pan-1228-new`, and the open pull requests that name `PAN-1228` or its branch all have `pan-1228-old` as their head
- **THEN** no existing pull request is found for this branch

#### Scenario: this branch's pull request

- **WHEN** an open pull request whose title starts with "PAN-1228" has `pan-1228-new` as its head
- **THEN** it is found as the branch's pull request

#### Scenario: this branch's pull request is for another task

- **WHEN** the only open pull request of `pan-1228-new` is titled "PAN-9 something else"
- **THEN** no existing pull request is found for `PAN-1228`

#### Scenario: the branch has its pull request and the repository has no base set

- **WHEN** `wf done` runs on a branch that has the task's open pull request, in a repository with no `base_branch` and no base recorded
- **THEN** wf done does not stop on the missing base: it pushes what origin's copy of the branch lacks, or says there is nothing to push

### Requirement: gh saying a pull request exists is not a failure when it is the task's

Just before creating, wf done SHALL list the branch's pull requests with `gh pr list --head <branch>`; when one's title starts with the task's key it SHALL print "Pull request for <KEY> already exists. Skipping creation." and count the pull request as up. When `gh pr create` itself answers that one already exists, wf done SHALL count it as up only if its title holds the key; otherwise it SHALL print "A PR already exists on this branch but it's for a different issue." and count nothing.

#### Scenario: created a moment ago

- **WHEN** `gh pr list --head <branch>` returns a pull request titled "<KEY> ..." as wf done is about to create one
- **THEN** none is created, and the task still moves to Committed

### Requirement: wf done moves the task to Committed and never to Done

When a pull request was opened, or the task's already exists and any push to it went through, wf done SHALL move the task to `Committed`, never to `Done`, and, unless it was already at that stage or a later one, print "Task <KEY> → Committed (PR open). It becomes Done once merged and deployed with 'wf deploy cloud'.". Otherwise it SHALL print "Nothing was committed for <KEY>, so it stays where it is. A task is Done only once committed, merged and deployed." and leave the status alone.

#### Scenario: a task that is already Merged

- **WHEN** `wf done` runs again for a task whose status is `Merged` and whose branch has its pull request
- **THEN** the status stays `Merged` and no "→ Committed" line is printed

#### Scenario: no differences with the base

- **WHEN** `wf done` runs on a branch with no commits past its base
- **THEN** no pull request is opened, the task keeps its status, and wf prints "Nothing was committed for <KEY>, so it stays where it is."

#### Scenario: a push to the existing pull request fails

- **WHEN** the branch has its pull request and the push of its new commits fails
- **THEN** wf prints "Failed to push '<branch>' to its PR" and the task is not moved

### Requirement: wf done leaves the worktree and the branch in place

wf done SHALL NOT remove the task's worktree or branch. Whenever a pull request is up for the task it SHALL print "Its worktree goes once the session ends (agent jobs) or with 'wf prune'; the branch stays.".

#### Scenario: run from inside the task's worktree

- **WHEN** `wf done` opens the pull request from inside the task's worktree
- **THEN** the worktree is still there afterwards

### Requirement: wf deploy cloud first moves landed tasks to Merged

Before it deploys, and with `--plan` too, `wf deploy cloud` SHALL move to `Merged` every task whose status is `Committed` or `In Review` and whose branch has landed on the deploy branch, and print "<KEY> merged → Merged" for each. The branch looked for SHALL be the one `wf start` names from the task's key and title. Tasks in any other status SHALL NOT be moved.

#### Scenario: four tasks, three landed

- **WHEN** `P-1` is `Committed`, `P-2` is `In Review`, `P-3` is `Committed` and `P-4` is `In Progress`, and the branches of `P-1`, `P-2` and `P-4` have landed
- **THEN** `P-1` and `P-2` become `Merged`, `P-3` stays `Committed` and `P-4` stays `In Progress`

### Requirement: A branch has landed when its pull request is merged, else when the base holds its tip

wf SHALL ask `gh pr view <branch> --json state --jq .state` in the deploy checkout, with a 30 second limit. When it answers, the branch has landed only if the state is `MERGED`, which also covers squash and rebase merges. When it does not answer, the branch has landed when it exists locally and its tip is an ancestor of `origin/<base>`.

#### Scenario: no pull request to ask about

- **WHEN** `p-1-thing` has a commit that `origin/main` lacks, and later `origin/main` is at that commit
- **THEN** it has not landed at first and has landed afterwards, and a branch that does not exist has not landed

#### Scenario: a squash merge

- **WHEN** the pull request's state is `MERGED` and the branch `squashed-away` is not in the base's history
- **THEN** it has landed

### Requirement: Only backends that hold stage names take part in a deploy's moves

wf deploy cloud SHALL move tasks only when the task backend sets a status by name, as the Markdown and Linear backends do; it SHALL take the tasks that backend lists by default, which for Linear are issues assigned to the person. With a backend that cannot, which is Jira, it SHALL move no task and SHALL print "no Merged tasks waiting on a deploy".

#### Scenario: a Jira project

- **WHEN** `wf deploy cloud` runs for a project whose tasks are in Jira
- **THEN** the deploy runs and no task's status is changed by it

#### Scenario: a Linear issue in review whose branch landed

- **WHEN** `wf deploy cloud` runs for a Linear project, an issue assigned to the person is `In Review`, and its branch has landed
- **THEN** Linear is asked for a workflow state named like `Merged`, and wf prints "<KEY> merged → Merged" whether or not the team has one

### Requirement: A deploy that succeeds moves the Merged tasks to Deployed

wf deploy cloud SHALL list the tasks whose status is `Merged` as "ships: <keys>". When the deploy command exits 0 it SHALL move each of them to `Deployed` and print "<KEY> → Deployed". When the command exits with another code it SHALL print "Deploy exited <code>; no task statuses changed", move none of them, and exit with that code. With `--plan` it SHALL print "--plan: nothing was deployed" and stop before deploying.

#### Scenario: only the Merged ones

- **WHEN** `P-1` is `Merged` and `P-2` is `Committed` and the Merged tasks move to `Deployed`
- **THEN** `P-1` becomes `Deployed` and `P-2` stays `Committed`

### Requirement: A deploy that is verified moves its tasks to Done

When the project's verify URL answers without an error after the deploy, wf deploy cloud SHALL move the tasks that this deploy shipped and that are now `Deployed` to `Done`, printing "<KEY> → Done". When the URL fails it SHALL print "<url> answered <detail>; tasks stay Deployed" and exit 1. With no verify URL it SHALL print "no verify URL; tasks stay Deployed until checked" and leave them `Deployed`.

#### Scenario: no verify URL

- **WHEN** a deploy succeeds for a project with no verify URL
- **THEN** the tasks it shipped are `Deployed`, not `Done`

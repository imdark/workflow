# task-start Specification

## Purpose
Starting work on a task, coming back to one, and setting changes aside. `wf start` moves a task to In Progress, picks the repository, names a branch after the task and creates it from the repository's base branch, in the checkout or, when the checkout is busy or an agent is asking, in a worktree beside it. `wf switch` goes back to a task's branch. `wf shelve` and `wf unshelve` stash and restore uncommitted changes. Agent jobs start their tasks through the same steps, so they land on the same branch names and worktrees.

## Requirements

### Requirement: wf start moves the task to In Progress and makes it current

`wf start <KEY>` SHALL fetch the task of that key from the project's task backend, creating it when the backend has none, move it to In Progress, and record it as `current` in `~/.wf/state.yaml`, keeping the task that was current as `previous`. Without a key it SHALL let the person pick a task. When no task results it SHALL print "No issue selected. Exiting." and exit 1.

#### Scenario: a task is started by its key

- **WHEN** `wf start PERSONAL-3` runs for an open task
- **THEN** the backend is asked to move `PERSONAL-3` to In Progress

#### Scenario: the backend cannot give the task

- **WHEN** the backend raises an error for the key
- **THEN** wf prints "Error processing task '<KEY>': <reason>" and exits 1

#### Scenario: the backend's configuration lacks a key

- **WHEN** the backend fails on a missing configuration key while fetching the task
- **THEN** wf prints "Configuration error: <the key>" and "Please check your task backend configuration with 'wf config show'", and exits 1

### Requirement: A BLOCKED task is not started again without --force

wf start SHALL refuse a task whose status is `Blocked`, in any letter case, or whose title begins with the word `BLOCKED` after any bullet or checkbox. It SHALL print "Not starting <KEY>: <KEY> is BLOCKED; read its note, then move it out of BLOCKED to start it again (or pass --force)", exit 1 and leave the task where it is. With `--force` it SHALL start the task.

#### Scenario: a blocked task

- **WHEN** `wf start PERSONAL-9` runs and the task's status is `Blocked`
- **THEN** it exits 1, the output holds "Not starting PERSONAL-9" and "--force", and the task is not moved to In Progress

#### Scenario: the person insists

- **WHEN** `wf start PERSONAL-9 --force` runs on the same task
- **THEN** the task is moved to In Progress

#### Scenario: the keyword must lead the text

- **WHEN** the text is "- [ ] BLOCKED Allow gh pr list", and then "Unblock BLOCKEDness checks"
- **THEN** the first counts as blocked and the second does not

### Requirement: A task that names its repository is started there or refused

With git on and no `--repo-path`, wf start SHALL read the repository the task names in its title or description: `#repo:<name>`, a `Properties:` line with `repo:<name>`, or a `Needs repo: <name>` line; else the project of a `Project: <name> (projectId: <id>)` line. It SHALL work in the configured repository that matches and print "Using repository (the task's own): <path>". When a named repository matches none it SHALL exit 1 before the task is moved or made current.

#### Scenario: the repository is not configured here

- **WHEN** `wf start PERSONAL-2` runs, the task's description is "Capture hand-off #repo:notes-graph" and no configured repository is `notes-graph`
- **THEN** it exits 1, the output holds "Not starting PERSONAL-2" and "notes-graph repo", and the task is neither moved nor made current

#### Scenario: the repository is configured

- **WHEN** `wf start PERSONAL-3` runs, the description is "Capture #repo:notes-graph" and a configured repository matches
- **THEN** the output holds "Using repository (the task's own): <that repository>", its project's repositories are the ones consulted, and the task is moved to In Progress

#### Scenario: text that only looks like the field

- **WHEN** the text is "see issue#repo:x, a word that isn't a tag" or "which repo: this one?"
- **THEN** no repository is read from it

#### Scenario: a project line that matches nothing

- **WHEN** the text has "Project: misc (projectId: p-2)", no `#repo:` field, and no repository matches that project
- **THEN** the start is not refused and the repository is chosen the usual way

### Requirement: Without a named repository the choice follows a fixed order

wf start SHALL work in `--repo-path` when given; else in the configured repository that holds the current folder, printing "Using repository (cwd match): <path>"; else in the project's `default_repo` when it is among the configured repositories, printing "Using default repository: <path>"; else, when no `default_repo` is set, in the first configured repository that exists on disk, printing "Using repository: <path>".

#### Scenario: started from inside a configured repository

- **WHEN** two repositories are configured and `wf start` runs in a folder of the second
- **THEN** the output holds "Using repository (cwd match): <the second>"

#### Scenario: the first repository on disk, with others beside it

- **WHEN** no `default_repo` is set, the current folder is in no configured repository, and two configured repositories exist on disk
- **THEN** the output holds "Using repository: <the first>" and "Tip: Set a default repo with 'wf project set-default-repo <repo-path>'"

#### Scenario: no configured repository is on disk

- **WHEN** repositories are configured, none of them exists on disk, and no `default_repo` is set
- **THEN** wf prints "No valid repositories found on disk."

### Requirement: A start with no repository configured stops after moving the task

With git on, no `--repo-path` and no repository configured, wf start SHALL print "No repositories configured. Use 'wf config repo-add' to add one or disable git integration with 'wf config set git_enabled false'." and stop with exit 0. The task SHALL already be In Progress and current, and no branch SHALL be made.

#### Scenario: nothing is configured

- **WHEN** `wf start NG-7` runs with git on and no repository in the wf config
- **THEN** `NG-7` is In Progress and current, the output holds "No repositories configured.", and "Now working on task NG-7" is not printed

### Requirement: The base branch is --base, then the branch's recorded base, then the repository's setting

wf start SHALL take the base branch from `--base`, with a leading `origin/` dropped; else the base recorded on the branch checked out in the repository; else the repository's `base_branch` setting, which for a worktree is its main checkout's. It SHALL NOT guess one: with none of them it SHALL print "No base_branch is set for <checkout>. Set the branch its PRs go into: wf config repo-add <checkout> --base-branch <branch>" and exit 1.

#### Scenario: the repository's setting

- **WHEN** the repository's `base_branch` is `stage` and the start is asked for from its worktree
- **THEN** the base is `stage`

#### Scenario: a base given on the command line

- **WHEN** `--base origin/hotfix` is given and the repository's `base_branch` is `stage`
- **THEN** the base is `hotfix`

#### Scenario: nothing is set

- **WHEN** the repository has branches `main` and `stage` and no `base_branch` setting
- **THEN** the start fails with a message that names the main checkout, and `main` is not assumed

### Requirement: The base is fetched from origin before branching

When the repository has an `origin` remote, wf start SHALL fetch the base first: `git fetch origin <base>:<base>` when a local branch of that name exists, which moves the local branch too when it can fast-forward, and `git fetch origin <base>` otherwise or when the first fails. When the fetch fails it SHALL print "Could not fetch <base> from origin; branching from what is here." with git's reason, and go on.

#### Scenario: a local base one commit behind

- **WHEN** origin's `stage` has a commit that the clone's local `stage` and `origin/stage` lack, and `stage` is not checked out
- **THEN** after the fetch both `origin/stage` and the local `stage` are at origin's commit

#### Scenario: the base is checked out

- **WHEN** the clone has `stage` checked out and origin's `stage` is ahead
- **THEN** `origin/stage` moves to origin's commit and no problem is reported

#### Scenario: a base origin does not have

- **WHEN** the base is `nope` and origin has no such branch
- **THEN** a fetch problem is reported

### Requirement: The branch is named after the task's key and title

The task's branch SHALL be named `<key in lower case>-<title>` with spaces as dashes. Every run of characters other than letters, digits, `.`, `_`, `/` and `-` SHALL become one dash, and runs of dots one dot. In each part between slashes, leading dots SHALL be dropped, a `.lock` ending SHALL become `-lock`, repeated dashes SHALL merge, and dashes and dots SHALL be trimmed from both ends; empty parts SHALL be dropped. Agent jobs SHALL name their branches by the same rule.

#### Scenario: characters git refuses

- **WHEN** the task is `NG-7` titled "Fix: the ~board? [mobile]"
- **THEN** the branch is `ng-7-Fix-the-board-mobile`

#### Scenario: a URL and dots in the title

- **WHEN** the task is `PERSONAL-261` titled "Bump to v1..2 then .hidden/.git", and then "Rename refs.lock"
- **THEN** the branches are `personal-261-Bump-to-v1.2-then-.hidden/git` and `personal-261-Rename-refs-lock`, and `git check-ref-format --branch` accepts both

### Requirement: A start run by an agent gets a worktree

When wf start is run by an agent on a clean checkout, an agent meaning that standard input is not a terminal or the `CLAUDECODE` environment variable is set, it SHALL put the task's branch in a worktree and leave the checkout's branch alone, printing "Create a worktree? yes (run by an agent)", unless `--no-worktree` is given. A person on a clean checkout SHALL get the branch in the checkout itself unless `--worktree` is given.

#### Scenario: an agent on a clean checkout

- **WHEN** an agent starts a task on a clean checkout with no worktree flag, and then with `--no-worktree`
- **THEN** the first start uses a worktree and the second does not

#### Scenario: a person on a clean checkout

- **WHEN** a person starts a task on a clean checkout with no worktree flag, and then with `--worktree`
- **THEN** the first start branches in the checkout and the second uses a worktree

### Requirement: A checkout with uncommitted changes asks for a worktree

When the repository has staged, unstaged or untracked changes, wf start SHALL print "Uncommitted changes in <repo>:" with their counts, as in "1 staged, 2 unstaged". Unless a question about a live AI session was already asked, it SHALL then ask "<repo> has uncommitted changes. Create a worktree instead of switching its branch?". Run by an agent, the answer SHALL be yes unless `--no-worktree` is given. On a yes, the changes SHALL stay in the checkout, on the branch they were on.

#### Scenario: an agent on a dirty checkout

- **WHEN** an agent starts a task on a checkout with uncommitted changes and gives no worktree flag
- **THEN** the start uses a worktree

#### Scenario: the AI session question was answered first

- **WHEN** the checkout has uncommitted changes, an AI session is at work, and the person answers no to the AI session's worktree question
- **THEN** the question about uncommitted changes is not asked, and the start in place goes on without asking about or refusing those changes

### Requirement: A live AI session asks for a worktree

When an AI session is recorded as working on the same task, wf start SHALL print that session's task, branch, repository and start time and ask "Another AI is already working on <KEY>. Create a worktree to work on it simultaneously?". Otherwise, when any AI session is recorded as at work on this machine, in this repository or another, it SHALL ask "An AI agent is currently working. Create a worktree for your new branch?". A recorded session whose process has ended SHALL NOT count.

#### Scenario: another session is at work in the repository

- **WHEN** an AI session is running in the repository on another task and a person runs `wf start` for a new task
- **THEN** wf prints "AI session detected in this repository" with that session's task and branch, and asks whether to create a worktree for the new branch

### Requirement: The worktree question is answered by a flag, by yes, or by the person

`--worktree` or `--no-worktree` SHALL answer every worktree question without a prompt, and wf SHALL print the question with the answer, as in "<question> yes (--worktree)". Without the flag and without a terminal the answer SHALL be yes, printed as "<question> yes (no terminal to ask)". With a terminal the person SHALL be asked, with yes as the default.

#### Scenario: answered up front

- **WHEN** the question comes up and `--no-worktree` was given, with no terminal
- **THEN** the answer is no and nobody is asked

#### Scenario: no terminal and no flag

- **WHEN** the question comes up in an agent's shell with no worktree flag
- **THEN** the answer is yes and the start does not stop at a prompt

### Requirement: A task's worktree sits beside its repository

The worktree SHALL be the folder `<repository folder>-<branch>` beside the repository, where each character of the branch other than letters, digits, `-` and `_` becomes `_` and the result is cut to 50 characters. When a folder of that name exists, `-1`, `-2` and so on SHALL be added.

#### Scenario: a branch with a slash and a dot

- **WHEN** the repository's folder is `main` and the branch is `pan-1/a.b`
- **THEN** the worktree's folder is `main-pan-1_a_b`, beside `main`

### Requirement: The worktree's branch starts from origin's base, and an existing worktree is reused

The branch in a new worktree SHALL start from `origin/<base>` when the remote has that branch, else from the local `<base>`. A worktree that already holds the task's branch SHALL be reused as it is, and a branch that exists without a worktree SHALL be checked out into a new one, not created again.

#### Scenario: a task started twice

- **WHEN** an agent job's task is started, and then started again
- **THEN** the second start gets the same worktree and no second branch

#### Scenario: the checkout is left alone

- **WHEN** task `NG-1` is started in a worktree of the repository `notes`, which is on `main`
- **THEN** the worktree is beside `notes`, its folder starts with `notes-ng-1-`, its branch starts with `ng-1-`, and `notes` is still on `main`

### Requirement: A new worktree is trusted by Claude Code

When wf creates a worktree and `~/.claude.json` exists, it SHALL copy that file's content to `~/.claude.json.bak` and set `projects.<worktree path>` in it to `{"hasTrustDialogAccepted": true}`, so that Claude Code does not ask whether to trust the folder. A failure to read or write the file SHALL be ignored.

#### Scenario: a worktree is created

- **WHEN** wf start creates a worktree and `~/.claude.json` exists
- **THEN** that file's `projects` has an entry for the worktree's path with `hasTrustDialogAccepted` true

### Requirement: A new worktree runs the repository's setup script

After creating a worktree, wf SHALL run `scripts/worktree-setup.sh` with bash in the worktree when the repository has that file, for at most 600 seconds. When the script fails or runs out of time, wf SHALL print a warning, with the last 5 lines of the script's output when it exited non-zero, and the start SHALL go on. A worktree that is reused SHALL NOT run it again.

#### Scenario: the repository has a setup script

- **WHEN** the script writes `ran` to a file `setup-ran` in the folder it runs in, and a worktree is created
- **THEN** the worktree holds `setup-ran` with the text `ran`

#### Scenario: the script fails

- **WHEN** the script prints "boom" and exits 3
- **THEN** the worktree is still created and the start goes on

#### Scenario: no script

- **WHEN** the repository has no `scripts/worktree-setup.sh`
- **THEN** nothing is run and nothing is reported

### Requirement: A new worktree shares the main checkout's .venv

After creating a worktree, when the main checkout has `.venv/bin/python` and the worktree has no `.venv`, wf SHALL make the worktree's `.venv` a symbolic link to the main checkout's, and SHALL add the line `/.venv` to the repository's `.git/info/exclude` when it is not there, so that the link does not show as a change.

#### Scenario: the main checkout has a virtual environment

- **WHEN** a worktree is created for a repository whose main checkout has `.venv/bin/python`
- **THEN** the worktree's `.venv` is a link to the main checkout's, `git status --porcelain` in the worktree prints nothing, and `.git/info/exclude` holds `/.venv` once

#### Scenario: nothing to link

- **WHEN** the main checkout has no `.venv/bin/python`
- **THEN** the new worktree has no `.venv`

### Requirement: Without a worktree the branch is created in the checkout from a local base

When no worktree is used and the base is a local branch that origin does not have, wf start SHALL check out the base in the repository's checkout, create the task's branch from it with `git checkout -b <branch>`, and print "Created and switched to branch '<branch>'".

#### Scenario: the same name as a job would use

- **WHEN** task `NG-7` "Fix: the board" is started in place from the local branch `main`
- **THEN** the branch created is `ng-7-Fix-the-board`

### Requirement: A start in place does not find a base that origin has

When no worktree is used and origin has the base, wf start SHALL look for a branch named `origin/<base>`, which is neither a local branch nor `origin/origin/<base>`. Without a terminal it SHALL fail with "Failed to create branch: Base branch 'origin/<base>' exists neither locally nor as origin/origin/<base> in <repo>" and the fix. On a terminal it SHALL print "Branch 'origin/<base>' not found. Available branches:" and ask the person for a local branch to start from.

#### Scenario: an agent starts in place from a base on origin

- **WHEN** an agent runs `wf start NG-7 --no-worktree` on a clean checkout whose base `stage` is on origin
- **THEN** the output holds "Failed to create branch: Base branch 'origin/stage' exists neither locally nor as origin/origin/stage" and "Task is still set to in progress.", and no branch is made

#### Scenario: a person picks the local base

- **WHEN** a person starts a task in place, the base `stage` is on origin, the local branches are `main` and `stage`, and they type `stage` at "Type branch name or part of name to search (or 'cancel' to abort)"
- **THEN** wf prints "Using 'stage' as base branch", checks out the local `stage` and creates the task's branch from it

#### Scenario: the person cancels the pick

- **WHEN** the person types `cancel` at that prompt
- **THEN** wf prints "Branch creation cancelled. Task is still set to in progress."

### Requirement: A branch name that is taken is asked about

When the start in place finds that a branch of the task's name exists, wf start SHALL ask for another name, suggesting `<branch>-1`, then `-2` and so on. An empty answer SHALL take the suggestion, and the answer `cancel` SHALL stop the branch from being made.

#### Scenario: the task was started before

- **WHEN** a person starts `NG-7` "Fix: the board" in place and the branch `ng-7-Fix-the-board` exists
- **THEN** wf prints "Branch 'ng-7-Fix-the-board' already exists", suggests `ng-7-Fix-the-board-1` and waits for a name

### Requirement: A start in place does not carry uncommitted changes along unasked

When the branch is to be created in a checkout that has uncommitted changes, and no AI session was found at work, wf start SHALL, without a terminal, fail with "<repo> has uncommitted changes (<counts>) on '<branch>'; start with --worktree, or commit them first" and leave the checkout on its branch. With a terminal it SHALL ask "Do you want to continue anyway, shelve changes, or cancel?" with the answers `y`, `s` and `n`, and `n` as the default.

#### Scenario: a staged file and no terminal

- **WHEN** the checkout is on `main` with a staged file and the branch is to be created in place without a terminal
- **THEN** the start fails with a message that names `--worktree`, and the checkout is still on `main`

#### Scenario: the person shelves

- **WHEN** the person answers `s`
- **THEN** the changes are stashed as `wf shelve` stashes them, wf prints "Switching branches (changes shelved)", and the start goes on

#### Scenario: the person takes the default

- **WHEN** the person answers `n` or presses Enter
- **THEN** wf prints "Branch creation cancelled. Task is still set to in progress." and the checkout stays on its branch with its changes

### Requirement: The commit prefix is set to the task's key

wf start SHALL set the git setting `commit.template` to `[<KEY>] ` in the checkout or worktree that holds the task's branch. wf switch SHALL set it in `--repo-path`, else in the repository of the current folder.

#### Scenario: a task started in a worktree

- **WHEN** task `NG-1` is started in a worktree
- **THEN** `git config commit.template` in the worktree prints `[NG-1]`

### Requirement: The branch remembers its base

wf start SHALL record the base on the task's branch as the git setting `branch.<branch>.wf-base`, without `origin/`, and print "Base branch for <KEY>: <base>". With `--base` it SHALL always record. Without it, it SHALL record only when the branch has none, so a reused worktree keeps its own. The repository's `base_branch` setting SHALL NOT change.

#### Scenario: a base given at the start

- **WHEN** `origin/team/trunk` is recorded on a task's branch in a repository whose `base_branch` is `stage`
- **THEN** that branch's base reads `team/trunk`, a later `--base hotfix` still wins over it, and another branch of the repository still gets `stage`

### Requirement: A start whose branch cannot be made leaves the task In Progress

When the branch or worktree cannot be created, wf start SHALL print "Failed to create branch: <reason>" and "Task is still set to in progress."; when the person cancelled, it SHALL print "Branch creation cancelled. Task is still set to in progress." and how to create a branch by hand. It SHALL NOT move the task back, SHALL record no base, and SHALL exit 0.

#### Scenario: the base exists nowhere

- **WHEN** a worktree is asked for and the base exists neither as `origin/<base>` nor as a local branch
- **THEN** wf prints "Failed to create branch: Base branch '<base>' exists neither as origin/<base> nor locally" with the repository and the fix, and the task stays In Progress

### Requirement: wf start says where the work is

A start that completes SHALL print "Now working on task <KEY>". With git on and a terminal on standard input, wf SHALL tell the selected tab of the front window of the macOS Terminal app to `cd` into the worktree, or the repository when there is no worktree, and print "Changed to worktree: <path>" or "Changed to: <path>". Without a terminal it SHALL print "Working in worktree: <path>" or "Working in: <path>".

#### Scenario: an agent starts a task in a worktree

- **WHEN** wf start, run without a terminal, has created a worktree
- **THEN** its last line is "Working in worktree: <the worktree's path>"

### Requirement: With git off wf start only moves the task

When `git_enabled` is false in the wf config, wf start SHALL create no branch and set no commit prefix, and SHALL print "Git integration is disabled. Skipping branch creation and commit prefix setup.". It SHALL still move the task to In Progress and make it current.

#### Scenario: git integration is disabled

- **WHEN** `wf start PERSONAL-9 --force` runs with git off
- **THEN** the task is moved to In Progress and no repository is touched

### Requirement: wf switch makes another task the current one

`wf switch <KEY>` SHALL make that task current, keeping the former one as previous. `wf switch -` SHALL switch to the previous task, or print "No previous task found". With no argument it SHALL let the person pick a task on a terminal; without a terminal it SHALL print "Available tasks:", how to switch, and up to 10 assigned tasks as `<n>. <KEY> [<status>] <title>`, and switch nothing.

#### Scenario: back to the task before

- **WHEN** `wf switch -` runs after two tasks were started one after the other
- **THEN** the first of them is current again and the second is the previous one

### Requirement: wf switch checks out the task's branch

With git on, wf switch SHALL work in `--repo-path`, else the project's `default_repo` when it is a configured repository, else the first configured repository on disk. It SHALL check out the first local branch, in name order, that starts with `<key in lower case>-` and print "Switched to task branch '<branch>'", or print "No existing branch found for task <KEY>". It SHALL then tell the macOS Terminal app's front tab to `cd` into that repository. It SHALL NOT create a branch or a worktree.

#### Scenario: the task has a branch

- **WHEN** `wf switch NG-7` runs and the repository has the local branch `ng-7-Fix-the-board`
- **THEN** that branch is checked out and wf prints "Switched to task branch 'ng-7-Fix-the-board'"

#### Scenario: the task has no branch

- **WHEN** `wf switch NG-8` runs and no local branch starts with `ng-8-`
- **THEN** wf prints "No existing branch found for task NG-8" and the checkout's branch does not change

#### Scenario: git refuses the checkout

- **WHEN** `wf switch NG-7` runs and git cannot check out `ng-7-Fix-the-board`
- **THEN** wf prints "Failed to checkout task branch 'ng-7-Fix-the-board'" and NG-7 is still the current task

#### Scenario: the terminal follows

- **WHEN** `wf switch NG-7` has picked a repository
- **THEN** wf prints "Opening terminal in <repo>..." and the Terminal app's front tab runs `cd '<repo>' && echo 'Working on NG-7'`

### Requirement: With git off wf switch only changes the current task

When `git_enabled` is false in the wf config, wf switch SHALL make the task current, SHALL set no commit prefix, check out no branch and send nothing to the Terminal app, and SHALL print "Git integration is disabled. Skipping commit prefix setup.".

#### Scenario: git integration is disabled

- **WHEN** `wf switch NG-7` runs with git off
- **THEN** NG-7 is the current task, the output holds "Git integration is disabled. Skipping commit prefix setup.", and no repository is touched

### Requirement: wf shelve stashes the changes and records their branch

`wf shelve` SHALL run `git stash push -m wf-shelved-<branch>` in `--repo-path`, else in the repository of the current folder, and record under `shelved_changes` in `~/.wf/state.yaml` that this repository has changes shelved from that branch. A repository SHALL hold one such record; a later shelve replaces it. With nothing uncommitted it SHALL print "No changes to shelve.", and with git off "Git integration is disabled.".

#### Scenario: changes are shelved

- **WHEN** `wf shelve --repo-path <repo>` runs on branch `ng-7-Fix-the-board` with a modified tracked file
- **THEN** the file is back to its committed state, `git stash list` shows `wf-shelved-ng-7-Fix-the-board`, and wf prints "Changes shelved successfully."

#### Scenario: a clean checkout

- **WHEN** `wf shelve` runs in a checkout with no changes
- **THEN** wf prints "No changes to shelve." and stashes nothing

### Requirement: wf unshelve restores the shelved changes

`wf unshelve --repo-path <path>` SHALL, when changes are recorded as shelved for that path, print "Restoring changes shelved from branch '<branch>'...", run `git stash pop` there and remove the record. When the pop fails it SHALL keep the record and print "Failed to restore changes.". When nothing is recorded for the path it SHALL print "No shelved changes found.".

#### Scenario: restoring what was shelved

- **WHEN** `wf unshelve --repo-path <repo>` runs after `wf shelve --repo-path <repo>`
- **THEN** the changes are back in the checkout, the record is gone, and wf prints "Changes restored successfully."

### Requirement: Checking out the shelved branch restores its changes

When wf checks out a branch in a repository whose recorded shelved branch is that branch, as wf switch, `wf branch` and a start in place do, it SHALL print "Switching back to branch '<branch>' with shelved changes" and run `git stash pop` after the checkout.

#### Scenario: switching back to a task

- **WHEN** changes were shelved from `ng-7-Fix-the-board` in a repository, another branch was checked out, and wf then checks out `ng-7-Fix-the-board` there
- **THEN** the shelved changes are back in the checkout

### Requirement: wf branch checks out a branch by name or by search

`wf branch --checkout <branch>` SHALL check out that branch in `--repo-path`, or in the only configured repository; with several configured and no `--repo-path` it SHALL print "Multiple repositories configured. Please specify --repo-path". Without `--checkout` it SHALL list the local branches, marking the current one and the ones named `main`, `master`, `develop`, `dev` or `development`, and check out the one the person picks by typing a name or part of one.

#### Scenario: a branch named on the command line

- **WHEN** `wf branch --checkout stage` runs with one repository configured
- **THEN** `stage` is checked out there and wf prints "Switched to branch 'stage'"

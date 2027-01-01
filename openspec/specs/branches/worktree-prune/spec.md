# worktree-prune Specification

## Purpose
`wf start` and agent jobs put each task's branch in a worktree beside its repository, and each one holds its own installed dependencies and build output. `wf prune` removes the worktrees that hold nothing GitHub does not: the branch is pushed and a pull request is up. It keeps anything that could lose work, and it keeps every branch, so a task picked up again gets its worktree back. It is safe to run from a nightly job.

## Requirements

### Requirement: wf prune removes a worktree whose branch is pushed and has a pull request

`wf prune` SHALL remove a worktree when its branch is on `origin` with no local commits ahead of it, the branch's newest pull request is open or merged, and none of the reasons to keep it holds. It SHALL keep the branch itself. Files that git ignores SHALL NOT keep a worktree.

#### Scenario: a pushed task with an open pull request

- **WHEN** the worktree of `task-1` is pushed, its pull request is open, and it holds an ignored `node_modules/big.js`
- **THEN** the worktree is removed and the branch `task-1` is still in the repository

#### Scenario: a merged pull request

- **WHEN** the pushed worktree's pull request is `MERGED`
- **THEN** the worktree is removed

### Requirement: Every configured repository is pruned, each once

Without `--repo-path`, wf prune SHALL look at the worktrees of every repository in the wf config, the global ones and every project's, that is a folder on disk. With `--repo-path` it SHALL look only at the repository that path belongs to, all of its worktrees. A repository named through several of its checkouts SHALL be looked at once, from its main checkout, and a path that is not in a git repository SHALL be skipped.

#### Scenario: a repository and its own worktree are both configured

- **WHEN** the paths to prune are a repository and one of its worktrees
- **THEN** each of its two checkouts is reported once

#### Scenario: a path outside any repository

- **WHEN** `wf prune --repo-path <folder>` names a folder that is not in a git repository
- **THEN** nothing is looked at and wf prints "0 worktree(s) removed, 0 kept."

### Requirement: The main checkout and a worktree with no branch always stay

wf prune SHALL keep a repository's main checkout with the reason "main checkout", and a worktree whose HEAD is detached, which has no branch to come back to, with "detached HEAD".

#### Scenario: the main checkout

- **WHEN** a repository on `main` is pruned
- **THEN** its main checkout is reported as kept with "main checkout"

### Requirement: Only worktrees that wf start made are removed, unless --all is given

wf prune SHALL keep a worktree that is not where `wf start` puts its branch, with the reason "not made by wf start (--all includes it)". The expected place is a folder beside the repository named `<repository folder>-<branch>`, with each character of the branch other than letters, digits, `-` and `_` as `_`, cut to 50 characters, with or without a `-<number>` ending. With `--all` this check SHALL be dropped.

#### Scenario: a worktree made by hand

- **WHEN** the branch `feature/x` is in a worktree named `my-scratch` beside the repository, pushed and with an open pull request
- **THEN** it is kept with "not made by wf start (--all includes it)", and with `--all` it is removed

#### Scenario: a branch with a slash in the place wf start uses

- **WHEN** the branch `pan-1/a.b` is in the worktree `main-pan-1_a_b` beside the repository `main`, pushed and with an open pull request
- **THEN** it is removed

### Requirement: Uncommitted and untracked files keep a worktree

wf prune SHALL keep a worktree for which `git status --porcelain` prints anything, with the reason "uncommitted changes", and one where `git status` fails, with "git status failed".

#### Scenario: a new file

- **WHEN** a pushed worktree with an open pull request holds an untracked `new.txt`
- **THEN** it is kept with "uncommitted changes" and still exists

### Requirement: Work that origin lacks keeps a worktree

wf prune SHALL keep a worktree whose branch has no `origin/<branch>` in the repository, with the reason "branch not pushed", and one whose branch has commits that `origin/<branch>` lacks, with "unpushed commits". It SHALL compare with the remote branch as the repository last fetched it.

#### Scenario: a branch never pushed

- **WHEN** the worktree's branch was never pushed
- **THEN** it is kept with "branch not pushed"

#### Scenario: a commit made after the push

- **WHEN** the worktree's branch has one commit made after it was pushed
- **THEN** it is kept with "unpushed commits"

### Requirement: A branch without an open or merged pull request keeps its worktree

wf prune SHALL ask GitHub for the newest pull request of the branch with `gh pr list --head <branch> --state all --json state --limit 1`, run in the repository with a 30 second limit. It SHALL keep the worktree with the reason "no PR" when there is none or `gh` cannot answer, and with "PR closed" when that pull request is closed.

#### Scenario: no pull request

- **WHEN** the pushed branch has no pull request
- **THEN** the worktree is kept with "no PR"

#### Scenario: a closed pull request

- **WHEN** the branch's newest pull request is `CLOSED`
- **THEN** the worktree is kept with "PR closed"

### Requirement: A worktree in use stays

wf prune SHALL keep a worktree that is, or holds, the folder wf prune was run from, with the reason "current directory", and one in which an AI session is recorded as running, with "AI session running".

#### Scenario: run from inside the worktree

- **WHEN** wf prune runs from inside a worktree that could otherwise go
- **THEN** it is kept with "current directory"

#### Scenario: an AI session is at work

- **WHEN** an AI session is recorded for the worktree's path and its process is alive
- **THEN** the worktree is kept with "AI session running"

### Requirement: A worktree whose folder is gone is reported, not cleaned up

wf prune SHALL keep a worktree that git still lists but whose folder no longer exists, with the reason "missing on disk (run `git worktree prune`)". It SHALL NOT remove git's record of it.

#### Scenario: the folder was deleted by hand

- **WHEN** the folder of a worktree that `wf start` made was deleted without `git worktree remove`
- **THEN** it is reported as kept with "missing on disk (run `git worktree prune`)" and `git worktree list` still shows it

### Requirement: The reason given is the first that holds

For each worktree wf prune SHALL give one reason, the first of these that holds: "main checkout", "detached HEAD", "not made by wf start (--all includes it)", "missing on disk (run `git worktree prune`)", "current directory", "AI session running", "git status failed", "uncommitted changes", "branch not pushed", "unpushed commits", then "no PR" or "PR closed".

#### Scenario: a worktree made by hand with a new file

- **WHEN** a worktree was made by hand and also holds an untracked file
- **THEN** the reason given is "not made by wf start (--all includes it)"

### Requirement: Removal is never forced

wf prune SHALL remove a worktree with `git worktree remove <path>` and no `--force`, so that git refuses when something changed since the checks. When git refuses, the worktree SHALL be reported as kept with "git worktree remove failed:" and the first 200 characters of git's message.

#### Scenario: a file appears after the checks

- **WHEN** an untracked file is written in a worktree after it passed the checks and before the removal
- **THEN** git refuses, the worktree stays, and its reason starts with "git worktree remove failed:"

### Requirement: --dry-run removes nothing

With `--dry-run`, wf prune SHALL remove nothing and SHALL print "Would remove <path> (<branch>)" for each worktree it would remove, ending with "<n> worktree(s) to remove, <m> kept.".

#### Scenario: a dry run over a prunable worktree

- **WHEN** wf prune runs with `--dry-run` and the worktree of `task-8` could go
- **THEN** that worktree is reported as one to remove and still exists

### Requirement: wf prune prints what it removed, and with -v what it kept

wf prune SHALL print "Removed <path> (<branch>)" for each worktree removed and end with "<n> worktree(s) removed, <m> kept.". With `-v` or `--verbose` it SHALL also print "Kept <path> (<branch>): <reason>" for each one kept, with "no branch" where there is none.

#### Scenario: one removed, one kept

- **WHEN** `wf prune -v` runs on a repository with one prunable worktree and nothing else
- **THEN** it prints a "Removed" line for the worktree, a "Kept" line for the main checkout with "main checkout", and "1 worktree(s) removed, 1 kept."

# release-and-backup Specification

## Purpose
`wf release` releases the repository it is run in, the way that repository says it is released: by its own release command, or, for code that runs from git checkouts on several machines, by fast-forwarding each checkout. `wf backup` takes a verified, compressed dump of the repository's production data before a risky release. Both are set per repository, under the repository's entry in a wf project in `~/.wf/config.yaml`.

## Requirements

### Requirement: The release and the backup are those of the repository the command is run in

`wf release` and `wf backup` SHALL act on the repository that holds the folder given by `--repo-path` (default: the current folder); a worktree counts as the repository it belongs to. They SHALL read `release` and `backup` from that repository's entry under `projects.<project>.repositories` in `~/.wf/config.yaml`. A folder in no git repository, or a repository in no wf project, SHALL exit 2 with "is not in a git repository" or "is not a repository of any wf project (see 'wf project list')".

#### Scenario: a task's worktree

- **WHEN** the release is looked up from a worktree of the repository `app`, which project `personal` lists
- **THEN** the release found is `app`'s, in project `personal`

#### Scenario: a repository wf does not know

- **WHEN** the release is looked up in a git repository that no project lists
- **THEN** it fails with "not a repository of any wf project"

### Requirement: A repository with no release says how to set one

A `release` with a non-empty `machines` map SHALL be a release to machines; else one with a `command` SHALL be a release by command. With neither, `wf release` and `wf release status` SHALL exit 2 with "<repository> has no release yet. Set one:" and the two ways to set one (`wf release config --command ...` and `wf release add NAME --path ...`).

#### Scenario: nothing set

- **WHEN** `wf release` is run in a configured repository that has no `release`
- **THEN** it exits 2 and prints "has no release yet"

### Requirement: A command release lists, confirms, releases, then checks the URL

For a release by command, `wf release` SHALL first run `<command> <plan_args>` (`plan_args` defaults to `--plan`). With `--plan`, or when that listing fails, it SHALL stop with the listing's exit code. Else it SHALL ask "Release <repository>?" unless `--yes` (`-y`); any answer but yes prints "nothing released" and exits 1. Then it SHALL run `<command> <release_args>` (default `--yes --wait`). Both run through the shell with the terminal attached.

#### Scenario: a release with --yes

- **WHEN** `wf release --yes` is run for a repository whose release command is `scripts/release.sh`
- **THEN** `scripts/release.sh --plan` runs, then `scripts/release.sh --yes --wait`, and the command exits 0

#### Scenario: --plan, and an answer of no

- **WHEN** `wf release --plan` is run, and then `wf release` is answered "n"
- **THEN** the first only lists and exits 0; the second lists, prints "nothing released" and exits 1

#### Scenario: no arguments to add

- **WHEN** the command is `make ship` and `release_args` is an empty text
- **THEN** the release runs `make ship`

### Requirement: A command release that fails exits with the command's code

When the release command exits with a code other than 0, `wf release` SHALL print "release exited <code>", show the newest run of the `watch` workflow when one is set, and exit with that code. When it exits 0 and `verify_url` is set, wf SHALL request that URL and print "<url> answered <result>"; it SHALL exit 0 when the URL answers with a status below 400, else 1.

#### Scenario: the release script exits 7

- **WHEN** the release command exits 7 and the newest run of the watched workflow failed at the step "Roll"
- **THEN** `wf release` prints "release exited 7" and the run with "failed at: Roll", and exits 7

#### Scenario: the URL answers

- **WHEN** the release command exits 0 and `verify_url` answers without an error status
- **THEN** the output holds "<url> answered" with what it answered, and the command exits 0

### Requirement: A release checkout is brought to its branch before the command runs

When `checkout` is set, the release command SHALL run in that folder, not in the repository, after the folder is brought to `origin/<branch>` (`branch` defaults to `main`) by the rules of `shipping/cloud-deploy`. When it cannot be brought there, `wf release` SHALL print the problem, run nothing and exit 1.

#### Scenario: a checkout with local changes

- **WHEN** the release's `checkout` has uncommitted changes to tracked files
- **THEN** `wf release` prints that it has uncommitted changes and does not run the release command

### Requirement: --watch follows the run a release started

For a release by command, `wf release --watch` SHALL NOT release. It SHALL take the newest run of the `watch` workflow and, when that run is not completed, print "==> following run <id> ..." (not with `--json`) and follow it to its end with `gh run watch <id> --exit-status --interval 30`. It SHALL then print the run, or with `--json` its JSON. `wf release status` SHALL do the same without following.

#### Scenario: a run in progress

- **WHEN** the newest run, 901, is in progress and ends in success while it is followed
- **THEN** `wf release --watch` prints "following run 901" and the run as a success, and exits 0

### Requirement: Watching exits by the run's result

On a release by command, `wf release --watch` and `wf release status` SHALL exit 0 when the run completed with success, 1 when it completed otherwise or there is no run yet ("No runs of <workflow> yet."), and 3 when it is not completed. They SHALL exit 2 when `watch` is not set, with "This release names no workflow to watch (wf release config --watch FILE).", and when the runs cannot be read, with the reason.

#### Scenario: status of a run still going

- **WHEN** `wf release status` is run while the newest run is in progress
- **THEN** it exits 3 without following the run

### Requirement: The plan for machines says what each one would get

A release to machines SHALL release `origin/<branch>` of the repository, fetched first (`branch`: default `main`), and print "<branch> is at <commit>". For each machine with a `path` wf SHALL read its commit, branch, changed tracked files and runner process ids, and print a line: `current`, or its commit, how far behind it is, and its runner. Under a machine that is behind it SHALL list the pull requests merged in those commits and whether `requirements.txt` or `pyproject.toml` change.

#### Scenario: one current, one behind

- **WHEN** `laptop` is at the released commit with runner 11, and `prod` is 3 commits behind with runner 22 and pull request 96 among them
- **THEN** the plan holds "✓ laptop (~/code/tool): current · runner pid 11", "→ prod (prod:/srv/tool): aaaaaaaa, 3 commits behind · runner pid 22" and a line for pull request 96

### Requirement: A released branch that cannot be fetched stops the release

When the repository cannot fetch `origin/<branch>` or name its commit, `wf release` and `wf release status` on a release to machines SHALL print git's error ("git fetch -q origin <branch>: ...") on error output, contact no machine and exit 2.

#### Scenario: no remote

- **WHEN** `wf release --plan` is run for a release to machines in a repository that has no `origin` remote
- **THEN** it prints an error that holds "git fetch -q origin main:" and exits 2

### Requirement: A machine that cannot take the release is left alone

A machine SHALL be updated only when it can be reached, is on the released branch, has no uncommitted changes to tracked files, and has no commit the released one lacks. Otherwise it SHALL be marked `unreachable`, `skip: not on <branch>`, `skip: uncommitted changes` or `skip: has commits main doesn't`, shown with `✗`, and no command that changes it SHALL be sent. A machine at the released commit is `current`, whatever its branch or changes.

#### Scenario: local work, and a machine that is down

- **WHEN** `laptop` has a modified tracked file and `prod` cannot be reached over ssh
- **THEN** their actions are "skip: uncommitted changes" and "unreachable", the plan shows the modified file and the ssh error, and a release sends neither a merge

#### Scenario: another branch

- **WHEN** `laptop` is on the branch `my-fix`
- **THEN** its action is "skip: not on main"

### Requirement: A release to machines fast-forwards each checkout

After printing the plan, `wf release` SHALL ask "Release to <names>?" unless `--yes`. For each machine to update it SHALL print "==> <name>: updating <from>..<to>", fetch the branch and merge the released commit with fast-forward only. The machine counts as `updated` only when its checkout is then at that commit; else it is `failed: <reason>`. wf SHALL NOT stop or restart any process.

#### Scenario: two machines behind

- **WHEN** `laptop` and `prod` are both behind and a release is run
- **THEN** each gets `git merge -q --ff-only <released commit>`, both are `updated`, and the first line said is "==> laptop: updating aaaaaaaa..bbbbbbbb"

### Requirement: Changed requirements are installed before the code moves

When `requirements.txt` or `pyproject.toml` changes, wf SHALL first install the released commit's `requirements.txt` with the machine's `python` (`<python> -m pip install -q -r /dev/stdin`), and only then move the checkout. A machine with no `python` set SHALL fail with "<files> changed and the machine has no 'python' set to install them with", and a failed install with "installing requirements failed: ..."; in both cases the checkout SHALL NOT be moved.

#### Scenario: requirements changed

- **WHEN** `requirements.txt` changes, `prod` has `python` set and `laptop` has not
- **THEN** on `prod` the install runs before the merge, and `laptop` fails with "requirements.txt changed" and is not moved

#### Scenario: the install fails

- **WHEN** pip fails on `prod`
- **THEN** `prod` is "failed: installing requirements failed" and gets no merge

### Requirement: wf waits for each runner to restart, and does not interrupt it

After every checkout has moved, wf SHALL print "==> <name>: waiting for its runner" and wait for each updated machine's agent runner: `no runner` when it had none; `restarted` once runner processes exist and none is an old one; `waiting` when that has not happened after `--wait` seconds (default 180), also when no runner is left at all. It SHALL look every 10 seconds. A runner still waiting SHALL NOT fail the release.

#### Scenario: a runner that restarts

- **WHEN** `prod`'s runner is replaced by a new process after the merge and `laptop` has no runner
- **THEN** the outcome holds "✓ laptop: updated, no runner there" and "✓ prod: updated, runner restarted on the new code"

#### Scenario: a runner busy with a job

- **WHEN** `prod`'s old runner is still up and the wait is 30 seconds
- **THEN** wf looks again three times, 10 seconds apart, reports "runner still on the old code: it restarts when its jobs end", sends no kill, and the release still counts as landed

### Requirement: A release to machines exits by whether it landed everywhere

A release to machines SHALL exit 0 only when every machine ends `updated` or `current`, else 1. With `--plan`, `--watch`, under `wf release status`, or when no machine needs an update, it SHALL only print the plan (JSON with `--json`) and exit 1 when any machine is unreachable or skipped, else 0. When it was asked to release and found nothing to update, it adds "nothing to release", or "nothing released" when a machine is unreachable or skipped (not with `--json`).

#### Scenario: plan, release, and nothing left

- **WHEN** `prod` is behind and `wf release --plan --json`, `wf release --yes` and `wf release` are run in turn
- **THEN** the first prints JSON with `prod`'s action `update` and exits 0, the second updates `prod` and exits 0, and the third prints "nothing to release" and exits 0

### Requirement: A machine is this one, or one wf reaches over ssh

A machine with no `ssh` SHALL be this machine, and its commands run in a local shell. A machine with `ssh` SHALL be reached as `wf deploy ssh <name>` would, without prompts and with a 15 second connect limit; an unknown name makes the machine unreachable with "no machine '<name>' in wf's ssh settings (see 'wf deploy ssh-config')". A path that starts `~/` SHALL be left for the machine's own shell to expand.

#### Scenario: a home-relative path

- **WHEN** the machine's `path` is `~/code/tool`
- **THEN** the command sent starts `cd ~/code/tool && git rev-parse HEAD`

### Requirement: A command sent over ssh has a time limit

A command sent to a machine over ssh SHALL be given up on after its limit and count as failed with exit code 124 and "timed out after <n>s". The limits are 60 seconds to read a checkout's state or list a backup folder, 600 seconds to install requirements, 120 seconds to move a checkout, and 3,600 seconds to take a backup.

#### Scenario: a machine that hangs

- **WHEN** a machine reached over ssh does not answer the command that reads its checkout within 60 seconds
- **THEN** the machine is `unreachable` with "timed out after 60s"

### Requirement: wf release config, add and remove write the repository's release

`wf release config` SHALL print the repository, its project and its release settings, and with any of `--command`, `--plan-args`, `--release-args`, `--checkout`, `--branch`, `--watch` and `--verify-url` set those first. `wf release add NAME --path <checkout> [--ssh <name>] [--python <interpreter>]` SHALL add or replace a machine, and `wf release remove NAME` SHALL drop one, exiting 1 with "No machine '<name>'" when there is none. Each SHALL keep the repository's other settings.

#### Scenario: set, add and remove

- **WHEN** `wf release config --command "make ship" --watch ship.yml` is run in one repository, and `wf release add edge --path /srv/x --ssh edge` and `wf release remove laptop` in another that has `laptop` and `prod`
- **THEN** the first repository's release is `command: make ship` and `watch: ship.yml`, the second's machines are `prod` and `edge`, and a repository's `base_branch` is unchanged

### Requirement: A backup needs a command and a folder

`wf backup`, `wf backup list` and `wf backup fetch` SHALL need the repository's `backup` to have `command` (which writes the data to standard output) and `dir` (the folder that holds backups, on the machine named by `ssh`, else on this one). Without both they SHALL exit 2 with "<repository> has no backup set. Set one:" and the `wf backup config` line to use.

#### Scenario: no backup set

- **WHEN** `wf backup` is run in a repository whose entry has no `backup`
- **THEN** it exits 2 and prints "has no backup set"

### Requirement: A backup is the command's output, compressed and named

`wf backup` SHALL run, under bash on the backup's machine, `<command>` piped through `zstd` (through `gzip` when the machine has no `zstd`) into a file in `dir`, which it creates when missing. The file SHALL be named `wf-<label>-<time>.<extension>.zst` (or `.gz`): the time is UTC as `YYYYMMDD-HHMMSS`, `extension` defaults to `dump`, and `--label` (`-l`) is optional, with each run of characters other than letters, digits, `.` and `_` made one `-`.

#### Scenario: a labelled backup

- **WHEN** a backup with extension `sql` is taken at Unix time 0 with the label "pre 478!"
- **THEN** its name starts `wf-pre-478-19700101-000000.sql.`, and unpacked it holds exactly what the command printed

### Requirement: A backup counts only when it passes every check

A backup SHALL NOT start when the folder's disk has less than `min_free_gb` free (default 5). It SHALL count only when the command and the compressor exited 0, the archive passes its compressor's integrity test, the text of `complete_marker` (when set) is in the last 4,096 bytes of the dump, and the dump is not empty. Otherwise the file SHALL be removed and `wf backup` SHALL print the reason and exit 1.

#### Scenario: each failed check

- **WHEN** the command exits 3, or prints a dump without the marker, or prints nothing, or the free disk is below the minimum
- **THEN** the backup fails with "the backup command exited 3", "does not end with its completion marker", "the backup is empty" or "GB free", and the folder holds no backup file

### Requirement: A backup that fails without a reason of its own reports the machine's last line

When the backup script ends without naming a file and without one of its own reasons (for instance the machine cannot be reached), `wf backup` SHALL exit 1 with the last line the machine printed, or "exit <code>" when it printed nothing. A backup folder that cannot be made or entered SHALL fail with "cannot use <dir>".

#### Scenario: the machine refuses the login

- **WHEN** the machine answers exit 255 with a line that ends "Permission denied (publickey)."
- **THEN** the backup fails with that line

### Requirement: wf backup reports what it took

`wf backup` SHALL first print "==> backing up <repository> on <where>" (not with `--json`). On success it SHALL print the file and where it is, its size, its size before compression and "verified", the free disk left, and the older backups it removed. With `--json` it SHALL print `file`, `name`, `bytes`, `raw_bytes`, `free_gb`, `where` (the ssh name, or "this machine") and `removed`.

#### Scenario: JSON output

- **WHEN** `wf backup --label pre-release --json` succeeds
- **THEN** the JSON's `name` holds "wf-pre-release-" and `removed` is an empty list

#### Scenario: a machine reached over ssh

- **WHEN** a backup is taken with `ssh: prod` and the machine reports a 100 byte file of 900 bytes of data
- **THEN** the same bash script is sent to that machine, and the result has `bytes` 100, `raw_bytes` 900 and `where` "prod"

### Requirement: Only wf's own old backups are removed

After a backup succeeds, wf SHALL remove its own backups (files whose name starts `wf-`) beyond the newest `keep` (default 10), newest by modification time. It SHALL NOT remove any other file in the folder. When the old backups cannot be listed or removed, `wf backup` SHALL exit 1 with the reason ("could not remove old backups: ..." for a failed removal), although the new backup was taken and stays.

#### Scenario: keep two

- **WHEN** `keep` is 2, the folder holds a deploy's own `db-20261127-011555.sql.zst`, and three wf backups are taken
- **THEN** the oldest wf backup is removed, the two newest stay, and the deploy's file stays

### Requirement: wf backup list shows every file in the folder

`wf backup list` SHALL list every file in the backup folder, newest first, with its time, size and name, marking wf's own with `✓` and others with `·`; with `--json`, each as `name`, `bytes`, `at` and `ours`. A folder that does not exist SHALL print "No backups."

#### Scenario: wf's and a deploy's

- **WHEN** the folder holds two wf backups and one file of another tool
- **THEN** the list has a `✓` line for each wf backup and a `·` line for the other

### Requirement: wf backup fetch copies a backup to this machine for its owner only

`wf backup fetch [NAME] --to <folder>` SHALL copy the named backup, or wf's newest when no name is given, from the backup's machine into the folder, creating it, and set the copy readable and writable by its owner only (mode 0600). With no wf backup it SHALL fail with "no wf backup to fetch; take one with 'wf backup'". A name that holds `/` or starts with `.` SHALL be refused with "'<name>' is not a backup's name". A copy over ssh that fails SHALL leave no partial file.

#### Scenario: the newest

- **WHEN** a backup exists and `fetch` is run with no name into the folder `copies`
- **THEN** `copies` holds the backup with mode 0600

#### Scenario: a path in place of a name

- **WHEN** `fetch` is asked for `../../etc/passwd`
- **THEN** it fails with "not a backup's name"

### Requirement: wf backup config shows or sets the repository's backup

`wf backup config` SHALL print the repository, its project and its backup settings ("no backup set" when there are none), and with any of `--command`, `--dir`, `--ssh`, `--extension`, `--complete-marker`, `--keep` and `--min-free-gb` set those first, keeping the repository's other settings.

#### Scenario: a new command

- **WHEN** `wf backup config --command "exit 9"` is run in a repository whose entry also has `base_branch: stage`
- **THEN** the backup's `command` is "exit 9", `base_branch` is still `stage`, and the next `wf backup` exits 1 with "the backup command exited 9"

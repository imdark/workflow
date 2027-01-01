# device-registry Specification

## Purpose
wf keeps a list of the machines it can act on, and of folders on them, called targets. A target says how to reach the machine, which recipe deploys it, which revision it should be on, and whether agents may run there. The `wf deploy` commands register targets, run a recipe's steps on them, check their health, open SSH to them by name and hold a reverse tunnel to them. The list lives in the wf config file and can be published to a NotesGraph workspace as a copy.

## Requirements

### Requirement: Targets are kept in the wf config file

wf SHALL keep every target under `deploy.targets.<id>` in `~/.wf/config.yaml`, with the id as the key and not repeated inside the record. Registering an id that already exists SHALL replace its settings, keep its first registration time, and keep its last recorded health unless the new record carries one.

#### Scenario: a registration is written to the config

- **WHEN** a machine with id `gem5` and host `gem5.local` is registered
- **THEN** the config holds `deploy.targets.gem5.host` as `gem5.local`, and the record has no `id` field

#### Scenario: registering the same id again

- **WHEN** `gem5` was checked and found `online`, and is then registered again with host `gem5.new`
- **THEN** its host is `gem5.new`, its registration time is unchanged and its state is still `online`

### Requirement: A machine is registered from its SSH destination

`wf deploy add <[user@]host[:port]>` SHALL register a machine. Options: `--name`/`-n` (the id; default the host in lower case with each run of characters other than letters, digits and `_` turned into `-`, at most 64 characters), `--recipe`/`-r` (default `generic`), `--repo`, `--branch`/`-b` (default `main`), `--channel` (default `stable`), `--agent`, and `--label`/`-l key=value`, repeatable. The port defaults to 22. A destination of another form SHALL exit 1.

#### Scenario: the id comes from the host

- **WHEN** a machine is added with host `GEM5.local` and no `--name`
- **THEN** its id is `gem5-local`

#### Scenario: a host with no letters or digits

- **WHEN** an id is made from `!!!`
- **THEN** the id is `target`

#### Scenario: a destination that cannot be read

- **WHEN** the destination is `me@host:abc`
- **THEN** the command prints that it is not a user@host destination and exits 1

### Requirement: A folder on a machine is a target of its own

`wf deploy add-folder <machine> <path>` SHALL register a folder target whose id is `<machine>:<last part of the path>`, made into an id the same way, or `--name`. It SHALL take the machine's host, user, port, branch and channel, the machine's recipe unless `--recipe` names one, and the path as its checkout. Agents are allowed there unless `--no-agent` is given. A machine id that is not registered SHALL exit 1.

#### Scenario: a folder's id is under its machine

- **WHEN** the folder `/home/p/code/robots_realtime` is added on machine `gem5`
- **THEN** its id is `gem5:robots_realtime`

#### Scenario: the machine is not registered

- **WHEN** `wf deploy add-folder ghost /srv/app` is run and no target `ghost` exists
- **THEN** it prints "No machine 'ghost' registered" and exits 1

### Requirement: Targets can be listed and shown

`wf deploy list` SHALL print the targets sorted by id, each with a dot coloured by its state, its id, kind, address and recipe, and SHALL take `--kind machine|folder` and `--agents` (agent targets only) as filters. With nothing to list it SHALL print "No targets registered." and exit 0. `wf deploy show <id>` SHALL print one target in full with its last health run, and SHALL exit 1 with "No target '<id>'" when the id is not registered.

#### Scenario: filters

- **WHEN** the targets are machine `gem5` (agents allowed), machine `build01` (not allowed) and folder `gem5:rr` (allowed)
- **THEN** the folder filter gives `gem5:rr` only, and the agent filter gives `gem5` and `gem5:rr`

#### Scenario: nothing registered

- **WHEN** `wf deploy list` is run and no target is registered
- **THEN** it prints "No targets registered." and a hint to run `wf deploy add user@host`

### Requirement: Removing a machine removes its folders

`wf deploy remove <id>` SHALL remove the target, and when it is a machine SHALL also remove every folder target registered on it. An id that is not registered SHALL exit 1 with "No target '<id>'".

#### Scenario: a machine with a folder

- **WHEN** `gem5` and the folder `gem5:rr` on it are registered and `gem5` is removed
- **THEN** no target is left

### Requirement: The local list is what wf reads, and mirrors only receive

`deploy.registry` names the registry wf reads targets from; `local` is the default and the only kind accepted there. `deploy.mirrors` lists registries that also receive every registration, removal and health result; `notesgraph` is the one mirror kind. Reads SHALL come from the local list only. A mirror that fails a write SHALL print a warning and SHALL NOT fail or undo the local write. A mirror that cannot be set up SHALL be skipped with a warning.

#### Scenario: NotesGraph named as the registry to read from

- **WHEN** the config has `deploy.registry: notesgraph`
- **THEN** wf refuses with a message that it "cannot be the primary"

#### Scenario: a registry kind that does not exist

- **WHEN** a registry of kind `redis` is asked for
- **THEN** wf refuses with "Unknown deployment registry"

#### Scenario: a mirror is down

- **WHEN** a machine is registered and the mirror's write fails with "inventory unreachable"
- **THEN** the machine is in the local list, and the output holds the mirror's error

### Requirement: The NotesGraph mirror publishes targets to a workspace

With `notesgraph` in `deploy.mirrors`, wf SHALL send targets to the workspace in `deploy.notesgraph.workspace` on the server at `deploy.notesgraph.url`: `POST /api/registry/workspaces/<workspace>/devices` with the wf id as `key`, `DELETE .../devices/<key>`, and `POST .../devices/<key>/status` with the health result. Requests SHALL carry the stored token as a bearer token and time out after `deploy.notesgraph.timeout` seconds (default 15). Without a workspace id the mirror SHALL NOT be set up.

#### Scenario: a registration is posted

- **WHEN** machine `gem5` is registered with workspace `ws-1` configured
- **THEN** wf sends `POST /api/registry/workspaces/ws-1/devices` whose body has `key` set to `gem5`

#### Scenario: a health result is posted

- **WHEN** a health result for `gem5` is recorded with state `online` and revision `abc`
- **THEN** wf sends `POST /api/registry/workspaces/ws-1/devices/gem5/status` with that state and version

#### Scenario: no token is stored

- **WHEN** a request is made and no token is stored
- **THEN** it fails with a message that names `wf deploy notes-login`

### Requirement: A published target carries its settings, not its health

The body of a registration sent to the mirror SHALL hold `key`, `name` (the id when the target has no name), `kind`, `host`, `user`, `port`, `parentKey`, `path`, `recipe`, `repo`, `branch`, `channel`, `pin`, `agentTarget` and `labels`. The body of a health result SHALL hold `state`, `version`, `statusDetail`, `checkedAt` and `checks`.

#### Scenario: a machine's body

- **WHEN** machine `gem5`, where agents are allowed, with the label `site=hq` is turned into a registration body
- **THEN** `key` is `gem5`, `agentTarget` is true, `parentKey` is null and `labels` is `{"site": "hq"}`

### Requirement: A mirror request that fails says why

A request to NotesGraph that fails SHALL raise an error whose text is "NotesGraph rejected the token (<code>)" with a pointer to `wf deploy notes-login` for 401 and 403, "NotesGraph <METHOD> <path> failed: <code>" with the first 300 characters of the answer for any other HTTP error, "NotesGraph unreachable at <url>" for a network failure, and "NotesGraph returned invalid JSON" for an answer that is not JSON. An empty answer SHALL count as an empty object.

#### Scenario: a token the server no longer accepts

- **WHEN** a mirror write is answered with 401
- **THEN** the warning printed for the mirror holds "NotesGraph rejected the token (401)" and the local write stays

### Requirement: notes-login checks and stores the NotesGraph token

`wf deploy notes-login <token>` SHALL check the token with `GET /api/registry/session` on the server given by `--url` (default: the hosted NotesGraph), store it in the system keychain under service `workflow-notesgraph`, account `pat`, and print "Signed in as <email>" and the ids of the workspaces it can reach. When the server rejects the token or cannot be reached, or the keychain cannot be used, it SHALL exit 1 and the token SHALL NOT be stored.

#### Scenario: the server rejects the token

- **WHEN** the session request is answered with 401 or 403
- **THEN** the command prints that NotesGraph rejected the token, exits 1 and stores nothing

### Requirement: publish sends every target to the mirrors again

`wf deploy publish` SHALL send every local target, and its health when it has been checked, to each mirror, and SHALL report for each mirror one of: all published, some published with the first failure, or nothing published with the failure. With no mirror configured it SHALL say there is nothing to publish to and change nothing.

#### Scenario: no mirror

- **WHEN** `wf deploy publish` is run with no `deploy.mirrors`
- **THEN** it prints "No registry mirrors configured; nothing to publish to."

### Requirement: A recipe is four lists of shell steps

A recipe SHALL have `steps` (the deploy), `health` (probes), `version` (one step whose first output line is the deployed revision) and `restart`. wf SHALL build a recipe from a built-in one (`generic` or `pantheon`) with `deploy.recipes.<name>` laid over it, each of the four replaced as a whole when configured. A name that is neither built in nor configured SHALL be refused with a message naming the built-in ones. `wf deploy recipes` SHALL list every recipe with its steps.

#### Scenario: one list is overridden

- **WHEN** the config gives `pantheon` a `restart` list with one step named `bounce`
- **THEN** its restart steps are `bounce` only, and the built-in `install` deploy step and `rig` probe are still there

#### Scenario: a recipe that exists only in the config

- **WHEN** the config defines `deploy.recipes.webapp` with two steps
- **THEN** the recipe loads with those steps, and `webapp` is among the available recipes

#### Scenario: an unknown recipe

- **WHEN** the recipe `nonsense` is asked for
- **THEN** it is refused with "Built in: generic, pantheon"

### Requirement: The built-in recipes bring a git checkout to a revision

`generic` SHALL deploy with the steps `fetch` and `checkout` (the wanted revision, then a fast-forward pull whose failure is ignored), probe `reachable` and an optional `repo`, and have no restart step. `pantheon` SHALL deploy with `fetch`, `checkout`, `submodules` and `install` (limit 3,600 seconds), probe `reachable`, `checkout` and an optional `rig`, and restart with `relaunch`. Both read the revision with `git rev-parse --short HEAD`.

#### Scenario: the built-in recipes load

- **WHEN** `generic` and `pantheon` are loaded with no recipe in the config
- **THEN** each has deploy steps and health probes

#### Scenario: a generic target on this machine

- **WHEN** a `generic` target on `localhost` whose checkout is a git repository with one commit is checked
- **THEN** its state is `online` and its revision is the commit's short id

### Requirement: A step is a command with a name, a time limit and an optional mark

A step SHALL be a command string, or a mapping with `run` and optionally `name`, `timeout` (seconds, default 600) and `optional`. A name, given or taken from the command's first word, is cut to 40 characters. A mapping without `run`, and a step that is neither text nor a mapping, SHALL be rejected with "recipe step needs a 'run' command".

#### Scenario: a step written as a command

- **WHEN** a recipe's steps are the text `git pull` and a mapping named `build`
- **THEN** the steps are named `git` and `build`

#### Scenario: a step with no command

- **WHEN** a step is given as a mapping with only a `name`
- **THEN** it is rejected with "needs a 'run' command"

### Requirement: Placeholders in a step are filled from the target

In a step's command, `{id}`, `{repo}`, `{path}`, `{ref}`, `{branch}`, `{pin}`, `{channel}`, `{host}`, `{user}` and `{port}` SHALL be filled from the target. `{ref}` is the pin when one is set, else the branch. `{repo}` is the target's checkout, else its folder path; `{path}` is the folder path, else the checkout; both are empty when the target has neither, and `{pin}` is empty with no pin. Any other braces SHALL be left as written.

#### Scenario: a pin outranks the branch

- **WHEN** a target with branch `main` and pin `v2.0` renders the `pantheon` deploy steps
- **THEN** one of them holds `checkout v2.0`

#### Scenario: braces wf does not know

- **WHEN** the command `echo ${SHELL_VAR} {repo} {nope}` is rendered with the checkout `/srv`
- **THEN** it becomes `echo ${SHELL_VAR} /srv {nope}`

### Requirement: A target is named, or all are

`wf deploy setup`, `run`, `status`, `update`, `restart`, `exec` and `tunnel` SHALL exit 1 with "No target '<id>'" when the id is not registered, adding "did you mean" with up to five registered ids that start with what was typed. `wf deploy run` and `wf deploy update` SHALL exit 1 with "Name a target, or pass --all" when given neither. `run`, `update` and `status` SHALL exit 1 with "No targets registered." when they are to act on every target and there is none.

#### Scenario: neither a target nor --all

- **WHEN** `wf deploy run` is run with no id and no `--all`
- **THEN** it prints "Name a target, or pass --all" and exits 1

#### Scenario: an id typed in part

- **WHEN** `wf deploy exec gem uptime` is run and the registered ids are `gem5` and `gem5:rr`
- **THEN** it prints "No target 'gem'" and "did you mean: gem5, gem5:rr", and exits 1

### Requirement: A deploy runs the recipe's steps in order and stops at a required failure

`wf deploy run <id>` (or `--all`) SHALL print the target's steps with placeholders filled, ask "Run N step(s) on <id>?" (default yes) unless `--yes`/`-y` is given, and run the steps in order. Answering no SHALL print "skipped" and go on to the next target. A failing step that is not optional SHALL stop the run, and the steps after it SHALL be reported as skipped. A failing optional step SHALL NOT stop it. `--plan` SHALL print the steps and run none of them.

#### Scenario: all steps pass

- **WHEN** the `pantheon` recipe is deployed and every command succeeds
- **THEN** the steps run are `fetch`, `checkout`, `submodules`, `install`, in that order, and the revision read back is reported

#### Scenario: a step fails

- **WHEN** the `submodules` step fails
- **THEN** `install` is marked skipped and is not run

### Requirement: The deployed revision is read after a deploy that passed

When no required step of a deploy failed, wf SHALL read the deployed revision with the recipe's `version` step and print it with the target's state. When a required step failed, or the recipe has no `version` step, or that step fails, no revision SHALL be reported for the deploy.

#### Scenario: the revision after a deploy

- **WHEN** every step passes and the `version` step prints `deadbee`
- **THEN** the deploy reports the revision `deadbee`

#### Scenario: no revision after a failure

- **WHEN** the `install` step fails
- **THEN** no revision is read

### Requirement: A failed step is told in the output, not in the exit code

`wf deploy run` SHALL print "<n> step(s) failed" for a target whose required step failed, go on to the next target, and still exit 0. `wf deploy restart` SHALL print "restart failed" and exit 0. For each failed step both SHALL print its name and at most the first 6 lines of its output. `wf deploy run` SHALL exit 1 at the first target whose recipe is unknown, without going on to the targets after it.

#### Scenario: a required step fails on one of two targets

- **WHEN** `wf deploy run --all --yes` is run and the `checkout` step fails on the first target
- **THEN** "1 step(s) failed" is printed for it, the second target is deployed, and the exit code is 0

### Requirement: Health is rolled up into one state

A target's state SHALL be `unknown` until it is first checked. A check SHALL first test that the target answers; one that does not is `offline` with detail "unreachable", and no probe is run. Otherwise every health probe SHALL run, even after one fails. A failing probe that is not optional makes the state `degraded`, with `<probe>: <output>` for each (one line, cut at 200 characters), joined by `; `. Otherwise the state is `online`. The revision is the `version` step's first line.

#### Scenario: a healthy target

- **WHEN** every probe passes and the version step prints `abc1234`
- **THEN** the state is `online` and the revision is `abc1234`

#### Scenario: a target that does not answer

- **WHEN** the target cannot be reached
- **THEN** the state is `offline`, the list of checks is empty and no probe command was run

#### Scenario: a required probe fails

- **WHEN** the `checkout` probe of the `pantheon` recipe fails
- **THEN** the state is `degraded`, its detail names `checkout`, and the `reachable`, `checkout` and `rig` probes all ran

#### Scenario: an optional probe fails

- **WHEN** only the optional `rig` probe fails
- **THEN** the state is `online`

### Requirement: Health checks are recorded with the target

`wf deploy status [<id>]` SHALL check the named target, or every target when none is named, print each one's state, revision and failing probes, and record the result with the target, in the local list and the mirrors. `wf deploy run` SHALL run and record the same check after its steps, whether or not they passed. A result for an id that is no longer registered SHALL be dropped. A target whose recipe cannot be loaded SHALL be printed with the error, and the other targets SHALL still be checked.

#### Scenario: a result for a target that was removed

- **WHEN** a health result is recorded for `ghost`, which is not registered
- **THEN** no target `ghost` appears

### Requirement: update sets the wanted revision, then deploys

`wf deploy update` SHALL, for the named target or `--all`, store `--pin <ref>` as the target's pin, or clear the pin with `--unpin` so the target follows its branch again, and then start a deploy as `wf deploy run` does, passing `--yes` on. `--channel <name>` SHALL keep only the targets on that channel for pinning, and SHALL exit 1 with "No targets on channel '<name>'" when there is none.

#### Scenario: no target is on the channel

- **WHEN** `wf deploy update --all --channel beta` is run and every target is on `stable`
- **THEN** it prints "No targets on channel 'beta'" and exits 1

### Requirement: An update of several targets deploys every registered target

When one target is left to update, `wf deploy update` SHALL deploy that target. When more than one is left, it SHALL start the deploy as `wf deploy run --all` does, which deploys every registered target, those that `--channel` left out included.

#### Scenario: two of three targets are on the channel

- **WHEN** `wf deploy update --all --channel beta --pin v2 --yes` is run with two targets on `beta` and one on `stable`
- **THEN** the two `beta` targets are pinned to `v2`, and all three targets are deployed

### Requirement: Restart is its own command and asks first

`wf deploy restart <id>` SHALL print the recipe's restart steps and ask "This will interrupt anything running on <id>. Continue?", with no as the default, unless `--yes`/`-y` is given. Declining SHALL exit 1 and run nothing. A recipe with no restart steps SHALL print that it defines none and run nothing. A restart SHALL run only the restart steps, and a deploy SHALL NOT run them.

#### Scenario: restart runs only its own steps

- **WHEN** the `pantheon` recipe's restart is run
- **THEN** the only step run is `relaunch`, and the `install` step is not run

#### Scenario: a deploy does not restart

- **WHEN** the `pantheon` deploy steps are listed
- **THEN** none of them runs the relaunch script

### Requirement: exec runs one command on a target

`wf deploy exec <id> <command...>` SHALL run the command on the target, in its checkout folder when it has one, print what the command wrote, and exit with the command's exit code.

#### Scenario: the command fails

- **WHEN** the command exits 3 on the target
- **THEN** `wf deploy exec` exits 3

### Requirement: setup installs a public key on the target

`wf deploy setup <id>` SHALL add a public key to the target's `~/.ssh/authorized_keys` unless that line is already there: the file given with `--key`, else the first of `id_ed25519.pub`, `id_rsa.pub` and `id_ecdsa.pub` in `~/.ssh`. This one connection may ask for a password. It SHALL then test a connection that uses keys only, and SHALL exit 1 when that test fails, when the key could not be added, or when no public key file is found.

#### Scenario: no public key on this machine

- **WHEN** no `--key` is given and `~/.ssh` holds none of the three files
- **THEN** it prints "No SSH public key found. Generate one with 'ssh-keygen -t ed25519'." and exits 1

### Requirement: A target on this machine is run without SSH

wf SHALL run a target's commands in a local shell, with no SSH, when its host is `localhost`, `127.0.0.1`, `::1`, empty, `-`, or one of this machine's own host names, compared without case, with or without the domain, and with or without a trailing `.local`. On a Mac the names from `scutil --get LocalHostName` and `scutil --get HostName` SHALL count too. A local command that runs past its time limit fails with exit code 124, and one whose working folder does not exist fails with 127.

#### Scenario: a Mac on another network

- **WHEN** the machine's host name is `Mac.lan.example` and its Bonjour name is `Office-MacBook-Pro`
- **THEN** `Office-MacBook-Pro`, `office-macbook-pro.local`, `Mac` and `mac.lan.example` are this machine, and `gem5.local` is not

#### Scenario: a local command

- **WHEN** `echo a && echo b` is run on a target whose host is `localhost`
- **THEN** it runs in a shell on this machine and prints `a` then `b`

#### Scenario: a working folder that is not there

- **WHEN** a local command is run in `/nope/not/here`
- **THEN** it fails with exit code 127

### Requirement: Other targets are reached over SSH that never prompts

For any other host wf SHALL run each command through `ssh` with `ConnectTimeout=10`, `BatchMode=yes`, `StrictHostKeyChecking=accept-new` and `-p <port>`, sharing one connection per user, host and port through a control socket under `~/.wf/state/ssh/` that stays open for 60 seconds. A command that runs past its time limit SHALL fail with exit code 124 and "timed out after <n>s". The test that a target answers is the command `true` with a 15-second limit.

#### Scenario: which transport a host gets

- **WHEN** one target has host `localhost` and another has host `gem5.local`
- **THEN** the first is run locally and the second over SSH

### Requirement: SSH settings come from the machine, then the project, then the global config

`projects.<project>.ssh` and the top-level `ssh` SHALL each hold `default`, `user`, `key`, `port`, `options` and `hosts.<name>` (an address, or a mapping with `host`, `user`, `key`, `port`, `options`). A name SHALL be looked up in the project's hosts, then the global hosts, then the registered targets. Each setting SHALL come from the first that has it: the machine's own entry, the project's defaults, the global defaults. A registered target's user, and its port when not 22, are its own.

#### Scenario: the most specific place wins

- **WHEN** project `personal` sets user `ubuntu` and a key, the global config sets another key and the option `ServerAliveInterval=30`, and host `bastion` sets its own user `ops`, port 2222, key and option
- **THEN** `bastion` resolves to `ops@bastion.example` on port 2222 with its own key and option, and `prod`, which sets only its address, takes the project's user and key and the global option

#### Scenario: a host written as an address

- **WHEN** the project's hosts hold `short: short.example`
- **THEN** `short` resolves to `ubuntu@short.example`

#### Scenario: another project

- **WHEN** `prod` is looked up for project `work`, which has no `ssh` section
- **THEN** it is not found

### Requirement: Every deploy command connects with the same settings

`wf deploy run`, `status`, `restart`, `exec` and `tunnel` SHALL connect to a registered target with the user, port, key and options that `wf deploy ssh` would use for it: `-i <key> -o IdentitiesOnly=yes` when a key is set, and `-o <option>` for each option.

#### Scenario: a registered target with no user of its own

- **WHEN** target `rig` has host `rig.example` and no user, in a project whose `ssh` sets user `ubuntu` and key `/keys/personal.pem`
- **THEN** commands for it go to `ubuntu@rig.example` with `-i /keys/personal.pem -o IdentitiesOnly=yes -o ServerAliveInterval=30`

### Requirement: wf deploy ssh builds the ssh command from a name

`wf deploy ssh <name> [ssh options] [command]` SHALL replace itself with `ssh` run as: the options typed, `-i <key> -o IdentitiesOnly=yes`, `-o <option>` for each configured option, `-p <port>` when the port is not 22, `user@host`, then the command. An option typed by hand SHALL win: with `-i` the configured key is left out, with `-p` the port, and with `-l` the user. The words after the name go to ssh as typed, and its options end at the first other word or at `--`.

#### Scenario: a name alone

- **WHEN** `wf deploy ssh prod` is run in project `personal`
- **THEN** it runs `ssh -i /keys/personal.pem -o IdentitiesOnly=yes -o ServerAliveInterval=30 ubuntu@prod.example`

#### Scenario: options, then a command

- **WHEN** `wf deploy ssh bastion -v -- ls -la` is run
- **THEN** it runs `ssh -v -i /keys/bastion -o IdentitiesOnly=yes -o ProxyJump=none -p 2222 ops@bastion.example ls -la`

#### Scenario: options given by hand

- **WHEN** `wf deploy ssh bastion -p 22 -l root -i /keys/mine` is run
- **THEN** it runs `ssh -p 22 -l root -i /keys/mine -o ProxyJump=none bastion.example`

### Requirement: Without a name the default machine is used

When the first word is an option or is not a machine wf knows, `wf deploy ssh` SHALL connect to the machine that `ssh.default` names and pass every word to ssh. With no default that resolves, it SHALL exit 1, list the machines it knows and point to `wf deploy ssh-host`. `--project <name>` SHALL use that project's settings, and SHALL exit 1 for a project that does not exist. When `ssh` is not installed it SHALL exit 127.

#### Scenario: a command for the default machine

- **WHEN** `wf deploy ssh uptime` is run and `uptime` is not a machine, with `prod` as the default
- **THEN** it runs `uptime` on `ubuntu@prod.example`

#### Scenario: no machine and no default

- **WHEN** `wf deploy ssh nowhere --project work` is run and project `work` has no default
- **THEN** it prints "'nowhere' is not a machine", mentions `ssh-host`, exits 1 and runs nothing

### Requirement: A folder target lands in its folder

For a folder target, `wf deploy ssh` SHALL run a given command as `cd <path> && <command>`, with the path quoted for the shell. With no command it SHALL add `-t` before the destination and start a login shell in the folder with `cd <path> && exec "${SHELL:-sh}" -l`.

#### Scenario: a shell in a folder

- **WHEN** `wf deploy ssh rig:code` is run and the folder is `/home/p/my code`
- **THEN** the ssh command ends with `-t pantheon@rig.local` and `cd '/home/p/my code' && exec "${SHELL:-sh}" -l`

#### Scenario: a command in a folder

- **WHEN** `wf deploy ssh rig:code git status` is run
- **THEN** the remote command is `cd '/home/p/my code' && git status`

### Requirement: A dry run prints the command and where its settings came from

`wf deploy ssh --dry-run ...` SHALL print the ssh command line, quoted for a shell, then one `<setting>: <where it came from>` line for each setting, and SHALL NOT run ssh.

#### Scenario: a dry run

- **WHEN** `wf deploy ssh --dry-run prod uptime` is run
- **THEN** the output holds `ssh -i /keys/personal.pem -o IdentitiesOnly=yes -o ServerAliveInterval=30 ubuntu@prod.example uptime` and `key: project personal defaults`, and ssh is not run

### Requirement: ssh-host names a machine in the wf config only

`wf deploy ssh-host <name> [user@]host[:port]` SHALL save the machine under `ssh.hosts.<name>` of the current project (or `--project`, or the top-level config with `--global`), with `--key`/`-i`, `--option`/`-o` (repeatable) and `--default`. Run again without an address it SHALL change only what is given. `--remove` SHALL delete the machine and clear `default` when it named it. A new name with no address, and removing an unknown name, SHALL exit 1. The machine is not sent to the registry.

#### Scenario: a new machine, made the default

- **WHEN** `wf deploy ssh-host staging deploy@staging.example:2200 --key ~/.ssh/staging --default` is run in project `personal`
- **THEN** the project's `ssh.hosts.staging` is host `staging.example`, user `deploy`, port 2200 and that key, `ssh.default` is `staging`, and the other hosts are unchanged

#### Scenario: a new name with no address

- **WHEN** `wf deploy ssh-host brand-new` is run
- **THEN** it exits 1

#### Scenario: removing the default machine

- **WHEN** `wf deploy ssh-host staging --remove` is run while `staging` is the default
- **THEN** `staging` is gone from the hosts and `default` is no longer set

### Requirement: ssh-config shows the machines or sets the defaults

`wf deploy ssh-config` with any of `--user`/`-l`, `--key`/`-i`, `--port`/`-p`, `--option`/`-o` or `--default` SHALL save those under the project's `ssh` section, or the top-level one with `--global`, and keep the other settings. With none of them it SHALL list each named machine and registered target with its destination, its port when not 22, its key and options, and where each setting came from.

#### Scenario: global defaults are set

- **WHEN** `wf deploy ssh-config --user admin --port 2022 --global` is run
- **THEN** the top-level `ssh` has user `admin` and port 2022, and still has its key

#### Scenario: the listing

- **WHEN** `wf deploy ssh-config` is then run in project `personal`
- **THEN** the listing shows `prod` as `ubuntu@prod.example:2022` and "key from project personal defaults"

### Requirement: tunnel gives a target one port back to this machine's capture proxy

`wf deploy tunnel <id> [--port 8099]` SHALL hold open `ssh -N -R <port>:127.0.0.1:<proxy port>` to a registered target, or to a machine named with `ssh-host`, with `ExitOnForwardFailure=yes`, until Ctrl-C. It SHALL print `ANTHROPIC_BASE_URL=http://127.0.0.1:<port>` and `OPENAI_BASE_URL=http://127.0.0.1:<port>/v1` for the target. It SHALL exit 1 when the capture proxy is not running, when ssh exits in its first second, or when the name is unknown.

#### Scenario: the ssh command of a tunnel

- **WHEN** a tunnel on port 8099 is opened to `prod` while the proxy listens on port 7000
- **THEN** the command starts `ssh -N -i /keys/personal.pem`, holds `ExitOnForwardFailure=yes` and `-R 8099:127.0.0.1:7000`, and ends with `ubuntu@prod.example`

#### Scenario: a machine named with ssh-host

- **WHEN** `wf deploy tunnel prod --port 9000` is run and `prod` is only an `ssh-host` name
- **THEN** the tunnel is opened to `ubuntu@prod.example` on port 9000

### Requirement: A tunnel never prompts and closes when the link dies

The tunnel's `ssh` SHALL run with `ConnectTimeout=10`, `BatchMode=yes`, `StrictHostKeyChecking=accept-new`, `ServerAliveInterval=15` and `ServerAliveCountMax=3`, with the target's key and options before them and `-p <port>` after them. When ssh exits in its first second the command SHALL print "tunnel to <destination> failed: " with what ssh wrote, or "ssh exited".

#### Scenario: the remote port is taken

- **WHEN** ssh cannot open the port on the target and exits at once
- **THEN** `wf deploy tunnel` prints "tunnel to <destination> failed" with ssh's message and exits 1

#### Scenario: an unknown name

- **WHEN** `wf deploy tunnel nowhere` is run
- **THEN** it exits 1

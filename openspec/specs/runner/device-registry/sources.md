# device-registry: sources

## Code

- `workflow/cli_deploy.py`: the `wf deploy` commands (`add`, `add-folder`, `list`, `show`, `remove`, `notes-login`, `publish`, `setup`, `run`, `status`, `update`, `restart`, `exec`, `ssh`, `ssh-host`, `ssh-config`, `tunnel`, `recipes`), their messages and exit codes.
- `workflow/deploy/registry/__init__.py`: which registry is read and which are mirrors (`get_registry`, `build_registry`, `MultiRegistry`).
- `workflow/deploy/registry/base.py`: a target's fields, the health states and how checks roll up (`Device`, `DeviceStatus.from_checks`), ids (`slugify`, `folder_id`).
- `workflow/deploy/registry/local.py`: the list in `deploy.targets` of the config file (`LocalRegistry`).
- `workflow/deploy/registry/notesgraph.py`: the NotesGraph mirror, its requests, bodies and errors, and the token in the keychain (`NotesGraphRegistry`, `NotesGraphClient`, `device_to_payload`, `load_token`).
- `workflow/deploy/recipes.py`: built-in recipes, config overrides, step form and placeholders (`PRESETS`, `load_recipe`, `Step`, `Recipe.context`).
- `workflow/deploy/runner.py`: running steps, stopping at a failure, the health check and the version read (`run_steps`, `deploy`, `restart`, `check`).
- `workflow/deploy/ssh.py`: the SSH and local transports, which hosts are this machine, key install (`SshRunner`, `LocalRunner`, `is_local_host`, `runner_for`, `install_key`).
- `workflow/deploy/ssh_config.py`: the `ssh` settings, where each comes from, and the ssh command line (`resolve`, `ssh_argv`, `split_args`, `for_device`).
- `workflow/deploy/tunnel.py`: the reverse tunnel's ssh command and the environment printed for the target (`_tunnel_args`, `open_tunnel`, `remote_env`).
- `workflow/config.py`: the config file the target list is read from and written to (`CFG`, `load_config`, `save_config`).

## Tests

- `tests/test_deploy_registry.py`: target records, ids, the local list, mirrors, the NotesGraph requests and bodies.
- `tests/test_deploy_runner.py`: recipes, step order and failure, health states, restart, tunnel options, local transport.
- `tests/test_deploy_ssh.py`: `wf deploy ssh`, `ssh-host`, `ssh-config`, the settings' order, the tunnel taking a named machine.
- `tests/test_agent_prereqs.py`: `wf deploy run --all --yes` as a command (stopped by the tmux check).

## Related specs

- `runner/agent-service`: the tmux check `wf deploy run` makes on agent targets before it deploys (with `--plan` too), and which registered target `wf agent install` serves as.
- `runner/agent-job-runner`: `wf agent serve`, which runs jobs as a registered agent target.
- `shipping/cloud-deploy`: `wf deploy cloud` and `wf deploy cloud-config`, which live in the same command group.
- `shipping/release-and-backup`: release and backup reach machines through the same `ssh` settings.
- `memory/conversation-capture`: the capture proxy a tunnel leads to.
- `tasks/project-resolution`: which project's `ssh` section applies.
- `setup/install-and-config`: `~/.wf/config.yaml` and how it is read.
- `tools/ssh-sessions`: the persistent SSH sessions for agents, which are separate from this transport.
- `notes-graph: runners/device-registry`: the `/api/registry/...` device endpoints the mirror writes to.
- `notes-graph: platform/access-tokens`: the token `wf deploy notes-login` stores.

## Requirements with no test

- A machine is registered from its SSH destination: the command and its options. Only the id rule is tested.
- A folder on a machine is a target of its own: the command, what it takes from the machine, and the unknown machine. Only the id rule is tested.
- Targets can be listed and shown: the commands' output and the empty list. The filters are tested on the list itself.
- Removing a machine removes its folders: the command and its "No target" exit.
- The NotesGraph mirror publishes targets to a workspace: the `DELETE` request and the time limit.
- A published target carries its settings, not its health: the fields other than `key`, `agentTarget`, `parentKey`, `labels`, `state` and `version`.
- A mirror request that fails says why: only the missing token is tested.
- notes-login checks and stores the NotesGraph token.
- publish sends every target to the mirrors again.
- A recipe is four lists of shell steps: the `wf deploy recipes` listing.
- The built-in recipes bring a git checkout to a revision: the commands and time limits of the steps. Their names are tested.
- Placeholders in a step are filled from the target: `{repo}` and `{path}` standing in for each other, and the empty `{pin}`.
- A target is named, or all are.
- A deploy runs the recipe's steps in order and stops at a required failure: the prompt, answering no, `--yes` and `--plan`.
- A failed step is told in the output, not in the exit code.
- Health checks are recorded with the target: the `wf deploy status` command, the check after a deploy, and the target whose recipe cannot be loaded.
- update sets the wanted revision, then deploys.
- An update of several targets deploys every registered target.
- Restart is its own command and asks first: the question, declining, and a recipe with no restart steps.
- exec runs one command on a target.
- setup installs a public key on the target.
- A target on this machine is run without SSH: the local time limit (exit code 124).
- Other targets are reached over SSH that never prompts: the ssh options, the shared connection and the time limit.
- Without a name the default machine is used: the exit when `ssh` is not installed.
- tunnel gives a target one port back to this machine's capture proxy: the refusal when the proxy is not running.
- A tunnel never prompts and closes when the link dies: ssh exiting in its first second, and the options other than `ExitOnForwardFailure=yes`.

## Open questions

- The help of `wf deploy update --channel` says "Only targets on this channel". The pin is set on those targets only, but with more than one left the deploy runs on every registered target (`deploy_update` in `workflow/cli_deploy.py`). Whether the deploy was meant to keep to the channel is not decided.
- `wf deploy run` and `wf deploy restart` exit 0 when a step failed. Whether a failed deploy should exit non-zero is not decided.
- The module text of `workflow/deploy/recipes.py` says `restart` is empty in the built-in recipes. The built-in `pantheon` recipe has a `relaunch` restart step.
- The id the NotesGraph registry gives a target (`external_id`) is set after the local write and is not saved, so nothing reads it back. Is it meant to be kept?
- For a registered target whose id is also a name in `ssh.hosts`, the tunnel connects to the host of the `ssh.hosts` entry, while the other deploy commands keep the target's own host and take only the user, port, key and options from the entry. Which host is meant?
- `wf deploy ssh-host <name> --key ...` on a host that is written as a bare address is refused as a new name, because only mapping entries are read back. Is that meant?
- `wf deploy setup` adds the key with the target's own user and port, not the project's `ssh` settings, and then tests the connection with those settings. Is that meant?
- `wf deploy add-folder` accepts any registered id as the machine, a folder target included. Is that meant?
- With both `--unpin` and `--pin`, `wf deploy update` clears the pin of a target that has one and sets the pin on a target that has none. Is that meant?
- Mismatch with `notes-graph: runners/device-registry`: the server answers 403 also for a missing workspace right and for an admin-only device ("Only a server admin can change '<name>'."). Every 403 is reported as "NotesGraph rejected the token" with the advice to log in again, which does not help.

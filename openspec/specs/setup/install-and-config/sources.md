# install-and-config: sources

## Code

- `install.sh`: the first-time setup: checks, the `.venv`, pip, the dependencies, the launcher, then `wf install`.
- `wf`: the launcher: finds its checkout through links, activates `.venv`, runs `workflow.cli`.
- `workflow/install.py`: the steps (`install_deps`, `install_launcher`, `install_completion`, `install_aliases`, `install_skills`), the rc-file edits (`ensure_lines`, `replace_line`), and their order (`install_all`).
- `workflow/cli_install.py`: the `wf install` command: options, the line per step, the exit code.
- `workflow/config.py`: the file (`CFG`, `load_config`, `save_config`), the questions of `wf init` (`load_config(interactive=True)`), the Keychain lookups (`get_jira_config`, `get_linear_config` and the save, delete and migrate functions), `is_git_enabled`, `is_github_enabled`, `add_repository`, `add_default_variables`, and `load_effective_config`.
- `workflow/projects.py`: the settings a command sees (`get_effective_config`) and the rewrite of a file with no projects (`migrate_to_project_config`).
- `workflow/cli.py`: `wf init` and the `wf config` commands `repo-add`, `repo-list`, `set`, `show`, `repo-discover`, `repo-branches` and the token commands.
- `workflow/git_utils.py`: the base branch guess (`get_default_branch`), GitHub URLs and cloning used by `wf config repo-add`.
- `workflow/skill_install.py`: what the skills step calls (`install_everywhere`).
- `pyproject.toml`: the package the deps step installs, and its `wf` entry point.

## Tests

- `tests/test_install.py`: appending lines once, the alias in user and system files, sudo with and without a terminal, the older alias line, zsh completion, an empty completion script, and the report and exit code of `wf install`.
- `tests/test_session_project.py`: the settings a command sees with a project in effect (the project's `task_backend` and `linear.team` win), and for a project the command names.

## Related specs

- `tasks/project-resolution`: which project is in effect, the `wf project` commands, and `wf project migrate`.
- `tasks/task-backends`: what the Jira, Linear and markdown backends do with these settings; `wf config linear-teams` and `linear-status`.
- `tasks/jira-custom-fields`: the field, sprint and board commands of `wf config`, and `custom_fields`.
- `setup/aliases-hooks-variables`: what the `variables` section means and how a variable is resolved.
- `setup/slack-and-teleop`: the `slack` section and `slack_webhook`.
- `sessions/ai-instructions-and-skills`: how a bundled skill is linked, and `wf skill install`.
- `sessions/ai-session-launch`: `wf ai`, which the `claude` alias runs.
- `safety/run-hardening`: why the launcher keeps the current folder off Python's import path.
- `runner/cloud-runner-contract`: the config layout a cloud runner's server writes.
- `tools/wf-tools-mcp`: the tools that read and set a config value.
- `shipping/release-and-backup`: the `release` and `backup` sections of a repository.
- `shipping/cloud-deploy`: the `cloud_deploy` section of a project.

## Requirements with no test

- install.sh makes a working environment and hands over to wf install: no test runs the script.
- The launcher runs wf from its checkout's own environment: no test.
- wf install runs the chosen steps and reports each: the order of the steps, and that a failure does not stop later ones (the test replaces all steps).
- Every install step can be run again: the closing line; the deps, launcher and skills steps.
- The deps step installs the requirements and the package: no test.
- The launcher step links wf into /usr/local/bin: no test.
- The completion step writes a completion file and loads it from the shell's rc file: bash, and the choice of shell from `SHELL`.
- Completion is refused for another shell or an empty script: another shell.
- The skills step links the bundled skills: no test of the step's report.
- Settings live in ~/.wf/config.yaml, and wf needs the file: no test.
- wf init writes a first config from questions: no test.
- wf init asks for the chosen tracker's settings: no test.
- wf init on an existing config only adds the default variables: no test.
- --system also puts the alias in the machine's shell files: that `--no-aliases` leaves the machine-wide step out too.
- A project's settings override the machine's: a file with no `projects`, and a project that is not in `projects`.
- Some top-level keys are never passed down to a project: no test.
- The jira and linear sections are merged key by key: no test with a top-level section.
- A config with no projects is turned into one project: no test.
- wf config set changes a fixed set of top-level keys: no test.
- wf config show prints the main settings: no test.
- wf config repo-add adds a repository at the top level: no test.
- wf config repo-add clones a GitHub URL first: no test.
- The repository commands of wf config list and inspect: no test.
- The Jira token in the Keychain wins over the one in the file: no test.
- The Linear key comes from the environment, then the Keychain, then the file: no test (the Linear tests replace the lookup).
- The Linear key commands store, remove and move the key: no test.
- git and GitHub are switched at the top level of the file: no test (the tests replace the switch).

## Open questions

- `docs/CONVERSATION_CAPTURE.md` shows `wf config set deploy.mirrors '[notesgraph]'` and `wf config set deploy.notesgraph.workspace <id>`. `wf config set` refuses any key outside its fixed set, so these lines print the "Supported keys" error.
- `wf config repo-add` and `wf variables` write the top-level `repositories` and `variables`, which are not passed down once a project is in effect. Whether they should write to the current project is undecided.
- The rewrite into one project removes the top-level `jira` section, but the Jira backend reads the URL, email and token from the top-level `jira` only. After the rewrite it has none. Should the rewrite keep the top-level section, or the backend read the project's?
- The `deps` step always reports a change, so `wf install` never shows it as already in place. Is that wanted?
- The rewrite gives the project `github_enabled: false` when the old file did not set it; everywhere else a missing `github_enabled` counts as true.
- `wf init --setup-variables` is on by default and has no way to turn it off.
- `wf init` writes both `backend` and `task_backend`. Nothing read here uses `backend`, and it is dropped whenever a project is in effect.
- The help printed by `wf config repo-discover` names `wf repo-add`; the command is `wf config repo-add`.
- The top-level `README.md` describes a `background_workflow.py` service, not wf's install or config. Nothing in this spec is taken from it.

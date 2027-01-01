# install-and-config Specification

## Purpose
How wf gets onto a machine and where it keeps its settings. `install.sh` and `wf install` set a checkout up: Python dependencies, the `wf` command on the path, shell completion, the `claude` alias and the bundled skills. `wf init` and `wf config` write `~/.wf/config.yaml`. That file holds settings for the whole machine and, under `projects`, settings per project; this spec says which of the two a command sees.

## Requirements

### Requirement: install.sh makes a working environment and hands over to wf install

`install.sh` SHALL stop with exit 1 when `python3`, the `workflow/` folder or `requirements.txt` is missing. It SHALL create `.venv` in the checkout, replacing one whose Python no longer runs, make sure pip is in it, install `requirements.txt` and the package, write the `wf` launcher when the checkout has none, and then run `wf install` with the arguments it was given.

#### Scenario: a flag passed through

- **WHEN** `./install.sh --system` is run in a checkout with a working `.venv`
- **THEN** the environment is reused and `wf install --system` runs

### Requirement: The launcher runs wf from its checkout's own environment

The `wf` launcher at the root of the checkout SHALL find the checkout it belongs to, also when it is run through a symbolic link, activate that checkout's `.venv`, and run wf with the arguments given.

#### Scenario: run through the link on the path

- **WHEN** `wf` is run through a link in `/usr/local/bin` that points to a checkout's launcher
- **THEN** wf runs with that checkout's `.venv`

### Requirement: wf install runs the chosen steps and reports each

`wf install` SHALL run the steps `deps`, `launcher`, `completion`, `aliases` and `skills`, in this order; `--no-<step>` leaves one out. It SHALL print one line per step as `<mark> <step>: <detail>`: `✅` for a step that changed something, `✔` for one already in place, `❌` for one that failed. A failed step SHALL NOT stop the later ones; with any failure it SHALL print "<n> step(s) need attention (see above)" and exit 1.

#### Scenario: one step changed, one failed

- **WHEN** `wf install --no-deps --system` runs, the aliases step changed a file and the launcher step failed
- **THEN** the dependencies step does not run, the output holds "✅ aliases:" and "❌ launcher", and the command exits 1

### Requirement: Every install step can be run again

The `launcher`, `completion`, `aliases` and `skills` steps SHALL change only what is missing, so that `wf install` can be run again after every pull. The `deps` step SHALL run pip each time and always reports a change (`✅`). When all steps pass `wf install` SHALL print "wf is installed. Open a new shell for the alias and completion."

#### Scenario: a second run of the alias step

- **WHEN** the alias step is run twice on the same two shell files
- **THEN** the first run reports a change and the second reports none

### Requirement: The deps step installs the requirements and the package

The `deps` step SHALL, with the Python that runs wf, upgrade `pip` and `wheel`, install `requirements.txt`, and install the checkout as an editable package. When one of these fails it SHALL stop there and report which pip command failed, its exit code and the last 5 lines of its output.

#### Scenario: a requirement that cannot be installed

- **WHEN** installing `requirements.txt` fails
- **THEN** the step fails, names `install -q -r` with the requirements file and the exit code, and the package install does not run

### Requirement: The launcher step links wf into /usr/local/bin

The `launcher` step SHALL make `/usr/local/bin/wf` a symbolic link to the checkout's launcher, and report "already points here" when it is one. When that folder is not writable it SHALL use `sudo`; with no terminal to ask for a password, and not running as root, it SHALL fail and print the command to run by hand ("needs: sudo ln -sf ..."). A checkout with no launcher SHALL fail with "<launcher> missing; run install.sh first".

#### Scenario: no terminal for sudo

- **WHEN** the folder is not writable and wf has no terminal
- **THEN** the step fails with "needs: sudo ln -sf" and the two paths

### Requirement: The completion step writes a completion file and loads it from the shell's rc file

For zsh the `completion` step SHALL write `~/.zsh/completion/_wf` and add to `~/.zshrc` the lines `# wf completion`, `fpath+=~/.zsh/completion` and `autoload -U compinit && compinit`. For bash it SHALL write `~/.bash_completion.d/wf-completion.bash` and add `# wf completion` and `source ~/.bash_completion.d/wf-completion.bash` to `~/.bashrc`. The shell is `--shell`, else the one named by `SHELL`, else zsh. Lines already present SHALL NOT be added again.

#### Scenario: zsh, twice

- **WHEN** the step runs for zsh in an empty home folder, and then again
- **THEN** the first run writes `.zsh/completion/_wf` starting `#compdef wf` and a `.zshrc` that holds `fpath+=~/.zsh/completion`; the second run changes nothing

### Requirement: Completion is refused for another shell or an empty script

A shell other than bash and zsh SHALL fail the step with "unsupported shell '<name>'; set it up by hand". When wf cannot produce a completion script, the step SHALL fail with "could not generate the completion script" and SHALL NOT write the completion file.

#### Scenario: an empty script

- **WHEN** the completion script comes out empty for zsh
- **THEN** the step fails and `.zsh/completion/_wf` does not exist

### Requirement: The aliases step makes claude run through wf ai

The `aliases` step SHALL add `alias claude='wf ai --here --'`, under a comment line that says `command claude` bypasses it, to `~/.zshrc` and `~/.bashrc`, creating a file that is missing. A file that already holds the alias SHALL be left as it is. The older line `alias claude='wf ai --'` SHALL be replaced in place, not kept beside the new one.

#### Scenario: an older alias

- **WHEN** `.zshrc` holds `alias claude='wf ai --'`
- **THEN** after the step it holds exactly one `alias claude=` line, the new one

### Requirement: --system also puts the alias in the machine's shell files

With `--system`, and unless `--no-aliases` is given, `wf install` SHALL run a second `aliases` step that adds the alias to `/etc/zshrc` and `/etc/bashrc`, writing through `sudo` when it is not root, and skipping a file that does not exist. With no terminal to ask for a password, and not running as root, that step SHALL fail with "machine-wide install needs a terminal for sudo" and write nothing.

#### Scenario: one shell on the machine

- **WHEN** the machine has a system zsh file and no system bash file, and the user is not root
- **THEN** one write runs through `sudo sh`, the zsh file holds the alias, and no bash file is created

#### Scenario: no terminal

- **WHEN** the step runs machine wide with no terminal and not as root
- **THEN** it fails with a message that names sudo

### Requirement: The skills step links the bundled skills

The `skills` step SHALL link the skills that ship with wf into each skills folder wf uses, and report per folder what it linked, how many were already installed, and which it skipped because something else has that name ("not ours; wf skill install --force"). When linking raises an error the step SHALL fail and say to run `wf skill install`.

#### Scenario: a name already taken

- **WHEN** a skills folder already holds something that is not wf's link under a bundled skill's name
- **THEN** the step passes and its line names that skill as skipped

### Requirement: Settings live in ~/.wf/config.yaml, and wf needs the file

wf SHALL keep its settings as YAML in `~/.wf/config.yaml`. Anything that reads settings when the file does not exist SHALL fail with an error that says "Run wf init first".

#### Scenario: no config yet

- **WHEN** a command that reads settings runs on a machine with no `~/.wf/config.yaml`
- **THEN** it fails with "Run wf init first"

### Requirement: wf init writes a first config from questions

With no config file, `wf init` SHALL ask whether to enable git, GitHub (only when git is on) and Slack (then its webhook URL), and which task backend: `jira`, `linear` or `markdown`, default `jira`, any other answer counting as `jira`. It SHALL write `backend` and `task_backend`, `git_enabled`, `github_enabled`, `slack_webhook`, `slack` (`default_channel`, three `message_templates`, `user_mapping`), `ai.provider: claude` and an empty `repositories`, then add the default variables.

#### Scenario: the markdown backend

- **WHEN** `wf init` is answered y to git, n to GitHub, n to Slack and "markdown" for the backend
- **THEN** the file has `task_backend: markdown`, `git_enabled: true`, `github_enabled: false` and no `jira` or `linear` section

### Requirement: wf init asks for the chosen tracker's settings

For `jira`, `wf init` SHALL ask for the URL, email, API token and project key and write them as `jira.url`, `jira.email`, `jira.token` and `jira.project`. For `linear` it SHALL ask for an API key, the team key (written upper-cased as `linear.team`) and the workspace slug (`linear.workspace`); the key SHALL go to the Keychain, and to `linear.api_key` in the file, with a warning, only when the Keychain cannot take it.

#### Scenario: Linear with a Keychain

- **WHEN** `wf init` is answered "linear", a key, the team "eng" and a slug, on a machine whose Keychain works
- **THEN** the file has `linear.team: ENG` and the slug, and no `linear.api_key`

### Requirement: wf init on an existing config only adds the default variables

When the config file exists, `wf init` SHALL say that it already exists and SHALL NOT ask anything or change existing settings. It SHALL add to the top-level `variables` each of `active_sprint`, `active_sprint_id`, `active_sprint_state`, `current_time`, `current_date` and `username` that is not there yet, printing "Added default variable: <name>" for each.

#### Scenario: a second init

- **WHEN** `wf init` is run on a machine whose config already has all six variables
- **THEN** it prints that the configuration already exists and the file's settings are unchanged

### Requirement: A project's settings override the machine's

When a project is in effect (see `tasks/project-resolution`), the settings a command sees SHALL be the top level of the file with every key of `projects.<name>` laid over it: a key the project sets wins, and a key it does not set keeps its top-level value. With no `projects`, no project in effect, or a project that `projects` does not hold, the settings SHALL be the file as it is.

#### Scenario: a project with its own backend

- **WHEN** the top level has `task_backend: markdown`, project `work` has `task_backend: linear` and `linear.team: PEN`, and `work` is in effect
- **THEN** the settings have `task_backend: linear` and `linear.team: PEN`

#### Scenario: a project named by the command

- **WHEN** the session's project is `work` and the settings are asked for project `personal`, whose backend is markdown
- **THEN** the settings have `task_backend: markdown`

### Requirement: Some top-level keys are never passed down to a project

When a project is in effect, the top-level `repositories`, `custom_fields`, `variables`, `slack_webhook`, `slack`, `ai`, `default_repo` and `backend` SHALL NOT be part of the settings; only the project's own values for these keys count.

#### Scenario: repositories at the top level

- **WHEN** the top level lists a repository under `repositories` and the project in effect has an empty `repositories`
- **THEN** the settings list no repository

### Requirement: The jira and linear sections are merged key by key

When the project in effect has a `jira` or a `linear` section, the settings' section SHALL hold the top-level section's keys with the project's keys laid over them, so a project can set only its team or project key and keep the rest.

#### Scenario: a team per project

- **WHEN** the top level has `linear.workspace: acme` and the project has `linear.team: PEN`
- **THEN** the settings' `linear` has both `workspace: acme` and `team: PEN`

### Requirement: A config with no projects is turned into one project

When settings are read and the file has no `projects` but has a top-level `jira.project`, wf SHALL first rewrite the file: a project named by that key in lower case gets `name`, `jira`, `repositories`, `git_enabled`, `github_enabled`, `custom_fields`, `variables`, and `slack` and `slack_webhook` when present; a single repository becomes its `default_repo`. That project becomes the current one, and the top-level `jira`, `repositories`, `custom_fields`, `variables` and `slack_webhook` are removed.

#### Scenario: a first read of an old file

- **WHEN** the file has `jira.project: PROJ`, one repository and no `projects`
- **THEN** the file gets `projects.proj` with that repository as `default_repo`, `proj` is the current project, and the top level has no `jira` or `repositories`

### Requirement: wf config set changes a fixed set of top-level keys

`wf config set <key> <value>` SHALL accept `task_backend` (one of wf's backend types), `git_enabled` and `github_enabled` (true/false, yes/no, y/n or 1/0), `github_token` (saved as `github.token`, and `github_enabled` set to true) and `linear.<path>` (a dotted path under `linear`; `linear.team` is upper-cased). Any other key SHALL change nothing and print "Error: Supported keys are 'git_enabled', 'github_enabled', 'github_token', 'task_backend', and 'linear.<setting>'".

#### Scenario: a nested Linear setting

- **WHEN** `wf config set linear.states.review "Code Review"` is run
- **THEN** the file's `linear.states.review` is "Code Review" and the command prints "Set linear.states.review to Code Review"

#### Scenario: a value that is not a yes or a no

- **WHEN** `wf config set git_enabled maybe` is run
- **THEN** nothing is saved and the command prints "Error: Value must be true/false, yes/no, y/n, or 1/0"

#### Scenario: a backend wf does not have

- **WHEN** `wf config set task_backend trello` is run
- **THEN** nothing is saved and the command prints "Error: task_backend must be one of: jira, linear, markdown"

### Requirement: wf config show prints the main settings

`wf config show` SHALL print the top-level task backend (`jira` when not set) with its Jira URL and project or its Linear key state and team, `Git enabled` and `GitHub enabled` (both true when not set), whether a GitHub token is in the config and in the environment, and the repositories in effect with their base branches. It SHALL NOT print a token.

#### Scenario: a Linear config

- **WHEN** the top level has `task_backend: linear` and `linear.team: ENG`, and a Linear key is stored
- **THEN** the output holds "Task backend: linear", "Linear API key: ✅" and "Linear team: ENG"

### Requirement: wf config repo-add adds a repository at the top level

`wf config repo-add <path>` SHALL refuse a path that does not exist, a folder in no git repository and a repository with no local branch. Else it SHALL write the path, made absolute, under the top-level `repositories` with a `base_branch`: the one given with `--base-branch`, else the first of `main`, `master`, `develop`, `dev`, `development` among its local branches, else the first local branch by name. A base branch the repository lacks SHALL be saved only after the person answers yes.

#### Scenario: a repository with a master branch

- **WHEN** `wf config repo-add` is run on a folder whose only branch is `master`
- **THEN** the top-level `repositories` gets the folder's absolute path with `base_branch: master`

### Requirement: wf config repo-add clones a GitHub URL first

When the argument of `wf config repo-add` is a GitHub URL, wf SHALL say where it would clone the repository (under `--clone-dir`, else under the user's code folder) and ask "Clone this repository?". On yes it SHALL clone it and add the clone as a repository; on no, or when the clone fails, it SHALL add nothing.

#### Scenario: an answer of no

- **WHEN** `wf config repo-add` is given a GitHub URL and the person answers "n"
- **THEN** nothing is cloned and the config is unchanged

### Requirement: The repository commands of wf config list and inspect

`wf config repo-list` SHALL print the top-level repositories and those of the project in effect, each as "<path> (base: <branch>)", or "No repositories configured". `wf config repo-discover [--code-dir <folder>]` SHALL list the git repositories directly under the folder (default `~/code`) with a likely main branch and a branch count. `wf config repo-branches <path> [--search <text>]` SHALL list the repository's branches, marking the five standard names "(standard)".

#### Scenario: a project's repository

- **WHEN** the project in effect has one repository with `base_branch: stage`
- **THEN** `wf config repo-list` prints the project's name and "<path> (base: stage)"

### Requirement: The Jira token in the Keychain wins over the one in the file

wf SHALL use the Jira API token stored in the system Keychain (service `workflow.jira`, account `api_token`) when there is one, and else `jira.token` from the file. `wf config config-set-jira-token <token>` SHALL store it there, `wf config config-delete-jira-token` SHALL remove it, and `wf config config-migrate-jira-token` SHALL copy `jira.token` into the Keychain and then delete it from the file, or say "No token found in config".

#### Scenario: a token in both places

- **WHEN** the Keychain holds a Jira token and the file has another under `jira.token`
- **THEN** the Keychain's token is used

### Requirement: The Linear key comes from the environment, then the Keychain, then the file

wf SHALL take the Linear API key from the environment variable `LINEAR_API_KEY`, else from the Keychain (service `workflow.linear`, account `api_key`), else from `linear.api_key` at the top level of the file.

#### Scenario: a key exported in the shell

- **WHEN** `LINEAR_API_KEY` is set and the Keychain holds another key
- **THEN** the exported key is used

### Requirement: The Linear key commands store, remove and move the key

`wf config linear-token [<key>]` SHALL store a key in the Keychain, asking for it without echo when none is given, and then try it against Linear and print the account and its teams; a key that cannot be checked stays stored, with a warning. `wf config linear-token-delete` SHALL remove the key from the Keychain. `wf config linear-migrate-token` SHALL move `linear.api_key` from the file into the Keychain, or say "No API key found in config".

#### Scenario: a key left in the file

- **WHEN** the file has `linear.api_key` and `wf config linear-migrate-token` is run on a machine whose Keychain works
- **THEN** the key is in the Keychain, the file no longer has `linear.api_key`, and the command prints "API key migrated to Keychain successfully"

### Requirement: git and GitHub are switched at the top level of the file

wf SHALL treat git as enabled unless the top-level `git_enabled` is false. It SHALL treat GitHub as enabled only when the top-level `github_enabled` is not false and a token is present, in the environment variable `GITHUB_TOKEN` or in `github.token`.

#### Scenario: no token

- **WHEN** `github_enabled` is true, `GITHUB_TOKEN` is not set and the file has no `github.token`
- **THEN** GitHub counts as not enabled

# claude-accounts: sources

## Code

- `workflow/claude_accounts.py`: the mapping from a project to a config folder (`config_dir_for_project`, `set_config_dir`, `default_dir_for`, `CONFIG_KEY`), setting the variable for a launch (`apply`, `ENV_VAR`), the "logged in" test (`is_logged_in`) and the export line (`shell_export`).
- `workflow/cli_auth.py`: the `wf auth` commands: `status`, `set`, `login` and `env`, with their messages and exit codes.
- `workflow/cli.py`: mounts `wf auth`; `wf ai` uses the account's folder when it checks a resume; `wf cd` adds the export line to the shell it opens.
- `workflow/session.py`: where a Claude launch gets the account (`apply_claude_env`), which `wf ai`, agent jobs and served Claude terminals all call.
- `workflow/project_ask.py`: the Claude login asked for when a new project is made from `wf ai` (`_ask_new`, `accounts`).

## Tests

- `tests/test_claude_accounts.py`: reading the mapping, the tilde, setting the variable and making the folder, a variable already set, no mapping, the export line, saving and clearing the mapping, an unknown project, the "logged in" test, the default folder.
- `tests/test_project_ask.py`: a new project given another project's login or one of its own.

## Related specs

- `sessions/ai-session-launch`: `wf ai`, which starts sessions under the project's account, checks a resume against the account's folder, and makes new projects with a login.
- `sessions/ai-instructions-and-skills`: `wf skill install`, which links skills into every account's `skills` folder.
- `branches/workspace-cd`: `wf cd`, which adds `export CLAUDE_CONFIG_DIR=<folder>` to the shell it opens for a project's repository.
- `terminals/remote-terminal`: a served Claude terminal, which gets its project's account and drops the serving process's own `CLAUDE_CONFIG_DIR`.
- `runner/agent-service`: the service environment, which carries the installing shell's `CLAUDE_CONFIG_DIR`.
- `runner/agent-job-runner`: agent jobs, whose Claude run gets its project's account the same way.
- `memory/memory-ladder`: the accounts the summarizer tries, in order.
- `memory/conversation-capture`: the config folders searched for a conversation's transcript.
- `tools/ssh-sessions`: installing an MCP server into every account's folder.
- `setup/install-and-config`: `~/.wf/config.yaml` and the `projects` section.

## Requirements with no test

- A CLAUDE_CONFIG_DIR already set is kept when a session is prepared: that `wf auth login` sets it regardless.
- wf auth status lists each project's account.
- wf auth set points a project at a folder: the command's messages, the hint and the exit code; the tests call the functions under it.
- wf auth set --clear removes the mapping: the message.
- wf auth login opens Claude Code on a project's account.
- wf auth login drops credentials that would outrank the login.
- wf auth login says how it ended.
- wf auth env prints the line that switches a shell: the `unset` line; the test covers the export line only.

## Open questions

- `wf auth login <name>` for a name that is no project and has no mapping raises "Project '<name>' not found" from the code that saves the mapping, and the command does not catch it, so the person sees a traceback. `wf auth set` catches the same error and prints it. Should `login` do the same?
- A comment in `workflow/claude_accounts.py` names a command `wf auth setup`. There is none: the folder is chosen by `wf auth set` and `wf auth login`. Was a `setup` command meant?
- The export line is printed without quoting, so a folder with a space in its path breaks `eval "$(wf auth env)"` and the line `wf cd` adds. Should the folder be quoted?
- `wf auth set <project> <folder> --clear` clears the mapping and ignores the folder without a word. Should the two together be refused?

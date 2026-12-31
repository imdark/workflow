# aliases-hooks-variables: sources

## Code

- `workflow/aliases.py`: the alias file, picking the command for the current folder (`resolve_alias`), filling in placeholders (`_substitute_variables`, `_find_repo_root`) and running (`execute_alias`), all in `AliasManager`.
- `workflow/hooks.py`: the hook file, matching (`find_triggered_hooks`), running a hook and its chain (`execute_hook`, `_execute_command`, `_evaluate_condition`, `execute_triggered_hooks`) and the shell commands for `wf cd` (`get_shell_commands`), all in `HookManager`.
- `workflow/variables.py`: resolving text (`resolve_variables`, `get_variable_value`), the kinds of variable (`_resolve_variable`, `_run_command`, `_resolve_by_type`, `_resolve_builtin_variable`) and the cache (`_get_cached_value`, `_cache_variable`, `clear_cache`), all in `VariableResolver`.
- `workflow/cli.py`: the `wf alias`, `wf hook` and `wf variables` command groups, `wf exec-cmd`, `wf default-command-handler`, the alias check that runs before the commands when wf is started as a module, and the call from `wf cd` to the hooks' shell commands.
- `workflow/config.py`: the default variables `wf init` adds (`add_default_variables`).
- `wf`: the launcher, which starts wf as a module and so reaches the alias check.

## Tests

None.

## Related specs

- `setup/install-and-config`: `~/.wf/config.yaml`, the default variables `wf init` adds, and which top-level keys a project sees.
- `tasks/jira-custom-fields`: field defaults, the main user of `{name}` placeholders, and the active sprint.
- `tasks/task-backends`: the backend a typed variable asks for the active sprint.
- `branches/workspace-cd`: `wf cd`, which runs the hooks' shell commands.
- `tools/wf-tools-mcp`: the tools that list, add, remove and run a hook.
- `setup/monitors-and-actions`: the `alias` action type, which is a list of actions and not one of these aliases.

## Requirements with no test

- Aliases are saved by name in ~/.wf/aliases.yaml: no test.
- An alias can have another command for one repository or file pattern: no test.
- wf alias add-complex saves several lines as one alias: no test.
- wf alias list-aliases and edit show and open the file: no test.
- The repository's command wins in that repository: no test.
- A per-file command runs in every folder: no test.
- Placeholders in an alias are filled in before it runs: no test.
- An alias runs through the shell in the current folder, with the arguments added: no test.
- wf alias run-alias runs an alias and exits with its code: no test.
- Through the launcher, an alias's name works as a wf command: no test.
- wf exec-cmd runs an alias or a shell command and then its hooks: no test.
- Hooks are saved by name in ~/.wf/hooks.yaml: no test.
- wf hook lists, removes and tests hooks: no test.
- A hook is triggered when its trigger and the command contain one another: no test.
- A hook's action runs through the shell with the command's output: no test.
- A hook with an unmet condition is skipped: no test.
- A hook hands over to its success or fail hook: no test.
- wf hook run-hook runs one hook by hand: no test.
- A hook's shell command replaces what wf cd runs after changing folder: no test.
- Text can hold {name} placeholders that wf fills in: no test.
- A configured variable takes its value from a command, a fixed value or a type: no test.
- Typed variables read the active sprint from the task backend: no test.
- Four names are built in: no test.
- Values of configured variables are cached: no test.
- wf variables add and remove manage the top-level variables: no test.
- wf variables list shows each variable with its current value: no test.
- wf variables test, resolve and cache try variables out: no test.

## Open questions

- The help of `wf alias add` and the header of `wf alias list-aliases` name `%REPO_ROOT%`, `%PWD%` and `%HOME%`. With a config that can be read, only the `{REPO_ROOT}` form is replaced; the `%...%` form is replaced only when the config cannot be read. Which form is meant?
- A per-file command (`context.files`) runs in every folder: the code tests the pattern in a way that is always true. The help of `wf alias add --file` calls it a "File pattern-specific command", so a command only where the pattern matches was meant.
- The prompt of `wf alias add-complex` says "press Ctrl+D or type 'EOF' on a new line to finish". Ctrl+D aborts the command and saves nothing; only a line `EOF` finishes.
- Because any `{name}` with a value is replaced, a shell `${HOME}` or `${PWD}` in an alias becomes `$` followed by the path. Is that wanted?
- In a git worktree `{REPO_ROOT}` is the worktree's git folder, not its root. Is that wanted?
- Arguments are added to an alias unquoted, so an argument with a space is split by the shell. Should they be quoted?
- `wf <alias>` works only when wf is started as a module, as the launcher does. The package's `wf` entry point in `pyproject.toml` skips that check, so there an alias's name is an unknown command. Should the entry point check too?
- A hook whose trigger is a wf command, such as `wf start` (the example in the wf-tools `add_hook` tool), does not run when that command runs: hooks run only after `wf exec-cmd`, by `wf hook run-hook`, or by the wf-tools tool. Only `shell_cmd` hooks for `wf cd` are tied to a wf command. Were hooks on wf's own commands meant?
- `wf exec-cmd` captures a shell command's output for the hooks and does not print it. Should it print it?
- A success or fail chain that leads back to an earlier hook has no guard and does not end. Should a chain be cut?
- `shell_cmd`, `folder` and `environment` can be set only by editing `~/.wf/hooks.yaml`; `wf hook add-hook` has no option for them. Its refusal message names `wf hook remove`, but the command is `wf hook remove-hook`.
- The defaults `wf init` adds for `current_time`, `current_date` and `username` are fixed values that are their own placeholder text, and a configured variable wins over the built-in, so with them `{username}` stays `{username}`. The comments beside them say the built-in was meant to fill them in.
- `wf variables` reads and writes the top-level `variables`, while field defaults are resolved with the settings of the project in effect, which do not include the top-level `variables`. Should `wf variables` write to the project?
- Saving a cached value rewrites all of `~/.wf/state.yaml` from the copy read when the command started, so a change another wf process made meanwhile can be lost. Is a merge or a lock wanted?

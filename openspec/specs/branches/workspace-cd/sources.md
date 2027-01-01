# workspace-cd: sources

## Code

- `workflow/cli.py`: the `cd` command (listing, matching, the command sent to the Terminal tab, the messages, `--no-desktop`) and its tab completion (`autocomplete_repos`).
- `workflow/desktop.py`: the desktop setup: reading and merging it (`resolve`, `_merge`, `normalize_entry`), finding a repository by name (`find_repo`), editing the config (`set_entry`, `remove_entry`, `set_focus`), the named positions (`POSITIONS`), frames and screens (`frame_for`, `screens`, `needs_screens`), the launch command (`launch_command`), the placing script (`layout_script`, `WINDOW_TIMEOUT`, `LOG_PATH`), applying it (`apply`) and reading a window (`capture`).
- `workflow/cli_desktop.py`: the `wf desktop` commands `show`, `add`, `remove`, `focus`, `capture`, `apply` and `screens`, how they pick their target (`_target`), and the lines printed after an apply (`report`).
- `workflow/hooks.py`: the shell commands of hooks triggered by `wf cd` (`get_shell_commands`).
- `workflow/claude_accounts.py`: the export line for the project's Claude config folder (`shell_export`).
- `CD_COMMAND_DOCUMENTATION.md`: the user's guide to `wf cd` and the desktop setup; its first half describes an older `wf cd`.

## Tests

- `tests/test_desktop.py`: merging project and repository setups, `inherit: false`, finding a repository, the frames of named positions and screens, bounds, bad geometry, the launch command, the placing script, applying a setup, an app that will not open, no setup, another system, and editing the config.

## Related specs

- `sessions/claude-accounts`: the Claude config folder per project that the export line points at.
- `setup/aliases-hooks-variables`: hooks, their triggers and their shell commands.
- `tasks/project-resolution`: the current project, which `wf cd` reads and does not change.
- `setup/install-and-config`: the `projects` section of `~/.wf/config.yaml` that holds repositories and their `desktop` settings.
- `branches/task-start`: `wf start` and `wf switch`, which also send a `cd` to the Terminal tab.

## Requirements with no test

- wf cd without a name lists every project's repositories.
- A repository is found by its folder name, then by part of it: the `wf cd` command itself (the tests cover the same matching for `wf desktop --repo`).
- wf cd makes the terminal's tab change folder.
- A repository whose folder is gone is reported, not entered.
- wf cd switches the shell to the project's Claude account.
- Hooks on wf cd put their shell commands in the tab.
- Tab completion offers repository folder names.
- wf cd applies the desktop setup unless told not to.
- Windows are placed in the background, and the focus app comes last: the detached run and the log file.
- Without a setup, or off macOS, nothing is opened: screen sizes that cannot be read.
- What the desktop setup did is printed.
- wf desktop commands act on a project or one of its repositories: the three exits.
- wf desktop add saves an app entry: the command's flags and exits (the tests cover saving an entry).
- wf desktop remove and focus edit the saved setup: the messages and exits.
- wf desktop capture records where windows are now.
- wf desktop without a command prints its help.
- wf desktop show, apply and screens look without editing.

## Open questions

- `wf cd` fails with an error, whatever its argument, when any project has a repository whose settings are empty (a path with nothing under it in the config), because it copies each repository's settings as a mapping. `wf desktop` handles such an entry. Should `wf cd` treat it as a repository with no settings?

- `CD_COMMAND_DOCUMENTATION.md`, the `wfcd` and `wfcd_final` scripts, `wf_cd_function.zsh` and the wrapper that `install_completion.sh` adds to the shell all expect `wf cd <repo>` to print the repository's path alone, for a shell function to `cd` into. The command prints "Changed to: <path> (project: ...)" and drives the Terminal app instead, so those wrappers get no folder back. Should the wrappers and the first half of the guide go?
- `wf cd` only works in the macOS Terminal app: it sends the command to the selected tab of window 1 and does not check that this is the tab it was run from, or that the terminal is Terminal at all. In another terminal it prints "Changed to" and nothing changes. Is another way in wanted?
- The guide says `wf cd` uses the repositories added with `wf config repo-add`. The command reads only the repositories of projects; a repository in the global `repositories` setting is not listed and cannot be entered.
- `wf cd` with no name fails with an error when a current project is set and that project has no repositories, because the listing looks the current project up among the projects that have some.
- A hook counts as triggered by `wf cd` when its trigger is contained in "wf cd" or contains it, so a hook with an empty trigger, or one for `wf`, also runs here. Is that meant?
- `wf desktop capture` prints "Saved to <target>" even when no window could be read. Should it say so only when something was saved?
- `wf desktop capture --repo <name>` with no app named reads every app of the merged setup and saves each into the repository's own entries, so the project's apps are copied down to the repository. Is that meant?

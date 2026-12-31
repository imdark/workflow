# side-session: sources

## Code

- `workflow/side.py`: the fork command (`fork_command`), asking Gale (`gale_fork`), finding the terminal (`detect_terminal`, `terminal_of`, `tty_of`), the tmux command and the two AppleScripts (`tmux_command`, `iterm_script`, `terminal_script`), and the order they are tried in (`open_side`).
- `workflow/cli.py`: the `wf side` command (`side`): its options, the session id and process id it reads, its messages and exit codes.
- `claude/skills/side/hooks/register.ts`: the `/side` mod: registering the command and running `wf side`.
- `claude/skills/side/hooks/hooks.json`: names the mod's module.
- `claude/skills/side/.claude-plugin/plugin.json`: the mod's name, version and description.
- `workflow/gale_mcp.py`: the call to a Gale through NotesGraph (`GaleLink.call`).
- `workflow/ai_sessions.py`: this machine's key, sent to Gale (`local_device_key`).

## Tests

- `tests/test_side.py`: the fork command, finding the terminal from the environment and the process tree, both AppleScripts, tmux, Gale first and the fall back, a named terminal, failures.
- `claude/skills/side/hooks/register.test.ts`: the mod: the command registered as immediate, `wf side` run with the hook environment, the display-only result, the Accessibility hint.

## Related specs

- `sessions/ai-instructions-and-skills`: `wf skill install`, which links the `side` mod into each Claude account's skills folder.
- `tools/gale-control`: how wf reaches a Gale editor through NotesGraph.
- `terminals/remote-terminal`: a terminal session that forks a conversation (`fork.<id>`), the other way a fork is started.
- `sessions/ai-session-sharing`: the machine's key.
- `sessions/claude-accounts`: the Claude config folder a conversation is kept under.
- `gale: platform/remote-control`: the editor's `fork` call and the session tab it opens.

## Requirements with no test

- wf side forks the conversation it is run from: the command itself (`--session`, `CLAUDE_CODE_SESSION_ID`, `--cwd`, the message and the exit code); the tests call the function under it.
- An open Gale takes the fork first: the content of the `fork` call (`device`, `harness`).
- The terminal is found from the environment, then from the process tree: the limit of 32 processes, and the stop at process 1.
- A terminal that cannot be told is an error that names the choices: `TERM_PROGRAM`'s value and Gale's reason in the message, and a `--terminal` value wf does not know.
- In iTerm2 the fork opens in a new tab of the session's window: running the script; only its text is tested.
- In Terminal the fork opens in a new tab made with a keystroke: the 0.3 second wait.
- A failure to open the tab is reported with the terminal's own words: the command's exit code and "<terminal> failed".
- Success is one line that says where the fork went.
- The mod shows what went wrong and how to fix a missing permission: "Fork opened.", "wf side exited <code>" and "couldn't run wf side".

## Open questions

- In a terminal the fork runs a bare `claude`, not `wf ai`. In tmux the new window does not inherit the session's environment, so it has neither the project's `CLAUDE_CONFIG_DIR` nor the capture proxy unless the tmux server already had them, and a conversation kept under a project's account may not be found. In Terminal and iTerm2 the command is typed into a shell, where the `claude` alias may apply. Whether the fork should go through `wf ai` is undecided.
- The mod's description in `plugin.json` says the fork goes to "a new terminal tab". The code tries Gale first, as the command's own description in `register.ts` says.
- `--terminal` with a word wf does not know ends with the "couldn't tell which terminal this is" error, which also says "no Gale took it" although Gale was not asked. Should such a value be refused by name?

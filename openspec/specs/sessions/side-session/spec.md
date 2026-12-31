# side-session Specification

## Purpose
`wf side` forks the running Claude conversation into a new tab and switches to it, so a side question can be followed without disturbing the main session. The fork is a new session that starts from the current transcript; the original is left as it was. The tab opens in a Gale editor when one is open, else next to the session's own tab in tmux, iTerm2 or Terminal. A Claude Code mod, `/side`, runs the command from inside a session without a model turn.

## Requirements

### Requirement: wf side forks the conversation it is run from

`wf side` SHALL fork the conversation named by `--session` (`-s`), else by `CLAUDE_CODE_SESSION_ID`. With neither it SHALL print "No session to fork: run this from Claude Code or pass --session" on standard error and exit 1. The new tab's folder SHALL be `--cwd`, else the current folder, with `~` expanded.

#### Scenario: outside Claude Code with no session named

- **WHEN** `wf side` is run with no `--session` and no `CLAUDE_CODE_SESSION_ID`
- **THEN** it prints that there is no session to fork and exits 1

### Requirement: The fork resumes the conversation as a new session

In a terminal, the new tab SHALL run `cd <folder> && claude --resume <session id> --fork-session`, with the folder and the id quoted for the shell.

#### Scenario: a folder with a space

- **WHEN** the session is `abc-123` and the folder is `/tmp/my dir`
- **THEN** the command is `cd '/tmp/my dir' && claude --resume abc-123 --fork-session`

### Requirement: An open Gale takes the fork first

When `--terminal` (`-t`) is not given or is `gale`, `wf side` SHALL first ask the Gale editor open on the workspace to open the fork as a session tab: a `fork` call with `conversation` (the session id), `device` (this machine's key), `cwd` and `harness` `claude`. When Gale takes it, nothing SHALL be opened in a terminal. When no Gale answers or it refuses, `wf side` SHALL go on to the terminal, unless `--terminal gale` was given, which SHALL fail with "Gale: <reason>".

#### Scenario: a Gale is open

- **WHEN** `wf side` runs for session `abc` in `/repo` and a Gale named `laptop` takes the fork
- **THEN** Gale is asked once with `abc` and `/repo`, no terminal command is run, and the fork went to "gale (laptop)"

#### Scenario: no Gale, inside tmux

- **WHEN** no Gale is open and `TMUX` is set
- **THEN** the fork opens in a new tmux window

#### Scenario: Gale asked for by name and not there

- **WHEN** the command is `wf side --terminal gale` and no Gale is open
- **THEN** it fails with "Gale: No Gale is open in this workspace"

### Requirement: A terminal named on the command line skips Gale

With `--terminal tmux`, `--terminal iterm` or `--terminal terminal`, `wf side` SHALL open the fork there and SHALL NOT ask Gale.

#### Scenario: tmux by name

- **WHEN** the command is `wf side --terminal tmux` while a Gale is open
- **THEN** Gale is not asked and the fork opens in tmux

### Requirement: The terminal is found from the environment, then from the process tree

With no terminal named, `wf side` SHALL take `tmux` when `TMUX` is set, `iterm` when `TERM_PROGRAM` is `iTerm.app` and `terminal` when it is `Apple_Terminal`. Otherwise it SHALL start at the process in `CLAUDE_PID` (else its own parent) and go up from parent to parent, looking at no more than 32 processes, and take the first whose program's file name is `Terminal`, `iTerm2` or starts with `tmux`. It SHALL stop with none at process 1 or at a process `ps` does not know.

#### Scenario: from the environment

- **WHEN** the environment has `TMUX` set; or `TERM_PROGRAM` `iTerm.app`; or `Apple_Terminal`; or `vscode`; or neither variable
- **THEN** the terminal is `tmux`, `iterm`, `terminal`, none and none

#### Scenario: from the process tree

- **WHEN** neither variable is set and process 42 runs under a shell, under `login`, under Terminal's own program
- **THEN** the terminal is `terminal` and the tab is opened with `osascript`

#### Scenario: a process that is not there

- **WHEN** `ps` knows nothing of process 42
- **THEN** no terminal is found

### Requirement: A terminal that cannot be told is an error that names the choices

When no Gale took the fork and the terminal is not one of `tmux`, `iterm` or `terminal`, `wf side` SHALL print on standard error, and exit 1, a message that says it could not tell which terminal this is, gives `TERM_PROGRAM`'s value and, when Gale was asked, Gale's reason, and says to pass `--terminal (tmux, iterm, terminal, gale)`. A `--terminal` value that is none of those four SHALL end the same way, without Gale being asked.

#### Scenario: inside an editor's terminal

- **WHEN** `TERM_PROGRAM` is `vscode`, `TMUX` is not set and no parent is a known terminal
- **THEN** the error names `--terminal`

#### Scenario: a terminal wf does not know

- **WHEN** the command is `wf side --terminal kitty`
- **THEN** Gale is not asked, and the command exits 1 with the message that it could not tell which terminal this is

### Requirement: In tmux the fork opens in a window right after the current one

For `tmux`, `wf side` SHALL run `tmux new-window -a -c <folder> <fork command>`.

#### Scenario: session abc in /repo

- **WHEN** the terminal is `tmux`, the session `abc` and the folder `/repo`
- **THEN** the command run is `tmux new-window -a -c /repo "cd /repo && claude --resume abc --fork-session"`

### Requirement: In iTerm2 the fork opens in a new tab of the session's window

For `iterm`, `wf side` SHALL run an AppleScript through `osascript -` that activates iTerm2, creates a tab with the default profile and writes the fork command into it. The tab SHALL be made in the window that holds the terminal device of the process in `CLAUDE_PID`, else in the current window.

#### Scenario: the session's tty is known

- **WHEN** the script is made for the device `/dev/ttys002`
- **THEN** it picks the window whose session has that tty, holds "create tab with default profile" and writes the command

### Requirement: In Terminal the fork opens in a new tab made with a keystroke

For `terminal`, `wf side` SHALL run an AppleScript through `osascript -` that activates Terminal, brings forward the window and tab holding the terminal device of the process in `CLAUDE_PID` when it is known, sends Command-T through System Events, waits 0.3 seconds, and runs the fork command in the selected tab of the front window. A window that has no tabs SHALL be skipped. The command SHALL be quoted for AppleScript.

#### Scenario: the session's tab is found

- **WHEN** the terminal is `terminal` and `CLAUDE_PID` is 42, whose terminal device is `ttys001`
- **THEN** the device is read with `ps -o tty= -p 42` and the script names `/dev/ttys001`

#### Scenario: a command with quotes

- **WHEN** the command is `cd "/x" && claude`
- **THEN** the script holds `do script "cd \"/x\" && claude" in selected tab of front window` and `keystroke "t" using command down`

#### Scenario: no tty known

- **WHEN** no process id is given
- **THEN** the script has no tty test and uses the front window

### Requirement: A failure to open the tab is reported with the terminal's own words

When the tmux or `osascript` command exits non-zero, `wf side` SHALL print its error output (else its output, else "<terminal> failed") on standard error and exit 1.

#### Scenario: Terminal may not send keystrokes

- **WHEN** `osascript` exits 1 with "not allowed assistive access"
- **THEN** the error holds "assistive access"

### Requirement: Success is one line that says where the fork went

On success `wf side` SHALL print "Forked <first 8 characters of the session id> into a new <where> tab", where `<where>` is `tmux`, `iterm`, `terminal` or `gale (<the Gale's name>)`.

#### Scenario: a fork into tmux

- **WHEN** session `abc12345` is forked into tmux
- **THEN** the line is "Forked abc12345 into a new tmux tab"

### Requirement: The side mod adds a slash command that needs no model turn

The `side` mod SHALL register a Claude Code command named `side` at session start, marked immediate so that it runs while a turn is still streaming. Running it SHALL run `wf side` with the session's hook environment, which carries `CLAUDE_CODE_SESSION_ID` and `CLAUDE_PID`, and SHALL show the result to the person only, not to the model.

#### Scenario: registered at session start

- **WHEN** a session starts with the mod loaded
- **THEN** one command is registered, named `side` and immediate

#### Scenario: run from a session

- **WHEN** `/side` is run and `wf side` prints "Forked abc12345 into a new tmux tab" and exits 0
- **THEN** `wf side` was run once with the hook environment, and that line is shown as display-only text

### Requirement: The mod shows what went wrong and how to fix a missing permission

When `wf side` exits non-zero, the mod SHALL show its error output (else its output, else "wf side exited <code>"). When that text mentions "keystroke" or "assistive" in any letter case, it SHALL add the line "Terminal needs Accessibility permission: System Settings → Privacy & Security → Accessibility.". When `wf side` exits 0 with no output it SHALL show "Fork opened.". When `wf side` cannot be run it SHALL show "couldn't run wf side: <error>".

#### Scenario: keystrokes not allowed

- **WHEN** `wf side` exits 1 with "System Events got an error: not allowed to send keystrokes"
- **THEN** the text shown holds that error and "Accessibility"

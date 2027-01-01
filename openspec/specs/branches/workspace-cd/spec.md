# workspace-cd Specification

## Purpose
`wf cd <repo>` takes the terminal to a configured repository of any project, switches the shell to that project's Claude account, and sets up the desktop for the work: it opens the apps the project or the repository lists and puts their windows where the config says. `wf desktop` edits and tries that setup. The window work is for macOS only.

## Requirements

### Requirement: wf cd without a name lists every project's repositories

`wf cd` with no argument SHALL list the repositories of every project in the wf config, grouped by project with the current project first and marked "(current)". Each line SHALL read `<n>. <folder name> (<path>) [base: <base_branch>]`, numbered across all projects, with `main` shown when the repository has no `base_branch`. With no project it SHALL print "No projects configured.", and with no repository in any project "No repositories configured in any project.".

#### Scenario: two projects

- **WHEN** `wf cd` runs with the current project `work` holding `api` and another project holding `blog`
- **THEN** `work (current)` comes first with `1. api`, and `blog` is numbered `2` under its own project

### Requirement: A repository is found by its folder name, then by part of it

`wf cd <name>` SHALL pick the repository whose folder name equals the name, from any project; when there is none, the first repository whose folder name contains the name, ignoring letter case. With no match it SHALL print "No repository found matching '<name>'" and the repositories of each project, and change nothing.

#### Scenario: an exact name and a partial one

- **WHEN** the projects hold `/code/api`, `/code/web` and `/code/blog`, and the name is `api`, and then `blo`
- **THEN** the first picks `/code/api` and the second `/code/blog`

#### Scenario: no repository matches

- **WHEN** the name is `missing`
- **THEN** wf prints "No repository found matching 'missing'" and the list of repositories

### Requirement: wf cd makes the terminal's tab change folder

For a repository that exists on disk, wf cd SHALL tell the selected tab of the front window of the macOS Terminal app to run `cd '<path>'`, then `clear` and `echo 'Changed to: <path>'`. It SHALL print "Changed to: <path> (project: <project>)", adding " - not current project" when the repository's project is not the current one. It SHALL NOT change the current project.

#### Scenario: a repository of another project

- **WHEN** `wf cd blog` runs while `work` is the current project and `blog` belongs to `personal`
- **THEN** the tab is sent `cd '<blog's path>'`, wf prints "Changed to: <path> (project: personal) - not current project", and `work` is still the current project

### Requirement: A repository whose folder is gone is reported, not entered

When the matched repository's path does not exist, wf cd SHALL print "Repository path does not exist: <path>" and "Re-add it with an absolute path: wf project add-repo <project> <path>", and SHALL send nothing to the terminal and open no apps.

#### Scenario: the folder was moved

- **WHEN** `wf cd api` runs and the configured path of `api` is not on disk
- **THEN** wf prints "Repository path does not exist:" with the path and how to re-add it

### Requirement: wf cd switches the shell to the project's Claude account

When the repository's project has a Claude config folder set, wf cd SHALL add `export CLAUDE_CONFIG_DIR=<folder>` to what it sends the tab, after the `cd`, so that a bare `claude` run there signs in as that project's account.

#### Scenario: the project has its own account

- **WHEN** `wf cd api` runs and the project `work` has a Claude config folder
- **THEN** the tab is sent `cd '<path>' && export CLAUDE_CONFIG_DIR=<that folder>` before the rest

### Requirement: Hooks on wf cd put their shell commands in the tab

When hooks triggered by `wf cd` have a shell command (`shell_cmd`), wf cd SHALL send those commands to the tab in place of `clear` and the echo, joined with `&&` after the `cd`. In each command `repo_path`, `repo_name` and `project` SHALL be filled in where written as `${name}` or `$name`. A hook with a `folder` filter SHALL be used only when the repository's folder name contains that text, letter case included.

#### Scenario: a hook for one repository

- **WHEN** a hook triggered by `wf cd` has `folder: api` and a shell command, and `wf cd web` runs
- **THEN** the hook's command is not sent, and the tab gets `clear` and the echo

#### Scenario: a hook's command with the repository's name

- **WHEN** a hook triggered by `wf cd` has the shell command `echo ${repo_name} in $project`, and `wf cd api` runs for the project `work`
- **THEN** the tab is sent `cd '<path>' && echo api in work`, with no `clear`

### Requirement: Tab completion offers repository folder names

Completing the argument of wf cd SHALL offer the folder names of every project's repositories that start with what was typed, ignoring letter case, the current project's first, each described by its project, and each name once.

#### Scenario: completing a prefix

- **WHEN** `wf cd a` is completed and the projects hold `api`, `web` and `blog`
- **THEN** `api` is offered, described by its project

### Requirement: wf cd applies the desktop setup unless told not to

After changing folder, wf cd SHALL launch the apps and place the windows that the desktop setup of the repository and its project lists. With `--no-desktop` it SHALL skip this. A failure in the desktop setup SHALL be printed as "Desktop setup failed: <reason>" and SHALL NOT undo the change of folder.

#### Scenario: change folder only

- **WHEN** `wf cd api --no-desktop` runs and `api` has apps configured
- **THEN** the tab changes folder and no app is launched

### Requirement: A repository's desktop setup is laid over its project's

The setup SHALL come from `desktop` under the project and `desktop` under the repository in the wf config, each with `apps` and an optional `focus`. An app entry SHALL be a name or a mapping with `app`. The repository's apps SHALL be added after the project's; an app listed at both levels, compared without letter case, SHALL take the repository's entry in the project's place; and the repository's `focus` SHALL win. An entry with no `app` SHALL be an error.

#### Scenario: a repository without its own setup

- **WHEN** the project lists Slack and Visual Studio Code with `focus: Terminal`, and the repository `/code/web` lists nothing
- **THEN** the setup for `/code/web` is Slack, then Visual Studio Code, with focus Terminal

#### Scenario: a repository overrides one app and adds another

- **WHEN** the project puts Visual Studio Code at `left`, and the repository `/code/api` puts it at `right` and adds Postman
- **THEN** the setup is Slack, Visual Studio Code at `right`, then Postman, with the project's focus

#### Scenario: names differ only in case

- **WHEN** the repository lists `slack` and the project lists `Slack`
- **THEN** the setup holds one entry, `slack`, in Slack's place

### Requirement: inherit false drops the project's setup

When the repository's `desktop` has `inherit: false`, the setup SHALL hold only the repository's apps and only the repository's own `focus`.

#### Scenario: a repository on its own

- **WHEN** the repository's `desktop` is `inherit: false` with the app Simulator, and the project has apps and a focus
- **THEN** the setup is Simulator alone, with no focus

### Requirement: Apps are started with open

Each app SHALL be started with `open -a <app>` followed by its `open` targets, a string or a list, so that an app already running is only brought forward. In each target `{repo_path}`, `{repo_name}` and `{project}` SHALL be filled in, other braces left as they are, and a leading `~` expanded. With `background: true` the command SHALL be `open -g -a <app>`, which leaves the app behind.

#### Scenario: the editor opens the repository

- **WHEN** the entry is Visual Studio Code with `open: "{repo_path}"` and the repository is `/code/api`
- **THEN** the command is `open -a "Visual Studio Code" /code/api`

#### Scenario: a URL with braces, in the background

- **WHEN** the entry is Google Chrome with `open: ["http://x/{id}", "~/notes.md"]` and `background: true`
- **THEN** the command starts `open -g -a "Google Chrome" http://x/{id}` and its last target no longer starts with `~`

### Requirement: A named position is a share of a screen's usable area

`position` SHALL be one of `full`, `left`, `right`, `top`, `bottom`, `top-left`, `top-right`, `bottom-left`, `bottom-right`, `left-third`, `center-third`, `right-third`, `left-two-thirds`, `right-two-thirds` or `center`, where `center` is three quarters of the width and height in the middle. The window's frame SHALL be that share of the visible area, without menu bar and Dock, of the screen numbered `screen`: 1, the default, is the screen with the menu bar.

#### Scenario: halves and thirds of the main screen

- **WHEN** the main screen's usable area is 1440 by 875 at 0,25 and the position is `left`, and then `right-third`
- **THEN** the frames are x 0, y 25, 720 by 875, and x 960, y 25, 480 by 875

#### Scenario: a second screen

- **WHEN** the second screen's area is 1920 by 1080 at 1440,0 and the entry is `bottom-right` with `screen: 2`
- **THEN** the frame is x 2400, y 540, 960 by 540

### Requirement: bounds place a window exactly and win over position

An entry with `bounds: [x, y, width, height]` SHALL have its window put at exactly those values, measured from the top-left of the main screen, whatever its `position` says. An entry with neither `bounds` nor `position` SHALL only be started. Screen sizes SHALL be read only when some entry has a `position` and no `bounds`.

#### Scenario: both are given

- **WHEN** the entry has `position: left` and `bounds: [10, 20, 300, 400]`
- **THEN** the frame is x 10, y 20, 300 by 400

#### Scenario: an app with no place

- **WHEN** the entry is Slack with nothing else
- **THEN** Slack is started and its window is not moved

### Requirement: One app's problem does not stop the others

An entry with an unknown `position`, a `screen` that is not connected, or `bounds` that are not four values SHALL be reported for that app with the reason and SHALL NOT be started. An app that `open` cannot start SHALL be reported with `open`'s message. In both cases the remaining apps SHALL still be started and placed.

#### Scenario: an app that is not installed

- **WHEN** the setup is Slack and Visual Studio Code and `open` answers "Unable to find application named 'Slack'"
- **THEN** Slack is reported with that message and Visual Studio Code is started

#### Scenario: geometry that cannot be used

- **WHEN** an entry has `position: sideways`, or `position: left` with `screen: 3` on one screen, or `bounds: [1, 2, 3]`
- **THEN** that entry is an error

### Requirement: Windows are placed in the background, and the focus app comes last

Windows SHALL be placed by a script that runs detached, so that wf cd returns at once. For each app, found by its bundle identifier, the script SHALL wait up to 20 seconds for the app to run and show a window, then set the position and size of its first window. An app that shows none in time SHALL NOT stop the others; what could not be placed SHALL be appended to `~/.wf/logs/desktop.log`. The `focus` app, when set, SHALL be activated last.

#### Scenario: the script for one window and a focus

- **WHEN** Visual Studio Code is to go at x 0, y 25, 720 by 875, with focus Terminal
- **THEN** the script looks the app up by bundle identifier, sets its window's position to 0, 25 and size to 720, 875, and ends by activating Terminal

#### Scenario: launching and placing together

- **WHEN** the setup for `/code/api` is applied on a 1440 by 875 main screen: Slack, Visual Studio Code at `right`, Postman with bounds
- **THEN** all three are started, Visual Studio Code and Postman are placed by one script, and that script puts Visual Studio Code at x 720, y 25

#### Scenario: a focus and no window to place

- **WHEN** the setup lists Slack with no place and `focus: Terminal`
- **THEN** Slack is started and the script only activates Terminal

#### Scenario: nothing to place and no focus

- **WHEN** the setup lists Slack with no place and no focus
- **THEN** Slack is started and no script is run

### Requirement: Without a setup, or off macOS, nothing is opened

When neither the project nor the repository lists an app or a focus, applying the setup SHALL run nothing and print nothing. On a system that is not macOS it SHALL be skipped with "desktop automation needs macOS", and when the screen sizes cannot be read, with "couldn't read screen sizes: <reason>"; a skipped setup SHALL start no app.

#### Scenario: nothing configured

- **WHEN** the setup of a project and repository with no `desktop` is applied
- **THEN** no command is run

#### Scenario: another system

- **WHEN** a configured setup is applied on Linux
- **THEN** it is skipped

### Requirement: What the desktop setup did is printed

After applying a setup, wf SHALL print "Opened <apps>" for the apps started, "Arranging <apps> (problems go to <log file>)" for those being placed, and "<app>: <reason>" for each that failed. A skipped setup SHALL print only "Desktop setup skipped: <reason>".

#### Scenario: one app failed

- **WHEN** Visual Studio Code was started and placed and Slack could not be started
- **THEN** wf prints an "Opened" line and an "Arranging" line naming Visual Studio Code, and a line "Slack: <open's message>"

### Requirement: wf desktop commands act on a project or one of its repositories

Every `wf desktop` command that takes `--project`/`-p` and `--repo`/`-r` SHALL act on the project's setup, the current project by default, or with `--repo` on that repository's. The repository SHALL be found by its folder name or its configured path, else by part of its folder name. It SHALL exit 1 when no repository matches, when the repository belongs to another project than `--project` names, or when there is neither `--project` nor a current project.

#### Scenario: a repository by name

- **WHEN** `--repo api` is given and the project `work` holds `/code/api`
- **THEN** the command acts on `/code/api` in `work`

#### Scenario: the wrong project

- **WHEN** `--repo api --project personal` is given and `api` belongs to `work`
- **THEN** wf prints "'api' belongs to project 'work', not 'personal'" and exits 1

### Requirement: wf desktop add saves an app entry

`wf desktop add <app>` SHALL save the app in the wf config, replacing an entry of the same name, compared without letter case, or else adding it last. `--open`/`-o` (repeatable), `--position`, `--bounds x,y,width,height`, `--screen` and `--background`/`-g` SHALL set the entry's fields; `--bounds` SHALL win over `--position`, and `--screen` SHALL be kept only with `--position`. Bounds that are not four whole numbers, an unknown position, or an unknown target SHALL exit 1 and save nothing.

#### Scenario: added, then replaced

- **WHEN** Figma is added to `/code/web` at `left`, and then `figma` at `right`
- **THEN** the repository's apps are one entry: `figma` at `right`

#### Scenario: a repository that had no settings

- **WHEN** Obsidian is added to a repository whose config entry is empty
- **THEN** the repository's settings become a `desktop` with that one app

#### Scenario: an unknown target

- **WHEN** an app is added to the project `nope`, or to `/code/missing` in `work`
- **THEN** it is an error and nothing is saved

#### Scenario: bounds with three values

- **WHEN** `wf desktop add Postman --bounds 0,25,1200` runs
- **THEN** wf prints "--bounds takes x,y,width,height, e.g. 0,25,1280,800", exits 1 and saves nothing

#### Scenario: one target to open, then two

- **WHEN** an app is added with one `--open`, and then with two
- **THEN** the first entry's `open` is that one text and the second's is a list of both

### Requirement: wf desktop remove and focus edit the saved setup

`wf desktop remove <app>` SHALL drop the app, matched without letter case, from the project's or repository's own entries, and SHALL print "<app> isn't in the setup for <target>" and exit 1 when it is not there. `wf desktop focus <app>` SHALL save the app to activate last, and `wf desktop focus --clear` SHALL remove it; with neither it SHALL print "Name an app, or pass --clear" and exit 1.

#### Scenario: removing an entry written as a bare name

- **WHEN** `slack` is removed from a project whose apps are the string `Slack` and Visual Studio Code, and then removed again
- **THEN** the first leaves Visual Studio Code alone in the list, and the second finds nothing to remove

#### Scenario: setting and clearing the focus

- **WHEN** the focus of `/code/api` is set to iTerm and then cleared
- **THEN** the repository's `desktop` has `focus: iTerm`, and then no `focus`

### Requirement: wf desktop capture records where windows are now

`wf desktop capture [APP...]` SHALL read the position and size of each named app's first window, or of every app in the target's merged setup when none is named, and save them in the target's own entries as that app's `bounds`, removing its `position` and `screen`. It SHALL print "<app>: x,y,width,height" for each. An app whose window cannot be read SHALL be reported, the others still saved, and the command SHALL exit 1.

#### Scenario: windows arranged by hand

- **WHEN** `wf desktop capture --repo api` runs with Visual Studio Code configured at `left` and its window at 0,25 sized 720 by 875
- **THEN** the entry saved for `api` has `bounds: [0, 25, 720, 875]` and no `position`

#### Scenario: an app with no window

- **WHEN** `wf desktop capture Slack Postman` runs and Slack has no window open
- **THEN** wf prints "Slack: <the reason>", saves Postman's bounds, prints "Saved to <target>" and a hint about the Accessibility permission, and exits 1

#### Scenario: nothing to capture

- **WHEN** `wf desktop capture` runs with no app named and none in the target's setup
- **THEN** wf prints "Nothing configured yet — name the apps to capture." and exits 1

### Requirement: wf desktop without a command prints its help

`wf desktop` with no command SHALL print the list of its commands (`show`, `add`, `remove`, `focus`, `capture`, `apply`, `screens`) and change nothing.

#### Scenario: no command

- **WHEN** `wf desktop` runs with no further argument
- **THEN** the help text with the seven commands is printed

### Requirement: wf desktop show, apply and screens look without editing

`wf desktop show` SHALL print the setup that wf cd would apply to the target, a repository's laid over its project's, or "nothing configured" with how to add an app. `wf desktop apply` SHALL launch and place that setup now, without changing folder. `wf desktop screens` SHALL print each connected screen's usable area as `<n>: <width>x<height> at <x>,<y>`, with "(main)" after the first one's number, and exit 1 when they cannot be read.

#### Scenario: what wf cd will do

- **WHEN** `wf desktop show --repo api` runs
- **THEN** it prints one line per app of the merged setup, with what it opens and where it goes, and the focus

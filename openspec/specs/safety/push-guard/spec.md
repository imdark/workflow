# push-guard Specification

## Purpose
Stops an agent run from pushing files that run by themselves (CI workflows, Claude settings and hooks, MCP servers, editor tasks) before a person has seen them. Such a file runs in CI as soon as it is pushed, or on the next computer that opens the branch, so a run that a web page or an issue talked into adding one would have it running before anyone read the diff. The guard catches a run that was misled, not one built to get out.

## Requirements

### Requirement: Every agent run has the guard on its shell commands

wf SHALL start every agent run with a Claude Code `PreToolUse` hook on `Bash` that runs `python -m workflow.deploy.push_guard <job_dir>/mcp.json` before each command. The hook's timeout SHALL be seven days, and a hook that fails or runs out of time SHALL block the command.

#### Scenario: a run's settings are built

- **WHEN** wf builds the settings for an agent run
- **THEN** its `PreToolUse` hooks include one for `Bash` whose command names `workflow.deploy.push_guard`, with a timeout of at least a day and `onFailure: block`

### Requirement: A command that pushes is recognised from its words

The guard SHALL treat as a push any command line that contains `git push` (with git's own options before `push`, and git named by any path), `wf done`, `task-git.sh push` or `gh pr create`, alone or among other commands joined by `;`, `&&`, `|` or new lines. It SHALL also look inside `sh -c '...'`, `eval`, `$(...)` and backticks. It SHALL read the command's text and SHALL NOT run it.

#### Scenario: plain and nested pushes

- **WHEN** the command is `git push`, `git -C /r push -u origin x`, `cd /r && git push --force`, `bash -c 'git push'`, `wf done --task X-1`, `scripts/task-git.sh push`, `gh pr create --fill` or `echo $(git push)`
- **THEN** it counts as a push

#### Scenario: commands that only mention push

- **WHEN** the command is `git status`, `git log --grep push`, `git commit -m 'push the button'`, `git stash push -m x` or `wf task show X-1`
- **THEN** it does not count as a push and the guard prints nothing

### Requirement: A command line the guard cannot parse is judged by its words

When the command line has an unclosed quote, the guard SHALL treat it as a push from the working folder if its text mentions `git … push`, `wf … done`, `gh … pr … create` or `task-git.sh`, and SHALL count uncommitted files as part of it.

#### Scenario: an unclosed quote before a push

- **WHEN** the command is a `git commit` with a here-document holding an apostrophe, followed by `git push`
- **THEN** it counts as a push

### Requirement: Files that run by themselves are the ones asked about

The guard SHALL count a changed file as one that runs by itself when, ignoring case, any part of its path is `.claude`, its name is `.mcp.json`, `hooks.json` or `.vscode`, it is `.vscode/tasks.json`, or it lies under `.github/workflows/`. A deleted file SHALL count too.

#### Scenario: a workflow file is changed

- **WHEN** a push includes a change to a file under `.github/workflows/`, `.claude/`, or to `.mcp.json`
- **THEN** the person is asked before the push goes ahead

#### Scenario: a name a Mac reads the same way

- **WHEN** a push adds `.Claude/settings.json` or `.MCP.json`
- **THEN** it is asked about as `.claude/settings.json` or `.mcp.json` would be

#### Scenario: a link named .claude

- **WHEN** a push adds a symbolic link named `.claude` that leads to another folder
- **THEN** the person is asked about `.claude`

### Requirement: An ordinary push goes ahead unasked

When no file in the push runs by itself, or the command does not push, or its folder is not inside a git repository, the guard SHALL print nothing and exit 0, which lets the command run.

#### Scenario: a push of source files only

- **WHEN** a run pushes a branch that changes only ordinary source files
- **THEN** nobody is asked and the push goes ahead

#### Scenario: outside a repository

- **WHEN** the command pushes from a folder that is not in a git repository
- **THEN** the guard has nothing to say

### Requirement: A skill's text and pictures are not asked about unless they grant or run something

Under `.claude/skills/`, the guard SHALL NOT ask about files ending `.md`, `.txt`, `.png`, `.jpg`, `.jpeg`, `.gif` or `.webp`, except a `.md` file whose header grants tools or hooks or whose text runs a command with `` !` ``.

#### Scenario: a skill's notes are updated

- **WHEN** a push changes only `.claude/skills/verify/features/agents.md`, plain text, and a `SKILL.md` whose header has only a `name`
- **THEN** nobody is asked

#### Scenario: a skill grants itself tools

- **WHEN** a push changes `.claude/skills/verify/SKILL.md` so that its header has `allowed-tools`
- **THEN** the person is asked, and the question names that file

### Requirement: The push is everything the branch adds to the remote's default branch

The guard SHALL look at the changes from where the branch left `origin/HEAD` (else `origin/main`, else `origin/master`) up to `HEAD` and up to each branch named in the push. With none of those remote branches, every file in the branch SHALL count. A change that came in from the base branch SHALL NOT count as the run's.

#### Scenario: a branch named in the push

- **WHEN** the command is `git push origin other` and `other` changes a workflow file that `HEAD` does not
- **THEN** the person is asked about it

#### Scenario: no remote branch yet

- **WHEN** the repository has no `origin` branch to compare with
- **THEN** every file in the branch counts as part of the push

#### Scenario: the base branch changed a workflow

- **WHEN** the base branch gained a workflow file that the run's branch then merged in
- **THEN** that file is not asked about

### Requirement: Work the same command may commit counts as part of the push

When the command line holds anything besides the push and commands that only read (`cd`, `echo`, `cat`, `grep`, `git status`, `git log`, `gh` and the like), the guard SHALL also count the repository's uncommitted and untracked files. When the push stands alone, files left uncommitted SHALL NOT count.

#### Scenario: commit and push in one command

- **WHEN** an uncommitted workflow file exists and the command is `git add -A && git commit -m x && git push`
- **THEN** the person is asked about the workflow file

#### Scenario: an uncommitted file beside a plain push

- **WHEN** an uncommitted `.mcp.json` exists and the command is `git push 2>&1 | tail -5`
- **THEN** it is not asked about

#### Scenario: wf done commits what is there

- **WHEN** an uncommitted `.mcp.json` exists and the command is `wf done --task X-1`
- **THEN** the person is asked about it

### Requirement: The repository is the one the command names

The guard SHALL follow `cd` and `git -C <folder>` in the command to find the repository a push is from, starting at the hook's working folder. When that folder does not exist, for instance because it is named with a variable, the guard SHALL refuse the push and ask for the folder in full, without variables, in a command of its own.

#### Scenario: a push from another repository

- **WHEN** the command is `git -C /other/repo push` and that repository's branch changes a workflow file
- **THEN** the person is asked about that repository's change

#### Scenario: a folder the guard cannot make out

- **WHEN** the command changes to a folder that does not exist and pushes
- **THEN** the push is refused with "what it changes could not be checked"

### Requirement: The person is asked as a question and shown the change

When a push holds files that run by themselves and are not yet approved, the guard SHALL ask the person through the run's NotesGraph questions: the list of those files, "Push it?", and the options "Push it" and "Don't push". It SHALL attach their diff, cut at 12,000 characters with a note that the rest is in the branch, SHALL mark the run as waiting for a person, and SHALL wait for the answer. It asks as a question, not a permission, so "Allow all" does not answer it.

#### Scenario: the person sees what changed

- **WHEN** a push changes `.github/workflows/ci.yml`
- **THEN** the question lists that file and its detail holds the file's diff

### Requirement: A yes is for the file as shown and lasts for the run

On "Push it" the guard SHALL let the command run and SHALL record each approved file with the id of its content in `pushes-approved.json` in the run's job folder. It SHALL NOT ask again about a file whose content is recorded there, and SHALL ask again once the content changes.

#### Scenario: the same push again

- **WHEN** the person approved a push and the run pushes again with the file unchanged
- **THEN** nobody is asked

#### Scenario: the file changes after approval

- **WHEN** the person approved a push and the run then changes the approved file and pushes
- **THEN** the person is asked again

### Requirement: A yes given while the run is suspended counts

When the run was suspended while the guard's question waited (see `runner/agent-run-suspension`), "Push it" SHALL record the files in that question in `pushes-approved.json`, next to those approved before, and the run SHALL be told to make the same push again. Any other answer SHALL record nothing, and the run SHALL be told that the push was not approved.

#### Scenario: approved meanwhile

- **WHEN** the person answers "Push it" while the run is suspended
- **THEN** the files as they were shown are added to those approved, and earlier approvals stay

#### Scenario: refused meanwhile

- **WHEN** the person answers "Don't push" while the run is suspended
- **THEN** no file is added to those approved

### Requirement: Anything but a yes stops the push and says why

On any other answer the guard SHALL deny the command through the hook's JSON output (`permissionDecision: "deny"`), telling the run that the user did not approve, which files, their answer, and to take the changes out or do what they said before pushing again. A refusal SHALL NOT be remembered: the next push asks again.

#### Scenario: the person says no

- **WHEN** the person answers "Don't push"
- **THEN** the command is denied and the reason names the files and the answer

#### Scenario: a refused push is tried again

- **WHEN** the run pushes again after a refusal, with the file still changed
- **THEN** the person is asked again

### Requirement: A push that cannot be checked or asked about is refused

The guard SHALL deny the push when git cannot say what the push changes, and when the person cannot be asked (no connection to NotesGraph, or any error while asking). The reason SHALL tell the run to wait a minute and try once more, and then to say in the task's note that the push is waiting for the user. When the run was cancelled while waiting, the reason SHALL tell it to stop.

#### Scenario: NotesGraph cannot be reached

- **WHEN** a push needs the person's yes and the question cannot be sent
- **THEN** the push is denied, and the reason says it is waiting for the user

#### Scenario: git fails

- **WHEN** a git command the guard needs fails
- **THEN** the push is denied with "what it changes could not be checked"

### Requirement: A plan step's own push passes the same guard

When wf itself pushes the branch of a plan step that ended well, it SHALL first apply the same check to the step's folder, without counting uncommitted files. A refusal SHALL fail the step with the guard's reason and the branch SHALL NOT be pushed.

#### Scenario: a plan step added a workflow file

- **WHEN** a plan step that committed a file under `.github/workflows/` ends well and the person answers "Don't push"
- **THEN** the step fails with the guard's reason and its branch is not pushed

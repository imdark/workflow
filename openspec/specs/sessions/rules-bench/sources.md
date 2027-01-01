# rules-bench: sources

## Code

- `workflow/rules_bench.py`: loading tasks (`load_tasks`), one run and its check (`run_once`, `claude_argv`, `_env`, `RUN_TIMEOUT_SECONDS`, `CHECK_TIMEOUT_SECONDS`), lines written (`_lines_written`), the order of runs and the result lines (`run_bench`, `Run`), and the summary (`summarize`, `_median_ratio`, `BASELINE`).
- `workflow/cli.py`: the `wf bench` command (`bench`): its options, the arms, the Agent rules arm and the messages.
- `workflow/deploy/jobs.py`: reading the Agent rules note for a scope and making its prompt (`load_agent_rules`, `rules_prompt`, `AGENT_RULES_TITLE`).
- `workflow/deploy/notes.py`: the notes reader the Agent rules are read with (`reader_from_config`).
- `bench/tasks/slugify/prompt.md`: an example task with no starting files; its check is `bench/tasks/slugify/check.sh`.
- `bench/tasks/word-count/prompt.md`: an example task that starts from `bench/tasks/word-count/files/count.py`; its check is `bench/tasks/word-count/check.sh`.

## Tests

- `tests/test_rules_bench.py`: a bench of one task, two arms and two runs with a stand-in for Claude (the order, pass and fail, the output file, the table), the hidden check, the folder outside a git repository, and the blank ratio with no baseline.

## Related specs

- `runner/agent-rules`: the Agent rules note, its sections for a project, tag or agent, and the prompt text a run gets.
- `memory/learn-from-runs`: `wf learn`, which proposes the rules that a bench can then judge.
- `notes/skills-from-notes`: "Skill:" notes, another text a bench arm can hold.
- `tasks/project-resolution`: the current wf project, the default for `--rules-project`.
- `setup/install-and-config`: the NotesGraph settings the note is read with.
- `notes-graph: agents/agent-memory-and-rules`: the Agent rules note in the app.

## Requirements with no test

- A task is a folder with a prompt and a check: the message, the exit code, and the arms being read first.
- The arm with no prompt is always run, as the baseline: an `--arm` named `none`.
- --arm adds a prompt file to compare.
- The Agent rules note is an arm when asked for or when no arm is given.
- Each run works in a new folder that holds only the task's starting files: copying `files/`, and deleting the folder.
- The check is never shown to the agent and decides pass or fail: the 120 second limit.
- The agent is Claude Code in print mode, cut off from the user's own setup: the tests replace the command and look only at `--append-system-prompt`.
- A run's cost and time come from Claude's answer and the clock: the time.
- A run that goes wrong is kept, with its error.
- Lines written are the new non-blank lines of added or changed files.
- Each run is printed when it ends and can be appended to a file: the printed line and the fields of the JSON line; the test counts the lines only.
- The summary compares each arm with the baseline: more than one task, and a baseline median of 0.

## Open questions

- `--arm NAME=FILE` with a file that cannot be read, a tasks folder that does not exist, a machine with no `claude` on the path, and the Agent rules arm with no `deploy.notesgraph.workspace` configured each end in an uncaught error, not in a message. Should each be a message and exit 1?
- An arm named `none` replaces the baseline's empty prompt (see the requirement). Should the name be refused?
- When Claude fails with no error output and no `result`, the run's error is the word "None": the fallback "failed" in the code is never reached. Which word is meant?
- The module's opening note says each run is in a folder "outside any git repo". The code makes the folder in the system's temporary folder and does not check that; the test asserts it for the test machine. Should the command refuse a temporary folder that is inside a repository?
- Two tasks are shipped in `bench/tasks`. No document says how many tasks or runs make a comparison worth trusting; the command's help only says to start with `--runs 1`.

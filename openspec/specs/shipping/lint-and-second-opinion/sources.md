# lint-and-second-opinion: sources

## Code

- `workflow/lint.py`: the steps (`load_lint_steps`), the base (`default_base`), the changed files (`changed_files`), running a step (`run_lint`), and the entry both callers use (`lint_repo`).
- `workflow/second_opinion.py`: the Codex command line (`codex_argv`), the prompt (`PROMPT`, `review_prompt`), reading the answer (`parse_events`), the verdict (`passed`) and the review itself (`second_opinion`).
- `workflow/cli.py`: the `wf lint` and `wf second-opinion` commands (`lint`, `second_opinion_cmd`): options, printed lines, exit codes.
- `workflow/mcp.py`: the wf-tools `lint` tool.
- `wf.yaml`: this repository's own lint step, as an example of the file.

## Tests

- `tests/test_lint.py`: steps from `wf.yaml` and `package.json`, changed files, globs, skipping, `--all`, `--fix`, quoting, exit codes of a step, the errors, the MCP tool.
- `tests/test_second_opinion.py`: the command line, the events, the verdict, the prompt and its documents, kept-out API keys, the failures, the time limit, the command's exit codes. Codex is a stand-in script; git is real.

## Related specs

- `tools/wf-tools-mcp`: the server the `lint` tool belongs to.
- `runner/agent-job-runner`: the instructions that tell a run to use `wf lint --fix` before each commit, and which commands a run may use unasked.
- `runner/multi-agent-plans`: a plan's validator, which `docs/PLANS.md` pairs with `wf second-opinion`.

## Requirements with no test

- Without wf.yaml the package.json lint script is the one step: the `yarn.lock` choice and the `lint:fix` fix command.
- A package.json that is not JSON counts as having no lint script.
- A repository with no lint, or a folder outside git, is refused: a `wf.yaml` that has no `lint` steps.
- A base git cannot find leaves only the work not yet committed.
- The base is the remote's default branch unless --base names one: every test passes a base.
- A step with nothing to lint is skipped: a step with no globs and no `{files}`, and the `exit_code`, `files` and `output` of a skipped step.
- --fix runs a step's fix command: a step with no `fix`.
- Each step runs in a shell at the root and reports how it went: that later steps run after a failure, and the 8,000-character cut.
- wf lint prints a line per step and exits by the result: the command itself is not run by any test (the tests call the functions and the MCP tool).
- The review is of everything since the branch left its base: the `git log` and `git status` lines of the prompt, and the "New files:" heading.
- A git command that fails ends the review.
- Stories and specs are quoted after the rules: a file that cannot be read.
- A review with no answer says why: the fallback to the last 400 characters of error output without "unexpected argument", and to the exit code.
- A review that runs too long is stopped: the 30-minute default.

## Open questions

- A `wf.yaml` with no `lint` list hides a `lint` script in `package.json`: the repository then counts as having no lint. Whether the fallback should apply there is undecided.
- A `wf.yaml` that is not valid YAML, or whose top level is not a mapping, is not caught: `wf lint` and the `lint` tool end with the parser's own error, not with a lint message. Whether that should be a "wf.yaml:" config error like a step without `run` is undecided.
- A base that git cannot find is treated differently by the two commands: lint goes on with the uncommitted files only, the second opinion fails. Whether lint should fail too is undecided.

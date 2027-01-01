# code-index: sources

## Code

- `workflow/code_index.mjs`: the background process: a worktree as one TypeScript program (`View`), what worktrees of a repository share (`Repo`), declarations by name (`declarationsIn`), the limits (`IDLE_MS`, `MAX_VIEWS`, `MAX_HEAP_MB`, `MAX_LISTED`) and the socket (`serve`).
- `workflow/code_index.py`: the two tools (`register`), starting the process and asking it (`start_daemon`, `call`, `MAX_WAIT_SECONDS`), and the answers as text (`format_references`, `format_definitions`).
- `workflow/mcp.py`: the `wf-tools` server, which adds the two tools when it is loaded.
- `pyproject.toml`: ships the `.mjs` file with the package.

## Tests

- `tests/test_code_index.py`: every requirement below that is not listed as untested, against a real process and a small repository. Skipped when there is no TypeScript to link to (`WF_TEST_TYPESCRIPT`, or a global install).

## Related specs

- `tools/wf-tools-mcp`: the server the tools are on, and which of its tools a run may call without asking. These two are not among them.

## Requirements with no test

- find_references lists the uses of one symbol: the limit of 200.
- An ambiguous name lists the declarations instead: the limit of 40.
- find_definition shows where a symbol is declared: the limit of 80 lines.
- One process serves every agent: quitting after 20 minutes.
- Memory is bounded by unloading worktrees: the limit of 3, and 4500 MB (the test sets 1).
- A question that cannot be answered in time says so.

## Open questions

- Should agent runs be allowed to call the two tools without asking? They run the TypeScript installed in the repository's main checkout.

# agent-run-loops: sources

## Code

- `workflow/deploy/query_log.py`: the query log: a row per lookup (`lookups_of`), what is taken out of its URLs (`_without_secrets`), the text (`render`) and the upload (`save`).
- `workflow/deploy/agent_mcp.py`: the `query_log` tool.
- `workflow/deploy/jobs.py`: sets the hook up (`run_settings`), readies the log (`run_job`), sends it (`_send_query_log`), and the research prompt.

## Tests

- `tests/test_query_log.py`: the rows of each tool, the log's text and upload, and whole runs.

## Related specs

- `runner/agent-run-interaction`: the `run` server that has the `query_log` tool.
- `runner/agent-run-checkpoints`: resuming a run, which keeps the query log, and moving one, which does not.
- `runner/agent-job-runner`: the settings, the job's folder and the final report.

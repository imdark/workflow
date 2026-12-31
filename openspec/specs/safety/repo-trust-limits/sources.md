# repo-trust-limits: sources

## Code

- `workflow/deploy/repo_config.py`: the header rule (`without_grants`, `SKILL_FIELDS`, `AGENT_FIELDS`), the `repo` plugin (`repo_plugin`), the instructions for the system prompt and for subagents (`repo_instructions`, `subagent_repo_note`, `MAX_INSTRUCTIONS`), and the deny rules (`SECRET_FILES`, `secret_denies`).
- `workflow/deploy/jobs.py`: where a run's command line and settings are built (`claude_code_argv`, `run_settings`), where a profile's skills are written (`profile_skills_plugin`), and which runs are given a working folder (`run_job`).

## Tests

- `tests/test_repo_config.py`: the header rule, the plugin, the instructions, the deny rules, a fetched skill.

## Related specs

- `safety/push-guard`: uses the same header rule to decide whether a skill's file grants or runs anything before a push (`only_describes`).
- `runner/agent-job-runner`: how a run is started, its job folder, its `mcp.json`, and how a profile's skills are fetched.
- `runner/agent-rules`: the user's Agent rules, which follow the repository's instructions in the system prompt.
- `runner/agent-run-interaction`: the `SubagentStart` hook and the rest of what it gives a subagent.
- `runner/cloud-runner-contract`: the names NotesGraph's cloud runner imports from this module.
- `sessions/claude-accounts`: a `wf ai` session, which does read the repository's settings.

## Requirements with no test

- A run loads only its own MCP servers.
- The repository's CLAUDE.md is put in the system prompt: `.claude/CLAUDE.md`, the cut at 60,000 characters, and a file git does not track.
- Instruction files for other folders are named, not loaded: files under `.claude/rules/`.
- The repository's instructions come before the user's rules: the wording of the notice.
- Subagents are told where the instructions are: the limit of 20 files.
- The repository's skills, commands and subagents come as a plugin: the nearest folder winning a shared name, and a command or subagent file in a folder below `commands/` or `agents/`.
- A file that leads outside the repository is left out: an instruction file that is a link, and a file that is not UTF-8.
- The header is written again, one line for each field: a field with no value, the order, and the three other line ends.
- A header that is not valid YAML keeps only three fields: `when_to_use`, and a subagent's header.
- A run is refused the files that hold secrets: `~/.netrc` and the `.env.*` names other than `.env` and `.env.local`.
- A run outside a checkout brings nothing from a repository: research runs, runs known only from the server's profile, and a repository with no skills, commands or subagents.

## Open questions

- A `.md` file under `.claude/rules/` is only named in the prompt, never loaded, and only the top folder's `.claude/rules/` is looked at. Whether rules with no path limit should be loaded in full, as Claude Code itself does, is undecided.
- `CLAUDE.local.md` is not read, and a line like `@path` in a loaded file is not followed: the notice tells the agent to read that file itself. Whether wf should load either is undecided.
- Files named, not loaded, are found by a path that ends in `CLAUDE.md`, so a tracked file such as `docs/NOT-CLAUDE.md` is listed too. Whether the match should be on the file's whole name is undecided.
- A skill folder nearer the run's start folder that shares a name with one higher up but has no readable `SKILL.md` removes the higher one from the plugin and adds nothing. Whether the higher skill should stay is undecided.

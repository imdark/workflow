# confluence-docs: sources

## Code

- `workflow/confluence.py`: `ConfluenceClient`: the address and login taken from the Jira settings, the CQL searches, and the page, comment and child-page requests.
- `workflow/cli.py`: the `wf doc` commands `search`, `list`, `view`, `create`, `edit`, `comment` and `children` (`doc_search` to `doc_children`), their output and their links.
- `workflow/config.py`: `load_config` and `get_jira_token_from_keychain`, where the address, email and token are read.
- `workflow/projects.py`: `migrate_to_project_config`, which moves the top-level `jira` block into a project.

## Tests

None.

## Related specs

- `tasks/task-backends`: the Jira address, email and Keychain token that `wf doc` reuses, and the commands that store the token.
- `tasks/project-resolution`: the migration that moves the top-level `jira` block into a project.
- `setup/install-and-config`: the config file that holds `jira.url` and `jira.email`.
- `tools/browser-control`: `wf browser`, which the Confluence skill uses to edit pages in the user's own browser.

## Requirements with no test

- All of them. No test calls `wf doc` or the Confluence client.

## Open questions

- `docs/SKILL_CONFLUENCE.md` and `claude/skills/confluence/SKILL.md` tell an agent to edit Confluence through `wf browser`. Neither mentions `wf doc`, and no document describes `wf doc` at all. Which of the two is the intended way is not written down.
- After a config is migrated to projects the top-level `jira` block is gone, so `wf doc` stops working. Whether it should read the project's Jira settings is undecided.
- A token kept only in the config file works for Jira but not for `wf doc`. Whether `wf doc` should fall back to it is undecided.
- Whether the CQL values should be escaped: a single quote in a query, space key or title breaks the search or changes its meaning.
- The empty `❌ Error:` line after "not found" comes from the exit being raised inside the block that catches every error. It looks unintended.
- `wf doc list`, `create` and `children` build links as `<wiki>/pages/<id>/<title>` with no space in the path, while `wf doc search` prefers the link Confluence returns. Whether the space-less form always opens the page is not checked.
- Whether `wf doc edit` with an empty `--content` should be refused instead of re-sending the current body.
- The client can also read a page's comments, history and ancestors, but no command uses them.

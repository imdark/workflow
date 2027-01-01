# ai-instructions-and-skills: sources

## Code

- `workflow/cli.py`: the `wf instruct` commands (`instruct_global`, `instruct_project`, `instruct_repo`, `instruct_task`, `instruct_list`) and the `wf skill` commands (`skill_global`, `skill_project`, `skill_repo`, `skill_task`, `skill_list`, `skill_propose`, `skill_drafts_list`, `skill_promote`, `skill_export`, `skill_usage_cmd`, `skill_install_cmd`), with their messages.
- `workflow/ai_context.py`: which instructions and skills apply to a session (`get_ai_instructions`, `get_ai_skills`) and the `CUSTOM INSTRUCTIONS` section (`build_context`).
- `workflow/ai_providers/claude.py`: the skills plugin written for a session (`skills_plugin_dir`) and where the Claude provider passes it (`ClaudeProvider.run`).
- `workflow/skill_drafts.py`: proposing drafts (`propose_skills`, `PROPOSE_PROMPT`), a draft's form (`render_skill`, `parse_frontmatter`, `_slug`, `DRAFTS_DIR`), listing, promoting and exporting (`list_drafts`, `promote`, `export_skill_md`), usage (`skill_usage`, `_promoted_names`) and the note mirror (`publish_draft`).
- `workflow/skill_install.py`: which folders are skills (`bundled`), where they are linked (`skill_dirs`, `install_everywhere`) and the linking rules (`install`).
- `workflow/ladder.py`: the provider call and the reading of its JSON answer that proposing uses (`_run_llm`, `_parse_json_array`).
- `workflow/conversation_store/notesgraph.py`: whether publishing to NotesGraph is on, and the note calls the mirror uses (`is_enabled`, `client_from_config`, `ensure_path`).
- `workflow/install.py`: the step of `wf install` that links the skills (`install_skills`), left out with `--no-skills`.

## Tests

- `tests/test_skill_drafts.py`: proposing and skipping known skills, the two-session minimum, promoting, exporting, a missing draft, usage counted from `Skill` calls.
- `tests/test_skill_install.py`: linking skills and a mod, installing twice, a stale link, someone else's skill with and without force, named skills only, every account's folder.

## Related specs

- `sessions/ai-session-launch`: `wf ai`, the rest of the task context, the session's folder and the order of the arguments wf adds.
- `sessions/claude-accounts`: `claude_config_dir`, which decides the folders skills are linked into.
- `sessions/side-session`: the `side` mod, one of the folders `wf skill install` links.
- `notes/skills-from-notes`: `wf skill from-notes`, which writes "Skill:" notes as `SKILL.md` files.
- `runner/agent-job-runner`: agent jobs, which pass the same skills plugin to their Claude run.
- `safety/repo-trust-limits`: what a repository's own skills may grant a run.
- `memory/memory-ladder`: session summaries, and the provider call and its accounts.
- `memory/conversation-stores`: the SQLite store usage is counted from, and publishing notes to NotesGraph.
- `setup/install-and-config`: `~/.wf/config.yaml`, and `wf install`.
- `notes-graph: platform/notes-api`: the note calls the draft mirror makes.

## Requirements with no test

- Instructions are saved under one of four scopes.
- A further instruction is added to the one already there.
- An instruction can be cleared or edited in an editor.
- A command with no text says what it needs.
- wf instruct project takes the project first and falls back to the current one.
- wf instruct list shows every instruction by scope.
- The instructions that apply are put first in a task's context: the context tests replace the instructions with none.
- Skills are saved by name under one of four scopes.
- A scope's skills can be listed or cleared.
- wf skill project falls back to the current project.
- wf skill list shows every skill by scope.
- The skills that apply reach a Claude session as a plugin: the tests of agent jobs replace the plugin with a stub.
- Each skill is one file in the plugin, and removed skills go.
- wf skill propose drafts skills from procedures seen in two or more sessions: the 40 summaries, `--task` and `--limit`.
- wf skill propose says what it wrote, or that it found nothing.
- A draft is a Markdown file with a header and five sections: the 60 character limit and the `proposed` date.
- A draft is mirrored as a note when publishing to NotesGraph is on.
- wf skill drafts lists the drafts and their status.
- wf skill promote turns a draft into a configured skill: the global scope, `--project` with no current project, the `promoted` date and the command's messages.
- wf skill export writes a draft as a SKILL.md: `--dest` and the command's messages.
- wf skill usage counts how often each skill was loaded: the 0 for a skill never loaded, the order and the empty message.
- wf skill install links the repository's skills into every Claude account: what the command prints.
- An install leaves its own links, repoints stale ones and spares other people's skills: what the command prints.

## Open questions

- The usage lines `wf instruct list` prints show `wf instruct project "instructions"`, but the command's first argument is the project: that line would take the text for a project's name and then ask for the instruction. The same holds for `wf skill project <name> <content>` in `wf skill list`'s usage, which needs the project first.
- The plugin holds each skill as a flat file `skills/<name>.md` and its `plugin.json` at the plugin's top. Whether the Claude Code in use loads skills from that layout, and not only from `skills/<name>/SKILL.md` with `.claude-plugin/plugin.json`, was not checked: nothing in the tests starts Claude with it.
- Instructions and skills for a repository match the session's repository path exactly, as a string, and those for a task match the key exactly, so `proj-123` and a path with a trailing slash do not match. Whether they should be normalised is undecided.
- With `wf ai --project <name>`, skills are taken for the named project but project instructions are taken for the current project (see `sessions/ai-session-launch`).
- The opencode provider writes the skills plugin and never passes it; the flow provider passes it to `flow ai`. Neither takes a `--project`, so both use the current project's skills.
- `wf skill promote --project` with no current project promotes the skill globally and says "(global)". Should it refuse instead?
- `wf skill usage` counts nothing when the conversation store is not SQLite, and then shows every configured skill as never loaded. Should it say that it cannot count there?
- A comment in `workflow/ai_context.py` says skills are "linked to ~/.claude/skills/ during AI sessions". The code writes them as a plugin in the session's folder and links nothing there; only `wf skill install` links into that folder, and it links the repository's skills, not the configured ones.

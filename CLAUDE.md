# Working in this repo

## Specs

What wf does is specified in `openspec/specs`, one folder per capability.
`openspec/README.md` lists them and says how they are written.

- A PR that changes behaviour updates the matching `spec.md` in the same PR,
  and its `sources.md` when files move. A new capability gets a new folder.
- Specs say what the code does: add no requirement the code does not meet.
- A small change edits the spec directly. A large feature can start with
  `/opsx:propose`.
- Check with `scripts/check-specs.sh`. `wf lint` runs it when a file under
  `openspec/` changed (`wf.yaml`). This repo has no CI, so that is the check.

Some of these specs are contracts other systems rely on:
`runner/cloud-runner-contract` (NotesGraph's cloud runner installs wf at a
pinned commit and imports from it), `memory/conversation-capture` (the
proxy's `/_wf/*` routes) and `terminals/direct-terminal-channel` (the sockets
Gale connects to). A change to one of them needs the other side changed too.

# gale-control: sources

## Code

- `workflow/gale_mcp.py`: the ten tools (`register`), the connection and the wait for a reply (`GaleLink`, `ANSWER_WAIT`), the login (`_login`), errors as text (`_said`), the widget check (`put_widget`, `not_a_widget`, `WIDGET_SETTLE`, `NOT_A_WIDGET`), the button's page and link (`button_page`, `run_link`, `BUTTON_COLORS`), and model files (`_with_model`, `MAX_MODEL`).
- `workflow/mcp.py`: the `wf-tools` server, which adds the Gale tools when it is loaded.
- `workflow/deploy/registry/notesgraph.py`: `load_token`, the saved NotesGraph token.
- `workflow/side.py`: `gale_fork`, the other caller of `GaleLink`, which sends the op `fork`.

## Tests

- `tests/test_gale_mcp.py`: the event sent and the answer returned, refusals and silence, errors as text, the run link, the button's page and its refusals, the widget warning, scenes with a model, and the scene look.
- `tests/test_side.py`: `wf side` preferring an open Gale, with the Gale call replaced.

## Related specs

- `tools/wf-tools-mcp`: the `wf-tools` server these tools are on, and its other tools.
- `sessions/side-session`: `wf side`, which asks a Gale to open the fork through the same connection.
- `runner/device-registry`: `wf deploy notes-login`.
- `setup/install-and-config`: the `deploy.notesgraph` keys.
- `notes-graph: runners/gale-bridge`: the gateway: the events `gale:list`, `gale:call` and `gale:reply`, the `{data}` and `{error}` acknowledgements, who may call, which Gale gets a call with none named, the reasons a call is refused with, and the size a call may have.
- `gale: platform/remote-control`: what a Gale does for each op (`state`, `show`, `resize`, `view`, `widget`, `scene`, `send`, `fork`) and what it replies.
- `gale: platform/widgets`: widgets, and the `gale:run` and `gale:view` links a widget's page may use.
- `gale: platform/scenes-3d`: scenes and the changes `gale_scene` passes on.
- `gale: layout/saved-views`: saved views.
- `gale: layout/panes`: panes, the lines between them and `side`.

## Requirements with no test

- The wf-tools server offers ten Gale tools: `gale_scene` and `gale_scene_look` are called by the tests but not checked in the list; that the real server registers them is not tested.
- The tools use wf's NotesGraph login.
- Each tool call is one short connection to NotesGraph: the Bearer header's value, the websocket transport, the two 15 second limits, and no reconnection.
- The Gale's own reply is waited for, for 20 seconds: the 20 seconds (the test waits 0.05), the wait starting again at another call's reply, and "the Gale" in the message.
- What NotesGraph or the Gale refuses comes back as the error: an acknowledgement that is not an object, an error with no `message`, and a refusal with no `error`.
- gale_state asks a Gale what it shows: through the tool itself.
- gale_show opens a file, page, note, session or tab: through the tool itself; the same call is tested one level down.
- gale_resize moves a line between panes or resizes the window.
- gale_view brings back a saved view, or saves one.
- A widget whose links Gale would ignore is answered with a warning: the 1.5 second wait (the tests set it to 0).
- gale_button puts up a widget that is one button running one command: `cwd` on the page's link.
- gale_scene sends a scene's changes in one call: `show` false.
- A scene's model file is read on the agent's machine and sent inside the call: the 6 MiB limit, a file that cannot be read, `~`, and `.GLB` in capitals.
- gale_send sends a file of at most 6 MiB to a Gale: everything but the file that is not there.

## Open questions

- The messages say "6 MB" while the limit is 6 × 1,024 × 1,024 bytes. Mismatch with `notes-graph: runners/gale-bridge`: the gateway refuses `args` whose JSON text is over 8 × 1,024 × 1,024 characters ("args must be an object under 8 MB"). A file of 6 MiB is exactly that long as base64 before its name and the rest of `args` are counted, so a file within a few dozen bytes of wf's limit, a scene call with several models, and a widget page over 8 MiB all pass wf and are refused there. Should wf limit the whole call, below the gateway's limit?
- The wait for a reply starts again each time any reply arrives on the connection, so 20 seconds is the longest quiet time, not a limit on the whole call. The spec states it as built. Is a hard limit wanted?
- The tool descriptions tell the agent what Gale does (a share between 0.1 and 0.9, widths in points on a Mac only, a file landing in Downloads, the shapes and lights a scene takes, the Gale used last when none is named). wf checks none of it and passes the values on; those rules are Gale's and NotesGraph's to state. Should wf check any of them?
- The widget warning names one known cause (a settings folder with a space in its path, as on a Mac). `gale: platform/widgets` now states that a page's address is read back from `%xx` before it is compared, so that Gale takes such a page for a widget's and the warning's stated cause is gone there. Does the check stay as a guard for older Gales, and should its words change?
- Mismatch with `gale: platform/widgets`: where a Gale shows no pages in tabs, `widget` answers with the file and opens the page in the system's browser, where `gale:` links reach no Gale. The check here looks for the widget's tab in `state`, finds none, and adds no warning, so the agent is not told that the button does nothing.
- Mismatch with `gale: platform/remote-control`: `gale_resize` offers `width` and `height` each on its own and sends one alone as given. Gale resizes the window only when it gets both, and answers one alone with an error asking for the share or for both.
- Mismatch with `gale: platform/remote-control`: `view` with `save: true` answers `{view: true}` also when Gale kept nothing (every pane shows text that was never saved, or the views file could not be written). `gale_view` passes that on as success.
- Mismatch with `gale: platform/remote-control`: `fork` answers `{forking: true}` before the session starts. `wf side` (`workflow/side.py`) takes that answer to mean the fork opened in Gale and opens no terminal tab; when the start fails afterwards, the reason is shown in Gale only.
- Mismatch between `notes-graph: runners/gale-bridge` and `gale: platform/remote-control`, seen here as silence: a Gale whose `gale:hello` or `gale:reply` the gateway refuses is not told, so wf gets "No Gale is open in this workspace" or "<name> did not answer within 20s" with no further reason.
- `gale_button` strips the label and the command but sends the title as given; an empty title is not refused. Should it be?
- A request that fails while connecting is not followed by a disconnect, since the disconnect only covers what comes after the connection is open. Is anything left open then?

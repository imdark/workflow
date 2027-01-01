# device-automations Specification

## Purpose
A device that runs `wf agent serve` can run two kinds of automation. The first is an automation job from NotesGraph: code with no model behind it, written as JavaScript, as JavaScript that may run shell commands, or as YAML in wf's action language. The second belongs to an agent profile: shell steps run before and after the agent, and commands handed to the agent as tools. A tool tagged as costing money asks the person first. This spec covers how wf runs both, what they can see of the device, their limits, and what they report.

## Requirements

### Requirement: A device takes automation jobs only when it has node

The runner SHALL take jobs of kind `automation` only when `node` is on its PATH. Without `node` it SHALL take no automation job, `actions` ones included, though those run in Python. How the kinds go with a claim, and what the runner does when the server refuses a token automations, is in `runner/agent-job-runner`.

#### Scenario: no node on the device

- **WHEN** `node` is not on the PATH
- **THEN** the device does not take automation jobs

### Requirement: An automation job carries its code, input, time limit and runtime

An automation job's payload SHALL be read as `code`, `input`, `timeoutSeconds` (default 60; wf sets no upper limit of its own) and `runtime`: `node`, `shell` or `actions`. With no `runtime`, `shell: true` means `shell` and anything else means `node`; a `runtime` wf does not know runs as `node`. A payload whose code is empty or only spaces SHALL fail with "The job carries no code". A `node` or `shell` job on a device with no node SHALL fail with "node is not installed on this device".

#### Scenario: no code

- **WHEN** a job arrives with `code` set to an empty string
- **THEN** it fails with a message that holds "no code"

#### Scenario: the older shell mark

- **WHEN** a job has no `runtime` and has `shell: true`
- **THEN** its code is given `sh`

### Requirement: JavaScript code runs as an async function body in its own process

A `node` or `shell` job's code SHALL run as the body of an async function, in a `node` process of its own whose heap is limited to 256 MB. The code is given `input`, `secrets` (the job's secrets, which it cannot change), `console`, `fetch`, `Headers`, `Request`, `Response`, `URL`, `URLSearchParams`, `AbortController`, `TextEncoder`, `TextDecoder`, the timer functions, `structuredClone`, `atob` and `btoa`. It SHALL NOT be given `process` or `require`.

#### Scenario: input and secrets

- **WHEN** code `return {n: input.n * 2, t: secrets.T}` runs with input `{n: 2}` and the secret `T` set to `t`
- **THEN** the result is `{"n": 4, "t": "t"}`

#### Scenario: nothing of the runner

- **WHEN** code returns `[typeof process, typeof require]`
- **THEN** the result is `["undefined", "undefined"]`

### Requirement: The return value is the result and the console is the log

The value the code returns SHALL be the job's result as JSON; returning nothing gives an empty result. A value that cannot be written as JSON SHALL fail the job with "the return value is not JSON". Each console line SHALL become a log line, cut at 10,000 characters; `console.warn` lines start `warn: ` and `console.error` lines start `error: `. A thrown error SHALL fail the job with the error's message, and its stack SHALL be added to the log.

#### Scenario: console output

- **WHEN** the code calls `console.log("doubling")` and returns a value
- **THEN** the log holds the line `doubling`

#### Scenario: nothing returned

- **WHEN** the code is `const x = 1;`
- **THEN** the result is empty

#### Scenario: a thrown error

- **WHEN** the code is `throw new Error("no luck")`
- **THEN** the job fails with a message that holds "no luck"

### Requirement: A shell automation can run commands with sh

Code with runtime `shell` SHALL also be given `sh(command, {cwd, env, check})`, which runs the command with `sh -c`, in the folder the runner works in unless `cwd` is given, writes its output to the log as it comes, and gives back `{code, output}` with at most the last 100,000 characters of output. A command that exits non-zero SHALL make the call fail with `` `<command>` exited <code>: `` and the last 500 characters of output, unless `check` is false. Code with runtime `node` has no `sh`.

#### Scenario: a command's output

- **WHEN** shell code runs `sh("echo hi; pwd", {cwd: input.cwd})` and returns the output's lines
- **THEN** the result is `hi` and the folder given, and the log holds `hi`

#### Scenario: a failing command

- **WHEN** shell code runs `sh("echo nope; exit 3")`
- **THEN** the job fails with a message that holds "exited 3: nope"

#### Scenario: a failing command that is not checked

- **WHEN** shell code returns the `code` of `sh("exit 3", {check: false})`
- **THEN** the result is 3

#### Scenario: plain code

- **WHEN** code with runtime `node` returns `typeof sh`
- **THEN** the result is `"undefined"`

### Requirement: Automation code sees little of the runner's environment

A `node` job's process SHALL get only `PATH` from the runner's environment (`/usr/bin:/bin` when the runner has none). A `shell` or `actions` job's process, and the commands it starts, SHALL also get `HOME`, `USER`, `LOGNAME`, `SHELL`, `LANG`, `LC_ALL`, `TMPDIR`, `SSH_AUTH_SOCK` and `TERM` when they are set, and no other variable of the runner. An `actions` job's process SHALL also get `PYTHONPATH` set to the folder wf itself runs from.

#### Scenario: a shell command and the runner's token

- **WHEN** the runner's environment has `NOTESGRAPH_TOKEN` set to `secret` and shell code runs `echo $HOME:$NOTESGRAPH_TOKEN`
- **THEN** the output is the home folder, a colon, and nothing after it

### Requirement: A time limit or a cancel stops the code and its commands

A job that is still running after `timeoutSeconds` SHALL fail with "Timed out after <n>s". When the server's answer to a report says the job was cancelled or moved, the runner SHALL stop the job and report nothing more for it. In both cases the code's process and every command it started SHALL be killed. When a `shell` or `actions` job ends by itself, commands it left running SHALL be killed too.

#### Scenario: code that never ends

- **WHEN** the code is `while (true) {}` with a limit of 1 second
- **THEN** the job fails with a message that starts "Timed out after 1s"

#### Scenario: a command still running at the limit

- **WHEN** shell code runs `sleep 3 && touch <marker>` with a limit of 1 second
- **THEN** the job fails with "Timed out", and 3 seconds later the marker file does not exist

#### Scenario: an action still running at the limit

- **WHEN** an `actions` job's `custom_command` runs `sleep 3 && touch <marker>` with a limit of 1 second
- **THEN** the job fails with "Timed out", and 3 seconds later the marker file does not exist

#### Scenario: a cancel from the app

- **WHEN** the code waits 10 seconds and the server says the job was cancelled
- **THEN** the job stops as cancelled

### Requirement: The log is sent while the job runs

Every 2 seconds the runner SHALL send the log text written since its last report to the server, as a report with status `running` and the text in `logAppend`. With no new text it SHALL send a bare `running` report once 60 seconds have passed since the last one. Text whose report failed SHALL be kept and sent with the next report.

#### Scenario: a line written by the code

- **WHEN** the code calls `console.log("doubling")` and goes on running
- **THEN** within a few seconds a `running` report carries `doubling` in `logAppend`

### Requirement: An automation job is reported done or error

When the code ends, the runner SHALL report the job with status `done` and its result, or with status `error` and the failure message cut to 2,000 characters, together with any log text not yet sent. A process that ends without a result SHALL be an error "node exited (<code>) without a result" (or "python exited" for `actions`), followed by the last 500 characters of what it wrote to its error output.

#### Scenario: a claimed automation

- **WHEN** a claimed automation job's code is `return 42`
- **THEN** the last report has status `done` and result `42`

### Requirement: An actions automation is a YAML list of actions run in order

A job with runtime `actions` SHALL have YAML code holding a list under `actions`, or a list at the top. An action's `id` defaults to `step<N>`, counted from 1. The actions SHALL run in order. An action whose result says it failed SHALL stop the run with `<id>: <why>` ("failed" when the result gives no reason), unless it has `optional: true`. The job's result SHALL be every action's result, by id.

#### Scenario: a failing action

- **WHEN** an action with id `boom` runs `echo nope; exit 2`
- **THEN** the job fails with "boom: exited 2: nope"

#### Scenario: an optional action fails

- **WHEN** an optional action runs `exit 2` and is followed by an action with no id that runs `echo after`
- **THEN** the job is done and the result's `step2` has `stdout` set to `after`

### Requirement: An actions run logs each action

The log of an `actions` job SHALL hold `▶ <id> (<type>)` before each action, `✓ <id>` after one that passed, and `✗ <id>: <why> (optional, carrying on)` after an optional one that failed. What an action prints, on its output or its error output, SHALL be added to the log as it comes.

#### Scenario: the log of two commands

- **WHEN** the actions `greet` and `again`, both of type `custom_command`, run one after the other
- **THEN** the log holds `▶ greet (custom_command)`

### Requirement: Actions YAML that cannot be run says why

An `actions` job SHALL fail before any action runs with "the YAML doesn't parse: <reason>" for code that is not YAML, "the YAML needs a list of `actions`" when there is no list or the list is empty, and "action <N> needs a `type`" for an entry that is not a mapping or has no `type`.

#### Scenario: an action with no type

- **WHEN** the YAML is a list of one action that has only a `command`
- **THEN** the job fails with a message that holds "needs a `type`"

### Requirement: Placeholders in actions are filled from the input and earlier results

In every text field of an action, `{input.<name>}` SHALL be filled from the job's input and `{steps.<id>.<field>}` from an earlier action's result; a value that is not text is written as JSON. In the `command` of a `custom_command`, each filled-in value SHALL be quoted for the shell. A placeholder that names nothing SHALL fail the job with "{<path>} names nothing". Other braces SHALL be left as written, so the job's secrets cannot be named.

#### Scenario: an input with shell characters

- **WHEN** the action `greet` runs `echo hello {input.who}`, the action `again` runs `echo {steps.greet.stdout}!`, and the input `who` is `it's me; rm -rf /`
- **THEN** `greet` has `stdout` set to `hello it's me; rm -rf /` and `again` to `hello it's me; rm -rf /!`

#### Scenario: a placeholder that names nothing

- **WHEN** an action runs `echo {input.nope}` and the input has no `nope`
- **THEN** the job fails with a message that holds "names nothing"

### Requirement: custom_command runs a shell command, and other types are wf's actions

An action of type `custom_command` SHALL run its `command` in a shell, in `working_dir` when given, with `environment` added to its environment, and its output written to the log. Its result SHALL be `success`, `return_code` and `stdout` (the last 20,000 characters, error output included), plus `error` as "exited <code>: " and the last 500 characters when it failed. Any other type SHALL run as the wf action of that name; a type wf cannot build fails with "unknown or misconfigured action type".

#### Scenario: commands in order

- **WHEN** two `custom_command` actions run one after the other
- **THEN** the result holds each one's `stdout` under its id

### Requirement: A profile's automation gives a job setup steps, tools and teardown steps

When a job's profile has an `automation`, wf SHALL run its `setup` steps before the agent starts, serve its `tools` to the agent, and run its `teardown` steps after the agent has ended. Before setup, wf SHALL write the job's prompt to `prompt.md` and, when the job has a title, the title to `title.txt` in the job's folder. A profile with `workdir: repo` SHALL get the tools only. A profile with no tools, setup or teardown SHALL change nothing.

#### Scenario: a profile that works in the job folder

- **WHEN** a job's profile has a setup step `video-use`, a tool `transcribe`, a teardown step `tidy` and `cwd` set to `{job_dir}/project`
- **THEN** the steps kept are `video-use` and `tidy`, `prompt.md` holds the prompt, `title.txt` holds the title, and the tools file lists `transcribe`

#### Scenario: a profile that works in a repo

- **WHEN** the same profile has `workdir: repo`
- **THEN** no setup or teardown step is run, and the tool works in the job's checkout

#### Scenario: a profile with no automation

- **WHEN** a job's profile has no `automation`
- **THEN** no `prompt.md` is written and the job runs as it would without one

### Requirement: The agent of a profile job starts where the profile says

For a job of model `research`, or of a model wf does not know that runs on its profile, the agent and the profile's tools SHALL work in `automation.cwd` with placeholders filled, or in the job's folder when the profile gives none. For a job of model `claude-code` or `workflow`, they SHALL work in the checkout wf made for the job, whatever `automation.cwd` says. wf SHALL make the agent's folder when it does not exist.

#### Scenario: a folder under the job

- **WHEN** a job of model `video-editor` has a profile whose `automation.cwd` is `{job_dir}/project`
- **THEN** the agent starts in `project` under the job's folder, and the tools file's `cwd` is that folder

#### Scenario: a job with a checkout

- **WHEN** a job of model `claude-code` has a profile with tools
- **THEN** the tools file's `cwd` is the job's checkout

### Requirement: Setup runs in the job's folder and teardown where the agent worked

Setup steps SHALL run in the job's folder, because what they prepare may not exist yet. Teardown steps SHALL run in the folder the agent worked in, or in the job's folder when that folder does not exist.

#### Scenario: teardown after the agent

- **WHEN** a setup step makes `work` under the job's folder, the agent runs there, and a teardown step writes `$AGENT_CWD` to a file
- **THEN** the file holds the path of `work`

### Requirement: Profile steps and tools can use the job's placeholders

In a step's or tool's command, wf SHALL fill `{job_id}`, `{job_short}` (the first 8 characters of the id), `{job_dir}`, `{prompt_file}`, `{branch}` (`cloud/<job_short>`), `{repo}` (the origin URL of the checkout the runner was started in), `{base_branch}` (that origin's default branch, else `main`) and `{cache}` (`~/.wf/agent-cache`, kept between jobs). Any other braces SHALL be left for the shell.

#### Scenario: known and unknown braces

- **WHEN** `cd {job_dir} && git clone {repo} {cache}/x && echo ${HOME} ${{x}} {unknown}` is rendered for job `job-1234abcd-rest`
- **THEN** `{job_dir}`, `{repo}` and `{cache}` are filled in, `${HOME} ${{x}} {unknown}` is left as written, and `{branch}` would be `cloud/job-1234`

### Requirement: Profile steps run in order and a required failure stops them

A step SHALL be a command string, or a mapping with `run` and optionally `name` (default: the command's first word, cut to 40 characters), `timeout` and `optional`. A timeout is a number of seconds, or text such as `90s`, `10m` or `1h`; anything else is 600 seconds. Each step runs with `sh -c`. A step that fails or runs out of time SHALL stop the steps with "<phase> step '<name>' failed (exit <code>)" or "(timed out after <n>s)" and the last 300 characters of its output, unless it is optional.

#### Scenario: an optional step fails

- **WHEN** the steps are `first`, an optional `flaky` that exits 1, and `second`
- **THEN** `first` and `second` both run

#### Scenario: a required step fails

- **WHEN** the step `clone` prints "fatal: no repo" and exits 128, and a step `never` follows it
- **THEN** the failure reads "setup step 'clone' failed (exit 128)" with "fatal: no repo", and `never` is not run

#### Scenario: timeout forms

- **WHEN** timeouts are given as `90`, `"90"`, `"90s"`, `"10m"` and `"1h"`
- **THEN** they are 90, 90, 90, 600 and 3600 seconds, and `"soon"`, nothing and `0` are 600 seconds

### Requirement: Each profile step is written to the run's transcript

For each step wf SHALL add a line to the run's transcript: `⚙ <phase> · <name> ✓ (<seconds>s)` when it passed, `⚙ <phase> · <name> ✗ exit <code> (<seconds>s)` or `✗ timed out after <n>s` when it did not, followed by the last 2,000 characters of the failing step's output, and `⚙ <phase> · <name>: nothing to run, skipped` for a step with no command.

#### Scenario: setup and teardown around the agent

- **WHEN** a job has a setup step `prepare` and a teardown step `clean`, and the agent prints "hello from the agent"
- **THEN** the transcript holds `⚙ setup · prepare ✓`, then the agent's line, then `⚙ teardown · clean ✓`

### Requirement: A failing setup ends the run without the agent, and teardown still runs

When a required setup step fails, the agent SHALL NOT be started and the run SHALL end as failed with the step's message as its error. Teardown SHALL run however the run ended, in the folder the agent worked in, and after the agent has ended. A teardown that fails SHALL be said in the transcript as "⚙ teardown did not finish: ..." and SHALL NOT change the run's result.

#### Scenario: setup fails

- **WHEN** the setup step `video-use` prints "uv: command not found" and exits 127
- **THEN** the agent is not run, the run's error holds "setup step 'video-use' failed (exit 127)" and "uv: command not found", and the teardown step has run

#### Scenario: a stop while the agent runs

- **WHEN** the job is stopped while the agent is running
- **THEN** the teardown step finds the agent's process gone

### Requirement: Steps and tools get a small environment of their own

Setup steps, teardown steps and tools SHALL run with `PATH`, `HOME` and `LANG` from the runner (`LANG` is `C.UTF-8` when the runner has none), `JOB_ID`, `JOB_DIR`, `AGENT_CWD` (where the agent works), and `GH_TOKEN`, `GITHUB_TOKEN`, `SSH_AUTH_SOCK` and `TMPDIR` when the runner has them. They SHALL NOT get any other variable of the runner.

#### Scenario: the runner's own token

- **WHEN** a job's automation is prepared with `cwd` set to `{job_dir}/project`
- **THEN** the steps' environment has `AGENT_CWD` as that folder and `JOB_DIR` as the job's folder, and has no `NG_TOKEN`

### Requirement: A profile's tools are served to the agent as the automation MCP server

When a profile has tools, wf SHALL add an MCP server named `automation` to the agent's MCP config, run by wf's own Python as the module `workflow.deploy.automation_mcp` with `NG_AUTOMATION_TOOLS` naming the tools file, and SHALL add `mcp__automation` to the agent's allowed tools even when the profile's own list leaves it out. A job with no profile tools SHALL get neither.

#### Scenario: a profile with tools

- **WHEN** a job's profile has tools and allows only `Read`
- **THEN** the MCP config has the server `automation` with `NG_AUTOMATION_TOOLS` set to the tools file, and the allowed tools include `mcp__automation`

#### Scenario: a job with no tools

- **WHEN** a job has no profile tools
- **THEN** the MCP config has no `automation` server and `mcp__automation` is not allowed

### Requirement: A tool's arguments reach its command as variables

A tool's command SHALL run in the folder the agent works in, and SHALL receive each argument as `$ARG_<NAME>`: the parameter's name in upper case with every character that is not a letter or digit turned into `_`. Arguments are never written into the command text. An empty argument sets no variable. A call without a required parameter SHALL fail with "<tool> needs '<param>'" and run nothing. The answer SHALL be `exit code <n>` or `timed out after <n>s`, then the last 20,000 characters of output.

#### Scenario: argument variables

- **WHEN** a tool with parameters `path`, `max-results` and `mode` is called with `a.mp4`, `3` and an empty `mode`
- **THEN** its command gets `ARG_PATH=a.mp4` and `ARG_MAX_RESULTS=3`, and no `ARG_MODE`

#### Scenario: a failing tool

- **WHEN** a tool runs `echo boom; exit 3`
- **THEN** its answer starts "exit code 3", holds "boom" and is marked as an error

#### Scenario: a slow tool

- **WHEN** a tool with a 1-second timeout runs `sleep 5`
- **THEN** its answer starts "timed out after 1s"

### Requirement: A tool's command is a step's command with a time limit

A tool's `run` SHALL have the job's placeholders filled as a step's command does, SHALL run with `sh -c`, and SHALL be killed with everything it started when it runs past its `timeout`, which takes the same forms as a step's and is 600 seconds when not given. `AGENT_CWD` SHALL be set for it to the folder the agent works in.

#### Scenario: a tool where the agent works

- **WHEN** a tool that runs `echo "$ARG_PATH in $AGENT_CWD"; pwd` is called with `path` set to `clip.mp4`
- **THEN** its answer's first line is "exit code 0", and it holds `clip.mp4 in` the agent's folder and that folder as the working folder

### Requirement: The automation server answers every request

The `automation` server SHALL speak JSON-RPC over standard input and output, one message a line, and answer `initialize` (server name `automation`), `tools/list` (each tool with its parameters as text fields and its `required` list), `tools/call` and `ping`. Any other method SHALL get error -32601, and a message with no `id` SHALL get no answer. A long call SHALL NOT hold up other requests.

#### Scenario: listing and calling

- **WHEN** the server holds a tool `transcribe` with a required `clip` and an optional `speakers`, and it is called with `clip` set to `a.mp4`
- **THEN** the listing has `required` as `["clip"]` and both properties, and the call's answer holds "transcribed a.mp4" and is not an error

### Requirement: A tool call that cannot be run is still answered

A call to a tool the server does not hold SHALL be answered with "unknown tool <name>", a call whose arguments are not an object with "<tool>: arguments must be an object", and a call without a required argument with "<tool> needs '<param>'", each marked as an error. A call that breaks inside the server SHALL be answered with JSON-RPC error -32603, so the agent does not wait for an answer that will not come.

#### Scenario: a call without its required argument

- **WHEN** `transcribe` is called with no arguments
- **THEN** the answer is an error whose text names `clip`

#### Scenario: arguments that are not an object

- **WHEN** a tool is called with a list as its arguments
- **THEN** the answer is an error that holds "must be an object"

#### Scenario: a tool the server cannot run

- **WHEN** a tool whose parameters are written as a list is called
- **THEN** the request is answered with error -32603

### Requirement: A run with a paid tool can ask from the automation server

A profile tool is paid when its `paid` is anything but null or false. When a profile has one, the `automation` server's entry SHALL also carry `NG_URL`, `NG_WORKSPACE`, `NG_JOB`, `NG_TOKEN` and `NG_JOB_DIR`, and a timeout of 2,147,483,647 ms, so a question can wait for the person. Without a paid tool it SHALL carry neither. The tools' own commands SHALL NOT get these variables.

#### Scenario: with and without a paid tool

- **WHEN** one profile has only free tools and another has a paid one
- **THEN** the first one's `automation` entry has `NG_AUTOMATION_TOOLS` alone and no timeout, and the second's has the job's id, its token and the timeout

#### Scenario: a paid tool that prints the token

- **WHEN** an approved paid tool runs `echo "token=$NG_TOKEN."`
- **THEN** its answer holds "token=."

### Requirement: A paid tool asks before its first call

Before a run's first call of a paid tool, wf SHALL run the tag's `minutes` command (at most 120 seconds, with the call's arguments) and ask a `permission` question, "Allow mcp__automation__<name>?", whose detail holds the arguments and a description with the estimate: "about $X.XX (N.N min at $Y.YY/hour)", or "under $0.01 (...)" for less than a cent. A yes SHALL cover that tool's later calls in the run, whatever they cost, and no other tool.

#### Scenario: a yes

- **WHEN** a tool at $0.20 an hour is called, its `minutes` command prints 30, the person allows it, and it is called again
- **THEN** the detail holds "about $0.10 (30.0 min at $0.20/hour)", nothing ran before the yes, both calls run, and one question was asked

#### Scenario: another paid tool

- **WHEN** the person allowed `hosted` and the agent calls the paid tool `other`
- **THEN** "Allow mcp__automation__other?" is asked

### Requirement: Calls made together share one question

A call of a paid tool made while another call of it waits for the person SHALL wait for the same answer, with its own progress notifications, and SHALL go ahead or be refused with it.

#### Scenario: two calls at once

- **WHEN** a paid tool is called twice and the person answers the one question
- **THEN** both calls run after a yes, neither runs after a no, and one decision is logged

### Requirement: A paid call that costs nothing runs unasked

When the `minutes` command prints 0, the call SHALL run without a question, and SHALL NOT count as a yes for later calls.

#### Scenario: a free call, then one that costs

- **WHEN** a call is counted at 0 minutes and a second call, made meanwhile, at 30
- **THEN** the first runs unasked and the second is asked about

### Requirement: A paid call without a yes does not run

A denied call SHALL NOT run and SHALL be answered "Not run: the user denied paying for <name> (<estimate>).", with " They said: <note>" when the person wrote one; a later call asks again. When the tag gives no price, the `minutes` command fails or its last line is not a number, or the question cannot be asked, the call SHALL NOT run and its answer starts "Not run:". When the run is no longer running it SHALL NOT run and the answer starts "Stop:".

#### Scenario: denied with a note

- **WHEN** the person denies the call and writes "use the local one"
- **THEN** the tool does not run, the answer has "denied" and "They said: use the local one", and the next call asks again

#### Scenario: no estimate

- **WHEN** the `minutes` command exits 1, or prints "soon", "-5" or nothing
- **THEN** the tool does not run, nobody is asked, and the answer says it could not work out what the tool would cost

#### Scenario: the run is stopped while it waits

- **WHEN** the run is cancelled before the person answers
- **THEN** the tool does not run and the answer starts "Stop:"

### Requirement: An approved paid command is told so

The command of a paid tool that may run SHALL get `PAID_APPROVED=1` in its environment. The `minutes` command and tools that are not paid SHALL NOT get it from wf.

#### Scenario: who sees the approval

- **WHEN** a paid tool is estimated and then allowed, and a free tool is called
- **THEN** `PAID_APPROVED` is 1 for the paid tool's command, and empty for the `minutes` command and the free tool

### Requirement: The answer about a cost is logged as a decision

Each yes or no SHALL be posted to the job's `decisions` route as `decision` ("Use the paid tool <name>: <estimate>" or "Do not use the paid tool <name>: <estimate>"), `why` (that the person approved or denied it, and their note) and `evidence` (the minutes and the price a minute). When the log cannot be written the answer SHALL still stand.

#### Scenario: a logged no

- **WHEN** the person denies `hosted` with "use the local one"
- **THEN** a decision starting "Do not use the paid tool hosted" is logged, with the note in its `why`

#### Scenario: a server with no decision log

- **WHEN** the person allows the call and the `decisions` route answers 404
- **THEN** the tool runs

### Requirement: A paid yes does not survive a resume

wf SHALL keep the yeses only in the memory of the run's `automation` server. A run resumed after an interruption SHALL ask again before its first call of each paid tool.

#### Scenario: resumed after a yes

- **WHEN** the person allowed a paid tool, and the run is resumed with a new `automation` server in the same job folder
- **THEN** the next call of that tool is asked about again

### Requirement: A setup step can move where the agent starts

When a setup step writes `automation.json` in the job's folder with a `cwd`, the agent SHALL start in that folder, and the profile's tools and `AGENT_CWD` SHALL point there too.

#### Scenario: setup hands over a folder

- **WHEN** a setup step makes a folder `elsewhere` and writes `{"cwd": "<elsewhere>"}` to `automation.json`
- **THEN** the agent's working folder is `elsewhere`, and the tools file's `cwd` is `elsewhere`

### Requirement: A resumed run skips setup

When a run is resumed after an interruption, wf SHALL NOT run the setup steps again, SHALL say "⚙ setup skipped: resuming where the last attempt left it" in the transcript, and SHALL resume in the folder the first attempt's setup handed over, when it handed one over.

#### Scenario: a resumed run

- **WHEN** a run marked as resumed has a setup step that would write a file
- **THEN** the file is not written and the transcript holds "setup skipped: resuming"

### Requirement: A stop kills the running step or tool

When a job is stopped during setup, wf SHALL kill the running step and everything it started, run teardown, record the stop as "stopped during setup", exit with code 143 and leave no exit code file, so the attempt can still be resumed. When the agent's MCP server is stopped or loses its input, the tool commands it is running SHALL be killed.

#### Scenario: a stop during setup

- **WHEN** the job gets a hang-up or a terminate signal while its setup step `clone` sleeps
- **THEN** the job exits 143, the step's process is gone, teardown has run, the `stopped` file reads "stopped during setup" and there is no `exit_code` file

#### Scenario: the agent goes away during a tool call

- **WHEN** a tool is running `sleep 30` and the server's input closes
- **THEN** the tool's process is gone

### Requirement: Files that hold tokens are private and cleaned after the run

The tools file SHALL be readable and writable by its owner only, and SHALL be deleted when the run ends. When the run ends, `GH_TOKEN` and `GITHUB_TOKEN` SHALL be removed from the job's stored command file, which stays owner-only.

#### Scenario: a run with a GitHub token

- **WHEN** a run whose steps' environment holds `GH_TOKEN` set to `ghp_secret` ends
- **THEN** the tools file is gone, the token's value is not in `cmd.json`, and `cmd.json` has mode 0600

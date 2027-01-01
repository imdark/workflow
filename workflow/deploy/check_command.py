"""The tests, typechecks and linters a shell command runs, and whether one
passing makes up for another that failed (loop_gate.py).

A check is a program that is started, never one that is only named: installing
pytest or asking ruff for its version checks nothing. The same program started
another way (`python -m pytest`, `uv run pytest`) is the same check.

The cloud runner's tools/agent-runner/src/check-command.ts has the same job, by
looser rules so far; bring the two back together.
"""

import os
import re
from typing import NamedTuple, Optional

from workflow.deploy.shell_line import commands_in, shell_options


class Check(NamedTuple):
    kind: str  # what runs: "vitest", "test script", with the settings it runs under
    targets: list  # what it was pointed at: paths, packages; empty for everything
    filters: list  # options that leave something out, e.g. "-t name"
    command: str  # as it was run, to say which one failed
    where: str = ""  # the directory it ran in
    passes: bool = True  # whether its call succeeding means it passed
    fails: bool = True  # whether its call failing means it failed
    prints: str = ""  # a pattern for its exit code in the output, when that is printed


# The programs that are checks, and the subcommand that makes them one, if any.
TOOLS = {
    "pytest": "", "py.test": "", "unittest": "", "py_compile": "", "tox": "", "nox": "",
    "jest": "", "vitest": r"run|watch|related", "mocha": "", "ava": "", "phpunit": "", "rspec": "",
    "playwright": "!test", "cypress": "!run",
    "ruff": "!check|format", "mypy": "", "pyright": "", "eslint": "", "oxlint": "",
    "biome": "!check|lint|ci", "tsc": "", "vue-tsc": "", "svelte-check": "",
    "cargo": "!test|check|build|clippy|nextest", "go": "!test|vet|build", "swift": "!test|build",
    "dotnet": "!test|build", "deno": "!test|check|lint",
}
# Checks a project names itself: a script file, or a script of its package.json.
SCRIPT_FILE = re.compile(r"(typecheck|check-syntax|run-tests?)([.-].*)?$|lint\.sh$")
PACKAGE_SCRIPT = re.compile(r"(tests?|lint|check|type-?check|verify)([:._-].*)?$")
TASKS = {"make": r"(test|check|lint)([:._-].*)?$", "gmake": r"(test|check|lint)([:._-].*)?$",
         "gradle": r".*(test|check|lint|assemble|compile)", "gradlew": r".*(test|check|lint|assemble|compile)",
         "mvn": r"(test|verify|package|install)$", "mvnw": r"(test|verify|package|install)$",
         "xcodebuild": r"test$"}

# Options with which a check checks nothing.
NOT_RUN = {"--version", "--help", "-h", "--collect-only", "--co", "--list", "--listTests", "--list-tests",
           "--showConfig", "--show-config", "--show-settings", "--show-files", "--print-config", "--init",
           "--fixtures", "--markers", "--setup-only", "--setup-plan", "--setuponly", "--setupplan", "--no-run",
           "--dry-run", "--clearCache"}
# Options that leave part of it out, so a pass with one proves less. Each
# takes a value, but for the flags after it.
NARROWS = set("""-t --grep --testNamePattern --test-name-pattern --testPathPattern --testPathPatterns
    --testPathIgnorePatterns --selectProjects --ignoreProjects --shard --ignore --ignore-glob --deselect
    --exclude --extend-exclude --extend-ignore --per-file-ignores --select --ext --ignore-pattern --filter
    --skip --tests --testsuite --group --exclude-group --tag --exclude-tag --test --bin --example --bench
    --name --disable-error-code --spec --rule""".split())
NARROW_FLAGS = set("""--lf --last-failed --sw --stepwise --changed --onlyChanged --onlyFailures
    --staged --lib --bins --doc --ignore-missing-imports --exit-zero --passWithNoTests""".split())
# Short options mean something else from one program to the next.
NARROWS_IN = {
    "pytest": {"-k", "-m"}, "unittest": {"-k", "-p", "--pattern"}, "mocha": {"-g", "-f", "--fgrep"},
    "playwright": {"-g", "--project", "--grep-invert", "-gv"}, "vitest": {"--project"},
    "go test": {"-run", "-skip"}, "test script": {"-k", "-g", "--project"}, "rspec": {"-e", "--example"},
    "ava": {"-m", "--match"}, "tox": {"-e"}, "nox": {"-s", "-k"},
}
NARROW_FLAGS_IN = {"jest": {"-o", "-f"}, "go test": {"-short", "--short"}, "test script": {"-o"}}
# Settings: a pass under other ones proves nothing about these.
SETTINGS = set("""-c --config --config-file --config-path --project -P --rootDir --root --rootdir --dir
    --manifest-path --features -F --target --max-warnings --cov-fail-under -tags --settings""".split())
SETTINGS_IN = {"tsc": {"-p"}, "vue-tsc": {"-p"}, "pyright": {"-p"}, "xcodebuild test": {"-scheme", "-target"},
               "cargo clippy": {"-D", "-W", "-A", "-F"}}
SETTING_FLAGS = {"-b", "--build", "--strict", "--all-features", "--no-default-features", "--workspace",
                 "--all", "-race", "--release"}
# Options whose value is neither a target nor of any weight here.
VALUES = set("""-n --numprocesses -W --pythonwarnings --tb --maxfail --durations --durations-min --cov
    --cov-report --cov-config --junitxml --junit-xml --timeout --dist --log-level --log-cli-level
    --capture --basetemp --import-mode --verbosity --reruns --show-capture --confcutdir --override-ini
    --maxWorkers --minWorkers --workers --reporter --reporters -R --testTimeout --hookTimeout
    --coverageReporters --coverageDirectory --env --environment --outputFile --seed --pool
    --repeat-each --trace --max-failures --mode --format --output-file --output-format --parser
    --cache-location --resolve-plugins-relative-to --concurrency -j --jobs --require --slow
    --target-version --line-length --cache-dir --python-version --platform --python-executable
    --follow-imports --pythonversion --pythonplatform --pythonpath --venvpath --level --module --lib-path
    --outDir --moduleResolution --jsx --profile --message-format --target-dir --test-threads
    -timeout -count -parallel -coverprofile -covermode -cpu -bench -benchtime -ldflags -gcflags
    -destination -derivedDataPath -configuration -resultBundlePath --log-file --logger""".split())
VALUES_IN = {"pytest": {"-p", "-o", "-r"}, "mocha": {"-t", "-r", "-s", "-u"},
             "eslint": {"-o", "-f"}, "go test": {"-p", "-o"}, "go build": {"-p", "-o"}, "phpunit": {"-d"}}
# Flags for some programs, which take a value for others: what may be one.
MAYBE_VALUES = {"--bail": r"\d+", "-w": r"\d+%?", "--retry": r"\d+", "--retries": r"\d+",
                "--color": r"yes|no|auto|always|never"}
FLAGS_IN = {"unittest": {"-b", "-c", "-f"}}

# What starts another program, with its own options that take a value, and how
# many words of its own stand before that program.
LAUNCHERS = {
    "env": ({"-u", "-C"}, 0), "time": (set(), 0), "nohup": (set(), 0), "exec": (set(), 0), "command": (set(), 0),
    "nice": ({"-n"}, 0), "sudo": ({"-u", "-g"}, 0), "stdbuf": ({"-o", "-e", "-i"}, 0),
    "caffeinate": ({"-t", "-w"}, 0), "arch": (set(), 0), "timeout": ({"-s", "-k", "--signal"}, 1),
    "gtimeout": ({"-s", "-k", "--signal"}, 1), "xvfb-run": ({"-s", "-n"}, 0), "cross-env": (set(), 0),
    "dotenv": ({"-e", "-f"}, 0), "xargs": ({"-n", "-P", "-I", "-L", "-d", "-s"}, 0),
    "npx": ({"-p", "--package", "-w", "--workspace"}, 0), "bunx": ({"-p", "--package"}, 0),
}
# The same behind a subcommand: `uv run pytest`.
RUN_LAUNCHERS = {
    "uv": {"--with", "--group", "--extra", "--python", "-p", "--project", "--package", "--env-file",
           "--only-group", "--with-requirements", "--with-editable", "--index", "--no-group"},
    "poetry": {"-P", "--project"}, "pipenv": {"--python"}, "pdm": {"-p", "--project"}, "hatch": {"-e", "--env"},
    "rye": set(), "conda": {"-n", "-p", "--name", "--prefix"}, "mamba": {"-n", "-p"}, "mise": set(),
    "bundle": set(), "direnv": set(), "pixi": {"-e", "--environment"}, "coverage": {"--source", "--omit", "--include"},
}
DIRECTORY = {"--directory", "--prefix", "--cwd", "-C", "--chdir"}
PACKAGE_MANAGERS = {"npm", "yarn", "pnpm", "bun"}
# The package of a workspace a script runs in.
WORKSPACE = {"--filter", "-F", "-w", "--workspace", "--scope"}
# Elsewhere: in a container or on a host, named before the command.
CONTAINERS = {"docker", "podman", "kubectl", "docker-compose"}
ELSEWHERE_VALUES = {"-e", "--env", "-w", "--workdir", "-u", "--user", "-v", "--volume", "-f", "--file", "-n",
                    "--namespace", "-c", "--container", "--name", "--network", "--platform", "-p", "--entrypoint",
                    "--project-name", "--env-file", "-i", "-o", "-l", "-F", "-J", "--mount"}
SHELLS = {"bash", "sh", "zsh", "dash"}
INTERPRETERS = {"node", "bun", "deno", "tsx", "ts-node", "ruby", "perl", *SHELLS}
PYTHON = re.compile(r"(python|pypy)[\d.]*$|py$")
ASSIGNMENT = re.compile(r"\w+=")

# Programs whose targets are files, so the same file counts from any directory.
ON_FILES = re.compile(r"(pytest|jest|vitest|mocha|ava|playwright|phpunit|rspec|ruff|mypy|pyright|eslint|oxlint"
                      r"|biome|py_compile)\b")


def _name(word: str) -> str:
    """The program a word starts: `/x/.bin/jest`, `jest@29` and `jest` are one."""
    name = os.path.basename(word)
    return re.sub(r"(?<=.)@[\w.^~-]+$", "", name).removesuffix(".cmd").removesuffix(".exe")


class _Start(NamedTuple):
    """What starts a check, found so far on the way to its own program."""
    where: str
    scope: str = ""  # a workspace, container or host, "" for none


def _past_options(words: list, values: set, start: _Start) -> tuple:
    """The words after a launcher's own options, and the directory those name."""
    words = list(words)
    while words and (words[0].startswith("-") or ASSIGNMENT.match(words[0])):
        option, equals, value = words.pop(0).partition("=")
        if option == "--":
            break
        if option in DIRECTORY or option in values:
            value = value if equals else words.pop(0) if words else ""
            if option in DIRECTORY:
                start = start._replace(where=os.path.normpath(os.path.join(start.where, value)))
            elif option in WORKSPACE:
                start = start._replace(scope=f" in {value}")
    return words, start


def _options(kind: str, words: list) -> Optional[tuple]:
    """(settings, targets, filters) of a check's arguments; None when they
    make it check nothing."""
    settings, targets, filters = [], [], []
    words = list(words)

    def has(word: str, *tables) -> bool:
        return any(word in (table.get(kind, ()) if isinstance(table, dict) else table) for table in tables)

    while words:
        word = words.pop(0)
        if word == "--" or word in ("true", "false"):
            continue
        if not word.startswith("-"):
            targets.append(word.rstrip("/") or "/")
            continue
        option, equals, value = word.partition("=")
        if kind == "pytest" and re.match(r"-[km].", word):  # -kname
            option, equals, value = word[:2], "=", word[2:]
        if option in NOT_RUN or (option == "-V" and not equals):
            return None
        if has(option, FLAGS_IN):
            continue
        if option in MAYBE_VALUES:
            if not equals and words and re.fullmatch(MAYBE_VALUES[option], words[0]):
                words.pop(0)
            continue
        if has(option, VALUES_IN) or has(option, NARROW_FLAGS, NARROW_FLAGS_IN, SETTING_FLAGS):
            takes = has(option, VALUES_IN)
        else:
            takes = has(option, NARROWS_IN, SETTINGS_IN, NARROWS, SETTINGS, VALUES)
        if takes and not equals and words and (not words[0].startswith("-") or has(option, NARROWS_IN)):
            value = words.pop(0)
        said = f"{option} {value}".strip()
        if has(option, VALUES_IN):
            continue
        if has(option, NARROWS_IN, NARROW_FLAGS_IN, NARROWS, NARROW_FLAGS) or re.match(
                r"-(only|skip)-testing|-Dtest|-DskipTests|-Dmaven\.test\.skip", option):
            filters.append(said)
        elif has(option, SETTINGS_IN, SETTINGS, SETTING_FLAGS):
            # The project a bare `tsc` takes too.
            if os.path.normpath(value or "x") not in (".", "tsconfig.json"):
                settings.append(said)
        elif kind.startswith("cargo") and option in ("-p", "--package"):
            targets.append(f"-p {value or (words.pop(0) if words else '')}")
    return settings, targets, filters


def _check(kind: str, words: list, start: _Start) -> list:
    read = _options(kind, words)
    if read is None:
        return []
    settings, targets, filters = read
    if kind in ("cargo test", "cargo nextest"):
        # A bare word is part of a test's name.
        filters += [f"name {target}" for target in targets if not target.startswith("-p ")]
        targets = [target for target in targets if target.startswith("-p ")]
    if kind == "unittest":  # tests.test_a holds tests.test_a.TestIt
        targets = [target.removesuffix(".py").replace(".", "/") for target in targets]
    if kind.startswith("go "):
        # Alone, go looks at one package: the one it stands in.
        targets = [] if "./..." in targets else targets or ["."]
    elif "." in targets or "./" in targets:
        targets = []
    targets = [target.removeprefix("./") for target in targets]
    return [Check(" ".join([kind + start.scope, *sorted(settings)]), targets, filters, "", start.where)]


def _tool(name: str, words: list, start: _Start) -> list:
    """The check a known program is, given its arguments."""
    wanted = TOOLS[name]
    kind = "pytest" if name == "py.test" else name
    at = next((n for n, word in enumerate(words) if not word.startswith(("-", "+"))), None)
    if wanted.startswith("!"):
        if at is None or not re.fullmatch(wanted[1:], words[at]):
            return []
        sub, words = words[at], words[:at] + words[at + 1:]
        if name == "ruff" and sub == "format" and not {"--check", "--diff"} & set(words):
            return []
        kind = name if name in ("playwright", "cypress") or (name, sub) == ("ruff", "check") else f"{name} {sub}"
    elif name == "vitest" and at == 0:
        if words[0] in ("list", "init", "bench"):
            return []
        if re.fullmatch(wanted, words[0]):
            sub, words = words[0], words[1:]
            if sub == "related":
                words = ["--changed", *words]
    elif name == "unittest" and words[:1] == ["discover"]:
        words = words[1:]
    return _check(kind, words, start)


def _script(name: str, words: list, start: _Start) -> list:
    """A script of package.json. npm, yarn, pnpm and bun all run the same one."""
    kept = []
    words = list(words)
    while words:
        option, equals, value = words.pop(0).partition("=")
        if option in DIRECTORY or option in WORKSPACE - {"-w", "-F"}:
            value = value if equals else words.pop(0) if words else ""
            _, start = _past_options([option, value], WORKSPACE, start)
        else:
            kept.append(option + equals + value)
    checks = _check("test script", kept, start)
    return [check._replace(kind=check.kind.replace("test script", f"{name} script", 1)) for check in checks]


def _package_manager(name: str, words: list, start: _Start) -> list:
    every = {"-r", "--recursive", "-ws", "--workspaces"} & set(words)
    words, start = _past_options(words, WORKSPACE, start)
    if every:
        start = start._replace(scope=f"{start.scope} in every workspace")
    if name == "yarn" and words[:1] == ["workspace"] and len(words) > 2:
        words, start = words[2:], start._replace(scope=f" in {words[1]}")
    elif words[:1] == ["workspaces"]:
        words, start = _past_options(words[1:], {"--include", "--exclude", "--from", "-j"}, start)
        if words[:1] == ["foreach"]:
            words, start = _past_options(words[1:], {"--include", "--exclude", "--from", "-j"}, start)
        start = start._replace(scope=" in every workspace")
    if not words:
        return []
    if words[0] in ("exec", "dlx", "x"):
        rest, start = _past_options(words[1:], {"-p", "--package"}, start)
        return _checks_of(rest, start)
    if name == "bun" and words[0] == "test":
        return _check("bun test", words[1:], start)
    ran = words[0] in ("run", "run-script")
    if ran:
        words, start = _past_options(words[1:], WORKSPACE, start)
    if not words:
        return []
    if PACKAGE_SCRIPT.match(words[0]) or (name == "npm" and words[0] in ("t", "tst")):
        return _script("test" if words[0] in ("t", "tst") else words[0], words[1:], start)
    # `yarn jest` runs the package's own jest; npm has `npm exec` for that.
    return _checks_of(words, start) if ran or name != "npm" else []


def _elsewhere(name: str, words: list, start: _Start) -> list:
    """A command in a container (`docker exec app pytest`) or on a host."""
    words, _ = _past_options(words, ELSEWHERE_VALUES, start)
    if name != "ssh":
        if name == "docker" and words[:1] == ["compose"]:
            words, _ = _past_options(words[1:], ELSEWHERE_VALUES, start)
        if words[:1] not in (["exec"], ["run"]):
            return []
        words, _ = _past_options(words[1:], ELSEWHERE_VALUES, start)
    if len(words) < 2:
        return []
    place = _Start("", f" in {words[0]}")
    words = words[2:] if words[1] == "--" else words[1:]
    return checks_in(" ".join(words), scope=place.scope) if name == "ssh" else _checks_of(words, place)


def _tasks(name: str, words: list, start: _Start) -> list:
    """The goals of a build tool: `make test`, `gradlew check`."""
    if name in ("make", "gmake"):
        words, start = _past_options(words, {"-f"}, start)
    goals = [word for word in words if not word.startswith("-") and "=" not in word]
    wanted = [goal for goal in goals if re.match(TASKS[name], goal, re.I)]
    if not wanted or {"-n", "--just-print", "--dry-run"} & set(words):
        return []
    name = {"gmake": "make", "gradlew": "gradle", "mvnw": "mvn"}.get(name, name)
    if name == "xcodebuild":
        wanted = ["test"]
    rest = [word for word in words if word not in wanted]
    variables = [f"with {word}" for word in rest if ASSIGNMENT.match(word)]
    return [check._replace(kind=f"{name} {goal}" + check.kind.removeprefix(f"{name} test"), targets=[],
                           filters=check.filters + variables)
            for goal in wanted for check in _check(f"{name} test", rest, start)]


def _checks_of(words: list, start: _Start) -> list:
    """The checks a simple command runs: itself, or what it starts."""
    while words and ASSIGNMENT.match(words[0]):
        words = words[1:]
    if not words:
        return []
    name, rest = _name(words[0]), words[1:]
    if name in LAUNCHERS:
        values, own = LAUNCHERS[name]
        if name == "command" and rest[:1] and rest[0] in ("-v", "-V"):
            return []
        rest, start = _past_options(rest, values, start)
        return _checks_of(rest[own:], start)
    if name in RUN_LAUNCHERS:
        rest, start = _past_options(rest, RUN_LAUNCHERS[name], start)
        if rest[:1] not in (["run"], ["exec"]):
            return []
        module = name == "coverage" and "-m" in rest
        rest, start = _past_options(rest[1:], RUN_LAUNCHERS[name], start)
        return _checks_of(["python", "-m", *rest] if module else rest, start)
    if name in PACKAGE_MANAGERS and not (name == "bun" and rest and SCRIPT_FILE.match(_name(rest[0]))):
        return _package_manager(name, rest, start)
    if name in CONTAINERS or name == "ssh":
        return _elsewhere(name, rest, start)
    if PYTHON.match(name):
        while rest and rest[0] != "-m" and rest[0].startswith("-"):
            rest = rest[2:] if rest[0] in ("-W", "-X") else [] if rest[0] == "-c" else rest[1:]
        if rest[:1] == ["-m"]:
            return _checks_of(rest[1:], start) if rest[1:2] and (
                rest[1] in TOOLS or rest[1] in RUN_LAUNCHERS) else []
        name = "ruby"  # a script, like any interpreter's
    if name == "eval":
        return checks_in(" ".join(rest), start.where, start.scope)
    if name in SHELLS:
        flag = next((n for n, word in enumerate(rest) if re.fullmatch(r"-[a-z]*c", word)), None)
        if flag is not None and len(rest) > flag + 1:
            return checks_in(rest[flag + 1], start.where, start.scope, shell_options([name, *rest[:flag + 1]]))
        if any(re.fullmatch(r"-[a-z]*n[a-z]*", word) for word in rest):
            return []  # reads the script, without running it
    if name == "node" and "--test" in rest:
        return _check("node --test", [word for word in rest if word != "--test"], start)
    if name in INTERPRETERS and name not in TOOLS:
        rest, start = _past_options(rest, {"-r", "--require", "--import", "--loader", "-o"}, start)
        if not rest:
            return []
        words, name, rest = rest, _name(rest[0]), rest[1:]
        if not SCRIPT_FILE.match(name) and name not in TOOLS:
            return []
    if name in TOOLS:
        return _tool(name, rest, start)
    if name in TASKS:
        return _tasks(name, rest, start)
    if SCRIPT_FILE.match(name):
        return _check(os.path.normpath(os.path.join(start.where, words[0])), rest, start)
    return []


def checks_in(line: str, where: str = "", scope: str = "", options: frozenset = frozenset()) -> list:
    """The checks a shell command runs. `where` is the directory it starts in.
    Leaves out what a single `&` detaches: nothing says how that went."""
    found = []
    for command in commands_in(line, where, options):
        if command.detached:
            continue
        words = command.words
        while words and ASSIGNMENT.match(words[0]):
            words = words[1:]
        for check in _checks_of(words, _Start(command.where, scope)):
            passes, fails = command.passes and check.passes, command.fails and check.fails
            if "--exit-zero" in words:
                passes = False
            found.append(check._replace(command=check.command or " ".join(words), passes=passes,
                                        fails=fails, prints=command.prints))
    return found


def _within(target: str, whole: str) -> bool:
    if target == whole:
        return True
    if whole.endswith("/..."):
        return target == whole[:-4] or target.startswith(whole[:-3])
    return not target.endswith("/...") and target.startswith((f"{whole}/", f"{whole}::", f"{whole}["))


def _files(check: Check) -> list:
    return [os.path.normpath(os.path.join(check.where, target)) for target in check.targets]


def covers(now: Check, before: Check) -> bool:
    """Whether `now` checks everything `before` did, so its result replaces it."""
    if now.kind != before.kind or not all(f in before.filters for f in now.filters):
        return False
    if not now.targets:
        return now.where == before.where
    if ON_FILES.match(now.kind):
        whole, parts = _files(now), _files(before) or [before.where or "."]
        if not before.targets and now.where == before.where:
            return False  # everything its settings name, which may be more than one directory
    elif now.where == before.where:
        whole, parts = now.targets, before.targets
    else:
        return False
    return bool(parts) and all(any(_within(part, target) for target in whole) for part in parts)

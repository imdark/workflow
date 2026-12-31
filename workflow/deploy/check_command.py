"""The tests, typechecks and linters a shell command runs, and whether one
passing makes up for another that failed (loop_gate.py).

The cloud runner's tools/agent-runner/src/check-command.ts does the same;
keep the two alike.
"""

import re
from typing import NamedTuple


class Check(NamedTuple):
    kind: str  # what runs: "vitest", "typecheck.sh", "yarn test"
    targets: list  # what it was pointed at: paths, packages; empty for everything
    filters: list  # options that leave tests out, e.g. "-t name"
    command: str  # as it was run, to say which one failed


CHECK_COMMAND = re.compile("|".join([
    r"\b(vitest|jest|mocha|ava|playwright|cypress|pytest|tox|nox|phpunit|rspec|ruff|mypy|pyright"
    r"|eslint|biome|oxlint|tsc|vue-tsc|svelte-check|clippy)\b",
    r"\b(typecheck|check-syntax|run-tests?)(\.sh)?\b",
    r"\blint\.sh\b",
    r"\b(npm|yarn|pnpm|bun)( run)? (test|lint|check|typecheck|verify)\b",
    r"\b(cargo|go|swift|dotnet|mvn|deno) (test|check|vet|build)\b",
    r"\bgradlew? \S*(test|check|lint|assemble|compile)",
    r"\bmake (test|check|lint)\b",
    r"\bnode --test\b",
    r"\bpython3? -m (pytest|unittest|py_compile|mypy)\b",
    r"\bxcodebuild\b.*\btest\b",
]))

# Programs that only name a check in their arguments: a search, a commit message.
NOT_A_RUNNER = re.compile(
    r"(rg|grep|egrep|fgrep|find|ls|cat|head|tail|sed|awk|echo|printf|git|gh|wf|which|type|command"
    r"|test|\[|cd|cp|mv|rm|mkdir|touch|kill|pkill|pgrep|ps|jq|wc|diff|npm (i|install|ls|view)"
    r"|yarn (add|why))(\s|$)")

FILTER_OPTION = re.compile(
    r"(-t|-k|-m|-g|--grep|--testNamePattern|--test-name-pattern|--changed|--shard|--onlyChanged"
    r"|-o|--lf|--last-failed)(=|$)")

# Words that are part of the command, not something it is pointed at.
SUBCOMMANDS = {"run", "test", "check", "lint", "--"}

REDIRECT = re.compile(r"[<>]+&?\s*[^\s|;&]*")


def _commands_in(line: str) -> list:
    """The simple commands in a shell line, as words: split at pipes, `&&`,
    `;` and newlines outside quotes, without redirects. Leaves out what a
    single `&` detaches: the shell says nothing of how that went. Stops at a
    heredoc, whose body is data."""
    commands: list = [[]]
    word, quote, i = None, "", 0
    began = 0  # the first command that an `&` here would detach

    def end_word() -> None:
        nonlocal word
        if word is not None:
            commands[-1].append(word)
        word = None

    while i < len(line):
        char = line[i]
        if quote:
            if char == quote:
                quote = ""
            else:
                word += char
        elif char in "\"'":
            quote, word = char, word or ""
        elif char == "\\":
            i += 1
            if line[i:i + 1] != "\n":
                word = (word or "") + line[i:i + 1]
        elif line.startswith("<<", i):
            break
        elif char in "<>":
            # 2>&1, > file, &> file: drop the descriptor and the target.
            if re.fullmatch(r"[\d&]", word or ""):
                word = None
            end_word()
            i = REDIRECT.match(line, i).end() - 1
        elif char == "&" and line[i + 1:i + 2] == ">":
            end_word()
        elif char in "|;&\n()":
            end_word()
            if char == "&" and line[i + 1:i + 2] == "&":
                i += 1
            elif char == "&" and line[i - 1:i] != "|":  # `|&` is a pipe
                del commands[began:]
            commands.append([])
            if char in ";&\n" and line[i - 1:i + 1] not in ("&&", "|&"):
                began = len(commands) - 1
        elif char.isspace():
            end_word()
        else:
            word = (word or "") + char
        i += 1
    end_word()
    return [words for words in commands if words]


def _check_of(words: list) -> list:
    while words and re.match(r"\w+=", words[0]):  # leading VAR=value
        words = words[1:]
    command = " ".join(words)
    match = CHECK_COMMAND.search(command)
    if not match or NOT_A_RUNNER.match(command):
        return []
    rest = command[match.end():].split()
    targets, filters = [], []
    while rest:
        word = rest.pop(0)
        if FILTER_OPTION.match(word):
            takes_next = "=" not in word and rest and not rest[0].startswith("-")
            filters.append(f"{word} {rest.pop(0)}" if takes_next else word)
        elif not word.startswith("-") and word not in SUBCOMMANDS:
            targets.append(word.removeprefix("./").rstrip("/"))
    return [Check(match[0], targets, filters, command)]


def checks_in(line: str) -> list:
    """The checks a shell command runs, one per simple command that is one."""
    return [check for words in _commands_in(line) for check in _check_of(words)]


def _within(target: str, whole: str) -> bool:
    return target == whole or target.startswith((f"{whole}/", f"{whole}::"))


def covers(now: Check, before: Check) -> bool:
    """Whether `now` checks everything `before` did, so its result replaces it."""
    return (now.kind == before.kind
            and all(f in before.filters for f in now.filters)
            and (not now.targets
                 or (bool(before.targets)
                     and all(any(_within(target, whole) for whole in now.targets)
                             for target in before.targets))))

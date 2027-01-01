"""A shell line as its simple commands, and what its exit code says of each.

Not a shell: enough to tell which programs a line starts, in which directory,
and whether the one exit code Claude Code gives for a whole line is theirs.
Where the line is too involved to tell, the exit code counts as not theirs.
"""

import os
import re
from typing import NamedTuple, Optional


class Command(NamedTuple):
    words: list
    where: str  # its directory, as far as `cd` in the line says
    passes: bool  # whether the line exiting 0 means it exited 0
    fails: bool  # whether the line failing means it may have failed
    prints: str  # a pattern for its exit code where the line prints it, else ""
    detached: bool  # left running with `&`


REDIRECT = re.compile(r"[<>]+[&|]?\s*[^\s|;&()]*")
HEREDOC = re.compile(r"<<(-?)\s*(['\"]?)([\w.-]+)\2")
# Words that begin what this doesn't follow: a loop, a condition, a function.
INVOLVED = {"if", "then", "else", "elif", "for", "while", "until", "do", "case", "select", "{", "!",
            "function", "trap"}
LEADING = {"then", "else", "do", "{", "!", "if", "elif", "while", "until"}
STATUS = re.compile(r"\$\{?\?\}?|\$\{(PIPESTATUS\[0\]|pipestatus\[1\])\}")


def _closing(line: str, i: int) -> int:
    """The index of the `)` that closes the `(` at `i`."""
    depth, quote = 0, ""
    while i < len(line):
        char = line[i]
        if char == "\\" and quote != "'":
            i += 1
        elif quote:
            quote = "" if char == quote else quote
        elif char in "\"'":
            quote = char
        elif char in "()":
            depth += 1 if char == "(" else -1
            if not depth:
                return i
        i += 1
    return len(line)


def _split(line: str) -> tuple:
    """(commands as words, the operators around them, lines run inside `$()`).

    Operators are joined: `gaps[i]` holds what stands before command i, and
    the last of `gaps` what stands after them all."""
    commands: list = []
    gaps: list = [""]
    inner: list = []
    words: list = []
    word: Optional[str] = None
    quote, i = "", 0
    bodies: list = []  # heredocs whose text starts on the next line

    def end_word() -> None:
        nonlocal word
        if word is not None:
            words.append(word)
        word = None

    def operator(op: str) -> None:
        end_word()
        if words:
            commands.append(words[:])
            gaps.append("")
            words.clear()
        gaps[-1] += op

    while i < len(line):
        char = line[i]
        if quote:
            if char == quote:
                quote = ""
            elif char == "\\" and quote == '"' and line[i + 1:i + 2] in ('"', "\\", "$", "`"):
                i += 1
                word = (word or "") + line[i:i + 1]
            else:
                word = (word or "") + char
        elif char in "\"'":
            quote, word = char, word or ""
        elif char == "\\":
            i += 1
            if line[i:i + 1] != "\n":
                word = (word or "") + line[i:i + 1]
        elif char == "#" and word is None:
            while line[i + 1:i + 2] not in ("", "\n"):
                i += 1
        elif line.startswith("$(", i) or (char in "<>" and line[i + 1:i + 2] == "("):
            end = _closing(line, i + 1)
            inner.append(line[i + 2:end])
            word, i = (word or "") + "$()", end
        elif char == "`":
            end = line.find("`", i + 1)
            end = len(line) if end < 0 else end
            inner.append(line[i + 1:end])
            word, i = (word or "") + "$()", end
        elif line.startswith("<<", i) and not line.startswith("<<<", i) and (
                body := HEREDOC.match(line, i)):
            end_word()
            bodies.append((body[3], bool(body[1])))
            i = body.end() - 1
        elif char in "<>":
            # 2>&1, > file, &> file: drop the descriptor and the target.
            if re.fullmatch(r"[\d&]", word or ""):
                word = None
            end_word()
            i = REDIRECT.match(line, i).end() - 1
        elif char == "&" and line[i + 1:i + 2] == ">":
            end_word()
        elif char == "\n":
            operator("\n")
            for name, tabs in bodies:
                while i < len(line):
                    end = line.find("\n", i + 1)
                    end = len(line) if end < 0 else end
                    text, i = line[i + 1:end], end
                    if (text.lstrip("\t") if tabs else text) == name:
                        break
            bodies.clear()
        elif char in "|;&()":
            pair = line[i:i + 2]
            op = pair if pair in ("&&", "||", "|&", ";;") else char
            operator("|" if op == "|&" else op)
            i += len(op) - 1
        elif char.isspace():
            end_word()
        else:
            word = (word or "") + char
        i += 1
    operator("")
    return commands, gaps, inner


_LIST_END = re.compile(r"[;\n]|(?<!&)&(?!&)")


def _ends_list(gap: str) -> bool:
    return bool(_LIST_END.search(gap))


def _detached(gaps: list, i: int) -> bool:
    """Whether the list command i is in ends with a single `&`."""
    end = next((gap for gap in gaps[i + 1:] if _ends_list(gap)), "")
    return bool(end) and _LIST_END.search(end)[0] == "&"


def _gives_up(words: list) -> bool:
    """`|| exit 1` after a command: the line still fails when it does."""
    return words == ["false"] or (len(words) == 2 and words[0] == "exit" and words[1] not in ("0", "$?"))


def _status(commands: list, gaps: list, i: int, options: set) -> tuple:
    """(passes, fails) of command i; see Command."""
    last = len(commands) - 1
    if any(words[0] in INVOLVED for words in commands) or any("()" in gap for gap in gaps):
        return False, False
    passes = fails = True
    # A subshell's own status, or one on the other side of an `||`, is more than this follows.
    if "||" in "".join(gaps) and "(" in "".join(gaps):
        passes = False
    first = i
    while first and re.fullmatch(r"[()]*\|[()]*", gaps[first]):
        first -= 1
    if "||" in gaps[first]:
        passes = False  # it runs only if what is before it failed
    at = i
    while at < last and re.fullmatch(r"[()]*\|[()]*", gaps[at + 1]):
        if "pipefail" not in options:
            return False, False
        at += 1
    in_pipe = at
    while at < last:
        gap = gaps[at + 1]
        if _ends_list(gap):
            # `set -e` ends the script, but not for what stands before an `&&`.
            return (passes, fails) if "errexit" in options and at == in_pipe else (False, False)
        if ")" in gap and "|" in gap.replace("||", ""):
            return False, False
        if "||" in gap:
            if not (at + 1 == last and _gives_up(commands[last])):
                passes = False
        at += 1
    return passes, fails


def _printed(commands: list, gaps: list, i: int) -> str:
    """The pattern of `echo "exit=$?"` right after command i, "" without one."""
    if any(words[0] in INVOLVED for words in commands):
        return ""
    at, piped = i, False
    while at + 1 < len(commands) and gaps[at + 1] == "|":
        at, piped = at + 1, True
    if at + 1 >= len(commands) or not re.fullmatch(r"[;\n]+", gaps[at + 1]) or (
            commands[at + 1][0] != "echo"):
        return ""
    text = " ".join(word for word in commands[at + 1][1:] if word not in ("-e", "-n"))
    told = list(STATUS.finditer(text))
    if len(told) != 1 or (piped and not told[0][1]) or (i and gaps[i] == "|"):
        return ""
    return "^" + re.escape(text[:told[0].start()].strip()) + r"\s*(\d+)\b"


def _options(words: list, options: set) -> set:
    """The shell's options after `set ...` (or those `bash` was started with)."""
    options = set(options)
    for n, word in enumerate(words[1:], 1):
        names = {"errexit"} if re.fullmatch(r"[-+][a-z]*e[a-z]*", word) else set()
        if re.fullmatch(r"[-+][a-z]*o", word):
            names |= set(words[n + 1:n + 2])
        options = options | names if word.startswith("-") else options - names
    return options


def _moved(where: str, words: list) -> str:
    rest = [word for word in words[1:] if word not in ("-P", "-L", "--")]
    to = os.path.expanduser(rest[0] if rest else "~")
    return os.path.normpath(os.path.join(where, to))


def commands_in(line: str, where: str = "", options: frozenset = frozenset()) -> list:
    """The simple commands a shell line runs, without redirects, comments and
    the text of heredocs. `where` is the directory the line starts in."""
    commands, gaps, inner = _split(line)
    found, outer, now = [], [], set(options)
    for i, words in enumerate(commands):
        for char in gaps[i]:
            if char == "(":
                outer.append(where)
            elif char == ")" and outer:
                where = outer.pop()
        passes, fails = _status(commands, gaps, i, now)
        prints = _printed(commands, gaps, i)
        while words and words[0] in LEADING:
            words = words[1:]
        if not words:
            continue
        found.append(Command(words, where, passes, fails, prints, _detached(gaps, i)))
        if words[0] in ("cd", "pushd"):
            where = _moved(where, words)
        elif words[0] == "set":
            now = _options(words, now)
    for text in inner:
        found += [command._replace(passes=False, fails=False, prints="")
                  for command in commands_in(text, where)]
    return found


def moves(line: str) -> bool:
    """Whether the line changes directory, so its shell may end in another."""
    return any(command.words[0] in ("cd", "pushd", "popd") for command in commands_in(line))


def shell_options(words: list) -> frozenset:
    return frozenset(_options(words, set()))

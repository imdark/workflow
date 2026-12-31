"""Ask a person before a run pushes files that run by themselves.

    python -m workflow.deploy.push_guard <job_dir>/mcp.json   (Claude Code PreToolUse hook, Bash)

A workflow file runs in CI as soon as it is pushed. A committed Claude
setting, hook, MCP server or editor task runs on the next computer that opens
the branch. A run that a web page or an issue talked into adding one would
have it running before anyone read the diff. So before a command that pushes,
this hook lists the branch's changes and, when such a file is among them, asks
the person and waits. It asks as a question, not as a permission: "Allow all"
answers permissions.

An approval is for the file as it was shown and lasts for the run. A skill's
text and pictures aren't asked about unless they grant tools or run commands
(repo_config.only_describes): runs keep such notes up to date all the time.

It reads the command's words and doesn't run it, so a push hidden inside a
script gets past. It catches a run that was misled, not one built to get out.

Prints the refusal as the hook's JSON output, or nothing to let the command go
ahead. A person who can't be asked is a refusal too.
"""

import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Dict, List, NamedTuple, Optional

APPROVE, REFUSE = "Push it", "Don't push"
APPROVED_FILE = "pushes-approved.json"
# As long as Claude Code's timer goes on in one piece: a person can take days.
TIMEOUT_SECONDS = 7 * 24 * 60 * 60
MAX_DIFF = 12_000
GIT_TIMEOUT = 60
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"

# git's own options that take the next word as their value.
GIT_VALUE_OPTIONS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env"}
SEPARATORS = "();<>|&\n"
# Commands that commit nothing. Beside any other one, what isn't committed yet
# counts as part of the push.
READERS = {"cd", "echo", "printf", "tail", "head", "cat", "grep", "rg", "tee", "true", "sleep", "pwd"}
GIT_READERS = {"push", "fetch", "status", "log", "diff", "show", "rev-parse", "remote", "branch"}
SKILL_DOCS = {".md", ".txt", ".png", ".jpg", ".jpeg", ".gif", ".webp"}
PUSH_WORDS = re.compile(r"\bgit\b.*\bpush\b|\bwf\b.*\bdone\b|\bgh\b.*\bpr\b.*\bcreate\b|task-git\.sh")


class GitError(Exception):
    """git couldn't say what a push changes."""


class Push(NamedTuple):
    folder: Path
    refs: List[str]  # named on the command line, beside what is checked out


def questions_for(mcp_config: Path):
    # Imported late: this hook runs before every command, most push nothing.
    from workflow.deploy.steer_hook import questions_for as connect
    return connect(mcp_config)


# --- the command ------------------------------------------------------------

def _simple_commands(command: str) -> List[List[str]]:
    """The command line's parts between `;`, `&&`, `|` and the like, as words."""
    lexer = shlex.shlex(command.replace("\\\n", " "), posix=True, punctuation_chars=SEPARATORS)
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    parts: List[List[str]] = [[]]
    redirect = False
    for word in lexer:
        if word and all(char in SEPARATORS for char in word):
            # `2>&1` and `> file` belong to the command they follow.
            redirect = set(word) <= set("<>&") and word.strip("&") != ""
            if not redirect:
                parts.append([])
        elif redirect:
            redirect = False  # the file's name
        else:
            parts[-1].append(word)
    return [part for part in parts if part]


def _git_command(words: List[str]) -> tuple:
    """(subcommand, its arguments, the -C folder) of the words after `git`."""
    folder, i = "", 0
    while i < len(words) and words[i].startswith("-"):
        if words[i] == "-C" and i + 1 < len(words):
            folder = os.path.join(folder, os.path.expanduser(words[i + 1]))
        i += 2 if words[i] in GIT_VALUE_OPTIONS else 1
    return (words[i] if i < len(words) else ""), words[i + 1:], folder


def pushes(command: str, cwd: Path) -> tuple:
    """(the pushes in a command line, whether it may also commit)."""
    found: List[Push] = []
    commits = False
    # $(...) is a command line of its own, and one word of this one.
    while inner := re.search(r"\$\(([^()]*)\)", command):
        nested, more = pushes(inner.group(1), cwd)
        found += nested
        commits |= bool(nested) and more
        command = command[:inner.start()] + "$_" + command[inner.end():]
    try:
        parts = _simple_commands(command)
    except ValueError:  # an unclosed quote: go by the words
        return (found + [Push(cwd, [])] if PUSH_WORDS.search(command) else found), True
    for words in parts:
        name = PurePosixPath(words[0]).name
        if name in ("cd", "pushd") and len(words) > 1:
            cwd = cwd / os.path.expanduser(words[-1])
        commits |= not (name in READERS or name == "git" and _git_command(words[1:])[0] in GIT_READERS
                        or name == "gh")
        for i, word in enumerate(words):
            name, rest = PurePosixPath(word).name, words[i + 1:]
            if name == "git":
                subcommand, args, folder = _git_command(rest)
                if subcommand == "push":
                    refs = [arg.lstrip("+").split(":")[0] for arg in args if not arg.startswith("-")]
                    found.append(Push(cwd / folder, [ref for ref in refs if ref]))
            elif (name == "wf" and next((w for w in rest if not w.startswith("-")), "") == "done"
                  or name == "task-git.sh" and rest[:1] == ["push"]
                  or name == "gh" and rest[:2] == ["pr", "create"]):
                found.append(Push(cwd, []))
            elif (i and re.fullmatch(r"-\w*c", words[i - 1]) or i and words[i - 1] == "eval"
                  or "$(" in word or "`" in word):
                # A command line inside this one: sh -c '...', "$(...)".
                inner = re.sub(r"\$\(|[`)]", ";", word) if "$(" in word or "`" in word else word
                if inner != command:
                    nested, more = pushes(inner, cwd)
                    found += nested
                    commits |= bool(nested) and more
    return found, commits


def is_push(command: str) -> bool:
    return bool(pushes(command, Path("/"))[0])


# --- the changes ------------------------------------------------------------

def _git(folder: Path, *args: str) -> Optional[bytes]:
    """A git command's output, None if it failed."""
    try:
        done = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, timeout=GIT_TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


def _names(top: Path, *args: str) -> List[str]:
    """The paths a git command lists (with its -z)."""
    output = _git(top, *args)
    if output is None:
        raise GitError(f"git {args[0]} failed in {top}")
    return [os.fsdecode(name) for name in output.split(b"\0") if name]


def _base(top: Path, ref: str) -> str:
    """Where `ref` left the remote's default branch: what is before it is there already."""
    for branch in ("origin/HEAD", "origin/main", "origin/master"):
        found = _git(top, "merge-base", branch, ref)
        if found:
            return found.decode().strip()
    return EMPTY_TREE


def _blob_id(path: Path) -> str:
    """The id git gives the file's content, so it stays the same once committed."""
    try:
        data = os.fsencode(os.readlink(path)) if path.is_symlink() else path.read_bytes()
    except OSError:
        return "deleted"
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def runs_by_itself(path: str) -> bool:
    """Whether a file at `path` is run by CI, Claude Code or an editor without anyone starting it."""
    # A Mac opens .Claude as .claude, and a link by that name leads to a folder.
    parts = PurePosixPath(path.lower()).parts
    return (".claude" in parts or parts[-1] in (".mcp.json", "hooks.json", ".vscode")
            or parts[-2:] == (".vscode", "tasks.json")
            or parts[:2] == (".github", "workflows"))


def _is_skill_doc(path: str, content: Optional[bytes]) -> bool:
    """A skill's text or picture that grants and runs nothing."""
    from workflow.deploy.repo_config import only_describes
    pure = PurePosixPath(path)
    parts = pure.parts
    if ".claude" not in parts or parts[parts.index(".claude") + 1:][:1] != ("skills",):
        return False
    if pure.suffix.lower() not in SKILL_DOCS:
        return False
    if pure.suffix.lower() != ".md" or content is None:
        return True
    return only_describes(content.decode("utf-8", errors="replace"))


class Changes(NamedTuple):
    files: Dict[str, set]  # path -> the ids of its content in this push
    diff: str


def changes(push: Push, uncommitted: bool) -> Changes:
    """The files in this push that run by themselves, and their diff. Raises GitError."""
    files: Dict[str, set] = {}
    diffs = []
    if not push.folder.is_dir():
        raise GitError(f"there is no folder {push.folder}; name the folder in full, without variables, "
                       "in a command of its own")
    found = _git(push.folder, "rev-parse", "--show-toplevel")
    if not found:
        return Changes(files, "")
    top = Path(os.fsdecode(found.rstrip(b"\n")))

    def add(path: str, blob: str, content) -> None:
        if runs_by_itself(path) and not _is_skill_doc(path, content()):
            files.setdefault(path, set()).add(blob)

    commits = []
    for ref in ("HEAD", *push.refs):
        commit = _git(top, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}")
        if commit and commit.decode().strip() not in commits:
            commits.append(commit.decode().strip())
    for commit in commits:
        base = _base(top, commit)
        for path in _names(top, "diff", "--name-only", "--no-renames", "-z", base, commit):
            blob = _git(top, "rev-parse", "--verify", "--quiet", f"{commit}:{path}")
            add(path, blob.decode().strip() if blob else "deleted",
                lambda: _git(top, "cat-file", "blob", f"{commit}:{path}"))
        if files:
            diffs.append(_git(top, "diff", "--no-ext-diff", "--no-textconv", base, commit, "--", *files))
    if uncommitted:
        # No commit yet in a new repository.
        last = "HEAD" if _git(top, "rev-parse", "--verify", "--quiet", "HEAD") else EMPTY_TREE
        edited = _names(top, "diff", "--name-only", "--no-renames", "-z", last)
        untracked = _names(top, "ls-files", "--others", "--exclude-standard", "-z")
        for path in (*edited, *untracked):
            file = top / path
            add(path, _blob_id(file), lambda: file.read_bytes() if file.is_file() else None)
        shown = [path for path in edited if path in files]
        if shown:
            diffs.append(_git(top, "diff", "--no-ext-diff", "--no-textconv", last, "--", *shown))
        for path in untracked:
            if path in files and (top / path).is_file():
                # git diff leaves these out.
                lines = (top / path).read_bytes()[:MAX_DIFF].splitlines()
                diffs.append(b"\n".join([b"new file " + os.fsencode(path), *(b"+" + line for line in lines)]))
    return Changes(files, "\n".join(diff.decode("utf-8", errors="replace") for diff in diffs if diff))


# --- the person -------------------------------------------------------------

def _load(path: Path) -> set:
    try:
        return set(json.loads(path.read_text()))
    except (OSError, ValueError, TypeError):
        return set()


def refusal(found: List[Push], uncommitted: bool, mcp_config: Path) -> Optional[str]:
    """Why these pushes can't go ahead, None if they can. Asks the person when
    it has to, and waits for the answer."""
    from workflow.deploy.agent_mcp import JobCancelled

    approved_file = mcp_config.parent / APPROVED_FILE
    approved = _load(approved_file)
    asking: Dict[str, set] = {}
    diffs = []
    for push in found:
        try:
            files, diff = changes(push, uncommitted)
        except GitError as e:
            return f"Not pushed: what it changes could not be checked ({e})."
        new = {path: ids for path, ids in files.items() if not {f"{path} {i}" for i in ids} <= approved}
        if new:
            diffs.append(diff)
        for path, ids in new.items():
            asking.setdefault(path, set()).update(ids)
    if not asking:
        return None
    names = "\n".join(f"- {path}" + (" (deleted)" if ids == {"deleted"} else "")
                      for path, ids in sorted(asking.items()))
    what = f"files that run by themselves, in CI or when someone opens the repository:\n{names}"
    questions = questions_for(mcp_config)
    try:
        if questions is None:
            raise OSError("no connection to NotesGraph")
        questions.job_dir = mcp_config.parent  # marks the run as waiting for a person
        diff = "\n".join(diffs)
        answer = questions.ask(
            "question", f"This push changes {what}\nPush it?",
            detail=(diff[:MAX_DIFF] + "\n(cut here; the rest is in the branch)" if len(diff) > MAX_DIFF else diff) or None,
            options=[APPROVE, REFUSE],
            # Should the run be suspended while it waits: approved then, they
            # are added to APPROVED_FILE and the push is made again.
            waiting={"approveWith": APPROVE,
                     "approvals": sorted(f"{path} {i}" for path, ids in asking.items() for i in ids)},
        ).get("answer") or ""
    except JobCancelled as e:
        return f"Not pushed, and stop here: {e}."
    except Exception as e:  # noqa: BLE001 - whatever went wrong, nobody said yes
        return (f"Not pushed: it changes {what}\nThat needs the user's yes, and they could not be asked "
                f"({e}). Wait a minute and try once more. If it fails again, say in the task's note that "
                "the push is waiting for them.")
    if answer.strip() != APPROVE:
        return (f"The user did not approve this push. It changes {what}\nTheir answer: "
                f"{answer.strip() or 'none'}\nTake those changes out, or do what they say, before pushing again.")
    approve(mcp_config.parent, {f"{path} {i}" for path, ids in asking.items() for i in ids})
    return None


def approve(job_dir: Path, keys) -> None:
    """Let these files, as they are ("<path> <blob id>"), be pushed for the
    rest of the run."""
    path = job_dir / APPROVED_FILE
    path.write_text(json.dumps(sorted(_load(path) | set(keys))))


def main(argv: Optional[list] = None, stdin=None, stdout=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    hook_input = json.loads(stdin.read() or "{}")
    command = str((hook_input.get("tool_input") or {}).get("command") or "")
    found, commits = pushes(command, Path(hook_input.get("cwd") or os.getcwd()))
    if not found:
        return 0
    reason = refusal(found, commits, Path(argv[0]))
    if reason:
        stdout.write(json.dumps({"hookSpecificOutput": {
            "hookEventName": "PreToolUse", "permissionDecision": "deny",
            "permissionDecisionReason": reason}}))
        stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())

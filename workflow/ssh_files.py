"""Which files a command run over ssh made or changed, and bringing one of them here (for workflow/ssh_daemon.py).

After a command, a second one goes over the same connection and looks, in the folders the command had to do with, for
files changed since it started. The command's own shell is not touched. The remote clock is read by the same look, so
the two machines' clocks need not agree; only `find` and `stat` are needed there, GNU's, BSD's or busybox's.
"""

import posixpath
import re
import shlex
from typing import Dict, List, Optional, Set, Tuple

# The most seconds the look for files takes on the far side, and in all.
LOOK_REMOTE_SECONDS = 3
LOOK_SECONDS = 6
# A look slower than this has its folders looked at less deep from then on.
SLOW_SECONDS = 1.5
DEPTH = 8
SHALLOW = 2
# The most files a result lists (each is a line the agent reads), and the most looked at.
MAX_FILES = 40
MAX_SEEN = 2000
MAX_NAMED = 24
# The most of a file that is brought here, and how long that may take.
MAX_FETCH = 32 << 20
FETCH_SECONDS = 25

SKIPPED = [".git", ".hg", ".svn", "node_modules", "__pycache__", ".cache", ".venv", "venv", ".tox", ".mypy_cache",
           ".pytest_cache", ".ruff_cache", ".npm", ".cargo", ".rustup", ".gradle", "site-packages", "target"]
# Commands that change no file, whatever they are given.
READERS = {"cat", "ls", "ll", "pwd", "echo", "printf", "head", "tail", "grep", "egrep", "fgrep", "rg", "wc", "stat", "file",
           "which", "whoami", "id", "hostname", "uname", "date", "uptime", "ps", "df", "du", "free", "env", "printenv",
           "cut", "tr", "diff", "cmp", "md5sum", "sha256sum", "nvidia-smi", "lsof", "ss", "netstat", "sleep", "true",
           "test", "cd", "export"}
BACKGROUND = re.compile(r"(?<![&>|])&(?![&>\d])|\b(nohup|setsid|disown|tmux|screen|at|systemd-run)\b")
QUOTED = re.compile(r"'([^'\n]*/[^'\n]*)'|\"([^\"\n$`]*/[^\"\n$`]*)\"")
WORD = re.compile(r"[^\s'\"`;|&<>()=,\\]*/[^\s'\"`;|&<>()=,\\]*")


def only_reads(command: str) -> bool:
    """Whether `command` can be told to change no file: it is made of commands that never do."""
    if any(c in command for c in ">`") or "$(" in command or BACKGROUND.search(command):
        return False
    for part in re.split(r"[;|&\n]+", command):
        words = part.split()
        if words and words[0] not in READERS:
            return False
    return True


def starts_background(command: str) -> bool:
    return bool(BACKGROUND.search(command))


def named_paths(command: str) -> List[str]:
    """The paths `command` names, as written (`~` too)."""
    found: List[str] = []
    rest = QUOTED.sub(lambda m: found.append(m.group(1) or m.group(2)) or " ", command)
    found += WORD.findall(rest)
    kept: List[str] = []
    for p in found:
        p = p.split(":", 1)[-1] if re.match(r"^[\w.@-]+:/(?!/)", p) else p
        p = re.sub(r"^\$(HOME|\{HOME\})/", "~/", p)
        if "$" in p:
            continue
        if re.search(r"[*?\[{]", p):
            # (Of a pattern, the folder it is looked for in.)
            p = re.split(r"[*?\[{]", p)[0].rpartition("/")[0]
        if not p or "://" in p or p.startswith("//") or p.strip("/.~") == "" or "\0" in p or "\n" in p or p.startswith("-"):
            continue
        if re.match(r"^/(proc|sys|dev)(/|$)", p) or (p.startswith("~") and not p.startswith("~/")):
            continue
        if p not in kept:
            kept.append(p)
    return kept[:MAX_NAMED]


def _quoted(path: str) -> str:
    return '"$HOME"/' + shlex.quote(path[2:]) if path.startswith("~/") else shlex.quote(path)


def look_script(token: str, minutes: int, folders: List[str], named: List[str], shallow: Set[str]) -> str:
    """The remote command that lists files changed in the last `minutes`: in `folders` (absolute; the first is where
    the `named` paths are relative to), and those named, or in the folders named."""
    prune = " -o ".join(f"-name {shlex.quote(n)}" for n in SKIPPED)
    lines = [
        # (The user's shell there may be any; the rest is for sh.)
        f"cd {shlex.quote(folders[0])} 2>/dev/null",
        "T=; command -v timeout >/dev/null 2>&1 && T='timeout %d'" % LOOK_REMOTE_SECONDS,
        "if stat -c %Y / >/dev/null 2>&1; then S='stat -c'; F='%Y %W %s %n'; else S='stat -f'; F='%m %B %z %N'; fi",
        "look() { d=$1; shift; $T find \"$@\" -maxdepth $d \\( -type d \\( " + prune + " \\) -prune \\) -o "
        f"-type f -mmin -{minutes} -exec $S \"$F\" {{}} + 2>/dev/null; }}",
        f"echo {token} \"$(id -un)\"",
        "{",
    ]
    for p in named:
        # A path the command names is looked at itself; a folder, as deep as the others.
        q = _quoted(p)
        lines.append(f"if [ -f {q} ]; then look 0 {q}; elif [ -d {q} ]; then look {SHALLOW if p in shallow else DEPTH} {q}; fi")
    for f in folders:
        q = shlex.quote(f)
        depth = SHALLOW if f in shallow else DEPTH
        # A home folder, or the whole disk, is too large to be gone through after each command.
        lines.append(f"D={depth}; [ {q} = \"$HOME\" ] && D={SHALLOW}; [ {q} = / ] && D=1; look $D {q}")
    lines += [f"}} | head -n {MAX_SEEN}", f"echo {token} \"$(date +%s)\""]
    return "exec sh -c " + shlex.quote("\n".join(lines))


def parse_look(token: str, out: str, elapsed: float, cwd: str) -> Tuple[Optional[str], List[tuple]]:
    """Who the user is there, and (path, new, size, mtime) of each file changed in the last `elapsed` seconds, counted
    by the remote clock back from the end of the look. `new` is None where the disk does not say when files were made."""
    user, end, rows = None, None, []
    inside = False
    for line in out.split("\n"):
        if line.startswith(token + " "):
            if not inside:
                user, inside = line[len(token) + 1:].strip() or None, True
            else:
                end = line[len(token) + 1:].strip()
            continue
        parts = line.split(" ", 3)
        if inside and len(parts) == 4 and parts[0].isdigit() and parts[2].isdigit():
            rows.append(parts)
    if end is None or not end.isdigit():
        return user, []
    since = int(int(end) - elapsed)
    found: Dict[str, tuple] = {}
    for mtime, born, size, path in rows:
        if int(mtime) < since:
            continue
        path = posixpath.normpath(posixpath.join(cwd, path))
        new = int(born) >= since if born.isdigit() and int(born) > 0 else None
        found[path] = (path, new, int(size), int(mtime))
    return user, list(found.values())


def lines_of(files: List[tuple]) -> List[str]:
    """`files` as a result lists them, newest last: `A 120 /srv/app/new.txt` (made; its bytes), `M` for changed."""
    kept = sorted(files, key=lambda f: (f[3], f[0]))[-MAX_FILES:]
    return [f"{'A' if new else 'M'} {size} {path}" for path, new, size, _ in kept]


def fetch_script(token: str, path: str, most: int) -> str:
    q = shlex.quote(path)
    return "exec sh -c " + shlex.quote(
        f"if [ -d {q} ]; then echo {token} folder; elif [ ! -e {q} ]; then echo {token} missing; "
        f"elif [ ! -f {q} ]; then echo {token} special; elif [ ! -r {q} ]; then echo {token} unreadable; "
        f"else echo {token} $(wc -c < {q}); head -c {most} < {q}; fi")


def parse_fetch(token: str, out: bytes) -> Tuple[str, bytes]:
    """What the far side said of the file (its size, or why not), and its bytes. (A login script may print first.)"""
    needle = token.encode() + b" "
    at = out.find(needle)
    if at < 0:
        return "", b""
    end = out.find(b"\n", at)
    return out[at + len(needle):end].decode(errors="replace").strip(), out[end + 1:]

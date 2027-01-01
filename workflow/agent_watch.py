"""What an agent session on this machine did, for an editor to show.

Gale (the editor) shows what an agent changed: its activity, read off the
harness's own transcript, and the files of its repository as they are
against the last commit. The transcript and the files are on the machine
the agent runs on, so this machine answers for them:

  - a Gale on this machine asks the capture proxy (POST /_wf/watch), and
    may ask about any session here;
  - a Gale elsewhere asks over a `watch` data channel to one session
    (workflow.deploy.session_direct), and is answered only about that
    session: its own transcripts and the files of its own repository.

Requests and replies are JSON objects. A request names an `op`:

  sessions                      the conversations of a wf session (`wf`), or
                                the latest ones on this machine: each with
                                its wf session, folder, title, size and time
  transcript  id, from          the transcript of conversation `id` from byte
                                `from`, at most MAX_CHUNK bytes, in whole lines
  changes     id, paths?        the changed files, against HEAD, of each
                                repository the session works in: its own
                                folder's, and that of each of `paths` (files
                                or folders) that its transcript names
  file        id, root, path,   a file of one of those repositories: as it is
              rev?              now and at HEAD (or at `rev` and before it)
  log         id, root, since,  the commits made in one of them meanwhile
              until
  peek        wf, path          a file (its first MAX_PEEK bytes, in base64)
                                or a folder (what is in it), by its absolute
                                path: one in the session's folder or in a
                                repository it works in, or one its transcript
                                names
  fetch       wf, remote, path  a file on another machine that the session made
                                or changed over ssh: `remote` (`user@host`) and
                                `path` as a result of its ssh tools named them;
                                its bytes in base64, brought here by the ssh
                                daemon (workflow.ssh_daemon)
  pasted      wf, n             the picture pasted into the session as
                                [Image #n], from its latest conversation that
                                has one: its media type and its bytes in base64

A reply has `ok`, and `error` when it is not ok.

Which wf session a conversation belongs to is learned by the proxy: a
harness wf starts names its session in a header of every request
(ai_sessions.tag_requests), and the proxy writes each new pairing to LINKS.
Nothing here writes anything else, runs anything but git (and, for `fetch`,
asks the ssh daemon, which is started if it is not running), or reads a file
outside a session's folders unless its transcript names it.
"""
from __future__ import annotations

import base64
import glob
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional

LINKS = Path.home() / ".wf" / "state" / "agent-links.jsonl"
# The most transcript bytes sent in one reply.
MAX_CHUNK = 1 << 20
# The largest file sent whole; a larger one is said to be too large.
MAX_FILE = 2 << 20
GIT_TIMEOUT = 20
MAX_COMMITS = 200
# The harness's own id for a conversation, which names its transcript file.
CONVERSATION = re.compile(r"^[A-Za-z0-9-]{8,64}$")
WF_SESSION = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
REV = re.compile(r"^[0-9a-fA-F]{4,64}$")
# How far from a transcript's end its title is looked for.
TITLE_TAIL = 512 << 10
# The most of a file a peek gives, and the most of a folder it lists.
MAX_PEEK = 8 << 20
MAX_LISTED = 500
# The most paths a request may name.
MAX_PATHS = 400

_lock = threading.Lock()


# ── which conversations a wf session has had ─────────────────────────────────

def record_link(wf_session: str, conversation: str, path: Optional[Path] = None) -> bool:
    """Remember that `conversation` is one of `wf_session`'s. True when it was new."""
    path = path or LINKS
    if not WF_SESSION.match(wf_session or "") or not CONVERSATION.match(conversation or ""):
        return False
    with _lock:
        if any(l["wf"] == wf_session and l["id"] == conversation for l in read_links(path)):
            return False
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a") as f:
            f.write(json.dumps({"wf": wf_session, "id": conversation, "at": time.time()}) + "\n")
    return True


def read_links(path: Optional[Path] = None) -> list:
    """Every pairing recorded, oldest first."""
    path = path or LINKS
    links = []
    try:
        with open(path) as f:
            for line in f:
                try:
                    l = json.loads(line)
                except ValueError:
                    continue
                if isinstance(l, dict) and isinstance(l.get("wf"), str) and isinstance(l.get("id"), str):
                    links.append(l)
    except OSError:
        pass
    return links


def conversations_of(wf_session: str, path: Optional[Path] = None) -> list:
    """The conversations of `wf_session`, oldest first."""
    return [l["id"] for l in read_links(path) if l["wf"] == wf_session]


# ── where a conversation's transcript is ─────────────────────────────────────

def config_dirs() -> list:
    """The Claude Code config folders on this machine: the default, each one
    a project of wf's is set to, and any other ~/.claude-* there is."""
    home = Path.home()
    found = [home / ".claude"]
    if os.environ.get("CLAUDE_CONFIG_DIR"):
        found.append(Path(os.environ["CLAUDE_CONFIG_DIR"]).expanduser())
    found += [Path(p) for p in glob.glob(str(home / ".claude-*")) if os.path.isdir(p)]
    try:
        from workflow.config import load_effective_config
        for project in (load_effective_config().get("projects") or {}).values():
            if isinstance(project, dict) and project.get("claude_config_dir"):
                found.append(Path(project["claude_config_dir"]).expanduser())
    except Exception:
        pass
    unique = []
    for d in found:
        if d not in unique:
            unique.append(d)
    return unique


def transcript_path(conversation: str, dirs: Optional[list] = None) -> Optional[Path]:
    """The transcript file of `conversation`, if it is on this machine."""
    if not CONVERSATION.match(conversation or ""):
        return None
    for d in dirs if dirs is not None else config_dirs():
        for hit in glob.glob(str(Path(d) / "projects" / "*" / f"{conversation}.jsonl")):
            return Path(hit)
    return None


def transcript_cwd(path: Path) -> Optional[str]:
    """The folder a transcript's session worked in, from its first lines."""
    try:
        with open(path, "rb") as f:
            head = f.read(256 << 10)
    except OSError:
        return None
    for line in head.splitlines():
        try:
            cwd = json.loads(line).get("cwd")
        except (ValueError, AttributeError):
            continue
        if isinstance(cwd, str) and cwd:
            return cwd
    return None


def transcript_title(path: Path) -> str:
    """What a transcript's session is called: the name someone gave it, else the one its harness gave it; empty if
    neither. Titles are written now and then as a session goes, so the last ones are near the end."""
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            f.seek(max(0, size - TITLE_TAIL))
            tail = f.read()
    except OSError:
        return ""
    named, guessed = "", ""
    for line in tail.splitlines():
        if b"-title" not in line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        if entry.get("type") == "custom-title" and isinstance(entry.get("customTitle"), str):
            named = entry["customTitle"]
        elif entry.get("type") == "ai-title" and isinstance(entry.get("aiTitle"), str):
            guessed = entry["aiTitle"]
    return (named or guessed).strip()


# ── git ──────────────────────────────────────────────────────────────────────

def _git(cwd: str, *args: str, binary: bool = False):
    out = subprocess.run(["git", "-C", cwd, "--no-optional-locks", *args], capture_output=True,
                         timeout=GIT_TIMEOUT)
    if out.returncode != 0:
        return None
    return out.stdout if binary else out.stdout.decode("utf-8", "replace")


def repo_root(cwd: str) -> Optional[str]:
    if not cwd or not os.path.isdir(cwd):
        return None
    top = _git(cwd, "rev-parse", "--show-toplevel")
    return top.strip() if top else None


def inside(root: str, rel: str) -> Optional[str]:
    """`rel` as a path in `root`, or None if it would leave it."""
    if not rel or "\x00" in rel:
        return None
    full = os.path.realpath(os.path.join(root, rel))
    real_root = os.path.realpath(root)
    return full if full.startswith(real_root + os.sep) else None


def _text(data: Optional[bytes]):
    """File bytes as text to send: None when there are none, else text or a reason it is not shown."""
    if data is None:
        return None
    if len(data) > MAX_FILE:
        return {"skipped": "too large", "bytes": len(data)}
    if b"\x00" in data[:8000]:
        return {"skipped": "binary", "bytes": len(data)}
    return data.decode("utf-8", "replace")


def changes(root: str) -> dict:
    """The files of `root` that differ from HEAD (and those git does not know yet)."""
    out = _git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all")
    if out is None:
        return {"ok": False, "error": "not a git repository"}
    files = []
    fields = out.split("\x00")
    i = 0
    while i < len(fields):
        f = fields[i]
        i += 1
        if len(f) < 4:
            continue
        x, y, path = f[0], f[1], f[3:]
        if x in "RC" or y in "RC":
            i += 1  # the old path of a rename or copy
        if path.endswith("/"):
            continue  # a repository nested in this one
        code = "M"
        if x in "?A":
            code = "A"
        elif "D" in (x, y):
            code = "D"
        elif "R" in (x, y):
            code = "R"
        files.append({"path": path, "code": code})
    # Lines added and removed in each tracked file ("-" for a binary one, left out).
    counts = {}
    for entry in (_git(root, "diff", "--numstat", "-z", "HEAD") or "").split("\x00"):
        parts = entry.split("\t")
        if len(parts) == 3 and parts[0].isdigit():
            counts[parts[2]] = (int(parts[0]), int(parts[1]))
    for f in files:
        f["added"], f["removed"] = counts.get(f["path"], (None, None))
        try:
            f["mtime"] = os.stat(os.path.join(root, f["path"])).st_mtime
        except OSError:
            f["mtime"] = None
    branch = (_git(root, "branch", "--show-current") or "").strip()
    head = (_git(root, "rev-parse", "HEAD") or "").strip()
    return {"ok": True, "root": root, "branch": branch, "head": head, "files": files}


def file_versions(root: str, rel: str, rev: Optional[str] = None) -> dict:
    """A file now and at HEAD; or, with `rev`, at that commit and before it."""
    full = inside(root, rel)
    if full is None:
        return {"ok": False, "error": "not a file of the repository"}
    rel = os.path.relpath(full, os.path.realpath(root))
    if rev is not None:
        if not REV.match(rev):
            return {"ok": False, "error": "not a commit"}
        after = _git(root, "show", f"{rev}:{rel}", binary=True)
        before = _git(root, "show", f"{rev}^:{rel}", binary=True)
        return {"ok": True, "path": rel, "rev": rev, "before": _text(before), "after": _text(after)}
    try:
        with open(full, "rb") as f:
            now = f.read(MAX_FILE + 1)
    except OSError:
        now = None
    head = _git(root, "show", f"HEAD:{rel}", binary=True)
    return {"ok": True, "path": rel, "head": _text(head), "now": _text(now)}


def log(root: str, since: float, until: float) -> dict:
    """The commits made in `root` between `since` and `until` (seconds since 1970), newest first."""
    out = _git(root, "log", f"--since=@{int(since)}", f"--until=@{int(until) + 1}", f"--max-count={MAX_COMMITS}",
               "--name-status", "-z", "--format=%x01%H%x00%ct%x00%s")
    if out is None:
        return {"ok": False, "error": "not a git repository"}
    commits = []
    for record in out.split("\x01")[1:]:
        parts = [p for p in record.split("\x00")]
        if len(parts) < 3:
            continue
        rev, when, subject = parts[0].strip(), parts[1], parts[2]
        names = [p.strip("\n") for p in parts[3:] if p.strip("\n")]
        files = []
        j = 0
        while j + 1 < len(names):
            status = names[j]
            if status[:1] in "RC" and j + 2 < len(names):
                files.append({"code": status[0], "path": names[j + 2]})
                j += 3
            else:
                files.append({"code": status[:1], "path": names[j + 1]})
                j += 2
        commits.append({"rev": rev, "time": int(when) if when.isdigit() else 0, "subject": subject, "files": files})
    return {"ok": True, "commits": commits}


# ── answering ────────────────────────────────────────────────────────────────

def read_transcript(path: Path, start: int) -> dict:
    """At most MAX_CHUNK bytes of a transcript from `start`, ending at a line's end."""
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            f.seek(max(0, min(start, size)))
            data = f.read(MAX_CHUNK)
    except OSError as e:
        return {"ok": False, "error": f"cannot read the transcript: {e.strerror}"}
    if start > size:
        start, data = 0, b""  # the file was replaced: start over
    end = data.rfind(b"\n") + 1
    if end == 0 and len(data) == MAX_CHUNK:
        # One line longer than a chunk: it goes in pieces, each cut between characters.
        end = len(data)
        while end > 0 and (data[end - 1] & 0xC0) == 0x80:
            end -= 1
        if end > 0 and data[end - 1] >= 0xC0:
            end -= 1
    return {"ok": True, "from": start, "size": size, "text": data[:end].decode("utf-8", "replace")}


class Watch:
    """Answers requests, about one wf session (`scope`) or, with none, about all of this machine's."""

    def __init__(self, scope: Optional[str] = None, links: Optional[Path] = None, dirs: Optional[list] = None):
        self.scope = scope
        self.links = links
        self.dirs = dirs
        self._paths: dict = {}
        # conversation -> the repositories it may be answered about.
        self._roots: dict = {}
        # transcript -> (its size, its title) when last read.
        self._titles: dict = {}
        # conversation -> the paths its transcript has been found to name, and those it has not.
        self._named: dict = {}

    def _allowed(self, conversation: str) -> bool:
        return self.scope is None or conversation in conversations_of(self.scope, self.links)

    def _path(self, conversation: str) -> Optional[Path]:
        if conversation not in self._paths:
            self._paths[conversation] = transcript_path(conversation, self.dirs)
        return self._paths[conversation]

    def _roots_of(self, conversation: str, paths=()) -> list:
        """The repositories `conversation` works in: its own folder's, and those of the `paths` its transcript names.
        A path the transcript does not name is not looked at: this is what keeps a viewer of one session from asking
        about any folder on the machine."""
        roots = self._roots.setdefault(conversation, [])
        transcript = self._path(conversation)
        if not transcript:
            return roots
        cwd = transcript_cwd(transcript) or ""
        if not roots and cwd:
            own = repo_root(cwd)
            if own:
                roots.append(own)
        named, unnamed, size = self._named.setdefault(conversation, (set(), set(), [0]))
        try:
            grown = transcript.stat().st_size
        except OSError:
            grown = size[0]
        if grown != size[0]:
            # The transcript has grown: what it did not name, it may name now.
            size[0] = grown
            unnamed.clear()
        fresh = [p for p in paths if isinstance(p, str) and p.startswith("/") and p not in named and p not in unnamed][:MAX_PATHS]
        if fresh:
            try:
                text = transcript.read_bytes()
            except OSError:
                text = b""
            for p in fresh:
                rel = os.path.relpath(p, cwd) if cwd else p
                if p.encode() in text or (not rel.startswith("..") and rel.encode() in text):
                    named.add(p)
                    folder = p if os.path.isdir(p) else os.path.dirname(p)
                    root = repo_root(folder)
                    if root and root not in roots:
                        roots.append(root)
                else:
                    unnamed.add(p)
        return roots

    def _root(self, conversation: str, asked) -> Optional[str]:
        """`asked`, if it is one of the repositories `conversation` works in."""
        roots = self._roots_of(conversation)
        if asked is None:
            return roots[0] if roots else None
        return asked if asked in roots else None

    def _peek(self, conversations: list, path) -> dict:
        if not isinstance(path, str) or not path.startswith("/") or "\0" in path:
            return {"ok": False, "error": "a path to peek at is absolute"}
        real = os.path.realpath(path)
        if not any(self._may_see(c, path, real) for c in conversations):
            return {"ok": False, "error": "not a file this session has to do with"}
        if os.path.isdir(real):
            try:
                names = sorted(os.listdir(real), key=str.lower)
            except OSError as e:
                return {"ok": False, "error": e.strerror or str(e)}
            entries = [n + ("/" if os.path.isdir(os.path.join(real, n)) else "") for n in names[:MAX_LISTED]]
            return {"ok": True, "path": real, "folder": True, "entries": entries, "more": len(names) > MAX_LISTED}
        try:
            size = os.path.getsize(real)
            with open(real, "rb") as f:
                data = f.read(MAX_PEEK)
        except OSError as e:
            return {"ok": False, "error": e.strerror or str(e)}
        return {"ok": True, "path": real, "size": size, "data": base64.b64encode(data).decode("ascii")}

    def _may_see(self, conversation: str, path: str, real: str) -> bool:
        """Whether `path` (`real`, with its links followed) is in the folder `conversation` worked in or a repository
        of its, or is named by its transcript."""
        transcript = self._path(conversation)
        if not transcript:
            return False
        cwd = transcript_cwd(transcript)
        for folder in ([cwd] if cwd else []) + self._roots_of(conversation):
            base = os.path.realpath(folder)
            if real == base or real.startswith(base.rstrip("/") + "/"):
                return True
        try:
            text = transcript.read_bytes()
        except OSError:
            return False
        return path.encode() in text or real.encode() in text

    def _fetch(self, conversations: list, remote, path) -> dict:
        if not isinstance(remote, str) or "@" not in remote or not isinstance(path, str) or not path.startswith("/") or "\0" in path:
            return {"ok": False, "error": "a file to fetch is named by its user@host and its absolute path"}
        if not any(self._told_of(c, remote, path) for c in conversations):
            return {"ok": False, "error": "not a file this session made or changed over ssh"}
        from workflow import ssh_files, ssh_mcp
        try:
            return {"ok": True, **ssh_mcp.call("fetch", ssh_files.FETCH_SECONDS + 3, remote=remote, path=path)}
        except ssh_mcp.DaemonError as e:
            why = str(e)
            if why == "unknown op":
                why = "the ssh daemon running on this machine is an older one, which cannot fetch files: it has to be restarted"
            return {"ok": False, "error": why}
        except (OSError, ValueError) as e:
            return {"ok": False, "error": f"the ssh daemon did not answer: {e or type(e).__name__}"}

    def _told_of(self, conversation: str, remote: str, path: str) -> bool:
        """Whether one line of the transcript (a tool's result is one) names both `remote` and `path`."""
        # (A result is JSON inside the transcript's JSON; its quotes are escaped, so a name with none is as it is.)
        names = [remote.encode(), path.encode()]
        try:
            with open(self._path(conversation), "rb") as f:
                return any(all(n in line for n in names) for line in f)
        except (OSError, TypeError):
            return False

    def _pasted(self, conversations: list, n) -> dict:
        if not isinstance(n, int) or isinstance(n, bool) or n < 1:
            return {"ok": False, "error": "a pasted picture is asked for by its number"}
        for conversation in conversations:
            found = None
            try:
                with open(self._path(conversation), "rb") as f:
                    for line in f:
                        if b'"imagePasteIds"' not in line:
                            continue
                        try:
                            entry = json.loads(line)
                        except ValueError:
                            continue
                        ids = entry.get("imagePasteIds") if isinstance(entry, dict) else None
                        if not isinstance(ids, list) or n not in ids:
                            continue
                        content = (entry.get("message") or {}).get("content")
                        images = [b for b in content if isinstance(b, dict) and b.get("type") == "image"] if isinstance(content, list) else []
                        at = ids.index(n)
                        if at < len(images):
                            found = images[at].get("source") or {}
            except OSError:
                continue
            if found and found.get("type") == "base64" and isinstance(found.get("data"), str):
                return {"ok": True, "media_type": found.get("media_type") or "", "data": found["data"]}
        return {"ok": False, "error": f"no picture pasted as [Image #{n}] is in what was sent: it is sent with the message"}

    def answer(self, request) -> dict:
        try:
            return self._answer(request)
        except subprocess.TimeoutExpired:
            return {"ok": False, "error": "git took too long"}
        except Exception as e:  # a bad request must not take the server down
            return {"ok": False, "error": f"{type(e).__name__}: {e}"}

    def _answer(self, req) -> dict:
        if not isinstance(req, dict):
            return {"ok": False, "error": "a request is an object"}
        op = req.get("op")
        if op == "sessions":
            wf = self.scope or req.get("wf")
            if wf:
                ids = conversations_of(wf, self.links)
                pairs = [(wf, i) for i in ids]
            else:
                recent = read_links(self.links)[-200:]
                pairs = [(l["wf"], l["id"]) for l in reversed(recent)]
            found = []
            for wf_id, conversation in pairs:
                path = self._path(conversation)
                if not path:
                    continue
                st = path.stat()
                known = self._titles.get(path)
                if not known or known[0] != st.st_size:
                    known = self._titles[path] = (st.st_size, transcript_title(path))
                found.append({"id": conversation, "wf": wf_id, "cwd": transcript_cwd(path), "title": known[1],
                              "size": st.st_size, "mtime": st.st_mtime})
            return {"ok": True, "sessions": found}
        if op in ("peek", "pasted", "fetch"):
            wf = req.get("wf") if req.get("wf") is not None else self.scope
            if not isinstance(wf, str) or not wf or (self.scope is not None and wf != self.scope):
                return {"ok": False, "error": "not a session that can be asked about here"}
            # The latest first.
            conversations = [c for c in reversed(conversations_of(wf, self.links)) if self._path(c)]
            if not conversations:
                return {"ok": False, "error": "nothing is known of that session's agent on this machine"}
            if op == "pasted":
                return self._pasted(conversations, req.get("n"))
            if op == "fetch":
                return self._fetch(conversations, req.get("remote"), req.get("path"))
            return self._peek(conversations, req.get("path"))
        conversation = str(req.get("id") or "")
        if not self._allowed(conversation):
            return {"ok": False, "error": "not a conversation of this session"}
        if op == "transcript":
            path = self._path(conversation)
            if not path:
                return {"ok": False, "error": "the transcript is not on this machine"}
            start = req.get("from")
            return read_transcript(path, start if isinstance(start, int) and start >= 0 else 0)
        if op == "changes":
            paths = req.get("paths") if isinstance(req.get("paths"), list) else []
            roots = self._roots_of(conversation, paths)
            if not roots:
                return {"ok": False, "error": "it works in no git repository here"}
            return {"ok": True, "repos": [changes(r) for r in roots]}
        root = self._root(conversation, req.get("root"))
        if not root:
            return {"ok": False, "error": "not a repository this session works in"}
        if op == "file":
            rev = req.get("rev")
            return file_versions(root, str(req.get("path") or ""), rev if isinstance(rev, str) else None)
        if op == "log":
            since, until = req.get("since"), req.get("until")
            if not isinstance(since, (int, float)) or not isinstance(until, (int, float)):
                return {"ok": False, "error": "since and until are seconds since 1970"}
            return log(root, since, until)
        return {"ok": False, "error": f"no such op: {op!r}"}

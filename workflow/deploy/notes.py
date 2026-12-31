"""Read notes out of NotesGraph from the runner's own code.

The notes REST API (`conversation_store.notesgraph`) writes documents but has
no call that reads one back. NotesGraph's MCP endpoint does: it is a plain
stateless JSON-RPC POST, authenticated with the same Personal Access Token
the runner already holds, so the runner can search for a note by title and
read its markdown without an MCP client library.

Used where a run needs something the user wrote down before it starts: the
"Agent rules" note (`jobs.load_agent_rules`) and the "Skill: …" notes that
`wf skill from-notes` turns into SKILL.md files.
"""

import base64
import hashlib
import json
import mimetypes
import re
import urllib.error
import urllib.request
import uuid
from typing import Optional

from workflow.deploy.registry.notesgraph import NotesGraphError, load_token
from workflow.net import NETWORK_ERRORS

DEFAULT_URL = "https://app.notesgraph.com"

# Every write through the MCP server leaves this trailer on the document.
# It is provenance for a person reading the note, not part of what the note
# says, so it is dropped from text handed to an agent or written to a file.
_MCP_STAMP = re.compile(r"\n*>\s*Edited via MCP by [^\n]*(\n>\s*)*\s*$")


# NotesGraph puts text people wrote between tags carrying a nonce made for that
# answer, for a model to read as data. Its header names the tags.
_OPEN_TAG = re.compile(r'<untrusted_(\w+) nonce="(\w+)">')


def _unwrapped(texts: list) -> list:
    """An answer's texts without NotesGraph's untrusted tags and their header.

    wf parses these answers and writes notes back, so it needs the text as it
    is stored. Only tags the header names are taken off: a note that holds
    such a tag of its own keeps it.
    """
    # The header is the first text, or a field of the JSON in it. The tags
    # it names come before anything a note says.
    head = texts[0] if texts else ""
    fields = None
    try:
        fields = json.loads(head)
    except ValueError:
        pass
    said = fields.get("untrusted") if isinstance(fields, dict) else head.split("\n", 1)[0]
    if not isinstance(said, str) or not said.startswith("Each <untrusted_"):
        return texts
    tags = [(f'<untrusted_{kind} nonce="{nonce}">', f'</untrusted_{kind} nonce="{nonce}">')
            for kind, nonce in _OPEN_TAG.findall(said)]

    def bare(value):
        if isinstance(value, str):
            for opened, closed in tags:
                if value.startswith(opened + "\n") and value.endswith("\n" + closed):
                    return value[len(opened) + 1:-len(closed) - 1]
            return value
        if isinstance(value, list):
            return [bare(v) for v in value]
        if isinstance(value, dict):
            return {k: bare(v) for k, v in value.items() if k != "untrusted"}
        return value

    if isinstance(fields, dict):
        return [json.dumps(bare(fields), ensure_ascii=False), *texts[1:]]
    if any(head.endswith("\n" + opened) for opened, _ in tags):
        # A whole note, its closing tag a text of its own: leave it as it is.
        closing = {closed for _, closed in tags}
        return [text for text in texts[1:] if text not in closing]
    out = []
    for text in texts[1:]:
        try:
            value = json.loads(text)
        except ValueError:
            value = None
        out.append(json.dumps(bare(value), ensure_ascii=False)
                   if isinstance(value, dict) else bare(text))
    return out


def strip_mcp_stamp(markdown: str) -> str:
    """The note's text without the "Edited via MCP by …" trailer."""
    return _MCP_STAMP.sub("", markdown or "").rstrip()


def _json_objects(text: str) -> list:
    """Every JSON value in `text`, which NotesGraph's search tools return as
    one object per line, or run together, or as one array."""
    text = (text or "").strip()
    if not text:
        return []
    try:
        whole = json.loads(text)
        return whole if isinstance(whole, list) else [whole]
    except json.JSONDecodeError:
        pass
    decoder = json.JSONDecoder()
    found, at = [], 0
    while at < len(text):
        if text[at].isspace():
            at += 1
            continue
        try:
            value, at = decoder.raw_decode(text, at)
        except json.JSONDecodeError:
            break
        found.append(value)
    return found


def _same_title(a: str, b: str) -> bool:
    return " ".join((a or "").split()).casefold() == " ".join((b or "").split()).casefold()


class NotesReader:
    """Search and read a workspace's notes over its MCP endpoint."""

    def __init__(self, url: str = DEFAULT_URL, workspace: str = "",
                 token: Optional[str] = None, timeout: float = 20.0):
        if not workspace:
            raise ValueError("reading notes needs a workspace id (deploy.notesgraph.workspace)")
        self.url = (url or DEFAULT_URL).rstrip("/")
        self.workspace = workspace
        self.token = token or load_token()
        self.timeout = timeout
        self._next_id = 0

    @property
    def endpoint(self) -> str:
        return f"{self.url}/api/workspaces/{self.workspace}/mcp"

    def call(self, tool: str, arguments: Optional[dict] = None) -> str:
        """Call one MCP tool; returns the text it answered with."""
        return "".join(self._texts(tool, arguments))

    def _texts(self, tool: str, arguments: Optional[dict] = None) -> list:
        """Call one MCP tool; returns the texts it answered with, unwrapped."""
        result = self._rpc("tools/call", {"name": tool, "arguments": arguments or {}}, tool)
        if result.get("isError"):
            raise NotesGraphError(f"NotesGraph {tool} failed: {''.join(_texts_of(result))[:300]}")
        return _unwrapped(_texts_of(result))

    def tools(self) -> list:
        """The tools the endpoint offers: [{name, description, inputSchema}]."""
        return self._rpc("tools/list", {}, "tools/list").get("tools") or []

    def _rpc(self, method: str, params: dict, what: str) -> dict:
        if not self.token:
            raise NotesGraphError(
                "No NotesGraph token. Run 'wf deploy notes-login <token>' first.")
        self._next_id += 1
        body = json.dumps({"jsonrpc": "2.0", "id": self._next_id, "method": method,
                           "params": params}).encode("utf-8")
        from workflow import run_origin

        # Inside an agent run, the run's id: the server links it from the edit's stamp.
        request = urllib.request.Request(
            self.endpoint, data=body, method="POST",
            headers={"Authorization": f"Bearer {self.token}",
                     "Content-Type": "application/json", "Accept": "application/json",
                     **run_origin.header()})
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8")[:300]
            except Exception:
                pass
            raise NotesGraphError(f"NotesGraph {what} failed: {e.code} {detail}") from e
        except NETWORK_ERRORS as e:
            raise NotesGraphError(f"NotesGraph unreachable at {self.url}: {e}") from e
        try:
            reply = json.loads(raw)
        except json.JSONDecodeError as e:
            if raw.lstrip()[:1] == "<":
                raise NotesGraphError(
                    "the MCP endpoint returned a web page, not JSON — it is not "
                    "available on this server.") from e
            raise NotesGraphError(f"NotesGraph {what} returned invalid JSON: {e}") from e
        if reply.get("error"):
            raise NotesGraphError(f"NotesGraph {what} failed: {reply['error'].get('message')}")
        return reply.get("result") or {}

    def upload(self, path: str, mime: Optional[str] = None) -> str:
        """Store the file at `path` in the workspace's blob storage and return
        its key, for the attach_file tool. MCP cannot carry the bytes (its
        endpoint takes JSON bodies of at most 2 MB), so this is the app's own
        GraphQL setBlob upload. The key is the app's: the sha256 of the bytes,
        base64 with - and _ (blobSync.set), so uploading the same file twice
        stores it once."""
        if not self.token:
            raise NotesGraphError(
                "No NotesGraph token. Run 'wf deploy notes-login <token>' first.")
        with open(path, "rb") as fh:
            data = fh.read()
        key = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode("ascii")
        mime = mime or mimetypes.guess_type(path)[0] or "application/octet-stream"
        boundary = f"wf-{uuid.uuid4().hex}"
        operations = json.dumps({
            "query": "mutation setBlob($workspaceId: String!, $blob: Upload!) "
                     "{ setBlob(workspaceId: $workspaceId, blob: $blob) }",
            "variables": {"workspaceId": self.workspace, "blob": None}})

        def field(name: str, value: str) -> bytes:
            return (f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n"
                    f"{value}\r\n").encode()

        body = b"".join([
            field("operations", operations),
            field("map", json.dumps({"0": ["variables.blob"]})),
            (f"--{boundary}\r\nContent-Disposition: form-data; name=\"0\"; filename=\"{key}\"\r\n"
             f"Content-Type: {mime}\r\n\r\n").encode(),
            data, f"\r\n--{boundary}--\r\n".encode()])
        request = urllib.request.Request(
            f"{self.url}/graphql", data=body, method="POST",
            headers={"Authorization": f"Bearer {self.token}",
                     "Content-Type": f"multipart/form-data; boundary={boundary}",
                     # Apollo refuses a multipart request without one of these (CSRF guard).
                     "apollo-require-preflight": "true", "x-operation-name": "setBlob"})
        # a slow link moves ~1 MB/s: give a big file the time it needs
        timeout = max(self.timeout, 60.0 + len(data) / 1_000_000)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                reply = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8")[:300]
            except Exception:
                pass
            raise NotesGraphError(f"NotesGraph upload failed: {e.code} {detail}") from e
        except (urllib.error.URLError, OSError) as e:
            raise NotesGraphError(f"NotesGraph unreachable at {self.url}: {e}") from e
        except json.JSONDecodeError as e:
            raise NotesGraphError(f"NotesGraph upload returned invalid JSON: {e}") from e
        if reply.get("errors"):
            raise NotesGraphError(f"NotesGraph upload failed: {reply['errors'][0].get('message')}")
        stored = (reply.get("data") or {}).get("setBlob")
        if not stored:
            raise NotesGraphError("NotesGraph upload answered no key")
        return stored

    def search(self, query: str) -> list:
        """Notes matching `query` by title or text: [{docId, title, …}]."""
        return [hit for hit in _json_objects(self.call("keyword_search", {"query": query}))
                if isinstance(hit, dict) and hit.get("docId")]

    def find(self, title: str) -> Optional[dict]:
        """The note titled exactly `title` (case and spacing aside), or None."""
        for hit in self.search(" ".join(title.split())):
            if _same_title(hit.get("title", ""), title):
                return hit
        return None

    def read(self, doc_id: str) -> str:
        """A note's markdown, without the MCP edit stamp.

        The revision NotesGraph adds after it is a text of its own, and not
        part of the note: written back, it would end up in it.
        """
        texts = self._texts("read_document", {"docId": doc_id})
        if len(texts) > 1 and texts[-1].startswith("revision: "):
            texts = texts[:-1]
        return strip_mcp_stamp("".join(texts))


def _texts_of(result: dict) -> list:
    return [item.get("text", "") for item in result.get("content") or []
            if isinstance(item, dict) and item.get("type") == "text"]


def upsert_note(reader, title: str, content, agent: str,
                under: Optional[str] = None) -> dict:
    """Update the note titled `title`, or create it and file it under the
    note titled `under`.

    `content` is the text, or a function of the existing text (None when the
    note is new) returning it. Returns {"docId", "created", "filed"}; filed
    is None when nothing was to be filed, False when `under` wasn't found.
    """
    note = reader.find(title)
    if note:
        text = content(reader.read(note["docId"])) if callable(content) else content
        reader.call("update_document", {"docId": note["docId"], "content": text, "agent": agent})
        return {"docId": note["docId"], "created": False, "filed": None}
    text = content(None) if callable(content) else content
    reply = reader.call("create_document", {"title": title, "content": text, "agent": agent})
    doc_id = None
    try:
        doc_id = json.loads(reply).get("docId")
    except (ValueError, TypeError, AttributeError):
        pass
    if not doc_id:
        # Not every server says the new id; find it by its title instead.
        doc_id = (reader.find(title) or {}).get("docId")
    filed = None
    if under and doc_id:
        parent = reader.find(under)
        filed = bool(parent)
        if parent:
            reader.call("link_document", {"parentDocId": parent["docId"], "childDocId": doc_id})
    return {"docId": doc_id, "created": True, "filed": filed}


def reader_from_config(cfg: dict) -> NotesReader:
    """A reader for the workspace in `deploy.notesgraph`, as the runner uses."""
    ng = (cfg.get("deploy") or {}).get("notesgraph") or {}
    if not ng.get("workspace"):
        raise NotesGraphError(
            "No NotesGraph workspace configured. Set deploy.notesgraph.workspace, "
            "then 'wf deploy notes-login <token>'.")
    return NotesReader(url=ng.get("url") or DEFAULT_URL, workspace=ng["workspace"])

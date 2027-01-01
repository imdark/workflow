"""Every search and fetch a research run made: where, for what, what came back.

    python -m workflow.deploy.query_log <job_dir>   (Claude Code hook)

The agent builds its gap ledger from this instead of from memory (the
`query_log` tool of agent_mcp.py), and the person gets it as query-log.md on
the run (jobs._run_claimed). It also says when the research is over: a run
that stops with `open_gaps` is sent back (loop_gate.py). The cloud runner's
tools/agent-runner/src/query-log.ts does the same; keep the two alike.

Filled from the PostToolUse and PostToolUseFailure hooks, which see helper
agents' calls too. Each hook is a process of its own, so the rows go to a
file in the job directory, one JSON object per line. A count the result
doesn't give is "unknown", never guessed.
"""

import json
import os
import re
import sys
from pathlib import Path
from typing import Any, Callable, Optional

FILE_NAME = "query-log.jsonl"
ARTIFACT_NAME = "query-log.md"
# Tools that can search or fetch, so the hook isn't started for the others.
MATCHER = (r"^(WebSearch|WebFetch|Bash|mcp__automation__fetch_source"
           r"|mcp__notesgraph__\w*search\w*|mcp__omniseek__\w+)$")
MAX_TEXT = 300
# Well inside a job's lease, which nothing renews while the log is sent.
UPLOAD_TIMEOUT_SECONDS = 60

NOTE_SEARCHES = {"search", "semantic_search", "keyword_search", "search_blocks", "slack_search"}

# What Claude Code hands on in place of a result too long for the model. A
# gather of several searches is often that long.
SAVED_RESULT = re.compile(
    r"^Error: result \([^)]*\) exceeds maximum allowed tokens\. Output has been saved to "
    r"(.+[\\/]tool-results[\\/][^\\/\n]+\.(?:txt|json))\.?$", re.MULTILINE)
# A download prints nothing when it works.
TO_FILE = re.compile(r"\bwget\s|\s-\w*[oO]|\s--(output|remote-name)|(?<!2)>")
# What a URL can hold that opens something: the log leaves this device.
USERINFO = re.compile(r"(?<=://)[^\s/?#'\"]*@")
KEY_PARAMETER = re.compile(
    r"((?<=[?&;#])[^=&#\s'\"?;]*(?:key|key[_-]?id|token|secret|password|passwd|passphrase|pwd|pass"
    r"|signature|sig|credentials?|auth|authorization|jwt|sid|session[_-]?id)(?:\]|%5D)?=)"
    r"[^&#\s'\"]+", re.I)


def _fields(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _without_secrets(text: str) -> str:
    """The text with the user and password taken out of its URLs, and the
    values of parameters named like a key."""
    return KEY_PARAMETER.sub(r"\1REDACTED", USERINFO.sub("", text))


def _one_line(value: Any) -> str:
    """How any text gets into the log: short, and without the secrets of its URLs."""
    text = value if isinstance(value, str) else "" if value is None else _json(value)
    line = " ".join(_without_secrets(text).split())
    return f"{line[:MAX_TEXT - 1]}…" if len(line) > MAX_TEXT else line


def _listed(value: Any) -> str:
    """A list of names, or one alone, as "a, b"."""
    values = value if isinstance(value, list) else [] if value is None else [value]
    return ", ".join(str(v) for v in values)


def _parts(response: Any) -> list:
    """An MCP result's texts: hooks get a string, a list of parts, or a
    result holding one."""
    if isinstance(response, str):
        return [response]
    parts = response if isinstance(response, list) else _fields(response).get("content")
    texts = [_fields(part).get("text") for part in parts] if isinstance(parts, list) else []
    return [text for text in texts if isinstance(text, str)]


def _text(response: Any) -> str:
    return "\n".join(_parts(response))


def _parsed(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return None


def full_response(response: Any) -> Any:
    """The whole result, read from the file Claude Code saved it to when it
    was too long; the response itself otherwise."""
    saved = SAVED_RESULT.search(_text(response))
    if not saved:
        return response
    try:
        return Path(saved[1]).read_text(encoding="utf-8")
    except (OSError, ValueError):
        return response


def _names(value: Any) -> list:
    """Source names from OmniSeek's `_meta`: a list, or an object keyed by them."""
    if isinstance(value, list):
        return [item if isinstance(item, str) else str(_fields(item).get("source") or "?")
                for item in value]
    return list(_fields(value))


def _search_outcome(result: dict, named: bool) -> dict:
    """`named`: the sources were picked by name, so an empty one is worth a line."""
    meta = _fields(result.get("_meta"))
    # A sentence for a one-source search, a list for a sweep.
    if isinstance(meta.get("disabled"), str):
        return {"hits": None, "failed": _one_line(meta["disabled"])}
    keys = {"timed out": "timed_out", "errored": "errored", "skipped as down": "skipped_down",
            **({"empty": "empty", "turned off": "disabled"} if named else {})}
    problems = [f"{what}: {', '.join(names)}" for what, key in keys.items()
                if (names := _names(meta.get(key)))]
    counts = [n for n in (result.get("total_count"), result.get("count"))
              if isinstance(n, int) and not isinstance(n, bool)]
    lists = [found for found in (result.get("documents"), result.get("results"))
             if isinstance(found, list)]
    hits = counts[0] if counts else len(lists[0]) if lists else None
    if not (counts and counts[0]) and meta.get("diagnostic"):
        problems.append(f"diagnostic: {_json(meta['diagnostic'])}")
    return {"hits": hits, **({"note": _one_line("; ".join(problems))} if problems else {})}


def _omniseek_lookup(tool: str, args: dict, response: Any, failed: Optional[str] = None) -> dict:
    """One OmniSeek call, made directly or inside a gather."""
    result = _fields(response)
    if failed is None and result.get("error"):
        failed = _one_line(result["error"]) or "error"
    if tool == "omniseek_read":
        if failed is None and result.get("matched") is False:
            failed = _one_line(result.get("reason")) or "nothing readable at this URL"
        return {"kind": "fetch", "source": "omniseek", "query": _one_line(args.get("target")),
                "hits": None, **({"failed": failed} if failed else {})}
    is_search = tool == "omniseek_search"
    named = _listed(args.get("sources"))
    where = (named or "all sources") if is_search else tool.removeprefix("omniseek_")
    return {"kind": "search", "source": f"omniseek: {where}",
            "query": _one_line(args.get("query") if is_search else args),
            **({"hits": None, "failed": failed} if failed
               else _search_outcome(result, bool(named)))}


def _gather_lookups(args: dict, response: Any, failed: Optional[str] = None) -> list:
    calls = args.get("calls") if isinstance(args.get("calls"), list) else []
    result = _fields(response)
    if failed is None and result.get("error"):
        failed = _one_line(result["error"]) or "error"
    results = result.get("results") if isinstance(result.get("results"), list) else []
    by_index = {r.get("index"): r for r in map(_fields, results)}
    rows = []
    for index, call in enumerate(map(_fields, calls)):
        tool = str(call.get("tool") or "")
        if tool == "omniseek_sources":
            continue
        own = by_index.get(index, {})
        why = failed
        if own.get("status") == "warming":
            why = "still running when the gather returned"
        elif why is None and own.get("status") == "errored":
            why = _one_line(own.get("error")) or "errored"
        rows.append(_omniseek_lookup(tool, _fields(call.get("args")), own.get("result"), why))
    return rows


def _web_search_outcome(response: Any) -> dict:
    results = _fields(response).get("results")
    if not isinstance(results, list):
        return {"hits": None}
    lists = [content for r in results if isinstance(content := _fields(r).get("content"), list)]
    error = next((r for r in results
                  if isinstance(r, str) and r.lower().startswith("web search error")), None)
    if error and not lists:
        return {"hits": None, "failed": _one_line(error)}
    return {"hits": sum(map(len, lists))}


def _http_failure(code: Any) -> dict:
    try:
        status = int(code)
    except (TypeError, ValueError):
        return {}
    return {"failed": f"HTTP {status}"} if status >= 400 else {}


def _shell_lookups(args: dict, response: Any, failed: Optional[str] = None) -> list:
    """The pages a shell command fetches with curl or wget, one row per URL."""
    command = str(args.get("command") or "")
    if not re.search(r"(^|[\s|;&(])(curl|wget)\s", command):
        return []
    # Before the URLs are cut out: a password may hold what ends one in a shell.
    urls = list(dict.fromkeys(re.findall(r"https?://[^\s'\"|;<>)]+", _without_secrets(command))))
    stdout = str(_fields(response).get("stdout") or "")
    # Known only when the command prints the headers, or just the code with -w.
    statuses = re.findall(r"^HTTP/[\d.]+ (\d{3})", stdout, re.MULTILINE)
    alone = re.fullmatch(r"[1-5]\d\d", stdout.strip())
    status = statuses[-1] if statuses else alone[0] if alone else None
    outcome: dict = {}
    if failed:
        outcome = {"failed": failed}
    else:
        if len(urls) == 1:
            outcome = _http_failure(status)
        if not stdout.strip() and not TO_FILE.search(command):
            outcome["note"] = "printed nothing"
    return [{"kind": "fetch", "source": "curl", "query": _one_line(url), "hits": None, **outcome}
            for url in urls]


def _notes_found(response: Any) -> int:
    """How many notes a NotesGraph search returned: a part each, or a JSON
    part's own list (the cloud runner's narrate.ts countFound)."""
    parts = [part for part in _parts(response) if part.strip()]
    if len(parts) == 1 and parts[0].strip().lower().startswith("no matching"):
        return 0
    count = 0
    for part in parts:
        value = _parsed(part)
        if isinstance(value, dict):
            value = next((v for v in value.values() if isinstance(v, list)), None)
        count += len(value) if isinstance(value, list) else 1
    return count


def lookups_of(tool_name: str, tool_input: Any, response: Any,
               failed: Optional[str] = None) -> list:
    """The lookups one tool call made: none when it neither searched nor
    fetched, several for a gather. `failed` is the error when the call itself
    failed.

    Each is {kind: "search" | "fetch", source, query, hits (None when the
    result doesn't say)} and, when they apply, `failed` (why it got nothing)
    and `note` (what else the gap ledger should know)."""
    args = _fields(tool_input)
    error = None if failed is None else _one_line(failed) or "failed"
    failure = {"failed": error} if error else {}
    if tool_name == "WebSearch":
        only = _listed(args.get("allowed_domains"))
        return [{"kind": "search", "source": f"web: {only}" if only else "web",
                 "query": _one_line(args.get("query")),
                 **({"hits": None, **failure} if error else _web_search_outcome(response))}]
    if tool_name == "WebFetch":
        return [{"kind": "fetch", "source": "web", "query": _one_line(args.get("url")), "hits": None,
                 **(failure or _http_failure(_fields(response).get("code")))}]
    if tool_name == "Bash":
        return _shell_lookups(args, response, error)
    if tool_name == "mcp__automation__fetch_source":
        said = _text(response)
        exited = re.match(r"exit code (\d+)", said)
        if not error and exited and exited[1] != "0":
            failure = {"failed": _one_line(said)}
        return [{"kind": "fetch", "source": "fetch_source", "query": _one_line(args.get("url")),
                 "hits": None, **failure}]
    mcp = re.fullmatch(r"mcp__(notesgraph|omniseek)__(\w+)", tool_name)
    if not mcp:
        return []
    server, tool = mcp.groups()
    if server == "notesgraph":
        if tool not in NOTE_SEARCHES:
            return []
        query = args.get("query")
        return [{"kind": "search", "source": "slack" if tool == "slack_search" else f"notes: {tool}",
                 "query": _one_line(args if query is None else query),
                 "hits": None if error else _notes_found(response), **failure}]
    # The catalogue of sources, not a look into any of them.
    if tool == "omniseek_sources":
        return []
    result = _parsed(_text(response))
    if tool == "omniseek_gather":
        return _gather_lookups(args, result, error)
    return [_omniseek_lookup(tool, args, result, error)]


def is_gap(lookup: dict) -> bool:
    """Whether it came back empty, failed or missed some of its sources."""
    return "failed" in lookup or lookup.get("hits") == 0 or "note" in lookup


def _is_miss(lookup: dict) -> bool:
    """Whether a lookup outside the person's notes got nothing. A note search
    with no hits is an answer (it isn't written down), and one slow source
    among many isn't worth another round."""
    return (not lookup["source"].startswith("notes")
            and ("failed" in lookup or lookup.get("hits") == 0))


def _is_find(lookup: dict) -> bool:
    """Whether it brought something back, so it can answer an earlier miss."""
    return "failed" not in lookup and (lookup["kind"] == "fetch" or bool(lookup.get("hits")))


def _same_query(a: dict, b: dict) -> bool:
    return a["kind"] == b["kind"] and a["query"].lower() == b["query"].lower()


def open_gaps(lookups: list, closed_gaps: set) -> list:
    """The misses nothing has answered yet, as (number in the log, lookup).

    A later lookup of the same query or URL answers one by itself; any other
    has to be named (`close`). The same query missed twice is one gap, its
    latest."""
    return [(n, lookup) for n, lookup in enumerate(lookups, 1)
            if _is_miss(lookup) and n not in closed_gaps
            and not any(_same_query(later, lookup) and (_is_find(later) or _is_miss(later))
                        for later in lookups[n:])]


def _cell(value: str) -> str:
    # The backslash too: one before a pipe would undo the pipe's own.
    return re.sub(r"([\\|])", r"\\\1", value)


def _count(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"


def _found(lookup: dict) -> str:
    hits = lookup.get("hits")
    if "failed" in lookup:
        what = f"failed: {lookup['failed']}"
    elif lookup["kind"] == "fetch":
        what = "fetched"
    else:
        what = "hits unknown" if hits is None else _count(hits, "hit", "hits")
    return f"{what} ({lookup['note']})" if "note" in lookup else what


def describe(lookup: dict) -> str:
    """One lookup on one line."""
    return f"{lookup['source']}: {lookup['query']} ({_found(lookup)})"


def _table(rows: list) -> str:
    return "\n".join([
        "| # | Source | Query or URL | Result |",
        "| --- | --- | --- | --- |",
        *(f"| {n} | {_cell(row['source'])}{' (helper)' if row.get('helper') else ''} | "
          f"{_cell(row['query'])} | {_cell(_found(row))} |" for n, row in rows)])


def render(lookups: list, moved: bool = False, closed_gaps: Optional[set] = None) -> str:
    """The log as Markdown, the gaps first. `moved`: the run began on another
    device, whose lookups aren't here."""
    rows = list(enumerate(lookups, 1))
    gaps = [row for row in rows if is_gap(row[1])]
    rest = [row for row in rows if not is_gap(row[1])]
    searches = sum(lookup["kind"] == "search" for lookup in lookups)
    parts = [f"{_count(searches, 'search', 'searches')} and "
             f"{_count(len(rows) - searches, 'fetch', 'fetches')}, "
             "numbered in the order they finished." if rows else "No searches or fetches yet."]
    if moved:
        parts.append("This run was moved here from another device; what it looked up before "
                     "the move is not listed.")
    if gaps:
        parts.append(f"## Found nothing, failed or incomplete\n\n{_table(gaps)}")
    if rest:
        parts.append(f"## Returned something\n\n{_table(rest)}")
    still_open = open_gaps(lookups, closed_gaps or set())
    if still_open:
        parts.append(f"Still open: {', '.join(str(n) for n, _ in still_open)}.")
    return "\n\n".join(parts)


def append(job_dir: Path, lookups: list) -> None:
    """Add rows to the run's log. Tools run in parallel, so their hooks do
    too: one write to a file opened for appending keeps the rows whole."""
    if not lookups:
        return
    data = "".join(_json(lookup) + "\n" for lookup in lookups).encode("utf-8", "replace")
    # Owner-only: what someone researches is theirs.
    fd = os.open(job_dir / FILE_NAME, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)


def _rows(job_dir: Path, *keys: str) -> list:
    try:
        lines = (job_dir / FILE_NAME).read_text(encoding="utf-8", errors="replace").split("\n")
    except OSError:
        return []
    rows = map(_parsed, lines)
    return [row for row in rows if isinstance(row, dict) and set(keys) <= row.keys()]


def read(job_dir: Path) -> list:
    """The lookups so far, in the order their calls finished."""
    return _rows(job_dir, "kind", "source", "query")


def closed(job_dir: Path) -> set:
    """The numbers of the gaps the agent closed (`close`)."""
    return {row["closed"] for row in _rows(job_dir, "closed", "by")}


def close(job_dir: Path, pairs: Any) -> list:
    """Close gaps by the lookup that answered each: [{gap, by}], their numbers
    in the log. Returns what was refused, and why: the log has to show that
    the answer came after the miss and brought something back."""
    lookups, accepted, refused = read(job_dir), [], []
    for pair in map(_fields, pairs if isinstance(pairs, list) else []):
        gap, by = pair.get("gap"), pair.get("by")
        if not all(type(n) is int and 1 <= n <= len(lookups) for n in (gap, by)):
            refused.append(f"{gap} by {by}: no such lookup")
        elif by <= gap:
            refused.append(f"{gap} by {by}: {by} came before the miss")
        elif not _is_find(lookups[by - 1]):
            refused.append(f"{gap} by {by}: {by} found nothing")
        else:
            # Kept in the log itself, so they are cleared and resumed with it.
            accepted.append({"closed": gap, "by": by})
    append(job_dir, accepted)
    return refused


def clear(job_dir: Path) -> None:
    (job_dir / FILE_NAME).unlink(missing_ok=True)


def save(job_dir: Path, upload: Callable[[str], Any], moved: bool = False) -> Optional[str]:
    """Send the log to the run's files through `upload`, which takes a path.

    Returns why it could not be sent, else None. Never raises: the run's
    answer matters more. An empty log is not sent."""
    try:
        lookups = read(job_dir)
        if lookups:
            path = job_dir / ARTIFACT_NAME
            path.write_text(f"# Query log\n\n{render(lookups, moved, closed(job_dir))}\n", encoding="utf-8")
            upload(str(path))
    except Exception as e:
        return str(e) or type(e).__name__
    return None


def record(job_dir: Path, hook_input: dict) -> None:
    """Log what the tool call in a hook's input looked up."""
    name, args = str(hook_input.get("tool_name") or ""), hook_input.get("tool_input")
    event = hook_input.get("hook_event_name")
    if event == "PostToolUse":
        rows = lookups_of(name, args, full_response(hook_input.get("tool_response")))
    elif event == "PostToolUseFailure":
        rows = lookups_of(name, args, None, str(hook_input.get("error") or ""))
    else:
        return
    helper = {"helper": True} if hook_input.get("agent_id") else {}
    append(job_dir, [{**row, **helper} for row in rows])


def main(argv: Optional[list] = None, stdin=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    # A row that can't be read must not cost the run its tool call.
    try:
        record(Path(argv[0]), _fields(json.loads((stdin or sys.stdin).read())))
    except Exception as e:
        print(f"query log: could not record a tool call: {e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())

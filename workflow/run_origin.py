"""The NotesGraph agent run a command is working for, so what it files can point back to it.

`wf agent serve` puts the run's id, app link and title in the agent's
environment (see env_for, used by deploy.jobs.claude_code_argv). A task the
agent then files with `wf task create` names the run in its description and
on its journal line, so the user can open the run that filed it and see
whether that run meant to work on it (PERSONAL-499). The id also goes to
NotesGraph's MCP endpoint as RUN_HEADER, which links the run from the
"Edited via MCP" stamp of every edit the run makes.
"""

import os
from typing import Optional
from urllib.parse import quote

RUN_ENV = "NOTESGRAPH_RUN"
RUN_URL_ENV = "NOTESGRAPH_RUN_URL"
RUN_TITLE_ENV = "NOTESGRAPH_RUN_TITLE"
# What NotesGraph's MCP controller reads the calling run's id from.
RUN_HEADER = "x-notesgraph-run"

# A journal line stays one line: the run's title is cut to about this many characters.
_TITLE_LIMIT = 48


def run_url(base_url: str, workspace: str, job_id: str) -> str:
    """The run's page in the app: the Agents page opened on that run."""
    return f"{base_url.rstrip('/')}/workspace/{workspace}/agents?job={quote(job_id, safe='')}"


def env_for(job_id: str, title: str, base_url: str, workspace: str) -> dict:
    """The environment that tells an agent which run it is."""
    env = {RUN_ENV: job_id, RUN_URL_ENV: run_url(base_url, workspace, job_id)}
    if (title or "").strip():
        env[RUN_TITLE_ENV] = " ".join(title.split())
    return env


def current() -> Optional[dict]:
    """{"id", "url", "title"} of the run this process works for, else None."""
    job_id = (os.environ.get(RUN_ENV) or "").strip()
    url = (os.environ.get(RUN_URL_ENV) or "").strip()
    if not (job_id and url):
        return None
    return {"id": job_id, "url": url, "title": " ".join((os.environ.get(RUN_TITLE_ENV) or "").split())}


def short_title(title: str, limit: int = _TITLE_LIMIT) -> str:
    """`title` fit for a link's text: no square brackets, cut at a word with an ellipsis."""
    text = " ".join((title or "").split()).replace("[", "(").replace("]", ")")
    if len(text) <= limit:
        return text
    cut = text[:limit]
    return (cut.rsplit(" ", 1)[0] if " " in cut else cut).rstrip() + "…"


def journal_suffix(origin: dict) -> str:
    """What a journal line gets after its title: a link to the run, labelled with the run's title."""
    return f"· from run [{short_title(origin.get('title') or '') or origin['id']}]({origin['url']})"


def description_line(origin: dict) -> str:
    """The line a task's description gets: the run, by title and link."""
    title = origin.get("title") or ""
    return f"Filed by agent run \"{title}\": {origin['url']}" if title else f"Filed by agent run: {origin['url']}"


def header() -> dict:
    """The MCP request header naming this process's run; empty outside one."""
    job_id = (os.environ.get(RUN_ENV) or "").strip()
    return {RUN_HEADER: job_id} if job_id else {}

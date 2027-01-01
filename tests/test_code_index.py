"""`find_references` and `find_definition`, against a real daemon.

The repo is a small one made here, with a second worktree. The daemon runs the
TypeScript installed in the repo it reads, so these need one to link to:
`WF_TEST_TYPESCRIPT` (a `node_modules/typescript` folder), or a global install.
"""

import asyncio
import os
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from workflow import code_index


def _typescript():
    named = os.environ.get("WF_TEST_TYPESCRIPT")
    if named:
        return Path(named)
    if not shutil.which("node") or not shutil.which("npm"):
        return None
    root = subprocess.run(["npm", "root", "-g"], capture_output=True, text=True).stdout.strip()
    found = Path(root) / "typescript"
    return found if (found / "lib" / "typescript.js").exists() else None


TYPESCRIPT = _typescript()
pytestmark = pytest.mark.skipif(TYPESCRIPT is None, reason="no TypeScript to link to; set WF_TEST_TYPESCRIPT")

FILES = {
    ".gitignore": "node_modules\n",
    "tsconfig.json": '{"compilerOptions": {"strict": true}}',
    "packages/lib/package.json": '{"name": "@demo/lib", "main": "./src/index.ts"}',
    "packages/lib/src/index.ts": "export class Docs {\n  open(id: string) {\n    return id;\n  }\n}\n"
                                 "export class Tabs {\n  open(id: string) {\n    return id;\n  }\n}\n",
    "packages/app/package.json": '{"name": "@demo/app"}',
    "packages/app/tsconfig.json": '{"compilerOptions": {"paths": {"~/*": ["./src/*"]}}}',
    "packages/app/src/shared.ts": "import { Docs } from '@demo/lib';\nexport const docs = new Docs();\n",
    "packages/app/src/use.ts": "import { Tabs } from '@demo/lib';\nimport { docs } from '~/shared';\n"
                               "docs.open('a');\nnew Tabs().open('b');\n",
}


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd, check=True,
                   capture_output=True)


def write(root, path, text):
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text(text)


@pytest.fixture
def index(monkeypatch, tmp_path_factory):
    # A Unix socket's path has to be short.
    folder = Path(subprocess.check_output(["mktemp", "-d", "/tmp/wfci.XXXXXX"], text=True).strip())
    monkeypatch.setenv("WF_CODE_INDEX_DIR", str(folder))
    yield folder
    if (folder / "daemon.sock").exists():
        code_index.call("stop")
    shutil.rmtree(folder)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "main"
    for path, text in FILES.items():
        write(root, path, text)
    (root / "node_modules" / "@demo").mkdir(parents=True)
    (root / "node_modules" / "typescript").symlink_to(TYPESCRIPT)
    (root / "node_modules" / "@demo" / "lib").symlink_to("../../packages/lib")
    git(root, "init", "-q")
    git(root, "add", ".")
    git(root, "commit", "-qm", "start")
    git(root, "worktree", "add", "-q", str(tmp_path / "side"))
    return root


def uses(root, symbol="Docs/open", file=None):
    found = code_index.call("references", symbol=symbol, file=file, repo_path=str(root))
    return [(r["file"], r["line"], r["kind"]) for r in found["references"]]


DECLARED = ("packages/lib/src/index.ts", 2, "declaration")
CALLED = ("packages/app/src/use.ts", 3, "call")


def test_references_go_by_type_through_packages_and_path_aliases(index, repo):
    assert uses(repo) == [CALLED, DECLARED]


def test_each_worktree_is_answered_from_its_own_files(index, repo):
    side = repo.parent / "side"
    write(side, "packages/app/src/more.ts", "import { docs } from '~/shared';\n\ndocs.open('c');\n")
    added = ("packages/app/src/more.ts", 3, "call")
    assert uses(side) == [added, CALLED, DECLARED]
    assert uses(repo) == [CALLED, DECLARED]
    assert uses(side) == [added, CALLED, DECLARED]


def test_uncommitted_edits_and_deletions_count_at_once(index, repo):
    assert uses(repo) == [CALLED, DECLARED]
    write(repo, "packages/app/src/use.ts", "import { docs } from '~/shared';\n\n\n\ndocs.open('a');\n")
    assert uses(repo) == [("packages/app/src/use.ts", 5, "call"), DECLARED]
    (repo / "packages/app/src/use.ts").unlink()
    assert uses(repo) == [DECLARED]
    write(repo, "packages/app/src/use.ts", FILES["packages/app/src/use.ts"])
    assert uses(repo) == [CALLED, DECLARED]


def test_a_package_only_the_worktree_has_is_resolved(index, repo):
    side = repo.parent / "side"
    write(side, "packages/fresh/package.json", '{"name": "@demo/fresh", "main": "./src/index.ts"}')
    write(side, "packages/fresh/src/index.ts", "export function fresh() {}\n")
    write(side, "packages/app/src/fresh.ts", "import { fresh } from '@demo/fresh';\nfresh();\n")
    assert ("packages/app/src/fresh.ts", 2, "call") in uses(side, "fresh")


def test_an_ambiguous_name_lists_its_declarations(index, repo):
    text = code_index.find_references("open", repo_path=str(repo))
    assert "matches 2 declarations" in text
    assert "packages/lib/src/index.ts:2" in text and "packages/lib/src/index.ts:7" in text
    assert uses(repo, "open", "packages/lib/src/index.ts:7") == [
        ("packages/app/src/use.ts", 4, "call"), ("packages/lib/src/index.ts", 7, "declaration")]


def test_definition_shows_the_source_with_uncommitted_edits(index, repo):
    write(repo, "packages/app/src/shared.ts", "\nexport const extra = 42;\n")
    text = code_index.find_definition("extra", repo_path=str(repo))
    assert "packages/app/src/shared.ts:2" in text and "42" in text
    assert "No declaration" in code_index.find_definition("nothingHere", repo_path=str(repo))


def test_nothing_is_written_to_the_checkouts(index, repo):
    side = repo.parent / "side"
    uses(side)
    assert not (side / "node_modules").exists()
    for root in (repo, side):
        assert subprocess.check_output(["git", "status", "--porcelain"], cwd=root) == b""


def test_agents_starting_together_share_one_daemon(index, repo):
    with ThreadPoolExecutor(6) as pool:
        answers = list(pool.map(lambda root: uses(root), [repo, repo.parent / "side"] * 3))
    assert answers == [[CALLED, DECLARED]] * 6
    assert (index / "daemon.log").read_text().count("listening") == 1
    assert (index / "daemon.sock").stat().st_mode & 0o777 == 0o600


def test_over_its_memory_limit_it_still_answers(index, repo, monkeypatch):
    monkeypatch.setenv("WF_CODE_INDEX_MAX_HEAP_MB", "1")
    side = repo.parent / "side"
    assert uses(repo) == uses(side) == uses(repo) == [CALLED, DECLARED]
    assert "unloading" in (index / "daemon.log").read_text()


def test_a_killed_daemon_is_replaced(index, repo):
    uses(repo)
    os.kill(code_index.call("status")["pid"], 9)
    assert uses(repo) == [CALLED, DECLARED]


def test_committed_node_modules_are_not_run(index, repo):
    git(repo, "add", "-f", "node_modules/typescript")
    with pytest.raises(code_index.CodeIndexError, match="node_modules is committed"):
        uses(repo)


def test_a_repo_without_typescript_says_to_use_rg(index, repo):
    (repo / "node_modules" / "typescript").unlink()
    with pytest.raises(code_index.CodeIndexError, match="Search with rg"):
        uses(repo)


def test_the_server_offers_both_tools_and_runs_do_not_get_them_unasked(index, repo):
    from workflow import mcp
    from workflow.deploy.jobs import WF_TOOLS_ALLOWED

    names = {tool.name for tool in asyncio.run(mcp.mcp.list_tools())}
    assert {"find_references", "find_definition"} <= names
    assert not [t for t in WF_TOOLS_ALLOWED if "find_" in t]
    answer = asyncio.run(mcp.mcp.call_tool("find_references", {"symbol": "Docs/open", "repo_path": str(repo)}))
    assert "1 call" in str(answer)

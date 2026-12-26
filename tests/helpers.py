from __future__ import annotations

import atexit
import itertools
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

from contlib import frontmatter

CONT = Path(__file__).resolve().parent.parent / "bin" / "cont"


# Keeps the developer's own git config out of the tests, including the git calls cont makes.
GIT_ENV = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1"}


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, env=GIT_ENV, check=True, capture_output=True)


def make_repo() -> Path:
    """Return a new temp git repo on main with one empty commit."""
    repo = Path(tempfile.mkdtemp(prefix="cont-test-")).resolve()
    atexit.register(shutil.rmtree, repo, ignore_errors=True)
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Cont Test")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "commit.gpgsign", "false")
    _git(repo, "commit", "--allow-empty", "-m", "init")
    return repo


def cont(cwd: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    """Run the cont launcher in cwd and capture its output."""
    return subprocess.run(
        [str(CONT), *args],
        cwd=cwd,
        env=GIT_ENV,
        input=stdin or "",
        capture_output=True,
        text=True,
    )


def make_project(pack: str = "generic") -> Path:
    """Return a new temp repo that `cont init` has been run in."""
    repo = make_repo()
    result = cont(repo, "init", "--pack", pack)
    if result.returncode != 0:
        raise AssertionError(f"cont init failed: {result.stderr}")
    return repo


_path_numbers = itertools.count(1)


def add_ticket(
    top: Path,
    title: str = "T",
    lane: str = "code",
    deps: str = "",
    touches: str | None = None,
    kind: str = "task",
) -> str:
    """Add a ticket and return its id. The first call adds a spec, initiative and epic.

    Without `touches` the ticket gets a path of its own, which no other ticket shares.
    """
    if touches is None:
        touches = f"src/t{next(_path_numbers)}"

    def new(*args: str) -> str:
        result = cont(top, "new", *args)
        if result.returncode != 0:
            raise AssertionError(f"cont new failed: {result.stderr}")
        return result.stdout.strip()

    spec = top / "docs/specs/PRODUCT.md"
    if not spec.exists():
        spec.write_text("# Product\n\n## Feature one\n\nIt works.\n")
    if not any((top / "docs/board/epics").glob("*.md")):
        initiative = new("initiative", "--title", "Initiative")
        new("epic", "--title", "Epic", "--parent", initiative)
    return new(
        kind, "--title", title, "--parent", "EPC-001", "--lane", lane,
        "--deps", deps, "--touches", touches, "--spec", "PRODUCT.md#feature-one",
    )


def set_gates(top: Path, lane: str, gates: list[dict]) -> None:
    """Set a lane's gates in the project's pack; lane "integration" sets the integration gates."""
    path = top / "docs/pack.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if lane == "integration":
        manifest["integration_gates"] = gates
    else:
        manifest["gates"][lane] = gates
    path.write_text(json.dumps(manifest), encoding="utf-8")


def set_status(top: Path, ticket_id: str, status: str, review_round: int = 1) -> None:
    """Rewrite a ticket's header directly, without the rules `cont` applies."""
    path = next((top / "docs/board/tickets").glob(f"{ticket_id}*.md"))
    meta, body = frontmatter.parse(path.read_text(encoding="utf-8"), str(path))
    meta.update(status=status, review_round=review_round)
    path.write_text(frontmatter.dump(meta, body), encoding="utf-8")


def set_project(top: Path, **values: object) -> None:
    """Change header values of project.md directly."""
    path = top / "docs/project.md"
    meta, body = frontmatter.parse(path.read_text(encoding="utf-8"), str(path))
    meta.update(values)
    path.write_text(frontmatter.dump(meta, body), encoding="utf-8")

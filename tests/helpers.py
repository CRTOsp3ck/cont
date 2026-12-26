from __future__ import annotations

import atexit
import shutil
import subprocess
import tempfile
from pathlib import Path

CONT = Path(__file__).resolve().parent.parent / "bin" / "cont"


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True)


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
        input=stdin or "",
        capture_output=True,
        text=True,
    )

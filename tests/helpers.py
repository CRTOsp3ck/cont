from __future__ import annotations

import atexit
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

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

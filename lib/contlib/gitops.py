"""The git calls behind ticket branches and their worktrees."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from contlib import store
from contlib.store import Project, Refused


def ticket_branch(ticket_id: str) -> str:
    return f"cont/{ticket_id}"


def _run(top: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(top), *args], capture_output=True, text=True)


def _must(top: Path, *args: str) -> str:
    """Return git's output, or refuse with what git said."""
    result = _run(top, *args)
    if result.returncode != 0:
        raise Refused(f"git {args[0]} {args[1]} failed: {' '.join(result.stderr.split())}")
    return result.stdout


def branch_tip(top: Path, name: str) -> str | None:
    """Return the commit the branch is at, or None if there is no such branch."""
    result = _run(top, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}^{{commit}}")
    return result.stdout.strip() if result.returncode == 0 else None


def branch_exists(top: Path, name: str) -> bool:
    return branch_tip(top, name) is not None


def is_ancestor(top: Path, a: str, b: str) -> bool:
    """Whether commit `a` is in the history of `b`. False if either cannot be found."""
    return _run(top, "merge-base", "--is-ancestor", a, b).returncode == 0


def ensure_worktree(project: Project, ticket_id: str) -> Path:
    """Return the ticket's worktree, making it and its branch if need be."""
    path = _worktree_path(project, ticket_id)
    branch = ticket_branch(ticket_id)
    registered = _worktrees(project.top)
    if path in registered:
        if path.is_dir():
            if registered[path] != f"refs/heads/{branch}":
                raise Refused(f"{path} is not on branch {branch}; switch it back first")
            return path
        _must(project.top, "worktree", "remove", str(path))  # forget the deleted folder
    elif path.exists():
        raise Refused(f"{path} already exists and is not a worktree; move it away first")

    _ignore_worktrees(project)
    if branch_exists(project.top, branch):
        _must(project.top, "worktree", "add", str(path), branch)
    else:
        _must(project.top, "worktree", "add", "-b", branch, str(path), f"refs/heads/{project.main}")
    return path


def remove_worktree(project: Project, ticket_id: str) -> None:
    """Remove the ticket's worktree, if it has one. The branch is kept.

    Git refuses while the worktree holds changed or untracked files.
    """
    path = _worktree_path(project, ticket_id)
    if path in _worktrees(project.top):
        _must(project.top, "worktree", "remove", str(path))
    elif path.exists():
        raise Refused(f"{path} is not a worktree; it is left alone")


def _worktree_path(project: Project, ticket_id: str) -> Path:
    # The id becomes a folder and a branch name, so nothing else may pass.
    prefixes = "|".join(store.KINDS[kind][1] for kind in ("task", "bug", "spike"))
    if not re.fullmatch(rf"(?:{prefixes})-[0-9]+", ticket_id):
        raise Refused(f"not a ticket id: {ticket_id}")
    return project.top / store.WORKTREES / "worktrees" / ticket_id


def _worktrees(top: Path) -> dict[Path, str]:
    """Return every registered worktree, as path to checked out ref ("" if detached)."""
    found: dict[Path, str] = {}
    path = None
    for field in _must(top, "worktree", "list", "--porcelain").splitlines():
        key, _, value = field.partition(" ")
        if key == "worktree":
            path = Path(value).resolve()
            found[path] = ""
        elif key == "branch" and path is not None:
            found[path] = value
    return found


def _ignore_worktrees(project: Project) -> None:
    """Keep worktrees out of git status. A fresh clone has no .gitignore for them yet."""
    folder = project.top / store.WORKTREES
    folder.mkdir(exist_ok=True)
    if not (folder / ".gitignore").exists():
        store.write_atomic(folder / ".gitignore", "*\n")

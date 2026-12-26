"""The git calls behind ticket branches and their worktrees."""
from __future__ import annotations

import contextlib
import fcntl
import re
import subprocess
from pathlib import Path
from typing import Iterator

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
        raise Refused(f"git {args[0]} {args[1]} failed: {_said(result)}")
    return result.stdout


def _said(result: subprocess.CompletedProcess) -> str:
    return " ".join(f"{result.stderr} {result.stdout}".split())


def branch_tip(top: Path, name: str) -> str | None:
    """Return the commit the branch is at, or None if there is no such branch."""
    result = _run(top, "rev-parse", "--verify", "--quiet", f"refs/heads/{name}^{{commit}}")
    return result.stdout.strip() if result.returncode == 0 else None


def branch_exists(top: Path, name: str) -> bool:
    return branch_tip(top, name) is not None


def is_ancestor(top: Path, a: str, b: str) -> bool:
    """Whether commit `a` is in the history of `b`. False if either cannot be found."""
    return _run(top, "merge-base", "--is-ancestor", a, b).returncode == 0


def resolve_commit(cwd: Path, name: str) -> str | None:
    """Return the full id of the commit `name` stands for in `cwd`, or None."""
    result = _run(cwd, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{name}^{{commit}}")
    found = result.stdout.strip()  # `^name` resolves too, but to `^<id>`, which is no commit
    if result.returncode != 0 or not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", found):
        return None
    return found


def code_contains(project: Project, commit: str) -> bool:
    """Whether `commit` has all of the main branch, apart from what cont itself writes."""
    main = f"refs/heads/{project.main}"
    if is_ancestor(project.top, main, commit):
        return True
    base = _run(project.top, "merge-base", main, commit)
    if base.returncode != 0:
        return False
    changed = _must(
        project.top, "diff", "--name-only", "--no-renames", "-z", base.stdout.strip(), main
    )
    folders = tuple(
        folder.relative_to(project.top).as_posix() + "/"
        for folder in (project.board, project.reviews)
    )
    meta = (project.root / "project.md").relative_to(project.top).as_posix()
    return all(path == meta or path.startswith(folders) for path in changed.split("\0") if path)


def has_only_reviewed_changes(project: Project, tip: str, reviewed: str) -> bool:
    """Whether all that `tip` adds to the reviewed commit is clean merges and the main branch."""
    if not is_ancestor(project.top, reviewed, tip):
        return False
    added = (tip, f"^{reviewed}", f"^refs/heads/{project.main}")
    if _must(project.top, "rev-list", "--no-merges", *added).strip():
        return False
    for line in _must(project.top, "rev-list", "--merges", "--parents", *added).splitlines():
        commit, *parents = line.split()
        if len(parents) != 2:
            return False
        tree = _must(project.top, "rev-parse", f"{commit}^{{tree}}").strip()
        if merged_tree(project.top, *parents) != tree:
            return False
    return True


def merged_tree(top: Path, ours: str, theirs: str) -> str | None:
    """Return the tree git makes by merging the two, or None if they conflict."""
    result = _run(top, "merge-tree", "--write-tree", ours, theirs)
    if result.returncode == 0:
        return result.stdout.split()[0]
    if result.returncode == 1:
        return None
    raise Refused(f"git merge-tree failed; cont needs git 2.38 or later: {_said(result)}")


def current_branch(top: Path) -> str | None:
    """Return the branch checked out in `top`, or None if HEAD is detached."""
    result = _run(top, "symbolic-ref", "--quiet", "HEAD")
    return result.stdout.strip().removeprefix("refs/heads/") if result.returncode == 0 else None


def merge_branch(top: Path, name: str, message: str) -> str:
    """Merge the branch into the checked out one with a merge commit, and return its id.

    Refused if a merge is already in progress, which is left as it is. A merge of our
    own that fails is undone and refused.
    """
    if _merging(top) is not None:
        raise Refused(f"a merge is in progress in {top}; finish or abort it first")
    tip = branch_tip(top, name)
    result = _run(top, "merge", "--no-ff", "-m", message, f"refs/heads/{name}")
    if result.returncode != 0:
        if _merging(top) == tip:  # only ever abort the merge started here
            _run(top, "merge", "--abort")
        raise Refused(f"git merge failed: {_said(result)}")
    return _must(top, "rev-parse", "HEAD").strip()


def _merging(top: Path) -> str | None:
    """Return the commit a merge in progress is bringing in, or None if there is none."""
    return resolve_commit(top, "MERGE_HEAD")


def ensure_worktree(project: Project, ticket_id: str) -> Path:
    """Return the ticket's worktree, making it and its branch if need be."""
    path = _worktree_path(project, ticket_id)
    with _worktree_lock(project):
        return _add_worktree(project, path, ticket_branch(ticket_id))


def _add_worktree(project: Project, path: Path, branch: str) -> Path:
    registered = _worktrees(project.top)
    if path in registered:
        if path.is_dir():
            if registered[path] != f"refs/heads/{branch}":
                raise Refused(f"{path} is not on branch {branch}; switch it back first")
            return path
        _must(project.top, "worktree", "remove", str(path))  # forget the deleted folder
    elif path.exists():
        raise Refused(f"{path} already exists and is not a worktree; move it away first")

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
    with _worktree_lock(project):
        if path in _worktrees(project.top):
            _must(project.top, "worktree", "remove", str(path))
        elif path.exists():
            raise Refused(f"{path} is not a worktree; it is left alone")


@contextlib.contextmanager
def _worktree_lock(project: Project) -> Iterator[None]:
    """One process at a time: git can fail when worktrees are changed side by side."""
    _ignore_worktrees(project)
    with open(project.top / store.WORKTREES / "worktree.lock", "a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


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

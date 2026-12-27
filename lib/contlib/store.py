"""Finding the project from any folder, writing its files safely and creating it."""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import re
import stat
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from contlib import frontmatter
from contlib.pack import load_pack

MARKER = ".cont.json"
WORKTREES = ".cont"

# What init creates under the root. It refuses if any of these is already there.
_ROOT_TARGETS = (
    "project.md", "brief.md", "pack.json", "standards",
    "specs", "board", "reviews", "assets",
)
# Kind of board item to (folder under board/, id prefix, digits in the number).
KINDS = {
    "initiative": ("initiatives", "INI", 3),
    "epic": ("epics", "EPC", 3),
    "task": ("tickets", "TSK", 4),
    "bug": ("tickets", "BUG", 4),
    "spike": ("tickets", "SPK", 4),
}
# Gate logs can be large and only matter for the round in hand, so they stay out of git.
_REVIEWS_IGNORE = "logs/\n*.tmp\n"
_LIST_KEYS = ("deps", "touches", "spec_refs", "past_builders")

_EMPTY_FOLDERS = (
    "specs/decisions", "specs/changes",
    "board/initiatives", "board/epics", "board/tickets", "reviews",
)


class NotAProject(Exception):
    """There is no readable cont project here."""


class Refused(Exception):
    """A rule does not allow what was asked."""


class BadUsage(Exception):
    """An argument cannot be used."""


@dataclass
class Project:
    top: Path  # the primary checkout
    root: Path
    board: Path
    reviews: Path
    specs: Path
    main: str
    meta: dict  # header of project.md
    pack: dict


@dataclass
class Item:
    """One initiative, epic or ticket."""

    id: str
    kind: str  # the header's `type`
    meta: dict
    body: str
    path: Path


def _git(cwd: Path, *args: str) -> str | None:
    """Return git's output, or None if git reports a failure."""
    result = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True)
    return result.stdout.rstrip("\n") if result.returncode == 0 else None


def _primary_checkout(start: Path) -> Path | None:
    common = _git(start, "rev-parse", "--path-format=absolute", "--git-common-dir")
    # Bare repos and submodules keep their git folder elsewhere, so its parent is no checkout.
    if common is None or Path(common).name != ".git":
        return None
    return Path(common).parent.resolve()


def find_project(start: Path) -> Project:
    """Load the project of the primary checkout that `start` belongs to."""
    top = _primary_checkout(start)
    if top is None:
        raise NotAProject(f"{start} is not inside a git checkout")
    marker_path = top / MARKER
    if not marker_path.is_file():
        raise NotAProject(f"no cont project at {top}; run `cont init` first")
    marker = _read_json(marker_path)
    try:
        root = top / marker["root"]
        main = marker["main"]
    except (KeyError, TypeError):
        raise NotAProject(f"{marker_path}: needs `root` and `main`") from None
    return Project(
        top=top,
        root=root,
        board=root / "board",
        reviews=root / "reviews",
        specs=root / "specs",
        main=main,
        meta=_read_meta(root),
        pack=load_pack(root / "pack.json"),
    )


def _read_meta(root: Path) -> dict:
    path = root / "project.md"
    meta, _ = frontmatter.parse(path.read_text(encoding="utf-8"), str(path))
    return meta


def _read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except ValueError as error:
        raise NotAProject(f"{path}: {error}") from None


def write_atomic(path: Path, text: str) -> None:
    """Replace the file in one step, so a failure leaves the old content."""
    try:
        mode = stat.S_IMODE(path.stat().st_mode)
    except FileNotFoundError:
        mask = os.umask(0)
        os.umask(mask)
        mode = 0o666 & ~mask
    handle, temp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            os.fchmod(stream.fileno(), mode)  # mkstemp makes files only the owner can read
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp)
        raise


@contextlib.contextmanager
def board_lock(project: Project) -> Iterator[None]:
    """Hold the board for this process alone. A second holder waits.

    `meta` and `pack` are read again once the lock is held, so that saving them
    cannot undo what another process wrote in the meantime.
    """
    with open(project.board / ".lock", "a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        project.meta = _read_meta(project.root)
        project.pack = load_pack(project.root / "pack.json")
        yield  # closing the file releases the lock


def gate_key(name: str) -> str:
    """Return the key of project.md under which the gate's approval is kept."""
    return "gate_" + name.replace("-", "_")


def save_project_meta(project: Project) -> None:
    """Write `project.meta` back to project.md, keeping its body."""
    path = project.root / "project.md"
    _, body = frontmatter.parse(path.read_text(encoding="utf-8"), str(path))
    write_atomic(path, frontmatter.dump(project.meta, body))


def scan_items(project: Project) -> tuple[list[Item], list[frontmatter.HeaderError]]:
    """Read every board file. Those that cannot be read come back as errors."""
    loaded: list[Item] = []
    errors: list[frontmatter.HeaderError] = []
    for folder in dict.fromkeys(folder for folder, _, _ in KINDS.values()):
        for path in sorted((project.board / folder).glob("*.md")):
            try:
                loaded.append(_load_item(path))
            except frontmatter.HeaderError as error:
                errors.append(error)
    return loaded, errors


def _load_item(path: Path) -> Item:
    try:
        meta, body = frontmatter.parse(path.read_text(encoding="utf-8"), str(path))
    except UnicodeError:
        raise frontmatter.HeaderError(str(path), 1, "file is not UTF-8") from None

    def bad(key: str, msg: str) -> frontmatter.HeaderError:
        line = list(meta).index(key) + 2 if key in meta else 1
        return frontmatter.HeaderError(str(path), line, msg)

    kind = str(meta.get("type", ""))
    if kind not in KINDS or KINDS[kind][0] != path.parent.name:
        raise bad("type", f"`type` is missing or does not belong in {path.parent.name}/")
    item_id = str(meta.get("id", ""))
    if not re.fullmatch(rf"{KINDS[kind][1]}-[0-9]+", item_id):
        raise bad("id", f"`id` is missing or is not a {kind} id")
    for key in _LIST_KEYS:
        if key in meta and not isinstance(meta[key], list):
            raise bad(key, f"`{key}` must be a list in [ ]")
    return Item(item_id, kind, meta, body, path)


def load_items(project: Project) -> dict[str, Item]:
    """Every board item by id. Raises HeaderError if any file cannot be trusted."""
    loaded, errors = scan_items(project)
    if errors:
        raise errors[0]
    by_id: dict[str, Item] = {}
    for item in loaded:
        first = by_id.setdefault(item.id, item)
        if first is not item:
            msg = f"id {item.id} is already used by {first.path.name}"
            raise frontmatter.HeaderError(str(item.path), 1, msg)
    return by_id


def load_ticket(project: Project, ticket_id: str) -> Item | None:
    """Read one ticket by its file name, whatever state the other files are in."""
    for path in sorted((project.board / KINDS["task"][0]).glob("*.md")):
        if path.stem == ticket_id or path.name.startswith(f"{ticket_id}-"):
            return _load_item(path)
    return None


def ignore_review_logs(project: Project) -> None:
    """Keep gate logs out of git. A project set up by an older version lacks the file."""
    path = project.reviews / ".gitignore"
    if not path.exists():
        write_atomic(path, _REVIEWS_IGNORE)


def save_item(project: Project, item: Item) -> None:
    write_atomic(item.path, frontmatter.dump(item.meta, item.body))


def next_id(project: Project, kind: str) -> str:
    folder, prefix, digits = KINDS[kind]
    # File names count too, so that a new item never lands on an existing file.
    names = [*load_items(project), *(p.stem for p in (project.board / folder).glob("*.md"))]
    matches = (re.match(rf"{prefix}-([0-9]+)", name) for name in names)
    highest = max((int(match.group(1)) for match in matches if match), default=0)
    return f"{prefix}-{highest + 1:0{digits}d}"


def init_project(start: Path, pack_dir: Path, root_arg: str) -> Project:
    """Create the project skeleton in the primary checkout. Only adds files."""
    top = _primary_checkout(start)
    if top is None:
        raise Refused(f"{start} is not inside a git checkout; run `git init` first")
    main = _git(top, "symbolic-ref", "--short", "HEAD")
    if main is None:
        raise Refused("no branch is checked out; switch to your main branch first")
    root = _root_inside(top, root_arg)

    for folder in (root, *root.parents):
        if folder == top:
            break
        if os.path.lexists(folder) and not folder.is_dir():
            raise Refused(f"{folder} is not a folder")
    targets = [top / MARKER, top / WORKTREES, *(root / name for name in _ROOT_TARGETS)]
    for target in targets:
        if os.path.lexists(target):
            raise Refused(f"{target} already exists")

    files = _skeleton(pack_dir)  # read the pack in full before writing anything
    try:
        (top / WORKTREES).mkdir()  # also stops a second init running at the same time
    except FileExistsError:
        raise Refused(f"{top / WORKTREES} already exists") from None
    write_atomic(top / WORKTREES / ".gitignore", "*\n")
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        write_atomic(root / name, text)
    # Written last: a half-made skeleton is never taken for a project.
    marker = {"version": 1, "root": root.relative_to(top).as_posix(), "main": main}
    write_atomic(top / MARKER, json.dumps(marker, indent=2) + "\n")
    return find_project(top)


def _root_inside(top: Path, root_arg: str) -> Path:
    root = (top / root_arg).resolve()
    if Path(root_arg).is_absolute() or (root != top and top not in root.parents):
        raise BadUsage(f"--root must be a relative path inside the project: {root_arg}")
    if root != top and root.relative_to(top).parts[0] in (".git", WORKTREES):
        raise BadUsage(f"--root cannot be inside .git or {WORKTREES}: {root_arg}")
    return root


def _skeleton(pack_dir: Path) -> dict[str, str]:
    """Return every file under the root, as relative path to content."""
    load_pack(pack_dir / "pack.json")  # a broken pack is reported before anything is made
    header = {
        "pack": pack_dir.name,
        "phase": "setup",
        "milestone": "",
        "max_parallel": 3,
        "run_limit": 0,
        "groups": ["base"],
    }
    files = {
        "project.md": frontmatter.dump(header, "This file is managed by cont.\n"),
        "brief.md": "# Brief\n",
        "pack.json": (pack_dir / "pack.json").read_text(encoding="utf-8"),
        "board/.gitignore": ".lock\n*.tmp\n",
        "reviews/.gitignore": _REVIEWS_IGNORE,
        "board/BOARD.md": "# Board\n",
        "assets/manifest.md": "# Asset manifest\n",
    }
    standards = pack_dir / "standards"
    for path in sorted(standards.rglob("*")):
        if path.is_file():
            name = path.relative_to(pack_dir).as_posix()
            files[name] = path.read_text(encoding="utf-8")
    if not any(name.startswith("standards/") for name in files):
        files["standards/.gitkeep"] = ""
    files.update({f"{folder}/.gitkeep": "" for folder in _EMPTY_FOLDERS})
    return files

"""Board items: making them, checking them and tying tickets to spec sections."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Iterator

from contlib import store
from contlib.store import Item, Project, Refused

TICKET_KINDS = ("task", "bug", "spike")
STATUSES = (
    "todo", "in_progress", "in_review", "changes_requested",
    "integrating", "verified", "done", "blocked", "dropped",
)
# A ticket with one of these is finished with: nothing more will be done to it.
FINISHED = ("done", "dropped")

_FALLBACK_BODY = "## Description\n\n## Acceptance\n\n## Log\n"
_HEADING = re.compile(r" {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*")
_CLOSING_HASHES = re.compile(r"(?:^|[ \t]+)#+$")
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")


def new_initiative(project: Project, title: str, milestone: bool, order: int) -> str:
    return _create(project, "initiative", title, "", {"milestone": milestone, "order": order})


def new_epic(project: Project, title: str, parent: str) -> str:
    _require_parent(project, parent, "initiative")
    return _create(project, "epic", title, "", {"initiative": parent})


def new_ticket(
    project: Project,
    kind: str,
    title: str,
    body: str,
    parent: str,
    lane: str,
    deps: list[str],
    touches: list[str],
    specs: list[str],
    template: Path,
) -> str:
    """Add a ticket. An empty body is taken from `template`, if that file exists."""
    check_ticket(project, kind, parent, lane, deps, touches, specs, new_deps=deps)
    refs = [stamp(project, spec) for spec in specs]

    if not body.strip():
        body = template.read_text(encoding="utf-8") if template.is_file() else _FALLBACK_BODY
    meta = {
        "epic": parent,
        "status": "todo",
        "lane": lane,
        "deps": deps,
        "touches": touches,
        "spec_refs": refs,
        "review_round": 0,
        "builder": "",
        "claimed_at": "",
        "blocked_from": "",
        "blocked_reason": "",
    }
    return _create(project, kind, title, ending_in_log(body), meta)


def check_ticket(
    project: Project,
    kind: str,
    parent: str,
    lane: str,
    deps: list[str],
    touches: list[str],
    specs: list[str],
    new_deps: list[str],
) -> None:
    """Refuse fields a ticket cannot have. Only the number of `specs` is looked at.

    `new_deps` are the dependencies being given now, which cannot name a dropped ticket.
    """
    _require_parent(project, parent, "epic")
    if lane not in project.pack["lanes"]:
        raise Refused(f"unknown lane: {lane}")
    if any("*" in path or "?" in path for path in touches):
        raise Refused("touches takes path prefixes, without wildcards")
    for path in map(PurePosixPath, touches):
        if path.is_absolute() or ".." in path.parts:
            raise Refused(f"touches takes paths inside the project: {path}")
    if kind == "task" and not specs:
        raise Refused("a task needs at least one --spec FILE#slug")
    board = store.load_items(project)
    for dep in deps:
        if dep not in board or board[dep].kind not in TICKET_KINDS:
            raise Refused(f"no ticket with id {dep}")
        if dep in new_deps and board[dep].meta.get("status") == "dropped":
            raise Refused(f"{dep} is dropped; nothing can depend on it")


def _require_parent(project: Project, parent: str, kind: str) -> None:
    item = store.load_items(project).get(parent)
    if item is None or item.kind != kind:
        raise Refused(f"no {kind} with id {parent}")


def _create(project: Project, kind: str, title: str, body: str, fields: dict) -> str:
    item_id = store.next_id(project, kind)
    path = project.board / store.KINDS[kind][0] / file_name(item_id, title)
    meta = {"id": item_id, "type": kind, "title": title, **fields}
    path.parent.mkdir(parents=True, exist_ok=True)
    store.save_item(project, Item(item_id, kind, meta, body, path))
    return item_id


def file_name(item_id: str, title: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", title.lower())[:40].strip("-")
    return f"{item_id}-{slug}.md" if slug else f"{item_id}.md"


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def add_log(item: Item, text: str) -> None:
    """Add one dated line to the body's log."""
    line = " ".join(part.strip() for part in text.splitlines() if part.strip())
    item.body = f"{ending_in_log(item.body)}- {utc_now()} {line}\n"


def split_log(body: str) -> tuple[str, list[str]]:
    """Split a body into what comes before its closing `## Log` and the log's lines."""
    lines = body.split("\n")
    headings = list(_headings(lines))
    if not headings or headings[-1][1:] != (2, "Log"):
        return body, []
    start = headings[-1][0]
    return "\n".join(lines[:start]), [line for line in lines[start + 1:] if line.strip()]


def ending_in_log(body: str) -> str:
    """Return the body with `## Log` as its last heading, adding one if need be."""
    body = body.rstrip("\n") + "\n"
    fence = list(_fences(body.split("\n")))[-1]
    if fence:  # left open, it would swallow the heading and every later note
        body += fence + "\n"
    headings = list(_headings(body.split("\n")))
    if headings and headings[-1][1:] == (2, "Log"):
        return body
    return body + "\n## Log\n"


def _fences(lines: list[str]) -> Iterator[str]:
    """For each line, yield the code fence still open after it, or ""."""
    fence = ""
    for line in lines:
        marker = _FENCE.fullmatch(line)
        if not fence:
            fence = marker[1] if marker else ""
        elif marker and marker[1].startswith(fence) and not marker[2].strip():
            fence = ""
        yield fence


def _headings(lines: list[str]) -> Iterator[tuple[int, int, str]]:
    """Yield (line index, level, text) for each heading outside code blocks."""
    for index, (line, fence) in enumerate(zip(lines, _fences(lines))):
        heading = None if fence else _HEADING.fullmatch(line)
        if heading:
            text = _CLOSING_HASHES.sub("", heading[2] or "")
            yield index, len(heading[1]), text


def _slug(heading: str) -> str:
    kept = "".join(c for c in heading.lower() if c.isalnum() or c in " -")
    return kept.replace(" ", "-")


def section_hash(spec_text: str, slug: str) -> str | None:
    """Hash the first section whose heading has this slug, or None if there is none."""
    lines = spec_text.replace("\r\n", "\n").split("\n")
    headings = list(_headings(lines))
    for position, (start, level, text) in enumerate(headings):
        if _slug(text) != slug:
            continue
        later = headings[position + 1:]
        end = next((index for index, other, _ in later if other <= level), len(lines))
        # Blank lines before the next heading are not part of what the section says.
        section = "\n".join(lines[start:end]).rstrip() + "\n"
        return hashlib.sha1(section.encode("utf-8")).hexdigest()[:8]
    return None


def current_hash(project: Project, target: str) -> str | None:
    """Hash the section `FILE#slug` names, or None if it cannot be found."""
    name, _, slug = target.rpartition("#")
    specs = project.specs.resolve()
    path = (specs / name).resolve()
    if not name or specs not in path.parents or not path.is_file():
        return None
    return section_hash(path.read_text(encoding="utf-8-sig"), slug)


def stamp(project: Project, target: str) -> str:
    digest = current_hash(project, target)
    if digest is None:
        raise Refused(f"no spec section {target}; expected FILE#slug of a heading in specs/")
    return f"{target}@{digest}"


def split_ref(ref: str) -> tuple[str, str]:
    """Split a stored `FILE#slug@hash` into `FILE#slug` and the hash."""
    match = re.fullmatch(r"(.*)@([^@#]*)", ref)
    return (match[1], match[2]) if match else (ref, "")


def restamp(project: Project, ticket_id: str) -> None:
    """Record the present hash of every section the ticket points at."""
    item = store.load_items(project).get(ticket_id)
    if item is None or item.kind not in TICKET_KINDS:
        raise Refused(f"no ticket with id {ticket_id}")
    status = item.meta.get("status")
    if status in FINISHED:
        raise Refused(f"{item.id} is {status}; a finished ticket is not stamped again")
    refs = item.meta.get("spec_refs", [])
    stamped = [stamp(project, split_ref(ref)[0]) for ref in refs]
    changed = [split_ref(new)[0] for old, new in zip(refs, stamped) if old != new]
    if changed:
        item.meta["spec_refs"] = stamped
        add_log(item, f"restamped: {', '.join(changed)}")
        store.save_item(project, item)


def validate(project: Project) -> list[tuple[str, str, str]]:
    """Return what is wrong with the board, as (code, id or file name, message)."""
    loaded, errors = store.scan_items(project)
    findings = [
        ("bad-header", Path(error.path).name, f"line {error.line}: {error.msg}")
        for error in errors
    ]
    board: dict[str, Item] = {}
    for item in loaded:
        first = board.setdefault(item.id, item)
        if first is not item:
            msg = f"used by both {first.path.name} and {item.path.name}"
            findings.append(("duplicate-id", item.id, msg))
    for item in loaded:
        if item.kind == "epic":
            findings += _check_parent(board, item, "initiative", "initiative")
        elif item.kind in TICKET_KINDS:
            findings += _check_ticket(project, board, item)
    findings += dependency_cycles(board)
    return findings


def _check_parent(
    board: dict[str, Item], item: Item, key: str, kind: str
) -> list[tuple[str, str, str]]:
    parent = str(item.meta.get(key, ""))
    if parent in board and board[parent].kind == kind:
        return []
    return [("unknown-parent", item.id, f"no {kind} with id `{parent}`")]


def _check_ticket(
    project: Project, board: dict[str, Item], item: Item
) -> list[tuple[str, str, str]]:
    findings = _check_parent(board, item, "epic", "epic")

    def found(code: str, msg: str) -> None:
        findings.append((code, item.id, msg))

    status = str(item.meta.get("status", ""))
    if status not in STATUSES:
        found("bad-status", f"unknown status `{status}`")
    if status == "dropped":  # it can no longer be put right, and nothing will use it
        return findings
    for dep in item.meta.get("deps", []):
        if dep not in board or board[dep].kind not in TICKET_KINDS:
            found("unknown-dep", f"no ticket with id `{dep}`")
        elif status not in FINISHED and board[dep].meta.get("status") == "dropped":
            found("dropped-dep", f"`{dep}` is dropped; edit the deps")
    lane = str(item.meta.get("lane", ""))
    if lane not in project.pack["lanes"]:
        found("unknown-lane", f"the pack has no lane `{lane}`")
    if status not in FINISHED and not item.meta.get("touches"):
        found("no-touches", "it names no paths, so nothing keeps other builders off its files")
    refs = item.meta.get("spec_refs", [])
    if item.kind == "task" and not refs:
        found("no-spec-ref", "a task needs at least one spec reference")
    # Finished work is not judged again against a spec that has moved on.
    for ref in [] if status in FINISHED else refs:
        target, recorded = split_ref(ref)
        current = current_hash(project, target)
        if current is None:
            found("missing-spec-section", f"no spec section {target}")
        elif current != recorded:
            found("stale-spec-ref", f"{target} has changed since it was recorded")
    return findings


def dependency_cycles(board: dict[str, Item]) -> list[tuple[str, str, str]]:
    """One finding for each item that depends on itself, however indirectly."""
    findings = []
    for start in board:
        # Breadth first from `start`, so the path reported is a shortest one.
        paths = [[start]]
        seen: set[str] = set()
        for path in paths:  # grows while it is walked
            deps = board[path[-1]].meta.get("deps", [])
            if start in deps:
                msg = "depends on itself: " + " -> ".join([*path, start])
                findings.append(("dep-cycle", start, msg))
                break
            for dep in deps:
                if dep in board and dep not in seen:
                    seen.add(dep)
                    paths.append([*path, dep])
    return findings

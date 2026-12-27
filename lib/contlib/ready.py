"""Which tickets may start now, so that agents working side by side never collide."""
from __future__ import annotations

from collections import Counter
from dataclasses import replace
from pathlib import PurePosixPath

from contlib import store
from contlib.items import TICKET_KINDS
from contlib.store import Item, Project

# An agent is at work on these; they count toward `max_parallel` and their lane's limit.
BUSY = ("in_progress", "in_review", "changes_requested")
# The code of these is not merged yet, so the paths they touch stay taken.
UNMERGED = (*BUSY, "integrating", "verified")
_DEFAULT_MAX_PARALLEL = 3


def overlaps(a: list[str], b: list[str]) -> bool:
    """Whether any path of one list is, or holds, a path of the other."""
    for first in (PurePosixPath(path).parts for path in a):
        for second in (PurePosixPath(path).parts for path in b):
            shared = min(len(first), len(second))
            if first[:shared] == second[:shared]:
                return True
    return False


def covers(paths: list[str], path: str) -> bool:
    """Whether some path of the list is, or holds, `path`."""
    parts = PurePosixPath(path).parts
    return any(parts[: len(held)] == held for held in (PurePosixPath(p).parts for p in paths))


def holder_of(items: dict[str, Item], ticket: Item, touches: list[str]) -> str | None:
    """Return the id of another ticket that holds any of these paths, or None."""
    for holder in items.values():
        if holder.kind not in TICKET_KINDS or holder.id == ticket.id:
            continue
        status = holder.meta.get("status")
        if status == "blocked":
            status = holder.meta.get("blocked_from")
        if status in UNMERGED and overlaps(touches, holder.meta.get("touches", [])):
            return holder.id
    return None


def initiative_of(items: dict[str, Item], ticket: Item) -> Item | None:
    """Return the initiative the ticket belongs to through its epic, or None."""
    epic = items.get(str(ticket.meta.get("epic", "")))
    if epic is None or epic.kind != "epic":
        return None
    initiative = items.get(str(epic.meta.get("initiative", "")))
    return initiative if initiative and initiative.kind == "initiative" else None


def next_tickets(project: Project, items: dict[str, Item]) -> list[Item]:
    """Return the tickets that can all be started now, in the order to start them."""
    board = dict(items)  # tickets picked so far are marked as started in this copy only
    ready = []
    for item in _not_started(items):
        if can_start(project, board, item) is None:
            ready.append(item)
            board[item.id] = replace(item, meta={**item.meta, "status": "in_progress"})
    return ready


def can_start(project: Project, items: dict[str, Item], ticket: Item) -> str | None:
    """Return why a ticket that is not started cannot start now, or None if it can."""
    phase = project.meta.get("phase")
    if phase != "build":
        return f"work starts only in the build phase; the project is in {phase}"
    dropped = [
        dep for dep in ticket.meta.get("deps", [])
        if dep in items and items[dep].meta.get("status") == "dropped"
    ]
    if dropped:
        return f"it depends on {', '.join(dropped)}, which is dropped; edit its deps"
    waiting = [
        dep for dep in ticket.meta.get("deps", [])
        if dep not in items or items[dep].meta.get("status") != "done"
    ]
    if waiting:
        return f"it waits for {', '.join(waiting)} to be done"
    waits = _future_milestone(project, items, ticket)
    if waits:
        return waits
    full = no_slot(project, items, ticket, "in_progress")
    if full:
        return full
    holder = holder_of(items, ticket, ticket.meta.get("touches", []))
    if holder:
        return f"it touches the same paths as {holder}"
    return None


def _future_milestone(project: Project, items: dict[str, Item], ticket: Item) -> str | None:
    """Return why the ticket's milestone has not had its turn, or None if it may start."""
    current = project.meta.get("milestone", "")
    if not current:
        return None
    initiative = initiative_of(items, ticket)
    if initiative is None:
        return f"it belongs to no initiative, and the current milestone is {current}"
    if initiative.id == current or initiative.meta.get("milestone") is not True:
        return None
    if project.meta.get(store.gate_key(f"milestone-{initiative.id}")):
        return None  # late fixes to a milestone that has passed
    return (
        f"it belongs to milestone {initiative.id}, which is neither the current milestone "
        f"{current} nor approved; it waits for its turn"
    )


def no_slot(project: Project, items: dict[str, Item], ticket: Item, status: str) -> str | None:
    """Return why there is no room for the ticket to take `status`, or None if there is.

    The ticket itself is not counted, so it never fills a place against itself.
    """
    integration = project.pack["integration_lane"]
    if status == "integrating":
        lane = integration
    elif status in BUSY:
        lane = str(ticket.meta.get("lane", ""))
    else:
        return None  # the other statuses take no place

    busy = 0
    in_lane: Counter[str] = Counter()
    for item in items.values():
        if item.kind not in TICKET_KINDS or item.id == ticket.id:
            continue
        other = item.meta.get("status")
        if other in BUSY:
            busy += 1
            in_lane[str(item.meta.get("lane", ""))] += 1
        elif other == "integrating" and integration:
            in_lane[integration] += 1

    if status in BUSY:
        cap = _max_parallel(project)
        if busy >= cap:
            return f"{busy} tickets are being worked on and max_parallel is {cap}"
    limit = project.pack["lanes"].get(lane, {}).get("limit", 0)  # 0 is no limit
    if limit and in_lane[lane] >= limit:
        name = "the integration lane" if status == "integrating" else "lane"
        return f"{name} {lane} is full (limit {limit})"
    return None


def _max_parallel(project: Project) -> int:
    cap = project.meta.get("max_parallel", _DEFAULT_MAX_PARALLEL)
    if not isinstance(cap, int):
        path = project.root / "project.md"
        raise store.BadUsage(f"{path}: `max_parallel` must be a whole number")
    return cap


def _not_started(items: dict[str, Item]) -> list[Item]:
    """Tickets still to do, by their initiative's place in the running order, then id."""
    todo = [
        item for item in items.values()
        if item.kind in TICKET_KINDS and item.meta.get("status") == "todo"
    ]
    return sorted(todo, key=lambda item: (order_of(initiative_of(items, item)), item.id))


def order_of(initiative: Item | None) -> int:
    """Return the initiative's place in the running order; 0 if it gives none."""
    order = initiative.meta.get("order", 0) if initiative else 0
    return order if isinstance(order, int) else 0

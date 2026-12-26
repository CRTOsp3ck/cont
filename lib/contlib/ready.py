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
    waiting = [
        dep for dep in ticket.meta.get("deps", [])
        if dep not in items or items[dep].meta.get("status") != "done"
    ]
    if waiting:
        return f"it waits for {', '.join(waiting)} to be done"
    milestone = project.meta.get("milestone", "")
    initiative = initiative_of(items, ticket)
    if milestone and (initiative is None or initiative.id != milestone):
        return f"it is not part of the current milestone {milestone}"

    integration = project.pack["integration_lane"]
    busy = 0
    in_lane: Counter[str] = Counter()
    holders: list[Item] = []  # tickets whose paths somebody is already changing
    for item in items.values():
        if item.kind not in TICKET_KINDS:
            continue
        status = item.meta.get("status")
        if status in BUSY:
            busy += 1
            in_lane[str(item.meta.get("lane", ""))] += 1
        elif status == "integrating" and integration:
            in_lane[integration] += 1
        if status == "blocked":
            status = item.meta.get("blocked_from")
        if status in UNMERGED:
            holders.append(item)

    cap = _max_parallel(project)
    if busy >= cap:
        return f"{busy} tickets are being worked on and max_parallel is {cap}"
    lane = str(ticket.meta.get("lane", ""))
    limit = project.pack["lanes"].get(lane, {}).get("limit", 0)  # 0 is no limit
    if limit and in_lane[lane] >= limit:
        return f"lane {lane} is full (limit {limit})"
    touches = ticket.meta.get("touches", [])
    for holder in holders:
        if overlaps(touches, holder.meta.get("touches", [])):
            return f"it touches the same paths as {holder.id}"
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

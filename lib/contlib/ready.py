"""Which tickets may start now, so that agents working side by side never collide."""
from __future__ import annotations

from collections import Counter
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
    integration = project.pack["integration_lane"]
    busy = 0
    in_lane: Counter[str] = Counter()
    taken: list[str] = []  # paths somebody is already changing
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
            taken += item.meta.get("touches", [])

    cap = _max_parallel(project)
    ready = []
    for item in _candidates(project, items):
        lane = str(item.meta.get("lane", ""))
        limit = project.pack["lanes"].get(lane, {}).get("limit", 0)  # 0 is no limit
        touches = item.meta.get("touches", [])
        if busy >= cap or (limit and in_lane[lane] >= limit) or overlaps(touches, taken):
            continue
        ready.append(item)
        busy += 1
        in_lane[lane] += 1
        taken += touches
    return ready


def _max_parallel(project: Project) -> int:
    cap = project.meta.get("max_parallel", _DEFAULT_MAX_PARALLEL)
    if not isinstance(cap, int):
        path = project.root / "project.md"
        raise store.BadUsage(f"{path}: `max_parallel` must be a whole number")
    return cap


def _candidates(project: Project, items: dict[str, Item]) -> list[Item]:
    """Tickets not started whose dependencies are done, in the current milestone if any."""
    milestone = project.meta.get("milestone", "")
    found = []
    for item in items.values():
        if item.kind not in TICKET_KINDS or item.meta.get("status") != "todo":
            continue
        if any(
            dep not in items or items[dep].meta.get("status") != "done"
            for dep in item.meta.get("deps", [])
        ):
            continue
        initiative = initiative_of(items, item)
        if milestone and (initiative is None or initiative.id != milestone):
            continue
        found.append((order_of(initiative), item.id, item))
    return [item for _, _, item in sorted(found, key=lambda entry: entry[:2])]


def order_of(initiative: Item | None) -> int:
    """Return the initiative's place in the running order; 0 if it gives none."""
    order = initiative.meta.get("order", 0) if initiative else 0
    return order if isinstance(order, int) else 0

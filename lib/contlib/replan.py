"""Revising and retiring tickets, for re-planning.

Once work on a ticket has started, only its spec references and a wider `touches` can change,
and it is retired only by abandoning it.

Like `rules`, every function here edits the board, so the caller must hold
`store.board_lock` and must have loaded `items` inside it.
"""
from __future__ import annotations

from dataclasses import dataclass

from contlib import items as board_items
from contlib import ready, rules, store
from contlib.store import Item, Project, Refused


@dataclass
class Changes:
    """What `cont edit` was given. None, or an empty body, leaves the field as it is."""

    body: str = ""
    title: str | None = None
    lane: str | None = None
    deps: list[str] | None = None
    touches: list[str] | None = None
    specs: list[str] | None = None
    parent: str | None = None

    def __post_init__(self) -> None:
        if not board_items.split_log(self.body)[0].strip():  # only cont writes the log
            self.body = ""


# Option of `cont edit`, which the log names, to the header key it replaces.
_KEYS = (
    ("title", "title"), ("lane", "lane"), ("deps", "deps"),
    ("touches", "touches"), ("specs", "spec_refs"), ("parent", "epic"),
)


def edit(project: Project, items: dict[str, Item], ticket_id: str, changes: Changes) -> None:
    """Replace the fields given, holding the result to the checks of `cont new`."""
    item = rules.ticket(items, ticket_id)
    started = not _is_not_started(item)
    if started:
        _require_open_to(item, changes)
    meta = dict(item.meta)
    for option, key in _KEYS:
        value = getattr(changes, option)
        if value is not None:
            meta[key] = value
    refs = meta.get("spec_refs", [])
    board_items.check_ticket(
        project,
        item.kind,
        str(meta.get("epic", "")),
        str(meta.get("lane", "")),
        meta.get("deps", []),
        meta.get("touches", []),
        refs,
        new_deps=changes.deps or [],
    )
    if started and changes.touches is not None:
        _require_wider(items, item, meta["touches"])
    if changes.specs is not None:
        meta["spec_refs"] = [board_items.stamp(project, spec) for spec in changes.specs]
    else:  # not stamped again, so that a changed section still shows as stale
        for ref in refs:
            target = board_items.split_ref(ref)[0]
            if board_items.current_hash(project, target) is None:
                raise Refused(f"no spec section {target}; give the ticket another with --spec")
    if changes.deps is not None:
        _require_no_cycle(items, item, meta)

    changed = [
        "spec" if option == "specs" else option
        for option, key in _KEYS
        if meta.get(key) != item.meta.get(key)
    ]
    body = _with_new_text(item.body, changes.body)
    if body != item.body:
        changed.append("body")
    if not changed:
        return
    item.meta, item.body = meta, body
    rules.add_log(item, f"edited: {', '.join(changed)}")
    store.save_item(project, item)
    if "title" in changed:  # after the save, which may refuse the title
        item.path.rename(item.path.with_name(board_items.file_name(item.id, meta["title"])))


def drop(
    project: Project, items: dict[str, Item], ticket_id: str, reason: str, abandon: bool = False
) -> None:
    """Retire a ticket for good. Nothing open may be left waiting for it.

    A started ticket is only retired with `abandon`. Its branch and worktree are left alone.
    """
    if not reason.strip():
        raise store.BadUsage("--reason cannot be empty")
    item = rules.ticket(items, ticket_id)
    rules.require_not_dropped(item)
    status = item.meta.get("status")
    started = not _is_not_started(item)
    if started and (status == "done" or not abandon):
        offer = "" if status == "done" else ", or the owner can abandon it with --abandon"
        raise Refused(
            f"{item.id} is {_status_said(item)}: work has started, "
            f"so finish it or send it back before dropping it{offer}"
        )
    waiting = sorted(
        other.id for other in items.values()
        if other.kind in board_items.TICKET_KINDS
        and other.meta.get("status") not in board_items.FINISHED
        and item.id in other.meta.get("deps", [])
    )
    if waiting:
        raise Refused(
            f"these tickets depend on {item.id}: {', '.join(waiting)}; "
            f"edit their deps first"
        )
    if started:  # the history shows that work was thrown away
        rules.add_log(item, f"abandoned: {reason} (was {_status_said(item)})")
    else:
        rules.add_log(item, f"dropped from todo: {reason}")
    item.meta.update(status="dropped", blocked_from="", blocked_reason="")
    store.save_item(project, item)


def _is_not_started(item: Item) -> bool:
    status = item.meta.get("status")
    if status == "blocked":
        status = item.meta.get("blocked_from")
    return status == "todo"


def _status_said(item: Item) -> str:
    status = item.meta.get("status")
    return f"blocked from {item.meta.get('blocked_from')}" if status == "blocked" else str(status)


def _require_open_to(item: Item, changes: Changes) -> None:
    """Refuse a change that a started or finished ticket can no longer take."""
    rules.require_not_dropped(item)
    if item.meta.get("status") == "done":
        raise Refused(f"{item.id} is done; it cannot be edited")
    if changes != Changes(touches=changes.touches, specs=changes.specs):
        raise Refused(
            f"{item.id} is {_status_said(item)}: work has started, "
            f"so only --spec and a wider --touches can change"
        )


def _require_wider(items: dict[str, Item], item: Item, touches: list[str]) -> None:
    """Refuse a new `touches` that gives up a path, or takes one another ticket holds."""
    old = item.meta.get("touches", [])
    if touches == old:
        return
    lost = [path for path in old if not ready.covers(touches, path)]
    if lost:
        raise Refused(
            f"{item.id} has started, so its touches can only grow; "
            f"the new list leaves out {', '.join(lost)}"
        )
    holder = ready.holder_of(items, item, touches)
    if holder:
        raise Refused(f"the new touches of {item.id} overlap those of {holder}")


def _require_no_cycle(items: dict[str, Item], item: Item, meta: dict) -> None:
    board = {**items, item.id: Item(item.id, item.kind, meta, item.body, item.path)}
    for _, start, message in board_items.dependency_cycles(board):
        if start == item.id:
            raise Refused(f"{item.id} {message}")


def _with_new_text(body: str, text: str) -> str:
    """Return the body with `text` in place of all but its log, or as it is if there is none.

    Only cont writes the log, so a log that comes with the new text is left out.
    """
    if not text.strip():
        return body
    log = board_items.split_log(body)[1]
    start = board_items.ending_in_log(board_items.split_log(text)[0])
    return start + "".join(f"{line}\n" for line in log)

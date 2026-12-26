"""The ticket state machine: which moves are allowed, and what each one needs.

Every function here edits the board, so the caller must hold `store.board_lock` and
must have loaded `items` inside it.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from contlib import checks, frontmatter, gitops, store
from contlib.items import TICKET_KINDS, ending_in_log
from contlib.store import Item, Project, Refused

MAX_ROUNDS = 3


def claim(project: Project, items: dict[str, Item], ticket_id: str, builder: str) -> None:
    """Give the ticket to a builder, to start it or to take it over."""
    builder = builder.strip()
    if not builder:
        raise store.BadUsage("--builder cannot be empty")
    if "," in builder:  # it could not be listed in `past_builders` later
        raise store.BadUsage("--builder cannot contain a comma")
    item = _ticket(items, ticket_id)
    status = item.meta.get("status")
    if status not in ("todo", "in_progress", "changes_requested"):
        raise Refused(f"{item.id} is {status}; it cannot be claimed")
    if status == "todo":
        waiting = [
            dep for dep in item.meta.get("deps", [])
            if dep not in items or items[dep].meta.get("status") != "done"
        ]
        if waiting:
            raise Refused(f"{item.id} waits for {', '.join(waiting)} to be done")
    _remember_builder(item, builder)
    item.meta.update(status="in_progress", builder=builder, claimed_at=_now())
    store.save_item(project, item)


def move(
    project: Project, items: dict[str, Item], ticket_id: str, to: str, reason: str | None
) -> None:
    """Change the ticket's status, if the rules for that change are met."""
    item = _ticket(items, ticket_id)
    status = item.meta.get("status")
    if to == "blocked" and status not in ("done", "blocked"):
        _block(item, status, reason)
    else:
        guard = _TRANSITIONS.get((status, to))
        if guard is None:
            raise Refused(_not_allowed(project, item, to))
        commit = guard(project, item, to)
        if to == "verified":
            item.meta["verified_commit"] = commit
        if to == "in_review":
            item.meta["review_round"] = _round(item) + 1
    item.meta["status"] = to
    store.save_item(project, item)


def unblock(project: Project, items: dict[str, Item], ticket_id: str) -> None:
    """Return a blocked ticket to the status it was blocked in."""
    item = _ticket(items, ticket_id)
    if item.meta.get("status") != "blocked":
        raise Refused(f"{item.id} is not blocked")
    before = item.meta.get("blocked_from")
    if not before:
        raise Refused(f"{item.id} does not say what it was blocked from")
    item.meta.update(status=before, blocked_from="", blocked_reason="")
    store.save_item(project, item)


def note(project: Project, items: dict[str, Item], ticket_id: str, text: str) -> None:
    """Add one dated line under the ticket's `## Log`."""
    line = " ".join(part.strip() for part in text.splitlines() if part.strip())
    if not line:
        raise store.BadUsage("the note cannot be empty")
    item = _ticket(items, ticket_id)
    item.body = f"{ending_in_log(item.body)}- {_now()} {line}\n"
    store.save_item(project, item)


def record_review(
    project: Project, item: Item, verdict: str, reviewer: str, commit: str | None, body: str
) -> Path:
    """Write the review of the ticket's current round. A round is reviewed only once.

    Without a `commit`, the review is of the tip of the ticket's branch.
    """
    reviewer = reviewer.strip()
    if not reviewer:
        raise store.BadUsage("--reviewer cannot be empty")
    if item.meta.get("status") != "in_review":
        raise Refused(f"{item.id} is {item.meta.get('status')}; a review needs in_review")
    builders = [str(item.meta.get("builder", "")), *item.meta.get("past_builders", [])]
    if reviewer in (name.strip() for name in builders):
        raise Refused(f"{reviewer} built {item.id}; another agent must review it")
    if not body.strip():
        raise Refused("the review is empty; give the findings on stdin")
    path = _review_path(project, item, _round(item))
    if path.exists():
        raise Refused(f"round {_round(item)} of {item.id} already has a review")
    commit = commit or _branch_tip(project, item)
    header = {
        "ticket": item.id,
        "round": _round(item),
        "verdict": verdict,
        "reviewer": reviewer,
        "commit": commit,
    }
    text = frontmatter.dump(header, body.rstrip("\n") + "\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    store.write_atomic(path, text)
    return path


def _ticket(items: dict[str, Item], ticket_id: str) -> Item:
    item = items.get(ticket_id)
    if item is None or item.kind not in TICKET_KINDS:
        raise Refused(f"no ticket with id {ticket_id}")
    return item


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _round(item: Item) -> int:
    round_no = item.meta.get("review_round", 0)
    if not isinstance(round_no, int):
        raise store.BadUsage(f"{item.path}: `review_round` must be a whole number")
    return round_no


def _remember_builder(item: Item, builder: str) -> None:
    """Keep the name of a builder who is being replaced, so that they never review the ticket."""
    previous = str(item.meta.get("builder", ""))
    past = item.meta.get("past_builders", [])
    if previous and previous != builder and previous not in past:
        item.meta["past_builders"] = [*past, previous]


def _branch_tip(project: Project, item: Item) -> str:
    branch = gitops.ticket_branch(item.id)
    tip = gitops.branch_tip(project.top, branch)
    if tip is None:
        raise Refused(f"there is no branch {branch}; run `cont worktree {item.id}`")
    return tip


def _block(item: Item, status: str, reason: str | None) -> None:
    reason = (reason or "").strip()
    if not reason:
        raise store.BadUsage("blocking a ticket needs --reason")
    item.meta.update(blocked_from=status, blocked_reason=reason)


def _forward_target(project: Project, item: Item) -> str:
    """Where a ticket that passes review goes next."""
    lane = project.pack["integration_lane"]
    return "integrating" if lane is not None and item.meta.get("lane") != lane else "verified"


def _not_allowed(project: Project, item: Item, to: str) -> str:
    status = item.meta.get("status")
    targets = [target for source, target in _TRANSITIONS if source == status]
    if status == "in_review":  # of the two ways forward, only one fits this ticket
        other = {"integrating", "verified"} - {_forward_target(project, item)}
        targets = [target for target in targets if target not in other]
    if status not in ("done", "blocked"):
        targets.append("blocked")
    message = (
        f"cannot move {item.id} from {status} to {to}; "
        f"allowed: {', '.join(targets) or 'none'}"
    )
    if status == "todo":
        message += " (use `cont claim` to start it)"
    elif status == "blocked":
        message += " (use `cont unblock`)"
    return message


# Guards. Each takes the ticket and the target status, and raises Refused if it may not move there.
# A guard of a move to `verified` returns the commit that was verified.


def _always(project: Project, item: Item, to: str) -> None:
    pass


def _rounds_left(project: Project, item: Item, to: str) -> None:
    if _round(item) >= MAX_ROUNDS:
        raise Refused(f"{MAX_ROUNDS} review rounds used; block the ticket")


def _passed_review(project: Project, item: Item, to: str) -> str:
    target = _forward_target(project, item)
    if to != target:
        raise Refused(_not_allowed(project, item, to))
    review = _review(project, item)
    if review.get("verdict") != "pass":
        raise Refused(f"{item.id} needs a passing review of round {_round(item)}")
    if review.get("commit") != _branch_tip(project, item):
        raise Refused(
            f"the code of {item.id} changed after the review of round {_round(item)}; "
            f"move it to changes_requested and submit it again"
        )
    return _tested_commit(project, item, "lane")


def _failed_in_review(project: Project, item: Item, to: str) -> None:
    review = _review(project, item)
    if review.get("verdict") == "fail" or _check_failed(project, item, "lane"):
        return
    if review.get("verdict") == "pass" and _changed_since(project, item, review):
        return
    raise Refused(f"{item.id} needs a failing review or a failed check of round {_round(item)}")


def _passed_integration(project: Project, item: Item, to: str) -> str:
    commit = _tested_commit(project, item, "integration")
    if not gitops.is_ancestor(project.top, f"refs/heads/{project.main}", commit):
        raise Refused(
            f"{commit[:8]} does not contain {project.main}; merge {project.main} into "
            f"{gitops.ticket_branch(item.id)} and run `cont check` again"
        )
    return commit


def _failed_integration(project: Project, item: Item, to: str) -> None:
    if not _check_failed(project, item, "integration"):
        raise Refused(f"{item.id} needs a failed integration check of round {_round(item)}")


def _merged(project: Project, item: Item, to: str) -> None:
    branch = gitops.ticket_branch(item.id)
    if not gitops.branch_exists(project.top, branch):
        raise Refused(f"there is no branch {branch}; nothing shows the work was merged")
    verified = str(item.meta.get("verified_commit", ""))
    if gitops.branch_tip(project.top, branch) != verified:
        raise Refused(f"{branch} changed after verification; its tip is not the verified commit")
    if not gitops.is_ancestor(project.top, verified, f"refs/heads/{project.main}"):
        raise Refused(f"{branch} is not in {project.main}; merge it first")


_TRANSITIONS: dict[tuple[str, str], Callable[[Project, Item, str], str | None]] = {
    ("in_progress", "in_review"): _rounds_left,
    ("in_review", "changes_requested"): _failed_in_review,
    ("in_review", "integrating"): _passed_review,
    ("in_review", "verified"): _passed_review,
    ("integrating", "verified"): _passed_integration,
    ("integrating", "changes_requested"): _failed_integration,
    ("changes_requested", "in_progress"): _always,
    ("verified", "done"): _merged,
}


# Evidence the guards read.


def _review_path(project: Project, item: Item, round_no: int) -> Path:
    return project.reviews / item.id / f"round-{round_no}.md"


def _review(project: Project, item: Item) -> dict:
    """Return the header of the current round's review, or {} if it has none."""
    path = _review_path(project, item, _round(item))
    if not path.is_file():
        return {}
    meta, _ = frontmatter.parse(path.read_text(encoding="utf-8"), str(path))
    return meta


def _changed_since(project: Project, item: Item, review: dict) -> bool:
    """Whether the ticket's branch has moved on from the commit that was reviewed."""
    tip = gitops.branch_tip(project.top, gitops.ticket_branch(item.id))
    return tip is not None and review.get("commit") != tip


def _check_failed(project: Project, item: Item, stage: str) -> bool:
    record = checks.load_check_record(project, item.id, _round(item), stage)
    return record is not None and record.get("ok") is False


def _tested_commit(project: Project, item: Item, stage: str) -> str:
    """Return the branch tip, if this round's gates passed on exactly that commit."""
    branch = gitops.ticket_branch(item.id)
    tip = _branch_tip(project, item)
    record = checks.load_check_record(project, item.id, _round(item), stage)
    if record is None or record.get("ok") is not True:
        raise Refused(f"{item.id} needs a passing {stage} check of round {_round(item)}")
    if record.get("commit") != tip:
        raise Refused(
            f"the {stage} check of {item.id} is not of the tip of {branch}; "
            f"run `cont check` again"
        )
    return tip

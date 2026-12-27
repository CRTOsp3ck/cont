"""Which moves are allowed, and what each one needs: tickets, reviews and merges.

Every function here edits the board, so the caller must hold `store.board_lock` and
must have loaded `items` inside it.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from contlib import checks, frontmatter, gitops, ready, store
from contlib.items import TICKET_KINDS, add_log, utc_now
from contlib.store import Item, Project, Refused

MAX_ROUNDS = 3


def claim(project: Project, items: dict[str, Item], ticket_id: str, builder: str) -> None:
    """Give the ticket to a builder, to start it or to take it over.

    Starting is held to the same rules as `cont next`; taking over is not.
    """
    builder = builder.strip()
    if not builder:
        raise store.BadUsage("--builder cannot be empty")
    if "," in builder:  # it could not be listed in `past_builders` later
        raise store.BadUsage("--builder cannot contain a comma")
    item = ticket(items, ticket_id)
    require_not_dropped(item)
    status = item.meta.get("status")
    if status not in ("todo", "in_progress", "changes_requested"):
        raise Refused(f"{item.id} is {status}; it cannot be claimed")
    if status == "todo":
        reason = ready.can_start(project, items, item)
        if reason:
            raise Refused(f"{item.id} cannot start: {reason}")
    _remember_builder(item, builder)
    item.meta.update(status="in_progress", builder=builder, claimed_at=utc_now())
    store.save_item(project, item)


def move(
    project: Project, items: dict[str, Item], ticket_id: str, to: str, reason: str | None
) -> None:
    """Change the ticket's status, if the rules for that change are met."""
    item = ticket(items, ticket_id)
    require_not_dropped(item)
    status = item.meta.get("status")
    if to == "blocked" and status not in ("done", "blocked"):
        _block(item, status, reason)
    else:
        guard = _TRANSITIONS.get((status, to))
        if to == "done":
            raise Refused(f"only `cont merge {item.id}` can finish a ticket")
        if guard is None:
            raise Refused(_not_allowed(item, to))
        commit = guard(project, item, reason)
        # Only the way in is held back: a ticket that is returning must never be stuck.
        if (status, to) == ("in_review", "integrating"):
            _require_slot(project, items, item, to)
        if to == "verified":
            item.meta["verified_commit"] = commit
        elif status == "verified":
            item.meta.pop("verified_commit", None)
        if to == "changes_requested" and (reason or "").strip():
            add_log(item, f"{to} from {status}: {reason}")
        if to == "in_review":
            item.meta["review_round"] = _round(item) + 1
    item.meta["status"] = to
    store.save_item(project, item)


def unblock(
    project: Project, items: dict[str, Item], ticket_id: str, rounds: int | None = None
) -> None:
    """Return a blocked ticket to the status it was blocked in, granting `rounds` more reviews."""
    item = ticket(items, ticket_id)
    if item.meta.get("status") != "blocked":
        raise Refused(f"{item.id} is not blocked")
    before = item.meta.get("blocked_from")
    if not before:
        raise Refused(f"{item.id} does not say what it was blocked from")
    _require_slot(project, items, item, str(before))
    item.meta.update(status=before, blocked_from="", blocked_reason="")
    if rounds:
        item.meta["round_limit"] = _round_limit(item) + rounds
    store.save_item(project, item)


def note(project: Project, items: dict[str, Item], ticket_id: str, text: str) -> None:
    """Add one dated line under the ticket's `## Log`."""
    if not text.strip():
        raise store.BadUsage("the note cannot be empty")
    item = ticket(items, ticket_id)
    add_log(item, text)
    store.save_item(project, item)


def merge(project: Project, items: dict[str, Item], ticket_id: str) -> str:
    """Merge a verified ticket into the main branch, mark it done and return the merge commit.

    The merge is local; nothing is pushed.
    """
    item = ticket(items, ticket_id)
    require_not_dropped(item)
    if item.meta.get("status") != "verified":
        raise Refused(f"{item.id} is {item.meta.get('status')}; only a verified ticket is merged")
    _require_same_specs(item, _review(project, item))
    branch = gitops.ticket_branch(item.id)
    tip = _branch_tip(project, item)
    if tip != item.meta.get("verified_commit"):
        raise Refused(
            f"the branch changed after verification; move {item.id} to changes_requested"
        )
    moved = Refused(
        f"{project.main} moved after verification; move {item.id} to integrating, "
        f"merge {project.main} into the branch and check again"
    )
    if not gitops.code_contains(project, tip):
        raise moved
    if gitops.current_branch(project.top) != project.main:
        raise Refused(f"{project.top} is not on {project.main}; switch to it first")
    if gitops.merged_tree(project.top, f"refs/heads/{project.main}", tip) is None:
        raise moved
    message = f"Merge {branch}: {item.meta.get('title', '')}"
    commit = gitops.merge_branch(project.top, branch, message)
    item.meta["status"] = "done"
    store.save_item(project, item)
    return commit


def record_review(
    project: Project, item: Item, verdict: str, reviewer: str, commit: str, body: str
) -> Path:
    """Write the review of the ticket's current round. A round is reviewed only once.

    `commit` is the full id of the commit that was read.
    """
    reviewer = reviewer.strip()
    if not reviewer:
        raise store.BadUsage("--reviewer cannot be empty")
    require_not_dropped(item)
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
    header = {
        "ticket": item.id,
        "round": _round(item),
        "verdict": verdict,
        "reviewer": reviewer,
        "commit": commit,
        "spec": item.meta.get("spec_refs", []),
    }
    text = frontmatter.dump(header, body.rstrip("\n") + "\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    store.write_atomic(path, text)
    return path


def ticket(items: dict[str, Item], ticket_id: str) -> Item:
    """Return the ticket with this id, or refuse."""
    item = items.get(ticket_id)
    if item is None or item.kind not in TICKET_KINDS:
        raise Refused(f"no ticket with id {ticket_id}")
    return item


def require_not_dropped(item: Item) -> None:
    if item.meta.get("status") == "dropped":
        raise Refused(f"{item.id} is dropped; nothing more can be done with it")


def _round(item: Item) -> int:
    round_no = item.meta.get("review_round", 0)
    if not isinstance(round_no, int):
        raise store.BadUsage(f"{item.path}: `review_round` must be a whole number")
    return round_no


def _round_limit(item: Item) -> int:
    limit = item.meta.get("round_limit", MAX_ROUNDS)
    if not isinstance(limit, int):
        raise store.BadUsage(f"{item.path}: `round_limit` must be a whole number")
    return limit


def _remember_builder(item: Item, builder: str) -> None:
    """Keep the name of a builder who is being replaced, so that they never review the ticket."""
    previous = str(item.meta.get("builder", ""))
    past = item.meta.get("past_builders", [])
    if previous and previous != builder and previous not in past:
        item.meta["past_builders"] = [*past, previous]


def _require_slot(project: Project, items: dict[str, Item], item: Item, status: str) -> None:
    full = ready.no_slot(project, items, item, status)
    if full:
        raise Refused(f"{full}; try again later, when a slot is free")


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


def _not_allowed(item: Item, to: str) -> str:
    status = item.meta.get("status")
    targets = [target for source, target in _TRANSITIONS if source == status]
    if status not in ("done", "blocked"):
        targets.append("blocked")
    message = (
        f"cannot move {item.id} from {status} to {to}; "
        f"allowed: {', '.join(targets) or 'none'}"
    )
    if to == "dropped":
        message += " (use `cont drop`)"
    elif status == "todo":
        message += " (use `cont claim` to start it)"
    elif status == "blocked":
        message += " (use `cont unblock`)"
    return message


# Guards. Each takes the ticket and the reason given, and raises if it may not move.
# A guard of a move to `verified` returns the commit that was verified.


def _always(project: Project, item: Item, reason: str | None) -> None:
    pass


def _given_reason(project: Project, item: Item, reason: str | None) -> None:
    """A way back that is always open, so long as the log says why it was taken."""
    if not (reason or "").strip():
        raise store.BadUsage("this move needs --reason")


def _ready_for_review(project: Project, item: Item, reason: str | None) -> None:
    lane = item.meta.get("lane")
    if not project.pack["gates"].get(lane):  # the lane check has nothing else to run
        raise Refused(
            f"lane {lane} has no gates, so {item.id} could never pass review; "
            f"define gates for the lane in the project's pack.json first"
        )
    failed, limit = _failed_rounds(project, item), _round_limit(item)
    if failed >= limit:
        raise Refused(f"{failed} failed review rounds used, the limit is {limit}; block the ticket")


def _passed_review(project: Project, item: Item, reason: str | None) -> None:
    review = _review(project, item)
    if review.get("verdict") != "pass":
        raise Refused(f"{item.id} needs a passing review of round {_round(item)}")
    tip = _branch_tip(project, item)
    if review.get("commit") != tip:
        raise Refused(
            f"the code of {item.id} changed after the review of round {_round(item)}; "
            f"move it to changes_requested and submit it again"
        )
    _require_same_specs(item, review)
    _require_check(project, item, "lane", tip)


def _failed_in_review(project: Project, item: Item, reason: str | None) -> None:
    review = _review(project, item)
    if review.get("verdict") == "fail" or _check_failed(project, item, "lane"):
        return
    if review.get("verdict") == "pass" and (
        _changed_since(project, item, review) or _specs_changed(item, review)
    ):
        return
    raise Refused(f"{item.id} needs a failing review or a failed check of round {_round(item)}")


def _passed_integration(project: Project, item: Item, reason: str | None) -> str:
    tip = _branch_tip(project, item)
    _require_check(project, item, "integration", tip)
    if not gitops.code_contains(project, tip):
        raise Refused(
            f"{tip[:8]} does not have all of {project.main}; merge {project.main} into the "
            f"branch and run the integration check again"
        )
    review = _review(project, item)
    if review.get("verdict") != "pass" or not gitops.has_only_reviewed_changes(
        project, tip, str(review.get("commit", ""))
    ):
        raise Refused(
            "the branch holds changes nobody reviewed; "
            "move the ticket to changes_requested and re-submit"
        )
    _require_same_specs(item, review)
    return tip


_TRANSITIONS: dict[tuple[str, str], Callable[[Project, Item, str | None], str | None]] = {
    ("in_progress", "in_review"): _ready_for_review,
    ("in_review", "changes_requested"): _failed_in_review,
    ("in_review", "integrating"): _passed_review,
    ("integrating", "verified"): _passed_integration,
    ("integrating", "changes_requested"): _given_reason,
    ("changes_requested", "in_progress"): _always,
    ("verified", "integrating"): _always,
    ("verified", "changes_requested"): _given_reason,
}


# Evidence the guards read.


def _review_path(project: Project, item: Item, round_no: int) -> Path:
    return project.reviews / item.id / f"round-{round_no}.md"


def _review(project: Project, item: Item, round_no: int | None = None) -> dict:
    """Return the header of a round's review, or {} if it has none. Default: the current round."""
    path = _review_path(project, item, _round(item) if round_no is None else round_no)
    if not path.is_file():
        return {}
    meta, _ = frontmatter.parse(path.read_text(encoding="utf-8"), str(path))
    return meta


def _failed_rounds(project: Project, item: Item) -> int:
    """How many of the ticket's rounds had no pass review, or failed a check.

    A round keeps only the latest record of each check, so gates that passed on a second run
    did not fail. A round that passed and was opened again later, by a conflict with main or
    a changed spec for example, is no sign of a fault in the ticket's code.
    """
    return sum(
        _review(project, item, round_no).get("verdict") != "pass"
        or any(_check_failed(project, item, stage, round_no) for stage in checks.STAGES)
        for round_no in range(1, _round(item) + 1)
    )


def _changed_since(project: Project, item: Item, review: dict) -> bool:
    """Whether the ticket's branch has moved on from the commit that was reviewed."""
    tip = gitops.branch_tip(project.top, gitops.ticket_branch(item.id))
    return tip is not None and review.get("commit") != tip


def _specs_changed(item: Item, review: dict) -> bool:
    """Whether the ticket points at other spec sections, or other text, than were reviewed.

    A review written before the list was recorded says nothing, so it still stands.
    """
    return "spec" in review and review["spec"] != item.meta.get("spec_refs", [])


def _require_same_specs(item: Item, review: dict) -> None:
    """Refuse to go forward on a pass of other spec references than the ticket has now."""
    if review.get("verdict") == "pass" and _specs_changed(item, review):
        raise Refused(
            f"the spec references of {item.id} changed after the review of round "
            f"{_round(item)}; move it to changes_requested and submit it again"
        )


def _check_failed(
    project: Project, item: Item, stage: str, round_no: int | None = None
) -> bool:
    """Whether a round's latest recorded check of the stage failed. Default: the current round."""
    round_no = _round(item) if round_no is None else round_no
    record = checks.load_check_record(project, item.id, round_no, stage)
    return record is not None and record.get("ok") is False


def _require_check(project: Project, item: Item, stage: str, tip: str) -> None:
    """Refuse unless this round's gates of the stage passed on exactly the branch tip."""
    record = checks.load_check_record(project, item.id, _round(item), stage)
    if record is None or record.get("ok") is not True:
        raise Refused(
            f"{item.id} needs a passing {stage} check of round {_round(item)}; run `cont check`"
        )
    if record.get("commit") != tip:
        raise Refused(
            f"the {stage} check of {item.id} is not of the tip of "
            f"{gitops.ticket_branch(item.id)}; run `cont check` again"
        )

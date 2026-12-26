"""Owner gates, the project's phases, its milestones and its limits.

Every function that changes the project edits the board, so the caller must hold
`store.board_lock` and must have loaded `items` inside it.
"""
from __future__ import annotations

from datetime import date

from contlib import ready, store
from contlib.items import FINISHED, TICKET_KINDS, validate
from contlib.store import Item, Project, Refused

PHASES = ("setup", "specs", "breakdown", "build", "release", "done")
# Phase gone back to, and the approvals that no longer stand. Milestone approvals are kept.
_UNDONE_BY = {
    "specs": ("specs", "board", "release"),
    "breakdown": ("board", "release"),
    "build": ("release",),
    "release": (),
}
# Each gate and the phase it is approved in.
_GATE_PHASES = {"specs": "specs", "board": "breakdown", "release": "release"}
_MILESTONE_GATE = "milestone-"
# Each limit in project.md that can be set, and the lowest value it takes.
_LIMITS = {"max_parallel": 1, "run_limit": 0}


def approve_gate(project: Project, items: dict[str, Item], name: str) -> None:
    """Record today as the day the owner approved the gate, if its time has come."""
    names = [*_GATE_PHASES, *(_MILESTONE_GATE + item_id for item_id in _milestones(items))]
    if name not in names:
        raise Refused(f"no gate `{name}`; the gates are {', '.join(names)}")
    phase = _GATE_PHASES.get(name, "build")  # a milestone gate is passed while building
    if project.meta.get("phase") != phase:
        raise Refused(
            f"gate {name} is approved in the {phase} phase; "
            f"the project is in {project.meta.get('phase')}"
        )
    if name not in _GATE_PHASES:
        _require_finished_milestone(project, items, name[len(_MILESTONE_GATE):])
    project.meta[store.gate_key(name)] = date.today().isoformat()
    store.save_project_meta(project)


def _require_finished_milestone(
    project: Project, items: dict[str, Item], initiative_id: str
) -> None:
    if project.meta.get("milestone") != initiative_id:
        raise Refused(f"{initiative_id} is not the current milestone")
    unfinished = [
        item.id for item in tickets_under(items, initiative_id)
        if item.meta.get("status") not in FINISHED
    ]
    if unfinished:
        raise Refused(f"milestone {initiative_id} still has {', '.join(unfinished)} to finish")


def approved_gates(project: Project) -> dict[str, str]:
    """Return each approved gate, by the name it was approved under, with its date."""
    gates = {}
    for key, value in project.meta.items():
        if not key.startswith("gate_"):
            continue
        name = key[len("gate_"):]
        if name.startswith("milestone_"):
            name = name.replace("_", "-")
        gates[name] = str(value)
    return gates


def set_phase(project: Project, items: dict[str, Item], to: str) -> None:
    """Move the project on one phase, or back to any earlier one but setup.

    Only a move forward has conditions: going back is how a project is put right.
    """
    if to not in PHASES:
        raise store.BadUsage(f"unknown phase: {to}; the phases are {', '.join(PHASES)}")
    now = project.meta.get("phase")
    onward = PHASES[PHASES.index(now) + 1:][:1] if now in PHASES else ()
    back = PHASES[1:PHASES.index(now)] if now in PHASES else ()
    allowed = [*onward, *back]
    if to not in allowed:
        raise Refused(
            f"cannot go from {now} to {to}; allowed: {', '.join(allowed) or 'none'}"
        )
    if to in back:  # what was approved is about to change
        for name in _UNDONE_BY[to]:
            project.meta.pop(store.gate_key(name), None)
    elif to == "breakdown":
        _require_gates(project, ["specs"])
    elif to == "build":
        _require_buildable(project, items)
    elif to == "release":
        _require_all_done(items)
        _require_gates(project, [_MILESTONE_GATE + item_id for item_id in _milestones(items)])
    elif to == "done":
        _require_gates(project, ["release"])
    project.meta["phase"] = to
    store.save_project_meta(project)


def set_milestone(project: Project, items: dict[str, Item], initiative_id: str) -> None:
    """Make the initiative the current milestone, once the one before is finished and passed."""
    milestones = _milestones(items)
    if initiative_id not in milestones:
        raise Refused(f"no milestone initiative with id {initiative_id}")
    current = str(project.meta.get("milestone", ""))
    if current != initiative_id and current in milestones:
        unfinished = [
            item.id for item in tickets_under(items, current)
            if item.meta.get("status") not in FINISHED
        ]
        if unfinished:
            raise Refused(f"milestone {current} still has {', '.join(unfinished)} to finish")
        _require_gates(project, [_MILESTONE_GATE + current])
    project.meta["milestone"] = initiative_id
    store.save_project_meta(project)


def set_limit(project: Project, key: str, value: str) -> None:
    """Change one of the project's limits. Nothing else in project.md is set this way."""
    if key not in _LIMITS:
        raise Refused(f"`{key}` cannot be set; the keys are {', '.join(_LIMITS)}")
    lowest = _LIMITS[key]
    if not value.isdecimal() or int(value) < lowest:
        raise Refused(f"{key} must be a whole number, {lowest} or more: {value}")
    project.meta[key] = int(value)
    store.save_project_meta(project)


def tickets_under(items: dict[str, Item], initiative_id: str) -> list[Item]:
    """Return the tickets of the initiative, by id."""
    found = []
    for item in items.values():
        if item.kind not in TICKET_KINDS:
            continue
        initiative = ready.initiative_of(items, item)
        if initiative and initiative.id == initiative_id:
            found.append(item)
    return sorted(found, key=lambda item: item.id)


def _milestones(items: dict[str, Item]) -> list[str]:
    return sorted(
        item.id for item in items.values()
        if item.kind == "initiative" and item.meta.get("milestone") is True
    )


def _require_gates(project: Project, names: list[str]) -> None:
    missing = [name for name in names if not project.meta.get(store.gate_key(name))]
    if missing:
        raise Refused(
            f"the owner has not approved: {', '.join(missing)} (`cont gate approve NAME`)"
        )


def _require_all_done(items: dict[str, Item]) -> None:
    unfinished = sorted(
        item.id for item in items.values()
        if item.kind in TICKET_KINDS and item.meta.get("status") not in FINISHED
    )
    if unfinished:
        shown = ", ".join(unfinished[:5]) + (", ..." if len(unfinished) > 5 else "")
        raise Refused(f"{len(unfinished)} tickets are not done: {shown}")


def _require_buildable(project: Project, items: dict[str, Item]) -> None:
    """Refuse to start building on a board that is not approved, sound and checkable."""
    _require_gates(project, ["board"])
    findings = validate(project)
    if findings:
        shown = "; ".join(" ".join(finding) for finding in findings[:5])
        more = "; ..." if len(findings) > 5 else ""
        raise Refused(f"`cont validate` reports {len(findings)} problems: {shown}{more}")
    used = {
        str(item.meta.get("lane", "")) for item in items.values()
        if item.kind in TICKET_KINDS and item.meta.get("status") != "dropped"
    }
    ungated = sorted(lane for lane in used if not project.pack["gates"].get(lane))
    if ungated:
        raise Refused(
            f"these lanes have tickets but no gates: {', '.join(ungated)}; "
            f"define them in the project's pack.json"
        )

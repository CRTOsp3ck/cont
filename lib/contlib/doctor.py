"""Checking that the tools a project's pack needs are installed. Installs nothing."""
from __future__ import annotations

from pathlib import Path

from contlib import shell, store

CHECK_TIMEOUT = 30  # seconds


def run_doctor(project: store.Project) -> dict:
    """Run the check of every prerequisite in the groups the project uses."""
    groups = project.meta.get("groups")
    if not isinstance(groups, list):
        raise store.BadUsage(f"{project.root / 'project.md'}: `groups` must be a list")
    items = [
        {
            "name": entry["name"],
            "group": entry["group"],
            "state": _state(entry, project.top),
            "install": entry["install"],
            "source": entry["source"],
            "size": entry["size"],
            "manual": entry["manual"],
        }
        for entry in project.pack["prerequisites"]
        if entry["group"] in groups
    ]
    return {"ok": all(item["state"] == "present" for item in items), "items": items}


def _state(entry: dict, cwd: Path) -> str:
    if _passes(entry["check"], cwd):
        return "present"
    return "missing" if entry["install"] else "manual"


def _passes(check: str, cwd: Path) -> bool:
    return shell.run(check, cwd, CHECK_TIMEOUT) == 0

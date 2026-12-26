"""Checking that the tools a project's pack needs are installed. Installs nothing."""
from __future__ import annotations

import contextlib
import os
import signal
import subprocess
from pathlib import Path

from contlib import store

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
    # No pipes, and a process group of its own: a check that hangs can be killed with
    # everything it started, and never holds up the wait.
    process = subprocess.Popen(
        ["/bin/sh", "-c", check],
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        return process.wait(timeout=CHECK_TIMEOUT) == 0
    except subprocess.TimeoutExpired:
        return False
    finally:
        if process.returncode is None:  # timed out or interrupted
            with contextlib.suppress(ProcessLookupError):
                os.killpg(process.pid, signal.SIGKILL)
            process.wait()

"""Running a pack's gate commands for a ticket and recording what they did."""
from __future__ import annotations

import json
import re
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from contlib import shell, store
from contlib.store import Item, Project, Refused

# Stage to the ticket status a recorded check needs.
STAGES = {"lane": "in_review", "integration": "integrating"}
TIMED_OUT = 124  # the exit value of `timeout`


def run_checks(project: Project, item: Item, stage: str, cwd: Path, record: bool) -> dict:
    """Run every gate of the stage in `cwd`. With `record`, keep the result under reviews/.

    Takes no lock: gates can run for minutes. Log paths are relative to the root
    when recorded, and absolute otherwise.
    """
    needed = STAGES[stage]
    status = item.meta.get("status")
    if record and status != needed:
        raise Refused(f"{item.id} is {status}; a recorded {stage} check needs {needed}")
    if stage == "integration":
        gates = project.pack["integration_gates"]
    else:
        gates = project.pack["gates"].get(item.meta.get("lane"), [])
    if not gates:  # a check that ran nothing must never read as a pass
        raise Refused("no gates defined")
    round_no = item.meta.get("review_round", 0)
    if not isinstance(round_no, int):
        raise store.BadUsage(f"{item.path}: `review_round` must be a whole number")
    commit = _head(cwd)

    if record:
        # An earlier result must not stand for a run that is interrupted.
        _record_path(project, item.id, round_no, stage).unlink(missing_ok=True)
        logs = project.reviews / item.id / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        prefix = f"round-{round_no}-{stage}-"
    else:
        logs = Path(tempfile.mkdtemp(prefix="cont-check-"))
        prefix = ""

    results = []
    for gate, name in zip(gates, _file_names(gates)):
        log = logs / f"{prefix}{name}.log"
        result = _run_gate(gate, cwd, log)
        result["log"] = log.relative_to(project.root).as_posix() if record else str(log)
        results.append(result)

    outcome = {
        "ticket": item.id,
        "round": round_no,
        "stage": stage,
        "commit": commit,
        "ok": all(result["exit"] == 0 for result in results),
        "ran_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "results": results,
    }
    if record:
        path = _record_path(project, item.id, round_no, stage)
        store.write_atomic(path, json.dumps(outcome, indent=2) + "\n")
    return outcome


def load_check_record(project: Project, ticket_id: str, round_no: int, stage: str) -> dict | None:
    """Return the recorded result of a round's stage, or None if there is none."""
    path = _record_path(project, ticket_id, round_no, stage)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except ValueError as error:
        raise store.BadUsage(f"{path}: {error}") from None


def _record_path(project: Project, ticket_id: str, round_no: int, stage: str) -> Path:
    return project.reviews / ticket_id / f"round-{round_no}.{stage}.checks.json"


def _head(cwd: Path) -> str:
    """Return the commit checked out in `cwd`."""
    result = subprocess.run(
        ["git", "-C", str(cwd), "rev-parse", "--verify", "HEAD"], capture_output=True, text=True
    )
    if result.returncode != 0:
        raise Refused(f"{cwd} is not inside a git checkout with a commit")
    return result.stdout.strip()


def _file_names(gates: list[dict]) -> list[str]:
    """Return a safe file name for each gate's log, no two the same."""
    names: list[str] = []
    for gate in gates:
        base = re.sub(r"[^A-Za-z0-9._-]", "-", gate["name"])
        name, number = base, 1
        while name in names:
            number += 1
            name = f"{base}-{number}"
        names.append(name)
    return names


def _run_gate(gate: dict, cwd: Path, log: Path) -> dict:
    started = time.monotonic()
    with open(log, "wb") as stream:  # straight to the file: output of any size
        code = shell.run(gate["cmd"], cwd, gate["timeout"], stream)
    if code is None:
        code = TIMED_OUT
    elif code < 0:  # killed by a signal: report it as a shell would
        code = 128 - code
    return {
        "name": gate["name"],
        "cmd": gate["cmd"],
        "exit": code,
        "seconds": round(time.monotonic() - started, 1),
    }

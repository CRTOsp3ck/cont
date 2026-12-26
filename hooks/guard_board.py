"""PreToolUse hook: stops Edit and Write from changing the board, the reviews and project.md.

Exit 2 denies the tool call. Anything unexpected exits 0, so a fault here
never blocks ordinary edits.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

FOLDERS_MESSAGE = (
    "The board and reviews folders are written only by the cont script. "
    "Use cont move, cont note or cont review."
)
PROJECT_MESSAGE = (  # it records the phase and the owner's approvals
    "project.md is written only by the cont script. "
    "Use cont set, cont phase, cont gate or cont milestone."
)
# Path under the root folder to what is said when an edit of it is denied.
GUARDED = {"board": FOLDERS_MESSAGE, "reviews": FOLDERS_MESSAGE, "project.md": PROJECT_MESSAGE}


def denial(payload: dict) -> str | None:
    """Return why the tool call is denied, or None if it may go ahead."""
    tool_input = payload["tool_input"]
    target = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not isinstance(target, str) or not target:
        return None
    path = Path(os.path.realpath(os.path.join(payload.get("cwd") or "", target)))
    for top in path.parents:
        marker = top / ".cont.json"
        if marker.is_file():
            root = json.loads(marker.read_text(encoding="utf-8"))["root"]
            for name, message in GUARDED.items():
                if _is_inside(path, top / root / name):
                    return message
            return None
    return None


def _is_inside(path: Path, guarded: Path) -> bool:
    """Whether `path` is the guarded file or folder, or is in it."""
    # Case is ignored because the default macOS filesystem ignores it.
    parts = [part.casefold() for part in path.parts]
    prefix = [part.casefold() for part in Path(os.path.realpath(guarded)).parts]
    return parts[: len(prefix)] == prefix


def main() -> int:
    try:
        message = denial(json.load(sys.stdin.buffer))
    except Exception:
        return 0
    if message is None:
        return 0
    print(message, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())

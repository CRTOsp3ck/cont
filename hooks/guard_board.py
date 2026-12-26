"""PreToolUse hook: stops Edit and Write from changing the board and reviews folders.

Exit 2 denies the tool call. Anything unexpected exits 0, so a fault here
never blocks ordinary edits.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

MESSAGE = (
    "The board and reviews folders are written only by the cont script. "
    "Use cont move, cont note or cont review."
)
GUARDED = ("board", "reviews")


def is_guarded(payload: dict) -> bool:
    tool_input = payload["tool_input"]
    target = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not isinstance(target, str) or not target:
        return False
    path = Path(os.path.realpath(os.path.join(payload.get("cwd") or "", target)))
    for top in path.parents:
        marker = top / ".cont.json"
        if marker.is_file():
            root = json.loads(marker.read_text(encoding="utf-8"))["root"]
            return any(_is_inside(path, top / root / name) for name in GUARDED)
    return False


def _is_inside(path: Path, folder: Path) -> bool:
    # Case is ignored because the default macOS filesystem ignores it.
    parts = [part.casefold() for part in path.parts]
    prefix = [part.casefold() for part in Path(os.path.realpath(folder)).parts]
    return parts[: len(prefix)] == prefix


def main() -> int:
    try:
        denied = is_guarded(json.load(sys.stdin.buffer))
    except Exception:
        return 0
    if not denied:
        return 0
    print(MESSAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())

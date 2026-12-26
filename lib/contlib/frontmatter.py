"""The header block at the top of board and review files.

A block between two `---` lines, one `key: value` per line. No nesting,
quoting or multi-line values.
"""

from __future__ import annotations

import re

TEXT_KEYS = {"title", "blocked_reason", "builder", "reviewer", "commit", "verified_commit"}

_FENCE = "---"
_DIGITS = re.compile(r"[0-9]+")


class HeaderError(Exception):
    def __init__(self, path: str, line: int, msg: str) -> None:
        super().__init__(f"{path}:{line}: {msg}")
        self.path = path
        self.line = line
        self.msg = msg


class HeaderValueError(ValueError):
    def __init__(self, key: str, msg: str) -> None:
        super().__init__(f"{key!r}: {msg}")
        self.key = key
        self.msg = msg


def parse(text: str, path: str = "") -> tuple[dict, str]:
    """Split text into its header values and the body after the header."""
    lines = text.split("\n")
    if lines[0] != _FENCE:
        raise HeaderError(path, 1, "file does not start with ---")

    meta: dict = {}
    for index in range(1, len(lines)):
        line = lines[index]
        number = index + 1
        if line == _FENCE:
            return meta, "\n".join(lines[number:])
        if not line and number == len(lines):
            break
        if line[:1].isspace():
            raise HeaderError(path, number, "indented line; nesting is not supported")
        key, separator, raw = line.partition(": ")
        if not separator:
            if not line.endswith(":"):
                raise HeaderError(path, number, "expected `key: value`")
            key = line[:-1]
        if not key:
            raise HeaderError(path, number, "missing key")
        if key in meta:
            raise HeaderError(path, number, f"duplicate key `{key}`")
        meta[key] = raw if key in TEXT_KEYS else _value(raw)

    last = len(lines) - 1 if text.endswith("\n") else len(lines)
    raise HeaderError(path, last, "header is not closed with ---")


def dump(meta: dict, body: str) -> str:
    """Write header values, in their order, followed by the body."""
    lines = [_FENCE]
    for key, value in meta.items():
        _check(key, value)
        text = _text(value)
        lines.append(f"{key}: {text}" if text else f"{key}:")
    lines.append(_FENCE)
    return "\n".join(lines) + "\n" + body


def _check(key: str, value: int | bool | list[str] | str) -> None:
    """Refuse anything that would not read back as it was written."""
    items = value if isinstance(value, list) else [value]
    if any("\n" in str(part) or "\r" in str(part) for part in [key, *items]):
        raise HeaderValueError(key, "line breaks are not allowed")
    if isinstance(value, list) and any("," in item for item in value):
        raise HeaderValueError(key, "list items cannot contain commas")


def _value(raw: str) -> int | bool | list[str] | str:
    if _DIGITS.fullmatch(raw):
        return int(raw)
    if raw in ("true", "false"):
        return raw == "true"
    if raw.startswith("[") and raw.endswith("]"):
        return [item.strip() for item in raw[1:-1].split(",") if item.strip()]
    return raw


def _text(value: int | bool | list[str] | str) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return "[" + ", ".join(value) + "]"
    return str(value)

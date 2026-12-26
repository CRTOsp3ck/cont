"""Reading a pack manifest and checking its shape."""
from __future__ import annotations

import json
from pathlib import Path


class PackError(Exception):
    """A pack manifest cannot be read or has the wrong shape."""


def load_pack(path: Path) -> dict:
    """Return the manifest at `path`. The files it names are not looked at."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        _check(data)
    except OSError as error:
        raise PackError(f"{path}: {error.strerror}") from None
    except ValueError as error:  # bad JSON or bad UTF-8
        raise PackError(f"{path}: {error}") from None
    except PackError as error:
        raise PackError(f"{path}: {error}") from None
    return data


def _check(data: object) -> None:
    manifest = _object(data, "the manifest", (
        "name", "specs", "lanes", "integration_lane", "gates", "integration_gates",
        "milestones", "prerequisites", "standards", "review_checklist", "release",
    ))
    for key in ("name", "review_checklist", "release"):
        _text(manifest[key], key)
    for key in ("milestones", "standards"):
        for index, value in enumerate(_list(manifest[key], key)):
            _text(value, f"{key}[{index}]")
    for index, value in enumerate(_list(manifest["specs"], "specs")):
        where = f"specs[{index}]"
        spec = _object(value, where, ("file", "template"))
        for key in ("file", "template"):
            _text(spec[key], f"{where}.{key}")
    _check_lanes(manifest)
    for index, value in enumerate(_list(manifest["prerequisites"], "prerequisites")):
        _check_prerequisite(value, f"prerequisites[{index}]")


def _check_lanes(manifest: dict) -> None:
    lanes = _object(manifest["lanes"], "lanes")
    for name, value in lanes.items():
        limit = _object(value, f"lanes.{name}", ("limit",))["limit"]
        if not _is_int(limit) or limit < 0:
            raise PackError(f"lanes.{name}.limit must be 0 or a positive whole number")
    integration = manifest["integration_lane"]
    if integration is not None:
        _known_lane(_text(integration, "integration_lane"), lanes, "integration_lane")
    for lane, gates in _object(manifest["gates"], "gates").items():
        _known_lane(lane, lanes, "gates")
        _check_gates(gates, f"gates.{lane}")
    _check_gates(manifest["integration_gates"], "integration_gates")


def _check_gates(value: object, where: str) -> None:
    for index, entry in enumerate(_list(value, where)):
        here = f"{where}[{index}]"
        gate = _object(entry, here, ("name", "cmd", "timeout"))
        name = _text(gate["name"], f"{here}.name")
        _command(gate["cmd"], f"{here}.cmd", f"gate `{name}`")
        if not _is_int(gate["timeout"]) or gate["timeout"] <= 0:
            raise PackError(f"{here}.timeout must be a positive whole number of seconds")


def _check_prerequisite(value: object, where: str) -> None:
    keys = ("name", "group", "check", "install", "source", "size", "manual")
    entry = _object(value, where, keys)
    for key in keys:
        if entry[key] is None and key in ("install", "manual"):
            continue
        _text(entry[key], f"{where}.{key}")
    _command(entry["check"], f"{where}.check", f"prerequisite `{entry['name']}`")


def _known_lane(name: str, lanes: dict, where: str) -> None:
    if name not in lanes:
        raise PackError(f"{where} names unknown lane `{name}`")


def _object(value: object, where: str, required: tuple[str, ...] = ()) -> dict:
    if not isinstance(value, dict):
        raise PackError(f"{where} must be an object")
    for key in required:
        if key not in value:
            raise PackError(f"{where}: missing key `{key}`")
    return value


def _list(value: object, where: str) -> list:
    if not isinstance(value, list):
        raise PackError(f"{where} must be a list")
    return value


def _text(value: object, where: str) -> str:
    if not isinstance(value, str):
        raise PackError(f"{where} must be text")
    return value


def _command(value: object, where: str, owner: str) -> str:
    """A shell command. A blank one would exit 0 and read as a pass."""
    if not _text(value, where).strip():
        raise PackError(f"{where} ({owner}) is blank; give a command to run")
    return value


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)

"""Command line entry point."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Callable

from contlib import __version__, doctor, frontmatter, pack, store

_PACKS = Path(__file__).resolve().parents[2] / "packs"

# Command name to handler. A handler takes the parsed arguments and returns an exit code.
COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {}


def _init(args: argparse.Namespace) -> int:
    pack_dir = _PACKS / args.pack
    # A pack is a plain folder name, never a path.
    if args.pack != Path(args.pack).name or not (pack_dir / "pack.json").is_file():
        raise store.BadUsage(f"unknown pack: {args.pack}")
    project = store.init_project(Path.cwd(), pack_dir, args.root)
    print(f"created a cont project in {project.root}")
    return 0


COMMANDS["init"] = _init


def _doctor(args: argparse.Namespace) -> int:
    report = doctor.run_doctor(store.find_project(Path.cwd()))
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        for item in report["items"]:
            print(_doctor_line(item))
    if not report["ok"]:
        count = sum(item["state"] != "present" for item in report["items"])
        raise store.Refused(f"prerequisites not present: {count}")
    return 0


def _doctor_line(item: dict) -> str:
    line = f"{item['state']:<8} {item['name']} ({item['group']})"
    if item["state"] == "missing":
        line += f": install with `{item['install']}` from {item['source']}, {item['size']}"
    elif item["state"] == "manual" and item["manual"]:
        line += f": {item['manual']}"
    return " ".join(line.splitlines())  # one line per item, whatever the pack says


COMMANDS["doctor"] = _doctor


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cont")
    parser.add_argument("--version", action="version", version=f"cont {__version__}")
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND", required=True)
    commands = {}
    for name, handler in COMMANDS.items():
        commands[name] = subparsers.add_parser(name)
        commands[name].set_defaults(handler=handler)
    commands["init"].add_argument("--pack", required=True, metavar="NAME")
    commands["init"].add_argument(
        "--root", default="docs", metavar="DIR", help="relative to the top of the project"
    )
    commands["doctor"].add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exit_request:  # argparse exits on --version, --help and bad usage
        return int(exit_request.code or 0)
    try:
        return args.handler(args)
    except store.Refused as error:
        print(f"refused: {error}", file=sys.stderr)
        return 1
    except (
        store.NotAProject,
        store.BadUsage,
        pack.PackError,
        frontmatter.HeaderError,
        frontmatter.HeaderValueError,
        OSError,
        UnicodeError,
    ) as error:
        print(f"cont: {error}", file=sys.stderr)
        return 2

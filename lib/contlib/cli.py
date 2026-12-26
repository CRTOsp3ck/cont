"""Command line entry point."""
from __future__ import annotations

import argparse
from typing import Callable

from contlib import __version__

# Command name to handler. A handler takes the parsed arguments and returns an exit code.
COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cont")
    parser.add_argument("--version", action="version", version=f"cont {__version__}")
    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND", required=True)
    for name, handler in COMMANDS.items():
        subparsers.add_parser(name).set_defaults(handler=handler)
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exit_request:  # argparse exits on --version, --help and bad usage
        return int(exit_request.code or 0)
    return args.handler(args)

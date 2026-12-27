"""Command line entry point."""
from __future__ import annotations

import argparse
import contextlib
import json
import os
import select
import stat
import sys
from pathlib import Path
from typing import Callable, Iterator

from contlib import (
    __version__, board, checks, doctor, frontmatter, gitops, items, pack, phases, ready, replan,
    rules, store,
)

_PACKS = Path(__file__).resolve().parents[2] / "packs"

# Command name to handler. A handler takes the parsed arguments and returns an exit code.
COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {}


@contextlib.contextmanager
def _changing_board(project: store.Project) -> Iterator[None]:
    """Hold the board for a change, then bring BOARD.md up to date if it succeeded."""
    with store.board_lock(project):
        yield
        board.write(project)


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


def _new(args: argparse.Namespace) -> int:
    if not args.title.strip():
        raise store.BadUsage("--title cannot be empty")
    project = store.find_project(Path.cwd())
    # Read before locking: a slow writer on stdin must not hold up the board.
    body = _piped_text() if args.kind in items.TICKET_KINDS else ""
    with _changing_board(project):
        print(_new_item(project, args, body))
    return 0


def _piped_text() -> str:
    """Return what was piped or redirected to stdin, or "" if nothing was."""
    if sys.stdin is None or sys.stdin.isatty():  # None when stdin is closed
        return ""
    # Some agent shells hand over a socket that is never written to or closed.
    if stat.S_ISSOCK(os.fstat(sys.stdin.fileno()).st_mode):
        if not select.select([sys.stdin], [], [], 1.0)[0]:
            return ""
    return sys.stdin.read()


def _new_item(project: store.Project, args: argparse.Namespace, body: str) -> str:
    if args.kind == "initiative":
        return items.new_initiative(project, args.title, args.milestone, args.order)
    if args.kind == "epic":
        return items.new_epic(project, args.title, args.parent)
    return items.new_ticket(
        project,
        args.kind,
        args.title,
        body,
        parent=args.parent,
        lane=args.lane,
        deps=_comma_list(",".join(args.deps)),
        touches=_comma_list(",".join(args.touches)),
        specs=args.spec,
        template=_PACKS / str(project.meta.get("pack", "")) / "templates" / "ticket.md",
    )


def _comma_list(text: str) -> list[str]:
    return [part.strip() for part in text.split(",") if part.strip()]


COMMANDS["new"] = _new


def _edit(args: argparse.Namespace) -> int:
    if args.title is not None and not args.title.strip():
        raise store.BadUsage("--title cannot be empty")
    project = store.find_project(Path.cwd())
    changes = replan.Changes(
        body=_piped_text(),  # before locking, as in `new`
        title=args.title,
        lane=args.lane,
        deps=None if args.deps is None else _comma_list(",".join(args.deps)),
        touches=None if args.touches is None else _comma_list(",".join(args.touches)),
        specs=None if args.spec is None else [spec for spec in args.spec if spec.strip()],
        parent=args.parent,
    )
    if changes == replan.Changes(body=changes.body) and not changes.body.strip():
        raise store.BadUsage("nothing to change: give an option, or a new body on stdin")
    with _changing_board(project):
        replan.edit(project, store.load_items(project), args.id, changes)
    return 0


COMMANDS["edit"] = _edit


def _drop(args: argparse.Namespace) -> int:
    project = store.find_project(Path.cwd())
    with _changing_board(project):
        replan.drop(
            project, store.load_items(project), args.id, args.reason, abandon=args.abandon
        )
    return 0


COMMANDS["drop"] = _drop


def _restamp(args: argparse.Namespace) -> int:
    project = store.find_project(Path.cwd())
    with _changing_board(project):
        items.restamp(project, args.id)
    return 0


COMMANDS["restamp"] = _restamp


def _validate(args: argparse.Namespace) -> int:
    findings = items.validate(store.find_project(Path.cwd()))
    for finding in findings:
        print(" ".join(" ".join(finding).splitlines()))  # one line per finding
    if findings:
        raise store.Refused(f"problems on the board: {len(findings)}")
    return 0


COMMANDS["validate"] = _validate


def _check(args: argparse.Namespace) -> int:
    project = store.find_project(Path.cwd())
    # Locked only to read: gates can run for minutes and must not block the board.
    with store.board_lock(project):
        item = rules.ticket(store.load_items(project), args.id)
    rules.require_not_dropped(item)
    cwd = Path(args.cwd).resolve()
    outcome = checks.run_checks(project, item, args.stage, cwd, record=not args.no_record)
    for result in outcome["results"]:
        line = f"{result['name']} exit={result['exit']} {result['seconds']}s"
        # A record's log paths are relative to the root; with none, they are absolute.
        if args.no_record or result["exit"] != 0:
            line += f" log={project.root / result['log']}"
        print(" ".join(line.splitlines()))
    if "record" in outcome:
        print(" ".join(f"record={outcome['record']}".splitlines()))
    if "warning" in outcome:
        print(" ".join(f"warning: {outcome['warning']}".splitlines()), file=sys.stderr)
    if "error" in outcome:
        raise store.Refused(outcome["error"])
    if not outcome["ok"]:
        failed = sum(result["exit"] != 0 for result in outcome["results"])
        raise store.Refused(f"gates failed: {failed} of {len(outcome['results'])}")
    return 0


COMMANDS["check"] = _check


def _claim(args: argparse.Namespace) -> int:
    project = store.find_project(Path.cwd())
    with _changing_board(project):
        rules.claim(project, store.load_items(project), args.id, args.builder)
    return 0


COMMANDS["claim"] = _claim


def _move(args: argparse.Namespace) -> int:
    project = store.find_project(Path.cwd())
    with _changing_board(project):
        rules.move(project, store.load_items(project), args.id, args.status, args.reason)
    return 0


COMMANDS["move"] = _move


def _unblock(args: argparse.Namespace) -> int:
    project = store.find_project(Path.cwd())
    with _changing_board(project):
        rules.unblock(project, store.load_items(project), args.id, args.rounds)
    return 0


COMMANDS["unblock"] = _unblock


def _merge(args: argparse.Namespace) -> int:
    project = store.find_project(Path.cwd())
    with _changing_board(project):
        print(rules.merge(project, store.load_items(project), args.id))
    return 0


COMMANDS["merge"] = _merge


def _note(args: argparse.Namespace) -> int:
    project = store.find_project(Path.cwd())
    with _changing_board(project):
        rules.note(project, store.load_items(project), args.id, args.text)
    return 0


COMMANDS["note"] = _note


def _review(args: argparse.Namespace) -> int:
    project = store.find_project(Path.cwd())
    body = _piped_text()  # before locking, as in `new`
    with _changing_board(project):
        item = rules.ticket(store.load_items(project), args.id)
        # From where the reviewer stands, so that HEAD means the checkout they read.
        commit = gitops.resolve_commit(Path.cwd(), args.commit)
        if commit is None:
            raise store.Refused(f"no commit `{args.commit}`")
        rules.record_review(project, item, args.verdict, args.reviewer, commit, body)
    return 0


COMMANDS["review"] = _review


def _worktree(args: argparse.Namespace) -> int:
    project = store.find_project(Path.cwd())
    if args.remove:  # cleaning up must work even when the ticket is gone, so none is read
        gitops.remove_worktree(project, args.id)
        return 0
    with store.board_lock(project):
        item = store.load_ticket(project, args.id)
    if item is None:
        raise store.Refused(f"no ticket with id {args.id}")
    rules.require_not_dropped(item)
    print(gitops.ensure_worktree(project, args.id))
    return 0


COMMANDS["worktree"] = _worktree


def _next(args: argparse.Namespace) -> int:
    project = store.find_project(Path.cwd())
    with store.board_lock(project):
        found = ready.next_tickets(project, store.load_items(project))
    if args.json:
        entries = [
            {
                "id": item.id,
                "lane": item.meta.get("lane", ""),
                "title": item.meta.get("title", ""),
                "touches": item.meta.get("touches", []),
            }
            for item in found
        ]
        print(json.dumps(entries, indent=2))
    else:
        for item in found:
            print(f"{item.id} {item.meta.get('lane', '')} {item.meta.get('title', '')}")
    return 0


COMMANDS["next"] = _next


def _status(args: argparse.Namespace) -> int:
    project = store.find_project(Path.cwd())
    with store.board_lock(project):
        report = board.summary(project, store.load_items(project))
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print("\n".join(_status_lines(report)))
    return 0


def _status_lines(report: dict) -> list[str]:
    complete = " (complete)" if report["milestone_complete"] else ""
    gates = ", ".join(f"{name} {day}" for name, day in report["gates"].items())
    counts = ", ".join(f"{name} {count}" for name, count in report["counts"].items() if count)
    return [
        f"phase: {report['phase']}",
        f"milestone: {report['milestone'] or 'none'}{complete}",
        f"gates: {gates or 'none'}",
        f"tickets: {counts or 'none'}",
        *(
            f"active: {entry['id']} {entry['status']} {entry['builder']}"
            for entry in report["active"]
        ),
        *(f"blocked: {entry['id']} {entry['reason']}" for entry in report["blocked"]),
    ]


COMMANDS["status"] = _status


def _board(args: argparse.Namespace) -> int:
    with _changing_board(store.find_project(Path.cwd())):
        pass  # nothing to change: only BOARD.md is wanted
    return 0


COMMANDS["board"] = _board


def _gate(args: argparse.Namespace) -> int:
    project = store.find_project(Path.cwd())
    with _changing_board(project):
        phases.approve_gate(project, store.load_items(project), args.name)
    return 0


COMMANDS["gate"] = _gate


def _phase(args: argparse.Namespace) -> int:
    project = store.find_project(Path.cwd())
    if args.name is None:
        print(project.meta.get("phase", ""))
        return 0
    with _changing_board(project):
        phases.set_phase(project, store.load_items(project), args.name)
    return 0


COMMANDS["phase"] = _phase


def _milestone(args: argparse.Namespace) -> int:
    project = store.find_project(Path.cwd())
    with _changing_board(project):
        phases.set_milestone(project, store.load_items(project), args.id)
    return 0


COMMANDS["milestone"] = _milestone


def _set(args: argparse.Namespace) -> int:
    project = store.find_project(Path.cwd())
    with store.board_lock(project):  # BOARD.md shows neither limit
        phases.set_limit(project, args.key, args.value)
    return 0


COMMANDS["set"] = _set


def _add_new_arguments(parser: argparse.ArgumentParser) -> None:
    kinds = parser.add_subparsers(dest="kind", metavar="KIND", required=True)
    for kind in store.KINDS:
        sub = kinds.add_parser(kind)
        sub.add_argument("--title", required=True, metavar="T")
        if kind == "initiative":
            sub.add_argument("--milestone", action="store_true")
            sub.add_argument("--order", type=_whole_number, default=0, metavar="N")
            continue
        sub.add_argument("--parent", required=True, metavar="ID")
        if kind in items.TICKET_KINDS:
            sub.add_argument("--lane", required=True, metavar="L")
            sub.add_argument("--deps", action="append", default=[], metavar="A,B")
            sub.add_argument("--touches", action="append", default=[], metavar="P1,P2")
            sub.add_argument("--spec", action="append", default=[], metavar="FILE#slug")


def _add_replan_arguments(edit: argparse.ArgumentParser, drop: argparse.ArgumentParser) -> None:
    edit.add_argument("id", metavar="ID")
    edit.add_argument("--title", metavar="T")
    edit.add_argument("--lane", metavar="L")
    edit.add_argument("--deps", action="append", metavar="A,B")
    edit.add_argument("--touches", action="append", metavar="P1,P2")
    edit.add_argument("--spec", action="append", metavar="FILE#slug")
    edit.add_argument("--parent", metavar="EPC-ID")
    drop.add_argument("id", metavar="ID")
    drop.add_argument("--reason", required=True, metavar="TEXT")
    drop.add_argument("--abandon", action="store_true", help="drop a ticket even if started")


def _whole_number(text: str) -> int:
    if not text.isdecimal():  # the header reads only digits back as a number
        raise argparse.ArgumentTypeError(f"must be 0 or a positive whole number: {text}")
    return int(text)


def _positive_number(text: str) -> int:
    if _whole_number(text) == 0:
        raise argparse.ArgumentTypeError("must be 1 or more")
    return int(text)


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
    for name in ("doctor", "next", "status"):
        commands[name].add_argument("--json", action="store_true")
    commands["gate"].add_argument("action", choices=("approve",))
    commands["gate"].add_argument("name", metavar="NAME")
    commands["phase"].add_argument("name", nargs="?", metavar="NAME")
    commands["milestone"].add_argument("id", metavar="INI-ID")
    commands["set"].add_argument("key", metavar="KEY", help="max_parallel or run_limit")
    commands["set"].add_argument("value", metavar="VALUE", help="a whole number")
    _add_new_arguments(commands["new"])
    _add_replan_arguments(commands["edit"], commands["drop"])
    commands["restamp"].add_argument("id", metavar="ID")
    commands["check"].add_argument("id", metavar="ID")
    commands["check"].add_argument("--stage", choices=tuple(checks.STAGES), default="lane")
    commands["check"].add_argument("--cwd", default=".", metavar="DIR")
    commands["check"].add_argument("--no-record", action="store_true")
    for name in ("claim", "move", "unblock", "merge", "note", "review", "worktree"):
        commands[name].add_argument("id", metavar="ID")
    commands["claim"].add_argument("--builder", required=True, metavar="NAME")
    commands["move"].add_argument("status", metavar="STATUS")
    commands["move"].add_argument("--reason", metavar="TEXT")
    commands["unblock"].add_argument("--rounds", type=_positive_number, metavar="N")
    commands["note"].add_argument("text", metavar="TEXT")
    commands["review"].add_argument("--verdict", required=True, choices=("pass", "fail"))
    commands["review"].add_argument("--reviewer", required=True, metavar="NAME")
    commands["review"].add_argument("--commit", required=True, metavar="SHA")
    commands["worktree"].add_argument("--remove", action="store_true")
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

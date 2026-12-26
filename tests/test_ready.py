from __future__ import annotations

import json
import unittest
from pathlib import Path

from helpers import add_ticket, cont, frontmatter, make_project, set_status

from contlib import ready


def set_project(top: Path, **values: object) -> None:
    """Change header values of project.md directly."""
    path = top / "docs/project.md"
    meta, body = frontmatter.parse(path.read_text(encoding="utf-8"), str(path))
    meta.update(values)
    path.write_text(frontmatter.dump(meta, body), encoding="utf-8")


def set_ticket(top: Path, tid: str, **values: object) -> None:
    path = next((top / "docs/board/tickets").glob(f"{tid}*.md"))
    meta, body = frontmatter.parse(path.read_text(encoding="utf-8"), str(path))
    meta.update(values)
    path.write_text(frontmatter.dump(meta, body), encoding="utf-8")


def set_lanes(top: Path, integration: str | None = None, **limits: int) -> None:
    """Add lanes with these limits to the project's pack."""
    path = top / "docs/pack.json"
    manifest = json.loads(path.read_text(encoding="utf-8"))
    manifest["lanes"].update({name: {"limit": limit} for name, limit in limits.items()})
    manifest["integration_lane"] = integration
    path.write_text(json.dumps(manifest), encoding="utf-8")


class ReadyCase(unittest.TestCase):
    def setUp(self) -> None:
        self.top = make_project()

    def ticket(self, **options: str) -> str:
        return add_ticket(self.top, **options)

    def ok(self, *args: str) -> str:
        result = cont(self.top, *args)
        self.assertEqual(result.returncode, 0, f"{args}: {result.stderr}")
        return result.stdout

    def next(self) -> list[str]:
        return [entry["id"] for entry in json.loads(self.ok("next", "--json"))]


class OverlapTests(unittest.TestCase):
    def test_overlap_is_by_path_parts(self) -> None:
        for a, b, expected in (
            (["src/a"], ["src/a"], True),
            (["src"], ["src/a/b.py"], True),
            (["src/a/b.py"], ["src/"], True),
            (["./src/a"], ["src/a/"], True),
            (["docs", "src/a"], ["lib", "src/a/x"], True),
            (["."], ["src"], True),
            (["src/a"], ["src/ab"], False),
            (["src/a"], ["lib/a"], False),
            ([], ["src"], False),
        ):
            self.assertIs(ready.overlaps(a, b), expected, f"{a} {b}")


class NextTests(ReadyCase):
    def test_next_prints_id_lane_title(self) -> None:
        self.assertEqual(self.ok("next"), "")
        self.assertEqual(json.loads(self.ok("next", "--json")), [])
        tid = self.ticket(title="Make it", touches="src/a")
        self.assertEqual(self.ok("next"), f"{tid} code Make it\n")
        self.assertEqual(
            json.loads(self.ok("next", "--json")),
            [{"id": tid, "lane": "code", "title": "Make it", "touches": ["src/a"]}],
        )

    def test_next_skips_unmet_deps(self) -> None:
        first = self.ticket()
        second = self.ticket(deps=first)
        self.assertEqual(self.next(), [first])
        set_status(self.top, first, "verified")
        self.assertEqual(self.next(), [])
        set_status(self.top, first, "done")
        self.assertEqual(self.next(), [second])

    def test_next_respects_max_parallel(self) -> None:
        ids = [self.ticket() for _ in range(5)]
        self.assertEqual(self.next(), ids[:3])
        for status in ("in_progress", "in_review", "changes_requested"):
            set_status(self.top, ids[0], status)
            self.assertEqual(self.next(), ids[1:3], status)
        for status in ("integrating", "verified", "blocked", "done"):
            set_status(self.top, ids[0], status)
            self.assertEqual(self.next(), ids[1:4], status)
        set_project(self.top, max_parallel=1)
        self.assertEqual(self.next(), [ids[1]])

    def test_next_respects_lane_limit(self) -> None:
        set_lanes(self.top, art=1)
        art = [self.ticket(lane="art") for _ in range(2)]
        code = self.ticket()
        self.assertEqual(self.next(), [art[0], code])
        set_status(self.top, art[0], "in_review")
        self.assertEqual(self.next(), [code])

    def test_next_never_returns_overlapping_pair(self) -> None:
        first = self.ticket(touches="src/a")
        self.ticket(touches="src/a/b.py")
        third = self.ticket(touches="src/ab")
        self.ticket(touches="src")
        self.assertEqual(self.next(), [first, third])

    def test_next_holds_touches_of_busy_tickets(self) -> None:
        busy = self.ticket(touches="src/a")
        clash = self.ticket(touches="src/a/b.py")
        free = self.ticket(touches="lib")
        for status in ("in_progress", "in_review", "changes_requested", "integrating", "verified"):
            set_status(self.top, busy, status)
            self.assertEqual(self.next(), [free], status)
            set_ticket(self.top, busy, status="blocked", blocked_from=status)
            self.assertEqual(self.next(), [free], f"blocked from {status}")
        set_ticket(self.top, busy, status="blocked", blocked_from="todo")
        self.assertEqual(self.next(), [clash, free])
        set_status(self.top, busy, "done")
        self.assertEqual(self.next(), [clash, free])

    def test_integrating_counts_only_against_integration_lane(self) -> None:
        set_lanes(self.top, integration="editor", editor=1, art=1)
        first = self.ticket(lane="art")
        art = self.ticket(lane="art")
        editor = self.ticket(lane="editor")
        code = [self.ticket() for _ in range(3)]
        set_status(self.top, first, "integrating")
        # Neither its own lane nor max_parallel counts it; the integration lane does.
        self.assertEqual(self.next(), [art, *code[:2]])
        set_status(self.top, first, "verified")
        self.assertEqual(self.next(), [art, editor, code[0]])

    def test_integrating_counts_nowhere_without_integration_lane(self) -> None:
        set_lanes(self.top, art=1)
        first = self.ticket(lane="art")
        second = self.ticket(lane="art")
        set_status(self.top, first, "integrating")
        self.assertEqual(self.next(), [second])

    def test_next_orders_by_initiative_order_then_id(self) -> None:
        early = self.ticket()
        later = self.ok("new", "initiative", "--title", "First", "--order", "0").strip()
        set_order = next((self.top / "docs/board/initiatives").glob("INI-001*.md"))
        set_order.write_text(set_order.read_text().replace("order: 0", "order: 5"))
        epic = self.ok("new", "epic", "--title", "E", "--parent", later).strip()
        urgent = self.ticket()
        set_ticket(self.top, urgent, epic=epic)
        self.assertEqual(self.next(), [urgent, early])

    def test_next_limited_to_current_milestone(self) -> None:
        outside = self.ticket()
        milestone = self.ok("new", "initiative", "--title", "M", "--milestone").strip()
        epic = self.ok("new", "epic", "--title", "E", "--parent", milestone).strip()
        inside = self.ticket()
        set_ticket(self.top, inside, epic=epic)
        self.assertEqual(self.next(), [outside, inside])
        self.ok("milestone", milestone)
        self.assertEqual(self.next(), [inside])

    def test_next_on_cyclic_board_returns_and_exits(self) -> None:
        first = self.ticket()
        second = self.ticket(deps=first)
        free = self.ticket()
        set_ticket(self.top, first, deps=[second])
        self.assertEqual(self.next(), [free])

    def test_damaged_header_stops_next_and_status(self) -> None:
        tid = self.ticket()
        path = next((self.top / "docs/board/tickets").glob(f"{tid}*.md"))
        path.write_text("---\nid: TSK-0001\n  nested\n---\n")
        board = self.top / "docs/board/BOARD.md"
        before = board.read_text()
        for command in (["next"], ["status"], ["status", "--json"]):
            result = cont(self.top, *command)
            self.assertEqual(result.returncode, 2, command)
            self.assertIn(f"{path}:3:", result.stderr)
            self.assertEqual(result.stdout, "")
        self.assertEqual(board.read_text(), before)


if __name__ == "__main__":
    unittest.main()

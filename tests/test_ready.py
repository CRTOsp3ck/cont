from __future__ import annotations

import json
import unittest
from pathlib import Path

from helpers import add_ticket, cont, frontmatter, make_project, set_project, set_status

from contlib import ready


def set_ticket(top: Path, tid: str, **values: object) -> None:
    path = next((top / "docs/board/tickets").glob(f"{tid}*.md"))
    meta, body = frontmatter.parse(path.read_text(encoding="utf-8"), str(path))
    meta.update(values)
    path.write_text(frontmatter.dump(meta, body), encoding="utf-8")


def set_initiative(top: Path, item_id: str, **values: object) -> None:
    path = next((top / "docs/board/initiatives").glob(f"{item_id}*.md"))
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
        set_project(self.top, phase="build")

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


class ClaimStartTests(ReadyCase):
    """`claim` holds a ticket that is not started to the same rules as `next`."""

    def claim(self, tid: str) -> None:
        self.ok("claim", tid, "--builder", "b1")

    def refused(self, tid: str) -> str:
        result = cont(self.top, "claim", tid, "--builder", "b1")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertTrue(result.stderr.startswith("refused:"), result.stderr)
        return result.stderr

    def test_claim_refused_over_the_cap(self) -> None:
        ids = [self.ticket() for _ in range(4)]
        for tid in ids[:3]:
            self.claim(tid)
        self.assertIn("max_parallel", self.refused(ids[3]))

    def test_claim_refused_over_a_lane_limit(self) -> None:
        set_lanes(self.top, art=1)
        first, second = self.ticket(lane="art"), self.ticket(lane="art")
        self.claim(first)
        self.assertIn("lane art", self.refused(second))

    def test_claim_refused_on_a_touches_overlap(self) -> None:
        busy = self.ticket(touches="src/a")
        clash = self.ticket(touches="src/a/b.py")
        set_status(self.top, busy, "verified")
        message = self.refused(clash)
        self.assertIn(busy, message)

    def test_claim_refused_outside_the_current_milestone(self) -> None:
        later = self.ticket()
        set_initiative(self.top, "INI-001", milestone=True)
        milestone = self.ok("new", "initiative", "--title", "M", "--milestone").strip()
        self.ok("milestone", milestone)
        self.assertIn(milestone, self.refused(later))

    def test_claim_accepts_a_ticket_that_next_leaves_for_later(self) -> None:
        ids = [self.ticket() for _ in range(5)]
        self.assertEqual(self.next(), ids[:3])
        self.claim(ids[3])

    def test_hand_over_is_not_held_to_the_start_rules(self) -> None:
        ids = [self.ticket(touches="src") for _ in range(2)]
        set_project(self.top, max_parallel=1)
        for status in ("in_progress", "changes_requested"):
            for tid in ids:
                set_status(self.top, tid, status)
            self.ok("claim", ids[0], "--builder", "b2")


class PhaseStartTests(ReadyCase):
    """Work is only started in the build phase."""

    def test_nothing_starts_before_build(self) -> None:
        tid = self.ticket()
        for phase in ("setup", "specs", "breakdown", "release", "done"):
            set_project(self.top, phase=phase)
            self.assertEqual(self.next(), [], phase)
            result = cont(self.top, "claim", tid, "--builder", "b1")
            self.assertEqual(result.returncode, 1, phase)
            self.assertIn("build phase", result.stderr)

    def test_nothing_starts_after_going_back_to_specs(self) -> None:
        tid = self.ticket()
        self.assertEqual(self.next(), [tid])
        self.ok("phase", "specs")
        self.assertEqual(self.next(), [])
        self.assertEqual(cont(self.top, "claim", tid, "--builder", "b1").returncode, 1)

    def test_hand_over_works_in_any_phase(self) -> None:
        tid = self.ticket()
        set_status(self.top, tid, "in_progress")
        set_project(self.top, phase="specs")
        self.ok("claim", tid, "--builder", "b2")


class UnblockTests(ReadyCase):
    """A ticket comes back from blocked only when there is a slot for it."""

    def refused(self, tid: str) -> str:
        result = cont(self.top, "unblock", tid)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("slot is free", result.stderr)
        return result.stderr

    def test_unblock_cannot_pass_max_parallel(self) -> None:
        a, b, c, d = (self.ticket() for _ in range(4))
        for tid in (a, b, c):
            self.ok("claim", tid, "--builder", "b1")
        self.ok("move", a, "blocked", "--reason", "why")
        self.ok("claim", d, "--builder", "b1")
        self.assertIn("max_parallel", self.refused(a))
        self.assertIn(f"{a} T (blocked)", (self.top / "docs/board/BOARD.md").read_text())
        set_status(self.top, b, "done")
        self.ok("unblock", a)

    def test_unblock_cannot_pass_a_lane_limit(self) -> None:
        set_lanes(self.top, art=1)
        first, second = self.ticket(lane="art"), self.ticket(lane="art")
        for status in ("in_progress", "in_review", "changes_requested"):
            set_ticket(self.top, first, status="blocked", blocked_from=status)
            set_status(self.top, second, "in_progress")
            self.assertIn("lane art", self.refused(first), status)
        set_status(self.top, second, "verified")
        self.ok("unblock", first)

    def test_unblock_into_integrating_needs_room_in_the_integration_lane(self) -> None:
        set_lanes(self.top, integration="editor", editor=1)
        first, second = self.ticket(), self.ticket()
        set_ticket(self.top, first, status="blocked", blocked_from="integrating")
        set_status(self.top, second, "integrating")
        self.assertIn("lane editor", self.refused(first))
        set_status(self.top, second, "verified")
        self.ok("unblock", first)

    def test_unblock_into_a_status_that_takes_no_slot(self) -> None:
        set_project(self.top, max_parallel=1)
        first, second = self.ticket(), self.ticket()
        set_status(self.top, second, "in_progress")
        for status in ("todo", "integrating", "verified"):
            set_ticket(self.top, first, status="blocked", blocked_from=status)
            self.ok("unblock", first)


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
        set_initiative(self.top, "INI-001", milestone=True)  # one whose turn has not come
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

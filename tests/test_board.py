from __future__ import annotations

import json
import unittest
from datetime import date
from pathlib import Path

from helpers import (
    add_ticket, cont, frontmatter, make_project, set_gates, set_project, set_status,
)
from test_ready import set_lanes, set_ticket

from contlib import board, store

PASSING = [{"name": "ok", "cmd": "true", "timeout": 5}]


class BoardCase(unittest.TestCase):
    def setUp(self) -> None:
        self.top = make_project()

    def ok(self, *args: str, stdin: str | None = None) -> str:
        result = cont(self.top, *args, stdin=stdin)
        self.assertEqual(result.returncode, 0, f"{args}: {result.stderr}")
        return result.stdout.strip()

    def refused(self, *args: str) -> str:
        result = cont(self.top, *args)
        self.assertEqual(result.returncode, 1, f"{args}: {result.stdout}{result.stderr}")
        self.assertTrue(result.stderr.startswith("refused:"), result.stderr)
        return result.stderr

    def meta(self) -> dict:
        path = self.top / "docs/project.md"
        return frontmatter.parse(path.read_text(encoding="utf-8"), str(path))[0]

    def overview(self) -> str:
        return (self.top / "docs/board/BOARD.md").read_text(encoding="utf-8")

    def status(self) -> dict:
        return json.loads(self.ok("status", "--json"))

    def milestone(self, title: str = "M") -> tuple[str, str]:
        """Add a milestone initiative with one ticket; return both ids."""
        initiative = self.ok("new", "initiative", "--title", title, "--milestone")
        epic = self.ok("new", "epic", "--title", f"{title} epic", "--parent", initiative)
        tid = add_ticket(self.top, title=f"{title} ticket")
        set_ticket(self.top, tid, epic=epic)
        return initiative, tid


class StatusTests(BoardCase):
    def test_status_json_shape(self) -> None:
        busy, stuck = add_ticket(self.top), add_ticket(self.top)
        set_project(self.top, phase="build")
        self.ok("claim", busy, "--builder", "b1")
        self.ok("move", stuck, "blocked", "--reason", "needs art")
        report = self.status()
        self.assertEqual(
            list(report),
            ["top", "root", "pack", "phase", "milestone", "milestone_complete",
             "gates", "counts", "active", "blocked"],
        )
        self.assertEqual(report["top"], str(self.top))
        self.assertEqual(report["root"], str(self.top / "docs"))
        self.assertEqual((report["pack"], report["phase"]), ("generic", "build"))
        self.assertEqual((report["milestone"], report["milestone_complete"]), ("", False))
        self.assertEqual(report["gates"], {})
        self.assertEqual(
            report["counts"],
            {"todo": 0, "in_progress": 1, "in_review": 0, "changes_requested": 0,
             "integrating": 0, "verified": 0, "done": 0, "blocked": 1, "dropped": 0},
        )
        [active] = report["active"]
        self.assertEqual(
            (active["id"], active["status"], active["builder"]), (busy, "in_progress", "b1")
        )
        self.assertRegex(active["claimed_at"], "^[0-9]{4}-")
        self.assertEqual(report["blocked"], [{"id": stuck, "reason": "needs art"}])

    def test_status_lists_every_unmerged_status_as_active(self) -> None:
        statuses = ("in_progress", "in_review", "changes_requested", "integrating", "verified")
        for status in (*statuses, "done", "todo"):
            set_status(self.top, add_ticket(self.top), status)
        self.assertEqual([entry["status"] for entry in self.status()["active"]], list(statuses))

    def test_status_text(self) -> None:
        tid = add_ticket(self.top)
        set_project(self.top, phase="specs")
        self.ok("gate", "approve", "specs")
        set_project(self.top, phase="build")
        self.ok("claim", tid, "--builder", "b1")
        text = self.ok("status")
        for part in ("phase: build", "milestone: none", "specs", "in_progress 1", f"{tid} "):
            self.assertIn(part, text)


class OverviewTests(BoardCase):
    def test_board_rewritten_after_move(self) -> None:
        tid = add_ticket(self.top, title="Build the thing")
        set_project(self.top, phase="build")
        self.assertIn(f"    - {tid} Build the thing (todo)", self.overview())
        self.ok("claim", tid, "--builder", "b1")
        self.assertIn(f"{tid} Build the thing (in_progress)", self.overview())
        self.ok("move", tid, "blocked", "--reason", "why")
        self.assertIn(f"{tid} Build the thing (blocked)", self.overview())
        self.ok("unblock", tid)
        self.assertIn(f"{tid} Build the thing (in_progress)", self.overview())

    def test_board_rewritten_after_each_change(self) -> None:
        def stale() -> None:
            (self.top / "docs/board/BOARD.md").write_text("stale")

        initiative, tid = self.milestone()
        set_gates(self.top, "code", PASSING)
        set_project(self.top, phase="build")
        self.ok("milestone", initiative)  # claim starts only what is in the current one
        self.assertIn(initiative, self.overview())
        for args, stdin in (
            (("claim", tid, "--builder", "b1"), None),
            (("note", tid, "hello"), None),
            (("restamp", tid), None),
            (("move", tid, "in_review"), None),
            (("review", tid, "--verdict", "fail", "--reviewer", "r1", "--commit", "HEAD"), "x"),
            (("phase", "specs"), None),
            (("gate", "approve", "specs"), None),
            (("milestone", initiative), None),
            (("board",), None),
        ):
            stale()
            self.ok(*args, stdin=stdin)
            self.assertIn(tid, self.overview(), args)

    def test_board_shows_phase_milestone_counts_and_tree(self) -> None:
        initiative, tid = self.milestone("Alpha")
        self.ok("milestone", initiative)
        for line in (
            "- Phase: setup", f"- Milestone: {initiative}", "- Tickets: 1 (todo 1)",
            f"- {initiative} Alpha (todo)", "  - EPC-001 Alpha epic (todo)",
            f"    - {tid} Alpha ticket (todo)",
        ):
            self.assertIn(line + "\n", self.overview())

    def test_board_keeps_tickets_with_no_parent_in_sight(self) -> None:
        tid = add_ticket(self.top, title="Lost")
        set_ticket(self.top, tid, epic="EPC-999")
        self.ok("board")
        self.assertIn(f"## No parent\n\n- {tid} Lost (todo)", self.overview())

    def test_epic_status_derived(self) -> None:
        first, second = add_ticket(self.top), add_ticket(self.top)
        empty = self.ok("new", "initiative", "--title", "Empty")

        def derived() -> tuple[str, str, str]:
            items = store.load_items(store.find_project(self.top))
            return tuple(
                board.derived_status(items[i], items) for i in ("EPC-001", "INI-001", empty)
            )

        self.assertEqual(derived(), ("todo", "todo", "todo"))
        set_status(self.top, first, "done")
        self.assertEqual(derived(), ("in_progress", "in_progress", "todo"))
        set_status(self.top, second, "done")
        self.assertEqual(derived(), ("done", "done", "todo"))
        set_status(self.top, second, "blocked")
        self.assertEqual(derived(), ("in_progress", "in_progress", "todo"))


class GateTests(BoardCase):
    def test_gate_approve_records_the_date(self) -> None:
        initiative, _ = self.milestone()
        today = date.today().isoformat()
        set_status(self.top, "TSK-0001", "done")
        self.ok("milestone", initiative)
        for phase, name in (
            ("specs", "specs"), ("breakdown", "board"),
            ("build", f"milestone-{initiative}"), ("release", "release"),
        ):
            set_project(self.top, phase=phase)
            self.ok("gate", "approve", name)
        self.assertEqual(self.meta()["gate_specs"], today)
        self.assertEqual(self.meta()["gate_milestone_INI_001"], today)
        self.assertEqual(
            self.status()["gates"],
            {name: today for name in ("specs", "board", "release", f"milestone-{initiative}")},
        )

    def test_gate_approve_refuses_other_names(self) -> None:
        add_ticket(self.top)  # INI-001 is not a milestone
        before = self.meta()
        for name in ("spec", "milestone-INI-001", "milestone-INI-999", "milestone-EPC-001",
                     "milestone_INI_001"):
            self.refused("gate", "approve", name)
        self.assertEqual(self.meta(), before)


    def test_each_gate_has_its_phase(self) -> None:
        phases = ("setup", "specs", "breakdown", "build", "release", "done")
        for name, right in (("specs", "specs"), ("board", "breakdown"), ("release", "release")):
            for phase in phases:
                set_project(self.top, phase=phase)
                if phase != right:
                    self.assertIn(right, self.refused("gate", "approve", name))
            self.assertNotIn(f"gate_{name}", self.meta())
            set_project(self.top, phase=right)
            self.ok("gate", "approve", name)
            self.assertIn(f"gate_{name}", self.meta())

    def test_milestone_gate_needs_the_current_finished_milestone_in_build(self) -> None:
        first, tid = self.milestone("Alpha")
        second, other = self.milestone("Beta")
        gate = f"milestone-{first}"
        set_status(self.top, tid, "done")
        set_status(self.top, other, "done")
        set_project(self.top, phase="build")
        self.assertIn("current milestone", self.refused("gate", "approve", gate))  # none set
        self.ok("milestone", first)
        self.assertIn(
            "current milestone", self.refused("gate", "approve", f"milestone-{second}")
        )
        set_status(self.top, tid, "verified")
        self.assertIn(tid, self.refused("gate", "approve", gate))
        set_status(self.top, tid, "done")
        for phase in ("setup", "specs", "breakdown", "release", "done"):
            set_project(self.top, phase=phase)
            self.assertIn("build", self.refused("gate", "approve", gate))
        self.assertNotIn("gate_milestone_INI_001", self.meta())
        set_project(self.top, phase="build")
        self.ok("gate", "approve", gate)
        self.assertIn("gate_milestone_INI_001", self.meta())


class PhaseTests(BoardCase):
    def test_phase_prints_the_current_one(self) -> None:
        self.assertEqual(self.ok("phase"), "setup")

    def test_phase_guards(self) -> None:
        initiative, tid = self.milestone()
        self.ok("phase", "specs")
        self.assertIn("specs", self.refused("phase", "breakdown"))
        self.ok("gate", "approve", "specs")
        self.ok("phase", "breakdown")
        self.assertIn("board", self.refused("phase", "build"))
        self.ok("gate", "approve", "board")
        self.assertIn("code", self.refused("phase", "build"))  # the lane has no gates
        set_gates(self.top, "code", PASSING)
        set_ticket(self.top, tid, deps=["TSK-9999"])
        self.assertIn("TSK-9999", self.refused("phase", "build"))
        set_ticket(self.top, tid, deps=[])
        self.ok("phase", "build")
        set_status(self.top, tid, "done")
        self.assertIn(initiative, self.refused("phase", "release"))
        self.ok("milestone", initiative)
        self.ok("gate", "approve", f"milestone-{initiative}")
        self.ok("phase", "release")
        self.assertIn("release", self.refused("phase", "done"))
        self.ok("gate", "approve", "release")
        self.ok("phase", "done")
        self.assertEqual(self.meta()["phase"], "done")

    def test_build_needs_gates_only_for_lanes_in_use(self) -> None:
        set_lanes(self.top, art=0)
        add_ticket(self.top, lane="art")
        set_project(self.top, phase="breakdown", gate_board="2026-01-01")
        set_gates(self.top, "code", PASSING)
        message = self.refused("phase", "build")
        self.assertIn("art", message)
        self.assertNotIn("code", message)
        set_gates(self.top, "art", PASSING)
        set_gates(self.top, "code", [])
        self.ok("phase", "build")

    def test_phases_move_one_step_forward_or_back(self) -> None:
        for name in ("breakdown", "build", "setup", "done"):
            self.refused("phase", name)
        set_project(self.top, phase="build", gate_specs="2026-01-01")
        self.ok("phase", "specs")
        self.ok("gate", "approve", "specs")
        self.ok("phase", "breakdown")
        set_project(self.top, phase="build")
        self.ok("phase", "breakdown")
        self.ok("phase", "specs")  # any earlier phase but setup can be gone back to
        self.refused("phase", "setup")
        set_project(self.top, phase="release")
        self.refused("phase", "setup")
        self.assertEqual(cont(self.top, "phase", "nonsense").returncode, 2)


    def test_going_back_to_specs_needs_fresh_approval(self) -> None:
        set_project(self.top, phase="build", gate_specs="2026-01-01", gate_board="2026-01-01")
        self.ok("phase", "specs")
        self.assertNotIn("gate_specs", self.meta())
        self.assertNotIn("gate_board", self.meta())
        self.assertIn("specs", self.refused("phase", "breakdown"))

    def test_going_back_to_breakdown_needs_a_fresh_board_approval(self) -> None:
        set_project(self.top, phase="build", gate_specs="2026-01-01", gate_board="2026-01-01")
        self.ok("phase", "breakdown")
        self.assertEqual(self.meta()["gate_specs"], "2026-01-01")
        self.assertNotIn("gate_board", self.meta())
        self.assertIn("board", self.refused("phase", "build"))

    def test_release_needs_every_ticket_done(self) -> None:
        tid = add_ticket(self.top)  # its initiative is no milestone
        set_project(self.top, phase="build")
        for status in ("todo", "verified", "blocked"):
            set_status(self.top, tid, status)
            self.assertIn(tid, self.refused("phase", "release"))
        set_status(self.top, tid, "done")
        self.ok("phase", "release")


class SetTests(BoardCase):
    def test_both_limits_can_be_set(self) -> None:
        before = self.meta()
        for key, value in (("max_parallel", 1), ("run_limit", 5), ("run_limit", 0)):
            self.ok("set", key, str(value))
            self.assertEqual(self.meta(), {**before, "max_parallel": 1, key: value})

    def test_the_limit_takes_hold(self) -> None:
        first, second = add_ticket(self.top), add_ticket(self.top)
        set_project(self.top, phase="build")
        self.ok("set", "max_parallel", "1")
        self.ok("claim", first, "--builder", "b1")
        self.assertIn("max_parallel is 1", self.refused("claim", second, "--builder", "b2"))

    def test_other_keys_and_values_are_refused(self) -> None:
        before = self.meta()
        for key in ("phase", "gate_specs", "milestone", "groups", "pack", "nonsense", ""):
            self.assertIn("max_parallel, run_limit", self.refused("set", key, "1"))
        for key, value in (
            ("max_parallel", "0"), ("max_parallel", "-1"), ("max_parallel", "two"),
            ("max_parallel", "1.5"), ("max_parallel", ""), ("run_limit", "-1"),
            ("run_limit", "none"),
        ):
            self.assertIn(key, self.refused("set", key, value))
        self.assertEqual(self.meta(), before)


class MilestoneTests(BoardCase):
    def test_milestone_switch_needs_gate(self) -> None:
        first, tid = self.milestone("Alpha")
        second, _ = self.milestone("Beta")
        self.ok("milestone", first)
        self.assertEqual(self.meta()["milestone"], first)
        self.ok("milestone", first)  # already current
        self.assertIn(tid, self.refused("milestone", second))
        set_status(self.top, tid, "done")
        self.assertTrue(self.status()["milestone_complete"])
        self.assertIn("gate", self.refused("milestone", second))
        set_project(self.top, phase="build")
        self.ok("gate", "approve", f"milestone-{first}")
        self.ok("milestone", second)
        self.assertEqual(self.meta()["milestone"], second)
        self.assertFalse(self.status()["milestone_complete"])

    def test_milestone_must_be_a_milestone_initiative(self) -> None:
        add_ticket(self.top)
        for name in ("INI-001", "INI-999", "EPC-001"):
            self.refused("milestone", name)
        self.assertEqual(self.meta()["milestone"], "")


if __name__ == "__main__":
    unittest.main()

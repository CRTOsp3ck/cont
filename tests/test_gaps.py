"""The gaps found by walking the whole workflow (Task 8c), through the real command line."""
from __future__ import annotations

import json
import locale
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import (
    add_ticket, cont, frontmatter, make_project, make_repo, set_gates, set_project, set_status,
)
from test_ready import set_ticket
from test_rules import FAILING, PASSING, RulesCase, git, ticket

PLUGIN = Path(__file__).resolve().parent.parent
ALL_GATES = ("gate_specs", "gate_board", "gate_release", "gate_milestone_INI_001")


class GapCase(RulesCase):
    def meta(self) -> dict:
        path = self.top / "docs/project.md"
        return frontmatter.parse(path.read_text(encoding="utf-8"), str(path))[0]

    def spec_moves_on(self) -> None:
        spec = self.top / "docs/specs/PRODUCT.md"
        spec.write_text(spec.read_text() + "One more rule.\n")


class BackwardPhaseTests(GapCase):
    MOVES = {  # (from, to) to the approvals that are removed
        ("breakdown", "specs"): ("gate_specs", "gate_board", "gate_release"),
        ("build", "specs"): ("gate_specs", "gate_board", "gate_release"),
        ("build", "breakdown"): ("gate_board", "gate_release"),
        ("release", "specs"): ("gate_specs", "gate_board", "gate_release"),
        ("release", "breakdown"): ("gate_board", "gate_release"),
        ("release", "build"): ("gate_release",),
        ("done", "specs"): ("gate_specs", "gate_board", "gate_release"),
        ("done", "breakdown"): ("gate_board", "gate_release"),
        ("done", "build"): ("gate_release",),
        ("done", "release"): (),
    }

    def approve_all(self, phase: str) -> None:
        set_project(self.top, phase=phase, **{key: "2026-01-01" for key in ALL_GATES})

    def test_each_backward_move_removes_the_approvals_from_the_target_on(self) -> None:
        for (now, to), removed in self.MOVES.items():
            with self.subTest(now=now, to=to):
                self.approve_all(now)
                self.ok("phase", to)
                meta = self.meta()
                self.assertEqual(meta["phase"], to)
                self.assertEqual({key for key in ALL_GATES if key not in meta}, set(removed))

    def test_other_moves_are_refused(self) -> None:
        phases = ("setup", "specs", "breakdown", "build", "release", "done")
        for at, now in enumerate(phases):
            for to in phases:
                if (now, to) in self.MOVES or phases.index(to) == at + 1:
                    continue
                with self.subTest(now=now, to=to):
                    self.approve_all(now)
                    before = self.meta()
                    self.refused("phase", to)
                    self.assertEqual(self.meta(), before)

    def test_a_late_bug_after_release_needs_the_release_approval_again(self) -> None:
        set_status(self.top, self.tid, "done")
        set_project(self.top, phase="release", gate_board="2026-01-01", gate_release="2026-01-01")
        self.ok("phase", "build")
        bug = add_ticket(self.top, kind="bug", title="Late")
        self.verify(bug)
        self.ok("merge", bug)
        self.ok("phase", "release")
        self.assertIn("release", self.refused("phase", "done"))
        self.ok("gate", "approve", "release")
        self.ok("phase", "done")


class FinishedSpecRefTests(GapCase):
    def test_finished_tickets_are_not_held_to_a_spec_that_moved_on(self) -> None:
        open_one = add_ticket(self.top)
        set_status(self.top, self.tid, "done")
        set_project(self.top, phase="breakdown", gate_board="2026-01-01")
        self.spec_moves_on()
        output = cont(self.top, "validate").stdout
        self.assertNotIn(self.tid, output)
        self.assertIn(f"stale-spec-ref {open_one}", output)
        self.assertIn(open_one, self.refused("phase", "build"))
        set_status(self.top, open_one, "done")
        spec = self.top / "docs/specs/PRODUCT.md"
        self.assertEqual(self.ok("validate"), "")  # stale
        spec.write_text("# Product\n")
        self.assertEqual(self.ok("validate"), "")  # section gone
        spec.unlink()
        self.assertEqual(self.ok("validate"), "")  # file gone
        self.ok("phase", "build")


class StartedSpecTests(GapCase):
    def test_restamp_works_on_a_started_ticket(self) -> None:
        self.ok("claim", self.tid, "--builder", "b1")
        old = ticket(self.top, self.tid)[0]["spec_refs"]
        self.spec_moves_on()
        self.ok("restamp", self.tid)
        self.assertNotEqual(ticket(self.top, self.tid)[0]["spec_refs"], old)

    def test_restamp_is_refused_on_a_finished_ticket(self) -> None:
        self.spec_moves_on()
        for status in ("done", "dropped"):
            set_status(self.top, self.tid, status)
            before = ticket(self.top, self.tid)
            self.assertIn(status, self.refused("restamp", self.tid))
            self.assertEqual(ticket(self.top, self.tid), before)

    def test_edit_spec_on_a_started_ticket(self) -> None:
        set_status(self.top, self.tid, "in_review")
        self.spec_moves_on()
        old = ticket(self.top, self.tid)[0]["spec_refs"]
        self.ok("edit", self.tid, "--spec", "PRODUCT.md#feature-one")
        meta, body = ticket(self.top, self.tid)
        self.assertNotEqual(meta["spec_refs"], old)
        self.assertEqual(meta["status"], "in_review")
        self.assertIn("edited: spec", body)

    def test_nothing_else_on_a_started_ticket(self) -> None:
        set_status(self.top, self.tid, "in_review")
        before = ticket(self.top, self.tid)
        spec = ("--spec", "PRODUCT.md#feature-one")
        for options in (
            ("--title", "X"), ("--lane", "code"), ("--deps", ""), ("--parent", "EPC-001"),
        ):
            for extra in ((), spec, ("--touches", "src")):
                self.assertIn("in_review", self.refused("edit", self.tid, *options, *extra))
        for extra in ((), spec, ("--touches", "src")):
            self.assertIn("in_review", self.refused("edit", self.tid, *extra, stdin="New text\n"))
        self.assertEqual(ticket(self.top, self.tid), before)

    def test_no_edit_on_a_done_ticket(self) -> None:
        set_status(self.top, self.tid, "done")
        for options in (("--spec", "PRODUCT.md#feature-one"), ("--touches", "src")):
            self.assertIn("done", self.refused("edit", self.tid, *options))


class WideningTouchesTests(GapCase):
    def setUp(self) -> None:
        super().setUp()
        set_ticket(self.top, self.tid, touches=["src/a", "docs/x.md"])
        self.ok("claim", self.tid, "--builder", "b1")

    def touches(self) -> list:
        return ticket(self.top, self.tid)[0]["touches"]

    def test_the_list_may_grow(self) -> None:
        self.ok("edit", self.tid, "--touches", "src,docs/x.md", "--spec", "PRODUCT.md#feature-one")
        self.assertEqual(self.touches(), ["src", "docs/x.md"])
        self.assertIn("edited: touches", ticket(self.top, self.tid)[1])

    def test_it_may_not_shrink(self) -> None:
        for paths, lost in (
            ("src/a", "docs/x.md"), ("src/a/deeper,docs/x.md", "src/a"), ("", "src/a"),
        ):
            self.assertIn(lost, self.refused("edit", self.tid, "--touches", paths))
        self.assertEqual(self.touches(), ["src/a", "docs/x.md"])

    def test_it_may_not_reach_into_a_ticket_that_holds_its_paths(self) -> None:
        other = add_ticket(self.top, touches="lib")
        for status in ("in_progress", "in_review", "changes_requested", "integrating", "verified"):
            set_status(self.top, other, status)
            self.assertIn(other, self.refused("edit", self.tid, "--touches", "src/a,docs/x.md,lib"))
        set_ticket(self.top, other, status="blocked", blocked_from="in_progress")
        self.assertIn(other, self.refused("edit", self.tid, "--touches", "src/a,docs/x.md,lib/y"))
        self.assertEqual(self.touches(), ["src/a", "docs/x.md"])

    def test_it_may_reach_into_a_ticket_still_to_do_which_then_waits(self) -> None:
        other = add_ticket(self.top, touches="lib")
        self.ok("edit", self.tid, "--touches", "src/a,docs/x.md,lib")
        self.assertIn(self.tid, self.refused("claim", other, "--builder", "b2"))


class MilestoneStartTests(GapCase):
    def under(self, title: str, *flags: str) -> tuple[str, str]:
        initiative = self.ok("new", "initiative", "--title", title, *flags)
        epic = self.ok("new", "epic", "--title", title, "--parent", initiative)
        tid = self.ok(
            "new", "bug", "--title", title, "--parent", epic, "--lane", "code", stdin="x",
        )
        return initiative, tid

    def test_only_a_future_milestone_waits(self) -> None:
        a, in_a = self.under("A", "--milestone")
        b, in_b = self.under("B", "--milestone")
        c, in_c = self.under("C", "--milestone")
        _, in_d = self.under("D")
        set_project(self.top, milestone=b, **{"gate_" + a.replace("INI-", "milestone_INI_"): "x"})
        found = [entry["id"] for entry in json.loads(self.ok("next", "--json"))]
        self.assertNotIn(in_c, found)
        self.assertTrue({in_a, in_b, in_d} <= set(found), found)
        for tid in (in_a, in_b, in_d):
            self.ok("claim", tid, "--builder", "b1")
        message = self.refused("claim", in_c, "--builder", "b1")
        self.assertIn(c, message)
        self.assertIn("neither the current milestone", message)

        def complete() -> bool:
            return json.loads(self.ok("status", "--json"))["milestone_complete"]

        self.assertFalse(complete())
        set_status(self.top, in_b, "done")
        self.assertTrue(complete())  # the open tickets of A and D are not B's


class CheckOutputTests(GapCase):
    def test_recorded_check_says_where_the_record_and_failed_logs_are(self) -> None:
        set_gates(self.top, "code", [*PASSING, *FAILING])
        tree = self.submit()
        result = cont(self.top, "check", self.tid, "--cwd", str(tree))
        self.assertEqual(result.returncode, 1, result.stderr)
        passed, failed, record = result.stdout.splitlines()
        reviews = self.top / "docs/reviews" / self.tid
        self.assertNotIn("log=", passed)
        self.assertEqual(failed.split(" log=", 1)[1], str(reviews / "logs/round-1-lane-no.log"))
        self.assertEqual(record, f"record={reviews / 'round-1.lane.checks.json'}")
        self.assertTrue(Path(record.split("=", 1)[1]).is_file())


class DroppedTests(GapCase):
    def drop(self, tid: str) -> None:
        self.ok("drop", tid, "--reason", "not wanted")

    def test_its_worktree_can_be_removed_but_not_made(self) -> None:
        tree = Path(self.ok("worktree", self.tid))
        self.drop(self.tid)
        self.assertIn("is dropped", self.refused("worktree", self.tid))
        self.ok("worktree", self.tid, "--remove")
        self.assertFalse(tree.exists())
        self.assertIn("is dropped", self.refused("worktree", self.tid))

    def test_nothing_new_can_depend_on_it(self) -> None:
        other = add_ticket(self.top)
        self.drop(self.tid)
        said = f"{self.tid} is dropped"
        self.assertIn(said, self.refused(
            "new", "bug", "--title", "B", "--parent", "EPC-001", "--lane", "code",
            "--deps", self.tid,
        ))
        self.assertIn(said, self.refused("edit", other, "--deps", self.tid))

    def test_a_body_that_is_only_a_log_is_no_body(self) -> None:
        before = ticket(self.top, self.tid)
        log = "\n## Log\n- 2026-01-01T00:00:00Z old line\n"
        result = cont(self.top, "edit", self.tid, stdin=log)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(ticket(self.top, self.tid), before)
        set_status(self.top, self.tid, "in_review")
        self.ok("edit", self.tid, "--touches", "src", stdin=log)
        self.assertNotIn("old line", ticket(self.top, self.tid)[1])

    def test_worktree_is_not_stopped_by_an_unrelated_damaged_ticket(self) -> None:
        other = add_ticket(self.top)
        next((self.top / "docs/board/tickets").glob(f"{other}*.md")).write_text("damaged")
        tree = Path(self.ok("worktree", self.tid))
        self.ok("worktree", self.tid, "--remove")
        self.assertFalse(tree.exists())


class AbandonTests(GapCase):
    def abandon(self, tid: str | None = None) -> None:
        self.ok("drop", tid or self.tid, "--reason", "not wanted", "--abandon")

    def assert_abandoned(self, was: str) -> None:
        meta, body = ticket(self.top, self.tid)
        self.assertEqual((meta["status"], meta["blocked_from"]), ("dropped", ""))
        self.assertIn(f"abandoned: not wanted (was {was})", body)
        self.assertTrue(git(self.top, "branch", "--list", f"cont/{self.tid}"))

    def test_from_in_progress(self) -> None:
        self.ok("claim", self.tid, "--builder", "b1")
        self.ok("worktree", self.tid)
        self.abandon()
        self.assert_abandoned("in_progress")

    def test_from_in_review(self) -> None:
        self.submit()
        self.abandon()
        self.assert_abandoned("in_review")

    def test_from_verified(self) -> None:
        tree = self.verify()
        self.abandon()
        self.assert_abandoned("verified")
        self.assertTrue(tree.is_dir())  # left alone until asked
        self.refused("merge", self.tid)

    def test_from_blocked_from_in_progress(self) -> None:
        self.ok("claim", self.tid, "--builder", "b1")
        self.ok("worktree", self.tid)
        self.ok("move", self.tid, "blocked", "--reason", "stuck")
        self.abandon()
        self.assert_abandoned("blocked from in_progress")

    def test_from_the_other_started_statuses(self) -> None:
        for status in ("changes_requested", "integrating"):
            with self.subTest(status):
                set_status(self.top, self.tid, status)
                self.abandon()
                self.assertEqual(self.status(), "dropped")

    def test_refused_on_done_and_dropped(self) -> None:
        for status in ("done", "dropped"):
            set_status(self.top, self.tid, status)
            before = ticket(self.top, self.tid)
            self.assertIn(status, self.refused("drop", self.tid, "--reason", "r", "--abandon"))
            self.assertEqual(ticket(self.top, self.tid), before)

    def test_without_the_flag_a_started_ticket_is_refused_and_told_of_it(self) -> None:
        self.ok("claim", self.tid, "--builder", "b1")
        self.assertIn("--abandon", self.refused("drop", self.tid, "--reason", "r"))
        self.assertEqual(self.status(), "in_progress")

    def test_on_a_todo_ticket_it_is_a_plain_drop(self) -> None:
        self.abandon()
        body = ticket(self.top, self.tid)[1]
        self.assertIn("dropped from todo: not wanted", body)
        self.assertNotIn("abandoned", body)

    def test_open_dependants_and_an_empty_reason_still_refuse_it(self) -> None:
        other = add_ticket(self.top, deps=self.tid)
        self.ok("claim", self.tid, "--builder", "b1")
        self.assertIn(other, self.refused("drop", self.tid, "--reason", "r", "--abandon"))
        result = cont(self.top, "drop", self.tid, "--reason", " ", "--abandon")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(self.status(), "in_progress")

    def test_it_frees_paths_slot_milestone_and_worktree(self) -> None:
        initiative = self.ok("new", "initiative", "--title", "M", "--milestone")
        epic = self.ok("new", "epic", "--title", "E", "--parent", initiative)
        self.ok("edit", self.tid, "--parent", epic, "--touches", "src")
        other = add_ticket(self.top, touches="src/a")
        self.ok("milestone", initiative)
        set_project(self.top, max_parallel=1)
        self.ok("claim", self.tid, "--builder", "b1")
        tree = Path(self.ok("worktree", self.tid))
        self.refused("claim", other, "--builder", "b2")
        self.abandon()
        self.assertIn(f"{self.tid} T (dropped)", (self.top / "docs/board/BOARD.md").read_text())
        self.ok("claim", other, "--builder", "b2")
        self.assertTrue(json.loads(self.ok("status", "--json"))["milestone_complete"])
        self.ok("gate", "approve", f"milestone-{initiative}")
        self.ok("worktree", self.tid, "--remove")
        self.assertFalse(tree.exists())
        self.assertTrue(git(self.top, "branch", "--list", f"cont/{self.tid}"))


class ReviewedSpecTests(GapCase):
    """A pass review counts only for the spec references it judged."""

    def setUp(self) -> None:
        super().setUp()
        spec = self.top / "docs/specs/PRODUCT.md"
        spec.write_text(spec.read_text() + "\n## Feature two\n\nIt also works.\n")

    def reviewed(self) -> Path:
        """Take the ticket to in_review with a passing check and review."""
        tree = self.submit()
        self.check(tree)
        self.review()
        return tree

    def swap_spec(self) -> None:
        self.ok("edit", self.tid, "--spec", "PRODUCT.md#feature-two")

    def change_text_and_restamp(self) -> None:
        spec = self.top / "docs/specs/PRODUCT.md"
        spec.write_text(spec.read_text().replace("It works.", "It works well."))
        self.ok("restamp", self.tid)

    def review_file(self) -> Path:
        return self.top / "docs/reviews" / self.tid / "round-1.md"

    def assert_stale(self, *command: str) -> None:
        self.assertIn("spec references", self.refused(*command))

    def test_the_review_records_the_references(self) -> None:
        self.reviewed()
        meta = frontmatter.parse(self.review_file().read_text(), "review")[0]
        self.assertEqual(meta["spec"], ticket(self.top, self.tid)[0]["spec_refs"])

    def test_swapping_the_spec_makes_the_pass_stale(self) -> None:
        self.reviewed()
        self.swap_spec()
        self.assert_stale("move", self.tid, "integrating")
        self.ok("move", self.tid, "changes_requested")

    def test_restamping_changed_text_makes_the_pass_stale(self) -> None:
        self.reviewed()
        self.change_text_and_restamp()
        self.assert_stale("move", self.tid, "integrating")
        self.ok("move", self.tid, "changes_requested")

    def test_a_stale_pass_is_not_verified(self) -> None:
        tree = self.integrate()
        self.check(tree, "integration")
        self.swap_spec()
        self.assert_stale("move", self.tid, "verified")
        self.ok("move", self.tid, "changes_requested", "--reason", "new spec")

    def test_a_stale_pass_is_not_merged(self) -> None:
        self.verify()
        self.change_text_and_restamp()
        self.assert_stale("merge", self.tid)
        self.assertEqual(self.status(), "verified")
        self.ok("move", self.tid, "changes_requested", "--reason", "new spec")

    def test_an_unchanged_list_still_passes(self) -> None:
        self.reviewed()
        self.ok("restamp", self.tid)
        self.refused("move", self.tid, "changes_requested")
        self.ok("move", self.tid, "integrating")

    def test_a_review_without_the_list_still_passes(self) -> None:
        tree = self.reviewed()
        lines = self.review_file().read_text().splitlines(keepends=True)
        self.review_file().write_text("".join(x for x in lines if not x.startswith("spec:")))
        self.change_text_and_restamp()
        self.ok("move", self.tid, "integrating")
        self.check(tree, "integration")
        self.ok("move", self.tid, "verified")
        self.ok("merge", self.tid)

    def test_restamp_logs_what_it_stamped(self) -> None:
        self.ok("restamp", self.tid)
        self.assertNotIn("restamped", ticket(self.top, self.tid)[1])
        self.change_text_and_restamp()
        self.assertIn("restamped: PRODUCT.md#feature-one\n", ticket(self.top, self.tid)[1])


def has_locale(name: str) -> bool:
    before = locale.setlocale(locale.LC_CTYPE)
    try:
        locale.setlocale(locale.LC_CTYPE, name)
    except locale.Error:
        return False
    locale.setlocale(locale.LC_CTYPE, before)
    return True


class GuardHookTests(unittest.TestCase):
    def run_hook(
        self, plugin: Path, target: Path, env: dict | None = None
    ) -> subprocess.CompletedProcess:
        config = json.loads((PLUGIN / "hooks/hooks.json").read_text(encoding="utf-8"))
        command = config["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
        payload = json.dumps({"tool_input": {"file_path": str(target)}}, ensure_ascii=False)
        return subprocess.run(
            ["sh", "-c", command], input=payload.encode("utf-8"), capture_output=True,
            env={**os.environ, **(env or {}), "CLAUDE_PLUGIN_ROOT": str(plugin)},
        )

    def folder(self) -> Path:
        path = Path(tempfile.mkdtemp(prefix="cont test "))
        self.addCleanup(shutil.rmtree, path, ignore_errors=True)
        return path

    def test_a_missing_guard_script_allows_the_edit(self) -> None:
        result = self.run_hook(self.folder(), make_project() / "docs/board/x.md")
        self.assertEqual((result.returncode, result.stderr), (0, b""))

    @unittest.skipIf(os.geteuid() == 0, "root can read anything")
    def test_an_unreadable_guard_script_allows_the_edit(self) -> None:
        base = self.folder()
        shutil.copytree(PLUGIN / "hooks", base / "hooks")
        (base / "hooks/guard_board.py").chmod(0)
        result = self.run_hook(base, make_project() / "docs/board/x.md")
        self.assertEqual((result.returncode, result.stderr), (0, b""))

    def test_the_real_plugin_still_denies(self) -> None:
        result = self.run_hook(PLUGIN, make_project() / "docs/board/x.md")
        self.assertEqual(result.returncode, 2, result.stderr)

    @unittest.skipUnless(has_locale("en_US.ISO8859-1"), "no Latin-1 locale here")
    def test_a_non_ascii_path_is_denied_under_a_latin_1_locale(self) -> None:
        top = make_repo()
        result = cont(top, "init", "--pack", "generic", "--root", "plän")
        self.assertEqual(result.returncode, 0, result.stderr)
        env = {"LANG": "en_US.ISO8859-1", "LC_ALL": "en_US.ISO8859-1", "PYTHONUTF8": "0"}
        result = self.run_hook(PLUGIN, top / "plän/board/x.md", env)
        self.assertEqual(result.returncode, 2, result.stderr)


if __name__ == "__main__":
    unittest.main()

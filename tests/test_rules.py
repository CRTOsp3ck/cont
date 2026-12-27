from __future__ import annotations

import json
import shutil
import subprocess
import threading
import unittest
from pathlib import Path

from helpers import (
    GIT_ENV, add_ticket, cont, frontmatter, make_project, set_gates, set_project, set_status,
)
from test_ready import set_lanes, set_ticket

STAMP = r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z"
PASSING = [{"name": "ok", "cmd": "true", "timeout": 5}]
FAILING = [{"name": "no", "cmd": "false", "timeout": 5}]


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", *args], cwd=cwd, env=GIT_ENV, check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def ticket(top: Path, tid: str) -> tuple[dict, str]:
    path = next((top / "docs/board/tickets").glob(f"{tid}*.md"))
    return frontmatter.parse(path.read_text(encoding="utf-8"), str(path))


class RulesCase(unittest.TestCase):
    def setUp(self) -> None:
        self.top = make_project()
        set_project(self.top, phase="build")
        set_gates(self.top, "code", PASSING)
        self.tid = add_ticket(self.top)

    def ok(self, *args: str, stdin: str | None = None) -> str:
        result = cont(self.top, *args, stdin=stdin)
        self.assertEqual(result.returncode, 0, f"{args}: {result.stderr}")
        return result.stdout.strip()

    def refused(self, *args: str, stdin: str | None = None) -> str:
        result = cont(self.top, *args, stdin=stdin)
        self.assertEqual(result.returncode, 1, f"{args}: {result.stdout}{result.stderr}")
        self.assertTrue(result.stderr.startswith("refused:"), result.stderr)
        return result.stderr

    def status(self, tid: str | None = None) -> str:
        return ticket(self.top, tid or self.tid)[0]["status"]

    def commit(self, cwd: Path, name: str = "work.txt") -> str:
        """Commit a new file and return the new commit."""
        (cwd / name).write_text(name)
        git(cwd, "add", name)
        git(cwd, "commit", "-m", name)
        return git(cwd, "rev-parse", "HEAD")

    def submit(self, tid: str | None = None) -> Path:
        """Claim, build one commit in the ticket's worktree and move to in_review."""
        tid = tid or self.tid
        self.ok("claim", tid, "--builder", "b1")
        tree = Path(self.ok("worktree", tid))
        self.commit(tree, f"{tid}.txt")
        self.ok("move", tid, "in_review")
        return tree

    def check(self, tree: Path, stage: str = "lane", tid: str | None = None) -> None:
        cont(self.top, "check", tid or self.tid, "--stage", stage, "--cwd", str(tree))

    def review(
        self, verdict: str = "pass", reviewer: str = "r1", tid: str | None = None
    ) -> None:
        """Review the tip of the ticket's branch, or HEAD if it has none."""
        tid = tid or self.tid
        branch = f"cont/{tid}"
        commit = branch if git(self.top, "branch", "--list", branch) else "HEAD"
        self.ok(
            "review", tid, "--verdict", verdict, "--reviewer", reviewer,
            "--commit", git(self.top, "rev-parse", commit), stdin="notes",
        )

    def integrate(self, tid: str | None = None) -> Path:
        """Take the ticket through a passing review to integrating."""
        tree = self.submit(tid)
        self.check(tree, tid=tid)
        self.review(tid=tid)
        self.ok("move", tid or self.tid, "integrating")
        return tree

    def verify(self, tid: str | None = None) -> Path:
        tree = self.integrate(tid)
        self.check(tree, "integration", tid=tid)
        self.ok("move", tid or self.tid, "verified")
        return tree


class ClaimTests(RulesCase):
    def test_claim_needs_deps_done(self) -> None:
        other = add_ticket(self.top, deps=self.tid)
        self.assertIn(self.tid, self.refused("claim", other, "--builder", "b1"))
        self.assertEqual(self.status(other), "todo")
        set_status(self.top, self.tid, "done")
        self.ok("claim", other, "--builder", "b1")

    def test_claim_sets_builder_and_time(self) -> None:
        self.ok("claim", self.tid, "--builder", "b1")
        meta = ticket(self.top, self.tid)[0]
        self.assertEqual((meta["status"], meta["builder"]), ("in_progress", "b1"))
        self.assertRegex(meta["claimed_at"], f"^{STAMP}$")

    def test_claim_hands_over_to_a_new_builder(self) -> None:
        for status in ("in_progress", "changes_requested"):
            set_status(self.top, self.tid, status)
            self.ok("claim", self.tid, "--builder", "b2")
            self.assertEqual(self.status(), "in_progress")
            self.assertEqual(ticket(self.top, self.tid)[0]["builder"], "b2")

    def test_claim_refused_in_other_statuses(self) -> None:
        for status in ("in_review", "integrating", "verified", "done", "blocked"):
            set_status(self.top, self.tid, status)
            self.refused("claim", self.tid, "--builder", "b2")

    def test_claim_of_unknown_or_non_ticket_refused(self) -> None:
        self.refused("claim", "TSK-9999", "--builder", "b1")
        self.refused("claim", "EPC-001", "--builder", "b1")


class MoveTests(RulesCase):
    def test_submit_increments_round(self) -> None:
        self.ok("claim", self.tid, "--builder", "b1")
        self.ok("worktree", self.tid)
        self.ok("move", self.tid, "in_review")
        self.assertEqual(ticket(self.top, self.tid)[0]["review_round"], 1)
        self.review("fail")
        self.ok("move", self.tid, "changes_requested")
        self.ok("move", self.tid, "in_progress")
        self.ok("move", self.tid, "in_review")
        self.assertEqual(ticket(self.top, self.tid)[0]["review_round"], 2)

    def test_submit_needs_gates_for_the_ticket(self) -> None:
        set_gates(self.top, "code", [])
        set_gates(self.top, "integration", PASSING)  # they do not stand in for the lane's own
        self.ok("claim", self.tid, "--builder", "b1")
        message = self.refused("move", self.tid, "in_review")
        self.assertIn("pack.json", message)
        self.assertEqual(self.status(), "in_progress")
        set_gates(self.top, "code", PASSING)
        self.ok("move", self.tid, "in_review")

    def test_fourth_round_refused(self):
        top = make_project(); tid = add_ticket(top)
        set_project(top, phase="build")
        set_gates(top, "code", [{"name": "ok", "cmd": "true", "timeout": 5}])
        cont(top, "claim", tid, "--builder", "b1")
        for n in (1, 2, 3):
            assert cont(top, "move", tid, "in_review").returncode == 0
            cont(top, "review", tid, "--verdict", "fail", "--reviewer", "r1",
                 "--commit", "HEAD", stdin="finding")
            cont(top, "move", tid, "changes_requested"); cont(top, "move", tid, "in_progress")
        r = cont(top, "move", tid, "in_review")
        assert r.returncode == 1 and "3 failed review rounds used" in r.stderr

    def test_forward_needs_pass_review_and_ok_checks(self) -> None:
        tree = self.submit()
        self.refused("move", self.tid, "integrating")
        self.review()
        self.refused("move", self.tid, "integrating")
        self.check(tree)
        self.ok("move", self.tid, "integrating")
        self.assertEqual(self.status(), "integrating")

    def test_checks_without_review_do_not_move_forward(self) -> None:
        self.check(self.submit())
        self.assertIn("review", self.refused("move", self.tid, "integrating"))

    def test_review_never_leads_straight_to_verified(self) -> None:
        tree = self.submit()
        self.check(tree)
        self.review()
        self.assertIn(
            "allowed: changes_requested, integrating, blocked",
            self.refused("move", self.tid, "verified"),
        )

    def test_review_of_an_older_commit_does_not_count(self) -> None:
        tree = self.submit()
        self.review()
        self.commit(tree, "later.txt")
        self.check(tree)
        self.assertIn("after the review", self.refused("move", self.tid, "integrating"))

    def test_stale_pass_review_goes_back_for_another_round(self) -> None:
        tree = self.submit()
        self.check(tree)
        self.review()
        self.refused("move", self.tid, "changes_requested")  # the review still holds
        self.commit(tree, "later.txt")
        message = self.refused("move", self.tid, "integrating")
        self.assertIn("changes_requested", message)
        self.assertIn("after the review", message)
        self.ok("move", self.tid, "changes_requested")
        self.ok("move", self.tid, "in_progress")
        self.ok("move", self.tid, "in_review")
        self.assertEqual(ticket(self.top, self.tid)[0]["review_round"], 2)
        self.check(tree)
        self.review()
        self.ok("move", self.tid, "integrating")

    def test_check_of_an_older_commit_does_not_count(self) -> None:
        tree = self.submit()
        self.check(tree)
        self.commit(tree, "later.txt")
        self.review()
        self.assertIn("cont/" + self.tid, self.refused("move", self.tid, "integrating"))
        self.check(tree)
        self.ok("move", self.tid, "integrating")

    def test_forward_without_branch_says_to_make_a_worktree(self) -> None:
        self.ok("claim", self.tid, "--builder", "b1")
        self.ok("move", self.tid, "in_review")
        self.review()
        self.assertIn(f"cont worktree {self.tid}", self.refused("move", self.tid, "integrating"))

    def test_fail_review_allows_only_changes_requested(self) -> None:
        tree = self.submit()
        self.check(tree)
        self.review("fail")
        self.refused("move", self.tid, "verified")
        self.refused("move", self.tid, "integrating")
        self.ok("move", self.tid, "changes_requested")

    def test_failed_check_alone_allows_changes_requested(self) -> None:
        tree = self.submit()
        self.refused("move", self.tid, "changes_requested")
        set_gates(self.top, "code", FAILING)
        self.check(tree)
        self.ok("move", self.tid, "changes_requested")

    def test_passing_review_and_check_do_not_allow_changes_requested(self) -> None:
        tree = self.submit()
        self.check(tree)
        self.review()
        self.refused("move", self.tid, "changes_requested")

    def test_block_needs_reason_and_unblock_restores(self) -> None:
        self.ok("claim", self.tid, "--builder", "b1")
        for args in (("blocked",), ("blocked", "--reason", "  ")):
            result = cont(self.top, "move", self.tid, *args)
            self.assertEqual(result.returncode, 2, result.stderr)
        self.ok("move", self.tid, "blocked", "--reason", "waiting for art")
        meta = ticket(self.top, self.tid)[0]
        self.assertEqual(
            (meta["status"], meta["blocked_from"], meta["blocked_reason"]),
            ("blocked", "in_progress", "waiting for art"),
        )
        self.refused("move", self.tid, "blocked", "--reason", "again")
        self.assertIn("unblock", self.refused("move", self.tid, "in_progress"))
        self.ok("unblock", self.tid)
        meta = ticket(self.top, self.tid)[0]
        self.assertEqual(
            (meta["status"], meta["blocked_from"], meta["blocked_reason"]), ("in_progress", "", "")
        )
        self.refused("unblock", self.tid)

    def test_backward_exits_need_a_reason_and_log_it(self) -> None:
        for source in ("integrating", "verified"):
            set_status(self.top, self.tid, source)
            result = cont(self.top, "move", self.tid, "changes_requested")
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertEqual(self.status(), source)
            self.ok("move", self.tid, "changes_requested", "--reason", f"conflict in {source}")
            self.assertEqual(self.status(), "changes_requested")
            self.assertIn(f"conflict in {source}", ticket(self.top, self.tid)[1])

    def test_leaving_verified_clears_the_verified_commit(self) -> None:
        self.verify()
        self.ok("move", self.tid, "integrating")
        self.assertNotIn("verified_commit", ticket(self.top, self.tid)[0])
        self.ok("move", self.tid, "verified")
        self.ok("move", self.tid, "changes_requested", "--reason", "x")
        self.assertNotIn("verified_commit", ticket(self.top, self.tid)[0])

    def test_move_to_done_is_refused(self) -> None:
        self.verify()
        self.assertIn("cont merge", self.refused("move", self.tid, "done"))

    def test_extra_rounds_after_unblock(self) -> None:
        self.ok("claim", self.tid, "--builder", "b1")
        set_status(self.top, self.tid, "in_progress", review_round=3)
        self.assertIn("3 failed review rounds used", self.refused("move", self.tid, "in_review"))
        self.ok("move", self.tid, "blocked", "--reason", "rounds")
        self.assertEqual(cont(self.top, "unblock", self.tid, "--rounds", "0").returncode, 2)
        self.ok("unblock", self.tid, "--rounds", "1")
        self.assertEqual(ticket(self.top, self.tid)[0]["round_limit"], 4)
        self.ok("move", self.tid, "in_review")
        self.review("fail")
        self.ok("move", self.tid, "changes_requested")
        self.ok("move", self.tid, "in_progress")
        self.assertIn("4 failed review rounds used", self.refused("move", self.tid, "in_review"))

    def test_a_reason_is_logged_on_the_way_back_from_review(self) -> None:
        self.submit()
        self.review("fail")
        self.ok("move", self.tid, "changes_requested", "--reason", "spec references changed")
        self.assertIn(
            "changes_requested from in_review: spec references changed\n",
            ticket(self.top, self.tid)[1],
        )

    def test_no_reason_from_review_logs_nothing(self) -> None:
        self.submit()
        self.review("fail")
        before = ticket(self.top, self.tid)[1]
        self.ok("move", self.tid, "changes_requested")
        self.assertEqual(ticket(self.top, self.tid)[1], before)

    def test_done_cannot_be_blocked(self) -> None:
        set_status(self.top, self.tid, "done")
        self.refused("move", self.tid, "blocked", "--reason", "x")

    def test_unknown_transition_lists_allowed_targets(self) -> None:
        self.ok("claim", self.tid, "--builder", "b1")
        for target in ("verified", "nonsense"):
            self.assertIn("allowed: in_review, blocked", self.refused("move", self.tid, target))
        self.ok("move", self.tid, "in_review")
        self.assertIn(
            "allowed: changes_requested, integrating, blocked",
            self.refused("move", self.tid, "nonsense"),
        )

    def test_move_from_todo_to_in_progress_points_at_claim(self) -> None:
        self.assertIn("cont claim", self.refused("move", self.tid, "in_progress"))


class RoundLimitTests(RulesCase):
    """Rounds that failed count towards the limit; rounds that were only opened again do not."""

    def setUp(self) -> None:
        super().setUp()
        self.ok("claim", self.tid, "--builder", "b1")
        self.tree = Path(self.ok("worktree", self.tid))

    def back_to_work(self, *reason: str) -> None:
        self.ok("move", self.tid, "changes_requested", *reason)
        self.ok("move", self.tid, "in_progress")

    def failed(self) -> None:
        self.ok("move", self.tid, "in_review")
        self.review("fail")
        self.back_to_work()

    def pass_review(self) -> None:
        """Start a round and take it through a passing review to integrating."""
        self.ok("move", self.tid, "in_review")
        self.check(self.tree)
        self.review()
        self.ok("move", self.tid, "integrating")

    def reopened(self) -> None:
        """A round that passed, and was sent back while integrating."""
        self.pass_review()
        self.back_to_work("--reason", "conflicts with main")

    def integration_check(self, gates: list[dict]) -> None:
        set_gates(self.top, "integration", gates)
        self.check(self.tree, "integration")

    def failed_integration(self) -> None:
        """A round that passed review, and was sent back because its integration gates failed."""
        self.pass_review()
        self.integration_check(FAILING)
        self.back_to_work("--reason", "integration gates failed")

    def assert_used_up(self) -> None:
        self.assertIn(
            "3 failed review rounds used", self.refused("move", self.tid, "in_review")
        )

    def test_a_pass_sent_back_does_not_count(self) -> None:
        self.reopened()
        self.failed()
        self.failed()
        self.failed()  # the submit in here is the one that is still allowed
        self.assert_used_up()

    def test_five_rounds_of_which_two_failed_leave_room(self) -> None:
        self.reopened()
        self.failed()
        self.reopened()
        self.failed()
        self.reopened()
        self.ok("move", self.tid, "in_review")
        self.assertEqual(ticket(self.top, self.tid)[0]["review_round"], 6)

    def test_a_pass_made_stale_in_review_does_not_count(self) -> None:
        for number in range(3):
            self.ok("move", self.tid, "in_review")
            self.review()
            self.commit(self.tree, f"late-{number}.txt")
            self.back_to_work()
        self.ok("move", self.tid, "in_review")

    def test_a_failed_check_with_no_review_counts(self) -> None:
        set_gates(self.top, "code", FAILING)
        for _ in range(3):
            self.ok("move", self.tid, "in_review")
            self.check(self.tree)
            self.back_to_work()
        self.assert_used_up()

    def test_a_failed_check_counts_even_after_a_pass_review(self) -> None:
        set_gates(self.top, "code", FAILING)
        for _ in range(3):
            self.ok("move", self.tid, "in_review")
            self.review()
            self.check(self.tree)
            self.back_to_work()
        self.assert_used_up()

    def test_failed_integration_checks_count(self) -> None:
        for _ in range(3):
            self.failed_integration()
        self.assert_used_up()
        self.ok("move", self.tid, "blocked", "--reason", "rounds")
        self.ok("unblock", self.tid, "--rounds", "1")
        self.ok("move", self.tid, "in_review")

    def test_failed_reviews_and_failed_integrations_add_up(self) -> None:
        self.failed_integration()
        self.failed()
        self.failed_integration()
        self.assert_used_up()

    def test_conflicts_with_main_never_use_up_the_limit(self) -> None:
        for _ in range(5):
            self.reopened()
        self.ok("move", self.tid, "in_review")

    def test_an_integration_check_that_passed_on_a_second_run_does_not_count(self) -> None:
        for _ in range(3):
            self.pass_review()
            self.integration_check(FAILING)
            self.integration_check(PASSING)
            self.back_to_work("--reason", "conflicts with main")
        self.ok("move", self.tid, "in_review")

    def test_an_integration_check_that_failed_on_a_second_run_counts(self) -> None:
        for _ in range(3):
            self.pass_review()
            self.integration_check(PASSING)
            self.integration_check(FAILING)
            self.back_to_work("--reason", "integration gates failed")
        self.assert_used_up()


class IntegrationTests(RulesCase):
    def merge_main(self, tree: Path) -> None:
        git(tree, "merge", "--no-edit", "main")

    def integration_refused(self, tree: Path) -> str:
        self.check(tree, "integration")
        return self.refused("move", self.tid, "verified")

    def test_needs_a_check_of_the_tip(self) -> None:
        tree = self.integrate()
        self.assertIn("cont check", self.refused("move", self.tid, "verified"))
        set_gates(self.top, "code", FAILING)
        self.assertIn("cont check", self.integration_refused(tree))

    def test_integration_gates_win_over_lane_gates(self) -> None:
        set_gates(self.top, "integration", FAILING)
        tree = self.integrate()
        self.integration_refused(tree)

    def test_commit_added_while_integrating_is_refused(self) -> None:
        tree = self.integrate()
        self.commit(tree, "sneaked.txt")
        self.assertIn("nobody reviewed", self.integration_refused(tree))
        self.ok("move", self.tid, "changes_requested", "--reason", "unreviewed commit")

    def test_review_commit_must_still_be_in_the_branch(self) -> None:
        tree = self.integrate()
        git(tree, "reset", "--hard", "main")
        self.assertIn("nobody reviewed", self.integration_refused(tree))

    def test_clean_merge_of_main_is_accepted(self) -> None:
        tree = self.integrate()
        self.commit(self.top, "main-moved.txt")
        self.assertIn("merge main", self.integration_refused(tree))
        self.merge_main(tree)
        self.check(tree, "integration")
        self.ok("move", self.tid, "verified")

    def test_hand_resolved_conflict_is_refused(self) -> None:
        tree = self.integrate()
        (self.top / f"{self.tid}.txt").write_text("main's words")
        git(self.top, "add", f"{self.tid}.txt")
        git(self.top, "commit", "-m", "clash")
        with self.assertRaises(subprocess.CalledProcessError):
            self.merge_main(tree)
        self.commit(tree, f"{self.tid}.txt")
        self.assertIn("nobody reviewed", self.integration_refused(tree))

    def test_hand_edited_merge_is_refused(self) -> None:
        tree = self.integrate()
        self.commit(self.top, "main-moved.txt")
        git(tree, "merge", "--no-commit", "main")
        self.commit(tree, "slipped-in.txt")
        self.assertIn("nobody reviewed", self.integration_refused(tree))

    def commit_board(self) -> None:
        git(self.top, "add", "docs/board", "docs/project.md")
        git(self.top, "commit", "-m", "board")

    def test_board_commits_on_main_do_not_block(self) -> None:
        tree = self.integrate()
        self.check(tree, "integration")
        self.commit_board()
        self.ok("move", self.tid, "verified")
        self.commit_board()
        self.ok("merge", self.tid)
        self.assertEqual(self.status(), "done")


class IntegrationLaneTests(RulesCase):
    """The integration lane takes only as many tickets as its limit."""

    def setUp(self) -> None:
        super().setUp()
        set_lanes(self.top, integration="editor", editor=1)
        set_gates(self.top, "editor", PASSING)

    def reviewed(self, tid: str) -> None:
        """Take the ticket to in_review with a passing check and review."""
        tree = self.submit(tid)
        self.check(tree, tid=tid)
        self.review(tid=tid)

    def full(self, tid: str) -> None:
        message = self.refused("move", tid, "integrating")
        self.assertIn("integration lane editor is full", message)
        self.assertIn("try again later", message)
        self.assertEqual(self.status(tid), "in_review")

    def test_one_ticket_integrates_at_a_time(self) -> None:
        second = add_ticket(self.top)
        self.reviewed(self.tid)
        self.reviewed(second)
        self.ok("move", self.tid, "integrating")
        self.full(second)
        set_status(self.top, self.tid, "verified")
        self.ok("move", second, "integrating")

    def test_work_in_the_integration_lane_fills_it(self) -> None:
        editor = add_ticket(self.top, lane="editor")
        self.reviewed(self.tid)
        for status in ("in_progress", "in_review", "changes_requested"):
            set_status(self.top, editor, status)
            self.full(self.tid)
        set_ticket(self.top, editor, status="blocked", blocked_from="in_progress")
        self.ok("move", self.tid, "integrating")

    def test_a_ticket_does_not_fill_the_lane_against_itself(self) -> None:
        editor = add_ticket(self.top, lane="editor")
        self.reviewed(editor)
        self.ok("move", editor, "integrating")

    def test_no_limit_means_no_check(self) -> None:
        set_lanes(self.top, integration="editor", editor=0)
        second = add_ticket(self.top)
        set_status(self.top, second, "integrating")
        self.reviewed(self.tid)
        self.ok("move", self.tid, "integrating")


class MergeTests(RulesCase):
    def in_main(self, commit: str) -> bool:
        return git(self.top, "merge-base", commit, "main") == commit

    def test_merge_sets_done_and_main_holds_the_tip(self) -> None:
        tree = self.verify()
        tip = git(tree, "rev-parse", "HEAD")
        printed = self.ok("merge", self.tid)
        self.assertEqual(printed, git(self.top, "rev-parse", "main"))
        self.assertTrue(self.in_main(tip))
        self.assertEqual(git(self.top, "log", "-1", "--format=%s"), f"Merge cont/{self.tid}: T")
        self.assertEqual(git(self.top, "rev-parse", "main^2"), tip)
        self.assertEqual(self.status(), "done")
        self.refused("merge", self.tid)

    def test_merge_keeps_board_changes_made_since_they_were_committed(self) -> None:
        tree = self.verify()
        tip = git(tree, "rev-parse", "HEAD")
        git(self.top, "add", "docs/board")
        git(self.top, "commit", "-m", "board")
        self.ok("note", self.tid, "written after the commit")
        added = add_ticket(self.top, title="Added later")
        changed = git(self.top, "diff", "--name-only")
        self.assertIn("docs/board/BOARD.md", changed)
        self.assertIn(f"docs/board/tickets/{self.tid}", changed)
        self.ok("merge", self.tid)
        self.assertTrue(self.in_main(tip))
        self.assertEqual(self.status(), "done")
        self.assertIn("written after the commit", ticket(self.top, self.tid)[1])
        overview = (self.top / "docs/board/BOARD.md").read_text(encoding="utf-8")
        self.assertIn(f"{added} Added later", overview)

    def test_merge_again_after_the_status_was_not_saved(self) -> None:
        self.verify()
        git(self.top, "merge", "--no-ff", "-m", "Merge by a run that was cut off", f"cont/{self.tid}")
        merged = git(self.top, "rev-parse", "main")
        self.assertEqual(self.ok("merge", self.tid), merged)
        self.assertEqual(git(self.top, "rev-parse", "main"), merged)
        self.assertEqual(self.status(), "done")

    def test_merge_needs_a_verified_ticket(self) -> None:
        self.integrate()
        self.refused("merge", self.tid)
        self.refused("merge", "TSK-9999")

    def reintegrate(self, tree: Path, tid: str | None = None) -> None:
        self.ok("move", tid or self.tid, "integrating")
        git(tree, "merge", "--no-edit", "main")
        self.check(tree, "integration", tid=tid)
        self.ok("move", tid or self.tid, "verified")

    def test_main_moved_after_verification(self) -> None:
        tree = self.verify()
        self.commit(self.top, "main-moved.txt")
        self.assertIn("main moved", self.refused("merge", self.tid))
        self.reintegrate(tree)
        self.ok("merge", self.tid)
        self.assertEqual(self.status(), "done")

    def test_extra_commit_on_the_branch(self) -> None:
        tree = self.verify()
        self.commit(tree, "sneaked.txt")
        self.assertIn("changed after verification", self.refused("merge", self.tid))
        self.ok("move", self.tid, "changes_requested", "--reason", "new commit")

    def test_primary_checkout_must_be_on_main(self) -> None:
        self.verify()
        git(self.top, "switch", "-c", "other")
        self.assertIn("main", self.refused("merge", self.tid))
        self.assertEqual(self.status(), "verified")

    def test_failed_merge_is_aborted(self) -> None:
        self.verify()
        hook = self.top / ".git/hooks/pre-merge-commit"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\necho hook says no >&2\nexit 1\n")
        hook.chmod(0o755)
        before = git(self.top, "rev-parse", "main")
        self.assertIn("hook says no", self.refused("merge", self.tid))
        self.assertFalse((self.top / ".git/MERGE_HEAD").exists())
        self.assertEqual(git(self.top, "rev-parse", "main"), before)
        self.assertEqual(self.status(), "verified")

    def test_a_merge_already_in_progress_is_left_alone(self) -> None:
        self.verify()
        git(self.top, "switch", "-c", "other")
        self.commit(self.top, "o.txt")
        git(self.top, "switch", "main")
        git(self.top, "merge", "--no-ff", "--no-commit", "other")
        (self.top / "o.txt").write_text("edited by hand")
        git(self.top, "add", "o.txt")
        self.assertIn("merge is in progress", self.refused("merge", self.tid))
        self.assertTrue((self.top / ".git/MERGE_HEAD").exists())
        self.assertEqual(git(self.top, "show", ":o.txt"), "edited by hand")
        self.assertEqual((self.top / "o.txt").read_text(), "edited by hand")
        self.assertEqual(self.status(), "verified")

    def test_two_tickets_can_both_add_ignore_lines(self) -> None:
        # Setup writes this line, because .gitignore is the one file outside `touches`.
        (self.top / ".gitattributes").write_text(".gitignore merge=union\n")
        (self.top / ".gitignore").write_text("*.log\n")
        git(self.top, "add", ".gitattributes", ".gitignore")
        git(self.top, "commit", "-m", "setup")
        second = add_ticket(self.top)
        trees = {}
        for tid, line in ((self.tid, "one/"), (second, "two/")):
            self.ok("claim", tid, "--builder", "b1")
            trees[tid] = Path(self.ok("worktree", tid))
            (trees[tid] / ".gitignore").write_text(f"*.log\n{line}\n")
            git(trees[tid], "commit", "-am", "ignore")
            self.ok("move", tid, "in_review")
            self.check(trees[tid], tid=tid)
            self.review(tid=tid)
            self.ok("move", tid, "integrating")
            self.check(trees[tid], "integration", tid=tid)
            self.ok("move", tid, "verified")
        self.ok("merge", self.tid)
        self.reintegrate(trees[second], second)
        self.ok("merge", second)
        self.assertEqual(
            sorted((self.top / ".gitignore").read_text().split()), ["*.log", "one/", "two/"]
        )

    def test_second_of_two_tickets_is_integrated_again(self) -> None:
        second = add_ticket(self.top)
        first_tree = self.verify()
        second_tree = self.verify(second)
        self.ok("merge", self.tid)
        self.assertIn("main moved", self.refused("merge", second))
        self.reintegrate(second_tree, second)
        self.ok("merge", second)
        self.assertTrue(self.in_main(git(first_tree, "rev-parse", "HEAD")))


class ReviewTests(RulesCase):
    def round_file(self) -> Path:
        return self.top / "docs/reviews" / self.tid / "round-1.md"

    def test_record_has_header_and_body(self) -> None:
        self.submit()
        tip = git(self.top, "rev-parse", f"cont/{self.tid}")
        self.ok(
            "review", self.tid, "--verdict", "pass", "--reviewer", "r1",
            "--commit", tip[:7], stdin="all fine\n",
        )
        meta, body = frontmatter.parse(self.round_file().read_text(encoding="utf-8"))
        refs = ticket(self.top, self.tid)[0]["spec_refs"]
        self.assertEqual(
            meta,
            {
                "ticket": self.tid, "round": 1, "verdict": "pass", "reviewer": "r1",
                "commit": tip, "spec": refs,
            },
        )
        self.assertEqual(body, "all fine\n")

    def test_short_commit_is_stored_in_full_and_moves_forward(self) -> None:
        tree = self.submit()
        self.check(tree)
        short = git(tree, "rev-parse", "--short", "HEAD")
        self.ok(
            "review", self.tid, "--verdict", "pass", "--reviewer", "r1",
            "--commit", short, stdin="x",
        )
        meta = frontmatter.parse(self.round_file().read_text(encoding="utf-8"))[0]
        self.assertEqual(meta["commit"], git(tree, "rev-parse", "HEAD"))
        self.ok("move", self.tid, "integrating")

    def test_review_needs_a_real_commit(self) -> None:
        self.submit()
        args = ("review", self.tid, "--verdict", "pass", "--reviewer", "r1")
        for bad in ("1234567890", "nonsense", "", "^HEAD"):
            self.assertIn("commit", self.refused(*args, "--commit", bad, stdin="x"))
        self.assertEqual(cont(self.top, *args, stdin="x").returncode, 2)
        self.assertFalse(self.round_file().exists())

    def test_reviewer_must_differ_from_builder(self) -> None:
        self.submit()
        for name in ("b1", " b1 "):
            self.refused(
                "review", self.tid, "--verdict", "pass", "--reviewer", name,
                "--commit", "HEAD", stdin="x",
            )
        self.assertFalse(self.round_file().exists())

    def test_past_builders_cannot_review(self) -> None:
        self.ok("claim", self.tid, "--builder", "b1")
        self.ok("claim", self.tid, "--builder", "b1")
        self.assertNotIn("past_builders", ticket(self.top, self.tid)[0])
        self.ok("claim", self.tid, "--builder", "b2")
        set_status(self.top, self.tid, "changes_requested")
        self.ok("claim", self.tid, "--builder", "b3")
        self.ok("claim", self.tid, "--builder", "b1")
        meta = ticket(self.top, self.tid)[0]
        self.assertEqual(meta["past_builders"], ["b1", "b2", "b3"])
        self.ok("worktree", self.tid)
        self.ok("move", self.tid, "in_review")
        for name in ("b1", "b2", "b3"):
            self.refused(
                "review", self.tid, "--verdict", "pass", "--reviewer", name,
                "--commit", "HEAD", stdin="x",
            )
        self.review()

    def test_builder_name_cannot_hold_a_comma(self) -> None:
        result = cont(self.top, "claim", self.tid, "--builder", "a,b")
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_review_only_in_review_with_a_body(self) -> None:
        args = ("review", self.tid, "--verdict", "pass", "--reviewer", "r1", "--commit", "HEAD")
        self.refused(*args, stdin="x")
        self.submit()
        self.refused(*args, stdin=" \n")
        self.assertFalse(self.round_file().exists())

    def test_review_round_file_never_overwritten(self) -> None:
        self.submit()
        self.review("fail")
        before = self.round_file().read_bytes()
        self.refused(
            "review", self.tid, "--verdict", "pass", "--reviewer", "r2",
            "--commit", "HEAD", stdin="x",
        )
        self.assertEqual(self.round_file().read_bytes(), before)


class NoteTests(RulesCase):
    def log(self) -> list[str]:
        body = ticket(self.top, self.tid)[1]
        return body.split("## Log\n", 1)[1].strip().split("\n")

    def test_note_is_one_stamped_line(self) -> None:
        self.ok("note", self.tid, "first\r\n\nsecond\n")
        self.assertEqual(len(self.log()), 1)
        self.assertRegex(self.log()[0], f"^- {STAMP} first second$")

    def test_empty_note_is_bad_usage(self) -> None:
        self.assertEqual(cont(self.top, "note", self.tid, " \n").returncode, 2)

    def test_parallel_notes_all_land(self) -> None:
        results = []

        def write(name: str) -> None:
            for number in range(20):
                results.append(cont(self.top, "note", self.tid, f"{name}-{number}").returncode)

        writers = [threading.Thread(target=write, args=(name,)) for name in ("a", "b")]
        for writer in writers:
            writer.start()
        for writer in writers:
            writer.join()
        self.assertEqual(results, [0] * 40)
        self.assertEqual(len(self.log()), 40)
        self.assertEqual(len({line.split()[-1] for line in self.log()}), 40)


class WorktreeTests(RulesCase):
    def path(self) -> Path:
        return self.top / ".cont/worktrees" / self.tid

    def test_worktree_created_then_reused(self) -> None:
        self.assertEqual(self.ok("worktree", self.tid), str(self.path()))
        self.assertEqual(git(self.path(), "branch", "--show-current"), f"cont/{self.tid}")
        tip = self.commit(self.path())
        self.assertEqual(self.ok("worktree", self.tid), str(self.path()))
        self.assertEqual(git(self.path(), "rev-parse", "HEAD"), tip)

    def test_worktree_starts_from_main(self) -> None:
        git(self.top, "switch", "-c", "other")
        self.commit(self.top, "other.txt")
        self.ok("worktree", self.tid)
        self.assertEqual(
            git(self.path(), "rev-parse", "HEAD"), git(self.top, "rev-parse", "main")
        )

    def test_worktree_remove_keeps_branch(self) -> None:
        self.ok("worktree", self.tid)
        tip = self.commit(self.path())
        self.ok("worktree", self.tid, "--remove")
        self.assertFalse(self.path().exists())
        self.assertEqual(git(self.top, "rev-parse", f"cont/{self.tid}"), tip)
        self.ok("worktree", self.tid, "--remove")  # nothing left to remove
        self.ok("worktree", self.tid)  # attaches the branch again
        self.assertEqual(git(self.path(), "rev-parse", "HEAD"), tip)

    def test_worktree_remove_keeps_uncommitted_work(self) -> None:
        self.ok("worktree", self.tid)
        (self.path() / "draft.txt").write_text("draft")
        self.refused("worktree", self.tid, "--remove")
        self.assertTrue((self.path() / "draft.txt").exists())

    def test_worktree_returns_after_its_folder_was_deleted(self) -> None:
        self.ok("worktree", self.tid)
        shutil.rmtree(self.path())
        self.ok("worktree", self.tid)
        self.assertTrue((self.path() / ".git").is_file())

    def test_worktree_refuses_a_folder_it_did_not_make(self) -> None:
        self.path().mkdir(parents=True)
        (self.path() / "keep.txt").write_text("keep")
        self.refused("worktree", self.tid)
        self.refused("worktree", self.tid, "--remove")
        self.assertTrue((self.path() / "keep.txt").exists())

    def test_parallel_worktrees_all_succeed(self) -> None:
        ids = [self.tid] + [add_ticket(self.top) for _ in range(7)]
        results = {}

        def make(tid: str) -> None:
            results[tid] = cont(self.top, "worktree", tid)

        makers = [threading.Thread(target=make, args=(tid,)) for tid in ids]
        for maker in makers:
            maker.start()
        for maker in makers:
            maker.join()
        self.assertEqual({r.stderr for r in results.values()}, {""})
        self.assertEqual({r.returncode for r in results.values()}, {0})

    def test_worktree_takes_only_ticket_ids(self) -> None:
        for bad in ("../x", "EPC-001", "TSK-1/.."):
            self.refused("worktree", bad)

    def test_worktree_needs_a_ticket_but_removal_does_not(self) -> None:
        self.assertIn("no ticket with id TSK-9999", self.refused("worktree", "TSK-9999"))
        self.assertEqual(git(self.top, "branch", "--list", "cont/*"), "")
        self.assertFalse((self.top / ".cont/worktrees/TSK-9999").exists())
        self.ok("worktree", self.tid)
        next((self.top / "docs/board/tickets").glob(f"{self.tid}*.md")).unlink()
        self.refused("worktree", self.tid)
        self.ok("worktree", self.tid, "--remove")
        self.assertFalse(self.path().exists())

    def test_worktrees_stay_ignored_in_a_fresh_clone(self) -> None:
        (self.top / ".cont/.gitignore").unlink()
        shutil.rmtree(self.top / ".cont")
        self.ok("worktree", self.tid)
        self.assertNotIn(".cont/", git(self.top, "status", "--porcelain", "-uall"))


if __name__ == "__main__":
    unittest.main()

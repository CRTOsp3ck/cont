from __future__ import annotations

import json
import re
import shutil
import subprocess
import threading
import unittest
from pathlib import Path

from helpers import GIT_ENV, add_ticket, cont, frontmatter, make_project, set_gates, set_status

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

    def check(self, tree: Path, stage: str = "lane") -> None:
        cont(self.top, "check", self.tid, "--stage", stage, "--cwd", str(tree))

    def review(self, verdict: str = "pass", reviewer: str = "r1") -> None:
        self.ok("review", self.tid, "--verdict", verdict, "--reviewer", reviewer, stdin="notes")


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

    def test_fourth_round_refused(self):
        top = make_project(); tid = add_ticket(top)
        set_gates(top, "code", [{"name": "ok", "cmd": "true", "timeout": 5}])
        cont(top, "claim", tid, "--builder", "b1")
        cont(top, "worktree", tid)  # a review records the tip of the ticket's branch
        for n in (1, 2, 3):
            assert cont(top, "move", tid, "in_review").returncode == 0
            cont(top, "review", tid, "--verdict", "fail", "--reviewer", "r1", stdin="finding")
            cont(top, "move", tid, "changes_requested"); cont(top, "move", tid, "in_progress")
        r = cont(top, "move", tid, "in_review")
        assert r.returncode == 1 and "3 review rounds used" in r.stderr

    def test_forward_needs_pass_review_and_ok_checks(self) -> None:
        tree = self.submit()
        self.refused("move", self.tid, "verified")
        self.review()
        self.refused("move", self.tid, "verified")
        self.check(tree)
        self.ok("move", self.tid, "verified")
        self.assertEqual(self.status(), "verified")

    def test_checks_without_review_do_not_move_forward(self) -> None:
        self.check(self.submit())
        self.assertIn("review", self.refused("move", self.tid, "verified"))

    def test_review_of_an_older_commit_does_not_count(self) -> None:
        tree = self.submit()
        self.review()
        self.commit(tree, "later.txt")
        self.check(tree)
        self.assertIn("after the review", self.refused("move", self.tid, "verified"))

    def test_stale_pass_review_goes_back_for_another_round(self) -> None:
        tree = self.submit()
        self.check(tree)
        self.review()
        self.refused("move", self.tid, "changes_requested")  # the review still holds
        self.commit(tree, "later.txt")
        message = self.refused("move", self.tid, "verified")
        self.assertIn("changes_requested", message)
        self.assertIn("after the review", message)
        self.ok("move", self.tid, "changes_requested")
        self.ok("move", self.tid, "in_progress")
        self.ok("move", self.tid, "in_review")
        self.assertEqual(ticket(self.top, self.tid)[0]["review_round"], 2)
        self.check(tree)
        self.review()
        self.ok("move", self.tid, "verified")

    def test_verified_stores_the_verified_commit(self) -> None:
        tree = self.submit()
        self.assertNotIn("verified_commit", ticket(self.top, self.tid)[0])
        self.check(tree)
        self.review()
        self.ok("move", self.tid, "verified")
        meta = ticket(self.top, self.tid)[0]
        self.assertEqual(meta["verified_commit"], git(tree, "rev-parse", "HEAD"))
        self.assertEqual(list(meta)[-1], "verified_commit")

    def test_done_refused_after_a_commit_on_top_of_the_verified_one(self) -> None:
        tree = self.submit()
        self.check(tree)
        self.review()
        self.ok("move", self.tid, "verified")
        verified = git(tree, "rev-parse", "HEAD")
        self.commit(tree, "sneaked.txt")
        git(self.top, "merge", "--no-ff", "--no-edit", f"cont/{self.tid}")
        self.assertIn("after verification", self.refused("move", self.tid, "done"))
        git(tree, "reset", "--hard", verified)
        self.ok("move", self.tid, "done")

    def test_check_of_an_older_commit_does_not_count(self) -> None:
        tree = self.submit()
        self.check(tree)
        self.commit(tree, "later.txt")
        self.review()
        self.assertIn("cont/" + self.tid, self.refused("move", self.tid, "verified"))
        self.check(tree)
        self.ok("move", self.tid, "verified")

    def test_forward_without_branch_says_to_make_a_worktree(self) -> None:
        self.ok("claim", self.tid, "--builder", "b1")
        self.ok("move", self.tid, "in_review")
        self.ok(
            "review", self.tid, "--verdict", "pass", "--reviewer", "r1",
            "--commit", "1234567", stdin="x",
        )
        self.check(self.top_clone())
        self.assertIn(f"cont worktree {self.tid}", self.refused("move", self.tid, "verified"))

    def top_clone(self) -> Path:
        """A clean checkout that is not on the ticket's branch."""
        path = self.top / ".cont" / "elsewhere"
        git(self.top, "worktree", "add", "--detach", str(path))
        return path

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

    def integration_pack(self) -> None:
        path = self.top / "docs/pack.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["lanes"]["editor"] = {"limit": 1}
        manifest["integration_lane"] = "editor"
        manifest["integration_gates"] = PASSING
        path.write_text(json.dumps(manifest), encoding="utf-8")

    def test_integration_lane_forces_integrating(self) -> None:
        self.integration_pack()
        tree = self.submit()
        self.check(tree)
        self.review()
        self.assertIn("integrating", self.refused("move", self.tid, "verified"))
        self.ok("move", self.tid, "integrating")
        self.refused("move", self.tid, "verified")  # no integration record

        self.commit(self.top, "main-moved.txt")
        self.check(tree, "integration")
        self.assertIn("main", self.refused("move", self.tid, "verified"))

        git(tree, "merge", "--no-edit", "main")
        self.assertIn("cont check", self.refused("move", self.tid, "verified"))  # stale record
        self.check(tree, "integration")
        self.ok("move", self.tid, "verified")

    def test_integration_lane_ticket_goes_straight_to_verified(self) -> None:
        self.integration_pack()
        set_gates(self.top, "editor", PASSING)
        self.tid = add_ticket(self.top, lane="editor")
        tree = self.submit()
        self.check(tree)
        self.review()
        self.refused("move", self.tid, "integrating")
        self.ok("move", self.tid, "verified")

    def test_integrating_goes_back_only_on_a_failed_record(self) -> None:
        self.integration_pack()
        tree = self.submit()
        self.check(tree)
        self.review()
        self.ok("move", self.tid, "integrating")
        self.refused("move", self.tid, "changes_requested")
        set_gates(self.top, "integration", FAILING)
        self.check(tree, "integration")
        self.refused("move", self.tid, "verified")
        self.ok("move", self.tid, "changes_requested")

    def test_done_needs_merged_branch(self) -> None:
        set_status(self.top, self.tid, "verified")
        self.refused("move", self.tid, "done")  # no branch at all
        set_status(self.top, self.tid, "todo", review_round=0)
        tree = self.submit()
        self.check(tree)
        self.review()
        self.ok("move", self.tid, "verified")
        self.assertIn("merge", self.refused("move", self.tid, "done"))
        git(self.top, "merge", "--no-ff", "--no-edit", f"cont/{self.tid}")
        self.ok("move", self.tid, "done")
        self.assertEqual(self.status(), "done")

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

    def test_done_cannot_be_blocked(self) -> None:
        set_status(self.top, self.tid, "done")
        self.refused("move", self.tid, "blocked", "--reason", "x")

    def test_unknown_transition_lists_allowed_targets(self) -> None:
        self.ok("claim", self.tid, "--builder", "b1")
        for target in ("done", "nonsense"):
            self.assertIn("allowed: in_review, blocked", self.refused("move", self.tid, target))
        self.ok("move", self.tid, "in_review")
        self.assertIn(
            "allowed: changes_requested, verified, blocked",
            self.refused("move", self.tid, "done"),
        )

    def test_move_from_todo_to_in_progress_points_at_claim(self) -> None:
        self.assertIn("cont claim", self.refused("move", self.tid, "in_progress"))


class ReviewTests(RulesCase):
    def round_file(self) -> Path:
        return self.top / "docs/reviews" / self.tid / "round-1.md"

    def test_record_has_header_and_body(self) -> None:
        self.submit()
        self.ok("review", self.tid, "--verdict", "pass", "--reviewer", "r1", stdin="all fine\n")
        meta, body = frontmatter.parse(self.round_file().read_text(encoding="utf-8"))
        tip = git(self.top, "rev-parse", f"cont/{self.tid}")
        self.assertEqual(
            meta,
            {"ticket": self.tid, "round": 1, "verdict": "pass", "reviewer": "r1", "commit": tip},
        )
        self.assertEqual(body, "all fine\n")

    def test_review_without_a_branch_needs_a_commit(self) -> None:
        set_status(self.top, self.tid, "in_review")
        args = ("review", self.tid, "--verdict", "pass", "--reviewer", "r1")
        for extra in ((), ("--commit", "")):
            self.assertIn("cont worktree", self.refused(*args, *extra, stdin="x"))
        self.assertFalse(self.round_file().exists())
        self.ok(
            "review", self.tid, "--verdict", "pass", "--reviewer", "r1",
            "--commit", "1234567", stdin="x",
        )
        meta = frontmatter.parse(self.round_file().read_text(encoding="utf-8"))[0]
        self.assertEqual(meta["commit"], "1234567")

    def test_reviewer_must_differ_from_builder(self) -> None:
        self.submit()
        for name in ("b1", " b1 "):
            self.refused("review", self.tid, "--verdict", "pass", "--reviewer", name, stdin="x")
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
            self.refused("review", self.tid, "--verdict", "pass", "--reviewer", name, stdin="x")
        self.review()

    def test_builder_name_cannot_hold_a_comma(self) -> None:
        result = cont(self.top, "claim", self.tid, "--builder", "a,b")
        self.assertEqual(result.returncode, 2, result.stderr)

    def test_review_only_in_review_with_a_body(self) -> None:
        args = ("review", self.tid, "--verdict", "pass", "--reviewer", "r1")
        self.refused(*args, stdin="x")
        self.submit()
        self.refused(*args, stdin=" \n")
        self.assertFalse(self.round_file().exists())

    def test_review_round_file_never_overwritten(self) -> None:
        self.submit()
        self.review("fail")
        before = self.round_file().read_bytes()
        self.refused("review", self.tid, "--verdict", "pass", "--reviewer", "r2", stdin="x")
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

    def test_worktree_takes_only_ticket_ids(self) -> None:
        for bad in ("../x", "EPC-001", "TSK-1/.."):
            self.refused("worktree", bad)

    def test_worktrees_stay_ignored_in_a_fresh_clone(self) -> None:
        (self.top / ".cont/.gitignore").unlink()
        shutil.rmtree(self.top / ".cont")
        self.ok("worktree", self.tid)
        self.assertNotIn(".cont/", git(self.top, "status", "--porcelain", "-uall"))


if __name__ == "__main__":
    unittest.main()

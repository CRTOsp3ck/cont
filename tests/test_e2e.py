"""The whole ticket life cycle, driven through the `cont` command line alone.

Only two things are done by hand, as the agents do them in a real run: writing files
(the spec, and the builder's code) and running git (the builder's commits, merging main
into a ticket branch, and the orchestrator's board commits).
"""
from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path

from helpers import GIT_ENV, cont, make_project, set_gates

from contlib import frontmatter

SPEC = "# Product\n\n## Count lines\n\nIt counts.\n\n## Count words\n\nIt counts.\n\n## Totals\n\nIt adds.\n"


class Run:
    """One project, with the moves the orchestrator, builders and reviewers make in it."""

    def __init__(self, test: unittest.TestCase) -> None:
        self.test = test
        self.top = make_project()
        self.docs = self.top / "docs"
        # What the owner and the skills write before any ticket exists.
        set_gates(self.top, "code", [{"name": "tests", "cmd": "test -d .", "timeout": 60}])
        set_gates(self.top, "integration", [{"name": "build", "cmd": "test -d .", "timeout": 60}])
        (self.docs / "brief.md").write_text("# Brief\n\nA word counter.\n")
        (self.docs / "specs/PRODUCT.md").write_text(SPEC)
        self.git("add", ".cont.json", "docs")
        self.git("commit", "-m", "chore: set up cont")

    def git(self, *args: str, cwd: Path | None = None) -> str:
        done = subprocess.run(
            ["git", *args], cwd=cwd or self.top, env=GIT_ENV, capture_output=True, text=True
        )
        self.test.assertEqual(done.returncode, 0, f"git {' '.join(args)}: {done.stderr}")
        return done.stdout.strip()

    def ok(self, *args: str, stdin: str | None = None) -> str:
        done = cont(self.top, *args, stdin=stdin)
        self.test.assertEqual(done.returncode, 0, f"cont {' '.join(args)}: {done.stderr}")
        return done.stdout.strip()

    def refused(self, reason: str, *args: str) -> None:
        done = cont(self.top, *args)
        self.test.assertEqual(done.returncode, 1, f"cont {' '.join(args)}: {done.stderr}")
        self.test.assertIn("refused:", done.stderr)
        self.test.assertIn(reason, done.stderr)

    def commit_board(self) -> None:
        paths = ["docs/board", "docs/reviews", "docs/project.md"]
        if self.git("status", "--porcelain", "--", *paths):
            self.git("add", *paths)
            self.git("commit", "-m", "board: update", "--", *paths)

    def next_ids(self) -> list[str]:
        return [entry["id"] for entry in json.loads(self.ok("next", "--json"))]

    def status(self) -> dict:
        return json.loads(self.ok("status", "--json"))

    def plan(self) -> tuple[str, str, list[str]]:
        """Go from setup to building, with three tickets; the third needs the first."""
        self.ok("phase", "specs")
        self.refused("approved in the breakdown phase", "gate", "approve", "board")
        self.ok("gate", "approve", "specs")
        self.ok("phase", "breakdown")

        initiative = self.ok("new", "initiative", "--title", "First version", "--milestone")
        epic = self.ok("new", "epic", "--title", "Counting", "--parent", initiative)
        tickets: list[str] = []
        for title, slug, path, deps in (
            ("Count lines", "count-lines", "src/lines", ""),
            ("Count words", "count-words", "src/words", ""),
            ("Show totals", "totals", "src/totals", "first"),
        ):
            tickets.append(self.ok(
                "new", "task", "--title", title, "--parent", epic, "--lane", "code",
                "--touches", path, "--deps", tickets[0] if deps else "",
                "--spec", f"PRODUCT.md#{slug}",
            ))
        self.test.assertEqual(self.next_ids(), [])  # nothing starts before the build phase
        self.ok("gate", "approve", "board")
        self.ok("phase", "build")
        self.ok("milestone", initiative)
        self.commit_board()
        return initiative, epic, tickets

    def start(self, ticket: str) -> Path:
        worktree = Path(self.ok("worktree", ticket))
        self.git("merge", "--ff-only", "main", cwd=worktree)
        self.ok("claim", ticket, "--builder", f"builder-{ticket}")
        self.commit_board()
        return worktree

    def build(self, worktree: Path, ticket: str, text: str) -> None:
        """Commit a change as the builder does, and hand the ticket over for review."""
        source = worktree / "src" / f"{ticket}.txt"
        source.parent.mkdir(exist_ok=True)
        source.write_text(text)
        self.git("add", "src", cwd=worktree)
        self.git("commit", "-m", f"{ticket}: {text.strip()}", cwd=worktree)
        self.ok("move", ticket, "in_review")
        self.commit_board()

    def review(self, worktree: Path, ticket: str, verdict: str, round_no: int) -> None:
        self.ok("check", ticket, "--cwd", str(worktree))
        self.ok(
            "review", ticket, "--verdict", verdict,
            "--reviewer", f"reviewer-{ticket}-r{round_no}",
            "--commit", self.git("rev-parse", "HEAD", cwd=worktree),
            stdin="1. src: the count is off by one.\n" if verdict == "fail" else "No findings.\n",
        )
        self.commit_board()

    def finish(self, worktree: Path, ticket: str, waiting: str = "") -> bool:
        """Integrate and merge a passed ticket. Return whether main had to be merged in.

        `waiting` is a ticket that depends on this one, so must not be offered before the merge.
        """
        self.ok("move", ticket, "integrating")
        self.commit_board()
        if waiting:
            self.test.assertNotIn(waiting, self.next_ids())
        behind = bool(self.git("log", "--oneline", "HEAD..main", "--", "src", cwd=worktree))
        if behind:
            self.ok("check", ticket, "--stage", "integration", "--cwd", str(worktree))
            self.refused("does not have all of main", "move", ticket, "verified")
        self.git("merge", "--no-edit", "main", cwd=worktree)
        self.ok("check", ticket, "--stage", "integration", "--cwd", str(worktree))
        self.ok("move", ticket, "verified")
        self.commit_board()
        if waiting:
            self.test.assertNotIn(waiting, self.next_ids())
        self.refused("only `cont merge", "move", ticket, "done")
        self.ok("merge", ticket)
        self.ok("worktree", ticket, "--remove")
        self.commit_board()
        return behind

    def record(self, ticket: str, name: str) -> dict:
        path = self.docs / "reviews" / ticket / f"{name}.checks.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def verdict(self, ticket: str, round_no: int) -> str:
        text = (self.docs / "reviews" / ticket / f"round-{round_no}.md").read_text()
        return next(line for line in text.splitlines() if line.startswith("verdict:"))


class EndToEndTest(unittest.TestCase):
    def test_three_tickets_full_cycle(self) -> None:
        run = Run(self)
        initiative, epic, (first, second, third) = run.plan()
        milestone_gate = f"milestone-{initiative}"
        self.assertEqual(run.next_ids(), [first, second])
        run.refused(f"waits for {first}", "claim", third, "--builder", "builder-early")

        one = run.start(first)
        two = run.start(second)

        # Ticket 1 fails its first review, is fixed and passes the second.
        run.build(one, first, "count lines\n")
        run.review(one, first, "fail", 1)
        run.refused("passing review", "move", first, "integrating")
        run.ok("move", first, "changes_requested")
        run.ok("move", first, "in_progress")
        self.assertNotIn(third, run.next_ids())
        run.build(one, first, "count lines, the last one too\n")
        run.review(one, first, "pass", 2)

        run.build(two, second, "count words\n")
        run.review(two, second, "pass", 1)

        run.refused("still has", "gate", "approve", milestone_gate)
        self.assertNotIn(third, run.next_ids())
        self.assertFalse(run.finish(one, first, waiting=third))
        self.assertEqual(run.next_ids(), [third])
        # Main now holds ticket 1's code, which ticket 2's branch lacks.
        self.assertTrue(run.finish(two, second))

        three = run.start(third)
        run.build(three, third, "show totals\n")
        run.review(three, third, "pass", 1)
        run.refused("still has", "gate", "approve", milestone_gate)
        run.finish(three, third)

        for ticket, rounds in ((first, 2), (second, 1), (third, 1)):
            with self.subTest(ticket=ticket):
                passed = run.record(ticket, f"round-{rounds}.lane")
                self.assertTrue(passed["ok"])
                self.assertTrue(run.record(ticket, f"round-{rounds}.integration")["ok"])
                self.assertEqual(run.verdict(ticket, rounds), "verdict: pass")
                self.assertFalse((run.docs / "reviews" / ticket / f"round-{rounds + 1}.md").exists())
        self.assertEqual(run.verdict(first, 1), "verdict: fail")
        self.assertTrue(run.record(first, "round-1.lane")["ok"])

        self.assertEqual(run.ok("validate"), "")
        status = run.status()
        self.assertEqual(status["counts"]["done"], 3)
        self.assertTrue(status["milestone_complete"])
        self.assertEqual(status["active"], [])
        overview = (run.docs / "board/BOARD.md").read_text()
        self.assertIn(f"- {initiative} First version (done)", overview)
        self.assertIn(f"  - {epic} Counting (done)", overview)

        run.refused("has not approved", "phase", "release")
        run.ok("gate", "approve", milestone_gate)
        run.ok("phase", "release")
        run.commit_board()

        merges = run.git("log", "--first-parent", "--merges", "--reverse", "--format=%s", "main")
        self.assertEqual(
            merges.splitlines(),
            [
                f"Merge cont/{first}: Count lines",
                f"Merge cont/{second}: Count words",
                f"Merge cont/{third}: Show totals",
            ],
        )
        for ticket, text in (
            (first, "count lines, the last one too"),
            (second, "count words"),
            (third, "show totals"),
        ):
            self.assertEqual(run.git("show", f"main:src/{ticket}.txt"), text)
        self.assertEqual(run.git("status", "--porcelain"), "")

    def test_replanned_milestone_still_completes(self) -> None:
        run = Run(self)
        initiative, _, (first, second, third) = run.plan()
        run.ok("phase", "breakdown")
        self.assertEqual(run.next_ids(), [])
        run.ok(
            "edit", second, "--title", "Count words and characters",
            "--deps", first, "--touches", "src/words,src/chars",
        )
        run.ok("drop", third, "--reason", "totals are not wanted")
        run.refused("has not approved: board", "phase", "build")
        path = next((run.docs / "board/tickets").glob(f"{second}-*.md"))
        meta, _ = frontmatter.parse(path.read_text(encoding="utf-8"), str(path))
        self.assertEqual(meta["title"], "Count words and characters")
        self.assertEqual(meta["deps"], [first])
        self.assertEqual(meta["touches"], ["src/words", "src/chars"])
        run.ok("gate", "approve", "board")
        run.ok("phase", "build")
        run.commit_board()
        self.assertEqual(run.ok("validate"), "")

        for ticket in (first, second):
            self.assertEqual(run.next_ids(), [ticket])
            worktree = run.start(ticket)
            run.build(worktree, ticket, "done\n")
            run.review(worktree, ticket, "pass", 1)
            run.finish(worktree, ticket)

        status = run.status()
        self.assertEqual((status["counts"]["done"], status["counts"]["dropped"]), (2, 1))
        self.assertTrue(status["milestone_complete"])
        run.ok("gate", "approve", f"milestone-{initiative}")
        run.ok("phase", "release")
        self.assertEqual(run.ok("validate"), "")


if __name__ == "__main__":
    unittest.main()

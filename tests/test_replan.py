"""`cont edit` and `cont drop`: revising and retiring tickets that have not started."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from helpers import add_ticket, cont, frontmatter, make_project, set_project, set_status


class ReplanCase(unittest.TestCase):
    def setUp(self) -> None:
        self.top = make_project()
        path = self.top / "docs/pack.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["lanes"]["art"] = {"limit": 0}
        path.write_text(json.dumps(manifest), encoding="utf-8")

    def ticket(self, **options: str) -> str:
        return add_ticket(self.top, **options)

    def ok(self, *args: str, stdin: str | None = None) -> str:
        result = cont(self.top, *args, stdin=stdin)
        self.assertEqual(result.returncode, 0, f"{args}: {result.stderr}")
        return result.stdout

    def refused(self, *args: str, stdin: str | None = None) -> str:
        result = cont(self.top, *args, stdin=stdin)
        self.assertEqual(result.returncode, 1, f"{args}: {result.stdout}{result.stderr}")
        self.assertTrue(result.stderr.startswith("refused:"), result.stderr)
        return result.stderr

    def path(self, item_id: str) -> Path:
        found = list((self.top / "docs/board").glob(f"*/{item_id}*.md"))
        self.assertEqual(len(found), 1, found)
        return found[0]

    def read(self, item_id: str) -> tuple[dict, str]:
        path = self.path(item_id)
        return frontmatter.parse(path.read_text(encoding="utf-8"), str(path))

    def patch(self, item_id: str, **values: object) -> None:
        path = self.path(item_id)
        meta, body = self.read(item_id)
        meta.update(values)
        path.write_text(frontmatter.dump(meta, body), encoding="utf-8")

    def block(self, item_id: str, source: str = "todo") -> None:
        self.patch(item_id, status="blocked", blocked_from=source, blocked_reason="waiting")

    def log(self, item_id: str) -> list[str]:
        """The log lines of the ticket, without their times."""
        _, body = self.read(item_id)
        lines = body.split("## Log\n")[-1].split("\n")
        return [re.sub(r"^- \S+Z ", "", line) for line in lines if line]


class EditTests(ReplanCase):
    def test_edit_replaces_the_fields_given_and_keeps_the_rest(self) -> None:
        first = self.ticket()
        tid = self.ticket(title="Old name", touches="src/a")
        initiative = self.ok("new", "initiative", "--title", "Other").strip()
        epic = self.ok("new", "epic", "--title", "Other", "--parent", initiative).strip()
        spec = self.top / "docs/specs/PRODUCT.md"
        _, before_body = self.read(tid)
        old_ref = self.read(tid)[0]["spec_refs"][0]
        spec.write_text(spec.read_text() + "\n## Feature two\n\nAlso.\n")

        self.ok(
            "edit", tid, "--title", "New name", "--lane", "art", "--deps", first,
            "--touches", "lib/a,lib/b", "--spec", "PRODUCT.md#feature-two", "--parent", epic,
        )

        self.assertEqual(self.path(tid).name, f"{tid}-new-name.md")
        meta, body = self.read(tid)
        self.assertEqual(
            (meta["title"], meta["lane"], meta["deps"], meta["touches"], meta["epic"]),
            ("New name", "art", [first], ["lib/a", "lib/b"], epic),
        )
        self.assertRegex(meta["spec_refs"][0], r"^PRODUCT\.md#feature-two@[0-9a-f]{8}$")
        self.assertNotEqual(meta["spec_refs"][0], old_ref)
        self.assertEqual((meta["status"], meta["review_round"]), ("todo", 0))
        self.assertTrue(body.startswith(before_body))
        self.assertEqual(self.log(tid), ["edited: title, lane, deps, touches, spec, parent"])
        self.assertIn("New name", (self.top / "docs/board/BOARD.md").read_text())

    def test_a_spec_given_again_gets_a_fresh_hash(self) -> None:
        tid = self.ticket()
        spec = self.top / "docs/specs/PRODUCT.md"
        spec.write_text(spec.read_text().replace("It works.", "It works well."))
        self.ok("edit", tid, "--spec", "PRODUCT.md#feature-one")
        self.ok("validate")
        self.assertEqual(self.log(tid), ["edited: spec"])

    def test_an_empty_string_clears_a_list(self) -> None:
        first = self.ticket()
        tid = self.ticket(kind="bug", deps=first, touches="src")
        self.ok("edit", tid, "--deps", "", "--touches", "", "--spec", "")
        meta, _ = self.read(tid)
        self.assertEqual((meta["deps"], meta["touches"], meta["spec_refs"]), ([], [], []))

    def test_a_new_body_keeps_the_log(self) -> None:
        tid = self.ticket()
        self.ok("note", tid, "first note")
        self.ok("edit", tid, stdin="## Description\n\nRewritten.\n")
        _, body = self.read(tid)
        self.assertTrue(body.startswith("## Description\n\nRewritten.\n"), body)
        self.assertEqual(body.count("## Log"), 1)
        self.assertEqual(self.log(tid), ["first note", "edited: body"])

    def test_a_body_sent_back_with_its_log_does_not_double_it(self) -> None:
        tid = self.ticket()
        self.ok("note", tid, "first note")
        _, body = self.read(tid)
        self.ok("edit", tid, stdin="Intro.\n\n" + body)
        self.assertEqual(self.log(tid), ["first note", "edited: body"])
        self.assertEqual(self.read(tid)[1].count("## Log"), 1)

    def test_nothing_to_change_is_bad_usage(self) -> None:
        tid = self.ticket()
        self.assertEqual(cont(self.top, "edit", tid).returncode, 2)
        self.assertEqual(cont(self.top, "edit", tid, "--title", " ").returncode, 2)
        self.assertEqual(self.log(tid), [])

    def test_edit_is_refused_once_work_has_started(self) -> None:
        tid = self.ticket()
        for status in ("in_progress", "in_review", "integrating", "verified", "done"):
            set_status(self.top, tid, status)
            self.assertIn(status, self.refused("edit", tid, "--title", "X"))
        self.block(tid, "in_progress")
        self.assertIn("in_progress", self.refused("edit", tid, "--title", "X"))

    def test_edit_is_allowed_on_a_ticket_blocked_from_todo(self) -> None:
        tid = self.ticket()
        self.block(tid)
        self.ok("edit", tid, "--title", "X")
        meta, _ = self.read(tid)
        self.assertEqual((meta["status"], meta["blocked_from"], meta["title"]), ("blocked", "todo", "X"))

    def test_edit_applies_the_checks_of_new(self) -> None:
        first = self.ticket()
        second = self.ticket(deps=first)
        third = self.ticket(deps=second)
        before = self.path(first).read_text()
        for options, said in (
            (("--deps", third), "depends on itself"),
            (("--deps", first), "depends on itself"),
            (("--deps", "TSK-0099"), "no ticket with id TSK-0099"),
            (("--deps", "EPC-001"), "no ticket with id EPC-001"),
            (("--spec", ""), "at least one --spec"),
            (("--spec", "PRODUCT.md#nowhere"), "no spec section"),
            (("--lane", "nowhere"), "unknown lane"),
            (("--parent", "INI-001"), "no epic with id INI-001"),
            (("--touches", "../x"), "inside the project"),
            (("--touches", "/x"), "inside the project"),
            (("--touches", "src/*"), "without wildcards"),
        ):
            self.assertIn(said, self.refused("edit", first, "--title", "X", *options), options)
        self.assertEqual(self.path(first).read_text(), before)

    def test_edit_refuses_a_ticket_whose_spec_section_is_gone(self) -> None:
        tid = self.ticket()
        (self.top / "docs/specs/PRODUCT.md").write_text("# Product\n")
        self.assertIn("no spec section", self.refused("edit", tid, "--title", "X"))

    def test_edit_needs_a_ticket(self) -> None:
        self.ticket()
        self.assertIn("no ticket", self.refused("edit", "EPC-001", "--title", "X"))


class DropTests(ReplanCase):
    def drop(self, tid: str) -> None:
        self.ok("drop", tid, "--reason", "not wanted")

    def test_drop_needs_a_reason(self) -> None:
        tid = self.ticket()
        self.assertEqual(cont(self.top, "drop", tid).returncode, 2)
        self.assertEqual(cont(self.top, "drop", tid, "--reason", " ").returncode, 2)
        self.assertEqual(self.read(tid)[0]["status"], "todo")

    def test_drop_sets_dropped_and_logs_the_reason(self) -> None:
        tid = self.ticket(title="Spare")
        self.drop(tid)
        self.assertEqual(self.read(tid)[0]["status"], "dropped")
        self.assertEqual(self.log(tid), ["dropped from todo: not wanted"])
        board = (self.top / "docs/board/BOARD.md").read_text()
        self.assertIn(f"{tid} Spare (dropped)", board)
        self.assertIn("EPC-001 Epic (dropped)", board)
        self.assertIn("INI-001 Initiative (dropped)", board)
        self.assertEqual(json.loads(self.ok("status", "--json"))["counts"]["dropped"], 1)
        self.ok("validate")

    def test_derived_status_treats_dropped_as_finished(self) -> None:
        gone, other = self.ticket(), self.ticket()
        self.drop(gone)
        board = self.top / "docs/board/BOARD.md"
        self.assertIn("EPC-001 Epic (todo)", board.read_text())
        set_status(self.top, other, "done")
        self.ok("board")
        self.assertIn("EPC-001 Epic (done)", board.read_text())
        self.assertIn("INI-001 Initiative (done)", board.read_text())

    def test_drop_from_blocked_from_todo(self) -> None:
        tid = self.ticket()
        self.block(tid)
        self.drop(tid)
        meta, _ = self.read(tid)
        self.assertEqual((meta["status"], meta["blocked_from"], meta["blocked_reason"]), ("dropped", "", ""))

    def test_drop_is_refused_once_work_has_started(self) -> None:
        tid = self.ticket()
        for status in ("in_progress", "changes_requested", "verified", "done"):
            set_status(self.top, tid, status)
            self.assertIn("send it back", self.refused("drop", tid, "--reason", "r"))
        self.block(tid, "in_review")
        self.refused("drop", tid, "--reason", "r")

    def test_drop_is_refused_while_an_open_ticket_depends_on_it(self) -> None:
        tid = self.ticket()
        second = self.ticket(deps=tid)
        third = self.ticket(deps=tid)
        self.block(third)
        message = self.refused("drop", tid, "--reason", "r")
        self.assertIn(f"{second}, {third}", message)
        self.assertIn("edit their deps", message)
        self.ok("edit", second, "--deps", "")
        set_status(self.top, third, "done")
        self.drop(tid)

    def test_nothing_moves_a_dropped_ticket(self) -> None:
        set_project(self.top, phase="build")
        tid = self.ticket()
        self.drop(tid)
        before = self.path(tid).read_text()
        for args in (
            ("claim", tid, "--builder", "b"),
            ("move", tid, "blocked", "--reason", "r"),
            ("move", tid, "in_progress"),
            ("move", tid, "done"),
            ("merge", tid),
            ("review", tid, "--verdict", "pass", "--reviewer", "r", "--commit", "HEAD"),
            ("check", tid),
            ("check", tid, "--no-record"),
            ("worktree", tid),
            ("worktree", tid, "--remove"),
        ):
            self.assertIn("is dropped", self.refused(*args, stdin="body"), args)
        self.assertIn("dropped", self.refused("edit", tid, "--title", "X"))
        self.refused("drop", tid, "--reason", "r")
        self.refused("unblock", tid)
        self.assertEqual(self.path(tid).read_text(), before)
        self.assertFalse((self.top / ".cont/worktrees" / tid).exists())

    def test_next_leaves_it_out_and_it_holds_no_touches(self) -> None:
        set_project(self.top, phase="build")
        gone = self.ticket(touches="src")
        other = self.ticket(touches="src")
        self.block(gone)
        self.drop(gone)
        self.assertEqual([entry["id"] for entry in json.loads(self.ok("next", "--json"))], [other])
        self.ok("claim", other, "--builder", "b")

    def test_a_ticket_depending_on_it_is_never_ready_and_is_reported(self) -> None:
        set_project(self.top, phase="build")
        gone = self.ticket()
        waiting = self.ticket()
        self.drop(gone)
        self.patch(waiting, deps=[gone])
        self.assertEqual(json.loads(self.ok("next", "--json")), [])
        self.assertIn("dropped", self.refused("claim", waiting, "--builder", "b"))
        result = cont(self.top, "validate")
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"dropped-dep {waiting}", result.stdout)
        set_status(self.top, waiting, "done")
        self.ok("validate")

    def test_a_dropped_ticket_cannot_hold_up_validate_or_build(self) -> None:
        tid = self.ticket(lane="art")
        self.drop(tid)
        (self.top / "docs/specs/PRODUCT.md").write_text("# Product\n")
        self.ok("validate")
        set_project(self.top, phase="breakdown", gate_board="2026-01-01")
        self.ok("phase", "build")

    def test_it_counts_as_finished_for_the_milestone_and_release(self) -> None:
        milestone = self.ok("new", "initiative", "--title", "M", "--milestone").strip()
        self.ok("new", "epic", "--title", "E", "--parent", milestone)
        built, gone = self.ticket(), self.ticket()
        set_project(self.top, phase="build")
        self.ok("milestone", milestone)
        set_status(self.top, built, "done")
        self.refused("gate", "approve", f"milestone-{milestone}")
        self.drop(gone)
        self.assertTrue(json.loads(self.ok("status", "--json"))["milestone_complete"])
        self.ok("gate", "approve", f"milestone-{milestone}")
        later = self.ok("new", "initiative", "--title", "N", "--milestone").strip()
        self.ok("milestone", later)
        self.ok("gate", "approve", f"milestone-{later}")
        self.ok("phase", "release")


if __name__ == "__main__":
    unittest.main()

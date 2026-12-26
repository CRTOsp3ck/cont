from __future__ import annotations

import hashlib
import os
import re
import socket
import subprocess
import sys
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

from contlib import items, store
from helpers import CONT, GIT_ENV, add_ticket, cont, make_project, set_status

SPEC = "PRODUCT.md#feature-one"


def path_of(repo: Path, item_id: str) -> Path:
    (path,) = (repo / "docs/board").glob(f"*/{item_id}-*.md")
    return path


def replace(repo: Path, item_id: str, pattern: str, text: str) -> None:
    """Rewrite one header line of an item, as a hand edit would."""
    path = path_of(repo, item_id)
    changed, count = re.subn(f"(?m)^{pattern}$", text, path.read_text())
    assert count == 1, (pattern, count)
    path.write_text(changed)


def header(repo: Path, item_id: str) -> dict:
    return store.load_items(store.find_project(repo))[item_id].meta


def board_files(repo: Path) -> list[str]:
    return sorted(p.name for p in (repo / "docs/board").glob("*/*.md"))


class Case(unittest.TestCase):
    def ok(self, repo: Path, *args: str, stdin: str | None = None) -> str:
        result = cont(repo, *args, stdin=stdin)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def assertRefused(self, result) -> None:
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertTrue(result.stderr.startswith("refused:"), result.stderr)


class NewTest(Case):
    def task(self, repo: Path, *args: str, stdin: str | None = None):
        return cont(repo, "new", "task", "--title", "X", *args, stdin=stdin)

    def test_ids_increment_per_kind(self):
        repo = make_project()
        ids = [add_ticket(repo, kind=kind) for kind in ("task", "bug", "task", "spike", "bug")]
        self.assertEqual(ids, ["TSK-0001", "BUG-0001", "TSK-0002", "SPK-0001", "BUG-0002"])
        self.assertEqual(self.ok(repo, "new", "initiative", "--title", "Two"), "INI-002\n")
        out = self.ok(repo, "new", "epic", "--title", "Two", "--parent", "INI-002")
        self.assertEqual(out, "EPC-002\n")

    def test_headers_and_file_names(self):
        repo = make_project()
        ticket = add_ticket(
            repo, "Fix: the  Player's jump, which is far too floaty!", deps="", touches="src/a,src/b"
        )
        self.assertEqual(
            path_of(repo, ticket).relative_to(repo).as_posix(),
            "docs/board/tickets/TSK-0001-fix-the-player-s-jump-which-is-far-too-f.md",
        )
        self.assertEqual(
            list(header(repo, ticket)),
            ["id", "type", "title", "epic", "status", "lane", "deps", "touches", "spec_refs",
             "review_round", "builder", "claimed_at", "blocked_from", "blocked_reason"],
        )
        meta = header(repo, ticket)
        self.assertEqual((meta["status"], meta["review_round"]), ("todo", 0))
        self.assertEqual((meta["epic"], meta["touches"]), ("EPC-001", ["src/a", "src/b"]))
        self.assertEqual(list(header(repo, "EPC-001")), ["id", "type", "title", "initiative"])
        self.ok(repo, "new", "initiative", "--title", "M", "--milestone", "--order", "3")
        self.assertEqual(
            list(header(repo, "INI-002").items()),
            [("id", "INI-002"), ("type", "initiative"), ("title", "M"),
             ("milestone", True), ("order", 3)],
        )

    def test_title_without_letters_or_digits(self):
        repo = make_project()
        self.ok(repo, "new", "initiative", "--title", "???")
        self.assertEqual(board_files(repo), ["INI-001.md"])

    def test_body_comes_from_stdin_and_ends_with_log(self):
        repo = make_project()
        add_ticket(repo)
        cases = {
            None: "## Description\n",
            "Do it.\n": "Do it.\n\n## Log\n",
            "Do it.\n\n## Log\n": "Do it.\n\n## Log\n",
            "## Log\n\n## More\n": "## More\n\n## Log\n",
        }
        for stdin, expected in cases.items():
            with self.subTest(stdin=stdin):
                result = self.task(
                    repo, "--parent", "EPC-001", "--lane", "code", "--spec", SPEC, stdin=stdin
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                body = store.load_items(store.find_project(repo))[result.stdout.strip()].body
                self.assertIn(expected, body)
                self.assertTrue(body.endswith("## Log\n"), body)
                if stdin is None:
                    self.assertIn("## Acceptance\n", body)

    def test_stdin_left_open_does_not_hang(self):
        # Some agent shells hand commands a socket that is never written to or closed.
        repo = make_project()
        add_ticket(repo)
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)
        self.addCleanup(theirs.close)
        for args in (
            ("initiative",),
            ("epic", "--parent", "INI-001"),
            ("bug", "--parent", "EPC-001", "--lane", "code"),
        ):
            with self.subTest(kind=args[0]):
                result = subprocess.run(
                    [str(CONT), "new", args[0], "--title", "X", *args[1:]],
                    cwd=repo, env=GIT_ENV, stdin=theirs, capture_output=True, text=True,
                    timeout=20,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_unclosed_fence_is_closed_before_the_log_heading(self):
        repo = make_project()
        add_ticket(repo)
        cases = {
            "```\nunclosed": "```\nunclosed\n```\n\n## Log\n",
            "~~~~\n~~~\n": "~~~~\n~~~\n~~~~\n\n## Log\n",
            "## Log\n\n```sh\n": "## Log\n\n```sh\n```\n",
        }
        for stdin, expected in cases.items():
            with self.subTest(stdin=stdin):
                out = self.ok(
                    repo, "new", "bug", "--title", "X", "--parent", "EPC-001", "--lane", "code",
                    stdin=stdin,
                )
                body = store.load_items(store.find_project(repo))[out.strip()].body
                self.assertEqual(body, expected)

    def test_new_refuses_dep_that_is_not_a_ticket(self):
        repo = make_project()
        add_ticket(repo)
        before = board_files(repo)
        for deps in ("TSK-0009", "INI-001", "EPC-001", "TSK-0001,TSK-0009"):
            with self.subTest(deps=deps):
                self.assertRefused(
                    self.task(
                        repo, "--parent", "EPC-001", "--lane", "code", "--spec", SPEC,
                        "--deps", deps,
                    )
                )
        self.assertEqual(board_files(repo), before)

    def test_repeated_options_accumulate(self):
        repo = make_project()
        add_ticket(repo)
        add_ticket(repo, kind="bug")
        add_ticket(repo, kind="spike")
        spec = repo / "docs/specs/PRODUCT.md"
        spec.write_text(spec.read_text() + "\n## Feature two\n")
        result = self.task(
            repo, "--parent", "EPC-001", "--lane", "code",
            "--deps", "TSK-0001", "--deps", "BUG-0001,SPK-0001",
            "--touches", "a", "--touches", "b,c",
            "--spec", SPEC, "--spec", "PRODUCT.md#feature-two",
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        meta = header(repo, result.stdout.strip())
        self.assertEqual(meta["deps"], ["TSK-0001", "BUG-0001", "SPK-0001"])
        self.assertEqual(meta["touches"], ["a", "b", "c"])
        self.assertEqual(
            [ref.split("@")[0] for ref in meta["spec_refs"]], [SPEC, "PRODUCT.md#feature-two"]
        )

    def test_closed_stdin_gives_the_default_body(self):
        repo = make_project()
        add_ticket(repo)
        result = subprocess.run(
            [str(CONT), "new", "bug", "--title", "X", "--parent", "EPC-001", "--lane", "code"],
            cwd=repo, env=GIT_ENV, capture_output=True, text=True, timeout=20,
            preexec_fn=lambda: os.close(0),
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        body = store.load_items(store.find_project(repo))[result.stdout.strip()].body
        self.assertIn("## Description\n", body)

    def test_new_task_requires_parent_lane_and_spec(self):
        repo = make_project()
        add_ticket(repo)
        before = board_files(repo)
        full = {"--parent": "EPC-001", "--lane": "code", "--spec": SPEC}
        for missing, code in (("--parent", 2), ("--lane", 2), ("--spec", 1)):
            with self.subTest(missing=missing):
                args = [part for k, v in full.items() if k != missing for part in (k, v)]
                result = self.task(repo, *args)
                self.assertEqual(result.returncode, code, result.stderr)
        self.assertEqual(board_files(repo), before)

    def test_new_refuses_bad_parent_lane_and_touches(self):
        repo = make_project()
        add_ticket(repo)
        before = board_files(repo)
        spec = ("--spec", SPEC)
        cases = [
            ("task", "--parent", "EPC-009", "--lane", "code", *spec),
            ("task", "--parent", "INI-001", "--lane", "code", *spec),
            ("task", "--parent", "EPC-001", "--lane", "art", *spec),
            ("task", "--parent", "EPC-001", "--lane", "code", *spec, "--touches", "src/*.py"),
            ("epic", "--parent", "EPC-001"),
            ("epic", "--parent", "INI-009"),
        ]
        for kind, *args in cases:
            with self.subTest(args=args):
                self.assertRefused(cont(repo, "new", kind, "--title", "X", *args))
        self.assertEqual(board_files(repo), before)

    def test_new_refuses_touches_that_leave_the_project(self):
        repo = make_project()
        add_ticket(repo)
        before = board_files(repo)
        for touches in ("/src", "..", "../other", "src/../lib", "src,lib/.."):
            with self.subTest(touches=touches):
                self.assertRefused(self.task(
                    repo, "--parent", "EPC-001", "--lane", "code", "--spec", SPEC,
                    "--touches", touches,
                ))
        self.assertEqual(board_files(repo), before)
        self.ok(repo, "new", "bug", "--title", "B", "--parent", "EPC-001", "--lane", "code",
                "--touches", "src/..hidden,./lib")

    def test_ten_at_once_get_ten_ids(self):
        repo = make_project()
        add_ticket(repo)
        results = []

        def add(number: int) -> None:
            results.append(cont(
                repo, "new", "bug", "--title", f"Bug {number}", "--parent", "EPC-001",
                "--lane", "code", "--touches", f"lib/{number}",
            ))

        writers = [threading.Thread(target=add, args=(number,)) for number in range(10)]
        for writer in writers:
            writer.start()
        for writer in writers:
            writer.join()
        self.assertEqual({(r.returncode, r.stderr) for r in results}, {(0, "")})
        self.assertEqual(
            sorted(r.stdout.strip() for r in results),
            [f"BUG-{number:04d}" for number in range(1, 11)],
        )
        self.assertEqual(self.ok(repo, "validate"), "")

    def test_bug_needs_no_spec(self):
        repo = make_project()
        add_ticket(repo)
        self.ok(
            repo, "new", "bug", "--title", "B", "--parent", "EPC-001", "--lane", "code",
            "--touches", "lib",
        )
        self.assertEqual(header(repo, "BUG-0001")["spec_refs"], [])
        self.ok(repo, "validate")

    def test_spec_ref_gets_hash(self):
        repo = make_project()
        ticket = add_ticket(repo)
        (ref,) = header(repo, ticket)["spec_refs"]
        self.assertRegex(ref, r"^PRODUCT\.md#feature-one@[0-9a-f]{8}$")

    def test_new_refused_for_missing_heading(self):
        repo = make_project()
        add_ticket(repo)
        before = board_files(repo)
        (repo / "docs/outside.md").write_text("## Feature one\n")
        for spec in ("PRODUCT.md#nope", "NOPE.md#feature-one", "../outside.md#feature-one"):
            with self.subTest(spec=spec):
                self.assertRefused(
                    self.task(repo, "--parent", "EPC-001", "--lane", "code", "--spec", spec)
                )
        self.assertEqual(board_files(repo), before)


class SectionHashTest(unittest.TestCase):
    TEXT = "# Top\n\n## One: the (first)!\n\nbody\n\n### Sub\n\nmore\n\n## Two\n\nend\n"

    def test_section_runs_to_next_heading_of_same_or_higher_level(self):
        before = items.section_hash(self.TEXT, "one-the-first")
        self.assertRegex(before, r"^[0-9a-f]{8}$")
        self.assertNotEqual(items.section_hash(self.TEXT.replace("more", "x"), "one-the-first"), before)
        self.assertEqual(items.section_hash(self.TEXT.replace("end", "x"), "one-the-first"), before)

    def test_hash_is_sha1_of_the_section(self):
        self.assertEqual(
            items.section_hash("## A\ntext\n", "a"),
            hashlib.sha1(b"## A\ntext\n").hexdigest()[:8],
        )

    def test_appending_a_section_does_not_change_the_last_one(self):
        self.assertEqual(
            items.section_hash("## A\ntext\n", "a"),
            items.section_hash("## A\ntext\n\n## B\n", "a"),
        )

    def test_code_blocks_hold_no_headings(self):
        text = "## A\n\n```sh\n# comment\n```\n\ntail\n"
        self.assertIsNone(items.section_hash(text, "comment"))
        self.assertNotEqual(
            items.section_hash(text, "a"), items.section_hash(text.replace("tail", "x"), "a")
        )

    def test_missing_heading(self):
        self.assertIsNone(items.section_hash(self.TEXT, "three"))


class ValidateTest(Case):
    def findings(self, repo: Path) -> list[str]:
        result = cont(repo, "validate")
        self.assertRefused(result)
        return result.stdout.splitlines()

    def assertFinding(self, lines: list[str], code: str, item_id: str) -> None:
        self.assertTrue(
            any(line.startswith(f"{code} {item_id} ") for line in lines), (code, item_id, lines)
        )

    def test_validate_clean_board_exits_zero(self):
        repo = make_project()
        first = add_ticket(repo)
        add_ticket(repo, deps=first)
        self.assertEqual(self.ok(repo, "validate"), "")

    def test_validate_reports_each_code(self):
        cases = [
            ("bad-status", "TSK-0001", "TSK-0001", "status: todo", "status: doing"),
            ("unknown-parent", "TSK-0001", "TSK-0001", "epic: EPC-001", "epic: EPC-009"),
            ("unknown-parent", "EPC-001", "EPC-001", "initiative: INI-001", "initiative: INI-009"),
            ("unknown-dep", "TSK-0001", "TSK-0001", r"deps: \[\]", "deps: [TSK-0009]"),
            ("unknown-lane", "TSK-0001", "TSK-0001", "lane: code", "lane: art"),
            ("no-spec-ref", "TSK-0001", "TSK-0001", "spec_refs: .*", "spec_refs: []"),
            ("no-touches", "TSK-0001", "TSK-0001", "touches: .*", "touches: []"),
            ("missing-spec-section", "TSK-0001", "TSK-0001", "spec_refs: .*",
             "spec_refs: [PRODUCT.md#gone@00000000]"),
            ("stale-spec-ref", "TSK-0001", "TSK-0001", "spec_refs: .*",
             "spec_refs: [PRODUCT.md#feature-one@00000000]"),
        ]
        for code, reported, edited, pattern, text in cases:
            with self.subTest(code=code, item=reported):
                repo = make_project()
                add_ticket(repo)
                replace(repo, edited, pattern, text)
                lines = self.findings(repo)
                self.assertEqual(len(lines), 1, lines)
                self.assertFinding(lines, code, reported)

    def test_no_touches_is_not_held_against_finished_tickets(self):
        repo = make_project()
        for kind in ("task", "bug", "spike"):
            ticket = add_ticket(repo, kind=kind, touches="")
            self.assertFinding(self.findings(repo), "no-touches", ticket)
            for status in ("done", "dropped"):
                set_status(repo, ticket, status)
                self.assertEqual(self.ok(repo, "validate"), "")

    def test_duplicate_id(self):
        repo = make_project()
        add_ticket(repo)
        path = path_of(repo, "TSK-0001")
        path.with_name("TSK-0001-copy.md").write_text(path.read_text())
        self.assertFinding(self.findings(repo), "duplicate-id", "TSK-0001")
        result = cont(repo, "new", "initiative", "--title", "X")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("TSK-0001", result.stderr)

    def test_bad_header_does_not_stop_other_checks(self):
        repo = make_project()
        add_ticket(repo)
        add_ticket(repo)
        replace(repo, "TSK-0002", "status: todo", "status: doing")
        damaged = [
            (r"deps: \[\]", "deps: TSK-0002"),
            ("type: task", "type: story"),
            ("id: TSK-0001", "id:"),
        ]
        path = path_of(repo, "TSK-0001")
        good = path.read_bytes()
        for pattern, text in damaged + [(None, None)]:
            with self.subTest(text=text):
                path.write_bytes(good)
                if pattern is None:
                    path.write_bytes(b"\xff\xfe")
                else:
                    changed = re.sub(f"(?m)^{pattern}$", text, good.decode())
                    path.write_text(changed)
                lines = self.findings(repo)
                self.assertFinding(lines, "bad-header", path.name)
                self.assertFinding(lines, "bad-status", "TSK-0002")

    def test_dep_cycle_found(self):
        repo = make_project()
        a = add_ticket(repo)
        b = add_ticket(repo, deps=a)
        c = add_ticket(repo, deps=b)
        replace(repo, a, r"deps: \[\]", f"deps: [{b}]")
        lines = self.findings(repo)
        self.assertFinding(lines, "dep-cycle", a)
        self.assertFinding(lines, "dep-cycle", b)
        self.assertFalse([line for line in lines if line.startswith(f"dep-cycle {c} ")], lines)

    def test_stale_spec_ref_after_spec_edit_then_restamp_clears_it(self):
        repo = make_project()
        ticket = add_ticket(repo)
        old = header(repo, ticket)["spec_refs"]
        spec = repo / "docs/specs/PRODUCT.md"
        spec.write_text(spec.read_text() + "One more rule.\n")
        self.assertFinding(self.findings(repo), "stale-spec-ref", ticket)
        self.ok(repo, "restamp", ticket)
        self.assertNotEqual(header(repo, ticket)["spec_refs"], old)
        self.ok(repo, "validate")

    def test_restamp_refused_without_writing(self):
        repo = make_project()
        ticket = add_ticket(repo)
        for item_id in ("TSK-0009", "EPC-001"):
            with self.subTest(item_id=item_id):
                self.assertRefused(cont(repo, "restamp", item_id))
        (repo / "docs/specs/PRODUCT.md").write_text("## Other\n")
        before = path_of(repo, ticket).read_bytes()
        self.assertRefused(cont(repo, "restamp", ticket))
        self.assertEqual(path_of(repo, ticket).read_bytes(), before)

    def test_damaged_header_reported_and_untouched(self):
        repo = make_project()
        ticket = add_ticket(repo)
        path = path_of(repo, ticket)
        path.write_bytes(path.read_bytes()[:40])
        damaged = path.read_bytes()
        for args in (("new", "initiative", "--title", "X"), ("restamp", ticket)):
            with self.subTest(args=args):
                result = cont(repo, *args)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertRegex(result.stderr, re.escape(str(path)) + r":\d+: ")
                self.assertEqual(path.read_bytes(), damaged)


if __name__ == "__main__":
    unittest.main()

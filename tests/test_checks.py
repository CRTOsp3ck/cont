from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from helpers import GIT_ENV, _git, add_ticket, cont, make_project, set_gates, set_status

from contlib import checks, store


def gate(name: str, cmd: str, timeout: int = 60) -> dict:
    return {"name": name, "cmd": cmd, "timeout": timeout}


CONT = Path(__file__).resolve().parent.parent / "bin/cont"


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.top = make_project()
        self.ticket = add_ticket(self.top)
        set_status(self.top, self.ticket, "in_review")
        self.reviews = self.top / "docs/reviews" / self.ticket
        self.outside = Path(tempfile.mkdtemp(prefix="cont-test-"))
        self.addCleanup(shutil.rmtree, self.outside, ignore_errors=True)
        self.commit()

    def commit(self):
        """Recorded checks need a clean checkout."""
        _git(self.top, "add", "-A")
        _git(self.top, "commit", "--allow-empty", "-m", "work")

    def gates(self, *gates, lane="code"):
        set_gates(self.top, lane, list(gates))
        self.commit()

    def wait_until_dead(self, pids):
        deadline = time.monotonic() + 2
        while any(map(alive, pids)) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual([pid for pid in pids if alive(pid)], [])

    def check(self, *args, cwd=None):
        return cont(cwd or self.top, "check", self.ticket, *args)

    def record(self, round_no=1, stage="lane"):
        path = self.reviews / f"round-{round_no}.{stage}.checks.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def test_all_pass_records_ok_true(self):
        self.gates(gate("one", "echo out; echo err >&2"), gate("two", "true"))
        result = self.check()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        lines = result.stdout.splitlines()
        self.assertEqual(len(lines), 3)  # a line for each gate, then the record's
        self.assertRegex(lines[0], r"^one exit=0 [0-9.]+s$")
        record = self.record()
        self.assertEqual(
            (record["ticket"], record["round"], record["stage"], record["ok"]),
            (self.ticket, 1, "lane", True),
        )
        self.assertTrue(record["ran_at"])
        first = record["results"][0]
        self.assertEqual(sorted(first), ["cmd", "exit", "log", "name", "seconds"])
        self.assertEqual(first["log"], f"reviews/{self.ticket}/logs/round-1-lane-one.log")
        log = self.top / "docs" / first["log"]
        self.assertEqual(log.read_text(), "out\nerr\n")

    def test_logs_stay_out_of_git(self):
        self.gates(gate("one", "echo out"))
        ignore = self.top / "docs/reviews/.gitignore"
        before = ignore.read_text()
        for missing in (False, True):  # a project set up before init wrote the file
            with self.subTest(missing=missing):
                if missing:
                    ignore.unlink()
                self.assertEqual(self.check().returncode, 0)
                self.assertTrue((self.reviews / "logs/round-1-lane-one.log").is_file())
                self.assertEqual(ignore.read_text(), before)
                status = subprocess.check_output(
                    ["git", "-C", str(self.top), "status", "--porcelain", "--untracked-files=all"],
                    env=GIT_ENV, text=True,
                )
                self.assertIn(f"docs/reviews/{self.ticket}/round-1.lane.checks.json", status)
                self.assertNotIn("logs/", status)

    def test_one_failure_records_ok_false_and_runs_the_rest(self):
        self.gates(gate("bad", "exit 3"), gate("good", "echo ran"))
        result = self.check()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(result.stdout.splitlines()), 3)
        self.assertEqual(result.stderr, "refused: gates failed: 1 of 2\n")
        record = self.record()
        self.assertFalse(record["ok"])
        self.assertEqual([r["exit"] for r in record["results"]], [3, 0])

    def test_empty_gates_refused(self):
        for gates in ([], None):
            with self.subTest(gates=gates):
                if gates is None:  # a lane with no entry at all
                    path = self.top / "docs/pack.json"
                    manifest = json.loads(path.read_text())
                    del manifest["gates"]["code"]
                    path.write_text(json.dumps(manifest))
                result = self.check()
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr, "refused: no gates defined\n")
                self.assertFalse(self.reviews.exists())

    def test_timeout_kills_process_group(self):
        pids = self.outside / "pids"
        self.gates(
            gate("slow", f"sleep 30 & echo $! > '{pids}'; sleep 30 & echo $! >> '{pids}'; wait", 1),
            gate("brief", 'sh -c "sleep 30 & sleep 30"', 1),
        )
        started = time.monotonic()
        result = self.check()
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(result.returncode, 1)
        self.assertEqual([r["exit"] for r in self.record()["results"]], [124, 124])
        children = [int(line) for line in pids.read_text().split()]
        self.assertEqual(len(children), 2)
        self.wait_until_dead(children)

    def test_large_output_goes_to_log(self):
        size = 20 * 1024 * 1024
        self.gates(gate("big", f"head -c {size} /dev/zero"))
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertLess(len(result.stdout), 200)
        record = self.record()
        self.assertEqual((self.top / "docs" / record["results"][0]["log"]).stat().st_size, size)
        self.assertLess((self.reviews / "round-1.lane.checks.json").stat().st_size, 1000)

    def test_commit_recorded(self):
        self.gates(gate("one", "true"))
        self.check()
        head = subprocess.check_output(
            ["git", "-C", str(self.top), "rev-parse", "HEAD"], env=GIT_ENV, text=True
        ).strip()
        self.assertEqual(self.record()["commit"], head)

    def test_cwd_with_spaces(self):
        folder = self.top / "a folder with spaces"
        folder.mkdir()
        self.gates(gate("where", "pwd -P"))
        result = self.check("--cwd", str(folder))
        self.assertEqual(result.returncode, 0, result.stderr)
        log = self.top / "docs" / self.record()["results"][0]["log"]
        self.assertEqual(log.read_text().strip(), str(folder))

    def test_cwd_outside_git_refused(self):
        folder = Path(tempfile.mkdtemp(prefix="cont-test-"))
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.gates(gate("one", "touch ran"))
        for cwd in (folder, folder / "missing"):
            with self.subTest(cwd=cwd):
                result = self.check("--cwd", str(cwd))
                self.assertEqual(result.returncode, 1)
                self.assertTrue(result.stderr.startswith("refused:"), result.stderr)
        self.assertFalse((folder / "ran").exists())

    def test_recorded_check_refused_in_wrong_status(self):
        self.gates(gate("one", "touch ran"))
        self.gates(gate("two", "touch ran"), lane="integration")
        for status, stage in (
            ("in_progress", "lane"), ("integrating", "lane"), ("in_review", "integration")
        ):
            with self.subTest(status=status, stage=stage):
                set_status(self.top, self.ticket, status)
                result = self.check("--stage", stage)
                self.assertEqual(result.returncode, 1)
                self.assertTrue(result.stderr.startswith("refused:"), result.stderr)
        self.assertFalse((self.top / "ran").exists())
        self.assertFalse(self.reviews.exists())

    def test_integration_stage_uses_integration_gates_and_round(self):
        self.gates(gate("lane-only", "false"))
        self.gates(gate("merge", "true"), lane="integration")
        set_status(self.top, self.ticket, "integrating", review_round=2)
        result = self.check("--stage", "integration")
        self.assertEqual(result.returncode, 0, result.stderr)
        record = self.record(2, "integration")
        self.assertEqual([r["name"] for r in record["results"]], ["merge"])

    def test_integration_stage_falls_back_to_the_lane_gates(self):
        self.gates(gate("lane-only", "true"))
        set_status(self.top, self.ticket, "integrating")
        result = self.check("--stage", "integration")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            [r["name"] for r in self.record(1, "integration")["results"]], ["lane-only"]
        )

    def test_integration_stage_with_no_gates_at_all_is_refused(self):
        set_status(self.top, self.ticket, "integrating")
        result = self.check("--stage", "integration")
        self.assertEqual(result.stderr, "refused: no gates defined\n")

    def test_no_record_writes_nothing(self):
        set_status(self.top, self.ticket, "in_progress")
        self.gates(gate("one", "echo hello"))
        result = self.check("--no-record")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.reviews.exists())
        log = Path(result.stdout.strip().split(" log=", 1)[1])
        self.addCleanup(shutil.rmtree, log.parent, ignore_errors=True)
        self.assertEqual(log.read_text(), "hello\n")

    def test_board_is_not_locked_while_gates_run(self):
        # The gate itself needs the lock: it would time out if `check` still held it.
        self.gates(gate("add", f"'{CONT}' new initiative --title Second", 20))
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_gate_reads_no_stdin(self):
        self.gates(gate("cat", "cat", 5))
        result = cont(self.top, "check", self.ticket, stdin="typed")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.top / "docs" / self.record()["results"][0]["log"]).read_text(), "")

    def test_gate_names_cannot_leave_the_log_folder_or_share_a_log(self):
        self.gates(gate("../a b", "echo first"), gate("..-a-b", "echo second"))
        self.assertEqual(self.check().returncode, 0)
        logs = [self.top / "docs" / r["log"] for r in self.record()["results"]]
        self.assertEqual({log.parent for log in logs}, {self.reviews / "logs"})
        self.assertEqual([log.read_text() for log in logs], ["first\n", "second\n"])

    def test_rerun_drops_the_old_record_first(self):
        self.gates(gate("one", "true"))
        self.check()
        record = self.reviews / "round-1.lane.checks.json"
        self.gates(gate("one", f"test ! -e '{record}'"))
        self.assertEqual(self.check().returncode, 0)

    def test_recorded_check_refused_on_a_dirty_checkout(self):
        (self.top / "tracked").write_text("one\n")
        (self.top / ".gitignore").write_text("ignored\n")
        self.gates(gate("one", f"touch '{self.outside}/ran'"))
        for name in ("untracked src", "tracked"):
            with self.subTest(name=name):
                (self.top / name).write_text("two\n")
                result = self.check()
                self.assertEqual(result.returncode, 1)
                self.assertTrue(result.stderr.startswith("refused:"), result.stderr)
                self.assertIn(name, result.stderr)
                self.assertTrue(
                    result.stderr.endswith("; commit the files or add them to .gitignore\n"),
                    result.stderr,
                )
                self.assertFalse((self.outside / "ran").exists())
                self.assertFalse(self.reviews.exists())
                self.commit()

    def test_ignored_board_and_review_files_do_not_make_a_checkout_dirty(self):
        (self.top / ".gitignore").write_text("ignored\n")
        self.gates(gate("one", "true"))
        (self.top / "ignored").write_text("x")
        set_status(self.top, self.ticket, "in_review", review_round=2)
        self.reviews.mkdir(parents=True)
        (self.reviews / "note.md").write_text("x")
        result = self.check()
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_checkout_changed_during_the_run_records_ok_false(self):
        changes = {
            "new commit": "git commit -q --allow-empty -m during",
            "new file": "touch made-by-gate",
        }
        for label, cmd in changes.items():
            with self.subTest(label):
                self.gates(gate("change", cmd))
                result = self.check()
                self.assertEqual(result.returncode, 1)
                note = "checkout changed during the run; commit the files or add them to .gitignore"
                self.assertEqual(result.stderr, f"refused: {note}\n")
                self.assertEqual(len(result.stdout.splitlines()), 2)
                record = self.record()
                self.assertEqual(
                    (record["ok"], record["error"]), (False, note)
                )

    def dry_run(self):
        result = self.check("--no-record")
        for line in result.stdout.splitlines():
            log = Path(line.split(" log=", 1)[1])
            self.addCleanup(shutil.rmtree, log.parent, ignore_errors=True)
        return result

    def test_no_record_warns_of_a_dirty_checkout(self):
        self.gates(gate("one", "true"))
        (self.top / "untracked_src").write_text("x")
        result = self.dry_run()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stderr.splitlines()), 1, result.stderr)
        self.assertTrue(
            result.stderr.startswith("warning: a recorded check would be refused"), result.stderr
        )
        self.assertIn("untracked_src", result.stderr)

    def test_no_record_warns_of_a_checkout_changed_during_the_run(self):
        changes = {
            "made-by-gate": "touch made-by-gate",
            "HEAD moved": "git commit -q --allow-empty -m during",
        }
        for shown, cmd in changes.items():
            with self.subTest(shown):
                self.gates(gate("change", cmd))
                result = self.dry_run()
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(len(result.stderr.splitlines()), 1, result.stderr)
                self.assertTrue(
                    result.stderr.startswith("warning: a recorded check would fail"), result.stderr
                )
                self.assertIn(shown, result.stderr)

    def test_ticket_that_moved_on_gets_no_record(self):
        path = next((self.top / "docs/board/tickets").glob(f"{self.ticket}*.md"))
        for old, new in (
            ("status: in_review", "status: blocked"), ("review_round: 1", "review_round: 2")
        ):
            with self.subTest(new=new):
                set_status(self.top, self.ticket, "in_review")
                self.gates(gate("move", f"sed 's/{old}/{new}/' '{path}' > '{path}.tmp' "
                                        f"&& mv '{path}.tmp' '{path}'"))
                result = self.check()
                self.assertEqual(result.returncode, 1)
                self.assertTrue(result.stderr.startswith("refused:"), result.stderr)
                self.assertIn("moved on during the check", result.stderr)
                self.assertIn(new, path.read_text())
                self.assertEqual(list(self.reviews.glob("*.json")), [])

    def test_stopping_cont_stops_the_gate(self):
        for number in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=number.name):
                pids = self.outside / number.name
                self.gates(gate("long", f"sleep 30 & echo $! > '{pids}'; wait"))
                process = subprocess.Popen(
                    [str(CONT), "check", self.ticket],
                    cwd=self.top,
                    env=GIT_ENV,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                self.addCleanup(process.wait)
                self.addCleanup(process.kill)
                deadline = time.monotonic() + 10
                while not (pids.exists() and pids.read_text().endswith("\n")):
                    self.assertLess(time.monotonic(), deadline, "the gate never started")
                    time.sleep(0.05)
                process.send_signal(number)
                self.assertEqual(process.wait(timeout=5), 128 + number)
                self.wait_until_dead([int(pids.read_text())])
                self.assertEqual(list(self.reviews.glob("*.json")), [])

    def test_load_check_record(self):
        self.gates(gate("one", "true"))
        project = store.find_project(self.top)
        self.assertIsNone(checks.load_check_record(project, self.ticket, 1, "lane"))
        self.check()
        record = checks.load_check_record(project, self.ticket, 1, "lane")
        self.assertEqual(record, self.record())

    def test_unknown_ticket_refused(self):
        result = cont(self.top, "check", "TSK-9999")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "refused: no ticket with id TSK-9999\n")


if __name__ == "__main__":
    unittest.main()

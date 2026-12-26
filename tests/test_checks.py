from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from helpers import GIT_ENV, add_ticket, cont, make_project, set_gates, set_status

from contlib import checks, store


def gate(name: str, cmd: str, timeout: int = 60) -> dict:
    return {"name": name, "cmd": cmd, "timeout": timeout}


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

    def gates(self, *gates, lane="code"):
        set_gates(self.top, lane, list(gates))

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
        self.assertEqual(len(lines), 2)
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

    def test_one_failure_records_ok_false_and_runs_the_rest(self):
        self.gates(gate("bad", "exit 3"), gate("good", "echo ran"))
        result = self.check()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(len(result.stdout.splitlines()), 2)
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
        pids = self.top / "pids"
        self.gates(
            gate("slow", "sleep 30 & echo $! > pids; sleep 30 & echo $! >> pids; wait", 1),
            gate("brief", 'sh -c "sleep 30 & sleep 30"', 1),
        )
        started = time.monotonic()
        result = self.check()
        self.assertLess(time.monotonic() - started, 5)
        self.assertEqual(result.returncode, 1)
        self.assertEqual([r["exit"] for r in self.record()["results"]], [124, 124])
        children = [int(line) for line in pids.read_text().split()]
        self.assertEqual(len(children), 2)
        deadline = time.monotonic() + 2
        while any(map(alive, children)) and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual([pid for pid in children if alive(pid)], [])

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
        cli = Path(__file__).resolve().parent.parent / "bin/cont"
        self.gates(gate("add", f"'{cli}' new initiative --title Second", 20))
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

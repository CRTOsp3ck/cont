from __future__ import annotations

import json
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

from contlib import doctor, store
from helpers import cont, make_project


def item(name: str, check: str, group: str = "base", install: str | None = None,
         manual: str | None = None) -> dict:
    return {
        "name": name, "group": group, "check": check, "install": install,
        "source": "https://example.invalid", "size": "about 1 MB", "manual": manual,
    }


def project_with(*items: dict) -> Path:
    """A new project whose own pack.json asks for these prerequisites."""
    repo = make_project()
    path = repo / "docs/pack.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["prerequisites"] = list(items)
    path.write_text(json.dumps(data), encoding="utf-8")
    return repo


THREE_STATES = (
    item("here", "true"),
    item("installable", "false", install="get installable"),
    item("by-hand", "false", manual="Do it\nby hand."),
    item("phone-only", "false", group="ios"),
)


class DoctorTest(unittest.TestCase):
    def test_doctor_states(self):
        r = cont(project_with(*THREE_STATES), "doctor", "--json")
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertTrue(r.stderr.startswith("refused:"), r.stderr)
        report = json.loads(r.stdout)
        self.assertFalse(report["ok"])
        self.assertEqual(
            [(i["name"], i["state"]) for i in report["items"]],
            [("here", "present"), ("installable", "missing"), ("by-hand", "manual")],
        )
        self.assertEqual(
            report["items"][1],
            {
                "name": "installable", "group": "base", "state": "missing",
                "install": "get installable", "source": "https://example.invalid",
                "size": "about 1 MB", "manual": None,
            },
        )

    def test_doctor_plain_output_is_one_line_per_item(self):
        r = cont(project_with(*THREE_STATES), "doctor")
        self.assertEqual(r.returncode, 1, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(len(lines), 3, r.stdout)
        for line, parts in zip(lines, (
            ("present", "here"),
            ("missing", "installable", "get installable", "about 1 MB"),
            ("manual", "by-hand", "Do it by hand."),
        )):
            for part in parts:
                self.assertIn(part, line)

    def test_doctor_all_present_exits_zero(self):
        repo = project_with(item("here", "true", install="never run me"))
        r = cont(repo, "doctor", "--json")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stderr, "")
        self.assertTrue(json.loads(r.stdout)["ok"])

    def test_doctor_never_installs(self):
        repo = project_with(item("gone", "false", install="touch installed"))
        self.assertEqual(cont(repo, "doctor").returncode, 1)
        self.assertFalse((repo / "installed").exists())

    def test_doctor_includes_the_groups_the_project_uses(self):
        repo = project_with(item("phone-only", "true", group="ios"))
        project = store.find_project(repo)
        project.meta["groups"] = ["base", "ios"]
        store.save_project_meta(project)
        report = doctor.run_doctor(store.find_project(repo))
        self.assertEqual([i["name"] for i in report["items"]], ["phone-only"])

    def test_doctor_rejects_groups_that_are_not_a_list(self):
        repo = project_with(item("here", "true"))
        path = repo / "docs/project.md"
        text = path.read_text(encoding="utf-8").replace("groups: [base]", "groups: base")
        path.write_text(text, encoding="utf-8")
        r = cont(repo, "doctor")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("groups", r.stderr)

    def test_doctor_check_timeout_counts_as_not_present(self):
        # The second command leaves a child of the shell behind unless the whole group is killed.
        repo = project_with(
            item("slow", "sleep 30", install="get slow"),
            item("slow-child", "sleep 2 && touch survived; true"),
        )
        project = store.find_project(repo)
        with mock.patch.object(doctor, "CHECK_TIMEOUT", 0.5):
            started = time.monotonic()
            report = doctor.run_doctor(project)
        self.assertLess(time.monotonic() - started, 10)
        self.assertEqual([i["state"] for i in report["items"]], ["missing", "manual"])
        time.sleep(2)
        self.assertFalse((repo / "survived").exists())


if __name__ == "__main__":
    unittest.main()

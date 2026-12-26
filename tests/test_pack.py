from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

from contlib import pack, store
from helpers import cont, make_project

GENERIC = Path(__file__).resolve().parent.parent / "packs" / "generic" / "pack.json"


class LoadPackTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = Path(tempfile.mkdtemp(prefix="cont-test-"))
        self.addCleanup(shutil.rmtree, folder)
        self.path = folder / "pack.json"

    def manifest(self) -> dict:
        return json.loads(GENERIC.read_text(encoding="utf-8"))

    def assertRejected(self, data: object, reason: str) -> None:
        self.path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(pack.PackError) as caught:
            pack.load_pack(self.path)
        self.assertIn(str(self.path), str(caught.exception))
        self.assertIn(reason, str(caught.exception))

    def test_generic_pack_loads(self):
        data = pack.load_pack(GENERIC)
        self.assertEqual(data["name"], "generic")
        self.assertEqual([s["file"] for s in data["specs"]], ["PRODUCT.md", "TECH.md"])
        self.assertEqual(data["lanes"], {"code": {"limit": 0}})
        self.assertIsNone(data["integration_lane"])
        self.assertEqual(data["milestones"], ["mvp", "release"])
        self.assertEqual([p["name"] for p in data["prerequisites"]], ["git"])

    def test_load_rejects_missing_key(self):
        for key in self.manifest():
            with self.subTest(key=key):
                data = self.manifest()
                del data[key]
                self.assertRejected(data, f"missing key `{key}`")

    def test_load_rejects_missing_entry_key(self):
        data = self.manifest()
        del data["prerequisites"][0]["check"]
        self.assertRejected(data, "missing key `check`")

    def test_load_rejects_unknown_lane_in_gates(self):
        data = self.manifest()
        data["gates"]["art"] = []
        self.assertRejected(data, "unknown lane `art`")

    def test_load_rejects_unknown_integration_lane(self):
        data = self.manifest()
        data["integration_lane"] = "editor"
        self.assertRejected(data, "unknown lane `editor`")

    def test_load_rejects_bad_timeout(self):
        for where in ("gates", "integration_gates"):
            for timeout in (0, -1, 1.5, "30", True, None):
                with self.subTest(where=where, timeout=timeout):
                    data = self.manifest()
                    gate = {"name": "unit", "cmd": "true", "timeout": timeout}
                    if where == "gates":
                        data["gates"]["code"] = [gate]
                    else:
                        data["integration_gates"] = [gate]
                    self.assertRejected(data, "timeout")

    def test_load_rejects_wrong_shape(self):
        cases = {
            "name": 1,
            "specs": {},
            "lanes": {"code": {"limit": -1}},
            "integration_lane": ["code"],
            "gates": [],
            "integration_gates": ["true"],
            "milestones": "mvp",
            "prerequisites": [None],
            "standards": [1],
            "review_checklist": None,
            "release": [],
        }
        for key, value in cases.items():
            with self.subTest(key=key):
                data = self.manifest()
                data[key] = value
                self.assertRejected(data, key)

    def test_load_rejects_what_is_not_a_json_object(self):
        self.assertRejected([], "object")
        for content in (b"{", b"\xff"):
            with self.subTest(content=content):
                self.path.write_bytes(content)
                with self.assertRaisesRegex(pack.PackError, "pack.json"):
                    pack.load_pack(self.path)

    def test_load_rejects_unreadable_file(self):
        with self.assertRaisesRegex(pack.PackError, "pack.json"):
            pack.load_pack(self.path)


class BrokenProjectPackTest(unittest.TestCase):
    def test_broken_project_pack_exits_two_with_path_and_reason(self):
        repo = make_project()
        (repo / "docs/pack.json").write_text('{"name": "generic"}', encoding="utf-8")
        with self.assertRaises(pack.PackError):
            store.find_project(repo)
        result = cont(repo, "doctor")
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn(str(repo / "docs/pack.json"), result.stderr)
        self.assertIn("missing key", result.stderr)


if __name__ == "__main__":
    unittest.main()

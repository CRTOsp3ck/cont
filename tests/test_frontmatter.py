from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

from contlib.frontmatter import TEXT_KEYS, HeaderError, HeaderValueError, dump, parse

SRC = "---\nid: TSK-0001\ndeps: [TSK-0002, BUG-0001]\nreview_round: 2\nmilestone: true\ntitle: 2048: the sequel\nbuilder:\n---\nBody\n"


class FrontmatterTest(unittest.TestCase):
    def test_parse_types(self):
        meta, body = parse(SRC)
        self.assertEqual(meta, {"id": "TSK-0001", "deps": ["TSK-0002", "BUG-0001"], "review_round": 2,
                                "milestone": True, "title": "2048: the sequel", "builder": ""})
        self.assertEqual(body, "Body\n")

    def test_round_trip(self):
        self.assertEqual(dump(*parse(SRC)), SRC)

    def test_false_and_empty_list_round_trip(self):
        src = "---\nmilestone: false\ndeps: []\n---\n"
        meta, body = parse(src)
        self.assertIs(meta["milestone"], False)
        self.assertEqual(meta["deps"], [])
        self.assertEqual(body, "")
        self.assertEqual(dump(meta, body), src)

    def test_text_keys_stay_strings(self):
        for value in ["2048", "true", "[a, b]"]:
            meta, _ = parse(f"---\ntitle: {value}\nblocked_reason: {value}\n---\n")
            self.assertEqual(meta, {"title": value, "blocked_reason": value})

    def test_names_and_commit_ids_stay_strings(self):
        self.assertEqual(
            TEXT_KEYS,
            {"title", "blocked_reason", "builder", "reviewer", "commit", "verified_commit"},
        )
        meta = {"builder": "007", "reviewer": "true", "commit": "1234567"}
        self.assertEqual(parse(dump(meta, ""))[0], meta)

    def test_dump_refuses_values_that_would_not_read_back(self):
        cases = [
            ({"title": "a\n---\nevil"}, "title"),
            ({"title": "x\nbuilder: bob"}, "title"),
            ({"status": "done", "blocked_reason": "x\nstatus: done"}, "blocked_reason"),
            ({"title": "a\rb"}, "title"),
            ({"a\nb": "x"}, "a\nb"),
            ({"a\rb": "x"}, "a\rb"),
            ({"spec": ["a.md#x\ny"]}, "spec"),
            ({"spec": ["a.md#x\ry"]}, "spec"),
            ({"spec": ["a.md#x,y"]}, "spec"),
        ]
        for meta, key in cases:
            with self.subTest(meta=meta):
                with self.assertRaises(HeaderValueError) as e:
                    dump(meta, "Body\n")
                self.assertIsInstance(e.exception, ValueError)
                self.assertEqual(e.exception.key, key)
                self.assertTrue(e.exception.msg)

    def test_body_is_untouched(self):
        body = "\n## Notes\n---\nkey: value\n\nno final newline"
        self.assertEqual(parse("---\nid: A\n---\n" + body), ({"id": "A"}, body))

    def test_errors_carry_path_and_line(self):
        cases = [
            ("---\nid TSK\n---\n", 2),
            ("---\nid: A\n", 2),
            ("---\nid: A\n  nested: x\n---\n", 3),
            ("---\nid: A\nid: B\n---\n", 3),
            ("---\n: A\n---\n", 2),
            ("no header\n", 1),
            ("", 1),
        ]
        for bad, line in cases:
            with self.subTest(bad=bad):
                with self.assertRaises(HeaderError) as e:
                    parse(bad, path="x.md")
                self.assertEqual(e.exception.path, "x.md")
                self.assertEqual(e.exception.line, line)
                self.assertTrue(e.exception.msg)
                self.assertEqual(str(e.exception), f"x.md:{line}: {e.exception.msg}")


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import unittest

from helpers import cont, make_repo


class SmokeTest(unittest.TestCase):
    def test_version(self):
        r = cont(make_repo(), "--version")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "cont 0.1.0"), r.stderr)

    def test_unknown_command_is_usage_error(self):
        r = cont(make_repo(), "frobnicate")
        self.assertEqual(r.returncode, 2, r.stderr)

    def test_no_command_is_usage_error(self):
        r = cont(make_repo())
        self.assertEqual(r.returncode, 2, r.stderr)


if __name__ == "__main__":
    unittest.main()

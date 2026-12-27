from __future__ import annotations

import json
import unittest

from helpers import CONT, cont, make_repo

MANIFESTS = CONT.parent.parent / ".claude-plugin"
PLUGIN = json.loads((MANIFESTS / "plugin.json").read_text(encoding="utf-8"))
MARKETPLACE = json.loads((MANIFESTS / "marketplace.json").read_text(encoding="utf-8"))


class SmokeTest(unittest.TestCase):
    def test_version(self):
        r = cont(make_repo(), "--version")
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "cont 0.2.0"), r.stderr)

    def test_script_and_plugin_have_the_same_version(self):
        r = cont(make_repo(), "--version")
        self.assertEqual(r.stdout.strip(), f"cont {PLUGIN['version']}")

    def test_marketplace_offers_this_plugin(self):
        self.assertEqual(MARKETPLACE["name"], "cont")  # the README says `cont@cont`
        [entry] = MARKETPLACE["plugins"]
        self.assertEqual((entry["name"], entry["source"]), (PLUGIN["name"], "./"))
        self.assertEqual(entry["description"], PLUGIN["description"])

    def test_plugin_declares_that_it_contacts_no_host(self):
        self.assertEqual(PLUGIN["network"], {"hosts": []})

    def test_unknown_command_is_usage_error(self):
        r = cont(make_repo(), "frobnicate")
        self.assertEqual(r.returncode, 2, r.stderr)

    def test_no_command_is_usage_error(self):
        r = cont(make_repo())
        self.assertEqual(r.returncode, 2, r.stderr)


if __name__ == "__main__":
    unittest.main()

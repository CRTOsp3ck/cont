from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "lib"))

from contlib import frontmatter
from contlib.pack import load_pack
from helpers import CONT, GIT_ENV, add_ticket, make_project

PACK = REPO / "packs" / "generic"
AGENTS = ("spec-writer", "planner", "builder", "reviewer")


def agent_header(name: str) -> dict:
    path = REPO / "agents" / f"{name}.md"
    meta, _ = frontmatter.parse(path.read_text(encoding="utf-8"), str(path))
    return meta


class GenericPackTest(unittest.TestCase):
    def test_generic_pack_loads(self):
        self.assertEqual(load_pack(PACK / "pack.json")["name"], "generic")

    def test_git_older_than_2_38_is_not_enough(self):
        # A git that lies about its version and passes everything else to the real one.
        folder = Path(tempfile.mkdtemp(prefix="cont-test-"))
        self.addCleanup(shutil.rmtree, folder)
        fake = folder / "git"
        repo = make_project()
        for version, state in (
            ("2.37.9", "manual"), ("2.9.5", "manual"), ("1.99.0", "manual"), ("", "manual"),
            ("2.38.0", "present"), ("2.38.0.rc1", "present"), ("2.100.1", "present"),
            ("2.39.5 (Apple Git-154)", "present"), ("3.0.0", "present"),
        ):
            with self.subTest(version=version):
                fake.write_text(
                    f'#!/bin/sh\nif [ "$1" = --version ]; then echo "git version {version}"\n'
                    f'else exec "{shutil.which("git")}" "$@"; fi\n'
                )
                fake.chmod(0o755)
                result = subprocess.run(
                    [str(CONT), "doctor", "--json"], cwd=repo, capture_output=True, text=True,
                    env={**GIT_ENV, "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}"},
                )
                [entry] = json.loads(result.stdout)["items"]
                self.assertEqual(entry["state"], state)
                self.assertEqual(result.returncode, 0 if state == "present" else 1)
                self.assertIn("2.38", entry["manual"])

    def test_every_file_the_manifest_names_exists(self):
        manifest = load_pack(PACK / "pack.json")
        names = [
            *(spec["template"] for spec in manifest["specs"]),
            *manifest["standards"],
            manifest["review_checklist"],
            manifest["release"],
        ]
        for name in names:
            with self.subTest(name=name):
                self.assertTrue((PACK / name).is_file(), f"{name} is missing")
                self.assertTrue((PACK / name).read_text(encoding="utf-8").strip())

    def test_review_template_has_its_headings(self):
        # The reviewer agent is told to follow it, but the manifest does not name it.
        lines = (PACK / "templates/review.md").read_text(encoding="utf-8").splitlines()
        headings = [line for line in lines if line.startswith("#")]
        self.assertEqual(headings, ["## Findings", "## Commands run", "## Earlier findings"])

    def test_ticket_with_empty_stdin_gets_the_template(self):
        repo = make_project()
        ticket_id = add_ticket(repo)
        path = next((repo / "docs/board/tickets").glob(f"{ticket_id}*.md"))
        _, body = frontmatter.parse(path.read_text(encoding="utf-8"), str(path))
        template = (PACK / "templates/ticket.md").read_text(encoding="utf-8")
        self.assertEqual(body.strip(), template.strip())
        lines = body.splitlines()
        self.assertIn("## Description", lines)
        self.assertIn("## Acceptance", lines)
        self.assertEqual(lines[-1], "## Log")


class AgentsTest(unittest.TestCase):
    def test_agents_have_name_and_description(self):
        self.assertEqual({p.stem for p in (REPO / "agents").glob("*.md")}, set(AGENTS))
        for name in AGENTS:
            with self.subTest(agent=name):
                meta = agent_header(name)
                self.assertEqual(meta["name"], name)
                self.assertTrue(meta["description"].strip())

    def test_reviewer_has_no_edit_or_write_tool(self):
        # Without a `tools` key an agent gets every tool, so the list must be there.
        self.assertEqual(agent_header("reviewer")["tools"], ["Read", "Grep", "Glob", "Bash"])

    def test_no_agent_sets_model(self):
        for name in AGENTS:
            with self.subTest(agent=name):
                self.assertNotIn("model", agent_header(name))


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "lib"))

from contlib import frontmatter
from contlib.pack import load_pack
from helpers import add_ticket, make_project

PACK = REPO / "packs" / "generic"
AGENTS = ("spec-writer", "planner", "builder", "reviewer")


def agent_header(name: str) -> dict:
    path = REPO / "agents" / f"{name}.md"
    meta, _ = frontmatter.parse(path.read_text(encoding="utf-8"), str(path))
    return meta


class GenericPackTest(unittest.TestCase):
    def test_generic_pack_loads(self):
        self.assertEqual(load_pack(PACK / "pack.json")["name"], "generic")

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

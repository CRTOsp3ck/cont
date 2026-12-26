from __future__ import annotations

import argparse
import re
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "lib"))

from contlib import cli, frontmatter
from contlib.items import STATUSES

SKILLS = ("cont", "cont-specs", "cont-breakdown", "cont-ticket")
SHIM = REPO / "shim" / "cont" / "SKILL.md"

_FENCED = re.compile(r"^ *```[^\n]*\n(.*?)^ *```", re.MULTILINE | re.DOTALL)
_SPAN = re.compile(r"`([^`\n]+)`")
# `cont move`, or the full path the skills define: `.../bin/cont" move`.
_COMMAND = re.compile(r'(?:/bin/cont"|(?<![\w/:.-])cont) +([a-z][a-z-]*)')
_AGENT = re.compile(r"\bcont:([a-z][a-z-]*)")


def skill_path(name: str) -> Path:
    return REPO / "skills" / name / "SKILL.md"


def code_in(text: str) -> list[str]:
    """Return the text of every code block and code span."""
    return [*_FENCED.findall(text), *_SPAN.findall(_FENCED.sub("", text))]


def commands_named(path: Path) -> set[str]:
    text = path.read_text(encoding="utf-8")
    return {word for code in code_in(text) for word in _COMMAND.findall(code)}


def parser_commands() -> set[str]:
    """Return the subcommands the real parser accepts."""
    actions = cli.build_parser()._actions
    return {
        name for action in actions if isinstance(action, argparse._SubParsersAction)
        for name in action.choices
    }


class SkillsTest(unittest.TestCase):
    def test_each_skill_has_name_and_description(self):
        self.assertEqual({p.parent.name for p in (REPO / "skills").glob("*/SKILL.md")}, set(SKILLS))
        for path in (*map(skill_path, SKILLS), SHIM):
            with self.subTest(path=path.relative_to(REPO)):
                meta, body = frontmatter.parse(path.read_text(encoding="utf-8"), str(path))
                self.assertEqual(meta["name"], path.parent.name)
                self.assertTrue(meta["description"].strip())
                self.assertTrue(body.strip())

    def test_every_cont_command_named_in_skills_and_agents_exists(self):
        known = parser_commands()
        for path in (*map(skill_path, SKILLS), *sorted((REPO / "agents").glob("*.md"))):
            with self.subTest(path=path.relative_to(REPO)):
                self.assertEqual(commands_named(path) - known, set())
        for name in SKILLS:  # a scan that finds nothing would prove nothing
            with self.subTest(skill=name):
                self.assertTrue(commands_named(skill_path(name)))

    def test_every_agent_type_named_in_skills_has_a_file(self):
        agents = {p.stem for p in (REPO / "agents").glob("*.md")}
        named = set()
        for name in SKILLS:
            named |= set(_AGENT.findall(skill_path(name).read_text(encoding="utf-8")))
        self.assertEqual(named - agents - set(SKILLS), set())
        self.assertEqual(named & agents, agents, "an agent no skill starts")

    def test_shim_hands_over_to_the_entry_skill(self):
        self.assertIn("cont:cont", SHIM.read_text(encoding="utf-8"))

    def test_ticket_skill_names_every_status(self):
        code = code_in(skill_path("cont-ticket").read_text(encoding="utf-8"))
        words = {word for text in code for word in re.findall(r"[a-z_]+", text)}
        self.assertEqual(set(STATUSES) - words, set())


if __name__ == "__main__":
    unittest.main()

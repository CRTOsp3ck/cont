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

    def test_hard_rules_name_every_command_that_needs_the_owners_yes(self):
        text = skill_path("cont").read_text(encoding="utf-8")
        rules = text.partition("## Hard rules")[2].partition("\n## ")[0]
        for command in ("cont gate approve", "cont unblock --rounds", "cont drop --abandon"):
            with self.subTest(command=command):
                self.assertIn(command, rules)

    def test_work_rounds_for_closed_gaps_are_gone(self):
        gone = ("no way back", "finished ones too", "cannot be edited", "can no longer be removed")
        for path in (*map(skill_path, SKILLS), REPO / "agents" / "planner.md"):
            text = path.read_text(encoding="utf-8")
            for words in gone:
                with self.subTest(path=path.relative_to(REPO), words=words):
                    self.assertNotIn(words, text)

    def test_agents_that_run_project_code_are_told_the_install_rule(self):
        rule = "project's own manifest or lock file, and only inside the worktree"
        paths = (
            skill_path("cont-ticket"), REPO / "agents/builder.md", REPO / "agents/reviewer.md",
        )
        for path in paths:
            with self.subTest(path=path.relative_to(REPO)):
                self.assertIn(rule, path.read_text(encoding="utf-8"))

    def test_held_tickets_are_blocked_the_same_way_in_both_skills(self):
        held = '"held: spec change <change request file name>" </dev/null\n'
        commands = f"cont move <ID> blocked --reason {held}   cont note <ID> {held}"
        for name in ("cont-specs", "cont-ticket"):
            with self.subTest(skill=name):
                self.assertIn(commands, skill_path(name).read_text(encoding="utf-8"))

    def test_hard_rules_cover_the_files_that_hold_approvals_and_limits(self):
        text = skill_path("cont").read_text(encoding="utf-8")
        rules = text.partition("## Hard rules")[2].partition("\n## ")[0]
        for words in ("`<root>/project.md`", "`.cont.json`", "`cont set`", "`<root>/pack.json`"):
            with self.subTest(words=words):
                self.assertIn(words, rules)

    def test_every_skill_that_starts_agents_gives_them_the_script_path(self):
        for name in ("cont-specs", "cont-breakdown", "cont-ticket"):
            text = skill_path(name).read_text(encoding="utf-8")
            briefs = 2 if name == "cont-ticket" else 1  # a builder's and a reviewer's
            with self.subTest(skill=name):
                self.assertEqual(text.count("- the full path of the script, "), briefs)

    def test_builder_has_only_the_jobs_the_skills_give(self):
        text = (REPO / "agents/builder.md").read_text(encoding="utf-8")
        self.assertNotIn("**integrate**", text)
        self.assertNotIn("## Integrate", text)
        self.assertIn("merge <main> first", text)
        self.assertIn("merge <main> first", skill_path("cont-ticket").read_text(encoding="utf-8"))

    def test_only_failed_rounds_are_said_to_count(self):
        for path in (*map(skill_path, SKILLS), *sorted((REPO / "agents").glob("*.md"))):
            with self.subTest(path=path.relative_to(REPO)):
                text = path.read_text(encoding="utf-8")
                self.assertNotRegex(text, r"(uses up|costs) (a|one)( \w+)? round")
        ticket = skill_path("cont-ticket").read_text(encoding="utf-8")
        self.assertIn("only failed rounds do", ticket)
        self.assertIn("failed review, a failed lane check or a failed integration check", ticket)

    def test_replan_leaves_no_board_files_staged(self):
        text = skill_path("cont-breakdown").read_text(encoding="utf-8").partition("## Re-plan")[2]
        self.assertNotIn("--cached", text)
        self.assertNotRegex(text, r"git -C <top> add ")

    def test_setup_lets_tickets_share_the_ignore_file(self):
        text = skill_path("cont").read_text(encoding="utf-8")
        setup = text.partition("## Setup")[2].partition("\n## ")[0]
        self.assertIn(".gitignore merge=union", setup)
        self.assertEqual(setup.count("<root>/assets .gitattributes"), 2)  # add and commit

    def test_a_new_session_resumes_tickets_in_every_phase_they_can_be_under_way(self):
        for name in ("cont-specs", "cont-breakdown"):
            with self.subTest(skill=name):
                text = skill_path(name).read_text(encoding="utf-8")
                self.assertIn("Resume in `cont:cont-ticket`", text)

    def test_stop_message_warns_that_a_loop_defeats_the_run_limit(self):
        text = skill_path("cont").read_text(encoding="utf-8").partition("## Stopping")[2]
        self.assertIn("do not restart it with `/loop` unless you mean to lift the limit", text)

    def test_owner_gates_list_the_tickets_added_since_the_last_one(self):
        text = skill_path("cont").read_text(encoding="utf-8")
        for start, end in (("### Milestone gate", "\n## "), ("## Release", "\n## ")):
            with self.subTest(section=start):
                section = text.partition(start)[2].partition(end)[0]
                self.assertIn("tickets added since the last gate", section)

    def test_the_specs_approval_is_not_a_gate_that_lists_tickets(self):
        text = skill_path("cont").read_text(encoding="utf-8")
        section = text.partition("## Tickets added since the last gate")[2].partition("\n## ")[0]
        snippet = _FENCED.findall(section)[0]
        self.assertIn("gate_(board|milestone|release)", snippet)
        self.assertNotIn("'^+gate_'", snippet)

    def test_a_worktree_that_fails_twice_blocks_the_ticket(self):
        text = skill_path("cont-ticket").read_text(encoding="utf-8")
        start = text.partition("### 1. Start what is ready")[2].partition("\n### ")[0]
        self.assertIn('cont move <ID> blocked --reason "$text" </dev/null', start)
        self.assertIn("worktree failed: ", start)

    def test_any_other_worktree_refusal_blocks_the_ticket_too(self):
        text = skill_path("cont-ticket").read_text(encoding="utf-8")
        start = text.partition("### 1. Start what is ready")[2].partition("\n### ")[0]
        self.assertIn("If `cont worktree` is refused for any other reason", start)
        self.assertIn("dropped or unknown", start)

    def test_every_ticket_made_during_the_build_names_its_touches(self):
        ticket = skill_path("cont-ticket").read_text(encoding="utf-8")
        entry = skill_path("cont").read_text(encoding="utf-8")
        specs = skill_path("cont-specs").read_text(encoding="utf-8")
        for text, start, end in (
            (ticket, "### 2. The builder reports", "\n### "),
            (ticket, "### 6. Merge", "\n### "),
            (entry, "### Milestone gate", "\n## "),
            (specs, "## Clear stale references", "\n## "),
        ):
            with self.subTest(section=start):
                section = text.partition(start)[2].partition(end)[0]
                self.assertIn("`--touches`", section)
        for path in (*map(skill_path, SKILLS), REPO / "agents/planner.md"):
            for code in _FENCED.findall(path.read_text(encoding="utf-8")):
                joined = code.replace("\\\n", " ")
                for line in re.findall(r"^ *cont new (?:task|bug|spike) .*", joined, re.MULTILINE):
                    with self.subTest(path=path.relative_to(REPO), line=line):
                        self.assertIn("--touches ", line)

    def test_adding_a_dependency_to_the_spec_needs_the_owner(self):
        text = skill_path("cont-specs").read_text(encoding="utf-8")
        built = text.partition("**How it is built**")[2].partition("\n## ")[0]
        self.assertIn("except when the decision adds a dependency", built)
        self.assertIn("Approved by the owner:", built)

    def test_stop_message_tells_the_kinds_of_blocked_ticket_apart(self):
        text = skill_path("cont").read_text(encoding="utf-8").partition("## Stopping")[2]
        self.assertLess(text.index("`needs owner:`"), text.index("`held:`"))

    def test_no_text_is_quoted_with_a_heredoc_inside_a_substitution(self):
        # The bash 3.2 that macOS ships cannot parse quotes in one.
        for path in (*map(skill_path, SKILLS), *sorted((REPO / "agents").glob("*.md"))):
            with self.subTest(path=path.relative_to(REPO)):
                self.assertNotRegex(path.read_text(encoding="utf-8"), r"\$\(cat +<<")

    def test_ticket_skill_names_every_status(self):
        code = code_in(skill_path("cont-ticket").read_text(encoding="utf-8"))
        words = {word for text in code for word in re.findall(r"[a-z_]+", text)}
        self.assertEqual(set(STATUSES) - words, set())


if __name__ == "__main__":
    unittest.main()

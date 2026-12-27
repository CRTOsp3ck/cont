from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from helpers import GIT_ENV, cont, make_project, make_repo

PLUGIN = Path(__file__).resolve().parent.parent
GUARD = PLUGIN / "hooks" / "guard_board.py"
MESSAGE = (
    "The board and reviews folders are written only by the cont script. "
    "Use cont move, cont note or cont review."
)
PROJECT_MESSAGE = (
    "project.md is written only by the cont script. "
    "Use cont set, cont phase, cont gate or cont milestone."
)


def run_guard(payload: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(GUARD)], input=payload, capture_output=True, text=True
    )


def guard(target: object, cwd: Path, key: str = "file_path") -> subprocess.CompletedProcess:
    payload = {"tool_name": "Write", "tool_input": {key: str(target)}, "cwd": str(cwd)}
    return run_guard(json.dumps(payload))


class GuardTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.top = make_project()

    def assert_denied(
        self, result: subprocess.CompletedProcess, message: str = MESSAGE
    ) -> None:
        self.assertEqual((result.returncode, result.stderr.strip()), (2, message))
        self.assertEqual(result.stdout, "")

    def assert_allowed(self, result: subprocess.CompletedProcess) -> None:
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_board_path_denied(self) -> None:
        self.assert_denied(guard(self.top / "docs/board/tickets/TSK-0001.md", self.top))

    def test_reviews_path_denied(self) -> None:
        self.assert_denied(guard(self.top / "docs/reviews/TSK-0001/round-1.md", self.top))

    def test_project_file_denied(self) -> None:
        self.assert_denied(guard(self.top / "docs/project.md", self.top), PROJECT_MESSAGE)
        self.assert_denied(guard("Project.md", self.top / "docs"), PROJECT_MESSAGE)

    def test_relative_path_resolved_against_cwd(self) -> None:
        self.assert_denied(guard("board/x.md", self.top / "docs"))
        self.assert_allowed(guard("board/x.md", self.top))

    def test_notebook_path_denied(self) -> None:
        self.assert_denied(guard(self.top / "docs/board/x.ipynb", self.top, key="notebook_path"))

    def test_dot_dot_resolved(self) -> None:
        self.assert_denied(guard(f"{self.top}/docs/specs/../board/x.md", self.top))
        self.assert_allowed(guard(f"{self.top}/docs/board/../specs/x.md", self.top))

    def test_symlink_into_board_denied(self) -> None:
        link = self.top / "shortcut"
        os.symlink(self.top / "docs/board", link)
        self.addCleanup(link.unlink)
        self.assert_denied(guard(link / "x.md", self.top))

    def test_other_letter_case_denied(self) -> None:
        # The default macOS filesystem ignores case, so this path lands in board/.
        self.assert_denied(guard(self.top / "docs/Board/x.md", self.top))

    def test_worktree_copy_denied(self) -> None:
        for args in (["add", "-A"], ["commit", "-m", "setup"]):
            subprocess.run(
                ["git", *args], cwd=self.top, env=GIT_ENV, check=True, capture_output=True
            )
        tree = self.top / ".cont/worktrees/TSK-0001"
        subprocess.run(
            ["git", "worktree", "add", "-b", "guard-test", str(tree)],
            cwd=self.top, env=GIT_ENV, check=True, capture_output=True,
        )
        self.assertTrue((tree / ".cont.json").is_file())
        self.assert_denied(guard(tree / "docs/board/x.md", self.top))
        self.assert_denied(guard(tree / "docs/project.md", self.top), PROJECT_MESSAGE)
        self.assert_allowed(guard(tree / "src/x.py", self.top))

    def test_other_project_file_allowed(self) -> None:
        self.assert_allowed(guard(self.top / "docs/pack.json", self.top))
        self.assert_allowed(guard(self.top / "docs/brief.md", self.top))
        self.assert_allowed(guard(self.top / "project.md", self.top))
        self.assert_allowed(guard(self.top / "docs/specs/PRODUCT.md", self.top))
        self.assert_allowed(guard(self.top / "src/board/x.py", self.top))
        self.assert_allowed(guard(self.top / "docs/boardroom.md", self.top))

    def test_outside_any_project_allowed(self) -> None:
        repo = make_repo()
        self.assert_allowed(guard(repo / "docs/board/x.md", repo))

    def test_garbage_input_allowed(self) -> None:
        null_byte = json.dumps({"tool_input": {"file_path": "a" + chr(0) + "b"}, "cwd": "/"})
        for payload in (
            "", "not json", "[]", '{"tool_input": null}',
            '{"tool_input": {"file_path": 3}}', null_byte,
        ):
            with self.subTest(payload=payload):
                self.assert_allowed(run_guard(payload))

    def test_unreadable_marker_allowed(self) -> None:
        top = Path(tempfile.mkdtemp(prefix="cont-test-")).resolve()
        self.addCleanup(shutil.rmtree, top, ignore_errors=True)
        (top / ".cont.json").write_text("{broken")
        self.assert_allowed(guard(top / "docs/board/x.md", top))

    def test_custom_root_respected(self) -> None:
        top = make_repo()
        result = cont(top, "init", "--pack", "generic", "--root", "planning")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assert_denied(guard(top / "planning/board/x.md", top))
        self.assert_allowed(guard(top / "docs/board/x.md", top))

    def test_registered_command_runs_from_path_with_spaces(self) -> None:
        config = json.loads((PLUGIN / "hooks/hooks.json").read_text(encoding="utf-8"))
        [entry] = config["hooks"]["PreToolUse"]
        self.assertEqual(entry["matcher"], "Edit|Write|MultiEdit|NotebookEdit")
        [hook] = entry["hooks"]
        self.assertEqual(hook["type"], "command")
        base = Path(tempfile.mkdtemp(prefix="cont test ")).resolve()
        self.addCleanup(shutil.rmtree, base, ignore_errors=True)
        shutil.copytree(PLUGIN / "hooks", base / "hooks")
        payload = {"tool_input": {"file_path": str(self.top / "docs/board/x.md")}}
        self.assert_denied(subprocess.run(
            hook["command"], shell=True, input=json.dumps(payload), capture_output=True,
            text=True, env={**os.environ, "CLAUDE_PLUGIN_ROOT": str(base)},
        ))


if __name__ == "__main__":
    unittest.main()

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "lib"))

from contlib import cli, frontmatter, store
from helpers import GIT_ENV, _git, cont, make_project, make_repo

FILES = [
    ".cont.json",
    ".cont/.gitignore",
    "docs/project.md",
    "docs/brief.md",
    "docs/pack.json",
    "docs/standards/general.md",
    "docs/specs/decisions/.gitkeep",
    "docs/specs/changes/.gitkeep",
    "docs/board/.gitignore",
    "docs/board/initiatives/.gitkeep",
    "docs/board/epics/.gitkeep",
    "docs/board/tickets/.gitkeep",
    "docs/board/BOARD.md",
    "docs/reviews/.gitignore",
    "docs/reviews/.gitkeep",
    "docs/assets/manifest.md",
]


GENERIC_PACK = Path(__file__).resolve().parent.parent / "packs/generic/pack.json"


def snapshot(folder: Path) -> list[str]:
    """Every path in the folder, leaving out git's own."""
    paths = (p.relative_to(folder) for p in folder.rglob("*"))
    return sorted(p.as_posix() for p in paths if p.parts[0] != ".git")


class InitTest(unittest.TestCase):
    def init(self, cwd: Path, *args: str):
        return cont(cwd, "init", "--pack", "generic", *args)

    def assertRefused(self, result) -> None:
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertTrue(result.stderr.startswith("refused:"), result.stderr)

    def test_init_creates_skeleton(self):
        repo = make_repo()
        r = self.init(repo)
        self.assertEqual(r.returncode, 0, r.stderr)
        for name in FILES:
            self.assertTrue((repo / name).is_file(), name)
        marker = json.loads((repo / ".cont.json").read_text())
        self.assertEqual(marker, {"version": 1, "root": "docs", "main": "main"})
        self.assertEqual((repo / ".cont/.gitignore").read_text(), "*\n")
        self.assertEqual((repo / "docs/board/.gitignore").read_text(), ".lock\n*.tmp\n")
        self.assertEqual((repo / "docs/reviews/.gitignore").read_text(), "logs/\n*.tmp\n")
        self.assertEqual((repo / "docs/board/BOARD.md").read_text(), "# Board\n")
        self.assertEqual(
            (repo / "docs/pack.json").read_text(), GENERIC_PACK.read_text()
        )
        meta, body = frontmatter.parse((repo / "docs/project.md").read_text())
        self.assertEqual(
            list(meta.items()),
            [
                ("pack", "generic"),
                ("phase", "setup"),
                ("milestone", ""),
                ("max_parallel", 3),
                ("run_limit", 0),
                ("groups", ["base"]),
            ],
        )
        self.assertIn("managed by cont", body)

    def test_init_refuses_when_any_target_exists(self):
        targets = [".cont.json", ".cont"] + [
            f"docs/{name}"
            for name in ("project.md", "brief.md", "pack.json", "standards",
                         "specs", "board", "reviews", "assets")
        ]
        for target in targets:
            with self.subTest(target=target):
                repo = make_repo()
                (repo / target).parent.mkdir(parents=True, exist_ok=True)
                (repo / target).mkdir()
                before = snapshot(repo)
                self.assertRefused(self.init(repo))
                self.assertEqual(snapshot(repo), before)

    def test_init_keeps_unrelated_docs(self):
        repo = make_repo()
        (repo / "docs").mkdir()
        (repo / "docs/notes.md").write_text("mine\n")
        r = self.init(repo)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual((repo / "docs/notes.md").read_text(), "mine\n")

    def test_init_refuses_when_root_is_a_file(self):
        repo = make_repo()
        (repo / "docs").write_text("mine\n")
        self.assertRefused(self.init(repo))
        self.assertEqual(snapshot(repo), ["docs"])

    def test_init_custom_root(self):
        repo = make_repo()
        r = self.init(repo, "--root", "docs/cont")
        self.assertEqual(r.returncode, 0, r.stderr)
        for name in FILES:
            self.assertTrue((repo / name.replace("docs/", "docs/cont/")).is_file(), name)
        self.assertEqual(json.loads((repo / ".cont.json").read_text())["root"], "docs/cont")
        self.assertEqual(store.find_project(repo).root, repo / "docs/cont")

    def test_init_root_outside_the_project_refused(self):
        for root in ("../elsewhere", "/tmp/elsewhere", ".git/cont"):
            with self.subTest(root=root):
                repo = make_repo()
                r = self.init(repo, "--root", root)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertEqual(snapshot(repo), [])

    def test_init_unknown_pack(self):
        for pack in ("nope", "..", "generic/standards"):
            with self.subTest(pack=pack):
                repo = make_repo()
                r = cont(repo, "init", "--pack", pack)
                self.assertEqual(r.returncode, 2, r.stderr)
                self.assertEqual(snapshot(repo), [])

    def test_init_outside_git_refused(self):
        folder = make_repo()
        shutil.rmtree(folder / ".git")
        with mock.patch.dict(GIT_ENV, {"GIT_CEILING_DIRECTORIES": str(folder.parent)}):
            self.assertRefused(self.init(folder))
        self.assertEqual(snapshot(folder), [])

    def test_init_on_detached_head_refused(self):
        repo = make_repo()
        _git(repo, "checkout", "--detach")
        self.assertRefused(self.init(repo))
        self.assertEqual(snapshot(repo), [])

    def test_init_from_worktree_writes_to_primary(self):
        repo = make_repo()
        _git(repo, "worktree", "add", "-b", "side", "side")
        r = self.init(repo / "side")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((repo / ".cont.json").is_file())
        self.assertFalse((repo / "side/.cont.json").exists())
        self.assertEqual(store.find_project(repo / "side").main, "main")


class FindProjectTest(unittest.TestCase):
    def test_found_from_subfolder_and_worktree(self):
        repo = make_project()
        _git(repo, "worktree", "add", "-b", "side", ".cont/side")
        (repo / "src/deep").mkdir(parents=True)
        for start in (repo, repo / "src/deep", repo / ".cont/side"):
            with self.subTest(start=start):
                project = store.find_project(start)
                self.assertEqual(project.top, repo)
                self.assertEqual(project.root, repo / "docs")
                self.assertEqual(project.board, repo / "docs/board")
                self.assertEqual(project.reviews, repo / "docs/reviews")
                self.assertEqual(project.specs, repo / "docs/specs")
                self.assertEqual(project.main, "main")
                self.assertEqual(project.meta["phase"], "setup")
                self.assertEqual(project.pack, json.loads(GENERIC_PACK.read_text()))

    def test_project_path_with_spaces(self):
        repo = make_repo() / "my game project"
        repo.mkdir()
        _git(repo, "init", "-b", "main")
        r = cont(repo, "init", "--pack", "generic")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(store.find_project(repo / "docs/specs").top, repo)

    def test_repo_without_init_is_not_a_project(self):
        with self.assertRaises(store.NotAProject):
            store.find_project(make_repo())

    def test_broken_marker_is_not_a_project(self):
        repo = make_project()
        (repo / ".cont.json").write_text("{")
        with self.assertRaisesRegex(store.NotAProject, "cont.json"):
            store.find_project(repo)

    def test_save_project_meta_keeps_body(self):
        repo = make_project()
        project = store.find_project(repo)
        body = frontmatter.parse((project.root / "project.md").read_text())[1]
        project.meta["phase"] = "specs"
        store.save_project_meta(project)
        meta, after = frontmatter.parse((project.root / "project.md").read_text())
        self.assertEqual((meta["phase"], after), ("specs", body))


class LockReloadTest(unittest.TestCase):
    def test_lock_rereads_header_and_pack(self):
        repo = make_project()
        first = store.find_project(repo)
        second = store.find_project(repo)
        with store.board_lock(first):
            first.meta["phase"] = "specs"
            store.save_project_meta(first)
            changed = json.dumps({**first.pack, "name": "changed"})
            store.write_atomic(first.root / "pack.json", changed)
        with store.board_lock(second):
            self.assertEqual(second.meta["phase"], "specs")
            self.assertEqual(second.pack["name"], "changed")
            second.meta["milestone"] = "INI-001"
            store.save_project_meta(second)
        meta = store.find_project(repo).meta
        self.assertEqual((meta["phase"], meta["milestone"]), ("specs", "INI-001"))


class WriteTest(unittest.TestCase):
    def test_write_atomic_keeps_old_file_on_failure(self):
        folder = make_repo()
        target = folder / "file.md"
        target.write_text("old\n")
        with mock.patch("os.replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                store.write_atomic(target, "new\n")
        self.assertEqual(target.read_text(), "old\n")
        self.assertEqual(snapshot(folder), ["file.md"])

    def test_write_atomic_file_modes(self):
        folder = make_repo()
        mask = os.umask(0o022)
        self.addCleanup(os.umask, mask)
        store.write_atomic(folder / "new.md", "new\n")
        self.assertEqual((folder / "new.md").stat().st_mode & 0o777, 0o644)
        (folder / "new.md").chmod(0o755)
        store.write_atomic(folder / "new.md", "newer\n")
        self.assertEqual((folder / "new.md").stat().st_mode & 0o777, 0o755)

    def test_lock_blocks_second_holder(self):
        project = store.find_project(make_project())
        acquired = threading.Event()

        def second() -> None:
            with store.board_lock(project):
                acquired.set()

        thread = threading.Thread(target=second, daemon=True)
        with store.board_lock(project):
            thread.start()
            self.assertFalse(acquired.wait(0.3))
        self.assertTrue(acquired.wait(5))
        thread.join(5)


class ErrorMappingTest(unittest.TestCase):
    def run_failing(self, error: Exception) -> tuple[int, str]:
        def handler(args) -> int:
            raise error

        stderr = io.StringIO()
        with mock.patch.dict(cli.COMMANDS, {"boom": handler}), contextlib.redirect_stderr(stderr):
            code = cli.main(["boom"])
        return code, stderr.getvalue()

    def test_errors_map_to_exit_codes(self):
        cases = [
            (store.Refused("not allowed"), 1, "refused: not allowed"),
            (store.NotAProject("no project here"), 2, "no project here"),
            (frontmatter.HeaderError("a.md", 3, "bad line"), 2, "a.md:3: bad line"),
            (frontmatter.HeaderValueError("title", "no breaks"), 2, "title"),
            (FileNotFoundError(2, "No such file", "gone.md"), 2, "gone.md"),
        ]
        for error, expected, text in cases:
            with self.subTest(error=type(error).__name__):
                code, stderr = self.run_failing(error)
                self.assertEqual(code, expected)
                self.assertIn(text, stderr)


if __name__ == "__main__":
    unittest.main()

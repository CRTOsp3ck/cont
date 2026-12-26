# cont core kit — implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the stack-neutral core of the `cont` plugin (state script, guard hook, agents, skills, `generic` pack) and prove it with a live dry run.

**Architecture:** A Python command-line script is the only writer of the board; every rule about tickets lives there and is unit-tested. Skills and agents are Markdown that call the script and never edit the board. A pack is a JSON manifest plus templates, copied into the project at setup so the project owns it.

**Tech Stack:** Python 3 standard library only (floor 3.9), `unittest`, git, Claude Code plugin files (Markdown, JSON).

**Spec:** `/Users/syed/dev/cont/docs/superpowers/specs/2026-12-26-cont-workflow-kit-design.md`

**Scope:** Plan 1 of 2. It covers spec section 15 steps 1 and 2 (script tests, dry run). Plan 2 (Unity pack and Unity smoke test) is outlined at the end and written once this one works, because it depends on the pack format built here and on installs that need the owner.

## Global Constraints

- Python 3, standard library only. Floor 3.9. Every module starts with `from __future__ import annotations`.
- Only the script writes under `<root>/board/` and `<root>/reviews/`. Skills and agents never edit those folders.
- Root folder is `docs` by default, set at `init`. `init` only adds files and refuses if any path it would create exists.
- At most 3 review rounds per ticket. Default `max_parallel: 3`. Default `run_limit: 0` (off).
- The script runs gate commands itself. A reviewer's word never counts as a gate result.
- The reviewer of a round is never the ticket's builder.
- Git: local commits and merges only. Never push. Never rewrite history on the main branch. Never delete a branch that holds unmerged work.
- The kit never changes Claude Code permission settings or writes allow rules.
- Plugin name `cont`. Entry skill `/cont:cont`. Agents are `cont:spec-writer`, `cont:planner`, `cont:builder`, `cont:reviewer`. No agent file sets `model`, so builder and reviewer use the same model.
- Templates, standards and skill text are in plain UK English.
- Exit codes for every command: 0 success, 1 refused by a rule or check failed (stderr starts `refused:`), 2 bad usage or unreadable file.

## Review Focus

Conditions the spec implies but does not spell out. Each has a test in the task named.

1. A ticket file with a damaged header (half-written, hand-edited). Expected: the command names the file and line, exits 2, and leaves the file untouched. Task 5.
2. The session is killed while the script is writing. Expected: the old file is intact, never a partial one. Task 3.
3. Two agents call the script at the same moment. Expected: both changes land. Task 7.
4. A gate command hangs or prints megabytes. Expected: killed at its time limit with its child processes, output in a log file, script memory flat. Task 6.
5. The script is run from a subfolder, a worktree, or a project path with spaces. Expected: it always acts on the one board in the primary checkout. Task 3.

## File map

- `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` — plugin identity and a local marketplace entry.
- `bin/cont` — launcher. Adds `lib` to the import path and calls `contlib.cli.main`.
- `lib/contlib/frontmatter.py` — read and write the header block of a Markdown file.
- `lib/contlib/store.py` — find the project, load and save items, atomic write, lock, ids.
- `lib/contlib/pack.py` — load and check a pack manifest.
- `lib/contlib/doctor.py` — prerequisite checks.
- `lib/contlib/items.py` — create items, spec references, validation.
- `lib/contlib/checks.py` — run gate commands and record results.
- `lib/contlib/rules.py` — the transition table and its guards.
- `lib/contlib/gitops.py` — the few git questions the rules ask, and ticket worktrees.
- `lib/contlib/ready.py` — which tickets can start now.
- `lib/contlib/board.py` — render `BOARD.md`; status summary.
- `lib/contlib/cli.py` — argument parsing; one function per command.
- `hooks/hooks.json`, `hooks/guard_board.py` — the guard.
- `packs/generic/` — manifest, templates, standards, review checklist, release checklist.
- `agents/*.md`, `skills/*/SKILL.md`, `shim/cont/SKILL.md`.
- `tests/` — `helpers.py` plus one test file per module.

## Command contract

Skills and agents rely on these exact forms.

```
cont init --pack NAME [--root DIR]
cont doctor [--json]
cont status [--json]
cont new initiative --title T [--milestone] [--order N]
cont new epic --title T --parent INI-ID
cont new task|bug|spike --title T --parent EPC-ID --lane L [--deps A,B] [--touches P1,P2] [--spec FILE#slug]...   (body on stdin)
cont restamp ID
cont validate
cont worktree ID [--remove]
cont claim ID --builder NAME
cont move ID STATUS [--reason TEXT]
cont unblock ID
cont note ID TEXT
cont review ID --verdict pass|fail --reviewer NAME [--commit SHA]   (body on stdin)
cont check ID [--stage lane|integration] [--cwd DIR] [--no-record]
cont next [--json]
cont board
cont gate approve NAME
cont phase [NAME]
cont milestone INI-ID
```

Ids: `INI-001`, `EPC-001`, `TSK-0001`, `BUG-0001`, `SPK-0001`. Ticket statuses: `todo`, `in_progress`, `in_review`, `changes_requested`, `integrating`, `verified`, `done`, `blocked`. Phases in order: `setup`, `specs`, `breakdown`, `build`, `release`, `done`.

---

### Task 1: Repository and plugin skeleton

**Files:**
- Create: `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `bin/cont`, `lib/contlib/__init__.py`, `lib/contlib/cli.py`, `tests/helpers.py`, `tests/test_smoke.py`, `.gitignore`

**Interfaces:**
- Produces: `contlib.__version__ = "0.1.0"`; `cli.main(argv: list[str] | None = None) -> int`; `cli.COMMANDS: dict[str, Callable]` (command name to handler); test helpers `make_repo() -> Path` (temp folder, `git init -b main`, one empty commit, local user name and email set), `cont(cwd: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess` (text mode, captures both streams).

- [ ] **Step 1:** `git init -b main` in `/Users/syed/dev/cont`. Add `.gitignore` with `__pycache__/` and `*.pyc`. Commit the existing design doc.
- [ ] **Step 2: Write the failing test**

```python
def test_version(self):
    r = cont(make_repo(), "--version")
    assert r.returncode == 0 and r.stdout.strip() == "cont 0.1.0"

def test_unknown_command_is_usage_error(self):
    assert cont(make_repo(), "frobnicate").returncode == 2
```

- [ ] **Step 3:** Run `python3 -m unittest discover -s tests -v`. Expected: FAIL, launcher not found.
- [ ] **Step 4:** Write `plugin.json` (`name: cont`, `version: 0.1.0`, a one-line description), `marketplace.json` (marketplace `cont-local`, one plugin whose source is this folder), the launcher (executable, `#!/usr/bin/env python3`), and `cli.main` built on `argparse` subparsers.
- [ ] **Step 5:** Run the tests. Expected: PASS. Run `claude plugin validate /Users/syed/dev/cont`. Expected: no errors. If the marketplace file is rejected, fix it to match the validator's message.
- [ ] **Step 6:** Commit: `feat: plugin skeleton and launcher`.

### Task 2: Header format

**Files:**
- Create: `lib/contlib/frontmatter.py`, `tests/test_frontmatter.py`

**Interfaces:**
- Produces: `class HeaderError(Exception)` with attributes `path: str`, `line: int`, `msg: str`; `parse(text: str, path: str = "") -> tuple[dict, str]`; `dump(meta: dict, body: str) -> str`; `TEXT_KEYS = {"title", "blocked_reason"}`.

The format is deliberately small: a block between two `---` lines, one `key: value` per line, split at the first colon-space. Values: all digits is an int; `true` or `false` is a bool; `[a, b]` is a list of strings and `[]` an empty list; `key:` alone is an empty string; anything else is a string. Keys in `TEXT_KEYS` are always strings. Key order is kept. No nesting, no quoting, no multi-line values.

- [ ] **Step 1: Write the failing tests**

```python
SRC = "---\nid: TSK-0001\ndeps: [TSK-0002, BUG-0001]\nreview_round: 2\nmilestone: true\ntitle: 2048: the sequel\nbuilder:\n---\nBody\n"

def test_parse_types(self):
    meta, body = parse(SRC)
    assert meta == {"id": "TSK-0001", "deps": ["TSK-0002", "BUG-0001"], "review_round": 2,
                    "milestone": True, "title": "2048: the sequel", "builder": ""}
    assert body == "Body\n"

def test_round_trip(self):
    assert dump(*parse(SRC)) == SRC

def test_errors_carry_path_and_line(self):
    for bad in ["---\nid TSK\n---\n", "---\nid: A\n", "---\nid: A\n  nested: x\n---\n", "---\nid: A\nid: B\n---\n", "no header\n"]:
        with self.assertRaises(HeaderError) as e:
            parse(bad, path="x.md")
        assert e.exception.path == "x.md" and e.exception.line >= 1
```

- [ ] **Step 2:** Run `python3 -m unittest tests.test_frontmatter -v`. Expected: FAIL, module missing.
- [ ] **Step 3:** Implement `parse` and `dump`.
- [ ] **Step 4:** Run again. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: header parser`.

### Task 3: Project, store and init

**Files:**
- Create: `lib/contlib/store.py`, `tests/test_store.py`
- Modify: `lib/contlib/cli.py` (add `init`), `tests/helpers.py` (add `make_project`)

**Interfaces:**
- Consumes: `frontmatter.parse`, `frontmatter.dump`.
- Produces: `class NotAProject(Exception)`; `@dataclass Project` with `top: Path` (primary checkout), `root: Path`, `board: Path`, `reviews: Path`, `specs: Path`, `main: str`, `meta: dict` (header of `project.md`), `pack: dict`; `find_project(start: Path) -> Project`; `write_atomic(path: Path, text: str) -> None`; `board_lock(project: Project)` (context manager, exclusive); `save_project_meta(project: Project) -> None`; helper `make_project(pack: str = "generic") -> Path`.

Decisions:
- The primary checkout is the parent of `git rev-parse --path-format=absolute --git-common-dir`. Every command acts on that checkout's board, whatever the current folder.
- Marker file `.cont.json` at the top: `{"version": 1, "root": "docs", "main": "<branch at init>"}`.
- `init` creates: `.cont.json`; `.cont/.gitignore` containing `*` (home of ticket worktrees); and under the root: `project.md`, `brief.md`, `pack.json` (copy of the pack manifest), `standards/` (copied from the pack), `specs/decisions/`, `specs/changes/`, `board/initiatives/`, `board/epics/`, `board/tickets/`, `board/BOARD.md`, `reviews/`, `assets/manifest.md`. Empty folders get a `.gitkeep`.
- `project.md` header at init: `pack`, `phase: setup`, `milestone:` (empty), `max_parallel: 3`, `run_limit: 0`, `groups: [base]`.
- `init` exits 1 and writes nothing if the folder is not a git repository, or if any of `.cont.json`, `.cont`, or root-level `project.md`, `brief.md`, `pack.json`, `standards`, `specs`, `board`, `reviews`, `assets` exists.
- `write_atomic` writes a temp file in the same folder, then `os.replace`. `board_lock` uses `fcntl.flock` on `<root>/board/.lock` (the lock file is listed in a `.gitignore` inside `board/` written at init). Every mutating command holds the lock for its whole run.

- [ ] **Step 1: Write the failing tests** — `test_init_creates_skeleton` (every path above exists; header values as listed), `test_init_refuses_when_any_target_exists` (pre-create `docs/board`; exit 1; `.cont.json` absent), `test_init_custom_root` (`--root docs/cont`; files under it; marker records it), `test_init_outside_git_refused`, `test_found_from_subfolder_and_worktree` (`git worktree add`; `find_project` from the worktree and from a subfolder both give the primary `top`), `test_project_path_with_spaces`, `test_write_atomic_keeps_old_file_on_failure` (patch `os.replace` to raise; original content intact, no temp file left), `test_lock_blocks_second_holder` (a thread holding the lock delays a second acquire until release).
- [ ] **Step 2:** Run `python3 -m unittest tests.test_store -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `store.py` and the `init` command. `init` reads the pack from `<plugin>/packs/NAME`, found relative to the launcher's own location. Until Task 4 lands, use a stub `packs/generic/pack.json` holding only `{"name": "generic"}` and an empty `packs/generic/standards/`.
- [ ] **Step 4:** Run again. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: project discovery, atomic store, init`.

### Task 4: Pack manifest and doctor

**Files:**
- Create: `lib/contlib/pack.py`, `lib/contlib/doctor.py`, `tests/test_pack.py`, `tests/test_doctor.py`
- Modify: `lib/contlib/cli.py` (add `doctor`), `packs/generic/pack.json`

**Interfaces:**
- Produces: `class PackError(Exception)`; `load_pack(path: Path) -> dict`; `run_doctor(project: Project) -> dict`.

Manifest keys, all required: `name` (str); `specs` (list of `{file, template}`); `lanes` (object, lane name to `{limit}`, 0 means no limit); `integration_lane` (lane name or null); `gates` (object, lane name to list of `{name, cmd, timeout}`, timeout in seconds); `integration_gates` (same list shape); `milestones` (list of str); `prerequisites` (list of `{name, group, check, install, source, size, manual}`; `install` and `manual` may be null); `standards` (list of paths); `review_checklist` (path); `release` (path). `load_pack` raises `PackError` for a missing key, a `gates` or `integration_lane` entry naming an unknown lane, or a timeout that is not a positive int.

Doctor: for each prerequisite whose `group` is in the project's `groups`, run `check` through `/bin/sh -c` with a 30 second limit. Exit status 0 is `present`. Otherwise `missing` if `install` is set, else `manual`. `--json` prints `{"ok": bool, "items": [{"name", "group", "state", "install", "source", "size", "manual"}]}`; plain output is one line per item. Exit 0 only if every item is `present`. Doctor never installs anything.

- [ ] **Step 1: Write the failing tests** — `test_load_rejects_missing_key`, `test_load_rejects_unknown_lane_in_gates`, `test_doctor_states` (project `pack.json` edited to hold: check `true`; check `false` with an install; check `false` with install null and a manual note; one item in group `ios` that must be ignored. Assert states `present`, `missing`, `manual`, three items, exit 1), `test_doctor_all_present_exits_zero`, `test_doctor_check_timeout_counts_as_not_present`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. Fill `packs/generic/pack.json`: specs `PRODUCT.md` and `TECH.md`; lanes `{"code": {"limit": 0}}`; `integration_lane` null; `gates` `{"code": []}`; `integration_gates` `[]`; milestones `["mvp", "release"]`; one prerequisite (`git`, group `base`, check `git --version`); the three file references pointing at files that Task 10 writes.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: pack manifest and doctor`.

### Task 5: Items, spec references, validate

**Files:**
- Create: `lib/contlib/items.py`, `tests/test_items.py`
- Modify: `lib/contlib/store.py` (add item load and save), `lib/contlib/cli.py` (add `new`, `restamp`, `validate`), `tests/helpers.py` (add `add_ticket`)

**Interfaces:**
- Produces: `@dataclass Item` with `id: str`, `kind: str`, `meta: dict`, `body: str`, `path: Path`; `store.load_items(project) -> dict[str, Item]`; `store.save_item(project, item) -> None`; `store.next_id(project, kind: str) -> str`; `items.section_hash(spec_text: str, slug: str) -> str | None`; `items.validate(project) -> list[tuple[str, str, str]]` (code, id, message); helper `add_ticket(top: Path, title: str = "T", lane: str = "code", deps: str = "", touches: str = "", kind: str = "task") -> str` which creates a spec file, an initiative and an epic on first use and returns the new ticket id.

Decisions:
- File name: `<ID>-<slug>.md` in the folder for its kind; slug is the lowercased title with every run of other characters turned into one hyphen, cut at 40 characters.
- Ticket header keys, in order: `id`, `type`, `title`, `epic`, `status`, `lane`, `deps`, `touches`, `spec_refs`, `review_round`, `builder`, `claimed_at`, `blocked_from`, `blocked_reason`. New tickets: `status: todo`, `review_round: 0`.
- Epic header: `id`, `type`, `title`, `initiative`. Initiative header: `id`, `type`, `title`, `milestone`, `order`. Their status is never stored.
- Ticket body is taken from stdin; if empty, the pack's ticket template is used. It ends with a `## Log` heading.
- `touches` entries are path prefixes with no wildcards.
- A spec reference is stored as `FILE#slug@hash8`. The slug is the heading text lowercased, spaces to hyphens, other punctuation dropped. `hash8` is the first 8 hex characters of the SHA-1 of the section, from its heading line up to the next heading of the same or a higher level. `new` is refused if the file or heading is missing. `restamp` recomputes the hashes of one ticket.
- A `task` needs at least one spec reference. A `bug` or `spike` may have none.
- `validate` codes: `bad-header`, `duplicate-id`, `bad-status`, `unknown-parent`, `unknown-dep`, `dep-cycle`, `unknown-lane`, `no-spec-ref`, `missing-spec-section`, `stale-spec-ref`. One line per finding: code, id, message. Exit 1 if there is any.
- A file whose header cannot be parsed makes every command except `validate` exit 2 with the path and line on stderr. No file is rewritten.

- [ ] **Step 1: Write the failing tests** — `test_ids_increment_per_kind`, `test_new_task_requires_parent_lane_and_spec` (each missing one exits 2 or 1 as the contract says), `test_spec_ref_gets_hash` (reference stored with 8 hex characters after the at-sign), `test_new_refused_for_missing_heading`, `test_validate_clean_board_exits_zero`, `test_validate_reports_each_code` (build one broken board per code by writing files directly; assert the code and the id appear), `test_stale_spec_ref_after_spec_edit_then_restamp_clears_it`, `test_dep_cycle_found` (A needs B, B needs A), `test_damaged_header_reported_and_untouched` (truncate a ticket header; `cont status` exits 2, stderr holds the file name and a line number, file bytes unchanged).
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: items, spec references, validate`.

### Task 6: Gate runner

**Files:**
- Create: `lib/contlib/checks.py`, `tests/test_checks.py`
- Modify: `lib/contlib/cli.py` (add `check`), `tests/helpers.py` (add `set_gates(top: Path, lane: str, gates: list[dict]) -> None`, which edits the project's `pack.json`, and `set_status(top: Path, ticket_id: str, status: str) -> None`, which rewrites a ticket header directly so tests can reach a status before Task 7 exists)

**Interfaces:**
- Produces: `run_checks(project, item, stage: str, cwd: Path, record: bool) -> dict`; `load_check_record(project, ticket_id: str, round_no: int, stage: str) -> dict | None`.

Decisions:
- Gates for stage `lane` are `pack["gates"][ticket lane]`; for `integration` they are `pack["integration_gates"]`. An empty list is refused with `refused: no gates defined`: a check that ran nothing must never read as a pass.
- Each gate runs through `/bin/sh -c` in `cwd`, in its own process group, output streamed straight to `<root>/reviews/<ID>/logs/round-<N>-<stage>-<name>.log`. On time-out the whole group is killed and the exit value is recorded as 124. All gates run even after one fails.
- Record file `<root>/reviews/<ID>/round-<N>.<stage>.checks.json`: `{"ticket", "round", "stage", "commit", "ok", "ran_at", "results": [{"name", "cmd", "exit", "seconds", "log"}]}`. `commit` is `git rev-parse HEAD` in `cwd`. `N` is the ticket's `review_round`.
- A recorded check needs status `in_review` (stage `lane`) or `integrating` (stage `integration`). `--no-record` runs in any status, writes nothing under `reviews/`, and is what a builder uses before handing over.
- Exit 0 if every gate exited 0, else 1.

- [ ] **Step 1: Write the failing tests** — `test_all_pass_records_ok_true`, `test_one_failure_records_ok_false_and_runs_the_rest`, `test_empty_gates_refused`, `test_timeout_kills_process_group` (gate `sh -c "sleep 30 & sleep 30"` with timeout 1: returns in under 5 seconds, exit recorded 124, no `sleep` child of the test left alive), `test_large_output_goes_to_log` (gate prints 20 MB; log file is that size; record holds only the path), `test_commit_recorded`, `test_cwd_with_spaces`, `test_recorded_check_refused_in_wrong_status`, `test_no_record_writes_nothing`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement with `subprocess.Popen(..., start_new_session=True)` and `os.killpg`.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: gate runner with recorded results`.

### Task 7: Transitions, reviews, worktrees

**Files:**
- Create: `lib/contlib/rules.py`, `lib/contlib/gitops.py`, `tests/test_rules.py`
- Modify: `lib/contlib/cli.py` (add `claim`, `move`, `unblock`, `note`, `review`, `worktree`)

**Interfaces:**
- Consumes: `load_check_record`, `store` functions, `Item`.
- Produces: `class Refused(Exception)`; `rules.claim(project, items, ticket_id, builder) -> None`; `rules.move(project, items, ticket_id, to: str, reason: str | None) -> None`; `rules.unblock(...)`; `rules.record_review(project, item, verdict, reviewer, commit, body) -> Path`; `gitops.is_ancestor(top: Path, a: str, b: str) -> bool`; `gitops.branch_exists(top, name) -> bool`; `gitops.ensure_worktree(project, ticket_id) -> Path`; `gitops.remove_worktree(project, ticket_id) -> None`.

The rules, complete:
- `claim`: from `todo` only, and only when every dependency is `done`. Sets `status: in_progress`, `builder`, `claimed_at` (UTC, ISO form). Also allowed on a ticket already `in_progress` or `changes_requested` to hand it to a new builder.
- `in_progress` to `in_review`: adds 1 to `review_round`. Refused when `review_round` is already 3, with `refused: 3 review rounds used; block the ticket`.
- `review`: only in `in_review`. Writes `<root>/reviews/<ID>/round-<N>.md` with header `ticket`, `round`, `verdict`, `reviewer`, `commit`, then the body from stdin. Refused if the reviewer equals the ticket's builder, if the body is empty, or if the round file already exists.
- `in_review` to `changes_requested`: needs a round-N review with verdict `fail`, or a round-N lane check record with `ok` false.
- Forward from `in_review`: needs a round-N review with verdict `pass` and a round-N lane check record with `ok` true. The target must be `integrating` when the pack has an integration lane and the ticket is in another lane; otherwise `verified`. The wrong target is refused.
- `integrating` to `verified`: needs a round-N integration check record with `ok` true whose `commit` has the main branch as an ancestor.
- `integrating` to `changes_requested`: needs a round-N integration check record with `ok` false.
- `changes_requested` to `in_progress`: always allowed.
- `verified` to `done`: branch `cont/<ID>` exists and is an ancestor of the main branch.
- Any status except `done` to `blocked`: `--reason` is required (exit 2 without it). Stores `blocked_from` and `blocked_reason`. `unblock` restores `blocked_from` and clears both.
- Anything else is refused, naming the allowed targets.
- `note` appends `- <UTC time> <text>` under `## Log`.
- `worktree ID` prints the path `<top>/.cont/worktrees/<ID>`, creating it on branch `cont/<ID>` from the main branch if needed, or attaching the existing branch. `--remove` removes the worktree and keeps the branch.

- [ ] **Step 1: Write the failing tests** — `test_claim_needs_deps_done`, `test_claim_sets_builder_and_time`, `test_submit_increments_round`, `test_forward_needs_pass_review_and_ok_checks` (neither: 1; review only: 1; both: 0 and status `verified`), `test_reviewer_must_differ_from_builder`, `test_fail_review_allows_only_changes_requested`, `test_failed_check_alone_allows_changes_requested`, `test_fourth_round_refused`, `test_integration_lane_forces_integrating` (pack given `integration_lane: editor`; from `in_review`, `verified` is refused and `integrating` accepted; then `verified` needs the integration record and a commit that contains main), `test_done_needs_merged_branch`, `test_block_needs_reason_and_unblock_restores`, `test_review_round_file_never_overwritten`, `test_unknown_transition_lists_allowed_targets`, `test_parallel_notes_all_land` (two processes, 20 `cont note` calls each, run together; the log holds 40 lines), `test_worktree_created_then_reused`, `test_worktree_remove_keeps_branch`.

```python
def test_fourth_round_refused(self):
    top = make_project(); tid = add_ticket(top)
    set_gates(top, "code", [{"name": "ok", "cmd": "true", "timeout": 5}])
    cont(top, "claim", tid, "--builder", "b1")
    for n in (1, 2, 3):
        assert cont(top, "move", tid, "in_review").returncode == 0
        cont(top, "review", tid, "--verdict", "fail", "--reviewer", "r1", stdin="finding")
        cont(top, "move", tid, "changes_requested"); cont(top, "move", tid, "in_progress")
    r = cont(top, "move", tid, "in_review")
    assert r.returncode == 1 and "3 review rounds used" in r.stderr
```

(`set_gates` comes from Task 6.)

- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. Keep the transition table as one data structure in `rules.py`; each guard is a small function.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: ticket transitions, review records, worktrees`.

### Task 8: Ready set, status, board, gates, phases

**Files:**
- Create: `lib/contlib/ready.py`, `lib/contlib/board.py`, `tests/test_ready.py`, `tests/test_board.py`
- Modify: `lib/contlib/cli.py` (add `next`, `status`, `board`, `gate`, `phase`, `milestone`)

**Interfaces:**
- Produces: `ready.next_tickets(project, items) -> list[Item]`; `ready.overlaps(a: list[str], b: list[str]) -> bool`; `board.derived_status(item, items) -> str`; `board.render(project, items) -> str`; `board.summary(project, items) -> dict`.

Decisions:
- `overlaps`: true when any path in one list equals, or is a parent folder of, any path in the other, compared by whole path parts (`src/a` does not overlap `src/ab`).
- Candidates: status `todo`, all dependencies `done`, and, when the project has a current milestone, belonging to it. Ordered by initiative `order`, then id.
- Busy tickets: `in_progress`, `in_review`, `changes_requested` count toward `max_parallel` and their lane's limit; `integrating` counts toward the integration lane's limit only. All four hold their `touches`.
- Walk the candidates in order; take one unless it would pass `max_parallel`, pass its lane limit, or overlap a busy or already taken ticket.
- `next` prints `ID lane title` per line, or with `--json` a list of `{"id", "lane", "title", "touches"}`. Nothing ready is exit 0 with no output.
- `status --json`: `{"top", "root", "pack", "phase", "milestone", "milestone_complete", "gates", "counts", "active": [{"id", "status", "builder", "claimed_at"}], "blocked": [{"id", "reason"}]}`.
- Derived status of an epic or initiative: `done` if all children are done; `todo` if all are todo; otherwise `in_progress`.
- `BOARD.md` is rewritten after every command that changes the board. It shows phase, milestone, counts, then initiative, epic, ticket as a nested list with status.
- `gate approve NAME` writes `gate_<name>: <date>` to `project.md`. Names: `specs`, `board`, `release`, or `milestone-<INI-ID>`.
- `phase NAME` guards: `breakdown` needs `gate_specs`; `build` needs `gate_board` and a clean `validate`; `release` needs a gate for every initiative with `milestone: true`; `done` needs `gate_release`. Phases only move forward one step, except `specs` and `breakdown`, which may be re-entered from `build` for a spec change or a re-plan.
- `milestone INI-ID` sets the current milestone. Refused if the current one has a ticket that is not `done` or has no gate.

- [ ] **Step 1: Write the failing tests** — `test_overlap_is_by_path_parts`, `test_next_skips_unmet_deps`, `test_next_respects_max_parallel` (5 free tickets, cap 3: three returned; with one already `in_progress`: two), `test_next_respects_lane_limit`, `test_next_never_returns_overlapping_pair`, `test_next_holds_touches_of_busy_tickets`, `test_integrating_counts_only_against_integration_lane`, `test_next_limited_to_current_milestone`, `test_next_on_cyclic_board_returns_and_exits`, `test_status_json_shape`, `test_board_rewritten_after_move`, `test_epic_status_derived`, `test_phase_guards` (each refused without its gate, accepted with it), `test_milestone_switch_needs_gate`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the whole suite: `python3 -m unittest discover -s tests -v`. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: ready set, status, board, gates, phases`.

### Task 9: Guard hook

**Files:**
- Create: `hooks/hooks.json`, `hooks/guard_board.py`, `tests/test_guard.py`

**Interfaces:**
- Produces: a `PreToolUse` hook, matcher `Edit|Write|MultiEdit|NotebookEdit`, that runs `python3` on `guard_board.py` located through the plugin root variable (CLAUDE_PLUGIN_ROOT, dollar-brace form, in the command string).

Behaviour: read the hook JSON from stdin. Take the target from `tool_input.file_path`, else `tool_input.notebook_path`; resolve it against the payload's `cwd`. Walk up from the target to the nearest `.cont.json` and read `root`. If the target is inside `<root>/board/` or `<root>/reviews/` of that checkout (a worktree's copy counts), print to stderr `The board and reviews folders are written only by the cont script. Use cont move, cont note or cont review.` and exit 2. In every other case, including unreadable input and no project, exit 0 with no output, so a fault in the guard can never block ordinary edits.

- [ ] **Step 1: Write the failing tests** — run the script as a subprocess with a JSON payload: `test_board_path_denied`, `test_reviews_path_denied`, `test_relative_path_resolved_against_cwd`, `test_worktree_copy_denied`, `test_other_project_file_allowed`, `test_outside_any_project_allowed`, `test_garbage_input_allowed`, `test_custom_root_respected`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. The script imports nothing from `contlib`; it must start fast and stand alone.
- [ ] **Step 4:** Run. Expected: PASS. Run `claude plugin validate /Users/syed/dev/cont`. Expected: no errors.
- [ ] **Step 5:** Commit: `feat: guard hook for board and reviews`.

### Task 10: Generic pack content and agents

**Files:**
- Create: `packs/generic/templates/PRODUCT.md`, `packs/generic/templates/TECH.md`, `packs/generic/templates/ticket.md`, `packs/generic/templates/review.md`, `packs/generic/standards/general.md`, `packs/generic/review-checklist.md`, `packs/generic/release.md`, `agents/spec-writer.md`, `agents/planner.md`, `agents/builder.md`, `agents/reviewer.md`, `tests/test_pack_generic.py`

**Interfaces:**
- Consumes: the command contract; `load_pack`; `frontmatter.parse`.
- Produces: agent types `cont:spec-writer`, `cont:planner`, `cont:builder`, `cont:reviewer`. The review body format that `cont-ticket` relies on.

Content each file must carry:
- `PRODUCT.md` template headings: Purpose, Users, Scope, Out of scope, Features (one sub-heading each, so tickets can point at them), Success measures, Open questions. `TECH.md`: Architecture, Project layout, Data, Interfaces, Test approach, Build and run commands, Risks.
- `ticket.md`: headings Description, Acceptance (a checklist where every line can be checked by running something), Log.
- `review.md`: Verdict line; Findings, one per line as `path:line | severity | what is wrong`, severity one of `blocker`, `major`, `minor`; Commands run with their results; for round 2 and later, a line per earlier finding saying fixed or not. Rule stated in the template: `pass` only with no blocker and no major finding.
- `general.md`: naming, small focused files, no dead code, errors handled where they can be acted on, tests with every behaviour change, no secrets in the repository, commit message form.
- `review-checklist.md`: matches the spec sections named in the ticket; every acceptance line checked by running it; standards followed; tests cover the change and fail without it; nothing outside the ticket's `touches`; no board or review file edited.
- `builder.md`: tools left at default. Told: work only in the worktree path given; read the ticket, its spec sections and the standards first; write a failing test first where the stack allows; run `cont check ID --no-record` and fix until it passes; commit on the ticket branch; never edit the board or reviews folders; never push; if the spec is wrong or silent, stop and report it instead of guessing; final report is short: what changed, commit id, anything not done.
- `reviewer.md`: `tools: [Read, Grep, Glob, Bash]`. Told: you get the ticket, spec sections, standards, checklist and a diff, not the builder's account; run `cont check ID --cwd PATH` and each acceptance line yourself; write the review with `cont review` in the template's format; in later rounds confirm each earlier finding and look for breakage from the fixes; never fix code yourself.
- `spec-writer.md`: drafts the pack's spec files from `brief.md` and the templates; lists open questions for the owner at the top of its report instead of inventing answers; says plainly when the brief asks for something the pipeline cannot deliver.
- `planner.md`: turns approved specs into initiatives, epics and tickets with `cont new`; every task points at spec sections; sets `deps`, `lane` and `touches`; keeps tickets small enough for one builder session; marks milestone initiatives; finishes by running `cont validate` until clean.

- [ ] **Step 1: Write the failing tests** — `test_generic_pack_loads`, `test_every_file_the_manifest_names_exists`, `test_agents_have_name_and_description`, `test_reviewer_has_no_edit_or_write_tool`, `test_no_agent_sets_model`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Write the files. Use the superpowers:writing-skills skill for the agent prompts.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: generic pack and agent definitions`.

### Task 11: Skills and shim

**Files:**
- Create: `skills/cont/SKILL.md`, `skills/cont-specs/SKILL.md`, `skills/cont-breakdown/SKILL.md`, `skills/cont-ticket/SKILL.md`, `shim/cont/SKILL.md`, `tests/test_skills.py`

**Interfaces:**
- Consumes: the command contract, the four agent types, the review format.

Every skill calls the script by its full path through the plugin root variable, which Claude Code expands in skill text. Content each must carry:

- `cont` (entry point). Run `cont status --json`. No project: ask for the brief and the pack, `git init` if needed, `cont init`, save the brief, commit. Then, at the start of every phase, run `cont doctor`; show missing items with source and size; install only after the owner says yes; give manual steps to the owner and wait. Phase `setup`: for the generic pack, propose gate commands from what is in the repository, write them to the project's `pack.json` once the owner confirms, move to `specs`. `specs`: follow `cont-specs`. `breakdown`: follow `cont-breakdown`. `build`: follow `cont-ticket` in a loop. Owner approvals are recorded with `cont gate approve` only after the owner says yes in chat. Stop reasons, exactly as spec section 10. On stopping, print phase, counts, and the one thing needed from the owner. If agents are being stopped by permission prompts, say so and stop; never change permission settings. Commit the board and reviews folders on the main branch after each change of ticket status.
- `cont-specs`. Spawn `cont:spec-writer`. Put its open questions to the owner one at a time. Revise until the owner approves. Record the gate. A later change to an approved spec goes through a file in `specs/changes/`: product behaviour needs the owner; technical design may be decided by the orchestrator and recorded in `specs/decisions/`, then listed for the owner at the next gate.
- `cont-breakdown`. Spawn `cont:planner`. Show the owner the board summary and wait for approval. Re-plan after a milestone or a spec change: only tickets still `todo` are revised, `cont restamp` is run on them, and the owner approves a summary of the changes.
- `cont-ticket`. The loop from spec section 11 with exact commands. On session start, every ticket listed under `active` is a stale claim: look at its branch and log, then hand it to a fresh agent with `cont claim`. For each ticket from `cont next --json`: `cont worktree ID`, `cont claim`, spawn `cont:builder` in the background with the worktree path. On its report: `cont move ID in_review`, spawn `cont:reviewer` with the ticket, spec sections, standards, checklist and `git diff main...cont/ID`. On verdict `fail`: `changes_requested`, then `in_progress`, findings back to the builder. On `pass`: move forward; with an integration lane, wait for that lane, merge the main branch into the ticket branch, run `cont check ID --stage integration`, then `verified`. Merge with `git merge --no-ff cont/ID` in the primary checkout, `cont move ID done`, `cont worktree ID --remove`. A refused third re-submit means `cont move ID blocked --reason`. Spikes: output is a findings file under `specs/decisions/` plus proposed tickets. Never push. Count finished tickets against `run_limit` when it is above 0. Keep spawning while `cont next` returns tickets and slots are free.
- `shim/cont/SKILL.md`: name `cont`; body is one instruction to invoke the `cont:cont` skill with the same arguments.

- [ ] **Step 1: Write the failing tests** — `test_each_skill_has_name_and_description`, `test_every_cont_command_named_in_skills_and_agents_exists` (scan the Markdown for `cont <word>` inside code spans and blocks; every word is a key of `cli.COMMANDS`), `test_ticket_skill_names_every_status`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Write the skills with the superpowers:writing-skills skill.
- [ ] **Step 4:** Run the whole suite. Expected: PASS.
- [ ] **Step 5:** Commit: `feat: skills and shim`.

### Task 12: End-to-end test, live dry run, install

**Files:**
- Create: `tests/test_e2e.py`, `README.md`

- [ ] **Step 1: Write the end-to-end test** `test_three_tickets_full_cycle`: in a temp project with one passing gate, create three tickets where the third depends on the first; drive them through the command line only. Ticket 1 goes fail, fix, pass; the others pass first time. Each is merged on a real `cont/<ID>` branch. Assert: `next` never offers ticket 3 before ticket 1 is `done`; each ticket folder under `reviews/` holds its round files and check records; `validate` is clean; `status --json` shows 3 done; `BOARD.md` shows the epic as done.
- [ ] **Step 2:** Run the whole suite. Expected: PASS. Fix any contract mismatch this exposes.
- [ ] **Step 3:** Write `README.md`: what the kit is, how to load it (`claude --plugin-dir`), the phases, the commands, how to add a pack.
- [ ] **Step 4:** Commit: `test: end-to-end lifecycle; docs: readme`.
- [ ] **Step 5: Live dry run (needs the owner).** The owner makes an empty folder `/Users/syed/dev/cont-dryrun`, starts `claude --plugin-dir /Users/syed/dev/cont` in it, in auto mode, and types `/cont:cont`. Brief to give: a command-line word counter in Python that counts lines, words and characters of the files named, with tests. Approve the specs and the board when asked.
- [ ] **Step 6: Check the dry run.** At least three tickets reach `done`. Each has a `round-N.md` by a reviewer other than its builder and a check record with `ok` true. Builders and reviewers showed in the agent panel. Asking the session to edit a ticket file directly is blocked by the hook, with the guard's message. Once, the owner closes the session while a ticket is `in_progress`, starts again, types `/cont:cont`, and the ticket is picked up and finished rather than restarted.
- [ ] **Step 7:** Fix what the dry run shows (skill wording, the real field names in the hook payload, worktree handling). Re-run the affected part. Commit.
- [ ] **Step 8: Install (needs the owner's yes for each).** Add the local marketplace and install the plugin so it loads in every session. Copy `shim/cont` to `~/.claude/skills/cont` so bare `/cont` works. Confirm `/cont` starts the entry skill in a fresh session.

## Next plan (not part of this one)

Plan 2, the `unity` pack and the Unity smoke test, covers: prerequisite groups and installs (git-lfs, Unity Hub, editor, Blender), the owner's Unity sign-in, lanes with `editor` as the integration lane, editor scripts for headless scene building, tests and builds, GDD and TDD templates, C# standards, the asset manifest and providers, and the smoke test from spec section 15.

One design point to settle when writing it: the spec says Unity work happens in the main checkout. That would move the board to a ticket's branch each time Unity checks a ticket. The fix proposed for plan 2 is a second, long-lived checkout used only by the Unity editor, so the board on the main branch never moves. It costs one extra project import, once.

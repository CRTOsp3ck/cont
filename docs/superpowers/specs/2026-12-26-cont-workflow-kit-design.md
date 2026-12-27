# cont — autonomous ticket-driven workflow kit for Claude Code

The build of plan 1 changed parts of this design: where this text and section 18 differ, section 18 is right.

Design, 2026-12-26. Status: **draft, awaiting approval**.

Items marked **[call]** are decisions made by the author of this document, not by the owner. They are open to change at review.

## 1. Intent

The owner wants to hand Claude Code a short brief and have it carry a project from that brief to a finished product, with agents doing the work and the owner stepping in only at set points.

One command, `/cont`, picks the project up from wherever it stopped. Nothing lives in the conversation: all state is in files in the project, so a new session, a crash, or a context reset loses nothing.

The first real use is a pilot: a Unity game built from start to finish through this workflow and released for sale. The pilot exists to **ship a game that earns money**, not only to prove the kit. That fact shapes the design: quality gates, asset licences and human playtests are part of the workflow, not extras.

The kit must not be Unity-only. The same loop has to serve web work, Unreal, robotics and other stacks later.

## 2. Goals

1. `/cont` resumes any project from files on disk, with no reliance on chat history.
2. Brief → specs (looped until the owner approves) → work breakdown (initiative → epic → task / bug / spike) → build.
3. Specs are the source of truth. Tickets point at spec sections. Work that disagrees with a spec stops and raises a change request.
4. Agents run in parallel where it is safe and in a queue where it is not. The owner can watch them in the Claude Code agent panel.
5. Every ticket is built by one agent and reviewed by a different, fresh agent. Findings go back to the builder; the reviewer checks the fixes. No ticket reaches `done` without a recorded passing review.
6. Agents follow written coding standards for the stack. Formatters, linters and tests are hard gates, run by machine, not by opinion.
7. Missing tools on the machine are found and installed as the first step of the workflow, with the owner's consent.
8. The core is stack-neutral. Everything stack-specific lives in a **pack**.
9. In the build phase, `/cont` keeps working for hours without the owner. It stops only for the reasons listed in section 10.

## 3. Non-goals (v1)

- Packs other than `unity` and a minimal `generic`. Web, Unreal and robotics packs come later; the pack format must make them cheap to add.
- Running outside Claude Code (no external daemon, no Agent SDK runner, no CI service).
- An external tracker (Linear, Jira). Markdown in the repo is the board.
- A custom dashboard. The Claude Code agent panel, `/tasks`, and the generated `BOARD.md` are the monitoring surface.
- Tamper-proofing. The guards stop drift and skipped steps by well-meaning agents; they do not defend against an agent that rewrites state through the shell on purpose.
- Publishing to a store. The kit prepares the release; the owner submits it.
- Bringing an existing codebase under the workflow with specs written to match code that already exists. v1 can be added to an existing repository (section 8) but treats the job as new work from a brief.

## 4. Anti-goals

Things that would make this a failure even if it runs:

- A ticket marked done that was never independently reviewed, or whose gates never ran.
- The workflow declaring a game "commercial ready" on an agent's own judgement. Fun, feel and look are judged by the owner at milestone gates.
- Shipping an asset with no licence record, or one whose licence forbids commercial use.
- Spending money (paid generation APIs) or installing software without the owner's yes.
- A board that needs the conversation to make sense of it.
- Parallel agents corrupting each other's work (merge wrecks in scenes, two Unity editors on one project).

## 5. Constraints found during design

- **Command name.** A plugin skill is invoked as `/plugin:skill`, so the plugin gives `/cont:cont`. The bare `/cont` the owner asked for needs a thin personal skill at `~/.claude/skills/cont/SKILL.md` that hands straight over to the plugin skill. **[call]** Ship that shim and have `cont` setup offer to install it.
- **Subagents** may spawn subagents up to three levels deep. Plugins can ship agent types in `agents/*.md` (namespaced `cont:<name>`), with `tools`, `model`, `isolation: worktree` and other fields. Plugin agents cannot set their own hooks or permission mode.
- **Hooks.** A plugin `PreToolUse` hook can block a tool call (exit code 2, or a JSON deny decision). `${CLAUDE_PLUGIN_ROOT}` resolves in hook commands and in skill and agent text, but is not exported to Bash-tool commands.
- **Local install.** `claude --plugin-dir` for a single session; a local marketplace plus `claude plugin install` for a lasting install.
- **Unity** keeps one editor per project folder (lock file). A second checkout of the project needs its own multi-gigabyte `Library` import. So Unity-bound work cannot fan out cheaply.
- **Unity files.** Scenes, prefabs, materials and `.meta` files are YAML text when the project uses Force Text serialisation, but they are tied together by GUIDs and file IDs that are easy to break by hand. Meshes, textures and audio are binary.
- **Asset creation.** The model cannot produce meshes, textures or audio directly. It can write programs that produce them (Blender Python, shader code, audio synthesis), or call outside generation services.
- **This machine today:** Homebrew, git, gh, Node 24, Python 3.14, .NET SDK and ffmpeg are present. Unity Hub, a Unity Editor, Blender and git-lfs are not. Apple Silicon, about 526 GB free.
- **Accounts.** Unity sign-in and licence activation, and later store accounts, can only be done by the owner.
- **Permissions.** Background agents cannot answer permission prompts, and plugin agents cannot set their own permission mode. Unattended parallel work therefore depends on the mode the owner starts the session in.

## 6. Approaches considered

| | A. Skills + markdown only | B. Skills + markdown + state script | C. Workflow-tool scripts |
|---|---|---|---|
| How | `/cont` reads the board and edits it directly | One file per ticket; a small script computes what is ready and refuses invalid status changes | Each phase is a fixed orchestration script |
| For | Least to build | Board stays valid; "done" is impossible without a review record; parallel rules are explicit | Built-in resume and fan-out |
| Against | Agents drift, skip gates and damage the board over long runs | More to build first | Heavy on tokens, needs opt-in each run, rigid |

**Chosen by the owner: B.** Dropped before the table: an outside runner (the owner wants everything inside Claude Code) and an external tracker as the board (the owner wants markdown in the project).

## 7. Shape of the kit

A Claude Code plugin named `cont`, developed at `~/dev/cont`. **[call]** on the name and location.

```
cont/
  .claude-plugin/plugin.json
  skills/
    cont/            the /cont:cont entry point: read state, run the next step
    cont-specs/      how to draft and revise specs with the owner
    cont-breakdown/  how to turn approved specs into initiatives, epics, tickets
    cont-ticket/     the build → review → fix → re-verify cycle
  agents/
    spec-writer.md   planner.md   builder.md   reviewer.md
  hooks/hooks.json   guard on the board folder
  bin/cont           the state script
  packs/
    generic/         unity/
  shim/cont/SKILL.md the personal skill that gives bare /cont
```

Three layers, each with one job:

1. **State script (`bin/cont`)** — the only thing that writes the board. Knows nothing about Unity or any stack.
2. **Skills and agents** — the orchestration: what to do at each phase and who does it.
3. **Packs** — everything stack-specific: prerequisites, spec templates, standards, gate commands, lanes.

## 8. What lives in a project

```
docs/
  project.md            pack, current phase, gate approvals (with dates)
  brief.md              the owner's brief, as given
  specs/                source of truth. Names come from the pack (unity: GDD.md, TDD.md)
    decisions/          dated decision records
    changes/            spec change requests
  standards/            coding standards, copied from the pack; the project may amend them
  board/                written only by the state script
    BOARD.md            generated overview
    initiatives/  epics/  tickets/
  reviews/<ticket-id>/  round-1.md, round-2.md ... one file per review round
  assets/manifest.md    provenance and licence for every non-code asset
```

**[call]** The root folder is `docs/` by default and can be set at `init`. `init` only adds files; it refuses to run if any path it would create already exists. That makes the kit safe to add to an existing repository.

A ticket is one markdown file. Its header holds: id, type (`task` | `bug` | `spike`), title, parent epic, status, dependencies, lane, the paths it expects to touch, spec references, and review round count. Its body holds the description and an acceptance checklist that can be checked by running something.

Initiatives and epics are files of the same kind with children instead of acceptance checks. Their status is worked out from their children, never set by hand.

## 9. The state script

Zero dependencies. **[call]** Python 3, standard library only, because Python is present on nearly every dev and robotics machine.

Commands (names may change in the plan):

- `init` — create the `docs/` skeleton for a chosen pack.
- `doctor` — run the pack's prerequisite checks; report what is present, missing, and manual.
- `status` — phase, open gates, counts by status, stale claims.
- `next` — the set of tickets that can start now.
- `claim <id>`, `move <id> <status>`, `note <id>` — the only ways to change a ticket.
- `check <id>` — run the pack's gate commands for the ticket's current stage, with per-command time limits from the pack, and record each command, its exit code and its log path against the current round.
- `new <type>` — create a ticket, epic or initiative with the next id.
- `gate <name> approve` — record an owner approval. Only the orchestrating session calls this, and only after the owner says yes in chat.
- `board` — regenerate `BOARD.md`.
- `validate` — schema, dependency cycles, dangling references, tickets with no spec reference.

**Ticket states**

```
todo → in_progress → in_review → integrating → verified → done
            ↑             ↓            ↓
            └──── changes_requested ←──┘
any state → blocked (with a reason) → back to where it was
```

"Ready" is not a stored state; it is computed. `integrating` is used only when the pack names an integration lane (section 12); otherwise a ticket goes from `in_review` straight to `verified`.

**Rules the script enforces**

- A ticket can start only when all its dependencies are `done`.
- Leaving `in_review` forwards needs a review file for the current round with verdict `pass`, written by an agent other than the builder, and a `check` record for that round in which every gate command for the ticket's lane exited zero. **[call]** The script runs the gate commands itself; a reviewer saying they passed does not count.
- `integrating → verified` needs a `check` record in which every integration gate exited zero, taken with the branch up to date with the main branch.
- A ticket in `integrating` counts against the integration lane's limit.
- `verified → done` happens when the ticket's branch is merged.
- A fourth review round is refused; the ticket goes to `blocked` for the owner. **[call]** three rounds.
- `next` never returns two tickets whose declared paths overlap, never exceeds a lane's limit, and never exceeds the overall cap. **[call]** overall cap of 3 builders at once, set in `project.md`.

**Guard.** A plugin `PreToolUse` hook denies Edit and Write calls on `docs/board/**`, with a message pointing at the script. The script writes files itself, so it is not affected.

## 10. Phases

`/cont` reads `docs/project.md`, works out the phase, and does the next thing. In a folder with no `docs/project.md` it starts at phase 0.

| # | Phase | What happens | Ends when |
|---|---|---|---|
| 0 | Setup | Ask for the brief and the pack. `init`, `git init` if needed, then `doctor`. List each missing tool with its source and size and install after the owner's yes. Walk the owner through manual steps (Unity sign-in and licence). | `doctor` is clean for the prerequisite groups known so far |
| 1 | Specs | `spec-writer` drafts the pack's spec documents from the brief, asking the owner questions as needed. Owner reads, comments, repeats. | **Owner approves specs** |
| 2 | Breakdown | `planner` turns the specs into initiatives → epics → tickets with dependencies, lanes, touched paths and acceptance checks. `validate` must pass. | **Owner approves the board** **[call]** on this gate |
| 3 | Build | The ticket loop (section 11), milestone by milestone. | A milestone's tickets are all `done` |
| 4 | Milestone gate | Produce a build. Owner plays or uses it. Feedback becomes bug and task tickets. Back to 3. | **Owner passes the milestone** |
| 5 | Release prep | Pack-defined release checklist: final build, store assets, licence audit of the asset manifest, credits. | **Owner signs off**; owner submits |

Milestones are initiatives marked as such in the breakdown. For a game, the pack suggests: vertical slice, alpha, beta, release candidate.

**Breakdown scope.** The owner asked for the full granular breakdown before building starts, so phase 2 covers the whole product: every initiative, epic and ticket. **[call]** The board is then kept honest by re-planning: after each milestone gate, and whenever an approved spec changes, the planner revises the tickets that have not started, and the owner approves a summary of what changed rather than the whole board again. Each ticket records the version of the spec sections it points at; `validate` flags tickets whose sections have changed since.

**Prerequisites in stages.** `doctor` runs at the start of every phase, not only phase 0, because some needs are only known later (for a game, the target platform's build tools are known once the GDD is approved). A pack groups its prerequisites so that only the groups in use are required.

**When a run of `/cont` stops:** it reaches an owner gate; nothing is ready (all remaining tickets blocked or waiting); it needs consent for an install or a spend; or it hits the per-run ticket limit in `project.md`, if one is set. On stopping it prints a short status and the one thing it needs from the owner, if anything.

**Long runs.** Between gates there is no time limit by design: the build phase keeps pulling ready tickets until one of the stop reasons above is met. **[call]** The per-run ticket limit is off by default. Three things outside the kit can still end a long run: the account's usage limits, the machine going to sleep (setup tells the owner how to keep it awake), and the session being closed. Nothing is lost in any of these cases; the next `/cont` resumes from the board. If a turn ends early while work remains, `/loop /cont` restarts it; the kit does not build its own scheduler.

**Resume.** A claim records when it was made. On start, a ticket that is `in_progress` or `in_review` with no live agent is a stale claim: the orchestrator looks at the ticket's branch and log, then hands it to a fresh agent to carry on from that point rather than starting again.

## 11. The ticket loop

The main session is the orchestrator. It is the only one that calls `claim`, `move` and `gate`. **[call]** Builders and reviewers are spawned by the orchestrator directly (one level), not by a per-ticket lead agent: this keeps every agent visible in one flat list and keeps status changes in one place.

For each ticket from `next`:

1. **Claim.** Orchestrator claims it and creates branch `cont/<ticket-id>`.
2. **Build.** A `builder` agent gets the ticket, the spec sections it refers to, and the standards. It works on the branch (in its own worktree where the lane allows), runs the pack's gate commands itself, and commits. It reports what it did and what it could not do.
3. **Review.** A fresh `reviewer` agent gets the ticket, the spec sections, the standards and the diff — not the builder's account of it. It runs `check` and the acceptance checks itself, reads the change against the standards and the spec, and writes `docs/reviews/<id>/round-N.md`: verdict, findings (each with file, line, severity, what is wrong), and the commands it ran with their results. The reviewer has no edit tools for product code.
4. **Fix.** On `fail`, the ticket goes to `changes_requested` and the findings go back to the builder (the same agent if still alive, otherwise a fresh one with the ticket log).
5. **Re-verify.** A reviewer checks each earlier finding is resolved and looks for anything the fixes broke. New round file.
6. **Integrate** (only in packs with an integration lane). On `pass`, the ticket waits for the integration lane. The orchestrator brings the branch up to date with the main branch, checks it out in the main checkout, and runs the integration gates with `check`. A failure sends the ticket to `changes_requested` with the gate output as the findings.
7. **Merge.** The orchestrator merges the branch into the main branch locally and moves the ticket to `done`.

**Git behaviour — needs the owner's explicit agreement.** The loop commits and merges on the local repository without asking each time. It never pushes, never rewrites history on the main branch, and never deletes a branch that holds unmerged work.

**Spikes** end in a findings document and proposed tickets, not product code. Their review asks one thing: was the question answered well enough to act on?

**Bugs** found in review stay inside the ticket's rounds. Bugs found later (playtest, a regression) become `bug` tickets under the relevant epic.

**Spec conflicts.** If a builder or reviewer finds the spec wrong or silent on something that matters, the ticket is blocked and a change request is written to `docs/specs/changes/`. **[call]** Changes to product behaviour (the GDD, for a game) need the owner. Changes to technical design (the TDD) may be decided by the orchestrator, recorded in `docs/specs/decisions/`, and are listed for the owner at the next gate.

**Models.** Agents inherit the session's model. **[call]** The reviewer is never given a weaker model than the builder.

## 12. Packs

A pack is a folder with:

- `pack` manifest: name, spec documents it expects, lanes and their limits, gate commands, suggested milestones.
- `prerequisites`: for each tool — how to detect it, how to install it, where it comes from, rough size, and whether a step is manual.
- `templates/`: spec documents, ticket bodies, review checklist.
- `standards/`: coding standards for the stack.
- `guides/`: how agents should do stack-specific jobs.
- `release`: the release checklist.

A project may override any pack value in `docs/project.md`.

**Lanes** are how a pack tells the core what can run side by side. Each lane has a limit. The core only knows names and limits. A pack may also name one lane as its **integration lane**: every ticket from any other lane must pass through it, one at a time, before merging. It works as a serial merge queue.

### 12.1 `generic` pack

The fallback so the kit is usable on any codebase from day one. Specs: a product spec and a technical spec. One lane, `code`. Gate commands are empty in the pack and filled in per project during setup (the orchestrator proposes them from what it finds in the repo; the owner confirms). No prerequisite list beyond git.

### 12.2 `unity` pack

**Prerequisites**, in groups. *Base* (needed from phase 0): git-lfs, Unity Hub, a Unity Editor (the current LTS at setup time) with the module to build for the development machine's own desktop platform, Blender (run headless for asset scripts), .NET SDK, ffmpeg. *Per target platform* (needed once the GDD names the platform): the matching editor build modules and outside tools, such as Xcode for iOS or the Android SDK. **[call]** v1 of the pack fills in the base and desktop groups in full; mobile and console groups get their install steps and release checklists when a project first picks them. Installed through Homebrew and the Unity Hub command line where possible. Manual: Unity sign-in and licence activation. The exact Hub commands, the current LTS version and the current Unity licence terms must be checked at build time, not assumed.

**Specs.** `GDD.md` (the game: pillars, loop, content, art and audio direction, platform, monetisation, scope) and `TDD.md` (the build: architecture, project layout, data, tooling, test approach, performance budgets, asset pipeline choices). The GDD template has required sections for **platform, monetisation, art style and asset budget**, because those are the decisions that most affect a game meant to earn money. The art direction must be one the asset pipeline can actually deliver; the spec-writer is told to say so when it is not.

**Lanes.**

| Lane | Limit | What goes in it |
|---|---|---|
| `code` | parallel | C# written in a worktree. Checked there with formatter, analysers and plain .NET unit tests. |
| `asset` | parallel | Models, textures, audio, shaders produced outside the editor. |
| `docs` | parallel | Spec, store text, credits. |
| `editor` | 1 | Anything that needs the Unity Editor: scenes, prefabs, imports, EditMode and PlayMode tests, builds. |

Because a worktree has no imported `Library`, a `code` or `asset` ticket is not finished when its worktree checks pass. `editor` is the pack's integration lane. **[call]** After review passes, the ticket's branch is brought up to date with the main branch and checked out in the main checkout (the only one with a `Library`), where Unity compiles it, imports it and runs the Unity tests. Only then is it merged. Tickets that belong to the `editor` lane are built on the main checkout in the first place, so they hold the lane from start to merge. One Unity project, one editor, one queue. The TDD template therefore asks for game logic to sit in plain C# assemblies with no engine dependency where practical, so most of it can be tested in parallel without Unity.

**Driving Unity.** Headless: `-batchmode` with `-executeMethod` calling editor scripts kept in the project, and `-runTests` for tests. Scenes and prefabs are built and changed by editor C# code, not by hand-editing YAML. **[call]** Direct YAML edits are allowed only for small value changes in existing files; GUIDs and `.meta` files are never written by hand. The project is set to Force Text serialisation and visible meta files. Scene and prefab work is `editor` lane only, so it never merges in parallel.

**Assets.** Each asset ticket names a **provider**:

- *Procedural* (default, free): Blender Python for meshes, rigs and simple animation; shader code; textures by code or baking; sound effects and simple music by synthesis.
- *External generation service* (opt-in): for 3D, images, voice or music. Which services, if any, is decided in the GDD and TDD. Keys come from the owner through environment variables. Each call that costs money needs consent under a budget the owner sets.

Every asset gets a line in `docs/assets/manifest.md`: what it is, how it was made (script or service and prompt), and its licence. Release prep fails if any shipped asset lacks a commercial-use licence record.

**Reviewing assets.** The reviewer renders or captures images of the asset in context and checks them against the art direction and the technical budget (polygon count, texture size, format). This catches broken and off-spec assets. Whether it looks good enough to sell is the owner's call at the milestone gate.

**Gate commands.** Format and analyser checks, plain .NET tests, then in the editor lane: compile, EditMode tests, PlayMode tests, and (at milestones) a player build.

## 13. Standards

Each pack ships written standards. The Unity pack covers C# naming and layout, assembly definitions, no logic in MonoBehaviours where a plain class will do, serialisation rules, allocation rules in hot paths, test expectations, and scene and prefab hygiene. They are copied into `docs/standards/` at setup so the project owns and can amend them.

Standards are enforced in two ways: by machine where a tool can check it (formatter, analysers, tests — these are gate commands), and by the reviewer for the rest. The reviewer's checklist is part of the pack.

## 14. What the owner does

- Starts the session in a permission mode that lets agents work without a prompt at every step (auto mode is the expected choice). **[call]** The kit never changes permission settings or writes allow rules itself; if agents are being stopped by prompts, `/cont` says so and stops.
- Writes the brief. Answers questions while specs are drafted. **Approves the specs.**
- **Approves the board.**
- Says yes or no to installs and to any spend.
- Signs in to Unity; later, to store accounts.
- **Plays each milestone build** and gives feedback.
- Unblocks tickets that hit three review rounds, and rules on product-level spec changes.
- **Signs off the release** and submits it.

Everything else is the workflow's job.

## 15. How we know the kit works

1. **Script tests.** The state script has its own unit tests: transitions, the review-record rule, dependency and overlap logic, validation.
2. **Dry run.** A tiny throwaway project on the `generic` pack goes brief → specs → board → three tickets done, each with review files. The session is killed mid-ticket once and `/cont` picks it up correctly.
3. **Unity smoke test.** On this machine, with a blank Unity project: `doctor` is clean, Unity opens headless, an editor script creates a scene, one EditMode test runs, and a desktop player builds — all through the pack's commands.

**[call]** The build plan for the kit ends at step 3. The pilot game is a separate piece of work that starts straight after, by running `/cont` in an empty folder with the owner's game brief. Nothing about the game needs to be known to build the kit. Pack fixes found during the pilot are expected and go back into the kit.

## 16. Left to the builder

- The exact header format of ticket files and how it is parsed without dependencies.
- File naming and id formats.
- How the hook is written, and how the script is reached from skills given that the plugin path is not exported to shell commands.
- Whether fixes reuse the same builder agent or always start a fresh one.
- The wording of skills, agent prompts and templates.
- The layout of the pack manifest.
- The editor scripts the Unity pack drops into a project.

## 17. Risks

- **Token cost.** Review rounds roughly double or triple the cost of each ticket. The per-run ticket limit and the builder cap are the controls.
- **Orchestrator context growth** on long runs. Mitigated by keeping all state on disk and keeping agent reports short; a per-ticket lead agent is the fallback if this is not enough.
- **Asset quality** is the weakest part of "everything generated". The GDD gate is where art direction is matched to what the pipeline can deliver.
- **Unity headless quirks** (licence activation in batch mode, rendering without a window, import times). The first Unity tickets in the pilot should be spikes that prove the headless loop on this machine.

## 18. Amendments made during the build of plan 1

Changes made while the core kit was built. The sections above are left as they were first written.

### 18.1 Every ticket goes through `integrating`

- **Original (sections 9, 11 step 6 and 12):** `integrating` was used only when the pack named an integration lane; otherwise a ticket went from `in_review` straight to `verified`.
- **Now:** every ticket in every pack goes `in_review` → `integrating` → `verified`. In `integrating`, main is merged into the ticket's branch if main has moved in code, and `cont check ID --stage integration` runs on the tip. If the pack's `integration_gates` is empty, the lane's gates run again. To reach `verified`: that check passed on the tip; the tip contains main; the reviewed commit is in its history; there are no commits other than merges beyond the reviewed one and main; and every merge is a clean one, with no conflict resolved by hand. "Contains main" leaves out differences under `board/`, `reviews/` and `project.md`, which the script writes on main all the time.
- **Why:** one merge model serves every pack. A conflict resolved by hand then goes through review again, as intended (18.16 says how such rounds are counted).

### 18.2 `cont merge` is the only way to `done`

- **Original (sections 9 and 11 step 7):** `verified → done` happened when the branch was merged; the orchestrator merged it and then moved the ticket.
- **Now:** `cont merge ID` holds the board lock and checks that the ticket is `verified`, the branch tip is still the verified commit, it contains main, the main checkout is on the main branch and the merge has no conflicts. It then makes a local `git merge --no-ff` and sets `done`. A merge already in progress is refused and left alone. `cont move ID done` is always refused.
- **Why:** the check and the merge have to be one step, so that what is merged is what was verified.

### 18.3 Ways back

- **Original (sections 9 and 10):** the state diagram showed ways back to `changes_requested` and from `blocked`, without conditions. The only stated way back between phases was from a milestone gate to build.
- **Now, for tickets:**
  - `in_review` → `changes_requested` needs one of: a fail review; a failed lane check; a pass review of a commit that is no longer the tip; or a pass review whose spec references are no longer the ticket's.
  - `integrating` → `changes_requested` and `verified` → `changes_requested` are allowed with `--reason`.
  - `verified` → `integrating` is allowed.
  - `changes_requested` → `in_progress` → `in_review` starts the next round.
  - Any status except `done` and `dropped` can go to `blocked` with `--reason`; `unblock` puts it back.
- **Now, for phases:** breakdown may go back to specs; build to specs or breakdown; release to specs, breakdown or build; done to any earlier phase from specs on. A backward move has no conditions of its own. It removes the approvals from the target phase onwards: going to specs removes specs, board and release; to breakdown, board and release; to build, release. Milestone approvals stay.
- **Why:** each of these was a dead end. Going back only adds checks, and the owner approves changed specs and a changed board again. A stale pass means one more review, because unreviewed code or text was added (18.16).

### 18.4 `unblock --rounds`

- **Original (sections 9 and 14):** a fourth review round was refused and the ticket went to `blocked` for the owner, with no stated way to go on.
- **Now:** `cont unblock ID --rounds N` raises that ticket's limit by N, only on the owner's say-so. The default is still three.
- **Why:** the design says the owner unblocks such tickets, so there must be a way on.

### 18.5 A review is tied to what it read

- **Original (sections 9 and 11 step 3):** a review file for the current round with verdict `pass`, from an agent other than the builder, plus a passing check, let a ticket move on.
- **Now:** `cont review` needs `--commit`, a real commit: the one the reviewer read. To reach `integrating`, the pass review, the passing lane check and the branch tip must all be that commit. Anyone who has built the ticket, now or earlier, cannot review it. The review also records the ticket's spec references. If they are restamped or edited after a pass, the pass is stale: moves to `integrating` and `verified`, and `cont merge`, are refused until the ticket is sent back and reviewed again.
- **Why:** what ships must have had an independent review. Tying the spec too lets references be updated on started tickets without weakening that review.

### 18.6 Claiming, `next` and gate approvals belong to a phase

- **Original (section 9):** the rules on dependencies, overlapping paths, lane limits and the overall cap were stated, the last three for `next` but not for `claim`. Neither command was tied to a phase, and nor was `gate`.
- **Now:** `next`, and `claim` on a `todo` ticket, work only in `build` and apply the same start rules: dependencies `done`, the milestone rule below, `max_parallel`, the lane limit and no overlap of `touches`. A ticket may start when its initiative is the current milestone, is not marked as a milestone, or is a milestone already approved; a ticket under a future milestone waits. Gates are approved with `cont gate approve NAME`: `specs` only in `specs`, `board` only in `breakdown`, a milestone only in `build` for the current milestone when all its tickets are finished, `release` only in `release`. `cont milestone` accepts only an initiative marked as a milestone.
- **Why:** the owner's gates must hold in the script, not only in skill text. Parallel work must stay safe even if the orchestrator skips `next`.

### 18.7 Changing and retiring tickets

- **Original (sections 9 and 10):** the planner was to revise tickets that had not started, but no command did it, and there was no way to retire one.
- **Now:**
  - `cont edit` changes a ticket that is `todo`, or blocked from `todo`, and runs the checks of `new` again.
  - On a started ticket it takes only `--spec` and `--touches`, with no new body. `touches` may only grow, and must not overlap a ticket that holds those paths. It cannot edit a `done` or `dropped` ticket.
  - `cont restamp` works in every status except `done` and `dropped`, and writes a log line when a hash changed.
  - `cont drop ID --reason TEXT` sets the final status `dropped`, from `todo` or blocked from `todo`. It is refused while an open ticket depends on it.
  - `cont drop --abandon` drops started work, in any status except `done`, only on the owner's say-so. The branch and worktree are left alone.
  - Dropped tickets count as finished for milestones and release. `new` and `edit` refuse one as a dependency. `cont worktree ID --remove` still works on it.
- **Why:** section 10 needs re-planning, and only the script writes the board. Without `--abandon`, a started ticket that was given up would hold up its milestone and the release for ever.

### 18.8 Disputing a finding

- **Original (section 11 steps 4 and 5):** findings went to the builder, and the next reviewer checked that each was resolved.
- **Now:** a builder who can show a finding is wrong leaves the code and reports a `disputed:` line with evidence. The orchestrator copies it into the ticket's Log with `cont note`. The next reviewer treats it as a claim to test, then withdraws or upholds the finding.
- **Why:** it keeps the reviewer independent of the builder's report.

### 18.9 What the guard hook covers

- **Original (section 9):** the hook denied Edit and Write calls on `docs/board/**`.
- **Now:** it denies Edit, Write, MultiEdit and NotebookEdit calls on both `board/` and `reviews/`, under whatever root folder the project uses. It does not watch Bash. If the hook itself fails, or its script is missing, it lets the call through.
- **Why:** review files are the evidence the rules read. A fault in the hook must not block ordinary editing. Tamper-proofing is still a non-goal (section 3).

### 18.10 Checks

- **Original (section 9):** `check` ran the gates for the ticket's current stage and recorded each command, its exit code and its log path against the round.
- **Now:** a recorded check refuses a checkout with uncommitted or untracked files that are not ignored; files under `board/` and `reviews/` do not count. If the checkout changes during the run, the record is a fail. With `--no-record` it prints a `warning:` line instead of refusing. It does not hold the board lock while gates run. A recorded check prints the record file path and the log path of each failed gate.
- **Why:** the evidence must belong to the commit being merged. Gates can take minutes and must not block other agents. The warning lets a builder see a problem before handing over.

### 18.11 Gates for lanes, and free slots

- **Original (sections 9 and 12.1):** gate commands were filled in per project; no move was refused for lack of them. Lane limits and the overall cap were stated for `next`, and an integrating ticket counted against the integration lane.
- **Now:** `cont move ID in_review` is refused when the ticket's lane has no gates. `cont phase build` needs gates for every lane used by a ticket. `cont phase release` needs every ticket `done` or `dropped`. `cont move ID integrating` is refused while the integration lane is full. `cont unblock` is refused when putting the ticket back would exceed `max_parallel` or its lane limit. A ticket going back to `changes_requested` is never held up by these limits.
- **Why:** a ticket must not enter a state it cannot leave, or a project reach release unfinished. The integration lane may be a single queue, such as one editor.

### 18.12 Held tickets during a spec change

- **Original (sections 10 and 11, "Spec conflicts"):** the ticket that met the problem was blocked and a change request written. Nothing said what happened to other tickets.
- **Now:** while a change to what the product does waits for the owner, and until the re-plan is approved or the change refused, `todo` tickets that reference the sections concerned are blocked with a reason that names the change request. Other tickets carry on. `validate` and the `phase build` guard ignore spec references on `done` and `dropped` tickets.
- **Why:** `cont next` then never offers work that is about to change. Finished work is not judged again against a later spec.

### 18.13 Installs

- **Original (sections 4, 10 and 14):** installs needed the owner's yes, and a run stopped when it needed one.
- **Now:** the owner's approval of the technical spec is the yes for the project dependencies it names, installed from the project's own manifest or lock file and only inside the project. Anything else (system-wide, global, or not named there) needs a separate yes. When only one ticket needs it, only that ticket is blocked (a missing prerequisite found by doctor still stops the run). The run then carries on and lists the need when it next stops. Before a milestone gate, the named dependencies are also installed in the main checkout.
- **Why:** runs are meant to last for hours, so one ticket must not halt the rest, and ordinary dependency installs must not stop every run.

### 18.14 Smaller changes

- `cont new` refuses unknown `--deps` ids, and `touches` that are absolute or contain `..`. Repeated `--deps`, `--touches` and `--spec` add up. A lost dependency or two spellings of one path would break scheduling.
- `cont new` and `cont review` read text from stdin: give a heredoc or `</dev/null`.
- Ticket headers gain `verified_commit`, `past_builders` and `round_limit` once they have a value. `title`, `blocked_reason`, `builder`, `reviewer`, `commit` and `verified_commit` are always read as text.
- A header value with a line break, or a list item with a comma, is refused (exit 2).
- The script reads `project.md` and `pack.json` again when it takes the board lock, so changes to them are made inside the lock. The lock cannot be taken twice by one process.
- `BOARD.md` is rewritten after every command that changes the board.
- The kit's tests are run with the discover form: `python3 -m unittest discover -s tests -p 'test_x.py' -v`.

### 18.15 Older statements that are not true of the kit

- **Section 12** says a project overrides pack values in `docs/project.md`. The script reads the project's own `<root>/pack.json`, so that is the file to change. `project.md` holds project settings such as `max_parallel`, `run_limit` and `groups`.
- **Section 9** says `status` lists stale claims. It lists `active` tickets, with builder and claim time. The skill works out which claims are stale at the start of a session.
- **Section 5** says setup offers to install the `/cont` shim. It does not. Installing it is an optional step by hand, described in the README.
- **Section 8** shows only the root folder. Three things were added to that layout: `.cont.json` at the top of the project (where the root folder is, and the main branch), `.cont/` beside it (worktrees and run notes, ignored by git), and `<root>/pack.json` (the project's own copy of the pack's settings).
- **Section 11 step 1** says claiming creates the branch. `cont worktree ID` replaced that: it makes the branch `cont/<ID>` and its worktree, and `cont claim` only records the builder.

### 18.16 Only failed rounds count towards the round limit

18.22 changes this for rounds that failed a check.

- **Original (section 9, and 18.4):** a ticket had at most three review rounds, and every return to `in_review` used one.
- **Now:** only a round that ended without a pass review counts: one with a fail review, or one sent back on a failed lane check with no review. A round whose review was a pass, and that was opened again later, does not count, whatever the cause: a conflict with main, a later commit, a spec restamp, an integration failure, or a reason given from `integrating` or `verified`. `review_round` still counts every round, because it names the files. `unblock --rounds` still raises the limit.
- **Why:** the limit is there to stop a builder and a reviewer going back and forth for ever. Counting other causes would block tickets for the owner through no fault in their code, and the owner asked for long runs unattended. The price is that a ticket can have more reviews before the owner hears of it.

### 18.17 `project.md` is guarded, and `cont set`

- **Original (section 9, and 18.9):** the hook covered the board and reviews folders. Nothing protected `project.md`, and its limits were changed by editing it.
- **Now:** the hook also denies edits of `<root>/project.md`. `cont set max_parallel N` (1 or more) and `cont set run_limit N` (0 or more; 0 is no limit) change those two values and nothing else. The skills forbid editing `project.md` and `.cont.json`, and use `cont set` only when the owner asked in chat.
- **Why:** `project.md` records the phase and the owner's approvals. One edit could have passed a gate with no check at all.

### 18.18 Gate logs stay out of git

- **Original (section 8):** nothing was said about gate logs, and every board commit took them in.
- **Now:** `init` writes `<root>/reviews/.gitignore` with `logs/` and `*.tmp`, and the board's ignore file has `*.tmp` too. A recorded `cont check` writes the reviews file if it is missing, for projects set up earlier. Reviews and check records are still committed.
- **Why:** logs can be large, they matter only for the round in hand, and they could not be taken out of the main branch later without rewriting its history.

### 18.19 `validate` reports a ticket with no `touches`

- **Original (section 9):** `validate` did not look at `touches`.
- **Now:** a ticket that is not `done` or `dropped` and has an empty `touches` gives the finding `no-touches`, so `cont phase build` is refused. `cont new` still accepts it.
- **Why:** `touches` is the only thing that keeps two builders off the same file. A ticket that truly touches nothing needs a path to stand in.

### 18.20 Blank commands are refused

- **Original (section 12):** any text was accepted as a gate's `cmd` or a prerequisite's `check`.
- **Now:** one that is blank makes the pack unreadable: every command that loads it exits with 2 and names the file and the gate.
- **Why:** a blank command exits with 0, so a gate that ran nothing was recorded as a pass.

### 18.21 The git version is checked

- **Original (section 12.1):** the generic pack's prerequisite only checked that git runs.
- **Now:** it needs git 2.38 or later, and its `manual` text says so.
- **Why:** integration uses `git merge-tree --write-tree`, which came with 2.38. An older git was found out only in the middle of integrating a ticket.

### 18.22 A round that failed a check counts, even after a pass review

- **Original (18.16):** a round whose review was a pass never counted towards the round limit, whatever sent it back, and an integration failure was named as one of those causes.
- **Now:** a round counts as failed when its review was not a pass, when its lane check failed, or when its integration check failed. The latest record of each check decides, so gates that failed and then passed on a second run in the same round do not count. A round that passed review and its checks still does not count if it is opened again because of a conflict with main, a commit made after the pass or a change of spec references. The refusal still gives the number of failed rounds, and `unblock --rounds` still raises the limit.
- **Why:** a ticket that kept passing review but failing its integration gates never reached the limit, so a broken or unreliable gate could keep agents busy without end. A ticket that keeps failing its integration gates must reach the owner.

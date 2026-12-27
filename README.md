# cont

cont is a Claude Code plugin that takes a short brief to a finished project through specs, tickets, building, review and release. A script keeps a board of tickets as Markdown files in your repository and enforces the rules; agents do the work, and you decide at set points. All state is in files, so a new session carries on where the last one stopped.

**Status:** an early version, not yet proven in long unattended runs. It never pushes, and it installs only what you approved.

## What you need

- git 2.38 or later
- Python 3.9 or later (standard library only)
- Claude Code
- macOS or Linux (the script uses Unix file locks)

## Install

In Claude Code 2.1.275 or later:

```
/plugin install cont --marketplace CRTOsp3ck/cont
```

In older versions, add the marketplace first:

```
/plugin marketplace add CRTOsp3ck/cont
/plugin install cont@cont
```

To update, run this in a terminal:

```
claude plugin update cont@cont
```

A new version is published by raising `version` in `.claude-plugin/plugin.json`, so changes that do not raise it do not reach you.

To try cont from a clone without installing it, load it for one session, from the folder of your project:

```
claude --plugin-dir /path/to/cont
```

## Start

Start Claude Code in the folder of your project and type `/cont:cont`, with your brief if you have one. Use a permission mode that lets agents work without asking at every step: background agents cannot answer permission prompts. The kit never changes your permission settings.

Plain `/cont` works only with the optional shim: copy `shim/cont` from this repository to your personal skills folder.

## Phases

| Phase | What happens |
|---|---|
| `setup` | Take the brief, choose a pack, check the tools, set up the project. |
| `specs` | An agent drafts the specs. You comment until you approve them. |
| `breakdown` | An agent turns the specs into initiatives, epics and tickets. You approve the board. |
| `build` | Agents build and review tickets, one milestone at a time. You try each milestone and pass it. |
| `release` | Work through the release checklist. You sign it off. |
| `done` | Finished. New work goes back to an earlier phase. |

You have three gates: **specs**, **board** and **release**. There is also one for every milestone. The first three come again after a move back to an earlier phase: going back to `specs` asks for all three again, to `breakdown` for the board and the release, and to `build` for the release. Milestone approvals stay. The kit installs only what you approved. Your approval of the technical spec covers the project dependencies it names, installed inside the project, so you are not asked about those again. You are asked before anything is installed outside the project, before any other dependency is added (even inside the project), and before money is spent.

## A run

The session you type in runs the project. For each ticket that is ready, it makes a branch and a worktree, and starts a builder agent. A fresh reviewer agent, never the builder, then runs the gates and reads the change. A failed review goes back to the builder. After three failed rounds the ticket is blocked until you grant more. A round fails on a failed review, a failed check at review, or a failed check after merging the main branch. A round that is opened again only because of a conflict with the main branch, a later commit or a changed spec means another review but does not count. A passed ticket is brought up to date with the main branch, checked again and merged. Tickets that do not touch the same paths run side by side, three at once by default.

A run stops when:

- it reaches one of your gates;
- nothing is ready: every ticket left is blocked or waiting, and no agent is at work;
- it needs your consent for an install or a spend, or a step only you can do;
- it reaches `run_limit` merged tickets (set with `cont set run_limit N`; 0, the default, is no limit);
- background agents are being stopped by permission prompts.

It then tells you where the project stands and what it needs from you. It commits and merges in your local repository without asking each time. It never pushes.

For long runs, `/loop /cont:cont` starts the run again if a turn ends early. Do not use it with a `run_limit`: see Limits. Keep the machine awake (on a Mac, `caffeinate -i`).

## Life of a ticket

`todo` → `in_progress` → `in_review` → `integrating` → `verified` → `done`

A ticket can also go back to `changes_requested`, be `blocked` for a while, or be `dropped`. Only `cont merge` makes it `done`.

## Commands

The skills call the script for you. It is in the plugin folder, not in your project. To run it yourself, go into your project and give its full path, such as `/path/to/cont/bin/cont status`. In the table below, `cont` stands for that path. `cont --help` and `cont --version` also work.

| Command | What it does |
|---|---|
| `cont init --pack NAME [--root DIR]` | Set up a project. `--root` is relative to the top of the project; the default is `docs`. |
| `cont doctor [--json]` | Check that the tools the pack needs are there. Installs nothing. |
| `cont status [--json]` | Show the phase, milestone, gates, counts, and active and blocked tickets. |
| `cont new initiative --title T [--milestone] [--order N]` | Add an initiative. |
| `cont new epic --title T --parent ID` | Add an epic under an initiative. |
| `cont new task\|bug\|spike --title T --parent ID --lane L [--deps A,B] [--touches P1,P2] [--spec FILE#slug]` | Add a ticket under an epic. The body comes on stdin. A task needs `--spec`. |
| `cont edit ID [--title T] [--lane L] [--deps A,B] [--touches P1,P2] [--spec FILE#slug] [--parent EPC-ID]` | Change a ticket; a new body may come on stdin. Once work has started, only `--spec` and a wider `--touches`. |
| `cont drop ID --reason TEXT [--abandon]` | Retire a ticket for good. `--abandon` is needed if work has started. |
| `cont restamp ID` | Record that a ticket has seen the present text of its spec sections. |
| `cont validate` | Check the board for faults. |
| `cont worktree ID [--remove]` | Make or find the ticket's worktree and print its path, or remove it. |
| `cont claim ID --builder NAME` | Give a ticket to a builder. |
| `cont move ID STATUS [--reason TEXT]` | Change a ticket's status, if the rules allow. |
| `cont unblock ID [--rounds N]` | Put a blocked ticket back. `--rounds` raises the limit on failed rounds by N. |
| `cont note ID TEXT` | Add a line to the ticket's log. |
| `cont review ID --verdict pass\|fail --reviewer NAME --commit SHA` | Record a review. The findings come on stdin. |
| `cont check ID [--stage lane\|integration] [--cwd DIR] [--no-record]` | Run the gates. `--no-record` tries them without keeping the result. |
| `cont merge ID` | Merge a verified ticket into the main branch and mark it done. |
| `cont next [--json]` | List the tickets that can start now. |
| `cont board` | Write `BOARD.md` again. |
| `cont gate approve NAME` | Record your approval: `specs`, `board`, `release` or `milestone-INI-001`. |
| `cont phase [NAME]` | Show the phase, or move to one. |
| `cont milestone INI-ID` | Set the current milestone. |
| `cont set KEY VALUE` | Set `max_parallel` (1 or more) or `run_limit` (0 or more; 0 is no limit). |

`--deps`, `--touches` and `--spec` can be given more than once. Exit codes: 0 success, 1 refused by a rule or a failed check (the message starts `refused:`), 2 bad usage or an unreadable file.

## What is in a project

```
.cont.json            where the root folder is, and the main branch
.cont/                worktrees and run notes; ignored by git
docs/                 the root folder
  project.md          pack, phase, milestone, approvals and limits
  brief.md            your brief
  pack.json           lanes and gates; this project's copy of the pack's settings
  standards/          coding standards, yours to change
  specs/              the specs
    decisions/        decision records
    changes/          spec change requests
  board/              written only by the script
    BOARD.md          the overview
    initiatives/  epics/  tickets/
  reviews/<ID>/       written only by the script
    round-1.md                       the review of round 1
    round-1.lane.checks.json         gate results at review
    round-1.integration.checks.json  gate results after merging main
    logs/                            gate output; ignored by git
  assets/manifest.md  where each asset came from, and its licence
```

`max_parallel` (default 3) and `run_limit` (default 0) are in the header of `project.md`. Change them with `cont set`.

## Adding a pack

A pack holds everything that depends on the stack. Make a folder under `packs/`; `packs/generic/` is the one to copy.

```
packs/<name>/
  pack.json
  templates/           spec templates, ticket.md (ticket body), review.md
  standards/           copied into the project at init
  review-checklist.md  what a reviewer goes through
  release.md           the release checklist
```

All these keys are needed in `pack.json`:

| Key | Meaning |
|---|---|
| `name` | The pack's name. |
| `specs` | List of `{"file", "template"}`: each spec to write, and its template. |
| `lanes` | `{"<lane>": {"limit": N}}`: kinds of work, and how many of each may run at once. 0 is no limit. |
| `integration_lane` | A lane name, or `null`. Its limit caps how many tickets are `integrating` at once. |
| `gates` | `{"<lane>": [gate, ...]}`: commands a ticket of the lane must pass. |
| `integration_gates` | Gates to run after main is merged into the branch. If empty, the lane's gates run again. |
| `milestones` | Suggested milestone names, in order. |
| `prerequisites` | List of `{"name", "group", "check", "install", "source", "size", "manual"}`. `install` and `manual` may be `null`. |
| `standards` | The standards files. |
| `review_checklist` | Path of the checklist. |
| `release` | Path of the release checklist. |

A gate is `{"name": "tests", "cmd": "npm test", "timeout": 600}`, with the time limit in seconds. A blank `cmd`, or a blank `check` in a prerequisite, is refused. It passes when the command exits with 0. The script runs gates itself; an agent saying they passed does not count. A lane with no gates cannot send a ticket to review, so a pack may leave them empty and let each project fill them in, as `generic` does.

`doctor` only checks prerequisites whose `group` is listed under `groups` in `project.md` (`base` at first).

## Limits

- The kit does not prevent tampering. It stops drift and skipped steps by well-meaning agents, not an agent set on getting round it.
- A hook blocks Claude Code's file editing tools on the board and reviews folders and on `project.md`. Shell commands can still write there.
- A milestone approval stays when tickets are added to that milestone later. A later gate always follows, the next milestone or the release, and lists them.
- `run_limit` starts again each time `/cont` starts, so `/loop` defeats it.
- A git commit hook or a signing prompt that waits for input stalls every `cont` call. Use a setup where merges need no prompt.
- Nothing is pushed. Publishing is yours to do.
- The kit's own code contacts no host, which is why its manifest lists none. What a project's dependency installs and gate commands reach is up to that project.
- If an integration check that failed is run again and that run is cut off, the earlier failure is no longer on record, so that round does not count towards the round limit.
- Run one orchestrating session per project.

Run the tests with `python3 -m unittest discover -s tests -v`.

## Licence

MIT. See [LICENSE](LICENSE).

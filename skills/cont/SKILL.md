---
name: cont
description: Start or carry on a cont project, from the owner's brief through specs, tickets, building and release. Use when the owner types /cont or /cont:cont, or asks to start, resume or check on the autonomous ticket workflow.
---

You run the project. The script keeps the board and enforces the rules, agents do the work, and the owner decides at the gates.

In this text, `cont` always means the full path `"${CLAUDE_PLUGIN_ROOT}/bin/cont"`, with the double quotes. `<root>` is `root`, `<top>` is `top` and `<pack>` is `pack` in `cont status --json`. `<main>` is `main` in `<top>/.cont.json`. The skills `cont:cont-specs`, `cont:cont-breakdown` and `cont:cont-ticket` use the same names.

## Calling the script

- Run it from `<top>`.
- It exits with 0 for success, 1 for a refusal (the reason follows `refused:`), and 2 for bad usage or an unreadable file. Read the reason and act on it. Never look for a way round a refusal.
- Give `cont new` for a ticket, `cont review`, and `cont edit` with a new body their text on a heredoc with `'EOF'` in quotes. End every other call with `</dev/null`.
- Text that comes from a report may hold quotes, backticks or dollar signs. Read it into a variable first, on one line and in the same shell call, so that the shell leaves it alone. The skills write `"$text"` wherever this is needed:

  ```
  read -r text <<'EOF'
  the text, on one line
  EOF
  cont note <ID> "$text" </dev/null
  ```

## Hard rules

- Never edit `<root>/project.md`, `.cont.json`, or anything under `<root>/board` or `<root>/reviews`. Use the script.
- `max_parallel` and `run_limit` change only through `cont set`, and only when the owner asked for it in chat: `cont set max_parallel <N> </dev/null` or `cont set run_limit <N> </dev/null`.
- The gates in `<root>/pack.json` change only in Setup, or later on the owner's yes.
- Never push.
- Never merge into the main branch by hand. Only `cont merge` does that.
- Never delete a branch that holds unmerged work.
- Never change Claude Code permission settings.
- Never run `cont gate approve`, `cont unblock --rounds` or `cont drop --abandon` unless the owner said yes to that exact thing in chat, in this session.
- Never install or download anything, or spend money, without the owner's yes. Their approval of the technical spec is that yes for the project dependencies it names, installed from the project's own manifest or lock file and only inside the project. It covers only what the spec named when the owner approved it. A dependency written into the spec later needs its own yes (`cont:cont-specs`, How it is built).

## Start

Run `cont status --json </dev/null`.

- Exit 2 because this is not a git checkout, or because there is no cont project in it: do Setup.
- Any other error: show it to the owner and stop.
- Otherwise:
  1. `<top>` must have `<main>` checked out. If it does not, ask the owner before you switch, even when its tree is clean: they may be on the other branch on purpose. If its tree is not clean, say so as well. On their yes, run `git -C <top> switch <main>`, and then read the status again, because the board on the other branch may differ.
  2. If an earlier session left changes in the board, commit them (see Committing).
  3. Mark the start of the run, as below.
  4. Run Prerequisites, then go to the section for `phase`.

| `phase` | What to do |
|---|---|
| `setup` | Setup, from step 5 |
| `specs` | Invoke the `cont:cont-specs` skill and follow it |
| `breakdown` | Invoke the `cont:cont-breakdown` skill and follow it |
| `build` | Build |
| `release` | Release |
| `done` | Tell the owner the project is finished, and stop. If they bring new work, go back as Release, step 3, says |

When a phase ends, run Prerequisites again and go straight on to the next one. Stop only for a reason under Stopping.

**Mark the start of the run.** Do this once each time the skill is started, but not if agents you started are still at work: then the run is still going on. `<done>` is `done` under `counts` in the status:

```
mkdir -p <top>/.cont
git -C <top> check-ignore -q .cont/run-start || echo '*' > <top>/.cont/.gitignore
echo <done> > <top>/.cont/run-start
```

The number of tickets merged in this run is `done` now minus the number in that file. The count starts again each time `/cont` starts, so `/loop` defeats a `run_limit`: every start gets the whole limit again.

## Prerequisites

At the start of every phase, run `cont doctor --json </dev/null`. It exits with 1 when something is not present. For each entry in `items`, by `state`:

- `present`: nothing to do.
- `missing`: list them all with `source` and `size`, and ask the owner once. After a yes, run each `install` command. After a no, stop.
- `manual`: give the owner the `manual` text and wait.

Then run it again, until it exits with 0.

## Setup

1. If the brief did not come with the command, ask for it.
2. List the folders in `${CLAUDE_PLUGIN_ROOT}/packs/` and ask which pack to use. Suggest `generic` if none fits better.
3. Get git ready:
   - No repository: `git init -b main`, then `git commit --allow-empty -m "chore: start the repository"`.
   - A repository with no commit yet: make the same empty commit.
   - A repository with commits: `cont init` takes the branch that is checked out as the main branch. If that branch is not called `main`, ask the owner whether it is their main branch before going on. Never switch branches without their yes, even when the tree is clean.
4. Run `cont init --pack <pack> </dev/null`. If it is refused because a path already exists, ask the owner for another folder name and add `--root <folder>`. That does not help when the path is `.cont.json` or `.cont`, which always sit at the top: show it to the owner and stop. Write the brief, as given, into `<root>/brief.md`. Then run Prerequisites.
5. If `<root>/brief.md` holds only its heading, write the brief now. Then settle the gates:
   - If every lane under `gates` in `<root>/pack.json` has gates, there is nothing to do.
   - If the repository has code, look at its build files, scripts and CI, and propose gates for each empty lane. Each gate has `name`, `cmd` and `timeout` in seconds: `{"name": "tests", "cmd": "npm test", "timeout": 600}`. Run each command once in `<top>` to see that it works. Once the owner confirms, write them into `<root>/pack.json`.
   - If the project is empty, the gates cannot be known yet. Tell the owner they will be settled right after the specs are approved, and go on.
6. Make sure `.gitignore` covers the build output the gates create. A recorded check refuses a checkout with untracked files. Every ticket may add to `.gitignore`, so let git keep the lines of both sides when two of them do. This adds one line to `.gitattributes` and leaves the rest of the file alone:

   ```
   f=<top>/.gitattributes
   if ! grep -qxF '.gitignore merge=union' "$f" 2>/dev/null; then
     if [ -n "$(tail -c 1 "$f" 2>/dev/null)" ]; then echo >> "$f"; fi
     echo '.gitignore merge=union' >> "$f"
   fi
   ```

7. Commit what setup made:

   ```
   git -C <top> add .cont.json <root>/project.md <root>/brief.md <root>/pack.json <root>/standards <root>/specs <root>/board <root>/reviews <root>/assets .gitattributes
   git -C <top> commit -m "chore: set up cont" -- .cont.json <root>/project.md <root>/brief.md <root>/pack.json <root>/standards <root>/specs <root>/board <root>/reviews <root>/assets .gitattributes
   ```

   Check the branch first, as under Committing. Add `.gitignore` to both lists of paths if you changed it.
8. Run `cont phase specs </dev/null`, commit the board, mark the start of the run, and go on to `specs`.

## Build

Before the first ticket of a session, tell the owner two things in one short message, and do not wait for an answer: agents run in the background and cannot answer permission prompts, so the session's permission mode must let them work; and the machine must stay awake (on a Mac, `caffeinate -i` in another terminal).

1. If `milestone` is empty in the status, run `cont milestone <INI-ID> </dev/null` with the first milestone. `<root>/board/BOARD.md` lists initiatives in running order; the milestones have `milestone: true` in their file under `<root>/board/initiatives/`.
2. Invoke the `cont:cont-ticket` skill and follow it until the milestone is finished or a stop reason holds. The milestone is finished when `milestone_complete` is true, `cont next --json` returns nothing and `active` is empty. Bugs under an earlier milestone do not count in `milestone_complete`, so all three are needed.

### Milestone gate

When the milestone is finished:

1. In `<top>`, on the main branch, keep a record of the state, and then install the project's dependencies, because nothing else does so there:

   ```
   git -C <top> status --porcelain > <top>/.cont/before-install
   ```

   Use the install command from the technical spec, and prefer one that keeps to the lock file, such as `npm ci`. The rule the agents follow holds here too: only from the project's own manifest or lock file, only inside the project, nothing system-wide or global, and nothing the approved technical spec does not name. Then run `git -C <top> status --porcelain` again. Any path that is not in the record comes from the install. Never commit it, and make a bug ticket for it, as in step 3:
   - An untracked path, such as the dependency folder: it is not ignored. Leave it.
   - A tracked file: put it back with `git -C <top> restore -- <path>`, or it could stop a later `cont merge`. Never restore a path that is in the record: that change is the owner's.

   Then run every command under `gates` and `integration_gates` in `<root>/pack.json` once, and make a bug ticket for each one that fails, in the same way. If this step made any bug ticket, from the install or from a gate, commit the board and go back to building.
2. If `gates` in the status already has `milestone-<INI-ID>`, the owner has passed this milestone before: go to step 4 and leave out the approval. Otherwise tell the owner how to run or try the result, with the exact commands from the technical spec. List the tickets added since the last gate, one line each (see below), and the decisions they have not seen (see Decisions in `cont:cont-specs`). Settle any open change request (`cont:cont-specs`, Change an approved spec). Then stop for the owner.
3. Feedback becomes tickets under the epic concerned. An epic of the current milestone, or of one already passed, can take them; a ticket under a later milestone waits for that milestone. If no epic fits, make one with `cont new epic --title '...' --parent <INI-ID> </dev/null`. Use `cont new bug` for something that works wrongly and `cont new task` for something new:

   ```
   cont new bug --title 'Empty file counts as one word' --parent EPC-001 --lane code \
     --touches src/count.py,tests/test_count.py --spec 'PRODUCT.md#count-words' <<'EOF'
   ## Description

   What happens, what should happen, and how to see it.

   ## Acceptance

   - [ ] A command to run, and the result that means it passed.

   ## Log
   EOF
   ```

   Every `cont new bug`, `cont new task` and `cont new spike` names `--touches`: the paths the work will change. When you are not sure, give the paths of the ticket where the problem was noticed or, for a gate that failed, the paths its output names. `touches` is what keeps two builders off the same file, and `cont validate` only checks for it on the way into `build`.

   A change to what the product should do is a spec change: follow `cont:cont-specs`. More than a few tickets is a re-plan: follow `cont:cont-breakdown`. Then go back to building.
4. When the owner passes the milestone, run `cont gate approve milestone-<INI-ID> </dev/null`. If there is a next milestone, run `cont milestone <next INI-ID> </dev/null`, commit the board and go on building. If not, run `cont phase release </dev/null` and commit the board. If that is refused because tickets are not done, they are blocked: stop, and tell the owner what each one needs.

## Release

1. Work down the release checklist, on the main branch. It is the file named by `release` in `<root>/pack.json`, under `${CLAUDE_PLUGIN_ROOT}/packs/<pack>/`. Run each check and note its real result. Leave the lines marked **Owner** to the owner.
2. If a line fails or needs a change to the project, such as a version number or a README, do step 3, unless the owner has said to accept it as it is. When nothing is left to fix, show the owner each one with its result, list the tickets added since the last gate, one line each (see below), and stop for their sign-off.
3. To change anything, go back. Milestone approvals stay, but the release must be approved afresh:
   - A fault or a small change: `cont phase build </dev/null`, make the tickets as in step 3 of the milestone gate, commit the board, and do Build again. It ends here once more.
   - More than a few tickets: re-plan with `cont:cont-breakdown`.
   - A change to what the product does: follow `cont:cont-specs`, Change an approved spec.
4. On the owner's yes: `cont gate approve release </dev/null`, then `cont phase done </dev/null`, then commit the board. Publishing is the owner's to do.

## Tickets added since the last gate

Tickets are added while building: bugs that reviews turned up, work a spike proposed, gates that failed. The owner has not seen them, so the milestone gate and the release list them. Commit the board first. Then this prints the file of each one, counted from the commit that recorded the last approval of a board, a milestone or a release. The approval of the specs does not count, because no tickets are listed there:

```
last="$(git -C <top> log --format=%H -G'^gate_' -- <root>/project.md | while read -r c; do
  if git -C <top> show --format= "$c" -- <root>/project.md | grep -qE '^[+]gate_(board|milestone|release)'; then echo "$c"; break; fi
done)"
if [ -n "$last" ]; then
  git -C <top> diff --name-only --diff-filter=A "$last" HEAD -- <root>/board/tickets
else
  git -C <top> ls-files -- '<root>/board/tickets/*.md'  # no such approval yet: every ticket is new
fi
```

Give each one a line: its id, its title, its status, and where it came from. If there are none, say so.

## Committing

Commit the board after tickets change status, and after a gate, phase or milestone changes. Do it once for all the changes made in the same step:

```
if [ "$(git -C <top> branch --show-current)" = "<main>" ]; then
  git -C <top> add <root>/board <root>/reviews <root>/project.md
  git -C <top> commit -m "board: <what changed>" -- <root>/board <root>/reviews <root>/project.md
else
  echo "STOP: <top> is not on <main>"
fi
```

- If it prints `STOP`, commit nothing. Tell the owner that somebody switched the branch of `<top>`, and stop.
- Every other commit in `<top>` needs the same check of the branch first, and names its paths in both commands.
- Never use `git add -A` in `<top>`. `nothing to commit` is not a fault.

## Stopping

Stop a run only when one of these holds:

- It has reached an owner gate: the specs, the board, a milestone or the release.
- Nothing is ready: every ticket left is blocked or waiting, and no agent is at work.
- The whole run needs the owner's consent for an install or a spend, or a manual step only they can do, as in Prerequisites. When only one ticket needs it, that ticket is blocked and the run carries on (`cont:cont-ticket`, Installs).
- `run_limit` in the header of `<root>/project.md` is above 0, and that many tickets have been merged in this run (see Start). The count starts again each time `/cont` starts.
- Background agents are being stopped by permission prompts. Say so, and name the commands that were refused. Do not change the settings.

Between gates, do not stop to report progress or to ask whether to go on. Ending a turn to wait for background agents is not stopping: their reports wake you.

When you stop, print this, after anything the gate says to show the owner, and nothing more:

- the phase and the milestone
- the count of tickets by status
- the blocked tickets, in three groups, leaving out empty ones:
  1. **Needs your yes:** each ticket whose reason starts `needs owner:`, with the exact command that would be run on a yes, from its Log
  2. **Blocked:** each other ticket, with its reason and what it needs from the owner
  3. **Held for a spec change:** each ticket whose reason starts `held:`, by the change request in the last `held:` line of its Log or, if it has none, in its reason. These need nothing themselves; say whether the change still waits for the owner's decision
- the one thing you need from the owner first, if any
- if the run stopped because of `run_limit`: "The run limit of <N> tickets is reached. The count starts again each time `/cont` starts, so do not restart it with `/loop` unless you mean to lift the limit."
- otherwise, in the build phase: "If a turn ends early, `/loop /cont:cont` starts it again." If `run_limit` is above 0, add: "Each start gets the whole run limit again, so a loop defeats it."

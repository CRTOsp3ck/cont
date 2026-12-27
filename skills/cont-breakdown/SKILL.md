---
name: cont-breakdown
description: Turn a cont project's approved specs into initiatives, epics and tickets, and get the owner's approval of the board. Use in the breakdown phase, or to re-plan after milestone feedback or a spec change.
---

If you have not read the `cont:cont` skill in this session, invoke it first: its hard rules, and its ways of calling the script and committing the board, hold here.

In this text, `cont` always means the full path `"${CLAUDE_PLUGIN_ROOT}/bin/cont"`, with the double quotes. `<root>` is `root`, `<top>` is `top` and `<pack>` is `pack` in `cont status --json`. `<main>` is `main` in `<top>/.cont.json`.

If `active` in `cont status --json` is not empty, tickets are still under way from the build phase. In a new session the agents that had them are gone. Before anything else, go through Resume in `cont:cont-ticket` for those tickets, and act on their agents' reports as it says while you work here. No new ticket can start in this phase.

In the `breakdown` phase, take the first line that fits:

1. `gates` in `cont status --json` has `board`: the owner has approved. Go to the steps after their yes, from step 2.
2. `<top>/.cont/replan-base` exists, or `milestone` in the status is not empty: this is a re-plan. Go to Re-plan. The milestone is set only after the owner has approved a board for the first time.
3. Otherwise do First plan. If an earlier session left part of a plan on the board, the planner carries on from it.

## First plan

1. Start one `cont:planner` agent with:
   - the full path of the script, `${CLAUDE_PLUGIN_ROOT}/bin/cont`
   - the root folder, and the path of every file listed under `specs` in `<root>/pack.json`
   - the path of `<root>/pack.json`, with its lanes, their limits, and the milestones it suggests
   - the path of the ticket template, `${CLAUDE_PLUGIN_ROOT}/packs/<pack>/templates/ticket.md`
2. Act on `STATUS` in its report:
   - `needs-spec-decision`: settle each line under `SPEC GAPS` as `cont:cont-specs` says under Change an approved spec, then send the answers to the same agent, or to a fresh one. A gap that can be settled only by adding a dependency is the owner's: keep it for step 6, have the planner plan everything that does not wait for the answer, and go on.
   - `blocked`: deal with what it names under `VALIDATE`, then send it back.
   - `ready-for-owner`: go on.
3. Run `cont validate </dev/null` yourself. It must exit with 0. Check that there is at least one milestone and that each has tickets: an empty milestone can never be completed.
4. If `LANES WITHOUT GATES` names a lane, agree gates with the owner and write them into `<root>/pack.json`, as in `cont:cont-specs`, Approve, step 2.
5. Commit the board.
6. Show the owner the path `<root>/board/BOARD.md` and a summary: the initiatives and epics, the number of tickets, the milestones in order, and where work starts. List the decisions they have not seen (`cont:cont-specs`, Decisions). Put each dependency kept from step 2 to them, with what it is for, its source, its size if known, and the other choices. Stop for approval.

   When they answer about a dependency, follow `cont:cont-specs`, How it is built. Then send the answer to the planner, go back to step 2, and show them the finished board.
7. Send any comments to the planner, and go back to step 2.

When the owner says yes to the board:

1. `cont gate approve board </dev/null`
2. `cont phase build </dev/null`. If it is refused, the message names what is missing.
3. If `milestone` is empty in `cont status --json`, run `cont milestone <INI-ID> </dev/null` with the first milestone. Otherwise leave it as it is.
4. For every ticket that is still blocked with a reason that starts `held:`, do Release held tickets in `cont:cont-specs`.
5. Run `rm -f <top>/.cont/replan-base`. Commit the board, with `<root>/pack.json` in a commit of its own if it changed. Then go on to the build phase in `cont:cont`.

## Re-plan

Use this after milestone feedback that is more than a few tickets, or after a spec change.

1. Commit the board, then keep the commit that the owner's summary will be measured from. If the file is already there, an earlier re-plan was cut short: leave it as it is.

   ```
   [ -s <top>/.cont/replan-base ] || git -C <top> rev-parse HEAD > <top>/.cont/replan-base
   ```

2. If the phase is `build`, `release` or `done`, run `cont phase breakdown </dev/null`. This clears the approvals of the board and the release. No new ticket can start until the phase is `build` again. Tickets under way can carry on.
3. Start a `cont:planner` agent with the inputs of First plan, and add: that this is a re-plan, what changed and why, and the paths of the feedback or change request. Name the current milestone. Work under it, or under one already passed, can start at once; work under a later one waits. The planner changes only tickets that have not started, held ones too: it uses `cont edit` to revise, `cont drop` to retire, `cont new` to add, and `cont restamp` where only the reference moved.
4. Tickets under `NEEDS REWORK` have started, so the planner leaves them alone. Deal with each one as `cont:cont-specs` says under Clear stale references. If one is no longer wanted at all, ask the owner whether to abandon it, and on their yes follow Abandoning a ticket in `cont:cont-ticket`.
5. Do steps 2 to 5 of First plan. The last one commits the board, so that nothing is left staged while you wait for the owner: staged board files make `cont merge` refuse.
6. Show the owner only what changed, and stop for approval. To see it:

   ```
   git -C <top> diff --find-renames "$(cat <top>/.cont/replan-base)" HEAD -- <root>/board
   ```

   It covers everything since the re-plan began, whatever was committed meanwhile. Leave out what only shows tickets under way moving on. Give the tickets added, revised and dropped, one line each with the reason. Give the tickets added since the last gate too, as `cont:cont` says, because later gates count from this one. Put any dependency kept from step 2 of First plan to them too, as its step 6 says. Send any comments to the planner, and go back to step 4.
7. On the owner's yes, do the five steps above for an approved board.

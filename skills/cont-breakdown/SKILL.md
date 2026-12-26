---
name: cont-breakdown
description: Turn a cont project's approved specs into initiatives, epics and tickets, and get the owner's approval of the board. Use in the breakdown phase, or to re-plan after milestone feedback or a spec change.
---

If you have not read the `cont:cont` skill in this session, invoke it first: its hard rules, and its ways of calling the script and committing the board, hold here.

In this text, `cont` always means the full path `"${CLAUDE_PLUGIN_ROOT}/bin/cont"`, with the double quotes. `<root>` is `root`, `<top>` is `top` and `<pack>` is `pack` in `cont status --json`. `<main>` is `main` in `<top>/.cont.json`.

If the board already has a milestone with work started or done, this is a re-plan: go to Re-plan.

## First plan

1. Start one `cont:planner` agent with:
   - the root folder, and the path of every file listed under `specs` in `<root>/pack.json`
   - the path of `<root>/pack.json`, with its lanes, their limits, and the milestones it suggests
   - the path of the ticket template, `${CLAUDE_PLUGIN_ROOT}/packs/<pack>/templates/ticket.md`
2. Act on `STATUS` in its report:
   - `needs-spec-decision`: settle each line under `SPEC GAPS` as `cont:cont-specs` says under Change an approved spec, then send the answers to the same agent, or to a fresh one.
   - `blocked`: deal with what it names under `VALIDATE`, then send it back.
   - `ready-for-owner`: go on.
3. Run `cont validate </dev/null` yourself. It must exit with 0. Check that there is at least one milestone and that each has tickets: an empty milestone can never be completed.
4. If `LANES WITHOUT GATES` names a lane, agree gates with the owner and write them into `<root>/pack.json`, as in `cont:cont-specs`, Approve, step 2.
5. Commit the board.
6. Show the owner the path `<root>/board/BOARD.md` and a summary: the initiatives and epics, the number of tickets, the milestones in order, and where work starts. List the decisions they have not seen (`cont:cont-specs`, Decisions). Stop for approval.
7. Send any comments to the planner, and go back to step 2.

When the owner says yes to the board:

1. `cont gate approve board </dev/null`
2. `cont phase build </dev/null`. If it is refused, the message names what is missing.
3. If `milestone` is empty in `cont status --json`, run `cont milestone <INI-ID> </dev/null` with the first milestone. Otherwise leave it as it is.
4. Commit the board, with `<root>/pack.json` in a commit of its own if it changed. Then go on to the build phase in `cont:cont`.

## Re-plan

Use this after milestone feedback that is more than a few tickets, or after a spec change.

1. Commit the board, so that what changes next can be seen on its own.
2. If the phase is `build`, run `cont phase breakdown </dev/null`. This clears the approval of the board. No new ticket can start until the phase is `build` again. Tickets under way can carry on.
3. Start a `cont:planner` agent with the inputs of First plan, and add: that this is a re-plan, what changed and why, and the paths of the feedback or change request. Name the current milestone: new work goes under it or a later one. The planner changes only tickets still `todo`: it uses `cont edit` to revise, `cont drop` to retire, `cont new` to add, and `cont restamp` where only the reference moved.
4. Tickets under `NEEDS REWORK` have started, so the planner leaves them alone. Deal with each one as `cont:cont-specs` says under Clear stale references.
5. Do steps 2 to 4 of First plan.
6. Show the owner only what changed, and stop for approval. To see it:

   ```
   git -C <top> add <root>/board
   git -C <top> diff --cached --find-renames -- <root>/board/tickets
   ```

   Give the tickets added, revised and dropped, one line each with the reason. Send any comments to the planner, and go back to step 4.
7. On the owner's yes, do the four steps above for an approved board.

---
name: cont-ticket
description: Run the build loop of a cont project, taking each ready ticket through building, review, integration and merge with background agents. Use in the build phase, or to resume tickets left part way.
---

If you have not read the `cont:cont` skill in this session, invoke it first: its hard rules, and its ways of calling the script, committing the board and stopping, hold here.

In this text, `cont` always means the full path `"${CLAUDE_PLUGIN_ROOT}/bin/cont"`, with the double quotes. `<root>` is `root`, `<top>` is `top` and `<pack>` is `pack` in `cont status --json`. `<main>` is `main` in `<top>/.cont.json`. `<worktree>` is the path that `cont worktree <ID>` prints. The ticket file is `<root>/board/tickets/<ID>-*.md`. Give agents absolute paths.

## Agents

- Start every agent in the background, so that several run at once. Do not give it an isolated worktree of its own: the ticket has one.
- Builder: type `cont:builder`, name `builder-<ID>`. Reviewer: type `cont:reviewer`, name `reviewer-<ID>-r<round>`. `<round>` is `review_round` in the ticket's header after the move to `in_review`.
- A reviewer is always a fresh agent. Never let the ticket's builder review it.
- "The same builder" means: send the message to that agent if it is still there. If not, start a fresh `cont:builder` under the same name with everything in the list below.
- Act when an agent reports. When there is nothing to do but wait, end the turn; the report wakes you. Never poll in a loop.
- If an agent ends without its report, or a reviewer reports `VERDICT: none`, start a fresh one once. If that fails too, block the ticket with the reason.

Give a builder:

- the job: build, or fix
- the ticket id and the path of the ticket file
- the worktree path and the name of the main branch
- the spec files and headings in `spec_refs`, and the folder `<root>/standards/`
- for a fix: the path of the review file, the log paths of the gates that failed, or the words "merge conflict with <main>"
- for a ticket somebody else began: that earlier work is on the branch, and perhaps uncommitted in the worktree, and that it must carry on from there

Give a reviewer:

- the ticket id, the path of the ticket file, and the round
- the worktree path and the name of the main branch
- the spec files and headings in `spec_refs`, and the folder `<root>/standards/`
- the review checklist, which is the file named by `review_checklist` in `<root>/pack.json`, under `${CLAUDE_PLUGIN_ROOT}/packs/<pack>/`
- the review template, `${CLAUDE_PLUGIN_ROOT}/packs/<pack>/templates/review.md`
- the paths of the earlier `<root>/reviews/<ID>/round-<N>.md` files
- its reviewer name

Never give a reviewer the builder's report.

## Resume

When you start, look at `active` in `cont status --json`. If you have no agent of your own running for a ticket there, its claim is stale: agents from an earlier session are gone. Run `cont worktree <ID> </dev/null` for its path. Read `git -C <worktree> log --oneline <main>..HEAD`, the ticket's Log and its latest review. Then, by status:

| Status | What to do |
|---|---|
| `in_progress` | Start a fresh builder. No new claim is needed. |
| `changes_requested` | `cont move <ID> in_progress </dev/null`, then start a fresh builder with what sent it back. |
| `in_review` | No `round-<round>.md` for this round: start a reviewer. Otherwise act on its `verdict`. |
| `integrating` | If a merge was left half done in the worktree, run `git -C <worktree> merge --abort`. Then do step 5. |
| `verified` | Do step 6. |

Then look at `blocked`: see Blocked tickets.

## The loop

Commit the board after every step that changes a status.

### 1. Start what is ready

Run `cont next --json </dev/null`. All the tickets it returns can run side by side. If `run_limit` is above 0, start a ticket only while the number merged in this run plus the number under way is below it. For each ticket:

```
cont worktree <ID> </dev/null
git -C <worktree> merge --ff-only <main>
cont claim <ID> --builder builder-<ID> </dev/null
```

The second command matters only when the branch was made earlier; it brings it up to date. If the claim is refused, the ticket cannot start now: run `cont worktree <ID> --remove </dev/null` and skip it. Otherwise start its builder.

### 2. The builder reports

- `STATUS: done`:
  1. For each `disputed:` line in the report, copy the line into the ticket's Log with `cont note <ID>`, in the heredoc form from `cont:cont`: `disputed: r<round> finding <n>: <evidence>`. `<n>` is the number of the finding in the review. The reviewer reads the Log and must uphold or withdraw each one.
  2. `cont move <ID> in_review </dev/null`
  3. Start a fresh reviewer.

  If the move is refused because the review rounds are used up, run `cont move <ID> blocked --reason "review rounds used: <open findings in one line>" </dev/null` and carry on with other tickets.
- `STATUS: needs-spec-decision`: see Spec conflicts.
- `STATUS: blocked`: `cont move <ID> blocked --reason "<why, in one line>" </dev/null`.

Keep what is under `NOTICED`. If it is a real fault, make a bug ticket for it under the current milestone.

### 3. The reviewer reports `VERDICT: fail`

```
cont move <ID> changes_requested </dev/null
cont move <ID> in_progress </dev/null
```

If a finding starts with `spec:`, see Spec conflicts. Otherwise send the path of the review file to the same builder, as a fix. When it reports, do step 2 again.

### 4. The reviewer reports `VERDICT: pass`

Run `cont move <ID> integrating </dev/null`. Minor findings do not hold a pass back.

- Refused because the integration lane is full: leave it in `in_review` and try again after the next status change.
- Refused because the code changed after the review: make the two moves of step 3, then `cont move <ID> in_review </dev/null`, and start a fresh reviewer for the new round. The builder has nothing to do.

### 5. Integrate

Do this yourself, one ticket at a time, and take each through step 6 before you begin the next. Otherwise every merge sends the others back.

```
git -C <worktree> merge --no-edit <main>
cont check <ID> --stage integration --cwd <worktree> </dev/null
cont move <ID> verified </dev/null
```

Gates can take longer than a shell call may last. Run the check in the background and act when it ends. A run that was cut off is not a result: run it again.

- **The merge conflicts:** run `git -C <worktree> merge --abort`. Never resolve it yourself. Send the ticket back with the reason `conflicts with <main>`.
- **The check says `gates failed`:** send it back with the reason `integration gates failed`. The log paths are in `<root>/reviews/<ID>/round-<round>.integration.checks.json`, under `log`, relative to `<root>`. Give the builder those.
- **The check refuses because of uncommitted changes, or because the checkout changed during the run:** send it back with that message as the reason. Do not clean up the files yourself.
- **The move to `verified` is refused:** do what the message says.

To send a ticket back:

```
cont move <ID> changes_requested --reason "<reason>" </dev/null
cont move <ID> in_progress </dev/null
```

Then give it to the same builder as a fix. It goes through review again, in a new round.

### 6. Merge

Commit the board first. Then run `cont merge <ID> </dev/null`. This is the only way to `done`.

- Success: run `cont worktree <ID> --remove </dev/null` and commit the board. If the removal is refused, leave the worktree and carry on. Keep the branch. Add one to the count of tickets merged in this run.
- Refused because `<main>` moved: `cont move <ID> integrating </dev/null`, then step 5 again.
- Refused because the branch changed after verification: send it back, as in step 5.
- Refused because `<top>` is not on `<main>`, a merge is in progress there, or git would overwrite changes: these are the owner's files. Do not stash or discard them. Tell the owner, and stop if nothing else can go on.

If the ticket was a spike, read its findings file under `<root>/specs/decisions/`, now on the main branch, and create the tickets it proposes with `cont new`, under the current milestone or a later one. If they change what was planned, re-plan with `cont:cont-breakdown` instead.

### 7. Go round again

After every report and every status change, go back to step 1 and start whatever is now ready. Leave the loop only when:

- `milestone_complete` is true in `cont status --json`: go to the milestone gate in `cont:cont`.
- A reason under Stopping in `cont:cont` holds. An empty `cont next` is not one while an agent is still at work.

## Spec conflicts

1. `cont move <ID> blocked --reason "spec: <the question in one line>" </dev/null`
2. Follow `cont:cont-specs`, Change an approved spec: write the change request, and see who decides. Other tickets carry on meanwhile.
3. When it is settled, unblock the ticket, as below, and tell the builder the answer and where it is written.

## Blocked tickets

A blocked ticket goes back to the status it had with `cont unblock <ID> </dev/null`. Then treat it as in the Resume table. One that goes back to `todo` starts again through step 1. If the unblock is refused because there is no free slot, try again later.

Look at every blocked ticket when you start, and again before you stop because nothing is ready:

- **Its cause is gone,** for example because the spec question is answered: unblock it.
- **It needs a path outside its `touches`:** a ticket that has started cannot be edited. Make a new ticket for the change to that path, under the current milestone. Once that is `done`, unblock this one, run `git -C <worktree> merge --no-edit <main>`, and start its builder.
- **Its review rounds are used up:** only the owner can grant more. Tell them the open findings at the next stop. On their yes to that ticket, run `cont unblock <ID> --rounds <N> </dev/null`. If the builder has already fixed the last findings, go to step 2 and submit it.
- **Anything else** is for the owner, at the next stop.

A ticket that is `todo` and no longer wanted is retired with `cont drop <ID> --reason "<why>" </dev/null`. First run `cont worktree <ID> --remove </dev/null`, because a `dropped` ticket's worktree can no longer be removed.

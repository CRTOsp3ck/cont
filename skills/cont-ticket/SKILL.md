---
name: cont-ticket
description: Run the build loop of a cont project, taking each ready ticket through building, review, integration and merge with background agents. Use in the build phase, or to resume tickets left part way.
---

If you have not read the `cont:cont` skill in this session, invoke it first: its hard rules, and its ways of calling the script, committing the board and stopping, hold here.

In this text, `cont` always means the full path `"${CLAUDE_PLUGIN_ROOT}/bin/cont"`, with the double quotes. `<root>` is `root`, `<top>` is `top` and `<pack>` is `pack` in `cont status --json`. `<main>` is `main` in `<top>/.cont.json`. `<worktree>` is the path that `cont worktree <ID>` prints. The ticket file is `<root>/board/tickets/<ID>-*.md`. Give agents absolute paths. `"$text"` is a one-line text read in as `cont:cont` shows under Calling the script.

## Agents

- Start every agent in the background, so that several run at once. Do not give it an isolated worktree of its own: the ticket has one.
- Builder: type `cont:builder`, name `builder-<ID>`. Reviewer: type `cont:reviewer`, name `reviewer-<ID>-r<round>`. `<round>` is `review_round` in the ticket's header after the move to `in_review`.
- A reviewer is always a fresh agent. Never let the ticket's builder review it.
- "The same builder" means: send the message to that agent if it is still there. If not, start a fresh `cont:builder` under the same name with everything in the list below.
- Act when an agent reports. When there is nothing to do but wait, end the turn; the report wakes you. Never poll in a loop.
- If an agent ends without its report, look at what it left before you replace it:
  - Reviewer: if `<root>/reviews/<ID>/round-<round>.md` is there, the review counts. Act on its `verdict`, as in Resume.
  - Builder: look at `git -C <worktree> log --oneline <main>..HEAD` and `git -C <worktree> status --short`, and tell the fresh builder what is there.

  Then start a fresh one, once. Do the same when a reviewer reports `VERDICT: none`, unless its `NOTE` asks for an install (see Installs). If the second one fails too, block the ticket with the reason.

Give a builder:

- the full path of the script, `${CLAUDE_PLUGIN_ROOT}/bin/cont`
- the job: build, or fix
- the ticket id and the path of the ticket file
- the worktree path and the name of the main branch
- the spec files and headings in `spec_refs`, and the folder `<root>/standards/`
- for a fix, what sent it back: the path of the review file, the log paths of the gates that failed, the words "merge conflict with <main>", "uncommitted changes" with the message that named them, or "the spec changed" with the headings that changed
- the install rule, below
- for a ticket somebody else began: that earlier work is on the branch, and perhaps uncommitted in the worktree, and that it must carry on from there

Give a reviewer:

- the full path of the script, `${CLAUDE_PLUGIN_ROOT}/bin/cont`
- the ticket id, the path of the ticket file, and the round
- the worktree path and the name of the main branch
- the spec files and headings in `spec_refs`, and the folder `<root>/standards/`
- the review checklist, which is the file named by `review_checklist` in `<root>/pack.json`, under `${CLAUDE_PLUGIN_ROOT}/packs/<pack>/`
- the review template, `${CLAUDE_PLUGIN_ROOT}/packs/<pack>/templates/review.md`
- the paths of the earlier `<root>/reviews/<ID>/round-<N>.md` files
- the install rule, below
- its reviewer name

Never give a reviewer the builder's report.

The install rule, word for word: "Install project dependencies only from the project's own manifest or lock file, and only inside the worktree. Do not install anything system-wide or global, or a dependency that the approved technical spec does not name. If you need one, stop and report exactly what is needed, the command that installs it, its source, its size if you know it, and why."

## Resume

When you start, look at `active` in `cont status --json`. Before you call a claim stale, list the agents running in this session; do not go by memory. If the ticket's builder or reviewer, by the names under Agents, is still running, the claim is not stale: leave the ticket to it. If neither is, the claim is stale: agents from an earlier session are gone. Run `cont worktree <ID> </dev/null` for its path. Read `git -C <worktree> log --oneline <main>..HEAD`, the ticket's Log and its latest review. Then, by status:

| Status | What to do |
|---|---|
| `in_progress` | Start a fresh builder, with the job as below. No new claim is needed. |
| `changes_requested` | `cont move <ID> in_progress </dev/null`, then as `in_progress`. |
| `in_review` | No `round-<round>.md` for this round: start a reviewer. Otherwise act on its `verdict`. |
| `integrating` | If a merge was left half done in the worktree, run `git -C <worktree> merge --abort`. Then do step 5. |
| `verified` | Do step 6. |

The builder's job depends on `review_round` in the ticket's header:

- 0: the job is **build**.
- 1 or more: the job is **fix**. `<N>` is `review_round`: look only at the files of that round, in `<root>/reviews/<ID>/`, and never at an older one. Check in this order, and give the builder everything that fits:
  1. `round-<N>.lane.checks.json` has `"ok": false`: its `log` paths, which are relative to `<root>`.
  2. `round-<N>.md` has `verdict: fail`: its path.
  3. `round-<N>.md` has `verdict: pass`, and the Log has a line `changes_requested from ...` dated no earlier than `ran_at` in `round-<N>.lane.checks.json`: that line. If it is about the integration gates, add the `log` paths from `round-<N>.integration.checks.json`.
  4. The Log has a line dated no earlier than that `ran_at` that starts `restamped:`, or starts `edited:` and names `spec`: the words "the spec changed", with the headings in `spec_refs`.
  5. Nothing fits: tell it that earlier fixes are on the branch, and that it must check them, finish them and hand over.

A ticket that you unblock goes through the same table and list.

Then look at `blocked`: see Blocked tickets.

## The loop

Commit the board after every step that changes a status.

### 1. Start what is ready

Run `cont next --json </dev/null`. All the tickets it returns can run side by side. Tickets held by a spec change are blocked, so it never returns them (see Spec conflicts).

If `run_limit` in `<root>/project.md` is above 0, start or unblock a ticket only while the number merged in this run plus the number under `active` is below it. The number merged is `done` under `counts` minus the number in `<top>/.cont/run-start`. Blocked tickets do not count.

For each ticket you start:

```
cont worktree <ID> </dev/null
git -C <worktree> merge --ff-only <main>
cont claim <ID> --builder builder-<ID> </dev/null
```

The second command matters only when the branch was made earlier; it brings it up to date. If `cont worktree` fails because of git (the message says `git worktree ... failed`, or the exit code is not 1), another agent may have been changing worktrees at the same moment: run it once more. If it fails again, block the ticket, so that the owner sees it at the next stop and `cont next` stops offering it. Run `cont move <ID> blocked --reason "$text" </dev/null` with the text `worktree failed: <the message in one line>`, and go on with the other tickets. If `cont worktree` is refused for any other reason, such as a leftover folder in the way or a worktree on another branch, block the ticket in the same way at once: a second run would not help. Only a ticket that the message calls dropped or unknown needs no block: skip it. If the claim is refused, the ticket cannot start now: run `cont worktree <ID> --remove </dev/null` and skip it. Otherwise start its builder.

### 2. The builder reports

- `STATUS: done`:
  1. For each `disputed:` line in the report, copy the line into the ticket's Log with `cont note <ID> "$text" </dev/null`: `disputed: r<round> finding <n>: <evidence>`. `<n>` is the number of the finding in the review. The reviewer reads the Log and must uphold or withdraw each one.
  2. `cont move <ID> in_review </dev/null`
  3. Start a fresh reviewer.

  Any move to `in_review` in this skill can be refused because the failed rounds have reached the limit. A round counts if it had a failed review, a failed lane check or a failed integration check; for a check, its latest run in the round decides. A round that was opened again only because of a conflict with `<main>`, a commit made after the review or a change of spec references does not count. Then run `cont move <ID> blocked --reason "$text" </dev/null` with the text `review rounds used: <open findings, or the gates that failed>`, and carry on with other tickets.
- `STATUS: needs-spec-decision`: see Spec conflicts.
- `STATUS: blocked`:
  - It needs a path outside its `touches`: see Another path.
  - It needs an install: see Installs.
  - Anything else: `cont move <ID> blocked --reason "$text" </dev/null`, with the reason it gives.

Keep what is under `NOTICED`. If it is a real fault, make a bug ticket for it under the epic concerned with `cont new bug`, as in step 3 of the milestone gate in `cont:cont`. Always give `--touches`: the paths the fix will change or, when you are not sure, the paths of the ticket where the problem was noticed. `touches` is what keeps two builders off the same file, and `cont validate` only checks for it on the way into `build`.

### 3. The reviewer reports `VERDICT: fail`

```
cont move <ID> changes_requested </dev/null
cont move <ID> in_progress </dev/null
```

If a finding starts with `spec:`, see Spec conflicts. Otherwise send the path of the review file to the same builder, as a fix. When it reports, do step 2 again.

### 4. The reviewer reports `VERDICT: pass`

Run `cont move <ID> integrating </dev/null`. Minor findings do not hold a pass back.

- Refused because the integration lane is full: leave it in `in_review` and try again after the next status change.
- Refused because it needs a passing lane check, or the check is not of the tip: run `cont check <ID> --cwd <worktree> </dev/null` yourself. If it passes, make the move again. If gates fail, make the two moves of step 3 and give the builder the `log=` paths it printed. If it is refused because of uncommitted changes, have the builder commit or ignore those files; the code has then changed after the review, which is the next case.
- Refused because the code changed after the review: make the two moves of step 3, then `cont move <ID> in_review </dev/null`, and start a fresh reviewer for the new round. The builder has nothing to do. This means another review, but it does not count towards the round limit: only failed rounds do.
- Refused because the spec references changed after the review: the pass no longer counts. Make the two moves of step 3, and give the ticket to the same builder as a fix, with the words "the spec changed" and the headings that changed. It goes through review again.

### 5. Integrate

Do this yourself, one ticket at a time, and take each through step 6 before you begin the next. Otherwise every merge sends the others back.

```
before="$(git -C <worktree> rev-parse HEAD)"
git -C <worktree> merge --no-edit <main> && git -C <worktree> diff --name-only "$before" HEAD
```

The last command lists the files the merge changed. If the project's manifest or lock file is among them, install from it in the worktree before the check, with the install command from the technical spec and one that keeps to the lock file if there is one. The install rule holds for you too. If you took the ticket up here after a break, you cannot tell what an earlier merge changed, so install in any case. Then:

```
cont check <ID> --stage integration --cwd <worktree> </dev/null
cont move <ID> verified </dev/null
```

Gates can take longer than a shell call may last. Run the check in the background and act when it ends. A run that was cut off is not a result: run it again.

- **The merge conflicts:** run `git -C <worktree> merge --abort`. Never resolve it yourself. Send the ticket back with the reason `conflicts with <main>`.
- **Git refuses to start the merge** because of uncommitted or untracked files: send the ticket back with the reason `uncommitted changes: <the paths git names>`. Do not clean them up yourself.
- **The check says `gates failed`:** send it back with the reason `integration gates failed`. Give the builder the path after `log=` on the line of each failed gate.
- **The check refuses because of uncommitted changes, or because the checkout changed during the run:** send it back with that message as the reason. Do not clean up the files yourself.
- **The move to `verified` is refused because the spec references changed after the review:** send it back with the reason `spec references changed`, and give the builder "the spec changed" with the headings that changed.
- **The move to `verified` is refused for another reason:** do what the message says.

To send a ticket back:

```
cont move <ID> changes_requested --reason "$text" </dev/null
cont move <ID> in_progress </dev/null
```

Then give it to the same builder as a fix. It goes through review again, in a new round. The round that ended here counts towards the round limit if its integration check failed. One sent back only because of a conflict, a late commit or a change of spec references does not: only failed rounds do.

### 6. Merge

Commit the board first. Changes under `<root>/board`, `<root>/reviews` and `<root>/project.md`, staged or not, are the kit's own: commit them, and never treat them as the owner's files. Then run `cont merge <ID> </dev/null`. This is the only way to `done`.

- Success: run `cont worktree <ID> --remove </dev/null` and commit the board. If the removal is refused, leave the worktree and carry on. Keep the branch.
- Refused because `<main>` moved: `cont move <ID> integrating </dev/null`, then step 5 again.
- Refused because the branch changed after verification, or because the spec references changed after the review: send it back, as in step 5.
- Refused because git would overwrite changes: look at `git -C <top> status --short`. If it lists any of the kit's own files, commit the board and run the merge again. If it is refused again, the changes are the owner's: do as in the next line.
- Refused because `<top>` is not on `<main>`, a merge is in progress there, or git would overwrite the owner's changes: these are the owner's files. Do not stash or discard them. Tell the owner, and stop if nothing else can go on.

If the ticket was a spike, read its findings file under `<root>/specs/decisions/`, now on the main branch, and create the tickets it proposes with `cont new`, under the epics concerned. Give each one `--touches`, for the reason in step 2: the paths its work will change or, when you are not sure, the paths the findings name. If they change what was planned, re-plan with `cont:cont-breakdown` instead.

### 7. Go round again

After every report and every status change, go back to step 1 and start whatever is now ready. Leave the loop only when:

- `milestone_complete` is true in `cont status --json`, `cont next` returns nothing and `active` is empty: go to the milestone gate in `cont:cont`.
- A reason under Stopping in `cont:cont` holds. An empty `cont next` is not one while an agent is still at work.

## Spec conflicts

1. `cont move <ID> blocked --reason "$text" </dev/null`, with the text `spec: <the question>`. If it can be settled only with a dependency that the technical spec does not name, whatever the question was about, follow Installs instead.
2. Follow `cont:cont-specs`, Change an approved spec: write the change request, and see who decides.
3. If the owner decides, hold the `todo` tickets that the change affects: tickets that do not reference the sections being changed carry on; tickets that do are blocked until the re-plan is approved, or the owner refuses the change. For each one:

   ```
   cont move <ID> blocked --reason "held: spec change <change request file name>" </dev/null
   cont note <ID> "held: spec change <change request file name>" </dev/null
   ```

   A ticket references a section if its `spec_refs` name that heading, or one that the section sits under. Hold a new ticket in the same way if it references one.
4. When it is settled, unblock the ticket, as below, and tell the builder the answer and where it is written.

## Another path

A started ticket may take more paths, if no other ticket holds them. Give its old paths and the new one, because the list may only grow:

```
cont edit <ID> --touches <old paths>,<new path> </dev/null
```

- Success: tell the same builder to carry on.
- Refused because the paths overlap those of another ticket: block this one with the text `needs <path>, held by <the other ID>`. When the other is `done` or `dropped`, run the edit again, then unblock this one. The builder needs the other ticket's work, so run `git -C <worktree> merge --no-edit <main>`:
  - It works: give the builder the job it had, as in Resume, and tell it to carry on from where it stopped.
  - It conflicts: run `git -C <worktree> merge --abort`. Then do as in the next line.
  - Git refuses to start it, because of uncommitted work: change nothing. Give the builder the job it had, with the words "merge <main> first". It commits its work, merges, and then carries on with the job. This is not a "merge conflict" fix, which would leave the ticket half built.

## Installs

When a builder or a reviewer needs something the install rule does not allow, or something that costs money, install nothing. Block the ticket and carry on with every other one:

1. `cont move <ID> blocked --reason "$text" </dev/null`, with the text `needs owner: install <what>, <source>, <size if known>`, or `needs owner: spend <amount> on <what>`.
2. `cont note <ID> "$text" </dev/null`, with the text `on a yes: <the exact command>`, so that a later session still has it.

The owner sees it in the next stop message. After a yes to that ticket: if it is a project dependency, first write it into the technical spec, with a decision record that says the owner approved it and when (`cont:cont-specs`, How it is built), and the builder installs it. Otherwise run the command yourself. Then unblock the ticket. After a no, tell the owner what cannot be built without it.

## Blocked tickets

A blocked ticket goes back to the status it had with `cont unblock <ID> </dev/null`. Then treat it as in the Resume table. One that goes back to `todo` starts again through step 1. If the unblock is refused because there is no free slot, try again later.

Look at every blocked ticket when you start, and again before you stop because nothing is ready:

- **Its cause is gone,** for example because the spec question is answered: unblock it.
- **It starts with `held:`:** in the `build` phase, look at the change request it waits for: the one in the last `held:` line of its Log or, if it has none, in its reason. If that is no longer `Status: open`, an earlier session stopped before it released the ticket: do Release held tickets in `cont:cont-specs`. Otherwise leave it.
- **It starts with `needs owner:`:** leave it until the owner has said yes or no. See Installs.
- **It waits for a path another ticket holds:** see Another path.
- **Its failed rounds have reached the limit:** only the owner can grant more. Tell them the open findings, or the gates that keep failing, at the next stop. On their yes to that ticket, run `cont unblock <ID> --rounds <N> </dev/null`. If the builder has already fixed the last findings, go to step 2 and submit it.
- **It starts with `worktree failed:`:** tell the owner the message at the next stop. Once the cause is gone, unblock it.
- **Anything else** is for the owner, at the next stop.

A ticket that is `todo` and no longer wanted is retired with `cont drop <ID> --reason "$text" </dev/null`, which makes it `dropped`.

## Abandoning a ticket

A ticket where work has started can be given up only when the owner said in chat, in this session, to abandon that ticket. Otherwise it holds up its milestone for ever, so ask at the next stop.

1. Stop its agent, if one is at work. Run `cont worktree <ID> </dev/null` and keep the path: it is refused once the ticket is dropped.
2. `cont drop <ID> --reason "$text" --abandon </dev/null`. If it is refused because other tickets depend on it, change their deps with `cont edit` or drop them first.
3. If `git -C <worktree> status --short` prints anything, keep the unfinished work on the ticket's own branch. Never discard it:

   ```
   git -C <worktree> add -A
   git -C <worktree> commit -m "wip: abandoned <ID>"
   ```

4. `cont worktree <ID> --remove </dev/null`. Leave the branch. Commit the board.

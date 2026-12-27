---
name: cont-specs
description: Draft, revise and get approval for a cont project's specs, or change a spec that is already approved. Use in the specs phase, or when a ticket or the owner shows that a spec is wrong or silent.
---

If you have not read the `cont:cont` skill in this session, invoke it first: its hard rules, and its ways of calling the script and committing the board, hold here.

In this text, `cont` always means the full path `"${CLAUDE_PLUGIN_ROOT}/bin/cont"`, with the double quotes. `<root>` is `root`, `<top>` is `top` and `<pack>` is `pack` in `cont status --json`. `<main>` is `main` in `<top>/.cont.json`.

## Where to start

If `active` in `cont status --json` is not empty, tickets are still under way from the build phase. In a new session the agents that had them are gone. Before anything else, go through Resume in `cont:cont-ticket` for those tickets, and act on their agents' reports as it says while you work here. No new ticket can start in this phase.

In the `specs` phase, take the first line that fits:

1. `gates` in `cont status --json` has `specs`: the owner has approved. Go to Approve, step 2.
2. Files named under `specs` in `<root>/pack.json` are already in `<root>/specs/`: do Draft as a revision. Tell the writer that the drafts exist and must be revised, not written afresh, and give it the path of every open change request (see Change an approved spec).
3. Otherwise do Draft from the beginning.

## Draft

1. Read `specs` in `<root>/pack.json`. Each entry has a `file`, which goes in `<root>/specs/`, and a `template`, which is in `${CLAUDE_PLUGIN_ROOT}/packs/<pack>/`.
2. Start one `cont:spec-writer` agent with:
   - the full path of the script, `${CLAUDE_PLUGIN_ROOT}/bin/cont`
   - the root folder, and the path of the brief, `<root>/brief.md`
   - for each spec: the path of its template and the path to write
   - any answers the owner has already given
   - for a revision: that the drafts exist, and the path of every open change request
3. Its report starts with `OPEN QUESTIONS`. Put them to the owner one at a time, each with its choices and the writer's suggestion. Tell the owner everything under `CANNOT DELIVER`.
4. Send the answers to the same agent, or to a fresh one with the same inputs if it is gone. Repeat until the report says `STATUS: ready-for-owner` and there are no open questions left.
5. Give the owner the paths under `FILES` and ask them to read and approve. Say that approving the technical spec also allows the project dependencies it names to be installed inside the project. Send their comments back to the agent as in step 4. Silence, or an answer to something else, is not approval.

## Approve

When the owner says yes to the specs:

1. `cont gate approve specs </dev/null`
2. If a lane under `gates` in `<root>/pack.json` has no gates, propose them from the build and test commands in the technical spec. Skip this if every lane has some. Write them in once the owner confirms, in the form `{"name": "tests", "cmd": "npm test", "timeout": 600}`. `cont phase build` is refused until every lane in use has gates. Add the build output they create to `.gitignore`.
3. `cont phase breakdown </dev/null`
4. In each open change request that the new text settles, change the last line to `Status: settled <date>`.
5. Commit the specs, after checking the branch as `cont:cont` says under Committing. Then commit the board:

   ```
   git -C <top> add <root>/specs <root>/pack.json
   git -C <top> commit -m "specs: approved by the owner" -- <root>/specs <root>/pack.json
   ```

   Add `.gitignore` to both lists of paths if you changed it.

## Change an approved spec

Keep heading text as it is where you can, because tickets point at headings. If one must change, every open ticket that points at it needs the new one: see Clear stale references.

First write `<root>/specs/changes/<date>-<slug>.md`: what is wrong or missing, which ticket showed it, what should change, and why. Give the sections it changes as `FILE#slug`, and end with the line `Status: open`. To find the open ones later:

```
grep -rl "^Status: open" <root>/specs/changes
```

Commit it. Then:

**What the product does** (the product spec, or anything the user would notice, or a cost): the owner decides.

1. Ask the owner at the next stop, or now if they are here. Until then, and until the re-plan is approved, one rule holds: **tickets that do not reference the sections being changed carry on; tickets that do are blocked until the re-plan is approved, or the owner refuses the change.** For each `todo` ticket that does:

   ```
   cont move <ID> blocked --reason "held: spec change <change request file name>" </dev/null
   cont note <ID> "held: spec change <change request file name>" </dev/null
   ```

   The last `held:` line in the Log always says what the ticket waits for now. `cont next` then leaves it out, and the planner can still revise or drop it. A ticket references a section if its `spec_refs` name that heading, or one that the section sits under. Hold a new ticket in the same way if it references one.
2. Once they have decided, go back to the specs. In `build`, wait until `cont next --json` returns nothing and `active` is empty, unless the owner wants the change now. Nothing new can start until the project is in `build` again; tickets under way carry on. In `breakdown`, `release` or `done`, go back at once.
3. Run `cont phase specs </dev/null`. This clears the approvals of the specs, the board and the release. Commit the board. Do Draft as a revision, and Approve. Then re-plan with `cont:cont-breakdown`, which unblocks the held tickets once the owner has approved the board.

If the owner decides against the change, set its last line to `Status: refused <date>`, write their answer in it, and commit it. Unblock the ticket that raised it with `cont unblock <ID> </dev/null`, and do Release held tickets.

**Release held tickets.** Before you unblock a ticket whose reason starts `held:`, compare its `spec_refs` with the sections in every change request about what the product does that is still `Status: open`:

- None of them covers it: `cont unblock <ID> </dev/null`.
- One still covers it: leave it blocked. Record that one, unless the last `held:` line of its Log already names it: `cont note <ID> "held: spec change <change request file name>" </dev/null`. The reason of a blocked ticket cannot be changed, so this line says what it waits for now.

**How it is built** (the technical spec only): you may decide, **except when the decision adds a dependency.** That needs the owner's yes before it goes into the spec, however the question came up, because agents install what the spec names. If you can settle the question without a new dependency, you may. Otherwise:

- A ticket needs it: block it with `needs owner:`, as `cont:cont-ticket` says under Installs. The run carries on.
- The planner needs it: put it to the owner with the board, as `cont:cont-breakdown` says.
- After a yes, do the steps below. The decision record also has the line `Approved by the owner: <date>`, and ends with `Shown to owner: <date>`.
- After a no, set the change request to `Status: refused <date>`, with their answer in it.

The steps:

1. Write the decision in `<root>/specs/decisions/<date>-<slug>.md`: the question, the choice, the reason, and a last line `Shown to owner: no`.
2. Update the text in the technical spec, under the same heading.
3. Clear stale references, as below.
4. Set the last line of the change request to `Status: settled <date>`. Commit `<root>/specs` with a message starting `specs:`, then the board.
5. If a ticket was blocked on the question, unblock it as `cont:cont-ticket` says.

## Clear stale references

Run `cont validate </dev/null`. For every open ticket it lists `stale-spec-ref` when a section has changed, and `missing-spec-section` when a heading is gone. Each must be cleared before `cont phase build` will pass. Read the new section first, because clearing the warning hides it for good. There are two ways to clear it:

```
cont restamp <ID> </dev/null
cont edit <ID> --spec 'FILE#slug' --spec 'FILE#other-slug' </dev/null
```

Use the first when the headings are the same. Use the second when a heading moved or the ticket needs other sections: it replaces the whole list, so give every section the ticket needs. By the ticket's status:

- `todo`, or blocked before it was started: clear it. If the ticket is no longer right as written, revise it with `cont edit`.
- `in_progress` or `changes_requested`: tell its builder what changed, and clear it.
- Blocked after it was started: clear it now, and give the builder the new text when you unblock the ticket.
- `in_review` with no review of this round yet: let the reviewer report first, because the review is recorded against the references the ticket has at that moment. Then clear it. After a fail, give the builder the new text with the findings. After a pass, do as in the next line.
- `in_review` with a pass, `integrating` or `verified`: clear it. The pass is then stale, and the script refuses to take the ticket on until it has been reviewed again. Send it back, and give the builder the new text as a fix, with the words "the spec changed":

  ```
  cont move <ID> changes_requested --reason "spec references changed" </dev/null
  cont move <ID> in_progress </dev/null
  ```

Finished tickets are not listed. If finished work no longer matches the new text, make a ticket for the difference, with `--touches`, as step 3 of the milestone gate in `cont:cont` says.

## Decisions

At every owner gate, find the decisions the owner has not seen:

```
grep -rl "Shown to owner: no" <root>/specs/decisions
```

List each in one line with its path. Then change its last line to `Shown to owner: <date>` and commit `<root>/specs/decisions`. If the owner disagrees with one, treat it as a change to an approved spec.

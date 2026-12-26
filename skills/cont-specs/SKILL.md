---
name: cont-specs
description: Draft, revise and get approval for a cont project's specs, or change a spec that is already approved. Use in the specs phase, or when a ticket or the owner shows that a spec is wrong or silent.
---

If you have not read the `cont:cont` skill in this session, invoke it first: its hard rules, and its ways of calling the script and committing the board, hold here.

In this text, `cont` always means the full path `"${CLAUDE_PLUGIN_ROOT}/bin/cont"`, with the double quotes. `<root>` is `root`, `<top>` is `top` and `<pack>` is `pack` in `cont status --json`. `<main>` is `main` in `<top>/.cont.json`.

## Draft

1. Read `specs` in `<root>/pack.json`. Each entry has a `file`, which goes in `<root>/specs/`, and a `template`, which is in `${CLAUDE_PLUGIN_ROOT}/packs/<pack>/`.
2. Start one `cont:spec-writer` agent with:
   - the root folder, and the path of the brief, `<root>/brief.md`
   - for each spec: the path of its template and the path to write
   - any answers the owner has already given
   - for a change: the path of the change request
3. Its report starts with `OPEN QUESTIONS`. Put them to the owner one at a time, each with its choices and the writer's suggestion. Tell the owner everything under `CANNOT DELIVER`.
4. Send the answers to the same agent, or to a fresh one with the same inputs if it is gone. Repeat until the report says `STATUS: ready-for-owner` and there are no open questions left.
5. Give the owner the paths under `FILES` and ask them to read and approve. Send their comments back to the agent as in step 4. Silence, or an answer to something else, is not approval.

## Approve

When the owner says yes to the specs:

1. `cont gate approve specs </dev/null`
2. If a lane under `gates` in `<root>/pack.json` has no gates, propose them from the build and test commands in the technical spec. Write them in once the owner confirms, in the form `{"name": "tests", "cmd": "npm test", "timeout": 600}`. `cont phase build` is refused until every lane in use has gates. Add the build output they create to `.gitignore`.
3. `cont phase breakdown </dev/null`
4. Commit the specs, then the board:

   ```
   git -C <top> add <root>/specs <root>/pack.json
   git -C <top> commit -m "specs: approved by the owner"
   ```

   Add `.gitignore` to the first command if you changed it.

## Change an approved spec

**Never rename or remove a heading that a ticket points at**, even a finished ticket. The script cannot point a started ticket at another heading, so `cont phase build` is then refused until the old heading is back. To drop a feature, keep its heading and write under it that it was removed, and why.

First write `<root>/specs/changes/<date>-<slug>.md`: what is wrong or missing, which ticket showed it, what should change, and why. Then:

**What the product does** (the product spec, or anything the user would notice, or a cost): the owner decides.

1. Let other tickets carry on. Ask the owner at the next stop, or now if they are here.
2. Once they have decided, start no new tickets. Let the ones under way finish or become blocked.
3. By phase:
   - `build`: run `cont phase specs </dev/null`. This clears the approvals of the specs and the board. Do Draft and Approve again, then re-plan with `cont:cont-breakdown`.
   - `breakdown`: the script has no way back to `specs`. Stay in this phase. Have the `cont:spec-writer` agent revise the files, get the owner's yes to the new text in chat, commit the specs, and carry on with the breakdown.
   - `release`: the script has no way back. Tell the owner, and stop.

**How it is built** (the technical spec only): you may decide.

1. Write the decision in `<root>/specs/decisions/<date>-<slug>.md`: the question, the choice, the reason, and a last line `Shown to owner: no`.
2. Update the text in the technical spec, under the same heading.
3. Clear stale references, as below.
4. Commit `<root>/specs` with a message starting `specs:`, then the board.
5. If a ticket was blocked on the question, unblock it as `cont:cont-ticket` says.

## Clear stale references

Run `cont validate </dev/null`. It lists a `stale-spec-ref` for every ticket whose section has changed, finished ones too, and each must be cleared before `cont phase build` will pass. Read the new section, then, by the ticket's status:

- `todo`, or blocked before it was started: if it is still right as written, run `cont restamp <ID> </dev/null`. If not, revise it with `cont edit`, giving `--spec 'FILE#slug'` again for every section it needs, which also records the new version.
- `in_progress` or `changes_requested`: tell its builder what changed, then `cont restamp <ID> </dev/null`.
- Any later status: if the work no longer matches the spec, first make a ticket for the difference, under the current milestone and with `--deps <ID>` if that ticket is not `done`. Then `cont restamp <ID> </dev/null`.

Restamp only after you have read the section. Restamping hides the warning for good.

## Decisions

At every owner gate, find the decisions the owner has not seen:

```
grep -rl "Shown to owner: no" <root>/specs/decisions
```

List each in one line with its path. Then change its last line to `Shown to owner: <date>` and commit `<root>/specs/decisions`. If the owner disagrees with one, treat it as a change to an approved spec.

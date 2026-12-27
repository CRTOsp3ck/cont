# Review checklist

Go through every line. Each "no" is a finding.

## Does it do what was asked?

- The change matches the spec sections named in the ticket, including limits and error cases.
- Every Acceptance line was checked by running it, and gave the result it asks for.
- Nothing the ticket asks for is missing, and nothing was added that it does not ask for.

## Is it sound?

- It handles empty, missing, wrong and very large input where that can happen.
- Existing behaviour still works. Callers of changed code were looked at.
- Errors reach someone who can act on them.
- There are no secrets or personal data in the change.

## Is it tested?

- Tests cover each change in behaviour.
- Those tests fail without the change.
- No test was weakened, skipped or deleted to get a pass.

## Does it follow the rules?

- The project's standards are followed.
- Every changed file is inside the ticket's `touches`. The one exception is a `.gitignore` line for build output.
- No file in the board or reviews folder was edited on the branch.

## Severity

- `blocker`: it does not work, loses data, opens a security hole, fails a gate, or edits the board or reviews folder.
- `major`: a spec point or acceptance line is not met, a behaviour has no test, a likely case breaks, a changed file is outside `touches`, or a standard is broken in a way that will cost time later.
- `minor`: worth fixing, but safe to merge as it is.

## Spikes

A spike ends in a findings document, not product code. Skip the test lines and ask one thing: is the question answered well enough to act on? If not, that is a `major` finding.

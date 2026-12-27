# General standards

These apply to every change. The project owns this file and may amend it. Where the code around a change already has a clear style that differs, follow that style.

## Naming

- Use names that say what a thing is or does. Avoid short forms that a newcomer would have to look up.
- Use one word for one idea across the whole project.
- Put units in the name when the type does not show them: `timeout_seconds`, not `timeout`.

## Files and functions

- Give each file one job. If you need "and" to describe it, split it.
- Keep functions short enough to read in one go.
- Build only what the ticket asks for. No options, layers or hooks for needs that may never come.
- Reuse what the project already has before writing it again or adding a dependency.

## No dead code

- Delete unused code, commented-out code and debug output. Git keeps the history.
- Comments give the reason for something surprising. They do not repeat what the code says.
- Leave no `TODO`. Do it now, or name it in your report so it can become a ticket.

## Errors

- Handle an error where something useful can be done about it. Otherwise let it pass up.
- Never swallow an error silently.
- An error message says what failed, on which input, and what to do next if that is known.
- Check input where it enters the program: user input, files, network replies.

## Tests

- Every change in behaviour comes with a test. A bug fix comes with a test that fails without the fix.
- Test what the code does, not how it does it.
- Tests pass in any order, and do not need the network or a certain time of day.
- Never weaken, skip or delete a test to get a pass. If a test is wrong, say why in the commit message.

## Secrets

- No passwords, keys, tokens or personal data in the repository, in tests or in logs.
- Read secrets from the environment. List the names that are needed, without values, in an example file.

## Commits

- One commit holds one change that makes sense alone.
- The first line is `<type>: <what changes>`, in the present tense and under 72 characters. Types: `feat`, `fix`, `test`, `refactor`, `docs`, `chore`.
- Add a body when the reason is not clear from the first line. End it with the ticket id, such as `Ticket: TSK-0012`.

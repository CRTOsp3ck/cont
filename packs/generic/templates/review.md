<!-- Write "Verdict: pass" only with no blocker, no major finding and a passing check. It must match --verdict. -->
Verdict: pass | fail

## Findings

<!-- One per numbered line, worst first, or "None." Severity is blocker, major or minor. With no exact line, use line 1. -->
1. path:line | severity | what is wrong

## Commands run

<!-- The check, then every acceptance line, each with its real result. Say what could not be run and why. -->
- `command` | exit code | what it showed

## Earlier findings

<!-- Round 2 and later: one line for each finding of every earlier round. Leave this section out in round 1. -->
- r<round> finding <n>, path:line | fixed, not fixed, withdrawn or upheld | how you know

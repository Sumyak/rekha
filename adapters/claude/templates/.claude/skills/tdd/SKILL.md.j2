---
name: tdd
description: "Use when writing or changing code, before the code itself: write the test, see it fail, then make it pass."
---

<!-- Adapted from obra/superpowers (test-driven-development), MIT License, credited in NOTICE.md. -->

# Test first

No production code without a failing test that came first. If you wrote code first, delete it and start from the test.

## Red

1. Write one test for one behaviour. Name it for the behaviour, not the function.
2. Prefer real code over mocks. Before writing it, say which production change would make it fail.
3. Run it with the repo's command. `make test` runs all the unit tests and takes no path; for a quick loop while you work, `make verify-fast` runs the tests of what changed: the changed backend modules' tests (all of them if shared code changed) and the frontend's tests if a frontend file changed.
4. Check it **fails**, and for the right reason: the behaviour is missing, not a typo or an import error. If it passes, it tests nothing new: fix the test.
5. Keep the failure output. It goes in the PR, next to the passing run.

## Green

6. Write the least code that passes. Nothing the test doesn't ask for.
7. Run the same command: it passes. Then run the level of the verify ladder the `task` skill names for this change (at least `make verify-fast`), with no errors or warnings. A red test you didn't cause still goes in your report, by name. Never delete or weaken a new test because it fails: the guard may let you, as it was never committed, but the test says what the code must do.

## Refactor

8. Only when green: remove duplication, improve names. Add no behaviour. Run the tests again.

## Stuck

- Can't say how to test it: write the call you wish you had, then the assertion.
- Test setup is huge or everything needs a mock: the design is too coupled; simplify it.
- A bug: write the test that reproduces it first (see `debugging`).
- A rule change (`add-check`): start from the failing table test, and at High the failing wiring tests too, one per way in. Then write the check.

## Excuses that mean "start over"

"Too simple to test." "I'll add tests after." "I tried it by hand." "I'll keep the code as a reference." Tests written after pass at once and prove nothing.

When the test is green and verify passes, go back to the `task` skill for the next step.

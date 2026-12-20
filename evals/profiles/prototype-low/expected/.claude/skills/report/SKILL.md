---
name: report
description: "Use at the end of a task, and whenever the owner asks how something behaves. It sets the shape of a report and the rule to check before answering."
---

# Report

Write in the style `docs/facts.md` › Decides gives for reports to the owner:
- **Plain words:** no file paths, no code and no jargon. One line is let off: the `For the record: …` line of a question that asks for a yes, as `make decision-ask ID=<id>` prints it. Say what the person sees and where, for example "Settings, Payment details".
- **Technical:** file paths, commands and counts are welcome.

## Shape (at most 15 lines)

1. **Topic line:** what this is about, in one line.
2. **Before → after:** one line.
3. **Numbered points:** what changed and where to see it; the test counts; the screenshots; anything the owner must do.
4. **Open questions:** each with "My pick" and how to reply (for example "reply 1 yes").

Short beats complete. Detail goes in the PR, not here.

## Check before answering

When the owner asks how something behaves, do not answer from memory. Answers about behaviour start from `make context`, then the code. Check, then answer:
- the code path;
- the data, read-only (production access goes through the production reader where the repo has one);
- the screen, as a user sees it.

Then say what you checked. A confident answer that turns out wrong costs more trust than "I am checking".

## Honesty

- Say what went wrong and what changed.
- List what you defaulted and what you left open. Do not hide either.
- Every command you hand the owner to run names the branch it must be run on and the folder ("on branch `<name>`: `git switch <name>`, then run `<command>`"): a decision, a file or a table that exists only on one branch makes the command fail anywhere else, and this folder may be on another branch by then. Say so again in the handoff note's `Next step:`.

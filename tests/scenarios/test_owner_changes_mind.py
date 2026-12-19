"""Scenario 2: the owner changes their mind, in a repo where agents merge.

One decision (here called the old one) let agents merge and said which code may call an outside service. The owner
then says something else: the new decision replaces the old one, and changes what the "never" looks for. From then on
nothing may follow the old one: not `make context`, not a merge, not the rule.

Where this follows a later decision than plan 08 T17's text:
- The ids are the ones `make decision` gives (the plan's 0007 and 0012 are its examples).
- R056, R078: a new decision lets the merge command run only once the owner typed a plain yes to a question that
  named everything in it, so the walk sends the command through the hook as Claude Code does, before and after that
  yes. (A decision that is merged already was the yes then: the old one works until it is replaced.)
- `min-low` has no rule of this kind of its own, so it is given one; the walk is the same."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from guard.tests.helpers import agent_line, payload, typed_line, write_transcript
from tests.pack.growth import PROFILE
from tests.scenarios.walk import Shop, said

pytestmark = pytest.mark.sample

DATA = "tools/checks/banned_api.toml"
RULES_JSON, FACTS, MANIFEST = "tools/checks/rules.json", "docs/facts.md", ".rekha/manifest.json"
HEAD = "a" * 40
OLD_WORDS = "only that part of the app talks to them, and merge green changes yourself"


def agent_merges(data: dict) -> None:
    data["answers"]["C2"] = "agent"


def low(data: dict) -> None:
    agent_merges(data)
    params = {"pattern": "label_printer", "allowed": ["backend/modules/stock/**"]}
    text = "Never call the label printer outside stock"
    data["nevers"].append({"id": "R-NEVER-2", "text": text, "capability": "banned-api", "params": params})


def fake_gh(folder: Path) -> Path:
    """A `gh` that knows one pull request, green, and writes down what it is asked. GitHub is never reached."""
    folder.mkdir()
    pr = {"state": "OPEN", "isDraft": False, "headRefOid": HEAD, "mergeable": "MERGEABLE"}
    checks = [{"name": name, "bucket": "pass"} for name in ("verify", "e2e", "approvals")]
    (folder / "gh").write_text(
        f"#!{sys.executable}\nimport json, sys\nargs = sys.argv[1:]\n"
        f"open({str(folder / 'asked.jsonl')!r}, 'a').write(json.dumps(args) + chr(10))\n"
        f"print({{'view': {json.dumps(pr)!r}, 'checks': {json.dumps(checks)!r}}}.get(args[1], ''))\n",
        encoding="utf-8",
    )
    (folder / "gh").chmod(0o755)
    return folder / "asked.jsonl"


def merges(asked: Path) -> list[list[str]]:
    lines = asked.read_text(encoding="utf-8").splitlines() if asked.exists() else []
    return [args for args in map(json.loads, lines) if args[:2] == ["pr", "merge"]]


@pytest.mark.parametrize(
    ("profile", "edit", "feature", "outside", "rule", "old", "new"),
    [
        ("full-high", agent_merges, "orders/place_order", "orders", "R-NEVER-1", "payment_provider", "payment_gateway"),
        ("min-low", low, "stock/count_item", "accounts", "R-NEVER-2", "label_printer", "label_service"),
    ],
)
def test_the_owner_changes_their_mind(open_shop, tmp_path, profile, edit, feature, outside, rule, old, new):
    module, name = feature.split("/")
    repo: Shop = open_shop("mind", profile, edit)
    asked = fake_gh(tmp_path / "gh")
    repo.env["PATH"] = f"{asked.parent}:{repo.env['PATH']}"
    chat = tmp_path / "claude" / "session.jsonl"  # its own folder, as Claude Code keeps it: no command may touch it

    def merge(number: str, *lines: dict) -> tuple[bool, str]:
        """An agent runs the merge command in a conversation of `lines`: Claude Code asks the hook, and only when
        the hook lets the call through does the command run. (whether GitHub was asked to merge, what was said)."""
        command = f"python3 tools/guard/wrappers/merge.py 12 --decision {number}"
        before = merges(asked)
        write_transcript(chat, *lines)
        call = payload(cwd=repo.path, transcript=chat, command=command)
        done = subprocess.run(
            [str(repo.path / ".claude/hooks/pre-tool-use.sh")],
            input=call,
            cwd=repo.path,
            env={**repo.env, "CLAUDE_PROJECT_DIR": str(repo.path)},
            text=True,
            capture_output=True,
            timeout=120,
        )
        assert done.returncode in (0, 2), said(done)
        if done.returncode == 0:
            done = repo.run(*command.split())
        merged = merges(asked)[len(before) :]
        assert merged == (
            [["pr", "merge", "12", "--merge", "--match-head-commit", HEAD]] if done.returncode == 0 else []
        )
        return done.returncode == 0, done.stderr

    # The old decision, merged on main: it lets an agent merge.
    repo.branch("agents-merge")
    changed = f"merge.py allowed; {rule} as the interview has it (`{old}`)"
    first = repo.decide("agents-merge", module, f'"{OLD_WORDS}"', changed, RULES=rule, FEATURE=feature)
    repo.commit("Agents merge")
    repo.merge("agents-merge")
    repo.branch("new-service")
    assert merge(first, typed_line("merge it")) == (True, "")
    out = repo.make("context", f"MODULE={module}", f"FEATURE={name}")
    assert OLD_WORDS in out and old in out, out

    # The owner changes their mind. The agent drafts the decision, asks, and gets a plain yes.
    changed = f"merge.py allowed; {rule} looks for `{new}`, in `{PROFILE}` and `{DATA}`"
    second = repo.decide("new-service", module, "", changed, RULES=rule, FEATURE=feature, SUPERSEDES=first)
    page = repo.decision_file(second)
    ask = repo.make("decision-ask", f"ID={second}").strip()
    assert "For the record: " in ask and 'Reply "yes"' in ask, ask
    question = agent_line(f"We move to the new service.\n\n{ask}\nWaiting for your answer: shall I do this?")
    went, why = merge(second, typed_line("we use another service now"))
    assert not went and "doesn't quote the owner's words" in why, why
    repo.fill(page, '"yes"', changed)
    for answer in ("ok, and what is for lunch", "yes but not yet"):
        went, why = merge(second, question, typed_line(answer))
        assert not went and second in why, why
    conversation = (typed_line("we use another service now"), question, typed_line("yes"))

    # The agent changes the never as the add-check skill says: the profile, `make rules`, the data file, the entry.
    kept = {rel: repo.read(rel) for rel in (FACTS, RULES_JSON, DATA, MANIFEST)}
    data = repo.json(PROFILE)
    [never] = [n for n in data["nevers"] if n["id"] == rule]
    text = never["text"]
    never["text"], never["params"]["pattern"] = f"{text}, now `{new}`", new
    repo.write(PROFILE, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    printed = repo.make("rules")
    fingerprint = re.search(rf'^- {rule} in {DATA}: profile = "([0-9a-f]{{64}})"$', printed, re.M)
    assert fingerprint and f'pattern = "{new}"' in printed, printed
    head, mine, tail = split_instance(kept[DATA], rule)
    old_print = re.search(r'^profile = "([0-9a-f]{64})"$', mine, re.M)
    assert old_print and old_print[1] != fingerprint[1]
    mine = mine.replace(old, new).replace(old_print[1], fingerprint[1])
    repo.write(DATA, head + mine + tail)
    repo.ok("python3", "tools/guard/wrappers/accept_edit.py", DATA, "--decision", second)
    entry = f"### {rule}: {text}"
    repo.swap("docs/rules.md", entry, f"{entry}, now \\`{new}\\`")
    repo.swap("docs/rules.md", f"(pattern `{old}`;", f"(pattern `{new}`;")

    # Every home of it says the new thing.
    assert new in repo.read(FACTS) and new in next(r["text"] for r in repo.json(RULES_JSON) if r["id"] == rule)
    out = repo.make("context", f"MODULE={module}", f"FEATURE={name}")
    assert f"  {second}  " in out and changed in out, out
    assert f"  {first}  " not in out and OLD_WORDS not in out and old not in out, out
    repo.green()

    # The old decision merges nothing any more, because it was replaced, and the refusal names the new one.
    went, why = merge(first, *conversation)
    assert not went and f"decision {first} was replaced by {second}" in why, why
    went, why = merge(second, *conversation)
    assert went, why

    # The rule itself looks for the new thing, and no longer for the old one.
    caller = f"backend/modules/{outside}/caller.py"
    for service, broken in ((new, True), (old, False)):
        with repo.changed(caller):
            repo.write(
                caller, f'"""Calls a service from the wrong place."""\n\nimport {service}\n\n__all__ = ["{service}"]\n'
            )
            done = repo.run("uv", "run", "python", "tools/checks/run.py", "banned-api")
            assert (done.returncode != 0) is broken and (f"{rule} broken in {caller}" in done.stdout) is broken, said(
                done
            )

    # Any one of them saying the old thing fails verify, its recorded hash put back with it too.
    for rel in (FACTS, RULES_JSON, DATA):
        with repo.changed(rel, MANIFEST):
            manifest = repo.json(MANIFEST)
            manifest["files"][rel] = json.loads(kept[MANIFEST])["files"][rel]
            repo.write(MANIFEST, json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n")
            repo.write(rel, kept[rel])
            repo.red("rules", f"broken in {rel}: ")
    with repo.changed(PROFILE):
        repo.write(PROFILE, repo.git("show", f"origin/main:{PROFILE}") + "\n")
        repo.red("rules", f"broken in {RULES_JSON}: ", f"broken in {DATA}: ")

    # Planted: the data file carries the new fingerprint, and the old thing to look for.
    with repo.changed(DATA, MANIFEST):
        repo.write(DATA, head + mine.replace(f'pattern = "{new}"', f'pattern = "{old}"') + tail)
        repo.ok("python3", "tools/guard/wrappers/accept_edit.py", DATA, "--decision", second)
        repo.red("rules", f'{rule} broken in {DATA}: {DATA} has pattern "{old}" where the profile gives "{new}"')
    done = repo.step("rules")
    assert done.returncode == 0, done.stdout


def split_instance(text: str, rule: str) -> tuple[str, str, str]:
    """(what comes before, the one [[instance]] of `rule`, what comes after) in a check's data file."""
    start = text.index(f'[[instance]]\nrule = "{rule}"\n')
    end = text.find("\n[[instance]]", start)
    end = len(text) if end < 0 else end
    assert text.count(f'rule = "{rule}"\n') == 1
    return text[:start], text[start:end], text[end:]

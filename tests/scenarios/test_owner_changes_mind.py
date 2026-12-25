"""Scenario 2: the owner changes their mind.

One decision (here called the old one) said which code may call an outside service. The owner then says something
else: the new decision replaces the old one, and changes what the "never" looks for. From then on nothing may follow
the old one: not `make context`, not the rule, not a page that still says it.

`min-low` has no rule of this kind for its own module, so it is given one; the walk is the same."""

from __future__ import annotations

import json

import pytest

from tests.pack.growth import PROFILE
from tests.scenarios.walk import Shop, said

pytestmark = pytest.mark.sample

DATA = "tools/checks/banned_api.toml"
RULES_JSON, FACTS, MANIFEST = "tools/checks/rules.json", "docs/facts.md", ".rekha/manifest.json"
OLD_WORDS = "only that part of the app talks to them"


def low(data: dict) -> None:
    params = {"pattern": "label_printer", "allowed": ["backend/modules/stock/**"]}
    text = "Never call the label printer outside stock"
    data["nevers"].append({"id": "R-NEVER-2", "text": text, "capability": "banned-api", "params": params})


@pytest.mark.parametrize(
    ("profile", "edit", "feature", "outside", "rule", "old", "new"),
    [
        ("full-high", None, "orders/place_order", "orders", "R-NEVER-1", "payment_provider", "payment_gateway"),
        ("min-low", low, "stock/count_item", "accounts", "R-NEVER-2", "label_printer", "label_service"),
    ],
)
def test_the_owner_changes_their_mind(open_shop, profile, edit, feature, outside, rule, old, new):
    module, name = feature.split("/")
    repo: Shop = open_shop("mind", profile, edit)

    # The old decision, merged on main: an agent that asks about the feature is told of it.
    repo.branch("one-service")
    changed = f"{rule} as the interview has it (`{old}`)"
    first = repo.decide("one-service", module, f'"{OLD_WORDS}"', changed, RULES=rule, FEATURE=feature)
    repo.commit("Which service, in the owner's words")
    repo.merge("one-service")
    repo.branch("new-service")
    out = repo.make("context", f"MODULE={module}", f"FEATURE={name}")
    assert OLD_WORDS in out and old in out, out

    # The owner changes their mind: one decision that names the one it replaces.
    changed = f"{rule} looks for `{new}`, in `{PROFILE}` and `{DATA}`"
    second = repo.decide(
        "new-service", module, '"we use another service now"', changed, RULES=rule, FEATURE=feature, SUPERSEDES=first
    )

    # The agent changes the never as the add-check skill says: the profile, then a render, then the entry it prints.
    kept = {rel: repo.read(rel) for rel in (FACTS, RULES_JSON, DATA, MANIFEST)}
    data = repo.json(PROFILE)
    [never] = [n for n in data["nevers"] if n["id"] == rule]
    text = never["text"]
    never["text"], never["params"]["pattern"] = f"{text}, now `{new}`", new
    repo.write(PROFILE, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    printed = repo.ok("rekha", "render", "--profile", PROFILE)
    assert f"### {rule}: {text}, now \\`{new}\\`" in printed and f"(pattern `{new}`;" in printed, printed
    repo.swap("docs/rules.md", f"### {rule}: {text}", f"### {rule}: {text}, now \\`{new}\\`")
    repo.swap("docs/rules.md", f"(pattern `{old}`;", f"(pattern `{new}`;")

    # Every home of it says the new thing.
    assert new in repo.read(FACTS) and new in next(r["text"] for r in repo.json(RULES_JSON) if r["id"] == rule)
    assert f'pattern = "{new}"' in repo.read(DATA) and old not in repo.read(DATA)
    out = repo.make("context", f"MODULE={module}", f"FEATURE={name}")
    assert f"  {second}  " in out and changed in out, out
    assert f"  {first}  " not in out and OLD_WORDS not in out and old not in out, out
    repo.green()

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
    with repo.changed(DATA):
        repo.swap(DATA, f'pattern = "{new}"', f'pattern = "{old}"')
        repo.red("rules", f'{rule} broken in {DATA}: {DATA} has pattern "{old}" where the profile gives "{new}"')
    done = repo.step("rules")
    assert done.returncode == 0, done.stdout

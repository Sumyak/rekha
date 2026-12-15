"""Plan 08 T0: `tools/rules.py`, the shared rule rebuild (`make rules`). A plain stdlib script in the rendered
repo; Rekha's render imports the same file, so the two can't differ. T3 adds `check`'s other halves and the
facts block, T9 adds `activate`."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from rekha.render import render
from rekha.shared import RULES_TOOL, rules_tool
from tests.helpers import load
from tests.pack.conftest import render_variant

RULES_JSON = "tools/checks/rules.json"


def run_rules(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "tools/rules.py", *args], cwd=repo, text=True, capture_output=True, timeout=60
    )


def profile_of(repo: Path) -> dict:
    return json.loads((repo / ".rekha/profile.json").read_text(encoding="utf-8"))


def write_profile(repo: Path, data: dict) -> None:
    (repo / ".rekha/profile.json").write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def manifest_entry(repo: Path, rel: str) -> dict:
    return json.loads((repo / ".rekha/manifest.json").read_text(encoding="utf-8"))["files"][rel]


@pytest.fixture
def repo(tmp_path) -> Path:
    return render_variant(tmp_path, "repo", lambda data: None, profile="full-high")


def changed_profile(repo: Path) -> dict:
    """A new never's wording, a changed parameter and one activated target: what an owner's later decisions do."""
    data = profile_of(repo)
    data["nevers"][0]["text"] = "Never call the payment provider from outside the payments module"
    data["nevers"][1]["params"]["table"] = "orders.Packing"
    data["activated"] = [{"rule": "R-NEVER-3", "target": "orders", "decision": "0002"}]
    return data


def test_the_script_is_rendered_owned_and_executable(repo):
    assert (repo / "tools/rules.py").read_bytes() == RULES_TOOL.read_bytes()
    entry = manifest_entry(repo, "tools/rules.py")
    assert entry["kind"] == "owned" and entry["mode"] == "755"
    assert "\nrules:\n\t@$(TOOL) tools/rules.py sync\n" in (repo / "Makefile").read_text()


def test_make_rules_rebuilds_the_never_rows_and_skips_a_missing_facts_file(repo, tmp_path):
    rules = repo / RULES_JSON
    before = json.loads(rules.read_text(encoding="utf-8"))
    write_profile(repo, changed_profile(repo))
    assert not (repo / "docs/facts.md").exists()

    done = run_rules(repo, "sync")
    assert done.returncode == 0, done.stdout + done.stderr
    after = json.loads(rules.read_text(encoding="utf-8"))
    by = {r["id"]: r for r in after}
    assert by["R-NEVER-1"]["text"] == "Never call the payment provider from outside the payments module"
    assert (by["R-NEVER-2"]["state"], by["R-NEVER-2"]["waiting"]) == ("pending", ["orders.Packing"])
    assert (by["R-NEVER-3"]["state"], by["R-NEVER-3"]["waiting"]) == ("active", [])
    # the default rows are left as the render wrote them, in place
    assert [r for r in after if r["source"] == "default"] == [r for r in before if r["source"] == "default"]
    # what changed, and each new fingerprint
    assert "R-NEVER-1" in done.stdout and "R-NEVER-2" in done.stdout and "R-NEVER-3" in done.stdout
    assert by["R-NEVER-1"]["fingerprint"] in done.stdout and by["R-NEVER-2"]["fingerprint"] in done.stdout
    assert "docs/facts.md isn't there yet" in done.stdout  # skipped, and said
    # the manifest's hash follows, with no decision key: the render wrote it, in effect
    entry = manifest_entry(repo, RULES_JSON)
    assert entry["sha256"] == hashlib.sha256(rules.read_bytes()).hexdigest() and "decision" not in entry

    # byte for byte what a render of the same profile writes, so a later render sees no drift
    fresh = tmp_path / "fresh"
    (fresh / ".rekha").mkdir(parents=True)
    (fresh / ".rekha/profile.json").write_bytes((repo / ".rekha/profile.json").read_bytes())
    render(fresh / ".rekha/profile.json", fresh)
    assert (fresh / RULES_JSON).read_bytes() == rules.read_bytes()
    render(repo / ".rekha/profile.json", repo)  # no OwnedDrift: the synced file is what the render writes


def test_make_rules_with_nothing_to_do_says_so(repo):
    before = (repo / RULES_JSON).read_bytes()
    done = run_rules(repo, "sync")
    assert done.returncode == 0 and "already up to date" in done.stdout, done.stdout
    assert (repo / RULES_JSON).read_bytes() == before


def test_rules_check_fails_when_make_rules_would_change_something(repo):
    assert run_rules(repo, "check").returncode == 0
    write_profile(repo, changed_profile(repo))
    done = run_rules(repo, "check")
    assert done.returncode == 1
    assert done.stdout.startswith("R-MAP broken in tools/checks/rules.json: ") and "make rules" in done.stdout
    assert run_rules(repo, "sync").returncode == 0
    assert run_rules(repo, "check").returncode == 0


def test_a_hand_edited_rules_json_is_refused_not_recorded(repo):
    rules = repo / RULES_JSON
    rows = json.loads(rules.read_text(encoding="utf-8"))
    next(r for r in rows if r["id"] == "R-APPEND")["state"] = "active"
    rules.write_text(json.dumps(rows, indent=2) + "\n")
    edited, recorded = rules.read_bytes(), manifest_entry(repo, RULES_JSON)
    done = run_rules(repo, "sync")
    assert done.returncode == 1 and "changed by hand" in done.stderr, done.stderr
    assert rules.read_bytes() == edited and manifest_entry(repo, RULES_JSON) == recorded  # nothing written
    assert run_rules(repo, "check").returncode == 1


def test_activate_is_not_built_yet(repo):
    done = run_rules(repo, "activate", "--rule", "R-NEVER-3", "--target", "orders", "--decision", "0002")
    assert done.returncode == 2 and "make rule-activate: not built yet (plan 08 T9)." in done.stderr


def test_fingerprint_covers_id_text_capability_params_and_reason():
    tool = rules_tool()
    never = {"id": "R-NEVER-1", "text": "Never x", "capability": "banned-api", "params": {"pattern": "a"}}
    base = tool.fingerprint(never)
    assert len(base) == 64 and base == tool.fingerprint(dict(reversed(list(never.items()))))
    for key, value in (("id", "R-NEVER-2"), ("text", "Never y"), ("capability", "boundary"), ("params", {})):
        assert tool.fingerprint(never | {key: value}) != base, key
    assert tool.fingerprint(never | {"reason": "why"}) != base
    canonical = json.dumps(
        {"capability": "banned-api", "id": "R-NEVER-1", "params": {"pattern": "a"}, "reason": None, "text": "Never x"},
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    assert base == hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def test_top_nevers_puts_the_owners_first_then_defaults():
    tool = rules_tool()
    rows = [{"id": i, "source": "default"} for i in ("R-SECRETS", "R-GIT", "R-MERGE", "R-TESTS", "R-GEN")]
    rows += [{"id": f"R-NEVER-{n}", "source": "never"} for n in (10, 2, 1)]
    assert [r["id"] for r in tool.top_nevers(rows)] == ["R-NEVER-1", "R-NEVER-2", "R-NEVER-10", "R-SECRETS", "R-GIT"]
    assert [r["id"] for r in tool.top_nevers(rows, n=2)] == ["R-NEVER-1", "R-NEVER-2"]
    assert [r["id"] for r in tool.top_nevers(rows[:5])] == ["R-SECRETS", "R-GIT", "R-MERGE", "R-TESTS", "R-GEN"]


def test_the_slug_is_the_renders():
    from rekha.templating import slug

    for rule_id in ("R-NEVER-1", "R-A11Y", "R-NEVER-12", "R-SECRETS"):
        assert rules_tool().slug(rule_id) == slug(rule_id)


def test_the_render_context_has_top_nevers():
    from rekha.context import build_context
    from rekha.pack import load_pack
    from rekha.profile import Profile
    from tests.helpers import FIXTURES

    ctx = build_context(Profile.from_dict(load("full-high.json")), load_pack(FIXTURES, "pack-mini"))
    assert [r["id"] for r in ctx["top_nevers"]] == ["R-NEVER-1", "R-NEVER-2", "R-NEVER-3", "R-NEVER-4", "R-SECRETS"]

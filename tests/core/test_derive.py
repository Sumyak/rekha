import re
from pathlib import Path

import pytest

from rekha.derive import DepPolicy, derive, load_levels
from rekha.profile import Profile
from tests.helpers import load

LOW = ["Deleting anything", "an outside service the owner hasn't named"]  # the service: R071's picks
MEDIUM = LOW + ["a new migration that does more than add tables or columns"]  # R071.2
HIGH = MEDIUM + [
    "new dependencies",
    # R082: was "anything users receive (wording included)", which read as a screen's labels too
    "anything users receive (wording, legal, consent and price text), but not a screen's other text (labels, headings, "
    "buttons, errors, status)",
    "sign-in and permissions",
    "payments",
    "production settings",
]


def profile(level: str, **answers) -> Profile:
    data = load("min-low.json")
    data["answers"] |= {"B1": level} | answers
    data["strictness"] = level
    return Profile.from_dict(data)


@pytest.mark.parametrize(
    "level,days,gate,audit",
    [("low", 1, "warn", "weekly"), ("medium", 3, "block", "pr"), ("high", 7, "ask", "pr+nightly")],
)
def test_dependency_policy(level, days, gate, audit):
    dep = derive(profile(level)).dep
    assert isinstance(dep, DepPolicy)
    assert (dep.cooldown_days, dep.gate, dep.audit) == (days, gate, audit)


def test_code_checks_and_source_builds_by_level():
    assert [derive(profile(lv)).dep.semgrep for lv in ("low", "medium", "high")] == [False, True, True]
    assert [derive(profile(lv)).dep.source_builds for lv in ("low", "medium", "high")] == [True, True, False]


def test_ask_first_list_grows_by_level():  # section 03's row, word for word
    assert derive(profile("low")).ask_first == LOW
    assert derive(profile("medium")).ask_first == MEDIUM
    assert derive(profile("high")).ask_first == HIGH


def test_qa_agent_and_prod_access():  # production access none everywhere until plan 09 T2 (R057)
    # PQ7 (plan 08 T2): the QA agent waits for v0.1, so it is off at every level (it was off/opt-in/on).
    got = [(derive(profile(lv)).qa_agent, derive(profile(lv)).prod_access) for lv in ("low", "medium", "high")]
    assert got == [("off", "none"), ("off", "none"), ("off", "none")]
    assert {lv: row["prod_access_text"] for lv, row in load_levels()["level"].items()} == dict.fromkeys(
        ("low", "medium", "high"), "Not available yet"
    )


def test_each_spec_section_that_promised_production_reads_says_they_are_off():
    """09-T1-review: sections 03 and 05 still tell of read-only production access at Low and Medium (the derived
    row; prod_query.py in the builder's list). Each carries the R057 addition, so nobody reads a section alone
    and builds or expects the old reader; section 03's gives the text core/levels.toml holds."""
    spec = Path(__file__).resolve().parents[2] / "docs" / "spec"
    additions = {}
    for name in ("03-interview.md", "05-enforcement.md", "07-roles-and-containment.md"):
        text = (spec / name).read_text(encoding="utf-8")
        found = re.search(r"^## Addition \(2026-12-15, R057\)[^\n]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
        assert found, f"{name} has no R057 addition"
        additions[name] = found.group(1)
    texts = {row["prod_access_text"] for row in load_levels()["level"].values()}
    assert texts == {"Not available yet"}
    assert '"Not available yet" at every level' in additions["03-interview.md"]
    assert "prod_query.py" in additions["05-enforcement.md"] and "every level" in additions["05-enforcement.md"]


def test_unattended_agents_only_in_a_box_at_every_level():
    for lv in ("low", "medium", "high"):
        assert "container or VM" in derive(profile(lv)).unattended
    assert "async route" in derive(profile("high")).unattended


def test_reviewers_by_level():  # section 09's table
    low_with_h1 = profile("low", H1=["stock"])
    assert derive(low_with_h1).reviewers == ["spec-reviewer", "safety-reviewer"]
    assert derive(profile("low")).reviewers == ["spec-reviewer"]
    # PQ7 (plan 08 T2): the design reviewer waits for v0.1, so Medium and High have four reviewers, not five.
    every = ["spec-reviewer", "safety-reviewer", "migration-reviewer", "security-reviewer"]
    assert derive(profile("medium", H1=["stock"])).reviewers == every
    assert derive(profile("high", H1=["stock"])).reviewers == every
    assert derive(profile("medium")).reviewers == every[:1] + every[2:]


def test_reviewers_follow_the_pack_flags():
    flags = {"has_ui": False, "has_db": False, "has_api_contract": True, "has_jobs": False, "has_ai": False}
    assert derive(profile("high"), flags=flags).reviewers == ["spec-reviewer", "security-reviewer"]


def test_reviewer_runs_say_when_each_runs():
    runs = derive(profile("high", H1=["stock"])).reviewer_runs
    assert runs["spec-reviewer"] == "Every PR"
    assert runs["safety-reviewer"] == "A critical module changed; also its plans, before building"
    # Section 09 writes High's cell as "The same, plus ..." beside Medium's; a repo shows one level,
    # so the text says it in full (05-review).
    medium = derive(profile("medium", H1=["stock"])).reviewer_runs["security-reviewer"]
    assert medium == "Dependencies, sign-in, permissions, secrets, outside input"
    assert runs["security-reviewer"] == f"{medium}; also every critical-module change"

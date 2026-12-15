import pytest

from rekha.derive import DepPolicy, derive
from rekha.profile import Profile
from tests.helpers import load

LOW = ["Deleting anything"]
MEDIUM = LOW + ["migrations that change existing data"]
HIGH = MEDIUM + [
    "new dependencies",
    "anything users receive (wording included)",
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


def test_qa_agent_and_prod_access():  # off/opt-in/on; read-only/read-only/none
    got = [(derive(profile(lv)).qa_agent, derive(profile(lv)).prod_access) for lv in ("low", "medium", "high")]
    assert got == [("off", "read-only"), ("opt-in", "read-only"), ("on", "none")]


def test_unattended_agents_only_in_a_box_at_every_level():
    for lv in ("low", "medium", "high"):
        assert "container or VM" in derive(profile(lv)).unattended
    assert "async route" in derive(profile("high")).unattended


def test_reviewers_by_level():  # section 09's table
    low_with_h1 = profile("low", H1=["stock"])
    assert derive(low_with_h1).reviewers == ["spec-reviewer", "safety-reviewer"]
    assert derive(profile("low")).reviewers == ["spec-reviewer"]
    every = ["spec-reviewer", "safety-reviewer", "migration-reviewer", "security-reviewer", "design-reviewer"]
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

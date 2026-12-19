"""tdd and debugging: short, credited, no competing workflow (plan 05 T2)."""

import re
import tomllib
from pathlib import Path

import jinja2
import pytest

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "adapters/claude/templates/.claude/skills"
NOTICE = (ROOT / "packs/django-react/templates/NOTICE.md.j2").read_text()
SPEC_04 = (ROOT / "docs/spec/04-repo-it-writes.md").read_text()
FILES = tomllib.loads((ROOT / "adapters/claude/files.toml").read_text())
SKILLS = ["tdd", "debugging"]


def raw(name):
    return (BASE / name / "SKILL.md.j2").read_text()


def rendered(name):
    return jinja2.Environment(undefined=jinja2.StrictUndefined).from_string(raw(name)).render()


def front(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    assert m, "no front matter"
    return dict(line.split(": ", 1) for line in m.group(1).splitlines())


@pytest.mark.parametrize("skill", SKILLS)
def test_front_matter_name_and_description(skill):
    fm = front(rendered(skill))
    assert fm["name"] == skill
    assert len(fm["description"].strip('"')) > 20


@pytest.mark.parametrize("skill", SKILLS)
def test_credit_line_and_notice_entry(skill):
    assert "obra/superpowers" in raw(skill) and "MIT" in raw(skill)
    assert "obra/superpowers" in NOTICE and "MIT License" in NOTICE
    assert "Jesse Vincent" in NOTICE


def render_notice(has_ui):
    env = jinja2.Environment(undefined=jinja2.StrictUndefined)
    return env.from_string(NOTICE).render(flags={"has_ui": has_ui})


@pytest.mark.parametrize("has_ui", [False, True])
def test_notice_carries_the_mit_text_whenever_the_skills_are_rendered(has_ui):
    # tdd and debugging render in every repo, so their MIT notice must too, in full.
    ours = [f for f in FILES["file"] if f["dest"].startswith(".claude/skills/") and f["dest"].split("/")[2] in SKILLS]
    assert len(ours) == 2 and all(f["when"] == "true" for f in ours)
    text = render_notice(has_ui)
    assert "Copyright (c) 2025 Jesse Vincent" in text
    assert "Permission is hereby granted, free of charge" in text
    assert 'THE SOFTWARE IS PROVIDED "AS IS"' in text
    assert ("webapp-testing" in text) is has_ui


@pytest.mark.parametrize("skill", SKILLS)
def test_no_competing_workflow(skill):
    assert not re.search(r"superpowers:|brainstorm|writing-plans", raw(skill))


@pytest.mark.parametrize("skill", SKILLS)
def test_under_80_lines(skill):
    assert len(raw(skill).splitlines()) <= 80


@pytest.mark.parametrize("skill", SKILLS)
def test_ends_by_handing_back_to_task(skill):
    last = raw(skill).strip().splitlines()[-1]
    assert "`task`" in last


def unconditional_make_targets():
    line = next(x for x in SPEC_04.splitlines() if x.startswith("**The `make` targets**"))
    names = line.split(":", 1)[1]
    return {m.group(1) for m in re.finditer(r"`([a-z-]+)`(?! \*\(if)", names)}


def test_section_04_target_list_parses():
    targets = unconditional_make_targets()
    assert {"test", "verify-fast", "verify", "verify-full"} <= targets
    assert "new-job" not in targets and "worker" not in targets  # conditional ones are left out


@pytest.mark.parametrize("skill", SKILLS)
def test_make_targets_named_exist_in_every_repo(skill):
    # Both skills render in every repo, so each target they name must be one of section 04's
    # unconditional targets.
    named = set(re.findall(r"`make ([a-z-]+)", raw(skill)))
    assert named and named <= unconditional_make_targets()


@pytest.mark.parametrize("skill", SKILLS)
def test_verify_level_comes_from_the_task_ladder(skill):
    # The ladder (sections 05 and 08) lives in `task`; neither skill fixes its own level.
    text = raw(skill)
    assert "ladder" in text and "`make verify-fast`" in text
    for line in text.splitlines():
        if "`make verify`" in line:
            assert "ladder" in line, line


def test_tdd_keeps_the_failure_for_the_pr():
    t = raw("tdd")
    assert re.search(r"[Kk]eep the failure output", t) and "PR" in t


def test_debugging_has_the_three_steps_in_order():
    heads = [x.lower() for x in raw("debugging").splitlines() if x.startswith("## ")]
    pos = [next(i for i, h in enumerate(heads) if w in h) for w in ("reproduce", "root cause", "test")]
    assert pos == sorted(pos)


def test_tdd_says_what_verify_fast_really_runs():
    # verify_steps.toml: unit-py has scope = "modules" (the changed backend modules' test folders,
    # all of backend if shared code changed) and unit-ts runs every frontend test on any frontend
    # change; neither runs only "the tests of the files that changed".
    steps = (ROOT / "packs/django-react/templates/tools/verify_steps.toml.j2").read_text()
    assert 'scope = "modules"' in steps
    line = next(x for x in raw("tdd").splitlines() if "`make verify-fast`" in x)
    assert "files that changed" not in line
    assert "module" in line and "frontend" in line


def test_a_failing_new_test_is_not_deleted_to_get_green():
    """The guard lets the agent delete a test that was never committed (R-TESTS), so the skill says which."""
    assert "Never delete or weaken a new test because it fails" in rendered("tdd")


def test_debugging_asks_with_the_line_that_ends_a_red_turn():
    """After three failed fixes the checks are red, and the owner is asked."""
    assert (
        "`Waiting for your answer: <your question>?`" in rendered("debugging").split("## After three failed fixes")[1]
    )

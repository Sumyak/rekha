"""tdd and debugging: short, credited, no competing workflow (plan 05 T2)."""
import re
from pathlib import Path

import jinja2
import pytest

ROOT = Path(__file__).resolve().parents[2]
BASE = ROOT / "adapters/claude/templates/.claude/skills"
NOTICE = (ROOT / "packs/django-react/templates/NOTICE.md.j2").read_text()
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


def test_tdd_uses_make_targets_and_keeps_the_failure():
    t = raw("tdd")
    assert "make " in t and "failure" in t and "PR" in t


def test_debugging_has_the_three_steps_in_order():
    heads = [l.lower() for l in raw("debugging").splitlines() if l.startswith("## ")]
    pos = [next(i for i, h in enumerate(heads) if w in h) for w in ("reproduce", "root cause", "test")]
    assert pos == sorted(pos)

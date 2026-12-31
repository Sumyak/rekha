"""Every AI job of this product, checked without asking a provider: each version's example fits its own
shape, each eval case can be run, and what live.toml says can be used. Written by Rekha."""

import json

import pytest

from modules.ai import versions
from modules.ai.evaluate import load_cases

ANSWERS = sorted(p.stem for p in (versions.AI_DIR / "answers").glob("*_v*.py"))
JOBS = sorted({stem.rpartition("_v")[0] for stem in ANSWERS})


@pytest.mark.parametrize("stem", ANSWERS)
def test_the_example_fits_its_shape(stem: str):
    job, _, number = stem.rpartition("_v")
    shape, _ = versions.answer_of(job, int(number))
    versions.read_answer(json.dumps(shape.EXAMPLE), shape)


@pytest.mark.parametrize("job", JOBS)
def test_the_eval_cases_can_be_run(job: str):
    """Against the version that is live, or the newest one."""
    try:
        version = versions.live_version(job)
        shape, tools = version.shape, version.tools
    except versions.JobNotLive:
        newest = max(int(s.rpartition("_v")[2]) for s in ANSWERS if s.rpartition("_v")[0] == job)
        shape, tools = versions.answer_of(job, newest)
    load_cases(job, shape, tuple(t.name for t in tools))


def test_the_owners_limits_can_be_read():
    assert versions.limits().usd_per_day > 0 and versions.limits().keep_answers_days >= 1

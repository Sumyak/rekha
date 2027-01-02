"""The v0 sample profiles (`evals/profiles/<name>/`) and `variant()`.

Each sample is an answers file and the profile `rekha interview --answers … --date 2026-12-20` replays
it to; `expected/` is its golden render (written by `make golden`). A variant is a sample (or one of
the fixture profiles in tests/fixtures/profiles) with some answers changed, replayed the same way and
never stored: so there is no second golden tree and no third sample in CI."""

from __future__ import annotations

import copy
import json
import tempfile
from pathlib import Path
from typing import Any

import rekha
from rekha.interview import replay
from rekha.pack import Pack, load_pack
from rekha.profile import Profile, load_profile
from tests.helpers import fixture

PROFILES = rekha.ROOT / "evals" / "profiles"
NAMES = ("regulated-high", "prototype-low", "node-high")  # node-high: the High one again, on the Node pack
DATE = "2026-12-20"  # every sample's `created`: `rekha interview --answers … --date 2026-12-20`


def pack_of(name: str) -> Pack:
    return load_pack(rekha.ROOT, "node-react" if name.startswith("node-") else "django-react")


def answers(name: str) -> Path:
    return PROFILES / name / "answers.json"


def profile(name: str) -> Path:
    return PROFILES / name / "profile.json"


def expected(name: str) -> Path:
    return PROFILES / name / "expected"


def load(name: str) -> Profile:
    return load_profile(profile(name))


def load_json(name: str) -> dict[str, Any]:
    return json.loads(profile(name).read_text(encoding="utf-8"))


def _answers_of(name: str) -> tuple[dict[str, Any], str]:
    """The answers file a profile replays from, and its `created` date. A sample has one; a fixture
    profile is turned back into one: its answers with their sources, its nevers without ids, its modules."""
    if answers(name).is_file():
        return json.loads(answers(name).read_text(encoding="utf-8")), DATE
    if fixture(f"{name}.json").is_file():
        data = json.loads(fixture(f"{name}.json").read_text(encoding="utf-8"))
        nevers = [{k: v for k, v in n.items() if k != "id"} for n in data["nevers"]]
        given = {"answers": data["answers"], "sources": data["sources"], "nevers": nevers, "modules": data["modules"]}
        return copy.deepcopy(given), data["created"]
    known = ", ".join([*NAMES, *sorted(p.stem for p in fixture("").glob("*.json"))])
    raise ValueError(f"No sample or fixture profile called {name!r}. Known: {known}.")


def variant(name: str, *, out: Path | None = None, **changes: Any) -> Path:
    """`variant("regulated-high", C2="agent")`: the profile `name` with these answers changed, replayed
    through the interview's own checks (an answer it refuses raises InterviewError), and the path of the
    profile it wrote. Nothing is stored: the files go to `out`, or to a new temporary folder, never under
    evals/profiles. Works the same on a fixture profile (`variant("full-high", C2="agent")`)."""
    given, created = _answers_of(name)
    given["answers"].update(changes)
    if "sources" in given:
        given["sources"].update(dict.fromkeys(changes, "owner"))
    folder = Path(out) if out is not None else Path(tempfile.mkdtemp(prefix=f"rekha-variant-{name}-"))
    folder.mkdir(parents=True, exist_ok=True)
    answers_path = folder / "answers.json"
    answers_path.write_text(json.dumps(given, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    replay(answers_path, folder, pack_of(name), created=created)
    return folder / ".rekha" / "profile.json"

"""The Node pack's first migrations, one folder for each form an app can have (organisations, jobs, AI), made from the
tables.ts files. `uv run python -m tests.pack.node_start NODE_MODULES` writes them again after a change to a table of
the pack's own; test_node_repo.py makes them too and compares.

NODE_MODULES: the node_modules of a rendered Node repo with jobs and AI, after `make setup`.
"""

from __future__ import annotations

import itertools
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from core.rekha.pack import load_pack
from core.rekha.render import render
from core.rekha.templating import make_env

ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = ROOT / "packs/node-react/templates/backend/migrations"
FORMS = {
    "_".join([org, *(["jobs"] if jobs else []), *(["ai"] if ai else [])]): {"E3": org == "org", "E4": jobs, "B4": ai}
    for org, jobs, ai in itertools.product(("one", "org"), (False, True), (False, True))
}


INCLUDED = '{% include "templates/backend/migrations/_organisations.sql.j2" %}\n'


def profile(name: str, **answers: Any) -> dict[str, Any]:
    """A profile of evals/profiles, for the Node pack."""
    out = json.loads((ROOT / "evals/profiles" / name / "profile.json").read_text())
    out["pack"] = "node-react"
    out["versions"] = dict(load_pack(ROOT, "node-react").versions)
    out["answers"] |= answers
    return out


def made(form: str, node_modules: Path, into: Path) -> dict[str, str]:
    """The first migration and its schema, as the pack's own `make new-migration` makes them."""
    answers = FORMS[form]
    chosen = into / ".rekha/profile.json"
    chosen.parent.mkdir(parents=True)
    chosen.write_text(json.dumps(profile("prototype-low", **answers)))
    render(chosen, into)
    (into / "node_modules").symlink_to(node_modules.resolve())
    for old in (into / "backend/migrations").iterdir():
        old.unlink()
    (into / "backend/migrations/schema.json").write_text("{}")
    subprocess.run(["node", "backend/config/migrate.ts", "--new", "start"], cwd=into, check=True, capture_output=True)
    env = make_env()
    organisations = (MIGRATIONS / "_organisations.sql.j2").read_text()
    head, tail = (
        env.from_string((MIGRATIONS / name).read_text().replace(INCLUDED, organisations)).render(answers=answers)
        for name in ("_head.sql.j2", "_tail.sql.j2")
    )
    [body] = (path.read_text() for path in (into / "backend/migrations").glob("0001_*.sql"))
    return {
        "0001_start.sql": head + body + tail,
        "schema.json": (into / "backend/migrations/schema.json").read_text(),
    }


def main(node_modules: Path) -> None:
    for form in FORMS:
        folder = MIGRATIONS / "start" / form
        folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as into:
            files = made(form, node_modules, Path(into))
        shutil.rmtree(folder)
        folder.mkdir()
        for name, text in files.items():
            (folder / name).write_text(text)


if __name__ == "__main__":
    main(Path(sys.argv[1]))

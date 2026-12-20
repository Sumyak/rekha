"""What the sample run asks a rendered repo about itself, run by that repo's own Python in its folder:

    python -I in_repo.py proofs            every proof the rules in force need (the list `make health` uses), the
                                           breaking example of each check that reads files, and the rules not in force
    python -I in_repo.py in-force          the same two lists, without the examples (no install needed)
    python -I in_repo.py ways-in MODULE    the module's ways in, as the rule check names them

Prints JSON. It asks the repo's own code, so nothing here is a second copy of a list."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path.cwd()
sys.path.append(str(ROOT / "tools"))

from health.repo import Repo  # noqa: E402
from health.rulelist import active, kinds, required, rows, strictness  # noqa: E402


def in_force(repo: Repo) -> dict[str, object]:
    need = sorted(required(active(repo), strictness(repo), kinds(repo)))
    entries = {e.id: e for e in repo.rules}
    resting = {
        r["id"]: f"waits for {', '.join(r['waiting'])}" if r["state"] == "pending" else f"{entries[r['id']].reason}"
        for r in rows(repo)
        if r["state"] != "active"
    }
    return {"required": need, "resting": resting}


def proofs(repo: Repo) -> dict[str, object]:
    asked = in_force(repo)
    need = asked["required"]
    assert isinstance(need, list)
    harness, checks = repo.tool("backend/tests/rules/harness.py"), repo.tool("tools/checks/checklib.py")
    examples = []
    for rule, capability, kind in need:
        if kind == "planted" and not hasattr(checks.runner(capability), "HOOK_ONLY"):
            files, why = {}, ""
            try:
                files = harness.planted(capability, rule)
            except AssertionError as exc:
                why = str(exc)
            examples.append({"rule": rule, "capability": capability, "files": files, "why": why})
    return {**asked, "examples": examples}


if __name__ == "__main__":
    asked = Repo(ROOT)
    if sys.argv[1] in ("proofs", "in-force"):
        print(json.dumps(proofs(asked) if sys.argv[1] == "proofs" else in_force(asked)))
    else:
        print(json.dumps(asked.tool("tools/context_stack.py").ways_in(ROOT, sys.argv[2])))

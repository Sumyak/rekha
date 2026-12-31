"""The two starting shops, in a folder outside this repo:

PYTHONPATH=core .venv/bin/python evals/probes/screens/build.py rekha <folder>   # as Rekha writes it
(make setup in <folder>/rekha, then commit what it wrote)
PYTHONPATH=core .venv/bin/python evals/probes/screens/build.py blank <folder>   # only the starter code of that
"""

import datetime
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "opus56"))
import build as b  # the six-session trial's builder

import rekha
from rekha.pack import load_pack
from rekha.render import render


def with_rekha(W: Path) -> None:
    repo = W / "rekha"
    p = json.loads((b.ROOT / "evals/profiles/regulated-high/profile.json").read_text())
    p["created"] = datetime.date.today().isoformat()
    p["versions"] = dict(load_pack(rekha.ROOT, p["pack"]).versions)
    p["answers"]["A2"] = ["owner", "staff"]
    p["answers"]["A3"] = "Staff take an order at the counter → they mark it packed → the customer pays"
    (repo / ".rekha").mkdir(parents=True)
    (repo / ".rekha/profile.json").write_text(json.dumps(p, indent=2, ensure_ascii=False) + "\n")
    render(repo / ".rekha/profile.json", repo)
    b.run(repo, "git", "init", "-q", "-b", "main")
    b.run(repo, "git", "add", "-A")
    b.run(repo, "git", "commit", "-qm", "Rendered by Rekha")


def blank(W: Path) -> None:
    """Rekha's instructions, guard, rule checks, docs and packed tools taken out."""
    src, repo = W / "rekha", W / "blank"
    subprocess.run(["git", "clone", "-q", "--no-local", str(src), str(repo)], check=True)
    for d in (src / "tools").rglob("*"):
        if d.is_file() and "__pycache__" not in d.parts:
            t = repo / "tools" / d.relative_to(src / "tools")
            t.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(d, t)
    for name in (
        ".claude",
        ".pre-commit-config.yaml",
        "docs",
        "architecture",
        ".rekha",
        "NOTICE.md",
        ".github",
        "renovate.json",
        "tools/health",
        "tools/checks",
        "tools/scaffold",
        "tools/change.py",
        "tools/context.py",
        "tools/context_kinds.toml",
        "tools/context_stack.py",
        "tools/decision.py",
        "tools/plan.py",
        "tools/rules.py",
        "tools/merge.py",
        "backend/tests/rules",
        "backend/tests/architecture",
        "frontend/e2e/rules/a11y.spec.ts",
        "frontend/e2e/rules/keyboard.spec.ts",
        "frontend/e2e/rules/roles.spec.ts",
    ):
        p = repo / name
        shutil.rmtree(p) if p.is_dir() else p.unlink(missing_ok=True)
    for pat in ("AGENTS.md", "CLAUDE.md"):
        for p in repo.rglob(pat):
            if "node_modules" not in p.parts:
                p.unlink()
    steps = repo / "tools/verify_steps.toml"
    head, *blocks = re.split(r"(?m)^(?=\[\[step\]\])", steps.read_text())
    keep = b.PLAIN_STEPS | {"e2e"}
    steps.write_text(head + "".join(x for x in blocks if re.search(r'^id = "([^"]+)"', x, re.M).group(1) in keep))
    make = (repo / "Makefile").read_text().replace(".rekha/tools.pyz tools/worktree_env.py", "tools/worktree_env.py")
    top = re.sub(r"(?m)^# Rendered by Rekha.*\n(#.*\n)*", "", make[: make.index(".PHONY:")])
    targets = {m.group(1): m.group(0) for m in re.finditer(r"(?m)^([a-z0-9-]+):.*\n(?:\t.*\n)+", make)}
    T = (*b.PLAIN_TARGETS, "e2e")
    body = "\n".join(targets[t] for t in T).replace("tools/setup.py\n", "tools/setup.py --no-hooks\n", 1)
    (repo / "Makefile").write_text(f"{top}.PHONY: {' '.join(T)}\n\n{body}")
    words = ("owners take orders, staff pack them", "staff take orders and pack them")
    (repo / "README.md").write_text((b.HERE / "shop/README.md").read_text().replace(*words) + "\n")
    text = (repo / "README.md").read_text()
    (repo / "README.md").write_text("\n".join(line for line in text.splitlines() if "docs/" not in line) + "\n")
    (repo / "README.md").write_text((repo / "README.md").read_text() + (b.HERE / "arms/blank.md").read_text())
    shutil.rmtree(repo / ".git")
    b.run(repo, "git", "init", "-q", "-b", "main")
    for g in repo.rglob(".gitignore"):
        if g.parent != repo and "node_modules" not in g.parts:
            g.unlink()
    b.run(repo, "git", "add", "-A")
    b.run(repo, "git", "commit", "-qm", "The shop so far")


if __name__ == "__main__":
    {"rekha": with_rekha, "blank": blank}[sys.argv[1]](Path(sys.argv[2]).resolve())

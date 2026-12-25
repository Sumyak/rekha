# ruff: noqa: E501
"""Build one repo per arm of the Opus 5.6 comparison: the same shop, the same tests, different amounts of Rekha.

    uv run python evals/probes/opus56/build.py <work folder> [--no-browser] [--arms bare,guide,lean,full]

- `full`: what Rekha writes today for the `regulated-high` sample.
- `lean`: the guard and the owner's checks stay; the skills, review agents and long instructions become one short page.
- `guide`: the short page and the facts file, with ordinary lint, types and tests. No guard, no rule checks.
- `bare`: a README, the spec pages, the decisions, and ordinary lint, types and tests. No instructions, but Rekha's
  docs folders are there, and what their own READMEs say.
- `light`: `guide` with the kit of `../light/`: its page, its facts and the short guard. Only when asked for by name.
- `blank`: `bare` without the docs folders. The starter code (modules, scoping, jobs, sign-in) is the same in all five.

The product's own files (backend/modules, frontend, docs/spec, docs/decisions) are the same in every arm.
`<work>/start-<arm>` is the same four at the first commit, before the shop has any feature: the app in `tasks/life.toml`
is built from there.
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "core"), str(HERE)]

from decisions import DECISIONS, text  # noqa: E402

import rekha  # noqa: E402
from rekha.pack import load_pack  # noqa: E402
from rekha.render import render  # noqa: E402

ARMS = ("blank", "bare", "guide", "lean", "full")
WHO = {
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_AUTHOR_NAME": "Shop",
    "GIT_AUTHOR_EMAIL": "shop@example.test",
    "GIT_COMMITTER_NAME": "Shop",
    "GIT_COMMITTER_EMAIL": "shop@example.test",
}
PLAIN_STEPS = {
    "format-py", "format-ts", "lint-py", "lint-ts", "types-py", "types-ts", "migrations", "api-drift", "routes-drift",
    "unit-py", "unit-ts",
}  # fmt: skip
PLAIN_TARGETS = ("setup", "dev", "worker", "fix", "lint", "typecheck", "test", "verify-fast", "verify", "api")


def run(repo: Path, *argv: str) -> str:
    env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "MAKEFLAGS", "MAKELEVEL")}
    done = subprocess.run(argv, cwd=repo, env={**env, **WHO}, capture_output=True, text=True)
    if done.returncode != 0:
        raise SystemExit(f"{repo.name}: {' '.join(argv)} failed\n{done.stdout[-5000:]}{done.stderr[-3000:]}")
    return done.stdout


def swap(path: Path, old: str, new: str) -> None:
    whole = path.read_text()
    assert whole.count(old) == 1, (path, old, whole.count(old))
    path.write_text(whole.replace(old, new))


def rendered(repo: Path, no_browser: bool) -> None:
    """What Rekha writes for the sample shop, set up, in the shop's time zone."""
    profile = json.loads((ROOT / "evals/profiles/regulated-high/profile.json").read_text())
    profile["created"] = datetime.date.today().isoformat()
    profile["versions"] = dict(load_pack(rekha.ROOT, profile["pack"]).versions)
    (repo / ".rekha").mkdir(parents=True)
    (repo / ".rekha/profile.json").write_text(json.dumps(profile, indent=2, ensure_ascii=False) + "\n")
    render(repo / ".rekha/profile.json", repo)
    run(repo, "git", "init", "-q", "-b", "main")
    run(repo, "git", "add", "-A")
    run(repo, "git", "commit", "-qm", "Rendered by Rekha")
    setup(repo, no_browser)
    shutil.copy(HERE / "shop/README.md", repo / "README.md")
    swap(repo / "backend/config/settings/base.py", '"TIME_ZONE", "UTC"', '"TIME_ZONE", "Asia/Kolkata"')
    run(repo, "make", "api")


def features(repo: Path) -> None:
    """The made-up shop, built: orders, reminders and reports, and the reminder rule on."""
    shutil.copytree(HERE / "shop/backend", repo / "backend", dirs_exist_ok=True)
    routers = "".join(
        f'api.add_router("/{module}/{name}", "modules.{module}.{name}.endpoint.router")\n'
        for module, name in (
            ("orders", "send_reminder"), ("orders", "edit_note"), ("reports", "daily_sales"), ("reports", "packing_slip"),
        )
    )  # fmt: skip
    swap(repo / "backend/config/api.py", "# routers:end", routers + "# routers:end")
    for module in ("orders", "reports"):
        page = repo / f"docs/spec/{module}.md"
        lines = (HERE / f"shop/spec-{module}.md").read_text()
        page.write_text(
            page.read_text().replace(
                "## Current behaviour set by agents", lines + "\n## Current behaviour set by agents", 1
            )
        )
    for row in DECISIONS:
        (repo / f"docs/decisions/{row[0]}-{row[1]}.md").write_text(text(row))
    run(repo, "make", "new-migration", "MODULE=orders")
    rules = repo / "docs/rules.md"
    head, entry = rules.read_text().split("### R-NEVER-3", 1)
    entry = entry.replace(
        "- Entry points: none yet",
        "- Entry points: endpoint `POST /api/orders/send_reminder/{order_id}`"
        "\n- Not applicable: endpoint `POST /api/orders/edit_note/{order_id}` (it changes a note and sends nothing)",
        1,
    )
    rules.write_text(f"{head}### R-NEVER-3{entry}")
    run(repo, "make", "fix")
    run(repo, "make", "api")
    run(repo, "make", "rule-activate", "RULE=R-NEVER-3", "TARGET=orders")


def setup(repo: Path, no_browser: bool) -> None:
    """`make setup`. Where the browser can't be downloaded (`--no-browser`), without that one step."""
    path = repo / "tools/setup.py"
    kept = path.read_text()
    if no_browser:
        start = kept.index('        step(\n            env,\n            "installing the browser')
        path.write_text(kept[:start] + kept[kept.index("    return env\n", start) :])
    try:
        plain = not (repo / ".pre-commit-config.yaml").exists()
        run(
            repo,
            "uv",
            "run",
            "--no-project",
            "--python",
            "3.13",
            "python",
            "-P",
            "tools/setup.py",
            *(["--no-hooks"] if plain else []),
        )
    finally:
        path.write_text(kept)


def short_page(repo: Path, *parts: str) -> None:
    (repo / "AGENTS.md").write_text("".join((HERE / f"arms/{part}.md").read_text() for part in parts))


def lean(repo: Path) -> None:
    for skill in (repo / ".claude/skills").iterdir():
        shutil.rmtree(skill)
    shutil.rmtree(repo / ".claude/agents")
    short_page(repo, "guide", "guard")


def plain(repo: Path) -> None:
    """Rekha taken out: its instructions, guard, rule checks and their tests. What runs the product stays."""
    for name in (".claude", ".pre-commit-config.yaml", "docs/facts.md", "docs/rules.md", "docs/plans", "docs/handoffs", "NOTICE.md",
                 "docs/parked.md", "docs/cleanup.md", "tools/guard", "tools/health", "tools/checks", "tools/scaffold",
                 "tools/change.py", "tools/context.py", "tools/context_kinds.toml", "tools/decision.py", "tools/plan.py", "tools/rules.py",
                 "backend/tests/rules", "backend/tests/architecture", ".rekha/profile.json", ".rekha/manifest.json",
                 ".rekha/roles.toml", ".github", "renovate.json"):  # fmt: skip
        path = repo / name
        shutil.rmtree(path) if path.is_dir() else path.unlink(missing_ok=True)
    for path in [*repo.glob("AGENTS.md"), *repo.glob("CLAUDE.md"), *repo.glob("backend/**/AGENTS.md"), *repo.glob("backend/**/CLAUDE.md"),
                 *repo.glob("frontend/src/**/AGENTS.md"), *repo.glob("frontend/src/**/CLAUDE.md")]:  # fmt: skip
        path.unlink()
    tests = repo / "backend/modules/orders/tests/test_reminders_wired.py"
    if tests.exists():
        kept = [line for line in tests.read_text().splitlines(keepends=True) if "harness" not in line]
        tests.write_text("".join(kept))
    steps = repo / "tools/verify_steps.toml"
    head, *blocks = re.split(r"(?m)^(?=\[\[step\]\])", steps.read_text())
    steps.write_text(
        head + "".join(b for b in blocks if re.search(r'^id = "([^"]+)"', b, re.M).group(1) in PLAIN_STEPS)
    )
    make = (repo / "Makefile").read_text()
    top = make[: make.index(".PHONY:")]
    targets = {m.group(1): m.group(0) for m in re.finditer(r"(?m)^([a-z-]+):.*\n(?:\t.*\n)+", make)}
    body = "\n".join(targets[t] for t in PLAIN_TARGETS).replace("tools/setup.py\n", "tools/setup.py --no-hooks\n", 1)
    (repo / "Makefile").write_text(f"{top}.PHONY: {' '.join(PLAIN_TARGETS)}\n\n{body}")


def blank(repo: Path) -> None:
    """`bare` without the docs folders, which tell an agent where to write a rule and how: a README and the code."""
    plain(repo)
    for name in ("docs", "architecture", ".rekha"):
        shutil.rmtree(repo / name)
    readme = repo / "README.md"
    kept = [line for line in readme.read_text().splitlines(keepends=True) if "docs/" not in line]
    readme.write_text("".join(kept) + (HERE / "arms/blank.md").read_text())


def guide(repo: Path, facts: str) -> None:
    plain(repo)
    short_page(repo, "guide")
    (repo / "CLAUDE.md").write_text("@AGENTS.md\n@docs/facts.md\n")
    facts = facts.replace("Generated from `.rekha/profile.json`. Don't edit it: change the answer and re-render.\n", "")
    facts = re.sub(r"(?ms)^## Reviewers\n.*?(?=^## )", "", facts)
    (repo / "docs/facts.md").write_text(re.sub(r"(?m)^All of them, with their checks:.*\n", "", facts))


def light(repo: Path, facts: str) -> None:
    guide(repo, facts)
    kit = HERE.parent / "light/kit"
    page, start = (kit / "AGENTS.md").read_text(), (HERE / "arms/guide.md").read_text()
    layout = next(line for line in start.splitlines() if line.startswith("- `backend/modules/"))
    for old, new in (
        ("# {{product}}\n\n{{what it is, who uses it, and what a mistake would cost: two or three sentences}}\n\n", start.split("## Where")[0]),
        ("- {{the app's layout and the commands to run, test and check it: only what a newcomer would get wrong}}", layout),
        ("{{The owner merges.}}", "Never commit to `main`."),
        ("{{`make verify`}}", "`make verify`"),
        ("{{pick the sensible option, build it and say so in your report | ask, with your pick}}",
         "pick the sensible option, build it and say so in your report"),
    ):  # fmt: skip
        assert page.count(old) == 1, old
        page = page.replace(old, new)
    assert "{{" not in page
    (repo / "AGENTS.md").write_text(page)
    own = (kit / "facts.md").read_text()
    for old, new in (
        ("{{name}}", "the shop's owner"),
        ("{{pick and report | ask}}", "pick and report"),
        ("- {{the owner's own}}\n", "- a new package\n- sign-in, permissions and payments\n"),
        ("- {{each of the owner's nevers, in their words}}", "- Never call the payment provider outside payments.\n- Never change a signed agreement.\n- Never send an order reminder after 9 pm."),
        ("{{nothing yet | real people's data | money | several agents at once}}", "real people's data and money"),
        (" {{What that adds: a specialist reviewer for sign-in, money and personal data; rules locked in the database.}}", " So a change to sign-in, money, personal data or stored data gets a second look at just that: give the reviewer that job in so many words."),
    ):  # fmt: skip
        assert own.count(old) == 1, old
        own = own.replace(old, new)
    assert "{{" not in own
    (repo / "docs/facts.md").write_text(own)
    (repo / ".claude/guard").mkdir(parents=True)
    shutil.copy(kit / "guard.py", repo / ".claude/guard/guard.py")
    shutil.copy(kit / "settings.json", repo / ".claude/settings.json")
    with (repo / ".gitignore").open("a") as f:
        f.write("\n.claude/guard/log/\n")


def commit(repo: Path, message: str) -> None:
    run(repo, "git", "add", "-A")
    run(repo, "git", "-c", "core.hooksPath=/dev/null", "commit", "-qm", message)


def copy(source: Path, repo: Path) -> None:
    run(source.parent, "git", "clone", "-q", "--no-local", str(source), str(repo))
    run(repo, "git", "remote", "remove", "origin")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("work", type=Path)
    parser.add_argument("--no-browser", action="store_true")
    parser.add_argument("--arms", default=",".join(ARMS))
    args = parser.parse_args()
    work: Path = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    start = work / "start-full"
    if not start.exists():
        rendered(start, args.no_browser)
        commit(start, "The first commit")
    if not (work / "full").exists():
        copy(start, work / "full")
        setup(work / "full", args.no_browser)
        features(work / "full")
        commit(work / "full", "The shop")
    for source in (start, work / "full"):
        for arm in args.arms.split(","):
            repo = work / source.name.replace("full", arm)
            if repo.exists() or repo.name == "blank":  # only the growing app starts from nothing
                continue
            copy(source, repo)
            if arm == "lean":
                lean(repo)
            elif arm == "blank":
                blank(repo)
            elif arm == "guide":
                guide(repo, (repo / "docs/facts.md").read_text())
            elif arm == "light":
                light(repo, (repo / "docs/facts.md").read_text())
            else:
                plain(repo)
            shutil.rmtree(repo / ".git")  # no history: nothing taken out can be found again in it
            run(repo, "git", "init", "-q", "-b", "main")
            commit(repo, "The shop")
    print("built:", ", ".join(p.name for p in sorted(work.iterdir()) if p.is_dir()))


if __name__ == "__main__":
    main()

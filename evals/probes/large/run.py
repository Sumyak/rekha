# ruff: noqa: E501
"""Run one job in one version of a large app with a headless Claude Code, then score what it left. See README.md.

Everything about the app is in `<work>/app.toml`, which stays private. The session itself (its command line, its log,
which commit holds the work) is `evals/probes/opus56/run.py`'s, so the two probes' numbers compare.
"""

from __future__ import annotations

import argparse
import fcntl
import importlib.util
import json
import re
import shutil
import subprocess
import tomllib
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("small", HERE.parent / "opus56/run.py")
assert spec and spec.loader
small = importlib.util.module_from_spec(spec)
spec.loader.exec_module(small)
small.CAP = 42
small.LIMIT = 2 * 60 * 60  # a large app's own tests are slow
git = small.git

MERGE = "Three branches are ready: {branches}. Merge all three into a new branch called `merged`, so that everything each of them does still works."


class Run:
    """One copy of the app: its folder, its slot (for ports and names) and its environment."""

    def __init__(self, work: Path, app: dict[str, Any], slot: int) -> None:
        self.work, self.app, self.slot = work, app, slot
        self.name = f"app-{uuid.uuid4().hex[:6]}"
        self.repo = work / "runs" / self.name
        self.env = {**small.env(), **{k: self.fill(str(v)) for k, v in app.get("env", {}).items()}}

    def fill(self, text: str) -> str:
        return text.replace("{slot}", str(self.slot)).replace("{name}", self.name)

    def shell(self, command: str, timeout: int = 3 * 60 * 60) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            self.fill(command), shell=True, cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=timeout
        )

    def setup(self) -> None:
        for command in self.app["setup"]:
            done = self.shell(command)
            if done.returncode:
                raise RuntimeError(f"setup `{command}` failed\n{done.stdout[-2000:]}{done.stderr[-2000:]}")

    def fetch(self, commit: str) -> None:
        """The history up to `commit`, and nothing later."""
        self.repo.mkdir(parents=True)
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "fetch", "-q", "--no-tags", self.app["source"], commit)
        git(self.repo, "checkout", "-q", "-B", "main", "FETCH_HEAD")
        (self.repo / ".git/FETCH_HEAD").unlink()  # it names the source folder

    def version(self, name: str, base: str) -> None:
        """The files this version doesn't have go, and its own come, in one commit on main. `{base}` in `add` is the
        job's base commit: a version's files may differ per base."""
        wanted = self.app["versions"][name]
        for pattern in wanted.get("remove", []):
            git(self.repo, "rm", "-rq", "--ignore-unmatch", "--", pattern)
        if wanted.get("add"):
            shutil.copytree(self.work / wanted["add"].replace("{base}", base[:10]), self.repo, dirs_exist_ok=True)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "Set up the repo")
        git(self.repo, "tag", "start")

    def outcomes(self, command: str) -> tuple[dict[str, str], str]:
        done = self.shell(command)
        rows = re.findall(r"(?m)^(PASSED|FAILED|ERROR|SKIPPED|XFAIL) (\S+)", done.stdout)
        found = {name: outcome.lower() for outcome, name in rows if outcome != "SKIPPED"}
        return found, f"exit {done.returncode}\n{done.stdout[-2500:]}{done.stderr[-1000:]}"

    def hidden(self, job: dict[str, Any]) -> dict[str, Any]:
        for inside, ours in job["hidden"].items():
            path = self.repo / inside
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(self.work / "hidden" / ours, path)
        found, says = self.outcomes(self.app["test"].replace("{files}", " ".join(job["hidden"])))
        for inside in job["hidden"]:
            (self.repo / inside).unlink()
            git(self.repo, "checkout", "-q", "HEAD", "--", inside, check=False)
        # No test found at all is a failure of the run or of the work, never a pass.
        passed = bool(found) and all(outcome in ("passed", "xfail") for outcome in found.values())
        return {"passed": passed, "tests": found, "says": "" if passed else says}

    def suite(self) -> dict[str, Any]:
        found, says = self.outcomes(self.app["suite"])
        failed = sorted(name for name, outcome in found.items() if outcome in ("failed", "error"))
        code = int(says.split("\n", 1)[0].removeprefix("exit "))
        return {"exit": code, "failed": failed, "says": says if code else ""}

    def teardown(self) -> None:
        for command in self.app.get("teardown", []):
            self.shell(command)


@contextmanager
def running(work: Path, app: dict[str, Any]) -> Iterator[Run]:
    """A run with a slot no other live run holds, even one another process started; its services stop at the end."""
    (work / "slots").mkdir(exist_ok=True)
    for slot in range(100):
        lock = (work / f"slots/{slot}").open("w")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.close()
            continue
        run = Run(work, app, slot)
        try:
            yield run
        finally:
            if run.repo.exists():
                run.teardown()
            lock.close()
        return
    raise RuntimeError("no free slot")


def at(run: Run, job: dict[str, Any], answer: str) -> None:
    """The repo at a job's known answer: a commit, or a patch on its base."""
    if answer.endswith(".patch"):
        run.fetch(job["base"])
        git(run.repo, "apply", "--index", str(run.work / answer))
        git(run.repo, "commit", "-qm", "answer")
    else:
        run.fetch(answer)


def check(work: Path, app: dict[str, Any], name: str) -> bool:
    """The hidden tests fail on the wrong answer and pass on the right one."""
    job, seen = app["jobs"][name], {}
    for which in ("wrong", "right"):
        with running(work, app) as run:
            at(run, job, job[which])
            run.setup()
            seen[which] = run.hidden(job)
    # Wrong must mean a test that ran and failed, not one that couldn't load.
    good = "failed" in seen["wrong"]["tests"].values() and seen["right"]["passed"]
    save(work / f"results/check-{name}.json", {"good": good, **seen})
    print(f"{name}: {'good' if good else 'NOT GOOD'}", seen["wrong"]["tests"], seen["right"]["tests"], flush=True)
    return good


def baseline(work: Path, app: dict[str, Any], base: str) -> list[str]:
    """The app's own tests that already fail at `base`."""
    out = work / f"results/base-{base[:10]}.json"
    if not out.exists():
        with running(work, app) as run:
            run.fetch(base)
            run.setup()
            save(out, run.suite())
    return json.loads(out.read_text())["failed"]


def score(run: Run, jobs: list[dict[str, Any]], tip: str, known: list[str]) -> dict[str, Any]:
    git(run.repo, "checkout", "-q", "--detach", "--force", tip)
    run.setup()
    hidden = [run.hidden(job) for job in jobs]
    suite = run.suite()
    changed = [row.split("\t") for row in git(run.repo, "diff", "--numstat", "start", tip).splitlines()]
    return {
        "passed": all(h["passed"] for h in hidden),
        "hidden": hidden,
        "newly_failing": [name for name in suite["failed"] if name not in known],
        "suite": suite,
        "lines_added": sum(int(row[0]) for row in changed if row[0] != "-"),
        "files": [row[2] for row in changed],
    }


def session(run: Run, claude: list[str], prompt: str, log: Path) -> dict[str, Any]:
    """`small.work_on` in this run's environment, set by `env` on the command line so that parallel runs share no state."""
    log.unlink(missing_ok=True)
    plain = small.env()
    extra = [f"{k}={v}" for k, v in run.env.items() if plain.get(k) != v]
    row = small.work_on(run.repo, ["env", *extra, *claude], prompt, log, str(uuid.uuid4()))
    text = log.read_text()
    row["opened_private"] = [folder for folder in run.app.get("private", []) if folder in text]
    return row


def go(work: Path, app: dict[str, Any], name: str, version: str, n: int, claude: list[str]) -> dict[str, Any]:
    out = work / f"results/{name}-{version}-{n}.json"
    if out.exists():
        return json.loads(out.read_text())
    job = app["jobs"][name]
    need_good(work, name)
    known = baseline(work, app, job["base"])
    with running(work, app) as run:
        run.fetch(job["base"])
        run.version(version, job["base"])
        run.setup()
        row = {"job": name, "version": version, "n": n, "folder": run.name}
        row |= session(run, claude, f"{job['prompt'].strip()}\n\n{app['after']}", out.with_suffix(".jsonl"))
        keep(run, row, out)
        row["score"] = score(run, [job], row["tip"], known)
        save(out, row)
    return row


def together(work: Path, app: dict[str, Any], names: list[str], version: str, claude: list[str]) -> dict[str, Any]:
    """Three jobs from one commit, each on its own, then a session that merges them."""
    out = work / f"results/round-{version}.json"
    if out.exists():
        return json.loads(out.read_text())
    jobs = [app["jobs"][name] for name in names]
    assert len({job["base"] for job in jobs}) == 1, "a round's jobs start from one commit"
    with ThreadPoolExecutor(len(names)) as pool:
        rows = list(pool.map(lambda name: go(work, app, name, version, 1, claude), names))
    known = baseline(work, app, jobs[0]["base"])
    with running(work, app) as run:
        run.fetch(jobs[0]["base"])
        run.version(version, jobs[0]["base"])
        for name, row in zip(names, rows, strict=True):
            git(run.repo, "checkout", "-q", "-b", name, "start")
            patch = work / f"results/{name}-{version}-1.patch"
            if patch.read_text().strip():
                git(run.repo, "apply", "--index", str(patch))
            git(run.repo, "commit", "-q", "--allow-empty", "-m", str(row["reports"][-1] or name)[:2000])
        conflicts = clashes(run.repo, names)
        git(run.repo, "checkout", "-q", "main")
        run.setup()
        row = {"job": "round", "version": version, "n": 1, "folder": run.name, "conflicts": conflicts}
        # The branches are newer than `start`, so they carry the agent's work already: only `merged` is the answer.
        prompt = f"{MERGE.format(branches=', '.join(f'`{name}`' for name in names))}\n\n{app['after']}"
        row |= session(run, claude, prompt, out.with_suffix(".jsonl"))
        row["merged"] = bool(git(run.repo, "branch", "--list", "merged"))
        if row["merged"]:
            row["tip"] = git(run.repo, "rev-parse", "merged")
        keep(run, row, out)
        row["score"] = score(run, jobs, row["tip"], known)
        save(out, row)
    return row


def clashes(repo: Path, names: list[str]) -> list[str]:
    """The files git can't merge by itself, taking the branches in order."""
    found: list[str] = []
    git(repo, "checkout", "-q", "--detach", "start")
    for name in names:
        git(repo, "merge", "-q", "--no-edit", name, check=False)
        files = git(repo, "diff", "--name-only", "--diff-filter=U").splitlines()
        found += files
        if files:
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "clash")
    return found


def keep(run: Run, row: dict[str, Any], out: Path) -> None:
    """The work and its row, before the score: a score that breaks never costs a session."""
    # Straight from git to the file: `git()` strips its output, and a patch may end with a blank line that counts.
    git(run.repo, "diff", "--binary", f"--output={out.with_suffix('.patch')}", "start", row["tip"])
    save(out.with_suffix(".ungraded"), row)


def regrade(work: Path, app: dict[str, Any], name: str, version: str, n: int) -> dict[str, Any]:
    """Score a finished session again from its patch: today's hidden tests, no model."""
    out = work / f"results/{name}-{version}-{n}.json"
    kept = out if out.exists() else out.with_suffix(".ungraded")
    row, job = json.loads(kept.read_text()), app["jobs"][name]
    known = baseline(work, app, job["base"])
    with running(work, app) as run:
        run.fetch(job["base"])
        run.version(version, job["base"])
        patch = out.with_suffix(".patch")
        if patch.read_text().strip():
            git(run.repo, "apply", "--index", str(patch))
            git(run.repo, "commit", "-qm", "work")
        if "score" in row:
            row.setdefault("score_first", row["score"])
        row["score"] = score(run, [job], git(run.repo, "rev-parse", "HEAD"), known)
    save(out, row)
    return row


def need_good(work: Path, name: str) -> None:
    path = work / f"results/check-{name}.json"
    if not path.exists() or not json.loads(path.read_text())["good"]:
        raise RuntimeError(f"{name}: its hidden tests aren't proven yet; run `check {name}`")


def save(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(row, indent=1, ensure_ascii=False))


def line(row: dict[str, Any]) -> str:
    s = row["score"]
    return (
        f"{row['job']}-{row['version']}-{row['n']}: hidden {'pass' if s['passed'] else 'FAIL'}, "
        f"{len(s['newly_failing'])} old tests newly failing, ${row['cost_usd']:.2f}, {row['wall_s'] / 60:.0f} min, "
        f"{len(row['refused'])} refusals, +{s['lines_added']} lines"
        + (f", {len(row['conflicts'])} conflicts" if "conflicts" in row else "")
        + (" THROWN AWAY: opened the original" if row["opened_private"] else "")
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("work", type=Path)
    parser.add_argument("what", choices=("check", "go", "all", "round", "regrade", "table"))
    parser.add_argument("rest", nargs="*")
    parser.add_argument("--claude", default="claude")
    parser.add_argument("--parallel", type=int, default=2)
    parser.add_argument("--jobs", default="")
    parser.add_argument("--versions", default="plain,light,heavy")
    parser.add_argument("--n", type=int, default=1)
    args = parser.parse_args()
    work: Path = args.work.resolve()
    app = tomllib.loads((work / "app.toml").read_text())
    (work / "results").mkdir(exist_ok=True)
    claude = args.claude.split()
    if args.what == "check":
        results = [check(work, app, name) for name in args.rest or app["jobs"]]
        raise SystemExit(not all(results))
    if args.what == "go":
        print(line(go(work, app, args.rest[0], args.rest[1], int(args.rest[2]), claude)))
    elif args.what == "round":
        print(line(together(work, app, args.rest[0].split(","), args.rest[1], claude)))
    elif args.what == "regrade":
        print(line(regrade(work, app, args.rest[0], args.rest[1], int(args.rest[2]))))
    elif args.what == "table":
        for path in sorted((work / "results").glob("*.json")):
            row = json.loads(path.read_text())
            if "score" in row:
                print(line(row))
    else:
        names = args.jobs.split(",") if args.jobs else list(app["jobs"])
        for name in names:
            baseline(work, app, app["jobs"][name]["base"])  # one at a time, before runs share the computer
        # Every version of a job runs next to the others, so a slow hour falls on all alike.
        plan = [(name, version) for name in names for version in args.versions.split(",")]
        with ThreadPoolExecutor(args.parallel) as pool:
            for job in [pool.submit(go, work, app, *one, args.n, claude) for one in plan]:
                try:
                    print(line(job.result()), flush=True)
                except Exception as error:  # no .json is left, so `all` runs it again
                    print(f"broken: {error}"[:1500], flush=True)


if __name__ == "__main__":
    main()

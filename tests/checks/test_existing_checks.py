"""The checks an app that already existed gets (packs/existing): a new violation is caught, an old one never said."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PACK = REPO / "packs/existing/templates/tools/checks"
SHARED = ("against_main.py", "checklib.py", "report.py", "run.py")
RULES = """[
 {"id": "R-NEVER-1", "slug": "never_1", "text": "Refunds go through payments", "source": "never", "state": "active",
  "capabilities": ["banned-api"], "waiting": [], "fingerprint": "x"},
 {"id": "R-NEVER-2", "slug": "never_2", "text": "No refund above what was paid", "source": "never", "state": "active",
  "capabilities": ["rule-test"], "waiting": [], "fingerprint": "x"},
 {"id": "R-SECRETS", "slug": "secrets", "text": "No secrets", "source": "default", "state": "active",
  "capabilities": ["secret-scan"], "waiting": [], "fingerprint": "x"}
]"""
DATA = {
    "banned_api.toml": '[[instance]]\nrule = "R-NEVER-1"\npattern = "gateway.refund"\nallowed = ["src/payments/**"]\n'
    'message = "a refund outside payments"\nfix = "call payments"\n',
    "rule_test.toml": '[[instance]]\nrule = "R-NEVER-2"\ntests = ["**/*.test.ts", "**/test_*.py"]\n'
    'message = "the owner\'s rule"\nfix = "write a test"\n',
    "secret_scan.toml": '[[instance]]\nrule = "R-SECRETS"\nmessage = "a key is written down"\nfix = "take it out"\n',
}


def shared(name: str) -> Path:
    places = (REPO / "core/templates/tools/checks", REPO / "packs/django-react/templates/tools/checks")
    return next(p / name for p in places if (p / name).is_file())


class Repo:
    def __init__(self, root: Path):
        self.root = root
        checks = root / "tools/checks"
        checks.mkdir(parents=True)
        for file in [*(shared(n) for n in SHARED), *PACK.glob("*.py")]:
            shutil.copy(file, checks)
        for name, text in DATA.items():
            (checks / name).write_text(text)
        (checks / "rules.json").write_text(RULES)
        self.git("init", "-q", "-b", "main")

    def git(self, *args: str) -> None:
        who = ["-c", "user.name=t", "-c", "user.email=t@localhost"]
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        subprocess.run(["git", *who, *args], cwd=self.root, check=True, capture_output=True, env=env)

    def write(self, files: dict[str, str | None]) -> None:
        for path, text in files.items():
            file = self.root / path
            if text is None:
                file.unlink()
                continue
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text)

    def main(self, files: dict[str, str | None]) -> None:
        self.write(files)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "on main")
        self.git("checkout", "-q", "-b", "work")

    def run(self, *args: str) -> str:
        script = args[0] if args[0].endswith(".py") else "run.py"
        rest = args[1:] if args[0].endswith(".py") else args
        command = [sys.executable, "-P", f"tools/checks/{script}", *rest]
        done = subprocess.run(command, cwd=self.root, capture_output=True, text=True, check=False)
        assert done.returncode in (0, 1), done.stderr
        return done.stdout

    def places(self, what: str) -> list[str]:
        return [
            line.split(" in ", 1)[1].split(": ")[0] for line in self.run(what).splitlines() if " broken in " in line
        ]


@pytest.fixture
def repo(tmp_path: Path) -> Repo:
    return Repo(tmp_path)


USE = "await gateway.refund(id);\n"


def test_an_old_use_is_silent_and_a_new_one_is_not(repo: Repo) -> None:
    repo.main({"src/a.ts": USE, "src/b.ts": "x();\n", "src/payments/p.ts": USE})
    assert repo.places("banned-api") == []
    repo.write({"src/a.ts": "// more\n" + USE, "src/payments/p.ts": USE + USE})
    assert repo.places("banned-api") == []
    repo.write({"src/a.ts": "// more\n" + USE + "y();\n" + "gateway.refund(other);\n", "src/b.ts": "x();\n" + USE})
    assert repo.places("banned-api") == ["src/a.ts:4", "src/b.ts:2"]


def test_an_old_use_may_be_edited_moved_and_renamed(repo: Repo) -> None:
    body = "".join(f"line{n}();\n" for n in range(20))
    repo.main({"src/a.ts": body + USE, "src/b.ts": USE + "b();\n", "src/c.ts": "c();\n"})
    repo.write({"src/a.ts": None, "src/new/a.ts": body + USE + "more();\n"})
    repo.write({"src/b.ts": "b();\n", "src/c.ts": "c();\n" + USE})
    repo.git("add", "-A")
    assert repo.places("banned-api") == []
    repo.write({"src/new/a.ts": body + "await gateway.refund(id, 'edited');\n"})
    assert repo.places("banned-api") == []


def test_a_copy_and_a_move_out_of_the_allowed_place_are_new(repo: Repo) -> None:
    repo.main({"src/payments/p.ts": "a();\n" + USE, "src/a.ts": "a();\nb();\n" + USE})
    repo.write({"src/payments/p.ts": "a();\n", "src/b.ts": USE, "src/a2.ts": "a();\nb();\n" + USE})
    assert repo.places("banned-api") == ["src/a2.ts:3", "src/b.ts:1"]


def test_on_main_itself_what_is_not_committed_counts(repo: Repo) -> None:
    repo.main({"src/a.ts": USE})
    repo.git("checkout", "-q", "main")
    repo.write({"src/b.ts": USE})
    assert repo.places("banned-api") == ["src/b.ts:1"]


def test_a_rule_no_test_names_is_said_and_one_that_loses_its_test_fails(repo: Repo) -> None:
    repo.main({"src/a.test.ts": "it('pays', f)\n"})
    assert "Worth fixing" in repo.run("rule-test")
    repo.write({"src/a.test.ts": "it('r_never_2 pays', f)\n", "src/b.test.ts": "// R-NEVER-20\n"})
    assert repo.run("rule-test") == "No rule broken.\n"
    repo.git("add", "-A")
    repo.git("commit", "-q", "-m", "x")
    repo.git("branch", "-f", "main")
    repo.write({"src/a.test.ts": "it('pays', f)\n"})
    assert "the test that names it is gone" in repo.run("rule-test")
    assert "Worth fixing" not in repo.run("rule-test")


KEY = "AKIA" + "Q7" * 8


def test_a_new_key_is_caught_and_never_printed(repo: Repo) -> None:
    repo.main({"env": f"OLD={KEY}\n"})
    repo.write({"env": f"a=1\nOLD={KEY}\n", "docs/x.md": "AKIAIOSFODNN7EXAMPLE\n"})
    assert repo.places("secret-scan") == []
    new = KEY.replace("Q", "Z")
    repo.write({"env": f"a=1\nOLD={KEY}\nNEW={new}\n"})
    said = repo.run("secret-scan")
    assert "env:3: a key is written down: what looks like a cloud access key id" in said and new not in said
    words = "- The owner's words: yes, a made-up key\n\nenv\n"
    repo.write({"docs/decisions/0002-key.md": words})
    assert repo.places("secret-scan") == []


def test_the_kinds_of_key_are_the_readiness_scores(monkeypatch: pytest.MonkeyPatch) -> None:
    from rekha.readiness import checks

    for folder in (PACK, shared("checklib.py").parent):
        monkeypatch.syspath_prepend(str(folder))
    import importlib.util

    spec = importlib.util.spec_from_file_location("existing_secret_scan", PACK / "secret_scan.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert [(k, p.pattern) for k, p in module.SECRETS] == [(k, p.pattern) for k, p in checks.SECRETS]


def test_every_check_catches_its_own_example(repo: Repo) -> None:
    repo.main({"src/a.ts": USE})
    said = repo.run("prove.py")
    assert (
        said
        == "Each check caught its example: R-NEVER-1 (banned-api), R-NEVER-2 (rule-test), R-SECRETS (secret-scan).\n"
    )

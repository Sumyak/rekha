"""`make cleanup`: things planted that nothing uses, beside things that only look so."""

from __future__ import annotations

import datetime
import json
import subprocess
from pathlib import Path

import pytest

from health import cleanup, leftovers
from health.repo import Repo

ORDERS = "backend/modules/orders"
SCREENS = "frontend/src/features/orders"

LEFT = {
    f"{ORDERS}/before.py": "def old_sum():\n    return 1\n",  # a file nothing imports
    f"{ORDERS}/sums.py": """
import functools

from modules.orders import words

UNUSED_LIMIT = 5


def used():
    return words.greet() + shown()


def shown():
    return 1


def forgotten():
    return 2


def only_tested():
    return 3


def first_of_two():
    return second_of_two()


def second_of_two():
    return 4


def ping(n):
    return pong(n - 1) if n else 0


def pong(n):
    return ping(n)


class OldNote:
    pass


@functools.cache
def cached_for_nobody():
    return forgotten_too


forgotten_too = 7
""",
    f"{ORDERS}/tests/test_sums.py": """
from modules.orders.sums import only_tested


def test_it():
    assert only_tested()
""",
    f"{SCREENS}/Old.tsx": "export function Old() {\n  return <p>Old</p>;\n}\n",
    f"{SCREENS}/sums.ts": """
export const SPARE = 5;

/** What `spareSum` was for. */
export function spareSum(a: number) {
  return a;
}

export function shownSum(a: number) {
  return a + 1;
}

export type SpareShape = { a: number };
""",
    f"{SCREENS}/sums.test.ts": 'import { spareSum } from "./sums";\n\nspareSum(1);\n',
}
LOOKS = {
    f"{ORDERS}/words.py": """
import importlib


def greet():
    return 1


def by_path():
    return 2


def make_letter():
    return 3


def make_label():
    return 4


def in_a_migration():
    return 5


def imported_inside():
    return 6


def handed_on():
    return 7


def by_whole_name():
    return 8


class Shape:
    pass


def any_of(kind):
    return getattr(importlib.import_module(__name__), f"make_{kind}")


def start():
    return any_of("letter"), getattr(importlib.import_module(__name__), "by_whole_name")
""",
    f"{ORDERS}/models.py": """
from modules.core.api import BaseModel


class Told(BaseModel):  # a table of the app's own base, named as pydantic's is
    pass
""",
    "backend/modules/core/api.py": "from modules.core.base import BaseModel\n",
    "backend/modules/core/base.py": "from django.db import models\n\n\nclass BaseModel(models.Model):\n    pass\n",
    f"{ORDERS}/management/__init__.py": "",
    f"{ORDERS}/management/commands/__init__.py": "",
    f"{ORDERS}/management/commands/tidy.py": """
from django.core.management import BaseCommand

from modules.orders.api import handed_on as passed


class Command(BaseCommand):
    def handle(self, *args, **options):
        from modules.orders.words import imported_inside

        imported_inside()
        passed()
""",
    f"{ORDERS}/migrations/0099_words.py": "from modules.orders.words import in_a_migration\n\nin_a_migration()\n",
    f"{SCREENS}/words.ts": """
export const label = () => 1;

export const sign = () => 2;

export type Word = string;
""",
    f"{SCREENS}/index.ts": 'export { label } from "./words";\nexport type { Word } from "./words";\n',
    f"{SCREENS}/Late.tsx": "export default function Late() {\n  return <p>Late</p>;\n}\n",
    "frontend/src/app/routes/_app/words.tsx": """
import { createFileRoute } from "@tanstack/react-router";
import { lazy } from "react";

import { label, type Word } from "../../../features/orders";
import { shownSum } from "../../../features/orders/sums";
import * as words from "../../../features/orders/words";

const Late = lazy(() => import("../../../features/orders/Late"));

export const Route = createFileRoute("/_app/words")({ component: Words });

function Words() {
  const word: Word = `${label()} ${words.sign()} ${shownSum(1)}`;
  return <Late key={word} />;
}
""",
}


@pytest.fixture
def planted(copy: Path) -> Repo:
    for rel, text in (LEFT | LOOKS).items():
        path = copy / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text.lstrip("\n"), encoding="utf-8")
    api = copy / ORDERS / "api.py"
    api.write_text(
        api.read_text("utf-8")
        + "\nfrom modules.orders.sums import OldNote, used\nfrom modules.orders.words import Shape, handed_on, start\n"
        '\n__all__ = ["OldNote", "Shape", "handed_on", "start", "used"]\n',
        "utf-8",
    )
    jobs = copy / ORDERS / "tasks.py"
    jobs.write_text(
        jobs.read_text("utf-8") + "\nfrom modules.orders import api\n\nprint(api.start(), api.used(), api.Shape)\n"
        'NIGHTLY = ["modules.orders.words.by_path"]\nprint(NIGHTLY)\n',
        "utf-8",
    )
    return Repo(copy, today=datetime.date(2027, 3, 1))


def said(found: list[leftovers.Left]) -> dict[str, str]:
    return {left.where: left.what for left in found}


def test_what_nothing_uses_is_found_and_what_only_looks_so_is_not(planted: Repo):
    found = leftovers.code(planted)
    python = [left.what for left in found if left.where.startswith("backend")]
    screens = [left.what for left in found if left.where.startswith("frontend")]
    assert sorted(python) == sorted(
        [
            "nothing in the app uses this file",
            "nothing in the app uses the constant `UNUSED_LIMIT`",
            "nothing in the app uses the function `forgotten`",
            "nothing in the app uses the function `only_tested` but its tests",
            "nothing in the app uses the function `first_of_two`; only it uses `second_of_two`",
            "nothing in the app uses the function `ping`; only it uses `pong`",
            "nothing in the app uses the class `OldNote`",
            "nothing in the app uses the function `cached_for_nobody`; only it uses `forgotten_too`",
        ]
    ), "\n".join(python)
    assert sorted(screens) == sorted(
        [
            "nothing in the app uses this file",
            "nothing in the app uses the constant `SPARE`",
            "nothing in the app uses the function `spareSum` but its tests",
            "nothing in the app uses the type `SpareShape`",
        ]
    ), "\n".join(screens)
    line = next(left.where for left in found if "`forgotten`" in left.what)
    assert line == f"{ORDERS}/sums.py:{LEFT[f'{ORDERS}/sums.py'].lstrip().splitlines().index('def forgotten():') + 1}"


# Code that is in use without an ordinary call to it, each in files of its own.
ODD = {
    "registry.py": """
class Exporter:
    kinds = {}

    def __init_subclass__(cls):
        Exporter.kinds[cls.__name__] = cls


class CsvExporter(Exporter):
    pass


def export(kind):
    return Exporter.kinds[kind]()
""",
    "finds.py": """
class Sender:
    pass


class SmsSender(Sender):
    pass


def senders():
    return [one() for one in Sender.__subclasses__()]
""",
    "signs.py": "def paid_handler():\n    pass\n\n\ndef on_paid():\n    pass\n\n\ndef do_paid():\n    pass\n",
    "as_value.py": "def one():\n    pass\n\n\ndef two():\n    pass\n",
    "by_import.py": "def pay_all():\n    pass\n",
    "own_names.py": "def choose(kind):\n    return globals()[kind]()\n\n\ndef first_kind():\n    pass\n",
    "fast.py": "def total():\n    pass\n",
    "slow.py": "def total():\n    pass\n",
    "mail.py": "def send_mail():\n    pass\n",
    "mail_api.py": "def send_mail():\n    from modules.orders.mail import send_mail\n\n    return send_mail()\n",
    "shapes.py": "class Row:\n    pass\n",
    "listed.py": "ALL = []\n\n\ndef listed(f):\n    ALL.append(f)\n\n\ndef a():\n    pass\n\n\n_done = [listed(a)]\n",
    "digest.py": 'def run_digest():\n    pass\n\n\nif __name__ == "__main__":\n    run_digest()\n',
    "listens.py": "from django.dispatch import receiver\n\n\n@receiver(1)\ndef stamp(sender):\n    pass\n",
    "sheets.py": "def daily():\n    pass\n",
    "broken_uses.py": "def only_there():\n    pass\n",
    "broken.py": "from modules.orders.broken_uses import only_there\n\n\ndef f(:\n    only_there()\n",
    "odd_jobs.py": """
import importlib
import inspect

from django.utils.module_loading import autodiscover_modules

from modules.orders import as_value, own_names, signs
from modules.orders.finds import senders
from modules.orders.listed import ALL
from modules.orders.mail_api import send_mail
from modules.orders.registry import export
from modules.orders.shapes import Row

try:
    from modules.orders.fast import total
except ImportError:
    from modules.orders.slow import total


def start(k: "Row | None"):
    import modules.orders.listens

    autodiscover_modules("sheets")
    importlib.import_module("modules.orders.by_import").pay_all()
    inspect.getmembers(as_value)
    getattr(signs, f"{k}_handler"), getattr(signs, f"on_{k}"), getattr(signs, "do_%s" % k)
    return senders, ALL, send_mail, export, total, own_names.choose


start(1)
""",
}
ODD_SCREENS = {
    "Upload.tsx": """import { Thumb } from "./Thumb";

export function Upload() {
  return (
    <form>
      <input type="file" accept="image/*" />
      <Thumb />
      {/* the owner sees it at once */}
    </form>
  );
}
""",
    "Thumb.tsx": "export function Thumb() {\n  return <img />;\n}\n",
    "widgets/Sales.tsx": "export function Sales() {\n  return <p />;\n}\n",
    "lang/hi.ts": "export const hi = { a: 1 };\n",
    "heavy.worker.ts": "self.onmessage = () => {};\n",
    "odd.ts": """const OPEN_WORD = "open";

export const Status = { Open: OPEN_WORD } as const;
export type Status = (typeof Status)["Open"];

export enum Kind {
  A,
}
export { shownToo } from "./shownToo";

export const widgets = import.meta.glob("./widgets/*.tsx");
export const say = (l: string) => import(`./lang/${l}.ts`);
export const run = () => new Worker(new URL("./heavy.worker.ts", import.meta.url));
""",
    "shownToo.ts": "export function shownToo() {\n  return 1;\n}\n",
}


def test_code_in_use_in_an_unusual_way_is_never_offered_for_removal(copy: Path):
    """An agent takes out what it is offered, and not every check notices: in doubt it is only shown."""
    (copy / ORDERS).mkdir(parents=True, exist_ok=True)
    for rel, text in ODD.items():
        (copy / ORDERS / rel).write_text(text.lstrip("\n"), "utf-8")
    jobs = copy / ORDERS / "tasks.py"
    jobs.write_text(
        jobs.read_text("utf-8") + "\nfrom modules.orders import broken, odd_jobs\n\nprint(odd_jobs)\n", "utf-8"
    )
    for rel, text in ODD_SCREENS.items():
        path = copy / SCREENS / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, "utf-8")
    (copy / SCREENS / "shown.ts").write_text(
        'import { Kind, run, say, shownToo, Status, widgets } from "./odd";\nimport { Upload } from "./Upload";\n\n'
        "console.log(Kind, run, say, shownToo, Status, widgets, Upload);\n",
        "utf-8",
    )
    main = copy / "frontend/src/main.tsx"
    main.write_text('import "./features/orders/shown";\n' + main.read_text("utf-8"), "utf-8")
    offered = [f"{left.where}: {left.what}" for left in leftovers.code(Repo(copy)) if left.kind == "out"]
    assert offered == []


RUN_BY_HAND = """from modules.orders.sums import tally


def digest_all():
    return tally()
"""
LATE = "from modules.orders.checks import rule\n\n\n@rule\ndef too_late(order):\n    return 1\n"


@pytest.mark.parametrize(
    ("files", "stays"),
    [  # what may be in use keeps what it uses
        ({f"{ORDERS}/digest.py": RUN_BY_HAND, "deploy/crontab": "1 2 * * * sh -c 'digest_all()'\n"}, "tally"),
        ({"bin/count": "manage.py shell -c 'tally()'\n"}, "tally"),
        ({"docs/by-hand.md": "In the shell:\n\n```\ntally()\n```\n"}, "tally"),
        ({"docs/cleanup.md": "## Kept on purpose\n\n- tally: for the yearly count\n"}, "tally"),
        ({f"{ORDERS}/checks/__init__.py": "def rule(f):\n    return f\n", f"{ORDERS}/checks/late.py": LATE}, "late.py"),
        ({}, ""),
    ],
)
def test_any_sign_of_use_keeps_a_thing_off_the_list_for_agents(copy: Path, files: dict[str, str], stays: str):
    sums = {f"{ORDERS}/sums.py": "def tally():\n    return 2\n\n\ndef spare():\n    return 3\n\n\nprint(1)\n"}
    for rel, text in (sums | files).items():
        (copy / rel).parent.mkdir(parents=True, exist_ok=True)
        (copy / rel).write_text(text, "utf-8")
    jobs = copy / ORDERS / "tasks.py"
    jobs.write_text(jobs.read_text("utf-8") + "\nimport modules.orders.sums\n", "utf-8")
    offered = " ".join(f"{left.where} {left.what}" for left in leftovers.code(Repo(copy)) if left.kind == "out")
    assert "`spare`" in offered
    assert stays not in offered if stays else "`tally`" in offered


def test_a_long_row_of_imports_is_followed_to_its_end(copy: Path):
    for n in range(1200):
        (copy / ORDERS / f"step{n}.py").write_text(
            f"from modules.orders.step{n + 1} import go as on\n\n\ndef go():\n    on()\n"
        )
    (copy / ORDERS / "step1200.py").write_text("def go():\n    pass\n")
    jobs = copy / ORDERS / "tasks.py"
    jobs.write_text(jobs.read_text("utf-8") + "\nfrom modules.orders.step0 import go\n\ngo()\n", "utf-8")
    assert [left.what for left in leftovers.code(Repo(copy)) if left.kind == "out"] == []


def test_a_file_that_cant_be_read_hides_nothing_else(copy: Path):
    (copy / ORDERS / "deep.py").write_text("X = " + "+".join(["1"] * 20_000) + "\n")
    (copy / ORDERS / "late.py").write_text("# TODO(2020-01-01): take this out\n")
    (copy / "frontend/package.json").write_text('{"dependencies": [1]}')
    found = leftovers.everything(Repo(copy, today=datetime.date(2027, 3, 1)))
    assert any("take this out" in left.what for left in found)


def test_what_a_page_names_is_read_there_first(planted: Repo):
    """Somebody may run it by hand, or a plan may be about to use it."""
    docs = planted.root / "docs"
    (docs / "plans/done").mkdir(parents=True, exist_ok=True)
    (docs / "by-hand.md").write_text("Run `forgotten()` in the shell. The accountant pastes cached_for_nobody.\n")
    (docs / "plans/done/old.md").write_text("`first_of_two` comes first.\n")
    (docs / "words.md").write_text("A ping is a short message.\n")
    found = {left.what.split("`")[1]: left for left in leftovers.code(planted) if "`" in left.what}
    assert found["forgotten"].kind == "look" and "docs/by-hand.md names it" in found["forgotten"].what
    assert found["cached_for_nobody"].kind == "look"
    assert found["first_of_two"].kind == found["ping"].kind == "out"  # a plan that is done, and a plain word


def test_a_new_repo_has_nothing_left_over(repo: Path):
    fresh = Repo(repo)
    assert [*leftovers.code(fresh), *leftovers.packages(fresh), *leftovers.todos(fresh)] == []


def test_a_package_no_file_names(copy: Path):
    path = copy / "frontend/package.json"
    data = json.loads(path.read_text("utf-8"))
    data["dependencies"] |= {"left-pad": "1.3.0", "date-thing": "1.0.0"}
    path.write_text(json.dumps(data), "utf-8")
    (copy / "frontend/src/shared/dates.ts").write_text('import { day } from "date-thing/day";\n\nday();\n', "utf-8")
    project = copy / "pyproject.toml"
    project.write_text(
        project.read_text("utf-8").replace(
            "dependencies = [", 'dependencies = [\n    "old-thing==1.0",\n    "two-names==2.0",', 1
        )
    )
    (copy / ORDERS / "tasks.py").write_text("import twonames\n\ntwonames.go()\n", "utf-8")
    for name, module in (("old_thing-1.0", "oldthing"), ("two_names-2.0", "twonames")):
        info = copy / f".venv/lib/python3.13/site-packages/{name}.dist-info"
        info.mkdir(parents=True)
        (info / "RECORD").write_text(f"{module}/__init__.py,sha256=x,1\n{name}.dist-info/RECORD,,\n")
    assert [left.what for left in leftovers.packages(Repo(copy))] == [
        "nothing names the Python package old-thing",
        "nothing names the frontend's package left-pad",
    ]


def test_an_address_no_screen_asks(copy: Path):
    client = copy / "frontend/src/shared/api"
    client.mkdir(exist_ok=True)
    asked = {"listNotes": "get /api/notes", "dropNote": "delete /api/notes/{id}", "getHealth": "get /api/health"}
    lines = []
    for name, (verb, url) in ((name, said.split()) for name, said in asked.items()):
        call = f"(options?.client ?? client).{verb}<A, B, T>({{ url: '{url}' }});"
        lines.append(f"export const {name} = <T>(options?: Options<A, T>) => {call}")
    (client / "sdk.gen.ts").write_text("\n".join(lines) + "\n", "utf-8")
    (copy / "frontend/src/shared/notes.ts").write_text("export const use = () => listNotesOptions();\n", "utf-8")
    (left,) = leftovers.routes(Repo(copy))
    assert (left.kind, left.what) == ("look", "no screen asks DELETE /api/notes/{id}")


def test_notes_to_do_whose_day_has_passed(copy: Path):
    lines = [
        "# TODO(2027-02-01): take the old price out",
        "# TODO(2027-09-01): later",
        "# TODO(#12): by task",
        'SAMPLE = "# TODO(2020-01-01): only text"',
    ]
    (copy / ORDERS / "tasks.py").write_text("\n".join(lines) + "\n", "utf-8")
    (left,) = leftovers.todos(Repo(copy, today=datetime.date(2027, 3, 1)))
    assert left.where == f"{ORDERS}/tasks.py:1" and "“take the old price out” was for 2027-02-01" in left.what


def test_branches_that_are_done_with(copy: Path):
    def git(*args: str) -> None:
        who = ("-c", "user.name=a", "-c", "user.email=a@example.test", "-c", "core.hooksPath=/dev/null")
        subprocess.run(["git", *who, *args], cwd=copy, check=True, capture_output=True)

    git("init", "-qb", "main")
    git("add", "-A")
    git("commit", "-qm", "x")
    git("branch", "merged")
    git("switch", "-qc", "open")
    git("commit", "-qm", "y", "--allow-empty")
    git("init", "-q", "--bare", str(copy / "hub.git"))
    git("remote", "add", "hub", str(copy / "hub.git"))
    git("switch", "-qc", "x;id")
    git("push", "-qu", "hub", "x;id")
    git("commit", "-qm", "never pushed", "--allow-empty")
    git("push", "-q", "hub", ":x;id")
    git("switch", "-qc", "here")
    found = {left.what.split("`")[1]: left for left in leftovers.branches(Repo(copy))}
    assert set(found) == {"merged", "x;id"}
    assert "its work is on main" in found["merged"].what
    gone = found["x;id"]  # with work that is nowhere else: said, and safe to paste
    assert gone.todo.startswith("2 of its commits are not on main") and "git branch -D 'x;id'" in gone.todo


def test_databases_of_folders_that_are_gone(copy: Path, monkeypatch: pytest.MonkeyPatch):
    fakes = copy.parent / "bin"
    fakes.mkdir()
    rows = [f"app-shop-0a1b2c\t{copy}", "app-old-copy-0a1b2c\t/nowhere/old-copy", "somebody-elses\t/nowhere/else"]
    (fakes / "docker").write_text("#!/bin/sh\nprintf '%s\\n' " + " ".join(f"'{r}'" for r in rows) + "\n")
    (fakes / "docker").chmod(0o755)
    monkeypatch.setenv("PATH", f"{fakes}:/usr/bin:/bin")
    (left,) = leftovers.databases(Repo(copy))
    assert left.kind == "owner" and "app-old-copy-0a1b2c" in left.what


def test_the_command_lists_three_kinds_and_removes_nothing(planted: Repo, capsys: pytest.CaptureFixture[str]):
    before = {p: p.read_bytes() for p in planted.root.rglob("*") if p.is_file()}
    assert cleanup.main([], cwd=planted.root) == 0
    text = capsys.readouterr().out
    assert "An agent can take these out (10):" in text and "`forgotten`. Take it out." in text
    assert {p: p.read_bytes() for p in planted.root.rglob("*") if p.is_file()} == before
    assert cleanup.main([], cwd=Path("/")) == 2

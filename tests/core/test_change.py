"""`rekha change`: one answer changed after the setup (section 02)."""

from __future__ import annotations

import json
import shutil
import subprocess
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from rekha import ROOT, change, interview
from rekha.cli import main
from rekha.manifest import Manifest
from rekha.profile import ProfileError
from rekha.render import render

DAY = date(2027, 1, 2)
# One other answer to every question the two sample profiles can be asked; E2 and its like take one answer in v0.
HIGH = {
    "A0": "Corner Market",
    "A1": "Something else.",
    "A2": '["owner", "staff", "auditor"]',
    "A3": "Staff open the day",
    "A4": '["till: the cash drawer"]',
    "B2": "[]",
    "B4": "No",
    "B5": '["orders.Receipt"]',
    "B6": "locked",
    "C2": "agent",
    "C3": "decide",
    "E3": "No",
    "E4": "No",
    "F1": "Plain",
    "F2": "desktop",
    "F3": "basic",
    "H1": '["orders"]',
    "S1": "production",
}
LOW = {"B2": '["personal", "health-children"]', "B4": "Yes", "E3": "Yes", "E4": "Yes", "H1": '["bookings"]'}


def git(repo: Path, *args: str) -> str:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.test", "-c", "core.hooksPath=/dev/null"]
    return subprocess.run(["git", "-C", str(repo), *who, *args], check=True, capture_output=True, text=True).stdout


def save(repo: Path) -> None:
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "x", "--allow-empty")


@pytest.fixture(scope="module")
def rendered(tmp_path_factory) -> dict[str, Path]:
    out = {}
    for name in ("regulated-high", "prototype-low"):
        repo = tmp_path_factory.mktemp(name) / "repo"
        (repo / ".rekha").mkdir(parents=True)
        data = json.loads((ROOT / "evals/profiles" / name / "profile.json").read_text("utf-8"))
        data["sources"] = dict.fromkeys(data["sources"], "owner")  # as an answer changed back is
        profile(repo).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", "utf-8")
        render(repo / ".rekha/profile.json", repo)
        git(repo, "init", "-qb", "main")
        save(repo)
        out[name] = repo
    return out


@pytest.fixture
def high(rendered, tmp_path) -> Path:
    return fresh(rendered["regulated-high"], tmp_path)


@pytest.fixture
def low(rendered, tmp_path) -> Path:
    return fresh(rendered["prototype-low"], tmp_path)


def fresh(repo: Path, tmp_path: Path) -> Path:
    out = tmp_path / "repo"
    shutil.copytree(repo, out, symlinks=True)
    git(out, "switch", "-qc", "change-setup")
    return out


def profile(repo: Path) -> Path:
    return repo / ".rekha/profile.json"


def apply(repo: Path, qid: str, value: str, words: str | None = "Yes, do it") -> change.Applied:
    return change.apply(profile(repo), qid, value, words=words, today=DAY)


def files(repo: Path) -> dict[str, str]:
    paths = {f for f in git(repo, "ls-files", "-co", "--exclude-standard").split("\n") if (repo / f).is_file()}
    return {f: (repo / f).read_bytes().decode("utf-8", "replace") for f in sorted(paths)}


def edit(repo: Path, path: str, old: str, new: str) -> None:
    text = (repo / path).read_text("utf-8")
    assert old in text
    (repo / path).write_text(text.replace(old, new, 1), "utf-8")


@pytest.mark.parametrize(
    ("name", "qid", "value"),
    [("regulated-high", q, v) for q, v in HIGH.items()] + [("prototype-low", q, v) for q, v in LOW.items()],
)
def test_an_answer_changes_everything_it_decides_and_changes_back(rendered, tmp_path, name, qid, value):
    """In a repo nobody has worked in, the changed repo is the one a fresh setup with that answer gives, and the
    answer changed back gives the first repo again; decisions, plans and migrations only ever grow."""
    repo = fresh(rendered[name], tmp_path)
    was = json.loads(profile(repo).read_text("utf-8"))
    first = files(repo)
    done = apply(repo, qid, value)
    assert done.change.by_hand == []
    save(repo)

    other = tmp_path / "other"
    (other / ".rekha").mkdir(parents=True)
    shutil.copy(profile(repo), other / ".rekha/profile.json")
    render(other / ".rekha/profile.json", other)
    git(other, "init", "-qb", "main")
    assert settled(files(repo)) == settled(files(other))

    back = was["answers"][qid]
    apply(repo, qid, back if isinstance(back, str) else json.dumps(back))
    again = files(repo)
    if qid == "B2":  # B6 went with the data and came back as Rekha's default, which its page says
        for tree in (again, first):
            tree.pop("docs/data-safety.md", None)
    assert settled(again) == settled(first)
    assert {f: t for f, t in first.items() if "/migrations/" in f}.items() <= again.items()


def settled(tree: dict[str, str]) -> dict[str, str]:
    out = {}
    for path, text in tree.items():
        if path.startswith(("docs/decisions/", "docs/plans/")) or "/migrations/" in path:
            continue
        if path.startswith(".rekha/") or ".gen." in path:
            continue  # the sources say who answered, the manifest lists the migrations; `make api` writes the other
        out[path] = text
    return out


def test_without_apply_nothing_is_written(high, capsys):
    before = files(high)
    assert main(["change", "B2", '["personal", "payments"]', "--profile", str(profile(high))]) == 0
    said = capsys.readouterr().out
    assert "B2 (Data): Personal details, Health or children's data -> Personal details, Payments" in said
    assert "At stake after: real people's data, money, modules where a mistake is costly." in said
    assert "Nothing was written." in said
    assert files(high) == before and git(high, "status", "--porcelain") == ""


def test_a_line_the_team_changed_stays_and_is_listed(high):
    edit(high, "docs/product.md", "Name: Corner Shop Orders", "Name: Corner Shop Orders, the app")
    edit(high, "AGENTS.md", "\n## ", "\n## Ours\n\nOur own words.\n\n## ")
    (high / "backend/modules/orders/letter.py").write_text('TITLE = "Corner Shop Orders"\n')
    save(high)
    done = apply(high, "A0", "Corner Market")
    now = files(high)
    assert "Name: Corner Shop Orders, the app" in now["docs/product.md"]
    assert "Our own words." in now["AGENTS.md"] and "Corner Shop Orders" not in now["AGENTS.md"]
    listed = {p.path: p for p in done.change.by_hand}
    assert listed.keys() == {"docs/product.md", "backend/modules/orders/letter.py"}
    assert (
        now["docs/product.md"].splitlines()[listed["docs/product.md"].line - 1] == "Name: Corner Shop Orders, the app"
    )


def test_a_file_written_for_the_old_answer_goes_only_when_nobody_changed_it(high):
    edit(high, "backend/modules/ai/live.toml", "#", "# Ours.\n#")
    (high / "backend/modules/orders/ask.py").write_text("from modules.ai.api import run_job\n")
    save(high)
    done = apply(high, "B4", "No")
    assert (high / "backend/modules/ai/live.toml").exists() and not (high / "backend/modules/ai/adapters.py").exists()
    said = [str(p) for p in done.change.by_hand]
    assert f"backend/modules/ai/live.toml: {change.OUTLIVED}" in said
    assert "backend/modules/orders/ask.py:1: imports modules.ai.api.run_job, which goes" in said


def test_migrations_are_never_rewritten_or_removed(high):
    path = "backend/modules/ai/migrations/0001_initial.py"
    first = (high / path).read_text("utf-8")
    done = apply(high, "E3", "No")
    assert (high / path).read_text("utf-8") == first
    assert any("make new-migration" in w and "accounts, ai, core" in w for w in change.left(done.change))
    save(high)
    done = apply(high, "B4", "No")
    assert (high / path).read_text("utf-8") == first
    assert any(w.startswith("ai.") and "keeps the table" in w for w in change.left(done.change))


def test_the_decision_and_the_plan_pass_the_repos_own_checks(low):
    done = apply(low, "E3", "Yes", words='We open a second shop,\n"each with its own orders"')
    assert done.decision and done.plan
    text = (low / done.decision).read_text("utf-8")
    assert 'We open a second shop, "each with its own orders"' in text
    assert "E3 (Orgs) was No and is now Yes. Rules added: R-TENANT." in text
    for tool in ("decision", "plan"):
        ran = subprocess.run(["python3", "-I", f"tools/{tool}.py", "check"], cwd=low, capture_output=True, text=True)
        assert ran.returncode == 0, ran.stdout + ran.stderr


def test_what_still_uses_the_organisation_is_listed(high):
    path = "backend/modules/orders/mine.py"
    (high / path).write_text("def mine(user):\n    return user.organisation\n\n\n# one organisation\n")
    done = apply_after_save(high, "E3", "No")
    assert [str(p) for p in done.change.by_hand if p.path == path] == [f"{path}:2: uses organisation"]
    assert any("belong to no organisation" in w for w in change.left(done.change))
    assert "- Modules: " in (text := (high / str(done.decision)).read_text("utf-8")) and "orders" in text


def test_typescript_that_uses_what_goes_is_listed_too():
    text = """import { later as run, type Db } from "#modules/core/api.ts";
import {
  scoped,
} from "../../core/api.ts";
import { ask } from "#modules/ai/api.ts";

// one organisation
const said = "an organisation's own"; /* organisation */
const mine = (o: Row) => o.organisationId === row["organisation_id"];
export { scoped as of } from "../core/api.ts";
import * as all from "#modules/core/api.ts";
const ask = () => import("../ai/api.ts");
"""
    gone = {"core": {"later", "scoped"}, "ai": None}
    assert change._script_imports(text, gone) == [
        (1, "imports later of modules/core, which goes"),
        (2, "imports scoped of modules/core, which goes"),
        (5, "imports modules/ai/api.ts, which goes"),
        (10, "imports scoped of modules/core, which goes"),
        (11, "imports all of modules/core, of which later, scoped goes"),
        (12, "imports modules/ai/api.ts, which goes"),
    ]
    assert change._script_uses(text, "organisation") == [(9, "organisationId")]


def test_an_organisation_reaches_every_module_with_tables(low):
    """And `yes` is meant as `Yes`."""
    path = "backend/modules/bookings/migrations/0001_initial.py"
    (low / path).parent.mkdir(exist_ok=True)
    (low / path).write_text("")
    done = apply_after_save(low, "E3", "yes")
    assert any("make new-migration" in w and "bookings" in w for w in change.left(done.change))
    assert "bookings" in (low / str(done.decision)).read_text("utf-8").split("- Modules: ")[1].split("\n")[0]


def test_the_next_steps_start_with_what_the_app_cant_start_without(high):
    (high / "backend/modules/orders/mine.py").write_text("from modules.core.api import ScopedModel\n")
    done = apply_after_save(high, "E3", "No")
    first = "the changes by hand, the new migrations"
    assert change.next_steps(done.change) == f"{first}, `make api`, `make setup`"


def test_the_next_steps_without_work_by_hand(low):
    assert change.next_steps(apply(low, "S1", "production").change) == "`make api`, `make setup`"


def test_the_next_steps_lock_anew_when_pnpms_settings_change(low):
    """An override that moves a package stopped `make setup`: the lockfile holds the overrides it was made with."""
    done = apply(low, "S1", "production").change
    done.owned = ["pnpm-workspace.yaml (changes)"]
    assert change.next_steps(done) == "`pnpm install --lockfile-only`, `make api`, `make setup`"


def test_it_refuses_what_it_should(high, capsys):
    def said(*argv: str) -> str:
        assert main(["change", *argv, "--profile", str(profile(high))]) == 1
        return capsys.readouterr().err

    before = files(high)
    assert "add-check" in said("B3", "[]")
    assert "already is" in said("B4", "Yes")
    assert "not supported in v0" in said("E5", "railway")
    assert "--words" in said("B4", "No", "--apply")
    git(high, "switch", "-q", "main")
    assert "git switch -c" in said("B4", "No", "--apply", "--words", "no AI")
    git(high, "switch", "-q", "change-setup")
    (high / "new.txt").write_text("x")
    assert "isn't committed" in said("B4", "No", "--apply", "--words", "no AI")
    (high / "new.txt").unlink()
    edit(high, "Makefile", "#", "##")
    edit(high, "docs/facts.md", "# Setup facts", "# Facts")
    manifest = Manifest.load(high)
    manifest.record("docs/facts.md", "owned", b"another version's", "644")
    manifest.save(high)
    assert "another copy of this version" in said("B4", "No")
    git(high, "checkout", "-q", ".")
    assert files(high) == before


def test_an_answer_the_profile_refuses_changes_nothing(high):
    before = files(high)
    with pytest.raises(ProfileError):
        apply(high, "H1", '["nowhere"]')
    assert files(high) == before


def test_a_file_of_rekhas_the_team_made_its_own_is_kept_and_named(high):
    edit(high, "renovate.json", "{", "{\n")
    render(profile(high), high, keep_edits=True)
    save(high)
    own = (high / "renovate.json").read_text("utf-8")
    done = apply(high, "C2", "agent")
    assert (high / "renovate.json").read_text("utf-8") == own
    assert f"renovate.json: {change.YOUR_VERSION}" in [str(p) for p in done.change.by_hand]


def test_before_the_first_commit_it_needs_no_decision(rendered, tmp_path):
    repo = tmp_path / "repo"
    shutil.copytree(rendered["regulated-high"], repo, symlinks=True, ignore=shutil.ignore_patterns(".git"))
    git(repo, "init", "-qb", "main")
    done = apply(repo, "S1", "prototype", words=None)
    assert done.decision is None and done.plan is None
    assert [p.name for p in sorted((repo / "docs/decisions").glob("0*.md"))] == ["0001-initial-setup.md"]
    assert "stage prototype" in (repo / "docs/decisions/0001-initial-setup.md").read_text("utf-8")


def test_a_role_that_goes_is_listed_where_code_and_answers_name_it(high):
    lines = ['ROLE = "staff"', "# the staff of the shop", "A = Role.STAFF", 'B = "staff"']
    (high / "backend/modules/orders/who.py").write_text("\n".join(lines) + "\n")
    done = apply_after_save(high, "A2", '["owner", "customer"]')
    assert any('who.py:1, 4: still says "staff"' in line for line in change.page(done.change))
    assert any("who.py:3: still says STAFF" in line for line in change.page(done.change))
    assert "A3 (First flow) still speaks of staff: change it too" in done.change.also
    assert not any(".gen." in p for p in [*done.change.merged, *(b.path for b in done.change.by_hand)])


def apply_after_save(repo: Path, qid: str, value: str) -> change.Applied:
    save(repo)
    return apply(repo, qid, value)


def test_an_answer_that_suits_another_less_says_so(low):
    found = change.preview(profile(low), "B2", '["health-children"]')
    b6 = next(a for a in found.also if a.startswith("B6"))
    assert "is now The basics" in b6 and "recommends The basics plus extra locks" in b6


@pytest.mark.parametrize(
    ("current", "merged", "lines"),
    [
        ("a\nb\nc\nd\n", "a\nB\nc\nd\n", []),
        ("x\na\nb\nc\nd\ny\n", "x\na\nB\nc\nd\ny\n", []),
        ("a\nours\nc\nd\n", "a\nours\nc\nd\n", [2]),
        ("a\nB\nc\nd\n", "a\nB\nc\nd\n", []),  # the team wrote it already
        ("", "", [1]),
    ],
)
def test_merge(current, merged, lines):
    got, places = change.merge("f", "a\nb\nc\nd\n", "a\nB\nc\nd\n", current)
    assert got == merged and [p.line for p in places] == lines


def test_merge_puts_an_added_line_only_between_its_own_neighbours():
    assert change.merge("f", "a\nb\n", "a\nn\nb\n", "a\nb\nc\n") == ("a\nn\nb\nc\n", [])
    got, places = change.merge("f", "a\nb\n", "a\nn\nb\n", "a\nours\nb\n")
    assert got == "a\nours\nb\n" and [str(p) for p in places] == ["f:2: add `n`"]


def test_merge_puts_lines_without_an_order_beside_their_own_kind():
    """Most of what was left by hand in a shop of 45 screens: a new name of Rekha's beside new names of the team's."""
    base = 'from a import x\nfrom c import z\n\nMIDDLEWARE = [\n    "one",\n]\n__all__ = [\n    "x",\n    "z",\n]\n'
    new = base.replace("from c", "from b import y\nfrom c").replace('    "z"', '    "y",\n    "z"')
    now = base.replace("from c", "from ours import o\nfrom c").replace('    "z"', '    "o",\n    "z"')
    got, places = change.merge("f.py", base, new, now)
    assert places == [] and "from a import x\nfrom b import y\nfrom ours import o\nfrom c import z\n" in got
    assert '"x",\n    "y",\n    "o",\n    "z",\n' in got
    assert change.merge("f.py", base, new, now.replace('"o"', '"y"'))[0].count('"y"') == 1
    new, now = (base.replace('    "one",\n', f'    "one",\n    "{n}",\n') for n in ("two", "ours"))
    got, places = change.merge("f.py", base, new, now)
    assert got == now and len(places) == 1  # the order of this list may matter


def test_merge_keeps_the_teams_words_under_their_own_heading():
    base, ours = "# P\n\n## Who\n\nAs built.\n\n## Kept\n", "# P\n\n## Who\n\nAs built.\n\n- Owners.\n\n## Kept\n"
    new = base.replace("\n## Kept", "\n## Seen\n\nBy whom.\n\n## Kept")
    assert change.merge("f.md", base, new, base) == (new, [])
    sub = base.replace("\n## Kept", "\n### Seen\n\nBy whom.\n\n## Kept")
    assert change.merge("f.md", base, sub, ours.replace("- Owners.", "## Ours"))[1]  # it would stand under theirs
    assert change.merge("f.md", base, new, ours) == (ours.replace("\n## Kept", "\n## Seen\n\nBy whom.\n\n## Kept"), [])


def test_merge_never_changes_a_copy_of_the_line_it_means():
    base = "def a():\n    x = 1\n    return x\n\n\ndef b():\n    x = 1\n    return x\n"
    new = base.replace("x = 1", "x = 2", 1)
    ours = "def renamed():\n    x = 1\n    return x\n"  # a is gone, b has another name
    got, places = change.merge("f.py", base, new, ours)
    assert got == ours and [p.will for p in places] == [("    x = 2\n",)]


@pytest.mark.parametrize("kept", ["two", "one"])  # the second: the targets' last lines are alike
def test_merge_leaves_no_line_of_the_teams_in_another_block(kept):
    """Rekha takes out or moves a target to whose end the team added a line: it would stand under the one above."""
    base = f"a:\n\tone\n\nb:\n\t{kept}\n\nc:\n\tthree\n"
    for path, block in (("b", f"b:\n\t{kept}\n\n"), ("c", "\nc:\n\tthree\n")):
        ours = base.replace(block.rstrip("\n") + "\n", block.rstrip("\n") + "\n\tours\n")
        got, places = change.merge("Makefile", base, base.replace(block, ""), ours)
        assert got == ours and len(places) == 1, path
    got, places = change.merge("Makefile", base, base.replace("\nc:\n\tthree\n", ""), "ours:\n\tx\n\n" + base)
    assert places == [] and got.startswith("ours:\n\tx\n\na:") and "c:" not in got


def test_merge_drops_no_line_because_it_stands_elsewhere():
    base = 'OTHER = [\n    "y",\n]\n__all__ = [\n    "x",\n    "z",\n]\n'
    new, ours = (base.replace('    "z"', f'    "{n}",\n    "z"') for n in ("y", "o"))
    assert change.merge("f.py", base, new, ours)[0].endswith('"x",\n    "y",\n    "o",\n    "z",\n]\n')
    base, new = "a\n    save(a)\nb\n", "a\nsave(a)\nb\n"
    assert len(change.merge("f.py", base, new, "A\n    save(a) # ours\nb\n")[1]) == 1


def test_merge_does_nothing_twice():
    base = "# P\n\n## Who\n\nAs built.\n\n## Kept\n\nAll.\n"
    new = base.replace("\n## Kept", "\n## Seen\n\nBy whom.\n\n## Kept").replace("As built.\n", "")
    assert change.merge("f.md", base, new, new) == (new, [])
    ours = base.replace("\n## Kept", "\n## Seen\n\nOur own.\n\n## Kept")
    got, places = change.merge("f.md", base, new, ours)
    assert got.count("## Seen") == 1 and len(places) == 1


def test_every_row_of_work_names_a_question_and_reads():
    values: dict[str, Any] = {"before": [], "after": ["x"], "added": ["x"], "gone": ["y"]}
    for row in change._work():
        interview.question(row["question"])
        change.truth(row["when"], values)


# --- what a fresh reviewer broke ----------------------------------------------------------------


def refused(repo: Path, qid: str, value: str) -> str:
    """What it says when it refuses, and that nothing at all was written."""
    before = files(repo)
    with pytest.raises(change.ChangeError) as e:
        apply(repo, qid, value)
    assert files(repo) == before and git(repo, "status", "--porcelain") == ""
    return str(e.value)


def test_an_edit_in_a_file_of_rekhas_is_never_passed_over(low):
    """It was recorded as the team's own: a weakened check went green, and the new answer never reached it."""
    path = low / "tools/checks/dep_cooldown.toml"
    path.write_text(path.read_text("utf-8") + "# note\n")
    save(low)
    assert "dep_cooldown.toml was changed by hand" in refused(low, "B2", '["personal", "payments"]')
    with pytest.raises(change.ChangeError, match="was changed by hand"):
        change.preview(profile(low), "B2", '["personal", "payments"]')


def test_the_teams_own_version_stays_when_its_answer_goes(high):
    path = "backend/modules/ai/provider.py"
    (high / path).write_text((high / path).read_text("utf-8") + "# ours\n")
    render(profile(high), high, keep_edits=True)
    done = apply_after_save(high, "B4", "No")
    assert (high / path).read_text("utf-8").endswith("# ours\n")
    assert f"{path}: {change.OUTLIVED}" in [str(p) for p in done.change.by_hand]


@pytest.mark.parametrize("where", ["decision", "plan", "file"])
def test_a_failure_on_the_way_leaves_every_file_as_it_was(high, monkeypatch, where):
    def stop(*_args: object, **_kwargs: object) -> None:
        raise OSError("no room")

    if where == "file":
        real = change.atomic_write_bytes
        calls = []

        def third_time(path: Path, data: bytes, mode: int) -> None:
            calls.append(path)
            stop() if len(calls) == 3 else real(path, data, mode=mode)

        monkeypatch.setattr(change, "atomic_write_bytes", third_time)
    else:
        monkeypatch.setattr(change, f"_write_{where}", stop)
    assert "every file is as it was before. What stopped it: no room" in refused(high, "E3", "No")


def test_a_layers_file_that_cant_be_read_stops_it_whole(low):
    path = low / "architecture/layers.toml"
    path.write_text(path.read_text("utf-8") + "oops = \n")
    save(low)
    assert "What stopped it" in refused(low, "E3", "Yes")


def test_a_file_the_team_moved_is_named_with_what_it_needs(low):
    git(low, "mv", "backend/config/settings/base.py", "backend/config/settings/common.py")
    done = apply_after_save(low, "B2", '["personal", "health-children"]')
    said = [str(p) for p in done.change.by_hand if p.path.endswith("settings/base.py")]
    assert said and all(change.GONE in s for s in said) and "modules.core.seen" in " ".join(said)


def test_a_first_migration_the_team_renamed_is_not_written_again(low):
    folder = low / "backend/modules/accounts/migrations"
    git(low, "mv", str(folder / "0001_initial.py"), str(folder / "0001_squashed.py"))
    done = apply_after_save(low, "E3", "Yes")
    assert sorted(p.name for p in folder.glob("0*.py")) == ["0001_squashed.py"]
    assert any("make new-migration" in w and "accounts" in w for w in change.left(done.change))


def test_a_kept_migration_is_not_called_new_when_its_answer_comes_back(high):
    apply(high, "B4", "No")
    done = apply_after_save(high, "B4", "Yes")
    path = "backend/modules/ai/migrations/0001_initial.py"
    assert path not in done.change.created and path in done.change.kept_migrations


def test_a_folder_inside_another_repo_is_refused(rendered, tmp_path):
    repo = tmp_path / "mono/app"
    shutil.copytree(rendered["regulated-high"], repo, symlinks=True, ignore=shutil.ignore_patterns(".git"))
    git(tmp_path / "mono", "init", "-qb", "main")
    git(tmp_path / "mono", "add", "-A")
    with pytest.raises(change.ChangeError, match="one of its own"):
        change.preview(profile(repo), "B4", "No")


def test_a_file_of_the_teams_in_the_way_is_said_before_anything_is_written(low):
    (low / "backend/modules/core/scoping.py").write_text("OURS = 1\n")
    save(low)
    assert "scoping.py is a file of yours" in refused(low, "E3", "Yes")


def test_every_way_python_names_an_organisation_is_listed(high):
    path = "backend/modules/orders/mine.py"
    lines = ["r.filter(organisation_id=2, name='x')", "# an organisation", "api.Organisation", "r.only('organisation')"]
    (high / path).write_text("\n".join(lines) + "\n")
    done = apply_after_save(high, "E3", "No")
    assert [p.line for p in done.change.by_hand if p.path == path] == [1, 3, 4]


def test_it_goes_on_no_branch_that_is_main_and_over_no_half_merge(high):
    git(high, "update-ref", "refs/remotes/origin/change-setup", "HEAD")
    git(high, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/change-setup")
    assert "this is change-setup" in refused(high, "B4", "No")
    git(high, "symbolic-ref", "-d", "refs/remotes/origin/HEAD")
    (high / ".git/MERGE_HEAD").write_text(git(high, "rev-parse", "HEAD"))
    assert "A merge is under way" in refused(high, "B4", "No")


def test_another_order_is_no_change(high):
    now = json.loads(profile(high).read_text("utf-8"))["answers"]["H1"]
    assert len(now) > 1
    assert "already is" in refused(high, "H1", json.dumps(now[::-1]))

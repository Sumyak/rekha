"""`tools/decision.py`, copied into every rendered repo: `make decision` with its tags, the status each
decision has (derived from newer decisions, never written), and the checks (section 13, SQ19; plan 08 T1,
R041 and R042)."""

import ast
import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tomllib
from datetime import date
from pathlib import Path
from types import ModuleType

import pytest
import yaml

import rekha
from tests.checks.helpers import copy_of
from tests.pack.conftest import TEMPLATES, load_tool

SCRIPT = rekha.CORE / "templates" / "tools" / "decision.py"
LAYERS = [["reports"], ["orders", "payments"], ["accounts"], ["core"]]
DECISION_TOOL = "tools/decision.py"


def load_script() -> ModuleType:
    spec = importlib.util.spec_from_file_location("rekha_decision_tool", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def decision() -> ModuleType:
    return load_script()


def filled(
    number: str,
    *,
    modules: str | None = "repo",
    features: str | None = None,
    rules: str | None = None,
    supersedes: str | None = None,
    words: str | None = '"yes, do it"',
    changed: str | None = "docs/spec/orders.md Addition",
    day: str | None = "2026-12-20",
) -> str:
    """A decision as `make decision` writes it and the agent fills it in; None leaves a line out."""
    lines = [f"# {number} · A decision"]
    for tag, value in (
        ("Date", day),
        ("Modules", modules),
        ("Features", features),
        ("Rules", rules),
        ("Supersedes", supersedes),
        ("The owner's words", words),
        ("What changed", changed),
    ):
        if value is not None:
            lines.append(f"- {tag}: {value}")
    return "\n".join(lines) + "\n"


def dir_with(tmp_path: Path, *names: str) -> Path:
    d = tmp_path / "docs" / "decisions"
    d.mkdir(parents=True, exist_ok=True)
    for name in names:
        (d / name).write_text(filled(name.split("-", 1)[0]))
    return d


def tree(tmp_path: Path, files: dict[str, str] | None = None, *, layers=LAYERS, renamed: dict | None = None) -> Path:
    """A repo folder with architecture/layers.toml and the given decision files."""
    root = tmp_path / "repo"
    (root / "architecture").mkdir(parents=True, exist_ok=True)
    text = f"schema_version = 1\nlayers = {json.dumps(layers)}\n"
    if renamed:
        text += "\n[renamed]\n" + "".join(f'{old} = "{new}"\n' for old, new in renamed.items())
    (root / "architecture/layers.toml").write_text(text)
    folder = root / "docs" / "decisions"
    folder.mkdir(parents=True, exist_ok=True)
    for name, body in (files or {}).items():
        (folder / name).write_text(body)
    return root


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True)


def messages(found) -> str:
    return "\n".join(str(p) for p in found)


# --- the next id and the file (SQ19) ----------------------------------------------------------------------------


def test_first_id_is_0001_and_file_matches_section_13(decision, tmp_path):
    p = decision.new_decision(tmp_path, "payments-stay-inside", None, date(2026, 12, 20), modules=("repo",))
    assert p == tmp_path / "docs/decisions/0001-payments-stay-inside.md"
    assert p.read_text().splitlines() == [
        "# 0001 · Payments stay inside",
        "- Date: 2026-12-20",
        "- Modules: repo",
        "- The owner's words: ",
        "- What changed: ",
    ]


def test_a_given_title_is_used_on_one_line(decision, tmp_path):
    p = decision.new_decision(tmp_path, "receipts", "Receipts are\nnever edited", date(2026, 12, 20), modules=("repo",))
    assert p.read_text().splitlines()[0] == "# 0001 · Receipts are never edited"


def test_next_id_skips_gaps_upward(decision, tmp_path):
    assert decision.next_id(dir_with(tmp_path, "0001-a.md", "0007-b.md", "README.md")) == 8


def test_next_id_in_a_missing_folder_is_1(decision, tmp_path):
    assert decision.next_id(tmp_path / "docs" / "decisions") == 1


def test_ids_on_origin_main_count_too(decision, tmp_path):  # SQ19
    d = dir_with(tmp_path, "0001-a.md")
    assert decision.next_id(d, also=["docs/decisions/0009-x.md"]) == 10
    assert decision.next_id(d, also=["0009-x.md", "README.md"]) == 10


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_new_reads_ids_from_origin_main(decision, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "test@example.org")
    git(repo, "config", "user.name", "Test")
    dir_with(repo, "0009-other-branch.md")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "a decision on main")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(repo, "checkout", "-q", "-b", "task", "HEAD~0")
    git(repo, "rm", "-q", "docs/decisions/0009-other-branch.md")  # this branch doesn't have it
    p = decision.new_decision(repo, "add-receipts", None, date(2026, 12, 20), modules=("repo",))
    assert p.name == "0010-add-receipts.md"


def test_works_without_git(decision, tmp_path, monkeypatch):
    def no_git(*args, **kwargs):
        raise FileNotFoundError("git")

    monkeypatch.setattr(decision.subprocess, "run", no_git)
    dir_with(tmp_path, "0002-a.md")
    p = decision.new_decision(tmp_path, "b", None, date(2026, 12, 20), modules=("repo",))
    assert p.name == "0003-b.md"
    p.write_text(filled("0003"))  # the agent fills it in
    assert decision.main(["check", "--root", str(tmp_path)]) == 0


@pytest.mark.parametrize("name", ["Payments", "pay ments", "-pay", "pay_ments", "../x", "", "pay/x", "pay\n"])
def test_name_must_be_a_slug(decision, tmp_path, capsys, name):
    assert decision.main(["new", "--root", str(tmp_path), "--modules", "repo", "--", name]) == 2
    err = capsys.readouterr().err
    assert "Fix:" in err and "payments-stay-inside" in err
    assert not (tmp_path / "docs").exists()
    with pytest.raises(ValueError):
        decision.new_decision(tmp_path, name, None, date(2026, 12, 20), modules=("repo",))


def test_cli_new_prints_the_path(decision, tmp_path, capsys):
    code = decision.main(["new", "receipts", "--title", "Receipts stay", "--modules", "repo", "--root", str(tmp_path)])
    assert code == 0
    assert capsys.readouterr().out.strip() == "docs/decisions/0001-receipts.md"
    assert (tmp_path / "docs/decisions/0001-receipts.md").read_text().startswith("# 0001 · Receipts stay\n")


def test_check_fails_on_duplicate_ids(decision, tmp_path, capsys):
    dir_with(tmp_path, "0001-a.md", "0003-b.md", "0003-c.md")
    assert decision.main(["check", "--root", str(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert "0003" in err and "0003-b.md" in err and "0003-c.md" in err and "Fix:" in err


def test_check_counts_origin_main(decision, tmp_path, capsys, monkeypatch):
    dir_with(tmp_path, "0001-a.md", "0002-mine.md")
    monkeypatch.setattr(decision, "origin_main_names", lambda root: ["0001-a.md", "0002-theirs.md"])
    assert decision.main(["check", "--root", str(tmp_path)]) == 1
    assert "0002-mine.md" in capsys.readouterr().err


def test_check_passes_when_ids_are_unique(decision, tmp_path, capsys):
    dir_with(tmp_path, "0001-a.md", "0002-b.md")
    assert decision.main(["check", "--root", str(tmp_path)]) == 0
    assert "2 decisions" in capsys.readouterr().out


def test_existing_file_is_never_overwritten(decision, tmp_path, monkeypatch):
    d = dir_with(tmp_path, "0001-a.md")
    before = (d / "0001-a.md").read_text()
    monkeypatch.setattr(decision, "next_id", lambda decisions_dir, also=(): 1)
    with pytest.raises(FileExistsError):
        decision.new_decision(tmp_path, "a", None, date(2026, 12, 20), modules=("repo",))
    assert (d / "0001-a.md").read_text() == before


def test_script_uses_the_standard_library_only():
    tree = ast.parse(SCRIPT.read_text())
    names = {a.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    assert names and names <= set(sys.stdlib_module_names) | {"__future__"}


def test_script_runs_as_a_program(tmp_path):
    result = subprocess.run(
        [sys.executable, str(SCRIPT), "new", "first-step", "--modules", "repo"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "docs/decisions/0001-first-step.md"


# --- the tags (R042) --------------------------------------------------------------------------------------------


def test_new_decision_writes_the_tag_lines_in_order(decision, tmp_path):
    root = tree(tmp_path, {"0098-refund-half.md": filled("0098", modules="orders")})
    p = decision.new_decision(
        root,
        "refund-on-cancel",
        "Refund in full when a paid order is cancelled",
        date(2027, 2, 3),
        modules=("orders", "payments"),
        features=("orders/cancel_order",),
        rules=("R-NEVER-7",),
        supersedes=("0098",),
    )
    assert p.read_text().splitlines() == [
        "# 0099 · Refund in full when a paid order is cancelled",
        "- Date: 2027-02-03",
        "- Modules: orders, payments",
        "- Features: orders/cancel_order",
        "- Rules: R-NEVER-7",
        "- Supersedes: 0098",
        "- The owner's words: ",
        "- What changed: ",
    ]
    # the optional lines are left out when not given
    p = decision.new_decision(root, "receipts", None, date(2027, 2, 3), modules=("payments",))
    assert [line.split(":")[0] for line in p.read_text().splitlines()[1:]] == [
        "- Date",
        "- Modules",
        "- The owner's words",
        "- What changed",
    ]
    # make decision passes them as flags, comma-separated
    code = decision.main(
        ["new", "two-features", "--root", str(root), "--modules", "orders", "--feature", "orders/a, orders/b"]
        + ["--rules", "R-NEVER-7,R-NEVER-8", "--supersedes", "0098,0100"]
    )
    assert code == 0
    lines = (root / "docs/decisions/0101-two-features.md").read_text().splitlines()
    assert lines[2:6] == [
        "- Modules: orders",
        "- Features: orders/a, orders/b",
        "- Rules: R-NEVER-7, R-NEVER-8",
        "- Supersedes: 0098, 0100",
    ]
    read = decision.read(root / "docs/decisions/0099-refund-on-cancel.md")
    assert (read.id, read.title, read.date) == ("0099", "Refund in full when a paid order is cancelled", "2027-02-03")
    assert read.modules == ("orders", "payments") and read.features == ("orders/cancel_order",)
    assert read.rules == ("R-NEVER-7",) and read.supersedes == ("0098",) and read.words == "" and read.changed == ""
    assert read.file == "docs/decisions/0099-refund-on-cancel.md"


def test_new_refuses_without_modules_and_prints_the_valid_names(decision, tmp_path, capsys):
    root = tree(tmp_path)
    for extra in ([], ["--modules", ""], ["--modules", " , "]):
        assert decision.main(["new", "refunds", "--root", str(root), *extra]) == 2
        err = capsys.readouterr().err
        assert "Fix:" in err and "MODULES=" in err
        for name in ("reports", "orders", "payments", "accounts", "core", "repo"):
            assert re.search(rf"\b{name}\b", err), (name, err)
    assert list((root / "docs/decisions").iterdir()) == []  # nothing written


def test_new_names_an_unknown_module_but_still_writes(decision, tmp_path, capsys):
    """A decision may come before its module (`make new-module` follows): `new` writes it and says so; the
    verify level fails until the module is there (test_unknown_module_fails_only_at_verify_level)."""
    root = tree(tmp_path)
    assert decision.main(["new", "refunds", "--root", str(root), "--modules", "refunds"]) == 0
    err = capsys.readouterr().err
    assert "`refunds`" in err and "architecture/layers.toml" in err
    assert (root / "docs/decisions/0001-refunds.md").is_file()


@pytest.mark.parametrize(
    "flags,said",
    [
        (["--modules", "Orders"], "Orders"),
        (["--modules", "orders payments"], "orders payments"),
        (["--modules", "orders", "--feature", "cancel_order"], "cancel_order"),
        (["--modules", "orders", "--feature", "orders/Cancel"], "orders/Cancel"),
        (["--modules", "orders", "--supersedes", "98"], "98"),
        (["--modules", "orders", "--supersedes", "0098"], "0098"),  # no such decision
        (["--modules", "orders", "--rules", "R-NEVER 7"], "R-NEVER 7"),
    ],
)
def test_new_refuses_a_tag_it_cant_read(decision, tmp_path, capsys, flags, said):
    root = tree(tmp_path)
    assert decision.main(["new", "x", "--root", str(root), *flags]) == 2
    err = capsys.readouterr().err
    assert f"`{said}`" in err and "Fix:" in err, err
    assert list((root / "docs/decisions").iterdir()) == []


def test_rules_are_read_with_the_registrys_grammar(decision, tmp_path, capsys):
    """A rule id is tools/checks/registry.py's RULE_ID, the one grammar (plan 08 T0), where the repo has it."""
    root = tree(tmp_path)
    (root / "tools/checks").mkdir(parents=True)
    shutil.copy(TEMPLATES / "tools/checks/registry.py", root / "tools/checks/registry.py")
    assert decision.main(["new", "x", "--root", str(root), "--modules", "orders", "--rules", "never-7"]) == 2
    assert "`never-7`" in capsys.readouterr().err
    assert decision.main(["new", "x", "--root", str(root), "--modules", "orders", "--rules", "R-NEVER-7"]) == 0


def test_repo_cannot_be_mixed_with_a_module_name(decision, tmp_path, capsys):
    root = tree(tmp_path)
    assert decision.main(["new", "x", "--root", str(root), "--modules", "repo,orders"]) == 2
    assert "`repo`" in capsys.readouterr().err
    with pytest.raises(ValueError, match="repo"):
        decision.new_decision(root, "x", None, date(2026, 12, 20), modules=("orders", "repo"))
    (root / "docs/decisions/0001-mixed.md").write_text(filled("0001", modules="repo, orders"))
    found = decision.problems(root, fast=True)
    assert len(found) == 1 and "`repo`" in str(found[0]), messages(found)
    assert str(found[0]).startswith("R-MAP broken in docs/decisions/0001-mixed.md:3: ")
    assert decision.main(["check", "--root", str(root)]) == 1


@pytest.mark.parametrize(
    "drop,tag",
    [
        ({"day": None}, "Date"),
        ({"modules": None}, "Modules"),
        ({"modules": ""}, "Modules"),
        ({"words": None}, "The owner's words"),
        ({"words": ""}, "The owner's words"),
        ({"changed": None}, "What changed"),
    ],
)
def test_a_required_line_missing_or_empty_fails(decision, tmp_path, drop, tag):
    root = tree(tmp_path, {"0001-a.md": filled("0001", **drop)})
    found = decision.problems(root, fast=True)
    assert len(found) == 1, messages(found)
    text = str(found[0])
    assert text.startswith("R-MAP broken in docs/decisions/0001-a.md") and f"`- {tag}:`" in text, text
    assert "\nFix: " in text and text.endswith("Why: docs/rules.md#r-map")


# --- status is derived; a decision never changes (R041) ----------------------------------------------------------


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_status_is_derived_and_the_old_file_is_untouched(decision, tmp_path):
    root = tree(tmp_path, {"0098-refund-half.md": filled("0098", modules="orders, payments")})
    old = root / "docs/decisions/0098-refund-half.md"
    before = sha(old)
    assert decision.status(decision.load_all(root)) == {"0098": "current"}
    (root / "docs/decisions/0146-other.md").write_text(filled("0146"))
    p = decision.new_decision(
        root, "refund-on-cancel", None, date(2027, 2, 3), modules=("orders", "payments"), supersedes=("0098",)
    )
    assert p.name == "0147-refund-on-cancel.md"
    assert decision.status(decision.load_all(root)) == {
        "0098": "replaced by 0147",
        "0146": "current",
        "0147": "current",
    }
    assert sha(old) == before
    assert "Status" not in p.read_text() and "Status" not in old.read_text()  # status is never written


def test_a_chain_and_a_double_supersession(decision, tmp_path):
    root = tree(
        tmp_path,
        {
            "0001-first.md": filled("0001"),
            "0002-second.md": filled("0002", supersedes="0001"),
            "0003-third.md": filled("0003", supersedes="0002"),
            "0004-shared.md": filled("0004"),
            "0005-one-way.md": filled("0005", supersedes="0004"),
            "0006-another-way.md": filled("0006", supersedes="0004"),
            "0007-both.md": filled("0007", supersedes="0005, 0006"),
        },
    )
    assert decision.status(decision.load_all(root)) == {
        "0001": "replaced by 0002",  # a replaced decision never comes back, whatever replaces its replacement
        "0002": "replaced by 0003",
        "0003": "current",
        "0004": "replaced by 0005, 0006",
        "0005": "replaced by 0007",
        "0006": "replaced by 0007",
        "0007": "current",
    }
    assert decision.problems(root, fast=False) == []


@pytest.mark.parametrize(
    "supersedes,said",
    [
        ("0042", "0042"),  # missing
        ("0002", "no decision here has that id"),  # missing, and older
        ("00001", "written 0001"),  # 0001 with another zero: nothing reads that as 0001
        ("0003", "itself"),
        ("0004", "0004"),  # newer
        ("0001 (the old refund)", "0001 (the old refund)"),  # not an id
        ("12", "`12`"),
    ],
)
def test_supersedes_must_name_an_older_existing_decision(decision, tmp_path, capsys, supersedes, said):
    root = tree(
        tmp_path,
        {
            "0001-a.md": filled("0001"),
            "0003-c.md": filled("0003", supersedes=supersedes),
            "0004-d.md": filled("0004"),
        },
    )
    for fast in (True, False):
        found = decision.problems(root, fast=fast)
        assert len(found) == 1, messages(found)
        assert str(found[0]).startswith("R-MAP broken in docs/decisions/0003-c.md:4: ") and said in str(found[0])
    assert decision.main(["check", "--root", str(root)]) == 1
    assert "Fix:" in capsys.readouterr().err
    # status takes the line as written: a decision a bad line names is never shown as current
    status = decision.status(decision.load_all(root))
    if supersedes in ("0004", "0003"):
        assert status[supersedes] == "replaced by 0003"
    if supersedes.startswith("0001"):
        assert status["0001"] == "replaced by 0003"


def test_a_replaced_decision_is_not_checked_for_its_lines_or_modules(decision, tmp_path):
    """The way out for a merged decision with a missing line, or one that names a module that is gone: a new
    decision that supersedes it. Its `- Supersedes:` is still checked: the chain must stay readable."""
    root = tree(
        tmp_path,
        {
            "0001-old.md": filled("0001", modules=None, words=None),
            "0002-gone.md": filled("0002", modules="refunds"),
            "0003-new.md": filled("0003", supersedes="0001, 0002"),
        },
    )
    assert decision.problems(root, fast=False) == []
    (root / "docs/decisions/0002-gone.md").write_text(filled("0002", modules="refunds", supersedes="0009"))
    assert ["0009" in str(p) for p in decision.problems(root, fast=False)] == [True]


def test_ids_above_9999_are_read_everywhere(decision, tmp_path):
    root = tree(tmp_path, {"9999-last-short.md": filled("9999")})
    p = decision.new_decision(root, "long-ids", None, date(2027, 2, 3), modules=("repo",), supersedes=("9999",))
    assert p.name == "10000-long-ids.md" and p.read_text().startswith("# 10000 · Long ids\n")
    p.write_text(filled("10000", supersedes="9999"))
    (root / "docs/decisions/10001-next.md").write_text(filled("10001", supersedes="10000"))
    assert decision.read(p).id == "10000" and decision.next_id(root / "docs/decisions") == 10002
    assert decision.status(decision.load_all(root)) == {
        "9999": "replaced by 10000",
        "10000": "replaced by 10001",
        "10001": "current",
    }
    assert decision.problems(root, fast=False) == []


@pytest.mark.parametrize(
    "line",
    [
        "-  Supersedes: 0001",  # two spaces
        " - Supersedes: 0001",  # indented
        "-\tSupersedes: 0001",
        "* Supersedes: 0001",
        "+ Supersedes: 0001",
        "Supersedes: 0001",
        "- Supersedes 0001",  # no colon
        "- Supersedes : 0001",
        "- Supersedes\uff1a0001",  # a full-width colon
        "- **Supersedes:** 0001",
        "- **Supersedes**: 0001",
        "- `Supersedes`: 0001",
        "- SUPERSEDES: 0001",
        "- supersedes: 0001",
        "- Supercedes: 0001",
        "- Superseeds: 0001",
        "- Supersede: 0001",
        "- Superseded by: 0001",
        "  - Supersedes: 0001",  # under the item before it
    ],
)
def test_a_line_that_looks_like_supersedes_but_isnt_read_fails(decision, tmp_path, line):
    """None of these is read as `- Supersedes:`, so 0001 would stay current while the file seems to
    replace it: `check` fails on each, at its line."""
    text = filled("0002").replace("- The owner's words:", f"{line}\n- The owner's words:")
    root = tree(tmp_path, {"0001-a.md": filled("0001"), "0002-b.md": text})
    assert decision.status(decision.load_all(root))["0001"] == "current"
    found = decision.problems(root, fast=True)
    assert [(p.file, p.line) for p in found] == [("docs/decisions/0002-b.md", 4)], messages(found)
    assert "isn't read as a `- Supersedes:` line" in str(found[0]) and "0001" in str(found[0])


@pytest.mark.parametrize(
    "line",
    [
        "- Superset: orders and payments",  # another word
        "- Supervisor: nobody",
        "  it supersedes the way refunds were split",  # prose
        "  Supersedes the refund split agreed in March",
        "- supersedes nothing, it only narrows 0001",
        "  the old rule is superseded: see docs/spec/orders.md",
    ],
)
def test_prose_about_superseding_is_left_alone(decision, tmp_path, line):
    root = tree(tmp_path, {"0001-a.md": filled("0001"), "0002-b.md": filled("0002") + line + "\n"})
    assert decision.problems(root, fast=True) == []


@pytest.mark.parametrize("name", ["0002-Take-Back.md", "0002_take_back.md", "002-take-back.md", "0002-take-back.MD"])
def test_a_file_named_almost_like_a_decision_fails(decision, tmp_path, name):
    """`<id>-<short-name>.md` is the only name decision.py reads. A file whose name starts with a
    digit and isn't that would be a decision to the eye alone: its `- Supersedes:` replaces nothing."""
    root = tree(tmp_path, {"0001-a.md": filled("0001"), name: filled("0002", supersedes="0001"), "README.md": "# D\n"})
    assert decision.status(decision.load_all(root)) == {"0001": "current"}
    found = decision.problems(root, fast=True)
    assert [p.file for p in found] == [f"docs/decisions/{name}"], messages(found)
    assert "nothing reads it" in str(found[0]) and "<id>-<short-name>.md" in str(found[0])


def test_a_decision_file_that_is_a_link_fails(decision, tmp_path):
    """Nothing reads a link (it could stand in for any file), so `check` fails on one in docs/decisions/."""
    root = tree(tmp_path, {"0001-a.md": filled("0001")})
    (tmp_path / "elsewhere.md").write_text(filled("0002", supersedes="0001"))
    (root / "docs/decisions/0002-linked.md").symlink_to(tmp_path / "elsewhere.md")
    found = decision.problems(root, fast=True)
    assert [str(p).split(":")[0] for p in found] == ["R-MAP broken in docs/decisions/0002-linked.md"], found


@pytest.mark.parametrize(
    "files,fast,problem",
    [
        ({"0001-a.md": filled("0001", modules="refunds")}, True, None),
        ({"0001-a.md": filled("0001", modules="refunds")}, False, "refunds"),
        ({"0001-a.md": filled("0001", modules="orders, payments, repo_x")}, False, "repo_x"),
        ({"0001-a.md": filled("0001", modules="orders", features="orders/not_built_yet")}, False, None),
        ({"0001-a.md": filled("0001", modules="repo")}, False, None),
    ],
)
def test_unknown_module_fails_only_at_verify_level(decision, tmp_path, files, fast, problem):
    root = tree(tmp_path, files)
    found = decision.problems(root, fast=fast)
    if problem is None:
        assert found == [], messages(found)
    else:
        assert len(found) == 1 and f"`{problem}`" in str(found[0]), messages(found)
        assert "architecture/layers.toml" in str(found[0]) and "[renamed]" in str(found[0])
        assert str(found[0]).startswith("R-MAP broken in docs/decisions/0001-a.md:3: ")


def test_a_renamed_module_keeps_its_decisions(decision, tmp_path):
    root = tree(tmp_path, {"0001-a.md": filled("0001", modules="billing")}, renamed={"billing": "payments"})
    assert decision.problems(root, fast=False) == []


def test_check_fast_skips_the_module_names(decision, tmp_path, capsys):
    root = tree(tmp_path, {"0001-a.md": filled("0001", modules="refunds")})
    assert decision.main(["check", "--fast", "--root", str(root)]) == 0
    assert decision.main(["check", "--root", str(root)]) == 1
    assert "R-MAP broken in docs/decisions/0001-a.md:3: " in capsys.readouterr().err


# --- in a rendered repo -----------------------------------------------------------------------------------------


@pytest.mark.parametrize("profile", ["min-low", "full-high"])
def test_every_seeded_decision_is_tagged_repo(decision, rendered, profile):
    """The one decision a render seeds, 0001, is about the setup: `- Modules: repo`."""
    repo = rendered(profile)
    found = decision.load_all(repo)
    assert [d.id for d in found] == ["0001"]
    for d in found:
        assert d.modules == ("repo",), (d.file, d.modules)
        assert d.words and d.changed and d.date, d.file
    assert decision.problems(repo, fast=False) == []
    assert all(v == "current" for v in decision.status(found).values())
    for d in found:  # the tag lines in section 13's order; and a merged decision is superseded, never deleted
        text = (repo / d.file).read_text()
        tags = [line.split(":")[0] for line in text.splitlines()[1:5]]
        assert tags == ["- Date", "- Modules", "- The owner's words", "- What changed"], (d.file, tags)
        assert "delete this file" not in text, d.file


@pytest.mark.parametrize("profile", ["min-low", "full-high"])
def test_a_fast_run_leaves_the_module_names_to_make_verify(rendered, tmp_path, profile):
    """Plan 08 T1: the module names are checked at verify level only (a decision may name a module the same
    change adds later). So the verify ladder's fast step for the decisions runs `check --fast`, and a step of
    `make verify` and the full run runs `check`; nothing a fast run checks is left out of `make verify`."""
    repo = copy_of(rendered(profile), tmp_path)
    steps = [
        s for s in tomllib.loads((repo / "tools/verify_steps.toml").read_text())["step"] if DECISION_TOOL in s["run"]
    ]
    fast = [s for s in steps if "fast" in s["levels"]]
    whole = [s for s in steps if "--fast" not in s["run"]]
    assert fast and all("--fast" in s["run"] and {"verify", "full"} <= set(s["levels"]) for s in fast), steps
    assert whole and all(set(s["levels"]) == {"verify", "full"} for s in whole), steps
    for s in steps:
        assert s["run"][:6] == ["uv", "run", "python", "-P", DECISION_TOOL, "check"] and s["group"] == "decisions", s
        assert "docs/decisions/**" in s["paths"], s
    assert all("architecture/layers.toml" in s["paths"] for s in whole), whole  # a module removed there
    (repo / "docs/decisions/0099-refunds.md").write_text(filled("0099", modules="refunds_not_built_yet"))
    for s in steps:
        done = subprocess.run([sys.executable, *s["run"][3:]], cwd=repo, capture_output=True, text=True)
        if s in whole:
            assert done.returncode == 1 and "`refunds_not_built_yet`" in done.stderr, (s["id"], done.stderr)
            assert "R-MAP broken in docs/decisions/0099-refunds.md:3: " in done.stderr
        else:
            assert done.returncode == 0, (s["id"], done.stderr)


def merged_decision(tmp_path: Path) -> Path:
    """0001 on main, and a branch beside it."""
    root = tree(tmp_path, {"0001-a.md": filled("0001")})
    for args in (
        ("init", "-q", "-b", "main"),
        ("config", "user.email", "agent@example.org"),
        ("config", "user.name", "Agent"),
        ("config", "commit.gpgsign", "false"),
        ("add", "-A"),
        ("commit", "-q", "-m", "the first decision"),
        ("switch", "-q", "-c", "task-1"),
    ):
        git(root, *args)
    return root


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
@pytest.mark.parametrize("how", ["one byte", "committed", "deleted", "renamed"])
def test_a_merged_decision_cannot_change(decision, tmp_path, how):
    """R041: what the owner said stays as it was written; a newer decision replaces it."""
    root = merged_decision(tmp_path)
    assert decision.problems(root, fast=True) == []
    path = root / "docs/decisions/0001-a.md"
    if how == "deleted":
        path.unlink()
    elif how == "renamed":
        path.rename(path.with_name("0001-b.md"))
    else:
        path.write_text(path.read_text().replace("yes, do it", "yes, do it."))
    if how == "committed":
        git(root, "commit", "-qam", "a small fix")
    found = decision.problems(root, fast=True)
    assert [p.file for p in found] == ["docs/decisions/0001-a.md"], messages(found)
    assert "on main changed or is gone" in str(found[0]) and "SUPERSEDES=0001" in str(found[0])


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_a_decision_that_isnt_merged_yet_can_change(decision, tmp_path):
    root = merged_decision(tmp_path)
    path = root / "docs/decisions/0002-b.md"
    path.write_text(filled("0002"))
    git(root, "add", "-A")
    git(root, "commit", "-qm", "a decision on the branch")
    path.write_text(filled("0002", words='"yes, all of it"'))
    assert decision.problems(root, fast=True) == []
    git(root, "commit", "-qam", "and again")
    git(root, "switch", "-q", "main")  # main moved on meanwhile: the branch is behind, not changed
    (root / "docs/decisions/0003-c.md").write_text(filled("0003"))
    git(root, "add", "-A")
    git(root, "commit", "-qm", "another decision")
    git(root, "switch", "-q", "task-1")
    assert decision.problems(root, fast=True) == []


@pytest.mark.parametrize("profile", ["min-low", "full-high"])
def test_formatters_skip_decision_files(rendered, profile):
    """A merged decision never changes by one byte, so no formatter may touch docs/decisions/: not
    pre-commit, not a verify step that writes, not `make fix`."""
    repo = rendered(profile)
    rel = "docs/decisions/0001-initial-setup.md"
    verify = load_tool("tools/verify.py")
    for step in tomllib.loads((repo / "tools/verify_steps.toml").read_text())["step"]:
        writes = any(flag in step["run"] for flag in ("--write", "--fix", "-w")) or (
            "format" in step["run"] and "--check" not in step["run"]
        )
        assert not (writes and verify.matched_files([rel], step["paths"])), step["id"]

    hooks = [h for r in yaml.safe_load((repo / ".pre-commit-config.yaml").read_text())["repos"] for h in r["hooks"]]
    assert hooks
    for h in hooks:
        assert not re.search(r"prettier|ruff format|mdformat|--write|--fix|fixer|whitespace", h["entry"]), h
        assert not re.search(r"fixer|whitespace|prettier|mdformat", h["id"]), h

    recipe = (repo / "Makefile").read_text().split("\nfix:\n", 1)[1].split("\n\n", 1)[0]
    assert "docs" not in recipe
    assert re.findall(r"ruff (?:format|check --fix) ([^\n]*)", recipe) == ["backend tools", "backend tools"]


# --- 2026-12-19, try 3: two branches from main never both take the same id --------------------------------------


def repo_with_main(tmp_path: Path, *names: str) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "user.email", "test@example.org")
    git(repo, "config", "user.name", "Test")
    dir_with(repo, *names)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "main")
    return repo


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_a_new_decision_takes_the_next_id_over_every_local_branch(decision, tmp_path):
    repo = repo_with_main(tmp_path, "0005-a.md")
    git(repo, "checkout", "-q", "-b", "first-task")
    first = decision.new_decision(repo, "label-wording", None, date(2026, 12, 20), modules=("repo",))
    assert first.name == "0006-label-wording.md"
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "first task")
    git(repo, "checkout", "-q", "main")  # a second branch from main: main has no 0006
    git(repo, "checkout", "-q", "-b", "second-task")
    second = decision.new_decision(repo, "pathways-screen", None, date(2026, 12, 20), modules=("repo",))
    assert second.name == "0007-pathways-screen.md"


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_a_new_decision_counts_a_remote_branch_and_a_worktrees_uncommitted_file(decision, tmp_path):
    repo = repo_with_main(tmp_path, "0005-a.md")
    git(repo, "checkout", "-q", "-b", "elsewhere")
    dir_with(repo, "0008-theirs.md")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "on a branch another clone pushed")
    git(repo, "update-ref", "refs/remotes/origin/elsewhere", "HEAD")
    git(repo, "checkout", "-q", "main")
    git(repo, "branch", "-q", "-D", "elsewhere")  # only the remote-tracking ref remains
    other = tmp_path / "other"
    git(repo, "worktree", "add", "-q", "-b", "wip", str(other))
    dir_with(other, "0010-not-committed.md")  # written in another worktree, never committed
    git(repo, "checkout", "-q", "-b", "mine")
    assert decision.new_decision(repo, "next", None, date(2026, 12, 20), modules=("repo",)).name == "0011-next.md"


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_known_names_lists_each_file_once_and_ignores_other_files(decision, tmp_path):
    repo = repo_with_main(tmp_path, "0001-a.md")
    (repo / "docs/decisions/README.md").write_text("x")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "readme")
    git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
    assert decision.known_names(repo) == ["0001-a.md"]

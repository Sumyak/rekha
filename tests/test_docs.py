"""Rekha's own documents (plan 08 T0; T14 adds link checking and cited decisions)."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLANS = ROOT / "docs" / "plans" / "v0"
DECISIONS = ROOT / "docs" / "decisions.md"

# A Markdown link or image, `[text](target)` with an optional title. `make verify` checks format, lint, types and
# tests, not whether a link goes anywhere: this does, for every relative link.
LINK = re.compile(r"\[[^\]]*\]\(<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\)")
FENCE = re.compile(r"^\s*(```|~~~)")
CODE_SPAN = re.compile(r"`[^`]*`")
CITED = re.compile(r"(?<![\w-])(R\d{3})(?!\d)")  # R033, never R-NEVER-1 or PR #45
ROW = re.compile(r"^\| (R\d{3}) \|", re.M)


def prose_lines(path: Path):
    """(line number, text) outside fenced code, with code spans removed: an example there is no link."""
    fenced = False
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if FENCE.match(line):
            fenced = not fenced
            continue
        if not fenced:
            yield n, CODE_SPAN.sub("", line)


def dead_links(path: Path) -> list[str]:
    """Each relative link in `path` whose file or folder isn't there, as `<line>: <target>`."""
    out = []
    for n, line in prose_lines(path):
        for target in LINK.findall(line):
            if re.match(r"[A-Za-z][\w+.-]*:", target) or target.startswith("#"):
                continue  # a web address, mailto:, or an anchor on the same page
            if not (path.parent / target.split("#", 1)[0]).exists():
                out.append(f"{n}: {target}")
    return out


def recorded_decisions() -> set[str]:
    return set(ROW.findall(DECISIONS.read_text(encoding="utf-8")))


def test_plans_and_review_notes_are_on_the_integration_branch():
    names = {p.name for p in PLANS.glob("*.md")}
    for n in range(10):
        assert any(name.startswith(f"0{n}-") for name in names), f"plan 0{n} is missing from {PLANS}"
    assert "review-notes.md" in names
    assert "contracts.md" in names  # the integration owner's register (plan 08 T0)
    for name in names:
        text = (PLANS / name).read_text(encoding="utf-8")
        assert "/Users/" not in text, f"{name} holds a local path"


def test_no_document_holds_a_path_on_someones_computer():
    """A public repo: a home folder or a session's scratch folder says nothing to a reader and names a machine."""
    import re

    local = re.compile(r"/Users/|/home/[a-z]|/private/tmp/|/private/var/|/var/folders/|[A-Z]:\\Users")
    for path in sorted((ROOT / "docs").rglob("*.md")):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            assert not local.search(line), f"{path.relative_to(ROOT)}:{n} holds a local path: {line.strip()[:120]}"


def test_the_research_the_plans_cite_is_here():
    research = ROOT / "docs" / "research"
    for name in ("context-and-workflows.md", "no-two-truths.md", "prod-access.md", "claude-code-facts.md"):
        assert (research / name).is_file(), name


def test_the_readme_starts_an_owner_in_a_folder_the_setup_accepts():
    """Review of try 3: it cloned Rekha into the folder it then called empty (which /rekha:init refuses), and said
    /rekha:health checks the setup, three lines above saying that isn't built."""
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "~/rekha\n" in text and "mkdir ~/my-product\ncd ~/my-product\nclaude --plugin-dir ~/rekha\n" in text
    assert "--plugin-dir ./rekha" not in text and "checks that the setup is still true" not in text
    assert "Node" in text and "24 or newer" in text and "pnpm" not in text


def test_the_owners_documents_promise_no_weekly_cleanup():
    """The nightly run (plan 06 T6) doesn't read these lists, and the weekly cleanup (R123) is the owner's to start."""
    for path in (
        "core/templates/docs/handoffs/learned.md.j2",
        "packs/django-react/templates/pyproject.toml.j2",
    ):
        text = (ROOT / path).read_text(encoding="utf-8")
        assert "nightly" not in text and "weekly" not in text, path
    ledger = (ROOT / "core/templates/docs/cleanup.md.j2").read_text(encoding="utf-8")
    assert "nightly" not in ledger and "To get that every week, the owner makes a scheduled task" in ledger


def test_the_nightly_run_is_promised_for_github_only():
    """Plan 06 T6. Without GitHub nothing runs at night, and every text that names the run says so."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "there is no nightly job" not in readme
    [line] = [s for s in readme.splitlines() if "every night" in s]
    assert "On GitHub" in line and "Without GitHub" in line
    assert "`make nightly-on`" in line  # R099: there, the owner's own computer can run it
    pages = ("packs/django-react/templates/docs/deploy.md.j2", "core/partials/nightly.md.j2")  # the page includes it
    deploy = "".join((ROOT / page).read_text(encoding="utf-8") for page in pages)
    part = deploy[deploy.index("## The nightly run") :].split("\n## ", 1)[0]
    for said in (
        "rekha-nightly",
        "tools/health/nightly.py",
        "--weekly",
        "Without GitHub no issue",
        "nothing runs at night",
        "Docker",
        "`make nightly-on`",  # R099
        "`make nightly-off`",
        "`make nightly-status`",
        "refuses an agent",
        "unattended",  # R099 review: what reaches main runs each night as the owner, outside the agent's deny rules
        "`gh` login and SSH keys",
        "deny rules",
        "node_modules",  # ignored files in the copy stay from one night to the next
        "whatever is written into the night copy",
    ):
        assert said in part, said


def test_the_night_run_on_this_computer_is_told_plainly_and_honestly():
    """R099 review: the decision and the spec say what the night run does with the owner's power, and quote the owner
    only for what they said about it (nothing: "none asked")."""
    spec = (ROOT / "docs/spec/10-health-and-cleanup.md").read_text(encoding="utf-8")
    part = spec[spec.index("**On the owner's computer** (R099)") :].split("\n## ", 1)[0]
    assert "for a vibe coder" not in part  # said about R086's merge, not about this
    [row] = [
        s for s in (ROOT / "docs/decisions.md").read_text(encoding="utf-8").splitlines() if s.startswith("| R099 ")
    ]
    for text in (part, row):
        for said in ("unattended", "`gh` login and SSH keys", "deny rules", "node_modules"):
            assert said in text, said
        # second review: the copy's own files run too, before the refresh resets them
        assert "whatever is written into the night copy" in text
    assert "any command naming `schedule.py`" not in part  # the rule names the night run's own script
    for rule in ("health/schedule.py", "health.schedule", "schedule.py on", "schedule.py off"):
        assert f"`{rule}`" in part, rule


def test_every_relative_link_in_the_docs_goes_somewhere():
    for path in sorted([*(ROOT / "docs").rglob("*.md"), ROOT / "README.md", ROOT / "AGENTS.md"]):
        dead = dead_links(path)
        assert not dead, f"{path.relative_to(ROOT)} links to what isn't there: {dead}"


def test_a_planted_dead_link_is_caught(tmp_path):
    (tmp_path / "there.md").write_text("here\n")
    page = tmp_path / "page.md"
    page.write_text(
        "[fine](there.md) [fine too](there.md#a) [web](https://example.com) [anchor](#top)\n"
        "`[an example](gone.md)`\n```\n[in a fence](gone.md)\n```\n"
        'See [the plan](plans/gone.md) and ![a picture](img/gone.png "title").\n'
    )
    assert dead_links(page) == ["6: plans/gone.md", "6: img/gone.png"]


def test_every_decision_the_spec_and_plans_cite_is_recorded():
    """An R-number in docs/spec/ or docs/plans/ must have its row in docs/decisions.md (only the row is checked,
    not its words; a range is checked at its two ends)."""
    have = recorded_decisions()
    missing: dict[str, list[str]] = {}
    for path in sorted([*(ROOT / "docs" / "spec").glob("*.md"), *(ROOT / "docs" / "plans").rglob("*.md")]):
        for rid in sorted(set(CITED.findall(path.read_text(encoding="utf-8"))) - have):
            missing.setdefault(rid, []).append(path.relative_to(ROOT).as_posix())
    assert not missing, f"cited, with no row in docs/decisions.md: {missing}"


def test_a_cited_decision_without_a_row_is_caught():
    assert {"R001", "R087"} <= recorded_decisions()
    assert CITED.findall("R033, R041–R050 and R-NEVER-1, PR #45, XR123") == ["R033", "R041", "R050"]
    assert "R999" not in recorded_decisions()


def test_each_decision_row_is_recorded_once():
    rows = ROW.findall(DECISIONS.read_text(encoding="utf-8"))
    assert len(rows) == len(set(rows)), sorted({r for r in rows if rows.count(r) > 1})

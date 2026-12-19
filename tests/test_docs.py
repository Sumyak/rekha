"""Rekha's own documents (plan 08 T0; T14 adds link checking)."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLANS = ROOT / "docs" / "plans" / "v0"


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
    """The nightly run (plan 06 T6) doesn't read these lists: the sweep and the weekly cleanup are v0.1."""
    for path in (
        "packs/django-react/templates/docs/handoffs/learned.md.j2",
        "packs/django-react/templates/docs/cleanup.md.j2",
        "packs/django-react/templates/pyproject.toml.j2",
    ):
        text = (ROOT / path).read_text(encoding="utf-8")
        assert "nightly" not in text and "weekly" not in text, path


def test_the_nightly_run_is_promised_for_github_only():
    """Plan 06 T6. Without GitHub nothing runs at night, and every text that names the run says so."""
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "there is no nightly job" not in readme
    [line] = [s for s in readme.splitlines() if "every night" in s]
    assert "On GitHub" in line and "Without GitHub" in line
    deploy = (ROOT / "packs/django-react/templates/docs/deploy.md.j2").read_text(encoding="utf-8")
    part = deploy[deploy.index("## The nightly run") :].split("\n## ", 1)[0]
    for said in (
        "rekha-nightly",
        "tools/health/nightly.py",
        "--weekly",
        "Without GitHub no issue",
        "nothing runs at night",
        "Docker",
    ):
        assert said in part, said

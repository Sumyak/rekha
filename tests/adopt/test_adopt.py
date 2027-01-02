"""`rekha adopt`: what it writes into an app that exists, what it leaves alone, and when it stops."""

from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path

import pytest

from rekha import adopt, cli
from tests.adopt.test_checks import PLACES, SETUP, Repo

MINE = ["docs/facts.md", ".claude/guard/guard", ".rekha/check", ".github/workflows/rekha.yml"]


@pytest.fixture
def app(tmp_path: Path) -> Repo:
    repo = Repo(tmp_path)
    repo.write({**PLACES, "AGENTS.md": "# Shop\n\nRun it with npm.\n", "src/a.ts": "gateway.refund()\n"})
    repo.git("add", "-A")
    repo.git("commit", "-q", "-m", "x")
    repo.git("switch", "-q", "-c", "work")
    return repo


def write(repo: Repo, **changes: object) -> list[str]:
    return adopt.write(repo.root, {**copy.deepcopy(SETUP), **changes})


def test_it_adds_files_and_lines_and_changes_nothing_else(app: Repo) -> None:
    wrote = write(app)
    agents = (app.root / "AGENTS.md").read_text()
    assert agents.startswith("# Shop\n\nRun it with npm.\n\n<!-- rekha:start") and "never on `trunk`" in agents
    assert set(MINE) <= set(wrote) and "src/a.ts" not in wrote
    assert (app.root / "CLAUDE.md").read_text().split("\n")[2:4] == ["@AGENTS.md", "@docs/facts.md"]
    facts = (app.root / "docs/facts.md").read_text()
    for said in ("a change to a price", "compared with `trunk`", "**R-NEVER-1** Refunds go through payments", "money"):
        assert said in facts
    assert "Refunds go through payments" in (app.root / "docs/decisions/0001-rekha-setup.md").read_text()
    guard = json.loads((app.root / ".claude/guard/guard.json").read_text())
    assert guard["protected_branches"][0] == "trunk" and guard["owner_commands"] == ["npm run prices"]
    assert write(app) == []


def test_a_changed_answer_rewrites_only_what_follows_from_it(app: Repo) -> None:
    write(app)
    assert write(app, merge="agent") == [".claude/guard/guard.json", ".rekha/setup.json", "docs/facts.md"]
    assert "An agent merges" in (app.root / "docs/facts.md").read_text()


def test_the_apps_formatter_may_lay_out_the_json(app: Repo) -> None:
    write(app)
    for rel in (".rekha/checks.json", ".claude/guard/guard.json", ".claude/settings.json"):
        file = app.root / rel
        file.write_text(json.dumps(json.loads(file.read_text()), indent=4))
    assert write(app) == []


@pytest.mark.parametrize("rel", MINE)
def test_a_file_of_the_apps_in_the_way_stops_it_and_nothing_is_written(app: Repo, rel: str) -> None:
    app.write({rel: "ours\n"})
    with pytest.raises(adopt.AdoptError, match=f"{rel} is the app's own"):
        write(app)
    assert not (app.root / ".rekha/manifest.json").exists() and (app.root / rel).read_text() == "ours\n"


def test_a_change_by_hand_to_a_file_of_rekhas_stops_it(app: Repo) -> None:
    write(app)
    app.write({"docs/facts.md": "changed\n"})
    with pytest.raises(adopt.AdoptError, match="docs/facts.md is Rekha's, and was changed by hand"):
        write(app, merge="agent")


def test_a_file_that_is_no_longer_needed_goes_unless_it_was_changed(app: Repo) -> None:
    write(app)
    app.write({".gitlab-ci.yml": "x: 1\n"})
    workflow = app.root / ".github/workflows/rekha.yml"
    text = workflow.read_text()
    workflow.unlink()
    workflow.parent.rmdir()
    assert any(w.startswith(".github/workflows/rekha.yml (gone") for w in write(app))
    assert text and not workflow.exists()


def test_what_the_app_has_in_rekhas_folders_or_behind_a_link_is_never_lost(app: Repo) -> None:
    hook = {"matcher": "Bash", "hooks": [{"type": "command", "command": "python3 .claude/guard/guard.py"}]}
    app.write({".claude/guard/guard.py": "ours\n", "config/claude.json": json.dumps({"hooks": {"PreToolUse": [hook]}})})
    (app.root / ".claude/settings.json").symlink_to("../config/claude.json")
    with pytest.raises(adopt.AdoptError, match=r"\.claude/guard/ is the app's own"):
        write(app)
    (app.root / ".claude/guard/guard.py").unlink()
    write(app)
    hooks = json.loads((app.root / "config/claude.json").read_text())["hooks"]["PreToolUse"]
    assert hooks[0] == hook and len(hooks) == 2 and (app.root / ".claude/settings.json").is_symlink()
    assert write(app) == []


def test_it_stops_before_the_first_file_where_one_has_no_place(app: Repo) -> None:
    (app.root / "CLAUDE.md").symlink_to("gone.md")
    with pytest.raises(adopt.AdoptError, match="CLAUDE.md is a link to a file that isn't there"):
        write(app)
    (app.root / "CLAUDE.md").unlink()
    app.write({"docs": "a file\n"})
    with pytest.raises(adopt.AdoptError, match="docs is a file"):
        write(app)
    (app.root / "docs").unlink()
    app.write({"docs/.git": "gitdir: x\n"})
    with pytest.raises(adopt.AdoptError, match="docs is a repo of its own"):
        write(app)
    assert not (app.root / ".rekha").exists()


def test_a_place_with_no_file_stops_it(app: Repo) -> None:
    app.write({"app/[slug]/page.tsx": "x\n", "src/b.tsx": "x\n"})
    app.git("add", "-A")
    ask = [{"text": "x", "checks": [{"ask": ["app/[slug]/page.tsx", "src/*.{ts,tsx}"]}]}]
    write(app, nevers=ask)
    checks = json.loads((app.root / ".rekha/checks.json").read_text())["checks"]
    assert checks[-1]["globs"] == ["app/[slug]/page.tsx", "src/*.ts", "src/*.tsx"]
    with pytest.raises(adopt.AdoptError, match="- R-NEVER-2: `src/price.ts`"):
        write(app, nevers=[*ask, {"text": "y", "checks": [{"frozen": ["src/price.ts"]}]}])


def test_a_never_keeps_its_number_and_a_new_one_gets_its_own(app: Repo) -> None:
    write(app)
    kept = SETUP["nevers"][1:]
    write(app, nevers=[*kept, {"text": "New", "checks": [], "why_unchecked": "x"}])
    numbers = [n["n"] for n in json.loads((app.root / ".rekha/setup.json").read_text())["nevers"]]
    assert numbers == [2, 3, 4, 5]
    write(app, nevers=kept)
    write(app, nevers=[*kept, {"text": "Newer", "checks": [], "why_unchecked": "x"}])
    assert "**R-NEVER-6** Newer" in (app.root / "docs/facts.md").read_text()


def test_line_ends_and_a_formatter_change_nothing(app: Repo) -> None:
    write(app)
    for rel in ("docs/facts.md", ".rekha/check", ".claude/guard/guard"):
        file = app.root / rel
        file.write_bytes(file.read_bytes().replace(b"\n", b"\r\n"))
    facts = app.root / "docs/facts.md"
    facts.write_text(facts.read_text().replace(" the ", "\n  the "))
    assert write(app) == []
    assert (app.root / ".rekha/.gitattributes").read_text() == "* -text\n"


def test_the_plan_says_what_nothing_checks(app: Repo) -> None:
    app.write({"spec/a.feature": "x\n"})
    app.git("add", "-A")
    nevers = SETUP["nevers"][:1]
    said = adopt.page(app.root, {**SETUP, "tests": ["spec/*.feature"], "migrations": [], "nevers": nevers})
    assert "a change to the database: no migrations were found" in said and "in a .feature file" in said


def test_it_never_writes_on_the_main_branch(app: Repo) -> None:
    app.git("switch", "-q", "trunk")
    with pytest.raises(adopt.AdoptError, match="git switch -c rekha-setup"):
        write(app)


def test_the_pages_agents_read(app: Repo) -> None:
    """A lone CLAUDE.md is the page; a link is followed once; one that leads to AGENTS.md gets the facts only."""
    (app.root / "AGENTS.md").rename(app.root / "CLAUDE.md")
    write(app)
    text = (app.root / "CLAUDE.md").read_text()
    assert "## Who decides" in text and "@docs/facts.md" in text and not (app.root / "AGENTS.md").exists()
    app.git("checkout", "-q", "--", ".")
    app.git("clean", "-fdq")
    (app.root / "CLAUDE.md").symlink_to("AGENTS.md")
    write(app)
    assert (app.root / "CLAUDE.md").is_symlink() and (app.root / "AGENTS.md").read_text().count("rekha:start") == 1
    app.git("checkout", "-q", "--", ".")
    app.git("clean", "-fdq")
    app.write({"CLAUDE.md": "@./AGENTS.md\n"})
    write(app)
    assert (app.root / "CLAUDE.md").read_text().count("AGENTS.md") == 1


def test_the_other_programs_run_the_guard_and_read_the_pages(app: Repo) -> None:
    mine = {"version": 1, "hooks": {"preToolUse": [{"command": "./ours.sh"}]}}
    (app.root / "AGENTS.md").rename(app.root / "CLAUDE.md")
    app.write({".cursor/hooks.json": json.dumps(mine), "GEMINI.md": "ours\n"})
    app.write({".gemini/settings.json": '{"context": {"fileName": "OURS.md"}}'})
    wrote = write(app, agents=["cursor", "gemini"])
    assert ".agents/hooks.json" in wrote and ".codex/hooks.json" not in wrote
    hooks = json.loads((app.root / ".cursor/hooks.json").read_text())["hooks"]["preToolUse"]
    assert hooks[0] == {"command": "./ours.sh"} and hooks[1]["command"].endswith('/.claude/guard/guard"')
    gemini = json.loads((app.root / ".gemini/settings.json").read_text())
    assert gemini["context"]["fileName"] == ["OURS.md", "GEMINI.md", "CLAUDE.md"]
    page = (app.root / "AGENTS.md").read_text()  # Cursor and Codex read this one only
    assert "rules are in `CLAUDE.md`. Read it first" in page and "## Who decides" in page
    assert "@AGENTS.md" in (app.root / "CLAUDE.md").read_text()
    assert write(app, agents=["cursor", "gemini"]) == []


def test_claude_runs_the_guard_for_the_same_tools_as_in_a_new_repo() -> None:
    new = (adopt.ADAPTERS / "claude/templates/.claude/settings.json.j2").read_text()
    assert f'"matcher": "{adopt.MATCHER}"' in new


def test_pages_it_made_itself_are_no_words_of_the_apps(app: Repo) -> None:
    (app.root / "AGENTS.md").unlink()
    write(app)
    assert write(app) == [] and "Read it first.\n\n##" not in (app.root / "AGENTS.md").read_text()


def test_a_page_in_dot_claude_leads_out_of_its_folder(app: Repo) -> None:
    app.write({".claude/CLAUDE.md": "Ours.\n"})
    write(app)
    text = (app.root / ".claude/CLAUDE.md").read_text()
    assert "@../AGENTS.md\n@../docs/facts.md\n" in text and not (app.root / "CLAUDE.md").exists()


def test_its_decisions_go_on_from_the_apps_own(app: Repo) -> None:
    app.write({"docs/decisions/0007-old.md": "# old\n", "docs/decisions/README.md": "ours\n"})
    write(app)
    assert (app.root / "docs/decisions/0008-rekha-setup.md").is_file()
    assert (app.root / "docs/decisions/README.md").read_text() == "ours\n"


def test_a_link_out_of_the_repo_is_not_followed(app: Repo, tmp_path_factory: pytest.TempPathFactory) -> None:
    (app.root / "docs").symlink_to(tmp_path_factory.mktemp("other"))
    with pytest.raises(adopt.AdoptError, match="is a link that leaves this folder"):
        write(app)


def test_no_workflow_where_the_checks_run_elsewhere(app: Repo) -> None:
    app.write({".gitlab-ci.yml": "x: 1\n"})
    assert ".github/workflows/rekha.yml" not in write(app)


@pytest.mark.parametrize(
    ("change", "says"),
    [
        ({"merge": "robot"}, "merge: 'robot' is not one of"),
        ({"nevers": [{"text": "x", "checks": []}]}, "never 1 has no check and doesn't say why"),
        ({"tests": []}, "never 2 is kept by a test, and `tests` names none"),
        ({"product": "a\nb"}, "product: "),
        ({"main": "--all"}, "main: "),
    ],
)
def test_a_setup_that_is_wrong_says_where(app: Repo, change: dict[str, object], says: str) -> None:
    app.write({".rekha/setup.json": json.dumps({**SETUP, **change})})
    with pytest.raises(adopt.AdoptError, match=says):
        adopt.read_setup(app.root)


def test_what_git_ignores_is_said(app: Repo) -> None:
    app.write({".gitignore": ".claude/\n"})
    assert "Fix: take them out of .gitignore:\n- .claude/guard/" in adopt.page(app.root, SETUP)


def test_the_commands(app: Repo, capsys: pytest.CaptureFixture[str]) -> None:
    at = ["--repo", str(app.root)]
    assert cli.main(["adopt", "look", *at]) == 0
    assert json.loads(capsys.readouterr().out)["pages"] == {"AGENTS.md": 3}
    assert cli.main(["adopt", "plan", *at]) == 1
    assert "Fix: run /rekha:adopt" in capsys.readouterr().err
    app.write({".rekha/setup.json": json.dumps(SETUP)})
    assert cli.main(["adopt", "plan", *at]) == 0
    page = capsys.readouterr().out
    assert (
        "- R-NEVER-1: 1 use of `gateway.refund` (src/a.ts)" in page and "the rest stays as it is:\n- AGENTS.md" in page
    )
    assert not (app.root / "docs").exists()
    assert cli.main(["adopt", "write", *at]) == 0
    assert "- docs/facts.md" in capsys.readouterr().out


def test_the_guard_reads_what_git_holds_and_knows_the_main_branch(app: Repo) -> None:
    app.write({".env.dev": "A=1\n", ".env": "B=2\n"})
    write(app, env_files=[".env.dev"], merge="agent")

    def runs(command: str) -> bool:
        call = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(app.root)})
        guard = ["python3", str(app.root / ".claude/guard/guard")]
        return subprocess.run(guard, input=call, capture_output=True, text=True, check=False).returncode == 0

    assert runs("cat .env.dev") and not runs("cat .env") and not runs("cat sub/.env.dev")
    assert not runs("git push origin trunk") and runs("git push origin work") and not runs("npm run prices -- --all")
    assert runs("gh pr merge 3")
    write(app, merge="person")
    app.merge()
    write(app, merge="agent")
    assert not runs("gh pr merge 3")  # a branch can't give itself the right: on trunk the owner merges


def test_the_skills_example_is_a_setup_rekha_takes(app: Repo) -> None:
    text = (Path(__file__).resolve().parents[2] / "skills/adopt/SKILL.md").read_text()
    example = text.split("```json\n")[1].split("```")[0]
    app.write({".rekha/setup.json": example})
    setup = adopt.read_setup(app.root)
    for line in text.splitlines():
        if line.startswith('| `{"'):
            check = json.loads(line.split("`")[1])
            app.write({".rekha/setup.json": json.dumps({**setup, "nevers": [{"text": "x", "checks": [check]}]})})
            assert adopt.nevers(adopt.read_setup(app.root))[0]["how"]


def test_an_app_keeps_its_own_place_for_decisions(app: Repo) -> None:
    app.write({"docs/log.md": "# Log\n"})
    app.git("add", "-A")
    write(app, decisions={"in": "docs/log.md", "who": "owner"})
    assert not (app.root / "docs/decisions").exists()
    for page in ("docs/facts.md", "AGENTS.md"):
        text = (app.root / page).read_text()
        assert "`docs/log.md`" in text and "docs/decisions" not in text
    with pytest.raises(adopt.AdoptError, match="decisions: `docs/gone.md`"):
        write(app, decisions={"in": "docs/gone.md", "who": "owner"})


def test_an_owner_may_let_agents_read_the_live_system(app: Repo) -> None:
    write(app)
    guard, facts = app.root / ".claude/guard/guard.json", app.root / "docs/facts.md"
    assert "live_reads" not in guard.read_text() and "- anything on the live system\n" in facts.read_text()
    write(app, live="read", data=["personal"])
    assert json.loads(guard.read_text())["live_reads"] is True
    assert "live system, except reading it" in facts.read_text() and "no personal details" in facts.read_text()


def test_the_plan_says_what_would_have_waited(app: Repo) -> None:
    ops = (
        "from django.db import migrations\nfrom shop.ops import keep_rows\n\n\nclass Migration(migrations.Migration):\n"
    )
    for n in range(1, 4):
        app.write(
            {"src/prices.ts": f"{n}\n", f"api/migrations/000{n}_x.py": ops + "    operations = [keep_rows('a')]\n"}
        )
        app.git("add", "-A")
        app.git("commit", "-q", "-m", "x")
    app.write({"db/0001_x.sql": "DROP TABLE a;\n", "src/b.ts": "\n"})
    app.git("add", "-A")
    app.git("commit", "-q", "-m", "x")
    app.git("commit", "-q", "--allow-empty", "-m", "x")
    page = adopt.page(app.root, copy.deepcopy(SETUP))
    assert "Of the last 5 changes, 4 would have waited for the owner's yes:\n- 3 times R-ASK: `keep_rows`" in page
    assert "- 3 times R-NEVER-4: `src/prices.ts`\n" in page
    assert "- once R-ASK: `DROP TABLE` can change or delete stored data\n" in page
    known = {**copy.deepcopy(SETUP), "operations": ["keep_rows"]}
    page = adopt.page(app.root, known)
    assert "keep_rows` can" not in page and "4 would" in page
    for does in ("1", "2"):
        app.write({"shop/ops.py": f"def keep_rows(table):\n    return {does}\n"})
        app.git("add", "-A")
        app.git("commit", "-q", "-m", "x")
    page = adopt.page(app.root, known)
    assert "Of the last 7 changes, 5 would" in page and "once R-ASK: `keep_rows` does something else in" in page

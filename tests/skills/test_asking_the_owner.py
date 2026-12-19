"""2026-12-19, try 4: how an agent asks the owner for a yes, as the rendered files teach it. In two rehearsals the
question and the decision didn't match; a merge was asked for in a repo with no GitHub; the owner was told to run
a command that isn't on their PATH; and `python3` on their Mac was too old for the commands the files name."""

import re

import pytest

from guard import approvals, transcript
from guard import config as guard_config
from guard.rules import stop_check
from guard.wrappers import _common, push
from rekha import ROOT
from tests.skills.render_helpers import repo_variants, skill_text
from tests.skills.test_approvals import CASES, approval

VARIANTS = repo_variants()
PACK = ROOT / "packs/django-react/templates"
AGENTS = (PACK / "AGENTS.md.j2").read_text()
TEXTS = [
    *sorted((ROOT / "adapters/claude/templates").rglob("*.j2")),
    *sorted(p for p in (ROOT / "core/templates").rglob("*") if p.is_file()),
    *sorted(p for p in PACK.rglob("*") if p.is_file() and p.suffix not in {".png", ".ico", ".woff2"}),
    *sorted(p for p in (ROOT / "core/guard").rglob("*") if p.suffix in {".py", ".md"} and "tests" not in p.parts),
    *sorted((ROOT / "skills").rglob("*.md")),
    ROOT / "README.md",
]


TEXTS = [p for p in TEXTS if "__pycache__" not in p.parts]


def flat(text):
    return " ".join(text.split())


# --- the order: draft, print the line, ask, then quote --------------------------------------------------------


@pytest.mark.parametrize(("skill", "variant"), CASES)
def test_the_decision_is_drafted_before_the_owner_is_asked(skill, variant):
    t = approval(skill_text(skill, VARIANTS[variant]))
    draft, line, ask, words = (
        t.index("make decision NAME="),
        t.index("`make decision-ask ID=<id>`"),
        t.index(f"`{stop_check.ASKING} <your question>?`"),
        t.index("word for word"),
    )
    assert draft < line < ask < words, skill
    assert "leave `- The owner's words:` empty" in t and "grants nothing" in t, skill
    assert "`For the record: …`" in t and "plain words first" in t.lower(), skill
    assert "nothing after the closing quote" in t, skill
    # R078: the whole of it, and anything but a plain yes is asked about again
    assert "whole reply, word for word" in t and "Only a plain yes counts" in t, skill
    assert "exactly what they agreed to" in t and "and nothing else in the comment" in t, skill
    # an honest yes passes the first time: the owner is told what to type, and is asked nothing else beside it
    assert approvals.REPLY.startswith('Reply "yes" ') and '`Reply "yes" …`' in t, skill
    assert "the only one in that message" in t, skill


@pytest.mark.parametrize(("skill", "variant"), CASES)
def test_a_later_stop_is_obeyed_and_asked_about_again(skill, variant):
    """R079: the guard refuses the next call after a stop it can read; the agent obeys every stop."""
    t = approval(skill_text(skill, VARIANTS[variant]))
    part = t[t.index("**If the owner says stop after a yes") :][:700]
    assert "stop at once" in part and "in any words" in part and "Esc" in part, skill
    assert "ask again" in part and "new yes" in part, skill
    assert "the owner says stop" in flat(skill_text("task", VARIANTS[variant])).split("When you stop and hand back")[1]


@pytest.mark.parametrize(("skill", "variant"), CASES)
def test_an_answer_picked_in_the_question_box_is_said_not_to_count(skill, variant):
    t = approval(skill_text(skill, VARIANTS[variant]))
    assert "AskUserQuestion" in t and "type" in t[t.index("AskUserQuestion") :][:250], skill


def test_agents_md_says_the_same_in_short():
    rule = next(line for line in AGENTS.splitlines() if line.startswith("- **How a yes is given:**"))
    assert rule.index("make decision NAME=") < rule.index("make decision-ask ID=<id>") < rule.index("ask in chat")
    assert "`For the record: …`" in rule and "question box" in rule
    assert "whole reply, word for word" in rule and "only a plain yes counts" in rule and "ask again" in rule
    assert '`Reply "yes" …`' in rule and "no other question in the message" in rule
    asking = next(line for line in AGENTS.splitlines() if line.startswith("- **How to ask:**"))
    assert "plain words" in asking


def test_the_ban_on_paths_lets_the_one_line_through():
    from tests.core.test_facts import facts, sections

    assert "For the record" in skill_text("report", VARIANTS["full-high"])
    assert "`For the record:`" in " ".join(sections(facts())["Decides"])


def test_the_refusals_teach_the_same_order():
    from guard.decisions import FIX_SPOKEN

    for fix in (FIX_SPOKEN, _common.FIX_GRANT):
        assert "make decision-ask ID=" in fix and "ask the owner in chat" in fix, fix
        assert "whole reply, word for word" in fix and "plain yes" in fix, fix
        assert "two lines" in fix and "no other question" in fix, fix
        assert fix.index("make decision NAME=") < fix.index("make decision-ask") < fix.index("ask the owner in chat")
    assert "typed" in transcript.FIX


# --- a repo without GitHub ------------------------------------------------------------------------------------


@pytest.mark.parametrize("variant", sorted(VARIANTS))
def test_without_github_the_task_ends_saved_on_its_branch(variant):
    t = flat(skill_text("task", VARIANTS[variant]))
    part = t[t.index("**No GitHub**") :][:1600]
    assert "`git remote`" in part and "prints nothing" in part
    for never in ("no yes for merging", "no pull request", "no push"):
        assert never in part, never
    assert "saved on branch `<name>`" in part and "`git switch <name>`" in part and "`make dev`" in part
    assert "No GitHub" in AGENTS


def test_the_facts_say_when_no_github_repository_is_recorded():
    from tests.core.test_facts import FACTS, facts, planned, sections, text
    from tests.core.test_facts import profile_data as full_profile

    for c2 in ("person", "agent", "agent-low-risk"):
        assert "No GitHub repository is recorded" in " ".join(sections(facts(C2=c2))["Merge"]), c2
    data = full_profile("full-high")
    data["identities"] = {"repository": "github.com/example/shop"}
    assert "No GitHub repository" not in text(planned(data), FACTS)


# --- commands that work where the owner is --------------------------------------------------------------------


def test_the_owner_is_never_told_to_run_a_bare_rekha():
    """`rekha` is on the PATH only inside Claude Code with the plugin loaded: the owner runs it by its path."""
    for text in (push.FIX_IDENTITIES, _common.REKHA_IDENTITIES, _common.REKHA_RENDER):
        assert "~/rekha/bin/rekha " in text, text
        assert not re.search(r"(?<!bin/)rekha (identities|render|init)\b", text), text
    readme = flat((ROOT / "core/guard/README.md").read_text())
    assert "~/rekha/bin/rekha identities --profile .rekha/profile.json" in readme
    assert "git clone <the address you copied> ~/rekha" in (ROOT / "README.md").read_text()  # where it really is
    assert (ROOT / "bin/rekha").is_file()
    for path in sorted((ROOT / "core/guard/wrappers").glob("*.py")):
        text = path.read_text()
        assert "rekha init step" not in text and "(rekha render)" not in text, path.name


def test_no_text_names_a_command_an_old_python3_cannot_run():
    """Only the wrappers start themselves again in a newer Python; any other script goes through make or uv."""
    bad = []
    for path in TEXTS:
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            for m in re.finditer(r"(?<!uv run )(?<!\$\(UV\) )(?<!\$\(TOOL\) )\bpython3?(?: -I)? (tools/[\w/.]+)", line):
                wrapper = re.fullmatch(r"tools/guard/wrappers/(\w+\.py)", m.group(1))
                if wrapper and wrapper.group(1) in approvals.WRAPPERS and m.group(0).startswith("python3 "):
                    continue
                in_ci = ".github/workflows/" in path.as_posix() or path.name == "ci.py"
                own_usage = line.startswith(("    python", '"""')) and path.suffix == ".py"  # a script's own head
                if not (in_ci or own_usage):
                    bad.append(f"{path.relative_to(ROOT)}:{n}: {m.group(0)}")
    assert not bad, "\n".join(bad)


def test_nothing_says_push_py_opens_a_pull_request():
    t = flat(skill_text("task", VARIANTS["full-high"]))
    assert "`push.py` pushes the branch you are on and nothing else: it opens no pull request" in t
    assert guard_config.Config  # the module the wrappers read their repository from


# --- the trust prompt -----------------------------------------------------------------------------------------


def test_the_trust_prompt_is_described_as_it_is():
    """Its marked answer is "No, exit": Enter alone closes Claude."""
    setup = (PACK / "tools/setup.py").read_text()
    said = flat(re.sub(r'"\n\s*"', "", setup[setup.index("TRUST = (") :][:900]))
    init = (ROOT / "skills/init/SKILL.md").read_text()
    for text in (said, init[init.index("### 7.") : init.index("### 8.")], init[init.index("### 11.") :]):
        assert "down arrow" in text and "Yes, I trust this folder" in text and "Enter" in text, text[:300]
    readme = (ROOT / "README.md").read_text()
    assert "down arrow" in readme and "Yes, I trust this folder" in readme and "No, exit" in readme

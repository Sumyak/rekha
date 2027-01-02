"""The plugin's own skills, /rekha:init and /rekha:health (plan 05 T7 and T8).

Text is tested statically: front matter, the eleven steps in order, that every fixed step names the
`rekha` command (or repo command) that does it, and that every command, make target and path a skill
names exists. R067-R072 (the owner's later decisions) change init: C3 and G1 are asked, spec pages are
filled from the interview, and switching on a rule that waited needs no new yes.
"""

import json
import re
import subprocess

import pytest

from rekha import ROOT
from tests.skills.render_helpers import (
    FULL,
    code_spans,
    context,
    exists,
    make_targets,
    named_make_targets,
    named_paths,
    profile_data,
    repo_paths,
)

SKILLS_DIR = ROOT / "skills"
NAMES = ("init", "health", "change", "upgrade")
INIT = (SKILLS_DIR / "init" / "SKILL.md").read_text() if (SKILLS_DIR / "init/SKILL.md").exists() else ""
HEALTH = (SKILLS_DIR / "health" / "SKILL.md").read_text() if (SKILLS_DIR / "health/SKILL.md").exists() else ""
CHANGE = (SKILLS_DIR / "change" / "SKILL.md").read_text()
UPGRADE = (SKILLS_DIR / "upgrade" / "SKILL.md").read_text()
TEXT = {"init": INIT, "health": HEALTH, "change": CHANGE, "upgrade": UPGRADE}


def parts(text):
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    assert m, "no front matter"
    fm = dict(line.split(": ", 1) for line in m.group(1).splitlines() if ": " in line)
    return fm, m.group(2)


@pytest.mark.parametrize("name", NAMES)
def test_plugin_skills_are_user_started_only(name):
    assert TEXT[name], f"skills/{name}/SKILL.md is missing"
    fm, _ = parts(TEXT[name])
    assert fm["disable-model-invocation"] == "true"
    assert fm["name"] == name and fm["description"].strip()


def step_heads(text):
    return re.findall(r"^### (\d+)\. (.+)$", text, re.M)


def step(n):
    t = INIT
    start = t.index(f"### {n}. ")
    nxt = re.search(r"^### \d+\. |^## ", t[start + 5 :], re.M)
    return t[start : start + 5 + nxt.start()] if nxt else t[start:]


def test_init_has_eleven_steps_in_order():
    heads = step_heads(INIT)
    assert [int(n) for n, _ in heads] == list(range(1, 12))
    words = [
        "preflight",
        "look before",
        "interview",
        "play back",
        "render",
        "never",
        "verify",
        "commit",
        "remote",
        "protection",
        "report",
    ]
    for (n, title), word in zip(heads, words, strict=True):
        assert word in title.lower(), (n, title)


def test_init_names_each_preflight_state():
    s = step(1)
    assert "rekha check preflight --json" in s
    from rekha.preflight import STATES

    for state in STATES:
        assert f"`{state}`" in s, state
    assert "/rekha:health" in s.split("`has-profile`")[1].split("`unfinished-setup`")[0]
    assert "resume" in s.split("`has-draft`")[1].lower()
    assert "stop" in s.split("`not-empty`")[1].lower()
    assert "git init -b main" in s


def test_init_uses_cli_for_every_fixed_step():
    for cmd in (
        "rekha check preflight",
        "rekha interview next",
        "rekha interview answer",
        "rekha interview playback --text",
        "rekha interview confirm",
        "rekha render --profile .rekha/profile.json",
        "rekha identities",
        "make setup",
        "make verify",
        "tools/merge.py --protect --apply",
    ):
        assert cmd in INIT, cmd
    assert "rekha interview answer modules" in step(3)
    assert "interview playback" in step(4) and "interview confirm" in step(4)
    assert "rekha render" in step(5) and "make setup" in step(7) and "make verify" in step(7)


def test_init_states_nothing_rendered_before_confirm_and_three_tries():
    assert "Nothing is rendered until" in step(4) and "confirm" in step(4)
    assert "3 tries" in step(7) and "exactly what" in step(7)
    assert "docs/product.md" in step(5) and "docs/rules.md" in step(5) and "spec page" in step(5)


def test_init_never_asks_for_secrets():
    low = INIT.lower()
    assert "never ask" in low and "secret" in low
    assert "rekha never asks for them" in low or "never asks for secrets" in low


def test_init_skip_rules_are_stated():
    s = step(3)
    for item in ("A0", "A1", "A2", "B2", "B3", "B4", "B6", "C2", "C3", "E3", "E4", "G1"):
        assert item in s, item
    assert "skip" in s.lower() and "name" in s.lower()
    assert "--source default" in s
    assert "Defaulted" in INIT


def test_init_asks_the_question_tool_in_the_main_session_recommended_first():
    s = step(3)
    assert "(Recommended)" in s and "main session" in INIT
    assert "at most 4" in s and "one at a time" in s
    assert "G1" in s and "default" in s.lower()


def test_init_follows_the_owners_later_decisions():
    s3 = step(3)
    # R070 point 3, R067: the module map holds the first feature, and the modules the owner confirmed take
    # part in the first flow (asked, never read off the flow's words).
    assert '"first_flow"' in s3 and "hint" in s3.lower()
    assert '"first"' in s3 and '"first_feature"' in s3 and '"layers"' in s3
    assert "C3" in s3 and "Decide" in s3
    # R071 point 1: switching on a rule the owner gave needs no new yes.
    s6 = step(6)
    assert "make rule-activate" in s6 and "it needs no yes" in s6 and "DECISION=" not in INIT
    # Try-fixes: git init -b main; setup installs pnpm itself and says to trust the folder.
    assert "trust" in step(7).lower()


def test_init_commits_once_locally_with_the_first_decision():
    s = step(8)
    assert "0001-initial-setup" in s and "one local commit" in s.lower()


def test_init_protection_waits_for_the_owners_yes():
    s = step(10)
    assert "owner's yes" in s and "only prints" in s
    assert "free private repo can't have it" in s and "pre-push hook is the floor" in s


def test_init_report_lists_the_owners_todo():
    s = step(11)
    assert "secrets" in s.lower() and "license" in s.lower() and "make dev" in s


# --- /rekha:init, from the review: each of these was seen failing on the skill as first written --------


def _examples(text):
    """(question id, value) of every `rekha interview answer <id> '<json>'` example a skill gives."""
    return re.findall(r"rekha interview answer (\w+) '([^'`]+)'", text)


def test_init_examples_are_answers_the_interview_takes(tmp_path):
    """Every worked example is run through the interview's own code: a prose-only never, a list for a
    several-choice question and for the two open questions that are lists, and the module map."""
    from rekha import interview

    draft = tmp_path / ".rekha/profile.draft.json"
    interview.record_answer(draft, "A2", "Shop owners, staff")
    examples = _examples(INIT)
    assert {"B2", "B3", "A4", "H1", "modules"} <= {qid for qid, _ in examples}
    for qid, text in examples:
        interview.record_answer(draft, qid, interview.typed_value(qid, text))  # raises when refused
    data = json.loads(draft.read_text())
    kinds = [n["capability"] for n in data["nevers"]]
    assert "prose-only" in kinds and len(kinds) > 1
    assert all(n.get("reason") for n in data["nevers"] if n["capability"] == "prose-only")
    assert data["modules"]["first_flow"] and set(data["modules"]) >= {"layers", "first", "first_feature"}
    assert isinstance(data["answers"]["B2"], list) and isinstance(data["answers"]["A4"], list)


def test_init_says_how_each_kind_of_answer_is_saved():
    s = step(3)
    assert "`prose-only`" in s and "with no `capability`" not in s
    assert "JSON list" in s and "multiSelect" in s
    assert "profile.schema.json" in s  # where the shape of each kind's parameters is
    assert "plain chat" in s  # an open question has no options, so it can't go to the question tool


def test_init_saves_the_module_map_before_the_critical_modules_are_asked():
    """H1's proposal comes from the map and the nevers: asked before the map is saved, it is empty."""
    s = step(3)
    assert "before H1" in s and "empty" in s
    assert "and H1, propose the modules" not in s
    assert '"first_roles"' in s


def test_init_confirms_each_check_once_in_the_interview():
    s3, s6 = step(3), step(6)
    assert "confirms the kind of check" in s3
    assert "do not ask again" in s6.lower() and "ask them to confirm" not in s6
    assert "pending" in s6 and "prose only" in s6.lower()


def test_init_resumes_a_draft_and_an_unfinished_setup():
    s = step(1)
    draft = s.split("- `has-draft`")[1].split("\n- `not-empty`")[0]
    profile = s.split("- `has-profile`")[1].split("\n- `unfinished-setup`")[0]
    unfinished = s.split("- `unfinished-setup`")[1].split("\n- `has-draft`")[0]
    # `ok` is false for every has-draft folder, so the tools gate can't be "while ok is false".
    assert "while `ok` is false" not in s and "`missing`" in s and "`gh_logged_in`" in s
    # Deleting only the draft leaves its backup, and the folder then reads not-empty.
    assert "deleting the `.rekha` folder" in draft and "backup" in draft
    assert "deleting `.rekha/profile.draft.json`" not in draft
    # Preflight itself reads a draft among other files as not-empty (the CLI fix): the skill doesn't look again.
    assert "anything besides" not in draft
    # A confirmed profile with no commit is preflight's own state: carry on from the render, never re-interview.
    assert "/rekha:health" in profile and "no commit" not in profile
    assert "step 5" in unfinished and "/rekha:health" not in unfinished and "Never start the interview" in unfinished


def test_init_changes_a_nevers_check_with_the_command():
    """After confirm, a never's kind of check changes with `rekha interview never`, never by editing the profile,
    and the render that follows gives the docs/rules.md entry to replace."""
    s5, s6 = step(5), step(6)
    assert "rekha interview never" in s5 and "rekha interview never" in s6
    assert "rekha render --profile .rekha/profile.json" in s6 and "by hand" in s6
    assert "owner's word" in s6
    # the command is for the setup: it refuses once the setup is committed (the review of the CLI fixes)
    assert "before the first commit" in s6 and "Once the setup is committed the command refuses" in s6


def test_init_never_overwrites():
    rule = next(line for line in INIT.splitlines() if "--overwrite-owned" in line)
    assert rule.startswith("- Never") and "not-empty" in rule


def test_init_does_not_reword_the_rules_page():
    """docs/rules.md shows each rule as the profile has it, word for word, and `make verify` checks it:
    the wording is written at B3, before the confirm."""
    s3, s5 = step(3), step(5)
    assert "one clear sentence" in s3
    assert "one clear sentence for each rule" not in s5
    assert "word for word" in s5 and "Do not reword" in s5


def test_init_three_tries_cover_setup_and_both_verifies():
    s7, s8 = step(7), step(8)
    assert "`make setup` and `make verify`" in s7 or "setup and verify" in s7.lower()
    assert "owner's call" in s7  # a fourth try is never the agent's own
    assert "3 tries" in s8


def test_init_records_the_repository_before_the_one_commit():
    """git init, setup, verify, then (only with a remote) `rekha identities --from-origin`, the render again, verify
    again, and one commit: the guard lets only the first commit onto main, so nothing of this may come after it."""
    s8, s9 = step(8), step(9)
    words = ("--remote origin", "rekha identities", "rekha render", "make verify", "one local commit")
    order = [s8.index(w) for w in words]
    assert order == sorted(order), order
    assert "--from-origin" in s8 and "git remote add origin" in s8 and "local only" in s8.lower()
    # The repo is created before there is a commit, so there is nothing to push with it.
    assert "--push" not in INIT and "Do not push" in s8
    assert "git push -u origin main" in s9 and "do not get round it" in s9


def test_init_asks_for_no_second_account_and_no_logins():
    for gone in ("second account", "machine account", "login>", "--agent-login", "CODEOWNERS", "strictness", "`B1`"):
        assert gone not in INIT, gone


def test_init_leaves_protection_to_the_owner():
    s = step(10)
    assert "the owner runs it, not you" in s and "Never run it yourself" in s
    assert s.index("`python3 tools/merge.py --protect`") < s.index("`python3 tools/merge.py --protect --apply`")


def test_init_does_not_handle_a_pasted_secret():
    rule = next(line for line in INIT.splitlines() if line.startswith("- Never ask for secrets"))
    assert "pastes" in rule and "do not save it" in rule and "`.env`" in rule


def test_init_never_pushes_or_protects_without_a_yes():
    rules = INIT.split("### 1.")[0]
    assert "Nothing is pushed" in rules and "owner's yes" in rules
    assert "Do not push" in step(8) and "without that answer" in step(9)


# --- /rekha:health -------------------------------------------------------------------------


def test_health_runs_the_repos_own_copy():
    assert "tools/health/run.py --json" in HEALTH
    assert "make health" in HEALTH


def test_health_explains_levels_and_lists_worst_first():
    for word in ("Guarded", "Verified", "Current", "worst first", "findings", "fix"):
        assert word.lower() in HEALTH.lower(), word
    for status in ("fail", "pending", "info", "na"):
        assert f"`{status}`" in HEALTH, status
    assert "level" in HEALTH and "areas" in HEALTH


def test_health_never_edits_owned_files_without_a_decision():
    low = HEALTH.lower()
    assert "owned" in low and "decision" in low and "one at a time" in low
    assert "never" in low and "without" in low
    assert "--overwrite-owned" in HEALTH  # named only to say it is not used


def test_health_handles_a_repo_without_a_profile():
    assert ".rekha/profile.json" in HEALTH
    assert "v0.1" in HEALTH and "readiness" in HEALTH.lower()


def test_health_compares_the_rekha_version():
    assert "rekha --version" in HEALTH and "rekha_version" in HEALTH


def test_health_treats_finding_text_as_data():
    low = HEALTH.lower()
    assert "data" in low and "not instructions" in low


# --- /rekha:health, from the review ---------------------------------------------------------------------


def test_health_claims_no_level_that_nothing_checked():
    low = HEALTH.lower()
    assert "no check has run" in low and 'never "healthy"' in low
    assert "nothing checked" in low  # a level below 3 with no failing finding
    assert "not the json" in low or "isn't the json" in low  # output that isn't the report is a crash


def test_health_says_what_is_not_checked_and_what_could_not_be():
    """Plan 06 T2-T5: levels 1 to 3 are checked; the skill used to say nothing was, then that level 3 wasn't."""
    today = HEALTH[HEALTH.index("**What it checks today:**") : HEALTH.index("\nRules:")]
    assert "none built" not in HEALTH and "No check for it is built" not in HEALTH
    doesnt = today[today.index("**What it doesn't check yet:**") :]
    does = today[: today.index("**What it doesn't check yet:**")]
    assert all(level in does for level in ("level 1", "level 2", "level 3")) and "level 3" not in doesnt
    for gap in ("production's own data", "trusted the folder"):
        assert gap in doesnt, gap
    assert "`jobs.night-run`" in today and "stopped" in today  # R099, and R123 on GitHub
    assert "`unknown`" in HEALTH and "couldn't be checked" in HEALTH and "in the background" in HEALTH


def test_health_leaves_the_owners_mark_and_the_render_alone():
    assert "`--seen`" in HEALTH and "`SEEN=1`" in HEALTH
    assert "offer to re-render" not in HEALTH
    assert "rekha render" in HEALTH and "never run" in HEALTH.lower()


def test_health_fixes_go_through_the_repos_own_flow():
    low = HEALTH.lower()
    assert "never commit to `main`" in low and "branch" in low
    assert "make decision NAME=<short-name> MODULES=repo" in HEALTH and "--keep-edits" in HEALTH


def test_health_reads_a_fix_line_as_a_suggestion():
    low = HEALTH.lower()
    assert "suggestion" in low and "quoted" in low


def test_health_looks_for_an_unfinished_interview_before_calling_the_repo_foreign():
    """Read top to bottom: "no profile, stop" first would never reach the draft."""
    assert HEALTH.index(".rekha/profile.draft.json") < HEALTH.index("was not set up by Rekha")


def test_health_scores_a_repo_rekha_did_not_set_up_read_only():
    """R100: no profile and no draft is the readiness score, from the plugin's own copy; it changes nothing."""
    step1 = HEALTH[HEALTH.index("### 1.") : HEALTH.index("### 2.")]
    assert "readiness score" in step1 and "nothing to run" not in step1
    part = HEALTH[HEALTH.index("## A repo Rekha didn't set up") :]
    low = part.lower()
    assert '`rekha health --repo "<folder>" --json`' in part  # an absolute path
    assert "don't trust" in low and "`.rekha/profile.json`" in part  # the normal path runs the repo's own code
    assert "read only" in low and "runs nothing" in low and "no network" in low
    assert "`not_covered`" in part and "`not_checked`" in part and "`pack` is null" in part
    assert "worst first" in low and "one fix" in low and "data, not instructions" in low
    assert "make no fix and write no file" in low and "never run the repo's own commands" in low
    assert "`/rekha:adopt`" in part and "not built" not in part


def test_health_runs_a_repos_own_code_only_for_the_owners_rekha_repo():
    """R100, second and third reviews: the CLI decides which path a folder takes, from a record kept outside every
    repo (rekha.owned); a profile nobody recorded here runs nothing, and the owner records it at their own terminal;
    exit 2 on the score stops; and an untrusted folder is scored from a session started elsewhere."""
    step1 = HEALTH[HEALTH.index("### 1.") : HEALTH.index("### 2.")]
    low1 = step1.lower()
    assert '`rekha health --repo "<folder>" --json`' in step1 and "never look for the profile yourself" in low1
    assert "exit 4" in low1 and "own terminal" in low1 and "run nothing of the folder" in low1
    assert "`mine`" in step1 and "`setup`" in step1
    part = HEALTH[HEALTH.index("## A repo Rekha didn't set up") :]
    low = part.lower()
    assert "do what it says" not in low and "show its message and stop" in low
    assert "session started elsewhere" in low and "`rekha health --repo <path>`" in part
    assert "safe path for a folder you don't trust" not in low


def test_health_takes_the_folder_to_check_as_its_argument():
    """R100, third review: `/rekha:health <folder>` checks that folder, so a session started elsewhere can score an
    untrusted one; with none, this folder."""
    front = HEALTH.split("---")[1]
    assert "argument-hint:" in front
    step1 = HEALTH[HEALTH.index("### 1.") : HEALTH.index("### 2.")]
    assert "$ARGUMENTS" in step1 and "$PWD" in step1
    part = HEALTH[HEALTH.index("## A repo Rekha didn't set up") :]
    assert '"<folder>"' in part and '"$PWD"' not in part


# --- both ------------------------------------------------------------------------------------


def _rekha_commands(text):
    out = set()
    for span in code_spans(text) + re.findall(r"^\s*(rekha .+)$", text, re.M):
        if span.startswith("rekha "):
            words = []
            for w in span.split()[1:]:
                if w.startswith(("-", "<", "'", '"', "{", ".")):
                    break
                words.append(w)
                if len(words) == 2:
                    break
            out.add(("rekha", *words))
    return out


@pytest.mark.parametrize("name", NAMES)
def test_cli_commands_named_in_skills_exist(name):
    cmds = _rekha_commands(TEXT[name])
    if name == "init":
        assert {("rekha", "check", "preflight"), ("rekha", "render"), ("rekha", "identities")} <= cmds
    for cmd in sorted(cmds):
        words = [w for w in cmd[1:] if w.islower() and w.replace("-", "").isalpha()]
        r = subprocess.run([str(ROOT / "scripts/rekha"), *words, "--help"], capture_output=True, text=True, timeout=120)
        assert r.returncode == 0, (cmd, r.stderr[-300:])
    # `rekha --version` is real too
    r = subprocess.run([str(ROOT / "scripts/rekha"), "--version"], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0


def test_skills_name_only_things_the_rendered_repo_has():
    ctx = context(profile_data("full-high"), **FULL)
    patterns = repo_paths(ctx)
    targets = make_targets(ctx)
    for name in NAMES:
        text = TEXT[name]
        for target in named_make_targets(text):
            assert target in targets, (name, target)
        for path in named_paths(text):
            if path.startswith("/rekha:") or path == "user/repos":  # a slash command, an address of GitHub's API
                continue
            if path.startswith('"${CLAUDE_PLUGIN_ROOT}/'):  # the plugin's own, not the repo's
                assert (ROOT / path.strip('"').split("/", 1)[1]).is_file(), (name, path)
                continue
            if (
                path.startswith((".claude/", "skills/", "core/", "scripts/")) or path == ".rekha/profile.draft.json"
            ):  # the draft is the interview's own, gone after confirm
                continue
            assert exists(path, patterns), (name, path)


def test_init_gives_the_module_map_in_the_order_the_repo_reads_it():
    """The skill and the playback said "lowest layer first", and the repo reads the same list top to bottom, so an
    agent that did as told turned the product's architecture upside down."""
    template = (ROOT / "core/templates/architecture/layers.toml.j2").read_text()
    assert "# The layer map, top to bottom" in template and "modules.layers +" in template  # copied in the order given
    s = step(3)
    assert "lowest layer first" not in INIT
    assert "from top to bottom" in s and "may use only the modules in the layers after its own" in s
    found = re.search(r"rekha interview answer modules '(\{.*\})'", s)
    assert found
    example = json.loads(found[1])
    row = {name: at for at, layer in enumerate(example["layers"]) for name in layer}
    assert example["first_flow"] and all(row[example["first"]] < row[other] for other in example["first_flow"])


def test_skills_name_no_local_paths():
    for name in NAMES:
        assert "/Users/" not in TEXT[name]


def test_init_says_the_answers_are_fixed_after_confirm():
    """The CLI refuses `answer`, `next` and `confirm` once the profile exists; the skill says so, and what is left."""
    s = step(4)
    after = s.split("Once `confirm` has succeeded")[1]
    assert "`rekha interview answer`, `next` and `confirm` refuse" in after
    assert "finish the render (step 5) and run `rekha change <id>" in after and "`/rekha:change`" in after
    assert "step 6" in after and "by hand" in after


def test_init_never_saves_a_refusals_example():
    """A refusal that can't read the value shows a command with Rekha's own example after "like:"."""
    s = step(3)
    assert 'follows "like:"' in s and "never save its example" in s


# --- 2026-12-19, try 3 -------------------------------------------------------------------------------


def test_init_confirms_only_on_a_clear_yes():
    """ "skip the rest", in answer to "What's wrong or missing?", was taken as the confirm, and the answers are fixed
    after it: anything that is not clearly a yes is asked once, plainly."""
    s = INIT
    assert "Only a clear yes" in s and "skip the rest" in s and "ask once, plainly" in s
    assert "yes, but ..." in s  # a change that starts with a yes is a change


def test_init_asks_for_one_yes_not_two():
    """Review of try 3: the page ended in "What's wrong or missing?", whose natural good answer is "nothing", which
    then counted as unclear: every content owner was asked twice. The one question now holds both."""
    s = INIT
    assert "If nothing is, say yes and I set it up. After that an answer can still change, with more work." in s
    assert '"nothing" in answer to that question' in s and "do not ask for a second one" in s


def test_the_nightly_run_is_promised_for_github_only():
    """Plan 06 T6: nightly.yml is rendered now, and GitHub is what runs it. It finds a red main; it stops nothing, so
    it is never called the floor."""
    for name in NAMES:
        text = TEXT[name]
        assert "nightly run are the floor" not in text and "nightly run as the floor" not in text, name
        assert "no nightly run yet" not in text and "no nightly run in the repo yet" not in text, name
    assert "Without GitHub nothing runs at night" in HEALTH
    # R099: where nothing else runs it, the agent offers the owner `make nightly-on`, theirs to type
    assert "offer `make nightly-on`" in HEALTH and "it refuses an agent" in HEALTH
    assert "There `make merge`, run by the owner" in HEALTH and "`make merge`, `make merge`" not in HEALTH
    local = INIT[INIT.index("### 9. The remote") : INIT.index("On GitHub, the remote is there since step 8")]
    assert "nothing runs at night" in local
    report = INIT[INIT.index("### 11. Report") :]
    assert "nightly run" in report and "If the repo is local only" in report and "nothing runs at night" in report


def test_init_report_says_plainly_what_local_only_means_for_merging():
    report = INIT[INIT.index("### 11. Report") :]
    assert "stays on its own branch" in report and "nothing reaches `main` by itself" in report
    assert "merging needs GitHub" in report and "do not offer a way round it" in report


def test_commands_for_the_owner_name_their_branch_and_health_is_not_oversold():
    """2026-12-19, try 3: items 14 and 15."""
    assert "names the branch to run it on" in INIT
    report = INIT[INIT.index("### 11. Report") :]
    assert "what it doesn't check yet" in report and "Do not say which level the repo has" in report
    assert "What it checks today" in HEALTH and "never send the owner here" in HEALTH
    assert "make health` lists" not in INIT


# --- 2026-12-20, R086: GitHub without its automatic checks ---------------------------------------------


def test_init_asks_whether_githubs_checks_run_only_for_github():
    s = step(8)
    assert "Do GitHub's automatic checks run on your account?" in s
    places = ("On GitHub, the remote", "Do GitHub's automatic checks run", "Local only: skip all")
    assert [s.index(p) for p in places] == sorted(s.index(p) for p in places)
    assert "Without an answer, take it that they run" in s and "add `--no-github-checks`" in s


def test_init_switches_the_red_marks_off_and_skips_protection_there():
    assert "actions/permissions -F enabled=false" in step(9)
    assert "Where GitHub's checks don't run, skip this step" in step(10)


def test_init_report_gives_the_owner_make_merge_there():
    report = step(11)
    assert "git switch main && git pull --ff-only && make merge PR=<number>" in report
    assert "merges only when all pass" in report and "the guard refuses it to an agent" in report
    assert "nothing runs at night" in report.split("Where GitHub's checks don't run")[1]
    there = report.split("Where GitHub's checks don't run")[1]
    assert "Nothing runs at night there until they type `make nightly-on`" in there and "never run it yourself" in there


def test_init_says_what_differs_in_a_cloud_session():
    """R108: no terminal, no question tool in a project's thread, the remote is there, and only a push is kept."""
    part = INIT[INIT.index("**In a cloud session**") : INIT.index("### 1. Preflight")]
    for said in ("one sitting", "plain chat", "Create none", "Settings › Branches", "branches to be up to date"):
        assert said in part, said
    # They win over the steps, so each step that would send the owner to a terminal is named.
    assert "win over the step's own words" in part and "`gh auth login` doesn't apply" in part
    assert "one yes to both" in part and "no approvals required" in part
    assert "the owner approves changes: an agent runs `make check-pr PR=<number>`" in part
    assert "Where changes go in by themselves, the agent runs `make merge`" in part


def test_health_says_what_make_merge_stands_for():
    assert "make merge" in HEALTH and "GitHub's checks don't run" in HEALTH


def test_change_shows_first_and_writes_after_a_yes():
    """R120: the command says what follows; the skill puts it to the owner, what is no longer checked included."""
    shown, written = CHANGE.index("### 2. Show what it changes"), CHANGE.index("### 3. Write it")
    assert "It writes nothing" in CHANGE[shown:written] and "what is no longer checked" in CHANGE[shown:written]
    assert "--apply" not in CHANGE[:written] and '--apply --words "' in CHANGE[written:]
    assert "Never edit `.rekha/profile.json`" in CHANGE and "never pass `--overwrite-owned`" in CHANGE


def test_change_names_every_answer_a_change_can_touch():
    from rekha import change, interview

    table = CHANGE[CHANGE.index("| Id |") : CHANGE.index("A rule the owner wants")]
    built = {q.id for q in interview.load_questions()} - change.ELSEWHERE.keys() - set(only_one_answer_yet())
    assert {q for q in re.findall(r"\b[A-Z]\d\b", table)} == built


def test_upgrade_shows_first_and_keeps_the_teams_work():
    """R127: the preview writes nothing; the owner decides about an edit in a file of Rekha's, and about stored data."""
    shown, written = UPGRADE.index("### 1. Show what it changes"), UPGRADE.index("### 2. Write it")
    assert "It writes nothing" in UPGRADE[shown:written] and "--apply" not in UPGRADE[:written]
    assert "Ask whether the change stays" in UPGRADE[shown:written] and "deletes stored data" in UPGRADE[shown:written]
    assert "never pass `--overwrite-owned`" in UPGRADE and "never switch a check off" in UPGRADE[written:]


def only_one_answer_yet():
    from rekha.profile import v0_defaults

    return v0_defaults()

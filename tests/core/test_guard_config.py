"""tools/guard/ in a rendered repo: the guard tree is copied and config.toml is filled from the rules
(plan 04 T1)."""

import json
import stat
import tomllib
from pathlib import Path

from guard import hook
from guard.config import load_config
from guard.tests.helpers import stack_data, to_toml
from rekha.manifest import Manifest
from rekha.render import render
from tests.helpers import FIXTURES, load, write_json


def rendered(tmp_path: Path, base: str = "full-high.json", nevers: list | None = None, **answers) -> Path:
    data = load(base)
    data["pack"] = "pack-mini"
    data["answers"].update(answers)
    if nevers is not None:
        data["nevers"] = nevers
    profile = write_json(tmp_path / "profile.json", data)
    out = tmp_path / "out"
    render(profile, out, rekha_root=FIXTURES)
    (out / "tools/guard/stack.toml").write_text(to_toml(stack_data()))  # the pack's half (plan 04 T7)
    return out


def config_toml(out: Path) -> dict:
    return tomllib.loads((out / "tools/guard/config.toml").read_text())


def test_the_guard_tree_is_copied_with_its_tests(tmp_path):
    out = rendered(tmp_path)
    for rel in ("hook.py", "config.py", "log.py", "tests/test_hook.py", "tests/conftest.py"):
        assert (out / "tools/guard" / rel).is_file(), rel
    manifest = Manifest.load(out)
    assert manifest.files["tools/guard/hook.py"].kind == "owned" and manifest.files["tools/guard/hook.py"].mode == "755"
    assert (out / "tools/guard/hook.py").stat().st_mode & stat.S_IXUSR
    assert not [p for p in (out / "tools/guard").rglob("__pycache__")]


def test_high_config(tmp_path):
    out = rendered(tmp_path)
    data = config_toml(out)
    assert data["level"] == "high" and data["protected_branches"] == ["main"]
    assert {"R-SECRETS", "R-GIT", "R-MERGE", "R-TESTS", "R-GEN", "R-MIGR", "R-DONE", "R-ASK", "R-DEPS"} <= set(
        data["rules"]
    )
    assert "R-NEVER-4" not in data["rules"]  # prose only
    assert data["ask"] == {
        "new_migrations": True,
        "production_settings": True,
        "commands": [],  # R034: make add-dep asks for its decision itself (--decision), not for a click
        "paths": [  # R-GUARDS: the guard's own files (section 05's list), a click (R034)
            "tools/guard/**",
            ".claude/**",
            ".rekha/**",
            ".githooks/**",
            ".github/**",
            "Makefile",
            "GNUmakefile",
            "makefile",
            ".pre-commit-config.yaml",
        ],
    }
    assert data["dep"]["gate"] == "ask" and data["dep"]["min_age_days"] == 90 and data["dep"]["min_downloads"] == 1000
    assert data["dep"]["cooldown_days"] == 7  # R-COOLDOWN at High: make add-dep picks a week-old release
    assert data["stop"] == {"cap_s": 60, "max_blocks": 3}
    # spec 05 moment 6: verify and e2e both gate a merge (merge.py) and main (protect.py)
    assert data["merge"] == {"required_checks": ["verify", "e2e"]}
    cfg = load_config(out)
    assert cfg.merge.required_checks == ("verify", "e2e")
    assert cfg.merge.enabled and not [item for item in cfg.ask if item.commands]
    assert [item.rule for item in cfg.ask if item.click] == ["R-GUARDS"]
    assert ".env*" in cfg.deny_read and "~/.ssh/**" in cfg.deny_read


def test_low_config_clicks_only_for_the_guard_and_warns_on_packages(tmp_path):
    out = rendered(tmp_path, base="min-low.json")
    data = config_toml(out)
    assert data["level"] == "low" and "R-ASK" not in data["rules"]
    assert data["dep"]["gate"] == "warn" and data["dep"]["cooldown_days"] == 1
    cfg = load_config(out)
    # R034: the guard's own files and the agent's permission settings wait for a click at every level
    low_click = ("tools/guard/**", ".claude/settings*.json", ".claude/hooks/**", ".rekha/**")
    assert [(item.rule, item.paths, item.click) for item in cfg.ask] == [("R-GUARDS", low_click, True)]
    assert [(r.rule, r.globs) for r in cfg.generated] == [
        ("R-GEN", ("frontend/src/shared/api/**",)),
        ("R-NEVER-1", ("data/prices/**",)),
    ]


def test_merge_rule_only_when_a_person_merges(tmp_path):
    out = rendered(tmp_path, C2="agent")
    assert "R-MERGE" not in config_toml(out)["rules"] and not load_config(out).merge.enabled


def test_path_and_ask_nevers_reach_the_config(tmp_path):
    nevers = [
        {
            "id": "R-NEVER-1",
            "text": "Never edit signed contracts",
            "capability": "immutable-path",
            "params": {"glob": "contracts/**"},
        },
        {
            "id": "R-NEVER-2",
            "text": "Never hand-edit the price export",
            "capability": "generated-path",
            "params": {"glob": 'exports/"prices".csv'},
        },
        {
            "id": "R-NEVER-3",
            "text": "Never change pricing without me",
            "capability": "ask-gate",
            "params": {"paths": ["config/pricing.toml"], "commands": ["make deploy"]},
        },
    ]
    out = rendered(tmp_path, nevers=nevers)
    cfg = load_config(out)
    assert [(r.rule, r.globs) for r in cfg.immutable][-1] == ("R-NEVER-1", ("contracts/**",))
    assert [(r.rule, r.globs) for r in cfg.generated][-1] == ("R-NEVER-2", ('exports/"prices".csv',))
    assert [(a.rule, a.paths, a.commands) for a in cfg.ask][-1] == (
        "R-NEVER-3",
        ("config/pricing.toml",),
        ("make deploy",),
    )
    json.dumps(config_toml(out))  # plain data


def test_the_projects_repository_reaches_the_config(tmp_path):
    """R054: identities.repository, written by `rekha identities`, is what push.py checks every push URL
    against; until then it is empty and push.py refuses."""
    out = rendered(tmp_path)
    assert config_toml(out)["repository"] == "" and load_config(out).repository == ""
    data = load("full-high.json")
    data["pack"] = "pack-mini"
    data["identities"] = {"repository": "github.com/example/shop"}
    profile = write_json(tmp_path / "with-identities" / "profile.json", data)
    out = tmp_path / "with-identities" / "out"
    render(profile, out, rekha_root=FIXTURES)
    (out / "tools/guard/stack.toml").write_text(to_toml(stack_data()))
    assert config_toml(out)["repository"] == "github.com/example/shop"
    assert load_config(out).repository == "github.com/example/shop"


# R064: the files a database client or a hosting CLI keeps its login in (each tool's documented path)
LOGIN_FILES = [
    "~/.pgpass",  # libpq's password file
    "~/.pg_service.conf",  # libpq's connection service file
    "~/.netrc.gpg",  # heroku, beside ~/.netrc
    "~/.railway/config.json",
    "~/.fly/config.yml",
    "~/.render/cli.yaml",
    "~/.supabase/access-token",
    "~/Library/Application Support/com.vercel.cli/auth.json",  # vercel on macOS
    "~/.local/share/com.vercel.cli/auth.json",  # vercel on Linux
    "~/.now/auth.json",  # vercel's older folder
]


def test_the_secrets_list_holds_database_and_hosting_logins(tmp_path, capsys):
    out = rendered(tmp_path)
    for rel in LOGIN_FILES:
        for tool, tool_input in (
            ("Read", {"file_path": rel}),
            ("Bash", {"command": f"cat {rel.replace(' ', chr(92) + ' ')}"}),
        ):
            data = {"session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": tool_input}
            data["cwd"] = str(out)
            assert hook.main("pre-tool-use", json.dumps(data), out) == 2, (tool, rel)
            assert "R-SECRETS broken in" in capsys.readouterr().err
    other = {"file_path": "~/notes/pgpass-howto.md"}
    data = {
        "session_id": "s1",
        "hook_event_name": "PreToolUse",
        "tool_name": "Read",
        "cwd": str(out),
        "tool_input": other,
    }
    assert hook.main("pre-tool-use", json.dumps(data), out) == 0


# --- a repository where GitHub's checks don't run (R086) ----------------------------------------------------------

OWNER = {"owner_github_login": "shop-owner", "owner_github_id": 4242, "repository": "github.com/example/shop"}


def with_identities(tmp_path: Path, identities: dict, **answers) -> Path:
    data = load("full-high.json") | {"pack": "pack-mini", "identities": identities}
    data["answers"].update(answers)
    out = tmp_path / "out"
    render(write_json(tmp_path / "profile.json", data), out, rekha_root=FIXTURES)
    (out / "tools/guard/stack.toml").write_text(to_toml(stack_data()))
    return out


def test_the_guard_knows_when_githubs_checks_dont_run_and_who_merges_then(tmp_path):
    for c2 in ("person", "agent", "agent-low-risk"):
        out = with_identities(tmp_path / c2, OWNER | {"github_checks": False}, C2=c2)
        assert config_toml(out)["merge"]["github_checks"] is False
        cfg = load_config(out)
        assert cfg.merge.github_checks is False and cfg.merge.enabled, c2
        assert cfg.merge.agents == ("" if c2 == "person" else c2)


def test_a_profile_that_doesnt_say_so_renders_as_before(tmp_path):
    out = with_identities(tmp_path, OWNER | {"agent_github_login": "shop-agent"}, C2="agent")
    assert config_toml(out)["merge"] == {"required_checks": ["verify", "e2e"]}
    cfg = load_config(out)
    assert cfg.merge.github_checks is True and not cfg.merge.enabled and cfg.merge.agents == ""

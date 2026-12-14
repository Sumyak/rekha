# ruff: noqa: E501
"""Plan 03 T6: the UI rules. R-NAV, R-ROLES, R-A11Y (level L), R-TOKENS and R-STATES (level M).

Static tests render fixture profiles and run the pure-Python parts of the checks (the screen map, the
roles, the API's auth). The sample tests run the whole of them in installed repos, where Node and the
frontend's packages exist: the clean trees, the planted tests, the bypass sweep and the scaffolds."""

from __future__ import annotations

import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from tests.checks.helpers import copy_of, planted_test, planting, pytest_in, run_checks
from tests.pack.conftest import render_variant

CAPABILITY = {
    "R-NAV": "nav-map",
    "R-ROLES": "nav-map",
    "R-A11Y": "a11y",
    "R-TOKENS": "design-tokens",
    "R-STATES": "ui-states",
}
RULES = {"full-high": list(CAPABILITY), "min-low": ["R-NAV", "R-ROLES", "R-A11Y"]}  # M-level rules: absent at Low
NAV = "frontend/src/app/nav.ts"


def slug(rule: str) -> str:
    return rule.lower().replace("-", "_")


def instances(repo: Path, capability: str) -> list[dict]:
    path = repo / f"tools/checks/{capability.replace('-', '_')}.toml"
    return tomllib.loads(path.read_text())["instance"] if path.is_file() else []


def broken(done, rule: str) -> list[str]:
    prefix = f"{rule} broken in "
    return [line[len(prefix) :].split(": ", 1)[0] for line in done.stdout.splitlines() if line.startswith(prefix)]


def nav_with(repo: Path, edit) -> subprocess.CompletedProcess[str]:
    """Run the nav-map check on a copy of nav.ts changed by `edit(text) -> text`, then put it back."""
    path = repo / NAV
    keep = path.read_text()
    try:
        path.write_text(edit(keep))
        return run_checks(repo, "nav-map")
    finally:
        path.write_text(keep)


# --- the data files and the planted tests --------------------------------------------------------------------


@pytest.mark.parametrize("profile", ["full-high", "min-low"])
def test_each_rule_has_its_instance_and_its_planted_test(rendered, profile):
    repo = rendered(profile)
    for rule, capability in CAPABILITY.items():
        mine = [i for i in instances(repo, capability) if i["rule"] == rule]
        planted = repo / f"backend/tests/rules/planted/{slug(rule)}.py"
        if rule in RULES[profile]:
            assert mine and all(i["fix"] and i["message"] for i in mine), rule
            assert planted.read_text() == planted_test(capability, rule), rule
        else:
            assert not mine and not planted.exists(), rule


def test_r_tokens_and_r_states_are_absent_at_low_and_r_a11y_is_not(rendered):
    repo = rendered("min-low")
    assert not (repo / "tools/checks/design_tokens.toml").exists()
    assert not (repo / "tools/checks/ui_states.toml").exists()
    assert not (repo / "frontend/src/app/states.test.tsx").exists()
    assert (repo / "tools/checks/a11y.toml").is_file() and (repo / "frontend/e2e/rules/a11y.spec.ts").is_file()
    text = (repo / "docs/rules.md").read_text()
    assert "### R-A11Y:" in text and "### R-TOKENS:" not in text and "### R-STATES:" not in text


def test_a11y_tags_follow_f3(tmp_path, rendered):
    [aa] = instances(rendered("full-high"), "a11y")
    assert (aa["level"], aa["tags"]) == ("aa", ["wcag2a", "wcag2aa"])
    repo = render_variant(tmp_path, "basic", lambda d: d["answers"].update(F3="basic"), profile="full-high")
    [basic] = instances(repo, "a11y")
    assert (basic["level"], basic["tags"]) == ("basic", ["wcag2a"])
    assert '.withTags(["wcag2a"])' in (repo / "frontend/e2e/rules/a11y.spec.ts").read_text()


def test_one_menu_snapshot_per_role(rendered):
    repo = rendered("full-high")
    roles = sorted(json.loads((repo / "backend/modules/accounts/role_screens.json").read_text()))
    shots = sorted(p.name for p in (repo / "frontend/e2e/rules/__snapshots__").glob("menu.*.aria.yml"))
    assert shots == [f"menu.{r}.aria.yml" for r in roles] and len(roles) >= 2


# --- R-NAV and R-ROLES, in a rendered tree (pure Python) -------------------------------------------------------


def test_the_nav_map_checks_are_clean_on_a_fresh_render(repo):
    done = run_checks(repo, "nav-map")
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize(
    ("name", "edit", "words"),
    [
        (
            "a screen with no route",
            lambda t: t.replace(
                "// screens:end",
                '{ id: "ghost", label: "Ghost", to: "/ghost", roles: ["staff"], states: ["empty"] },\n  // screens:end',
            ),
            "ghost",
        ),
        ("a duplicate id", lambda t: t.replace('id: "staff-home"', 'id: "owner-home"'), "owner-home"),
        ("a screen nobody may open", lambda t: t.replace('roles: ["staff"],', "roles: [],", 1), "no role"),
    ],
)
def test_r_nav_catches_a_map_that_drifted(rendered, tmp_path, name, edit, words):
    repo = copy_of(rendered("full-high"), tmp_path)
    done = nav_with(repo, edit)
    assert done.returncode == 1 and (broken(done, "R-NAV") or broken(done, "R-ROLES")), name + done.stdout + done.stderr
    assert words in done.stdout and "Fix:" in done.stdout


def test_server_and_menu_disagreeing_fails_r_roles(rendered, tmp_path):
    repo = copy_of(rendered("full-high"), tmp_path)
    path = repo / "backend/modules/accounts/role_screens.json"
    data = json.loads(path.read_text())
    role = sorted(data)[0]
    data[role] = data[role][:-1]
    path.write_text(json.dumps(data, indent=2) + "\n")
    done = run_checks(repo, "nav-map")
    assert done.returncode == 1 and "R-ROLES broken in" in done.stdout, done.stdout + done.stderr
    assert "disagree" in done.stdout and "Fix:" in done.stdout


def test_an_edited_menu_snapshot_fails_r_roles(rendered, tmp_path):
    repo = copy_of(rendered("full-high"), tmp_path)
    shot = next((repo / "frontend/e2e/rules/__snapshots__").glob("menu.*.aria.yml"))
    shot.write_text(shot.read_text().replace("Home", "Homepage", 1))
    done = run_checks(repo, "nav-map")
    assert done.returncode == 1 and broken(done, "R-ROLES"), done.stdout + done.stderr


@pytest.mark.parametrize(
    ("text", "words"),
    [
        ("from ninja import NinjaAPI\napi = NinjaAPI(auth=None)\n", "NinjaAPI"),
        ("from ninja import Router\nr = Router(auth=None)\n", "auth"),
        ("from ninja import Router as R\nr = R(auth=None)\n", "auth"),
        (
            "from ninja import Router\nr = Router()\n@r.get('/x', auth=lambda request: True)\ndef x(request):\n    return 1\n",
            "auth",
        ),
        (
            "from ninja import Router\nr = Router()\n@r.get('/x', auth=require_screen('nope'))\ndef x(request):\n    return 1\n",
            "nope",
        ),
        ("from ninja import Router\nr = Router()\n@r.get('/x', auth=None)\ndef x(request):\n    return 1\n", "auth"),
        ("from django.urls import path\nurlpatterns = [path('open/', lambda r: None)]\n", "path"),
    ],
)
def test_r_roles_catches_an_api_opened_up(rendered, tmp_path, text, words):
    repo = copy_of(rendered("full-high"), tmp_path)
    file = "backend/modules/orders/urls.py" if "urlpatterns" in text else "backend/modules/orders/zz_open.py"
    with planting(repo, {file: text}) as files:
        done = run_checks(repo, "nav-map", *files)
    assert done.returncode == 1 and broken(done, "R-ROLES"), (text, done.stdout + done.stderr)
    assert "Fix:" in done.stdout


# --- in installed repos (the sample tests) ----------------------------------------------------------------------

BYPASS = [
    # (capability, rule, files, the words the message must hold, or None when nothing may be reported)
    (
        "design-tokens",
        "R-TOKENS",
        {
            "frontend/src/features/zz/a.tsx": 'export const A = () => <div className={cn("flex", on && "p-[13px]")}>x</div>;'
        },
        "arbitrary",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": "const c = `bg-[#fff] ${x}`;\nexport default c;"},
        "arbitrary",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": 'export const k = { "p-[13px]": true };'},
        "arbitrary",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <div className="[&_p]:mt-[7px]">x</div>;'},
        "arbitrary",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <div className="min-[640px]:flex">x</div>;'},
        "breakpoint",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <div className="[color:red]">x</div>;'},
        "arbitrary CSS property",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <div className="bg-(--nope)">x</div>;'},
        "variable",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {
            "frontend/src/features/zz/a.tsx": 'export const A = () => <div className="bg-(--color-ink) text-[var(--color-ink)]">x</div>;'
        },
        None,
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {
            "frontend/src/features/zz/a.tsx": 'export const A = () => <div className="aria-[current=page]:bg-accent data-[state=open]:p-4">x</div>;'
        },
        None,
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {
            "frontend/src/features/zz/a.tsx": 'export const A = () => <svg><path d="M0" stroke="black" fill="#123456" /></svg>;'
        },
        "raw colour",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {
            "frontend/src/features/zz/a.tsx": 'import React from "react";\nexport const A = () => React.createElement("button", null, "x");'
        },
        "createElement",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": "export const A = () => <input />;"},
        "raw `<input>`",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": "export const A = () => <table />;"},
        "raw `<table>`",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {
            "frontend/src/features/zz/a.tsx": 'export const A = () => <div dangerouslySetInnerHTML={{ __html: "<button>x</button>" }} />;'
        },
        "dangerouslySetInnerHTML",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.ts": 'export function f(el: HTMLElement) { el.style.color = "red"; }'},
        ".style",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": 'import styled from "styled-components";\nexport const B = styled.div``;'},
        "second way",
    ),
    ("design-tokens", "R-TOKENS", {"frontend/src/features/zz/a.css": ".a { background: tomato; }"}, "named colour"),
    ("design-tokens", "R-TOKENS", {"frontend/src/features/zz/a.css": ".a { @apply p-[13px]; }"}, "arbitrary"),
    ("design-tokens", "R-TOKENS", {"frontend/src/features/zz/a.css": ".a { margin: 13px; }"}, "raw length"),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.css": "@theme { --color-x: red; }"},
        "outside theme.css",
    ),
    ("design-tokens", "R-TOKENS", {"frontend/tailwind.config.js": "export default {};"}, "Tailwind config"),
    (
        "design-tokens",
        "R-TOKENS",
        {
            "frontend/src/features/zz/a.tsx": 'export const A = () => <p className="rounded-2xl font-serif shadow-md">x</p>;'
        },
        "corner radius",
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <a href="#add" className="p-4">x</a>;'},
        None,
    ),
    (
        "design-tokens",
        "R-TOKENS",
        {"frontend/src/features/zz/a.jsx": "export const A = () => <div style={{margin: 1}}>x</div>;"},
        "inline",
    ),
    # a11y
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": "export const A = () => <button onClick={f}><X /></button>;"},
        "no text or label",
    ),
    (
        "a11y",
        "R-A11Y",
        {
            "frontend/src/features/zz/a.tsx": 'export const A = () => <button onClick={f}><X aria-hidden="true" /> Save</button>;'
        },
        None,
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <Link to="/x"><Icon /></Link>;'},
        "no text or label",
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <a href="/x"></a>;'},
        "no text or label",
    ),
    ("a11y", "R-A11Y", {"frontend/src/features/zz/a.tsx": 'export const A = () => <input type="text" />;'}, "no label"),
    ("a11y", "R-A11Y", {"frontend/src/features/zz/a.tsx": "export const A = () => <Input />;"}, "no label"),
    ("a11y", "R-A11Y", {"frontend/src/features/zz/a.tsx": 'export const A = () => <Input aria-label="Name" />;'}, None),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <span role="button" onClick={f}>x</span>;'},
        "can't take focus",
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": "export const A = () => <button tabIndex={3}>x</button>;"},
        "tabIndex",
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <button aria-hidden="true">x</button>;'},
        "aria-hidden",
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <a href="/x" className="h-8 flex">x</a>;'},
        "under 44px",
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <button className="size-6">x</button>;'},
        "under 44px",
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <Button className="!min-h-0">x</Button>;'},
        "under 44px",
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <Button className="h-8">x</Button>;'},
        None,
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <a className="focus:outline-none" href="/x">x</a>;'},
        "focus outline",
    ),
    (
        "a11y",
        "R-A11Y",
        {
            "frontend/src/features/zz/a.tsx": 'export const A = () => <a className="focus:outline-none focus-visible:ring-2" href="/x">x</a>;'
        },
        None,
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <div className="animate-spin" />;'},
        "motion-safe",
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <div className="motion-safe:animate-spin" />;'},
        None,
    ),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'const base = "outline-none animate-pulse";\nexport default base;'},
        "focus outline",
    ),
    ("a11y", "R-A11Y", {"frontend/src/features/zz/a.tsx": 'export const A = () => <iframe src="/x" />;'}, "title"),
    (
        "a11y",
        "R-A11Y",
        {"frontend/src/features/zz/a.tsx": 'export const A = () => <video autoPlay src="/x" />;'},
        "autoPlay",
    ),
    # states
    (
        "ui-states",
        "R-STATES",
        {
            "frontend/src/app/routes/zz.tsx": 'import { createFileRoute } from "@tanstack/react-router";\nexport const Route = createFileRoute("/zz")({ component: () => null, loader: () => fetch("/api/x") });'
        },
        "route loader",
    ),
    (
        "ui-states",
        "R-STATES",
        {
            "frontend/src/app/routes/zz.tsx": 'import { createFileRoute } from "@tanstack/react-router";\nimport axios from "axios";\nexport const Route = createFileRoute("/zz")({ component: () => { void axios.get("/x"); return null; } });'
        },
        "axios",
    ),
    (
        "ui-states",
        "R-STATES",
        {
            "frontend/src/app/routes/zz.tsx": 'import { createFileRoute } from "@tanstack/react-router";\nimport { getThings } from "../../shared/api/sdk.gen";\nexport const Route = createFileRoute("/zz")({ component: () => { void getThings(); return null; } });'
        },
        "API client",
    ),
]


@pytest.mark.sample
@pytest.mark.parametrize("profile", ["full-high", "min-low"])
def test_clean_trees_break_none_of_the_ui_rules(installed, profile):
    repo = installed(profile)
    for capability in sorted(set(CAPABILITY[r] for r in RULES[profile])) + ["empty"]:
        done = run_checks(repo, capability)
        assert done.returncode == 0, (capability, done.stdout + done.stderr)


@pytest.mark.sample
@pytest.mark.parametrize(
    ("profile", "rule"),
    [("full-high", r) for r in CAPABILITY] + [("min-low", r) for r in ("R-NAV", "R-ROLES", "R-A11Y")],
)
def test_planted_violation_is_caught(installed, profile, rule):
    repo = installed(profile)
    done = pytest_in(repo, f"backend/tests/rules/planted/{slug(rule)}.py")
    assert done.returncode == 0 and "1 passed" in done.stdout, done.stdout[-3000:] + done.stderr[-3000:]
    assert not [p for p in repo.rglob("*planted_r_*") if "node_modules" not in p.parts and ".venv" not in p.parts]


@pytest.mark.sample
@pytest.mark.parametrize(("capability", "rule", "files", "words"), BYPASS)
def test_ui_bypass_sweep(installed, capability, rule, files, words):
    repo = installed("full-high")
    with planting(repo, files) as paths:
        done = run_checks(repo, capability, "--rule", rule, *paths)
    if words is None:
        assert done.returncode == 0, done.stdout + done.stderr
    else:
        assert done.returncode == 1 and f"{rule} broken in" in done.stdout, done.stdout + done.stderr
        assert words in done.stdout and "Fix:" in done.stdout, done.stdout


@pytest.mark.sample
@pytest.mark.parametrize(("profile", "roles"), [("full-high", "owner,staff"), ("min-low", "staff")])
def test_the_scaffolds_write_what_the_ui_rules_accept(installed, tmp_path, profile, roles):
    repo = copy_of(installed(profile), tmp_path)
    (repo / "frontend/node_modules").symlink_to(installed(profile) / "frontend/node_modules")
    for cmd in (
        ["tools/scaffold/new_module.py", "billing"],
        ["tools/scaffold/new_screen.py", "invoices", "--roles", roles],
        ["tools/scaffold/new_feature.py", "billing", "send_invoice"],
    ):
        done = subprocess.run([sys.executable, *cmd], cwd=repo, text=True, capture_output=True)
        assert done.returncode == 0 or "route tree wasn't rewritten" in done.stderr, done.stdout + done.stderr
    for capability in sorted(set(CAPABILITY[r] for r in RULES[profile])):
        done = run_checks(repo, capability)
        assert done.returncode == 0, (capability, done.stdout + done.stderr)

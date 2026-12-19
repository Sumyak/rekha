#!/usr/bin/env python3
"""GitHub's own protection of main (section 05's server-side layer):

    python3 tools/guard/wrappers/protect.py --check [--json]
    python3 tools/guard/wrappers/protect.py --apply

The items:
- `pr-required`: changes reach main only through a pull request;
- `<check>-required`, one per check in tools/guard/config.toml [merge] required_checks (`verify` and
  `e2e`, spec 05 moment 6): the check must pass, and it counts only from the GitHub Actions app, so a
  commit status or another app's check with the same name can't stand in for it;
- High, `approvals-required` (R061): the `rekha/approvals` status the approvals workflow posts, from the
  GitHub Actions app only, so a decision that grants an ask-first action waits for the owner's comment
  on the pull request (guard/approvals.py). The agent's account can post a status by hand; it can't post
  one as that app;
- `no-force-push`: nobody force-pushes main;
- Medium and up, `up-to-date-branch` (R047): a pull request merges only when its branch holds main's
  latest commit, so its checks ran on what main will be. Without it two changes can each pass CI and
  break main together. Low leaves it off. (GitHub's merge queue does this without the re-run by hand;
  it is the v0.1 follow-up.)
- Medium and up, `code-owner-review`: the code owners (CODEOWNERS: the guard's own files, the workflow
  and the decisions) approve changes to their files; and `codeowners-valid`: GitHub reads CODEOWNERS
  without errors (a line it can't read protects nothing; no CODEOWNERS file is `off`);
- at every C2, `no-direct-push` (R055): an update ruleset on main whose bypass works on pull requests
  only, so nobody, an admin included, pushes straight to main. Its bypass list is the admin role (the
  owner), and the write role (the agent's) when an agent merges (no R-MERGE);
- at every C2, `agent-not-admin` (R055): the agent's account doesn't hold admin rights (`off` is a
  failure: every admin's way past the protections would be the agent's too);
- with R-MERGE (agents never merge), also `review-by-other`: an approving review, which GitHub never
  takes from the pull request's author, and `owner-only-updates`: the update ruleset lets only the
  owner (the repo's admin role) update main.

`enforce_admins` stays false at every level (R055): a solo owner can't approve their own pull request
and needs a way out when CI is broken. So branch protection doesn't hold admins; the update ruleset
stops their direct pushes, and `--check` says what an admin can still do.

`--check` reports each item as `on`, `off`, `not-available-on-plan` (GitHub answered 403 "Upgrade to
GitHub Pro or make this repository public") or `unknown` (gh couldn't say: no GitHub remote, no gh, no
login, or no admin rights to read it), then each CODEOWNERS error GitHub reports, then what admins
can do. `--json` prints `{"schema_version": 1, "github": bool, "branch": "main", "items": {item:
state}, "admin-bypass": [sentence], "admins": {"count": int | null, "says": sentence}}` for `health`,
plus `"codeowners_errors": [{path, line, kind, message}]` from Medium up. `admin-bypass` is one
sentence per protection (the update ruleset, required approvals, required checks), built from what
GitHub reports, never from what --apply meant to set;
`admins` counts the accounts with admin rights and says "admins can update main" when there is more
than one (the admin role stands for the owner only while the owner is its one member).
`--apply` prints every call first, then makes them; it refuses inside an agent session and unless gh
is logged in as the owner named in .rekha/profile.json. Every use is logged (section 07).
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

if __name__ == "__main__" and not __package__:  # run as a file: make `guard` importable, not its files
    _HERE = Path(__file__).resolve().parent
    if sys.path and Path(sys.path[0] or ".").resolve() == _HERE:
        sys.path.pop(0)
    sys.path.append(str(_HERE.parents[1]))
    from guard import newer_python

    newer_python.ensure(__file__)  # `python3` may be older than the guard needs

from guard.config import Config  # noqa: E402
from guard.wrappers._common import (  # noqa: E402
    AGENT_ENV,
    REKHA_IDENTITIES,
    Parser,
    Refused,
    Runner,
    Use,
    call,
    config,
    git,
    identities,
    json_out,
    refuse,
)

TIMEOUT_S = 30
PLAN = "not-available-on-plan"
NOT_ENFORCED = (
    f"{PLAN}. The pre-push hook, the checks on each pull request and the nightly run still run, but GitHub won't "
    "stop a merge while they are red"
)
ADMIN_ROLE = 5  # the repository admin role's id in a ruleset's bypass list (facts G3)
WRITE_ROLE = 4  # the repository write role's id: the agent's account, when an agent merges (facts G3)
ACTIONS_APP = 15368  # the GitHub Actions app's id (facts G4): required checks are pinned to it
CODE_OWNER_LEVELS = ("medium", "high")
UP_TO_DATE_LEVELS = ("medium", "high")  # R047: branches up to date before merging
APPROVALS = "rekha/approvals"  # the approvals workflow's status (R059), required at High (R061)
APPROVALS_LEVELS = ("high",)
MAX_ERRORS = 50
RULESET_NAME = "rekha: main changes only through pull requests"
OLD_RULESET_NAMES = ("rekha: only the owner updates main",)  # before R055: --apply changes it in place
ADMINS = "repos/{owner}/{repo}/collaborators?permission=admin&per_page=100"
GITHUB = re.compile(r"^(?:https://(?:[^@/]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)", re.IGNORECASE)
MAX_RULESETS = 20

PARSER = Parser("protect.py", "Check or apply GitHub's protection of main.")
MODE = PARSER.add_mutually_exclusive_group(required=True)
MODE.add_argument("--check", action="store_true", help="report each protection item")
MODE.add_argument("--apply", action="store_true", help="switch the items on (the owner only)")
PARSER.add_argument("--json", action="store_true", help="with --check: print JSON for health")

View = dict[str, Any] | list[Any] | str | None  # the data, PLAN, or None when unknown


@dataclass(frozen=True)
class Answer:
    status: int | None  # None: gh couldn't run or didn't say
    data: Any
    message: str

    @property
    def upgrade(self) -> bool:
        return self.status == 403 and "upgrade" in self.message.lower()


def api(run: Runner, root: Path, endpoint: str) -> Answer:
    """`gh api --include <endpoint>`: the HTTP status from the first line (or gh's "(HTTP 403)"), the
    JSON body, and GitHub's message."""
    try:
        result = call(run, ["gh", "api", "--include", endpoint], cwd=root, timeout=TIMEOUT_S)
    except Refused as e:
        return Answer(None, None, e.message)
    out, err = result.stdout or "", result.stderr or ""
    status: int | None = None
    body = out
    if out.startswith("HTTP/"):
        first, _, rest = out.partition("\n")
        m = re.match(r"HTTP/\S+\s+([0-9]{3})", first)
        status = int(m.group(1)) if m else None
        gap = re.search(r"\r?\n\r?\n", rest)
        body = rest[gap.end() :] if gap else ""
    if status is None:
        m = re.search(r"\(HTTP ([0-9]{3})\)", err)
        status = int(m.group(1)) if m else (200 if result.returncode == 0 else None)
    data = json_out(body)
    message = data.get("message", "") if isinstance(data, dict) else ""
    return Answer(status, data, f"{message} {err}")


def _view(answer: Answer, want: type) -> View:
    if answer.status == 200 and isinstance(answer.data, want):
        return answer.data
    if answer.status == 404:
        return want()
    if answer.upgrade:
        return PLAN
    return None


def _state(*views: bool | str | None) -> str:
    if True in views:
        return "on"
    if None in views:
        return "unknown"
    if PLAN in views:
        return PLAN
    return "off"


def _each(view: View, test: Callable[[Any], bool | None]) -> bool | str | None:
    if view is None or isinstance(view, str):
        return view
    return test(view)


def _rules(rules: list[Any], kind: str) -> list[dict[str, Any]]:
    return [r for r in rules if isinstance(r, dict) and r.get("type") == kind]


def _params(rule: dict[str, Any]) -> dict[str, Any]:
    params = rule.get("parameters")
    return params if isinstance(params, dict) else {}


def _reviews(classic: dict[str, Any]) -> dict[str, Any]:
    reviews = classic.get("required_pull_request_reviews")
    return reviews if isinstance(reviews, dict) else {}


def _pinned(item: object, check: str, key: str) -> bool:
    return isinstance(item, dict) and item.get("context") == check and item.get(key) == ACTIONS_APP


def _classic_checks(classic: dict[str, Any], check: str) -> bool:
    """`checks` names the check with the GitHub Actions app (facts G6). A name in `contexts` alone, or
    with any other app, can be posted by anyone who can write a commit status."""
    required = classic.get("required_status_checks")
    checks = required.get("checks") if isinstance(required, dict) else None
    return isinstance(checks, list) and any(_pinned(c, check, "app_id") for c in checks)


def _rule_checks(rules: list[Any], check: str) -> bool:
    for rule in _rules(rules, "required_status_checks"):
        listed = _params(rule).get("required_status_checks")
        if isinstance(listed, list) and any(_pinned(c, check, "integration_id") for c in listed):
            return True
    return False


def _classic_strict(classic: dict[str, Any]) -> bool:
    required = classic.get("required_status_checks")
    return isinstance(required, dict) and required.get("strict") is True


def _rule_strict(rules: list[Any]) -> bool:
    return any(
        _params(rule).get("strict_required_status_checks_policy") is True
        for rule in _rules(rules, "required_status_checks")
    )


def _clean(value: object, limit: int = 200) -> str:
    return re.sub(r"[\x00-\x1f\x7f]", " ", str(value))[:limit]


def codeowners_valid(run: Runner, root: Path, errors: list[dict[str, Any]]) -> str:
    """GitHub's own reading of CODEOWNERS (facts G5): `on` with no errors; `off` with errors (added to
    `errors`) or no CODEOWNERS file (404)."""
    answer = api(run, root, "repos/{owner}/{repo}/codeowners/errors")
    if answer.status == 404:
        return "off"
    if answer.upgrade:
        return PLAN
    found = answer.data.get("errors") if isinstance(answer.data, dict) else None
    if answer.status != 200 or not isinstance(found, list):
        return "unknown"
    for e in found[:MAX_ERRORS]:
        if isinstance(e, dict):
            line = e.get("line")
            errors.append(
                {
                    "path": _clean(e.get("path", "CODEOWNERS")),
                    "line": line if isinstance(line, int) and not isinstance(line, bool) else 0,
                    "kind": _clean(e.get("kind", "")),
                    "message": _clean(e.get("message", "")),
                }
            )
    return "off" if found else "on"


def _count(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _owner_only(actor: object, owner_id: object) -> bool:
    if not isinstance(actor, dict):
        return False
    kind, actor_id = actor.get("actor_type"), actor.get("actor_id")
    if kind == "RepositoryRole":
        return actor_id == ADMIN_ROLE
    if kind == "User":
        return owner_id is not None and actor_id == owner_id
    return kind == "OrganizationAdmin"


def _targets_main(ruleset: dict[str, Any], branch: str) -> bool:
    conditions = ruleset.get("conditions")
    ref_name = conditions.get("ref_name") if isinstance(conditions, dict) else None
    include = ref_name.get("include") if isinstance(ref_name, dict) else None
    return isinstance(include, list) and bool({f"refs/heads/{branch}", "~DEFAULT_BRANCH", "~ALL"} & set(include))


Updates = tuple[list[dict[str, Any]], bool]  # the active update rulesets on main read; any unreadable


def update_rulesets(run: Runner, root: Path, rules: list[Any], branch: str) -> Updates | None:
    """The active rulesets with an `update` rule on main, and whether any couldn't be read; None when
    the rule's rulesets can't be listed."""
    updates = _rules(rules, "update")
    if not updates:
        return [], False
    ids = [r["ruleset_id"] for r in updates if isinstance(r.get("ruleset_id"), int)]
    from_list = not ids
    if from_list:
        listed = api(run, root, "repos/{owner}/{repo}/rulesets")
        if listed.status != 200 or not isinstance(listed.data, list):
            return None
        ids = [r["id"] for r in listed.data if isinstance(r, dict) and isinstance(r.get("id"), int)]
    found: list[dict[str, Any]] = []
    unknown = False
    for ruleset_id in dict.fromkeys(ids[:MAX_RULESETS]):
        detail = api(run, root, f"repos/{{owner}}/{{repo}}/rulesets/{ruleset_id}")
        ruleset = detail.data
        if detail.status != 200 or not isinstance(ruleset, dict):
            unknown = True
            continue
        if (
            ruleset.get("enforcement") == "active"
            and _rules(ruleset.get("rules") or [], "update")
            and (not from_list or _targets_main(ruleset, branch))
        ):
            found.append(ruleset)
    return found, unknown


def _judge(updates: Updates | View, test: Callable[[dict[str, Any]], bool | None]) -> bool | str | None:
    """True when any update ruleset passes `test`; None when none does and one couldn't be read."""
    if not isinstance(updates, tuple):
        return updates if isinstance(updates, str) else None
    found, unknown = updates
    answers = [test(r) for r in found]
    if True in answers:
        return True
    return None if unknown or None in answers else False


def _owner_only_ruleset(owner_id: object) -> Callable[[dict[str, Any]], bool]:
    def test(ruleset: dict[str, Any]) -> bool:
        actors = ruleset.get("bypass_actors")
        return isinstance(actors, list) and bool(actors) and all(_owner_only(a, owner_id) for a in actors)

    return test


def _pull_requests_only(ruleset: dict[str, Any]) -> bool | None:
    """Every bypass on this ruleset works through a pull request only, so nobody pushes past it
    (None: GitHub left the list out, as it does for a reader without admin rights)."""
    actors = ruleset.get("bypass_actors")
    if not isinstance(actors, list):
        return None
    return all(isinstance(a, dict) and a.get("bypass_mode") == "pull_request" for a in actors)


def _admin_always(ruleset: dict[str, Any]) -> bool:
    actors = ruleset.get("bypass_actors")
    return isinstance(actors, list) and any(
        isinstance(a, dict) and a.get("bypass_mode") != "pull_request" for a in actors
    )


def admins(run: Runner, root: Path) -> list[str] | None:
    """The logins with admin rights on the repo (None when GitHub doesn't say)."""
    answer = api(run, root, ADMINS)
    if answer.status != 200 or not isinstance(answer.data, list):
        return None
    logins = [u.get("login") for u in answer.data if isinstance(u, dict)]
    return [str(login) for login in logins if isinstance(login, str)]


def admins_said(found: list[str] | None, owner: object) -> dict[str, Any]:
    if found is None:
        return {"count": None, "says": "How many accounts hold admin rights couldn't be read."}
    count = len(found)
    is_owner = isinstance(owner, str) and any(login.casefold() == owner.casefold() for login in found)
    if count > 1:
        says = f"{count} accounts hold admin rights, so admins can update main, not only the owner."
    elif count == 1:
        says = (
            "One account holds admin rights: the owner."
            if is_owner
            else "One account holds admin rights, not the owner."
        )
    else:
        says = "No account holds admin rights."
    return {"count": count, "says": says}


def agent_not_admin(found: list[str] | None, agent: object) -> str:
    if found is None or not isinstance(agent, str) or not agent:
        return "unknown"
    return "off" if any(login.casefold() == agent.casefold() for login in found) else "on"


def _held(classic: dict[str, Any]) -> bool:
    enforce = classic.get("enforce_admins")
    return isinstance(enforce, dict) and enforce.get("enabled") is True


def _direct_push(classic: View, updates: Updates | View) -> str:
    blocked = _judge(updates, _pull_requests_only)
    if blocked is True:
        return "An admin can't push to main directly: the update ruleset lets admins through on pull requests only."
    if updates is None or blocked is None:
        return "The rulesets on main: unread (gh couldn't read them), so whether an admin can push directly is unknown."
    if isinstance(updates, str):
        return "Rulesets aren't available on this plan, so an admin can push to main directly."
    if _judge(updates, _admin_always) is True:
        return (
            "An admin can push to main directly: the update ruleset's admin bypass is always, not pull requests only."
        )
    if isinstance(classic, dict) and classic and _held(classic):
        return "No update ruleset on main, but branch protection holds admins, so an admin needs a pull request too."
    return "No update ruleset on main, so an admin can push to main directly."


def _required(
    what: str,
    classic: View,
    rules: View,
    in_classic: Callable[[dict[str, Any]], bool],
    in_rules: Callable[[list[Any]], bool],
) -> str:
    """What an admin can do about one required thing (`what`: "an approval", "the required checks")."""
    if classic is None or rules is None:
        return f"Whether {what} holds admins: unread (gh couldn't read main's protection), so it is unknown."
    if isinstance(classic, str) and isinstance(rules, str):
        return f"Branch protection isn't available on this plan, so nothing requires {what}, of admins or anyone."
    by_classic = isinstance(classic, dict) and bool(classic) and in_classic(classic)
    by_rules = isinstance(rules, list) and in_rules(rules)
    if by_classic and isinstance(classic, dict) and _held(classic):
        return f"Branch protection holds admins too: an admin's pull request needs {what} like anyone's."
    if by_classic:
        return f"An admin can merge a pull request without {what}: branch protection doesn't hold admins."
    if by_rules:
        return f"A ruleset requires {what}; it holds admins too unless its bypass list names them."
    return f"Nothing requires {what} on main, of admins or anyone."


def admin_bypass(classic: View, rules: View, updates: Updates | View, cfg: Config) -> list[str]:
    """One sentence per protection on what a repository admin can and can't do, built from what GitHub
    reports (never from what --apply meant to set): the update ruleset, required approvals, required checks."""
    checks = cfg.merge.required_checks
    return [
        _direct_push(classic, updates),
        _required(
            "an approval",
            classic,
            rules,
            lambda c: _count(_reviews(c).get("required_approving_review_count")) >= 1,
            lambda r: any(
                _count(_params(p).get("required_approving_review_count")) >= 1 for p in _rules(r, "pull_request")
            ),
        ),
        _required(
            "the required checks",
            classic,
            rules,
            lambda c: any(_classic_checks(c, name) for name in checks),
            lambda r: any(_rule_checks(r, name) for name in checks),
        ),
    ]


def is_github(run: Runner, root: Path) -> bool:
    remote = git(run, root, "remote", "get-url", "origin")
    return remote.returncode == 0 and bool(GITHUB.match(remote.stdout.strip()))


def required_checks(cfg: Config) -> tuple[str, ...]:
    """The checks main requires: the config's, and at High the approvals status (R061)."""
    return (*cfg.merge.required_checks, *((APPROVALS,) if cfg.level in APPROVALS_LEVELS else ()))


def items(cfg: Config) -> list[str]:
    names = ["pr-required", *(f"{check}-required" for check in cfg.merge.required_checks)]
    if cfg.level in APPROVALS_LEVELS:
        names.append("approvals-required")
    names.append("no-force-push")
    if cfg.level in UP_TO_DATE_LEVELS:
        names.append("up-to-date-branch")
    if cfg.level in CODE_OWNER_LEVELS:
        names += ["code-owner-review", "codeowners-valid"]
    names += ["no-direct-push", "agent-not-admin"]
    return names + (["review-by-other", "owner-only-updates"] if cfg.merge.enabled else [])


def _no_force(classic: dict[str, Any]) -> bool:
    force = classic.get("allow_force_pushes")
    return bool(classic) and isinstance(force, dict) and force.get("enabled") is False


@dataclass
class Seen:
    """What --check found: each item's state, CODEOWNERS errors, and what admins can do (R055)."""

    states: dict[str, str]
    errors: list[dict[str, Any]]
    admin_bypass: list[str]
    admins: dict[str, Any]


def check(run: Runner, root: Path, cfg: Config, branch: str, github: bool) -> Seen:
    names = items(cfg)
    errors: list[dict[str, Any]] = []
    if not github:
        return Seen(
            dict.fromkeys(names, "unknown"),
            errors,
            [],
            {"count": None, "says": "origin isn't a GitHub repository, so there are no GitHub admins to count."},
        )
    classic = _view(api(run, root, f"repos/{{owner}}/{{repo}}/branches/{branch}/protection"), dict)
    rules = _view(api(run, root, f"repos/{{owner}}/{{repo}}/rules/branches/{branch}"), list)
    ids = identities(root)
    owner_id = ids.get("owner_github_id")
    updates = update_rulesets(run, root, rules, branch) if isinstance(rules, list) else rules
    found_admins = admins(run, root)
    states = {
        "pr-required": _state(
            _each(classic, lambda c: "required_pull_request_reviews" in c),
            _each(rules, lambda r: bool(_rules(r, "pull_request"))),
        ),
        **{
            f"{name}-required": _state(
                _each(classic, lambda c, name=name: _classic_checks(c, name)),
                _each(rules, lambda r, name=name: _rule_checks(r, name)),
            )
            for name in cfg.merge.required_checks
        },
        "approvals-required": _state(
            _each(classic, lambda c: _classic_checks(c, APPROVALS)),
            _each(rules, lambda r: _rule_checks(r, APPROVALS)),
        ),
        "no-force-push": _state(
            _each(classic, _no_force),
            _each(rules, lambda r: bool(_rules(r, "non_fast_forward"))),
        ),
        "up-to-date-branch": _state(_each(classic, _classic_strict), _each(rules, _rule_strict)),
        "review-by-other": _state(
            _each(classic, lambda c: _count(_reviews(c).get("required_approving_review_count")) >= 1),
            _each(
                rules,
                lambda r: any(
                    _count(_params(p).get("required_approving_review_count")) >= 1 for p in _rules(r, "pull_request")
                ),
            ),
        ),
        "owner-only-updates": _state(
            _each(classic, lambda c: False),  # branch protection can't name who updates main on a personal repo
            _judge(updates, _owner_only_ruleset(owner_id)),
        ),
        "no-direct-push": _state(_judge(updates, _pull_requests_only)),
        "agent-not-admin": agent_not_admin(found_admins, ids.get("agent_github_login")),
        "code-owner-review": _state(
            _each(classic, lambda c: _reviews(c).get("require_code_owner_reviews") is True),
            _each(
                rules,
                lambda r: any(_params(p).get("require_code_owner_review") is True for p in _rules(r, "pull_request")),
            ),
        ),
    }
    if "codeowners-valid" in names:
        states["codeowners-valid"] = codeowners_valid(run, root, errors)
    return Seen(
        {name: states[name] for name in names},
        errors,
        admin_bypass(classic, rules, updates, cfg),
        admins_said(found_admins, ids.get("owner_github_login")),
    )


def planned_calls(run: Runner, root: Path, cfg: Config, branch: str) -> list[tuple[str, str, dict[str, Any]]]:
    merge_rule = cfg.merge.enabled
    calls: list[tuple[str, str, dict[str, Any]]] = [
        (
            "PUT",
            f"repos/{{owner}}/{{repo}}/branches/{branch}/protection",
            {
                # `checks`, not the closing-down `contexts`: each check from the GitHub Actions app (G6)
                "required_status_checks": {
                    "strict": cfg.level in UP_TO_DATE_LEVELS,  # R047
                    "checks": [{"context": name, "app_id": ACTIONS_APP} for name in required_checks(cfg)],
                },
                "enforce_admins": False,
                "required_pull_request_reviews": {
                    "required_approving_review_count": 1 if merge_rule else 0,
                    "dismiss_stale_reviews": True,
                    "require_code_owner_reviews": cfg.level in CODE_OWNER_LEVELS,
                    "require_last_push_approval": merge_rule,
                },
                "restrictions": None,
                "allow_force_pushes": False,
                "allow_deletions": False,
            },
        )
    ]
    # R055: at every C2, so nobody pushes straight to main; the bypass works on pull requests only
    listed = api(run, root, "repos/{owner}/{repo}/rulesets")
    if listed.status != 200 or not isinstance(listed.data, list):
        if listed.upgrade:
            print(f"rulesets aren't available on this plan ({PLAN}); the {RULESET_NAME!r} ruleset is skipped.")
            return calls
        refuse("gh couldn't list the repo's rulesets", "check gh auth status (as the owner), then run this again")
    names = (RULESET_NAME, *OLD_RULESET_NAMES)
    existing = [r.get("id") for r in listed.data if isinstance(r, dict) and r.get("name") in names]
    bypass = [ADMIN_ROLE] if merge_rule else [ADMIN_ROLE, WRITE_ROLE]  # the agent's role, when it merges
    ruleset = {
        "name": RULESET_NAME,
        "target": "branch",
        "enforcement": "active",
        "conditions": {"ref_name": {"include": [f"refs/heads/{branch}"], "exclude": []}},
        "rules": [{"type": "update", "parameters": {"update_allows_fetch_and_merge": False}}],
        "bypass_actors": [
            {"actor_id": role, "actor_type": "RepositoryRole", "bypass_mode": "pull_request"} for role in bypass
        ],
    }
    if existing and isinstance(existing[0], int):
        calls.append(("PUT", f"repos/{{owner}}/{{repo}}/rulesets/{existing[0]}", ruleset))
    else:
        calls.append(("POST", "repos/{owner}/{repo}/rulesets", ruleset))
    return calls


def apply(run: Runner, root: Path, cfg: Config, branch: str, env: Mapping[str, str]) -> None:
    fix_owner = "run protect.py --apply yourself, as the owner, outside make agent (gh auth switch to your login)"
    if env.get(AGENT_ENV):
        refuse("this is an agent session (make agent), and the agent's identity never changes protection", fix_owner)
    if not cfg.merge.github_checks:
        refuse(
            "GitHub's automatic checks don't run on this repository, and main's protection would wait for them, so "
            "nothing could ever be merged",
            f"merge with `make merge PR=<number>`. When the checks run again: {REKHA_IDENTITIES}; merge that change, "
            "then run this again",
        )
    ids = identities(root)
    agent, owner = ids.get("agent_github_login"), ids.get("owner_github_login")
    if not agent or not owner:
        refuse(
            ".rekha/profile.json doesn't name both GitHub identities (owner_github_login, agent_github_login)",
            f"record them by running {REKHA_IDENTITIES}; then run this again",
        )
    if not is_github(run, root):
        refuse("origin isn't a GitHub repo, so there's no GitHub protection to apply", "add the GitHub remote first")
    who = call(run, ["gh", "api", "user", "--jq", ".login"], cwd=root, timeout=TIMEOUT_S)
    login = who.stdout.strip()
    if who.returncode != 0 or not login:
        refuse("gh couldn't say who is logged in", "log in with gh auth login (as the owner), then run this again")
    if login.casefold() == agent.casefold():
        refuse(f"gh is logged in as the agent identity ({agent}), which never changes protection", fix_owner)
    if login.casefold() != owner.casefold():
        refuse(f"gh is logged in as {login}, not the owner {owner}", fix_owner)

    calls = planned_calls(run, root, cfg, branch)
    print(f"protect.py will make these {len(calls)} call(s) as {login}:")
    for method, endpoint, body in calls:
        print(f"\n{method} {endpoint}\n{json.dumps(body, indent=2)}")
    print()
    failed: list[str] = []
    for method, endpoint, body in calls:
        result = call(
            run,
            ["gh", "api", "--method", method, endpoint, "--input", "-"],
            cwd=root,
            timeout=TIMEOUT_S,
            input=json.dumps(body),
        )
        if result.returncode == 0:
            print(f"{method} {endpoint}: done")
        elif "upgrade" in (result.stderr + result.stdout).lower():
            print(f"{method} {endpoint}: {NOT_ENFORCED}")
        else:
            failed.append(f"{method} {endpoint}")
            print(f"{method} {endpoint}: failed: {result.stderr.strip()[:300]}")
    if failed:
        refuse(
            f"{len(failed)} call(s) failed: {', '.join(failed)}", "fix what gh said, then run protect.py --apply again"
        )
    print("done. Check it with: python3 tools/guard/wrappers/protect.py --check")


def main(
    argv: Sequence[str] | None = None,
    *,
    root: Path | None = None,
    run: Runner = subprocess.run,
    env: Mapping[str, str] | None = None,
) -> int:
    env = os.environ if env is None else env
    with Use("protect", argv, root, env=env) as use:
        args = PARSER.parse_args(use.argv)
        cfg = config(use.root)
        branch = cfg.protected_branches[0]
        if args.apply:
            apply(run, use.root, cfg, branch, env)
            use.result = "applied"
            return 0
        github = is_github(run, use.root)
        seen = check(run, use.root, cfg, branch, github)
        if args.json:
            report: dict[str, Any] = {
                "schema_version": 1,
                "github": github,
                "branch": branch,
                "items": seen.states,
                "admin-bypass": seen.admin_bypass,
                "admins": seen.admins,
            }
            if "codeowners-valid" in seen.states:
                report["codeowners_errors"] = seen.errors
            print(json.dumps(report, indent=2))
        else:
            for name, state in seen.states.items():
                print(f"{name}: {state}")
            for e in seen.errors:
                print(f"  {e['path']}:{e['line']}: {e['kind']}: {e['message']}")
            print("admin-bypass:")
            for sentence in [*seen.admin_bypass, seen.admins["says"]]:
                print(f"  {sentence}")
        use.result = "checked"
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

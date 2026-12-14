#!/usr/bin/env python3
"""GitHub's own protection of main (section 05's server-side layer):

    python tools/guard/wrappers/protect.py --check [--json]
    python tools/guard/wrappers/protect.py --apply

The items:
- `pr-required`: changes reach main only through a pull request;
- `verify-required`: the required check (tools/guard/config.toml [merge] required_check) must pass;
- `no-force-push`: nobody force-pushes main;
- with R-MERGE (agents never merge), also `review-by-other`: an approving review, which GitHub never
  takes from the pull request's author, and `owner-only-updates`: a ruleset letting only the owner
  (the repo's admin role; the agent's account has no admin rights) update main.

`--check` reports each item as `on`, `off`, `not-available-on-plan` (GitHub answered 403 "Upgrade to
GitHub Pro or make this repository public") or `unknown` (gh couldn't say: no GitHub remote, no gh, no
login, or no admin rights to read it). `--json` prints
`{"schema_version": 1, "github": bool, "branch": "main", "items": {item: state}}` for `health`.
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

from guard.config import Config  # noqa: E402
from guard.wrappers._common import (  # noqa: E402
    AGENT_ENV,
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
ADMIN_ROLE = 5  # the repository admin role's id in a ruleset's bypass list
RULESET_NAME = "rekha: only the owner updates main"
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


def _classic_checks(classic: dict[str, Any], check: str) -> bool:
    required = classic.get("required_status_checks")
    if not isinstance(required, dict):
        return False
    contexts, checks = required.get("contexts"), required.get("checks")
    if isinstance(contexts, list) and check in contexts:
        return True
    return isinstance(checks, list) and any(isinstance(c, dict) and c.get("context") == check for c in checks)


def _rule_checks(rules: list[Any], check: str) -> bool:
    for rule in _rules(rules, "required_status_checks"):
        listed = _params(rule).get("required_status_checks")
        if isinstance(listed, list) and any(isinstance(c, dict) and c.get("context") == check for c in listed):
            return True
    return False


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


def owner_only_updates(run: Runner, root: Path, rules: list[Any], branch: str, owner_id: object) -> bool | None:
    """An active ruleset on main with an `update` rule whose bypass list is only the owner (or admins)."""
    updates = _rules(rules, "update")
    if not updates:
        return False
    ids = [r["ruleset_id"] for r in updates if isinstance(r.get("ruleset_id"), int)]
    from_list = not ids
    if from_list:
        listed = api(run, root, "repos/{owner}/{repo}/rulesets")
        if listed.status != 200 or not isinstance(listed.data, list):
            return None
        ids = [r["id"] for r in listed.data if isinstance(r, dict) and isinstance(r.get("id"), int)]
    unknown = False
    for ruleset_id in ids[:MAX_RULESETS]:
        detail = api(run, root, f"repos/{{owner}}/{{repo}}/rulesets/{ruleset_id}")
        ruleset = detail.data
        if detail.status != 200 or not isinstance(ruleset, dict):
            unknown = True
            continue
        actors = ruleset.get("bypass_actors")
        if (
            ruleset.get("enforcement") == "active"
            and _rules(ruleset.get("rules") or [], "update")
            and (not from_list or _targets_main(ruleset, branch))
            and isinstance(actors, list)
            and actors
            and all(_owner_only(a, owner_id) for a in actors)
        ):
            return True
    return None if unknown else False


def is_github(run: Runner, root: Path) -> bool:
    remote = git(run, root, "remote", "get-url", "origin")
    return remote.returncode == 0 and bool(GITHUB.match(remote.stdout.strip()))


def items(cfg: Config) -> list[str]:
    base = ["pr-required", "verify-required", "no-force-push"]
    return base + (["review-by-other", "owner-only-updates"] if cfg.merge.enabled else [])


def _no_force(classic: dict[str, Any]) -> bool:
    force = classic.get("allow_force_pushes")
    return bool(classic) and isinstance(force, dict) and force.get("enabled") is False


def check(run: Runner, root: Path, cfg: Config, branch: str, github: bool) -> dict[str, str]:
    names = items(cfg)
    if not github:
        return dict.fromkeys(names, "unknown")
    classic = _view(api(run, root, f"repos/{{owner}}/{{repo}}/branches/{branch}/protection"), dict)
    rules = _view(api(run, root, f"repos/{{owner}}/{{repo}}/rules/branches/{branch}"), list)
    required = cfg.merge.required_check
    owner_id = identities(root).get("owner_github_id")
    states = {
        "pr-required": _state(
            _each(classic, lambda c: "required_pull_request_reviews" in c),
            _each(rules, lambda r: bool(_rules(r, "pull_request"))),
        ),
        "verify-required": _state(
            _each(classic, lambda c: _classic_checks(c, required)),
            _each(rules, lambda r: _rule_checks(r, required)),
        ),
        "no-force-push": _state(
            _each(classic, _no_force),
            _each(rules, lambda r: bool(_rules(r, "non_fast_forward"))),
        ),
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
            _each(rules, lambda r: owner_only_updates(run, root, r, branch, owner_id)),
        ),
    }
    return {name: states[name] for name in names}


def planned_calls(run: Runner, root: Path, cfg: Config, branch: str) -> list[tuple[str, str, dict[str, Any]]]:
    merge_rule = cfg.merge.enabled
    calls: list[tuple[str, str, dict[str, Any]]] = [
        (
            "PUT",
            f"repos/{{owner}}/{{repo}}/branches/{branch}/protection",
            {
                "required_status_checks": {"strict": False, "contexts": [cfg.merge.required_check]},
                "enforce_admins": False,
                "required_pull_request_reviews": {
                    "required_approving_review_count": 1 if merge_rule else 0,
                    "dismiss_stale_reviews": True,
                    "require_last_push_approval": merge_rule,
                },
                "restrictions": None,
                "allow_force_pushes": False,
                "allow_deletions": False,
            },
        )
    ]
    if merge_rule:
        listed = api(run, root, "repos/{owner}/{repo}/rulesets")
        if listed.status != 200 or not isinstance(listed.data, list):
            if listed.upgrade:
                print(f"rulesets aren't available on this plan ({PLAN}); the {RULESET_NAME!r} ruleset is skipped.")
                return calls
            refuse("gh couldn't list the repo's rulesets", "check gh auth status (as the owner), then run this again")
        existing = [r.get("id") for r in listed.data if isinstance(r, dict) and r.get("name") == RULESET_NAME]
        ruleset = {
            "name": RULESET_NAME,
            "target": "branch",
            "enforcement": "active",
            "conditions": {"ref_name": {"include": [f"refs/heads/{branch}"], "exclude": []}},
            "rules": [{"type": "update", "parameters": {"update_allows_fetch_and_merge": False}}],
            "bypass_actors": [{"actor_id": ADMIN_ROLE, "actor_type": "RepositoryRole", "bypass_mode": "always"}],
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
    ids = identities(root)
    agent, owner = ids.get("agent_github_login"), ids.get("owner_github_login")
    if not agent or not owner:
        refuse(
            ".rekha/profile.json doesn't name both GitHub identities (owner_github_login, agent_github_login)",
            "add them (rekha init step 10, SQ18), then run this again",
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
            print(f"{method} {endpoint}: {PLAN} (pre-push and the nightly run are the floor)")
        else:
            failed.append(f"{method} {endpoint}")
            print(f"{method} {endpoint}: failed: {result.stderr.strip()[:300]}")
    if failed:
        refuse(
            f"{len(failed)} call(s) failed: {', '.join(failed)}", "fix what gh said, then run protect.py --apply again"
        )
    print("done. Check it with: python tools/guard/wrappers/protect.py --check")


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
        states = check(run, use.root, cfg, branch, github)
        if args.json:
            report = {"schema_version": 1, "github": github, "branch": branch, "items": states}
            print(json.dumps(report, indent=2))
        else:
            for name, state in states.items():
                print(f"{name}: {state}")
        use.result = "checked"
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

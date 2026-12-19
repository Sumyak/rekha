"""Dependency settings (section 05): the cooldown in uv, pnpm and Renovate by level (1 / 3 / 7 days),
no source builds only at High, and pnpm runs install scripts only for packages on its allow list."""

import json
import re
import tomllib

import pytest


def uv_settings(repo) -> dict:
    return tomllib.loads((repo / "pyproject.toml").read_text())["tool"]["uv"]


def pnpm_setting(repo, name: str) -> str:
    found = re.search(rf"^{name}: (\S+)", (repo / "pnpm-workspace.yaml").read_text(), re.M)
    assert found, f"pnpm-workspace.yaml has no {name}"
    return found.group(1)


@pytest.mark.parametrize("profile,days", [("min-low", 1), ("full-high", 7)])
def test_cooldown_days_in_uv_pnpm_and_renovate(rendered, profile, days):
    repo = rendered(profile)
    spoken = f"{days} day{'s' if days != 1 else ''}"  # "1 day", never "1 days"
    assert uv_settings(repo)["exclude-newer"] == spoken
    assert pnpm_setting(repo, "minimumReleaseAge") == str(days * 24 * 60)  # minutes
    renovate = json.loads((repo / "renovate.json").read_text())
    assert renovate["minimumReleaseAge"] == spoken
    assert renovate["internalChecksFilter"] == "strict"  # a release still in its cooldown isn't proposed


def test_medium_would_be_three_days():
    from rekha.derive import load_levels

    days = {name: row["dep"]["cooldown_days"] for name, row in load_levels()["level"].items()}
    assert days == {"low": 1, "medium": 3, "high": 7}


def test_no_source_builds_only_at_high(rendered):
    assert uv_settings(rendered("full-high"))["no-build"] is True
    assert "no-build" not in uv_settings(rendered("min-low"))


def test_pnpm_runs_install_scripts_only_for_the_allow_list(repo, pack):
    """pnpm's allow list is `allowBuilds` (a map of package: true). `onlyBuiltDependencies` was replaced
    by it in pnpm 11 and has been silently ignored since (pnpm's changelog says so, and pnpm 12 fails an
    install on a build that only the old setting names), so writing the old name would allow nothing."""
    assert int(pack.versions["pnpm"].split(".")[0]) >= 11
    text = (repo / "pnpm-workspace.yaml").read_text()
    assert re.search(r"^packages:\n  - frontend$", text, re.M)
    assert re.search(r"^allowBuilds: \{\}$", text, re.M)  # an empty map is a real answer: nothing builds
    assert "onlyBuiltDependencies" not in text
    assert "dangerouslyAllowAllBuilds" not in text


def test_pre_commit_is_a_dev_dependency_at_the_packs_pin(repo, pack):
    dev = tomllib.loads((repo / "pyproject.toml").read_text())["dependency-groups"]["dev"]
    assert f"pre-commit=={pack.versions['pre_commit']}" in dev
    assert re.fullmatch(r"\d+\.\d+\.\d+", pack.versions["pre_commit"])


def test_rekha_logs_are_git_ignored(repo):
    assert ".rekha/logs/" in (repo / ".gitignore").read_text().splitlines()


def test_dependency_files_are_owned_and_docs_are_seeded(repo):
    kinds = {p: e["kind"] for p, e in json.loads((repo / ".rekha/manifest.json").read_text())["files"].items()}
    for path in ("renovate.json", "pyproject.toml", "pnpm-workspace.yaml", "package.json"):
        assert kinds[path] == "owned", path
    for path in ("AGENTS.md", "docs/product.md", "docs/deploy.md", "docs/glossary.md", "docs/cleanup.md"):
        assert kinds[path] == "seeded", path
    # Plan 08 T2: root CLAUDE.md is Rekha's (it imports AGENTS.md and docs/facts.md), and so is the facts file.
    assert kinds["CLAUDE.md"] == kinds["docs/facts.md"] == "owned"


def _overrides(repo) -> dict[str, str]:
    text = (repo / "pnpm-workspace.yaml").read_text()
    block = re.search(r"^overrides:\n((?:  .*\n?)+)", text, re.M)
    assert block, text
    return dict(re.findall(r'^  "?([^":]+)"?: "?([\d.]+)"?$', block[1], re.M))


@pytest.mark.parametrize("profile", ["min-low", "full-high"])
def test_what_the_api_generator_pins_is_moved_to_the_release_that_fixes_it(rendered, profile):
    """Its newest release pins versions with known holes, so a fresh repo failed its own audit. An override names
    the one bad version and stays in its major: it falls silent by itself when the generator moves on."""
    moved = _overrides(rendered(profile))
    assert set(moved) == {"cross-spawn@7.0.6", "js-yaml@4.2.0", "semver@7.8.4"}
    for name, to in moved.items():
        old, new = ([int(n) for n in v.split(".")] for v in (name.rsplit("@", 1)[1], to))
        assert old[0] == new[0] and old < new, name


def test_renovate_leaves_the_overrides_alone(repo):
    """They are in an owned file that decision 0004 doesn't cover, and a raise could leave their major."""
    rules = json.loads((repo / "renovate.json").read_text())["packageRules"]
    assert {"matchManagers": ["npm"], "matchFileNames": ["pnpm-workspace.yaml"], "enabled": False} in rules


# --- the Postgres image (plan 08 T11, R048; its standing grant is R058, G4) --------------------------------------


def renovate_config(repo) -> dict:
    return json.loads((repo / "renovate.json").read_text())


def rules_for(config: dict, update_type: str) -> list[dict]:
    """The package rules that can apply to the Postgres image's update of this type in docker-compose.yml."""

    def fits(rule: dict) -> bool:
        return (
            "docker-compose" in rule.get("matchManagers", ["docker-compose"])
            and "postgres" in rule.get("matchPackageNames", ["postgres"])
            and update_type in rule.get("matchUpdateTypes", [update_type])
        )

    return [r for r in config["packageRules"] if fits(r)]


def digest_rule(config: dict) -> dict:
    (rule,) = [r for r in config["packageRules"] if r.get("matchManagers") == ["docker-compose"] and "automerge" in r]
    return rule


@pytest.mark.parametrize("profile,days", [("min-low", 1), ("mid-medium", 3), ("full-high", 7)])
def test_renovate_pins_compose_images_and_waits_out_the_cooldown_on_digests(rendered, profile, days):
    """R048: Renovate keeps Compose images pinned by digest (a new tag comes with its digest), and a digest or a
    pinned digest waits out the cooldown like any release. The wait needs Renovate to know when the build was
    pushed: minimumReleaseAgeBehaviour stays at its default, timestamp-required, so a digest with no time waits."""
    config = renovate_config(rendered(profile))
    spoken = f"{days} day{'s' if days != 1 else ''}"
    assert {"matchManagers": ["docker-compose"], "pinDigests": True}.items() <= next(
        r for r in config["packageRules"] if r.get("matchManagers") == ["docker-compose"] and "pinDigests" in r
    ).items()
    ages = [r for r in config["packageRules"] if r.get("matchUpdateTypes") == ["digest", "pinDigest"]]
    assert [r.get("minimumReleaseAge") for r in ages] == [spoken]
    assert set(ages[0]) == {"matchUpdateTypes", "minimumReleaseAge"}  # every manager's digests
    assert "minimumReleaseAgeBehaviour" not in json.dumps(config)
    for update_type in ("digest", "pinDigest", "minor", "major"):  # nothing lifts the wait for the image
        assert all(r.get("minimumReleaseAge", spoken) == spoken for r in rules_for(config, update_type))


@pytest.mark.parametrize("profile", ["min-low", "full-high"])
def test_renovate_opens_the_digest_update_as_its_own_pull_request(rendered, profile):
    """R058: a digest update of the Postgres image is a pull request of its own, never grouped with a new tag or
    with anything else, on a branch of its own; its body names the standing decision and asks nobody to run a
    command (nothing is recorded, G4). The recorded dry run shows Renovate putting it on a branch alone."""
    config = renovate_config(rendered(profile))
    assert not {"groupName", "groupSlug", "group"} & set(config)
    for update_type in ("digest", "minor", "major"):
        for rule in rules_for(config, update_type):
            assert not {"groupName", "groupSlug", "group"} & set(rule), rule
    rule = digest_rule(config)
    assert rule["matchPackageNames"] == ["postgres"] and rule["matchUpdateTypes"] == ["digest"]
    assert rule["additionalBranchPrefix"] == "postgres-"
    others = [r.get("additionalBranchPrefix") for r in config["packageRules"] if r is not rule]
    assert "postgres-" not in others
    decision = rule["prBodyTemplate"].split("## Decision\n", 1)[1].split("\n## ", 1)[0]
    assert "standing decision 0005" in decision and "Nothing to record" in decision
    assert "`" not in decision and not re.search(r"accept_edit|tools/guard|python|make ", decision)
    tags = [r for r in rules_for(config, "major") if "prBodyTemplate" in r]
    assert tags, "a new Postgres tag would get the action pins' body"
    tag_decision = tags[-1]["prBodyTemplate"].split("## Decision\n", 1)[1].split("\n## ", 1)[0]
    assert "no standing decision" in tag_decision and "owner's own decision" in tag_decision
    assert "accept_edit" not in tag_decision and "0002" not in tag_decision

    from tests.pack.renovate_release import RECORDING

    recorded = json.loads(RECORDING.read_text())
    for run in recorded["runs"].values():
        branches = [u["branchName"] for dep in run["deps"] for u in dep["updates"]]
        digest = [u["branchName"] for dep in run["deps"] for u in dep["updates"] if u["updateType"] == "digest"]
        assert len(digest) == 1 and branches.count(digest[0]) == 1, branches
        assert digest[0].startswith("renovate/postgres-")


def test_renovate_holds_a_too_new_digest_back(rendered, pack):
    """The cooldown on digests is tested, not assumed (it has behaved differently across Renovate releases): the
    pinned release's recorded dry run on the rendered renovate.json and docker-compose.yml finds the newer build
    of the pinned tag, pushed less than the cooldown before the run, and holds it back; the control (every
    minimumReleaseAge taken off) raises the same update at once. Re-record with
    `uv run python -m tests.pack.renovate_release --record`.

    What held it, in the recording: Renovate had no release time for the tag at all (Docker Hub refuses an
    anonymous caller past the tenth page of postgres's tags), and under `timestamp-required` a digest with no
    time waits. That is the plan's known limit, wider: without Docker Hub credentials the Postgres digest update
    waits until someone opens it from the dependency dashboard."""
    from tests.pack.renovate_release import PROFILE, RECORDING, RELEASE, relevant

    recorded = json.loads(RECORDING.read_text())
    fix = "re-record it: uv run python -m tests.pack.renovate_release --record"
    assert recorded["renovate"] == RELEASE, fix
    for run in recorded["runs"].values():
        assert run["renovate"] == RELEASE
    assert recorded["config"] == relevant(renovate_config(rendered(PROFILE))), f"renovate.json changed: {fix}"
    assert recorded["image"] == pack.images["postgres"], f"the image changed: {fix}"
    tag, digest = recorded["image"].split(":", 1)[1].split("@")

    def digest_update(run: dict) -> dict:
        (dep,) = [d for d in run["deps"] if d["depName"] == "postgres"]
        assert dep["currentValue"] == tag and dep["currentDigest"] == digest
        (update,) = [u for u in dep["updates"] if u["updateType"] == "digest"]
        assert update["newValue"] == tag and re.fullmatch(r"sha256:[0-9a-f]{64}", update["newDigest"])
        assert update["newDigest"] != digest
        return update

    held, control = recorded["runs"]["as-rendered"], recorded["runs"]["cooldown-off"]
    assert digest_update(held)["pendingChecks"] is True
    assert any(c.get("updateType") == "digest" and c.get("depName") == "postgres" for c in held["checks"])
    assert digest_update(control)["pendingChecks"] is False
    assert digest_update(control)["newDigest"] == digest_update(held)["newDigest"]
    assert control["checks"] == []
    # Too new: Docker Hub saw the tag pushed less than the cooldown before the run.
    import datetime as dt

    pushed = dt.datetime.fromisoformat(recorded["tag_last_pushed"].replace("Z", "+00:00")).date()
    cooldown = int(recorded["config"]["minimumReleaseAge"].split()[0])
    assert dt.date.fromisoformat(recorded["recorded_on"]) - pushed < dt.timedelta(days=cooldown)


def test_the_pinned_release_installs_from_the_bytes_it_checked(tmp_path, monkeypatch):
    """The network tests' Renovate is the pinned release byte for byte: its tarball is checked against the pinned
    integrity before npm sees it, and refused otherwise (an exception, which `python -O` can't drop). npm installs
    that file, runs no install scripts, and resolves the release's own dependencies as they stood the day after it
    was published, so nothing published since runs on this machine (plan 08 T11 review)."""
    import base64
    import datetime as dt
    import hashlib

    from tests.pack import renovate_release as rr

    monkeypatch.setattr(rr, "fetch", lambda url: b"not the release")
    with pytest.raises(rr.Mismatch):
        rr.verified_tarball(tmp_path)
    assert list(tmp_path.iterdir()) == []  # nothing written for npm to find
    fake = b"the release"
    monkeypatch.setattr(rr, "fetch", lambda url: fake if url == rr.TARBALL else b"")
    monkeypatch.setattr(rr, "INTEGRITY", "sha512-" + base64.b64encode(hashlib.sha512(fake).digest()).decode())
    tarball = rr.verified_tarball(tmp_path)
    assert tarball.read_bytes() == fake and rr.RELEASE in rr.TARBALL
    command = rr.install_command("npm", tmp_path / "prefix", tarball)
    assert command[:2] == ["npm", "install"] and command[-1] == str(tarball)
    assert "--ignore-scripts" in command and "--no-save" in command
    (before,) = [a.split("=", 1)[1] for a in command if a.startswith("--before=")]
    assert dt.date.fromisoformat(before) == dt.date.fromisoformat(rr.PUBLISHED) + dt.timedelta(days=1)


# --- with the network: the pinned Renovate release itself ------------------------------------------------------


@pytest.fixture(scope="session")
def renovate_bin(tmp_path_factory):
    from tests.pack.renovate_release import Missing, install

    try:
        return install(tmp_path_factory.mktemp("renovate"))
    except Missing as e:
        pytest.fail(str(e))


@pytest.mark.network
def test_renovate_config_is_valid_for_the_pinned_release(rendered, renovate_bin, tmp_path):
    """The release's own validator, strictly, on every rendered renovate.json (the agent-merges one too, whose
    rules turn automerge on); and on a planted mistake, so a pass means something."""
    from tests.pack.conftest import render_variant
    from tests.pack.renovate_release import validate

    def agent_merges(data):
        data["answers"]["C2"] = "agent"

    repos = [rendered(p) for p in ("min-low", "mid-medium", "full-high")]
    repos.append(render_variant(tmp_path, "agent-merges", agent_merges, profile="full-high"))
    for repo in repos:
        done = validate(renovate_bin, repo, tmp_path / "home")
        assert done.returncode == 0, (repo.name, done.stdout[-3000:] + done.stderr[-3000:])
    planted = tmp_path / "planted"
    planted.mkdir()
    config = renovate_config(rendered("full-high"))
    config["packageRules"].append({"matchUpdateTypes": ["digest"], "minimumReleaseAgeBehavior": "timestamp-optional"})
    (planted / "renovate.json").write_text(json.dumps(config))
    done = validate(renovate_bin, planted, tmp_path / "home")
    assert done.returncode != 0 and "minimumReleaseAgeBehavior" in done.stdout + done.stderr


@pytest.mark.network
def test_a_live_dry_run_holds_the_digest_until_renovate_can_age_it(rendered, renovate_bin, tmp_path):
    """The recording's claim, live: today's newer build of the pinned tag is held back unless Renovate knows it
    was pushed longer ago than the cooldown, and the control raises it."""
    import datetime as dt

    from tests.pack.renovate_release import PROFILE, image_of, last_pushed, run_both

    repo = rendered(PROFILE)
    runs = run_both(renovate_bin, repo, tmp_path / "runs")
    image = image_of((repo / "docker-compose.yml").read_text())
    tag, digest = image.split(":", 1)[1].split("@")
    for name, run in runs.items():
        (dep,) = [d for d in run["deps"] if d["depName"] == "postgres"]
        updates = [u for u in dep["updates"] if u["updateType"] == "digest"]
        if not updates:  # the tag's newest build is the pinned one: nothing to hold
            assert dep["currentDigest"] == digest
            continue
        if name == "cooldown-off":
            assert updates[0]["pendingChecks"] is False, run
            continue
        pushed = dt.datetime.fromisoformat(last_pushed(image).replace("Z", "+00:00"))
        old_enough = dt.datetime.now(dt.UTC) - pushed > dt.timedelta(days=7)
        aged = not any(c.get("updateType") == "digest" for c in run["checks"])
        assert updates[0]["pendingChecks"] is not (old_enough and aged), (tag, pushed, run)

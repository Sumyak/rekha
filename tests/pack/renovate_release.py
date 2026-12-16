"""The Renovate release Rekha's tests check renovate.json with (plan 08 T11, R048, R058).

Renovate is the bot's, not the rendered repo's: nothing installs it there. Rekha's network tests install this
release with npm into a temporary folder, from its tarball once the bytes match the pinned integrity, with no
install scripts and its dependencies as they stood the day after it was published. Then they run its own config
validator on the rendered file, and a dry run on its local platform (no GitHub, nothing written) against a small
repo of the rendered renovate.json and docker-compose.yml. The dry run is recorded
(tests/fixtures/renovate/dry-run.json), so the offline tests read what this release does with a digest it can't
yet trust, without the network:

    uv run python -m tests.pack.renovate_release --record

Record again when the parts of renovate.json that bear on the Compose file change (the offline test says so), or
when the pinned release moves. Each run uses its own temporary home, npm cache and Renovate folder, and an
environment with nothing of the caller's but PATH and the network's own settings (a proxy, an extra CA), so no
user setting or token comes along.
"""

from __future__ import annotations

import argparse
import base64
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

import rekha

# Published to npm on 2026-12-08, at least 7 days before it was pinned (2026-12-16), as the pack's own pins are.
RELEASE = "45.23.2"
PUBLISHED = "2026-12-08"
INTEGRITY = "sha512-965UYZJ7ZjxoH1jdKXmiU3kmxwiH3s8EFzNTCvmYhVkrytab2auu8KKLZlwXbQQ5WDmNJUo80UlhzQ2UVgVBxw=="
TARBALL = f"https://registry.npmjs.org/renovate/-/renovate-{RELEASE}.tgz"
# npm resolves the release's own dependencies as they stood the day after it was published (`--before`), so
# nothing published since runs here; it checks each against the registry's integrity as it installs them.
BEFORE = (datetime.date.fromisoformat(PUBLISHED) + datetime.timedelta(days=1)).isoformat()
NODE_MAJOR = 24  # the release's `engines`: node ^24.22.3 (or 26)
RECORDING = rekha.ROOT / "tests" / "fixtures" / "renovate" / "dry-run.json"
PROFILE = "full-high"  # the longest cooldown (7 days)
FIXTURE_FILES = ("renovate.json", "docker-compose.yml")
MANAGER = "docker-compose"
TIMEOUT_S = 600


class Missing(Exception):
    """Node or npm isn't there, so the release can't run."""


class Mismatch(Exception):
    """What npm's registry served isn't the release pinned here."""


# How the network is reached, and nothing else of the caller's: a proxy, or a TLS-inspecting gateway's CA.
NETWORK = ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy", "SSL_CERT_FILE")
NETWORK += ("NODE_EXTRA_CA_CERTS",)


def clean_env(home: Path, path: str | None = None) -> dict[str, str]:
    """PATH and the network's settings from the caller; the home, npm's settings and cache, and Renovate's
    folder all under `home`."""
    home.mkdir(parents=True, exist_ok=True)
    (home / "npmrc").write_text("")
    return {k: v for k, v in os.environ.items() if k in NETWORK} | {
        "PATH": path if path is not None else os.environ.get("PATH", "/usr/bin:/bin"),
        "HOME": str(home),
        "TMPDIR": str(home),
        "npm_config_userconfig": str(home / "npmrc"),
        "npm_config_cache": str(home / "npm-cache"),
        "npm_config_update_notifier": "false",
        "RENOVATE_BASE_DIR": str(home / "renovate"),
    }


def _need(name: str) -> str:
    found = shutil.which(name)
    if found is None:
        raise Missing(
            f"`{name}` isn't on PATH. Fix: install Node {NODE_MAJOR} (it brings npm), then run the test again"
        )
    return found


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=120) as r:
        return r.read()


def integrity_of(data: bytes) -> str:
    """npm's Subresource Integrity form of `data`: `sha512-<base64>`."""
    return "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()


def verified_tarball(dest: Path) -> Path:
    """The release's tarball from npm, written under `dest` only once its bytes are the pinned integrity."""
    data = fetch(TARBALL)
    got = integrity_of(data)
    if got != INTEGRITY:
        raise Mismatch(f"npm's renovate {RELEASE} tarball isn't the release pinned here ({got}, not {INTEGRITY})")
    dest.mkdir(parents=True, exist_ok=True)
    path = dest / f"renovate-{RELEASE}.tgz"
    path.write_bytes(data)
    return path


def install_command(npm: str, prefix: Path, tarball: Path) -> list[str]:
    """npm installing the checked tarball under `prefix`: no install scripts, nothing saved, and the release's
    dependencies as they stood on BEFORE."""
    return [
        npm,
        "install",
        "--prefix",
        str(prefix),
        "--no-save",
        "--no-package-lock",
        "--no-audit",
        "--no-fund",
        "--ignore-scripts",
        f"--before={BEFORE}",
        str(tarball),
    ]


def install(dest: Path) -> Path:
    """Install the pinned release under `dest`; the folder holding `renovate` and `renovate-config-validator`."""
    node = _need("node")
    npm = _need("npm")
    version = subprocess.run([node, "--version"], capture_output=True, text=True, check=True).stdout.strip()
    if int(version.lstrip("v").split(".")[0]) < NODE_MAJOR:
        raise Missing(f"Renovate {RELEASE} needs Node {NODE_MAJOR}, and `node` is {version}. Fix: install Node 24")
    tarball = verified_tarball(dest / "tarball")
    done = subprocess.run(
        install_command(npm, dest, tarball),
        env=clean_env(dest / "home"),
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
        check=False,
    )
    if done.returncode != 0:
        raise RuntimeError(f"npm couldn't install renovate {RELEASE}: {done.stdout[-3000:]}{done.stderr[-3000:]}")
    installed = json.loads((dest / "node_modules/renovate/package.json").read_text())["version"]
    if installed != RELEASE:
        raise Mismatch(f"npm installed renovate {installed}, not {RELEASE}")
    return dest / "node_modules" / ".bin"


def validate(bin_dir: Path, repo: Path, home: Path) -> subprocess.CompletedProcess[str]:
    """The release's own validator on the repo's renovate.json, read as a repository's config, strictly."""
    return subprocess.run(
        [str(bin_dir / "renovate-config-validator"), "--strict", "--no-global", "renovate.json"],
        cwd=repo,
        env=clean_env(home),
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
        check=False,
    )


# --- the dry run --------------------------------------------------------------------------------------------


def cooldown_off(config: dict[str, Any]) -> dict[str, Any]:
    """The control: the same config with every minimumReleaseAge taken off, so a held update is shown to be
    held by the cooldown and by nothing else."""
    out = json.loads(json.dumps(config))
    out.pop("minimumReleaseAge", None)
    for rule in out.get("packageRules", []):
        rule.pop("minimumReleaseAge", None)
    return out


def fixture_repo(rendered: Path, dest: Path, *, control: bool = False) -> Path:
    """A git repo holding only the rendered renovate.json and docker-compose.yml, as Renovate reads a repo."""
    dest.mkdir(parents=True)
    for name in FIXTURE_FILES:
        shutil.copyfile(rendered / name, dest / name)
    if control:
        config = cooldown_off(json.loads((dest / "renovate.json").read_text()))
        (dest / "renovate.json").write_text(json.dumps(config, indent=2) + "\n")
    who = ["-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "-c", "commit.gpgsign=false"]
    for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "fixture"]):
        subprocess.run(["git", *who, *args], cwd=dest, check=True, capture_output=True)
    return dest


def dry_run(bin_dir: Path, repo: Path, home: Path) -> list[dict[str, Any]]:
    """Renovate's local platform on `repo`, looking updates up and writing nothing: its JSON log records."""
    env = clean_env(home) | {"LOG_LEVEL": "debug", "LOG_FORMAT": "json"}
    done = subprocess.run(
        [str(bin_dir / "renovate"), "--platform=local", "--dry-run=lookup"],
        cwd=repo,
        env=env,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_S,
        check=False,
    )
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-3000:]
    return [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]


UPDATE_KEYS = ("updateType", "newValue", "newDigest", "pendingChecks", "branchName")


def summary(records: list[dict[str, Any]]) -> dict[str, Any]:
    """What the run says about the Compose file: Renovate's version, each update it found for each image (and
    the branch each would go on), what its release-age check said, and what the registry refused it (Docker Hub
    lists a tag's release times only to a signed-in caller past its tenth page, and Renovate ages a digest
    against those times)."""
    version = next((r["renovateVersion"] for r in records if "renovateVersion" in r), None)
    found = [r for r in records if r.get("msg") == "packageFiles with updates"]
    assert found, "the dry run logged no `packageFiles with updates`"
    deps = []
    for package_file in found[-1]["config"].get(MANAGER, []):
        for dep in package_file["deps"]:
            deps.append(
                {
                    "packageFile": package_file["packageFile"],
                    "depName": dep["depName"],
                    "currentValue": dep.get("currentValue"),
                    "currentDigest": dep.get("currentDigest"),
                    "updates": [
                        {k: u[k] for k in UPDATE_KEYS if k in u} | {"pendingChecks": bool(u.get("pendingChecks"))}
                        for u in dep.get("updates", [])
                    ],
                }
            )
    checks = [
        {k: r[k] for k in ("msg", "depName", "updateType", "minimumReleaseAgeBehaviour") if k in r}
        for r in records
        if r.get("check") == "minimumReleaseAge"
    ]
    registry = sorted(
        {
            f"{r['msg']}: {r['err']['message']}" if "message" in r.get("err", {}) else r["msg"]
            for r in records
            if "DockerHub" in r.get("msg", "")
        }
    )
    return {"renovate": version, "deps": deps, "checks": checks, "registry": registry}


def relevant(config: dict[str, Any]) -> dict[str, Any]:
    """The parts of renovate.json that bear on the Compose file's updates: every top-level setting but the body,
    and each package rule that isn't limited to other managers, without its body."""

    def bare(rule: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in rule.items() if k != "prBodyTemplate"}

    rules = [bare(r) for r in config.get("packageRules", []) if MANAGER in r.get("matchManagers", [MANAGER])]
    top = {k: v for k, v in config.items() if k not in ("prBodyTemplate", "packageRules", "$schema")}
    return top | {"packageRules": rules}


def image_of(compose: str) -> str:
    found = re.findall(r"^[ \t]*image:[ \t]*(\S+)", compose, re.M)
    assert len(found) == 1, found
    return found[0]


def last_pushed(image: str) -> str:
    """When Docker Hub last saw the image's tag pushed (`tag_last_pushed`), for the record: the build a digest
    update moves to is that old. One tag's page, which Docker Hub answers without signing in."""
    name, tag = image.split("@")[0].split(":")
    url = f"https://hub.docker.com/v2/repositories/library/{name}/tags/{tag}"
    with urllib.request.urlopen(url, timeout=60) as r:
        return json.load(r)["tag_last_pushed"]


def run_both(bin_dir: Path, rendered: Path, work: Path) -> dict[str, Any]:
    """The dry run on the rendered files as they are, and on the control without the cooldown."""
    runs = {}
    for name, control in (("as-rendered", False), ("cooldown-off", True)):
        repo = fixture_repo(rendered, work / name / "repo", control=control)
        runs[name] = summary(dry_run(bin_dir, repo, work / name / "home"))
    return runs


def record(out: Path = RECORDING) -> dict[str, Any]:
    from rekha.render import render
    from tests.pack.conftest import write_profile

    with tempfile.TemporaryDirectory(prefix="rekha-renovate-") as tmp:
        work = Path(tmp)
        rendered = work / "render"
        render(write_profile(rendered / ".rekha" / "profile.json", PROFILE), rendered)
        bin_dir = install(work / "renovate")
        image = image_of((rendered / "docker-compose.yml").read_text())
        data = {
            "renovate": RELEASE,
            "recorded_on": datetime.date.today().isoformat(),
            "profile": PROFILE,
            "image": image,
            "tag_last_pushed": last_pushed(image),
            "config": relevant(json.loads((rendered / "renovate.json").read_text())),
            "runs": run_both(bin_dir, rendered, work / "runs"),
        }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    return data


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--record", action="store_true", help=f"run the dry run and write {RECORDING.name}")
    args = parser.parse_args()
    if not args.record:
        parser.print_help()
        return 2
    data = record()
    print(f"Recorded Renovate {data['renovate']}'s dry run in {RECORDING.relative_to(rekha.ROOT)}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

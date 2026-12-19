"""A fresh render has no pnpm-lock.yaml, so the first `make setup` resolves the frontend once. With the
cooldown on (R-COOLDOWN's minimumReleaseAge), pnpm's default resolution can fail outright: it takes the newest
version of a package that is old enough, and when that version needs a dependency only a too-new release
satisfies, it stops with ERR_PNPM_NO_MATURE_MATCHING_VERSION instead of going back to an older parent. Seen live
on 15 Dec 2026 (a babel helper published minutes after the package that needed it) and it failed every fresh
render for a day.

The rendered pnpm-workspace.yaml sets `resolutionMode: time-based`: dependencies resolve to what was published
by the time of the newest exact pin, which the pack only moves to releases older than the cooldown. This test
runs the real pnpm against a small registry served here, with publish times relative to now, so it never
depends on what npm holds today."""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tarfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import rekha
from rekha.pack import load_pack
from tests.pack.conftest import load_tool

DAY = dt.timedelta(days=1)


def tarball(name: str, version: str, deps: dict[str, str]) -> bytes:
    manifest = json.dumps({"name": name, "version": version, "dependencies": deps}).encode()
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        info = tarfile.TarInfo("package/package.json")
        info.size = len(manifest)
        tar.addfile(info, io.BytesIO(manifest))
    return out.getvalue()


class Registry:
    """npm's registry API, just enough for pnpm: full metadata (with `time`) and tarballs."""

    def __init__(self, packages: dict[str, dict[str, tuple[dt.datetime, dict[str, str]]]]):
        self.packages = packages
        self.tarballs: dict[str, bytes] = {}
        registry = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:  # noqa: N802 (http.server's name)
                body = registry.answer(self.path)
                self.send_response(200 if body is not None else 404)
                self.send_header("Content-Type", "application/json" if not self.path.endswith(".tgz") else "")
                self.end_headers()
                self.wfile.write(body or b"{}")

            def log_message(self, format: str, *args: object) -> None:  # noqa: A002 (http.server's name)
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def answer(self, path: str) -> bytes | None:
        if path.endswith(".tgz"):
            return self.tarballs.get(path)
        name = path.strip("/")
        releases = self.packages.get(name)
        if releases is None:
            return None
        versions, times = {}, {}
        for version, (when, deps) in releases.items():
            data = tarball(name, version, deps)
            where = f"/{name}/-/{name}-{version}.tgz"
            self.tarballs[where] = data
            integrity = "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()
            versions[version] = {
                "name": name,
                "version": version,
                "dependencies": deps,
                "dist": {"tarball": self.url.rstrip("/") + where, "integrity": integrity},
            }
            times[version] = when.isoformat().replace("+00:00", "Z")
        first, last = min(times.values()), max(times.values())
        latest = max(releases, key=lambda v: tuple(int(p) for p in v.split(".")))
        meta = {
            "name": name,
            "dist-tags": {"latest": latest},
            "versions": versions,
            "time": {"created": first, "modified": last, **times},
        }
        return json.dumps(meta).encode()

    def close(self) -> None:
        self.server.shutdown()


def cooldown_days(workspace: str) -> int:
    minutes = int(re.search(r"^minimumReleaseAge: (\d+)$", workspace, flags=re.M).group(1))  # type: ignore[union-attr]
    return minutes // (24 * 60)


def pnpm_binary() -> str | None:
    """The pinned pnpm setup installs, or one on PATH (Rekha's own setup gives the tests one)."""
    tool = load_tool("tools/worktree_env.py")
    pin = load_pack(rekha.ROOT, "django-react").versions["pnpm"]
    installed = tool.pnpm_home(pin) / "bin" / "pnpm"
    return str(installed) if installed.exists() else shutil.which("pnpm")


@pytest.fixture
def resolve(tmp_path):
    """Resolve a frontend that pins `app-lib` 2.0.0 exactly, against a registry where the newest mature
    `mid-lib` needs a `leaf-lib` published an hour ago. Returns (exit code, output, lockfile text)."""
    pnpm = pnpm_binary()
    if pnpm is None:
        pytest.skip("pnpm isn't installed here; `make setup` in a rendered repo installs it")
    now = dt.datetime.now(dt.UTC).replace(microsecond=0)

    def run(workspace: str) -> tuple[int, str, str]:
        days = cooldown_days(workspace)
        old = now - (days + 20) * DAY
        registry = Registry(
            {
                "app-lib": {"2.0.0": (now - (days + 10) * DAY, {"mid-lib": "^1.0.0"})},
                "mid-lib": {
                    "1.0.0": (old, {"leaf-lib": "^1.0.0"}),
                    "1.1.0": (now - (days + 1) * DAY, {"leaf-lib": "^1.1.0"}),  # old enough itself
                },
                "leaf-lib": {"1.0.0": (old, {}), "1.1.0": (now - dt.timedelta(hours=1), {})},  # too new
            }
        )
        repo = tmp_path / f"repo-{len(list(tmp_path.iterdir()))}"
        (repo / "frontend").mkdir(parents=True)
        (repo / "package.json").write_text(json.dumps({"name": "app-workspace", "private": True}))
        (repo / "frontend" / "package.json").write_text(
            json.dumps({"name": "frontend", "private": True, "dependencies": {"app-lib": "2.0.0"}})
        )
        (repo / "pnpm-workspace.yaml").write_text(workspace)
        (repo / ".npmrc").write_text(f"registry={registry.url}\n")
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(tmp_path / "home"),
            "XDG_CACHE_HOME": str(tmp_path / "cache"),
            "XDG_DATA_HOME": str(tmp_path / "data"),
            "XDG_CONFIG_HOME": str(tmp_path / "config"),
            "XDG_STATE_HOME": str(tmp_path / "state"),
            "CI": "true",
        }
        try:
            done = subprocess.run(
                [pnpm, "install", "--lockfile-only", f"--store-dir={tmp_path / 'store'}"],
                cwd=repo,
                env=env,
                text=True,
                capture_output=True,
                timeout=120,
            )
        finally:
            registry.close()
        lock = repo / "pnpm-lock.yaml"
        return done.returncode, done.stdout + done.stderr, lock.read_text() if lock.exists() else ""

    return run


def test_the_rendered_workspace_resolves_by_time(rendered):
    workspace = (rendered("min-low") / "pnpm-workspace.yaml").read_text()
    assert re.search(r"^resolutionMode: time-based$", workspace, flags=re.M)
    assert re.search(r"^minimumReleaseAge: \d+$", workspace, flags=re.M)  # the cooldown stays


@pytest.mark.parametrize("profile", ["min-low", "full-high"])
def test_a_fresh_resolution_picks_versions_that_pass_the_cooldown(rendered, resolve, profile):
    workspace = (rendered(profile) / "pnpm-workspace.yaml").read_text()
    code, out, lock = resolve(workspace)
    assert code == 0, out
    assert re.search(r"^  leaf-lib@1\.0\.0:", lock, flags=re.M) and "leaf-lib@1.1.0" not in lock, lock
    assert re.search(r"^  mid-lib@1\.0\.0:", lock, flags=re.M), lock


def test_without_time_based_resolution_the_same_fresh_render_fails(rendered, resolve):
    """The control: pnpm's default resolution, with the same cooldown, refuses (what happened live)."""
    workspace = (rendered("min-low") / "pnpm-workspace.yaml").read_text()
    code, out, _ = resolve(re.sub(r"^resolutionMode: .*\n", "", workspace, flags=re.M))
    assert code != 0 and "NO_MATURE_MATCHING_VERSION" in out, out


# --- review of the try fixes: later installs, with a lockfile there ------------------------------------------


@pytest.fixture
def frontend(tmp_path):
    """A small frontend against a registry served here. `start(packages, deps, workspace)` writes it and
    returns `pnpm(*args, deps=None, workspace=None)`, which runs the real pnpm there (changing the frontend's
    dependencies or pnpm-workspace.yaml first when given) and gives (exit code, output, locked `name@version`s)."""
    binary = pnpm_binary()
    if binary is None:
        pytest.skip("pnpm isn't installed here; `make setup` in a rendered repo installs it")
    registries: list[Registry] = []
    repo = tmp_path / "repo"

    def write(deps: dict[str, str] | None, workspace: str | None) -> None:
        if deps is not None:
            manifest = {"name": "frontend", "private": True, "dependencies": deps}
            (repo / "frontend" / "package.json").write_text(json.dumps(manifest))
        if workspace is not None:
            (repo / "pnpm-workspace.yaml").write_text(workspace)

    def start(packages, deps: dict[str, str], workspace: str):
        registries.append(Registry(packages))
        (repo / "frontend").mkdir(parents=True)
        (repo / "package.json").write_text(json.dumps({"name": "app-workspace", "private": True}))
        (repo / ".npmrc").write_text(f"registry={registries[-1].url}\n")
        write(deps, workspace)
        env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "HOME": str(tmp_path / "home"), "CI": "true"}
        env |= {f"XDG_{k}_HOME": str(tmp_path / k.lower()) for k in ("CACHE", "DATA", "CONFIG", "STATE")}

        def pnpm(*args: str, deps: dict[str, str] | None = None, workspace: str | None = None):
            write(deps, workspace)
            done = subprocess.run(
                [binary, *args, f"--store-dir={tmp_path / 'store'}"],
                cwd=repo,
                env=env,
                text=True,
                capture_output=True,
                timeout=120,
            )
            lock = repo / "pnpm-lock.yaml"
            # from `packages:` on: the workspace's overrides stand before it, in the same form
            text = lock.read_text().partition("\npackages:\n")[2] if lock.exists() else ""
            locked = sorted(set(re.findall(r"^  ([a-z-]+@[\d.]+):", text, flags=re.M)))
            return done.returncode, done.stdout + done.stderr, locked

        return pnpm

    yield start
    for registry in registries:
        registry.close()


def without(workspace: str, *keys: str) -> str:
    return re.sub(rf"^(?:{'|'.join(keys)}):.*\n", "", workspace, flags=re.M)


def test_a_locked_install_still_refuses_an_entry_inside_the_cooldown(rendered, frontend):
    """Review: time-based resolution changes how a missing lockfile is resolved, not R-COOLDOWN's check of a
    lockfile that is there. An entry published an hour ago (locked with the cooldown off) is refused by the
    next locked install, the one `make setup` runs."""
    workspace = (rendered("full-high") / "pnpm-workspace.yaml").read_text()
    days = cooldown_days(workspace)
    now = dt.datetime.now(dt.UTC).replace(microsecond=0)
    packages = {
        "app-lib": {"2.0.0": (now - (days + 10) * DAY, {"mid-lib": "^1.0.0"})},
        "mid-lib": {"1.0.0": (now - (days + 20) * DAY, {}), "1.1.0": (now - dt.timedelta(hours=1), {})},
    }
    off = without(workspace, "resolutionMode").replace(f"minimumReleaseAge: {days * 24 * 60}", "minimumReleaseAge: 0")
    pnpm = frontend(packages, {"app-lib": "2.0.0"}, off)
    code, out, locked = pnpm("install", "--lockfile-only")
    assert code == 0 and "mid-lib@1.1.0" in locked, out
    code, out, _ = pnpm("install", "--frozen-lockfile", workspace=workspace)
    assert code != 0 and "MINIMUM_RELEASE_AGE" in out and "mid-lib@1.1.0" in out, out


def test_a_later_resolution_never_takes_a_locked_package_back_to_an_older_version(rendered, frontend):
    """Review: a lockfile written before `resolutionMode: time-based` (or by Renovate) can hold a transitive
    version newer than the newest direct pin. Resolving again by time, and then adding a package, keeps it:
    nothing goes back to an older release."""
    workspace = (rendered("full-high") / "pnpm-workspace.yaml").read_text()
    days = cooldown_days(workspace)
    now = dt.datetime.now(dt.UTC).replace(microsecond=0)
    packages = {
        "app-lib": {"2.0.0": (now - (days + 10) * DAY, {"mid-lib": "^1.0.0"})},
        # 1.1.0 is past the cooldown, and newer than the direct pin: time-based alone would pick 1.0.0
        "mid-lib": {"1.0.0": (now - (days + 20) * DAY, {}), "1.1.0": (now - (days + 1) * DAY, {})},
        "other-lib": {"1.0.0": (now - (days + 12) * DAY, {})},
    }
    pnpm = frontend(packages, {"app-lib": "2.0.0"}, without(workspace, "resolutionMode"))
    code, out, locked = pnpm("install", "--lockfile-only")
    assert code == 0 and locked == ["app-lib@2.0.0", "mid-lib@1.1.0"], out
    code, out, locked = pnpm("install", "--lockfile-only", workspace=workspace)
    assert code == 0 and locked == ["app-lib@2.0.0", "mid-lib@1.1.0"], out
    code, out, locked = pnpm("install", "--lockfile-only", deps={"app-lib": "2.0.0", "other-lib": "1.0.0"})
    assert code == 0 and locked == ["app-lib@2.0.0", "mid-lib@1.1.0", "other-lib@1.0.0"], out
    code, out, _ = pnpm("install", "--frozen-lockfile", "--lockfile-only")
    assert code == 0, out

"""The pack's exact pins: they match the spec's majors, stubs match their runtimes, and (with the
network) every pin exists and is older than the longest cooldown, so `uv lock` and `pnpm install`
can resolve them at High (R-COOLDOWN, 7 days) on the day the pins were chosen."""

import json
import re
import urllib.request
from datetime import UTC, date, datetime, timedelta

import pytest

import rekha

PACK_TOML = rekha.ROOT / "packs" / "django-react" / "pack.toml"
LONGEST_COOLDOWN = timedelta(days=7)  # section 05: 1 / 3 / 7 days by level

# pack.toml key -> (registry, package). Every pin except the runtimes is listed here.
PACKAGES = {
    "django": ("pypi", "django"),
    "django_ninja": ("pypi", "django-ninja"),
    "django_allauth": ("pypi", "django-allauth"),
    "psycopg": ("pypi", "psycopg"),
    "procrastinate": ("pypi", "procrastinate"),
    "gunicorn": ("pypi", "gunicorn"),
    "whitenoise": ("pypi", "whitenoise"),
    "pytest": ("pypi", "pytest"),
    "pytest_django": ("pypi", "pytest-django"),
    "time_machine": ("pypi", "time-machine"),
    "ruff": ("pypi", "ruff"),
    "pyright": ("pypi", "pyright"),
    "django_stubs": ("pypi", "django-stubs"),
    "pre_commit": ("pypi", "pre-commit"),
    "import_linter": ("pypi", "import-linter"),
    "semgrep": ("pypi", "semgrep"),  # T7
    "pnpm": ("npm", "pnpm"),
    "typescript": ("npm", "typescript"),
    "react": ("npm", "react"),
    "react_dom": ("npm", "react-dom"),
    "vite": ("npm", "vite"),
    "vitejs_plugin_react": ("npm", "@vitejs/plugin-react"),
    "tanstack_react_router": ("npm", "@tanstack/react-router"),
    "tanstack_router_plugin": ("npm", "@tanstack/router-plugin"),
    "tanstack_react_query": ("npm", "@tanstack/react-query"),
    "tailwindcss": ("npm", "tailwindcss"),
    "tailwindcss_vite": ("npm", "@tailwindcss/vite"),
    "hey_api_openapi_ts": ("npm", "@hey-api/openapi-ts"),
    "eslint": ("npm", "eslint"),
    "eslint_js": ("npm", "@eslint/js"),
    "typescript_eslint": ("npm", "typescript-eslint"),
    "eslint_plugin_boundaries": ("npm", "eslint-plugin-boundaries"),
    "prettier": ("npm", "prettier"),
    "msw": ("npm", "msw"),
    "vitest": ("npm", "vitest"),
    "jsdom": ("npm", "jsdom"),
    "testing_library_react": ("npm", "@testing-library/react"),
    "testing_library_jest_dom": ("npm", "@testing-library/jest-dom"),
    "testing_library_user_event": ("npm", "@testing-library/user-event"),
    "playwright_test": ("npm", "@playwright/test"),
    "axe_core_playwright": ("npm", "@axe-core/playwright"),
    "types_react": ("npm", "@types/react"),
    "types_react_dom": ("npm", "@types/react-dom"),
    "types_node": ("npm", "@types/node"),
    "globals": ("npm", "globals"),
    "class_variance_authority": ("npm", "class-variance-authority"),
    "clsx": ("npm", "clsx"),
    "tailwind_merge": ("npm", "tailwind-merge"),
    "lucide_react": ("npm", "lucide-react"),
    "uv": ("pypi", "uv"),  # plan 03 T8: the workflows' uv
}
RUNTIMES = {"python", "node", "postgres"}


def major_minor(version: str) -> str:
    return ".".join(version.split(".")[:2])


def test_pins_follow_the_spec_majors(pack):
    v = pack.versions
    assert v["python"] == "3.13" and v["node"] == "24" and v["postgres"] == "17"
    assert major_minor(v["django"]) == "5.2"  # the LTS
    assert v["typescript"].startswith("6.")  # typed lint needs TypeScript 6
    assert v["react"].startswith("19.") and v["react_dom"] == v["react"]
    assert v["tailwindcss"].startswith("4.") and v["tailwindcss_vite"] == v["tailwindcss"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", v["hey_api_openapi_ts"])  # still 0.x: an exact pin


def test_stubs_match_the_versions_they_describe(pack):
    v = pack.versions
    # django-stubs X.Y describes Django X.Y; newer stubs know APIs the app's Django doesn't have.
    assert major_minor(v["django_stubs"]) == major_minor(v["django"])
    # @types/node describes one Node major.
    assert v["types_node"].split(".")[0] == v["node"]
    assert major_minor(v["types_react"]) == major_minor(v["react"])


def test_every_pin_has_its_registry_entry_here(pack):
    assert set(pack.versions) - RUNTIMES == set(PACKAGES)


def pinned_on() -> date:
    found = re.search(r"Checked against PyPI and npm on (\d{4}-\d{2}-\d{2})", PACK_TOML.read_text())
    assert found, "pack.toml's [versions] comment must say the day the pins were checked"
    return date.fromisoformat(found.group(1))


def published(registry: str, package: str, version: str) -> datetime:
    if registry == "pypi":
        url = f"https://pypi.org/pypi/{package}/{version}/json"
        with urllib.request.urlopen(url, timeout=30) as r:
            files = json.load(r)["urls"]
        assert files, f"{package}=={version} has no files on PyPI"
        return min(datetime.fromisoformat(f["upload_time_iso_8601"].replace("Z", "+00:00")) for f in files)
    url = f"https://registry.npmjs.org/{package.replace('/', '%2F')}"
    with urllib.request.urlopen(url, timeout=30) as r:
        times = json.load(r)["time"]
    assert version in times, f"{package}@{version} isn't on npm"
    return datetime.fromisoformat(times[version].replace("Z", "+00:00"))


@pytest.mark.network
def test_every_pin_exists_and_is_older_than_the_longest_cooldown(pack):
    day = datetime.combine(pinned_on(), datetime.min.time(), tzinfo=UTC)
    too_new = {}
    for key, (registry, package) in PACKAGES.items():
        when = published(registry, package, pack.versions[key])
        if when > day - LONGEST_COOLDOWN:
            too_new[f"{package} {pack.versions[key]}"] = when.date().isoformat()
    assert not too_new, f"published less than 7 days before {day.date()}: {too_new}"


# --- the database image (plan 08 T0, T11): a reference in [images], never a version -------------------------


def test_the_image_is_not_in_versions(pack):
    """The image is `postgres:<tag>@sha256:<digest>` in `[images]`; `[versions]` keeps only the major, so the
    exact-pin and registry-map tests above still hold and nothing asks PyPI or npm about an image."""
    assert set(pack.images) == {"postgres"}
    assert "postgres" in RUNTIMES and "postgres" not in PACKAGES
    assert pack.versions["postgres"] == "17"
    assert not any("@" in v or "sha256" in v for v in pack.versions.values())
    assert pack.images["postgres"] not in pack.versions.values()


def images_read_on() -> date:
    found = re.search(r"on (\d{4}-\d{2}-\d{2}): the index digest", PACK_TOML.read_text())
    assert found, "pack.toml's [images] comment must say the day the digest was read"
    return date.fromisoformat(found.group(1))


def registry_get(path: str, accept: str) -> bytes:
    """Docker Hub's registry, anonymously, for the official `postgres` repository."""
    url = "https://auth.docker.io/token?service=registry.docker.io&scope=repository:library/postgres:pull"
    with urllib.request.urlopen(url, timeout=30) as r:
        token = json.load(r)["token"]
    request = urllib.request.Request(
        f"https://registry-1.docker.io/v2/library/postgres/{path}",
        headers={"Authorization": f"Bearer {token}", "Accept": accept},
    )
    with urllib.request.urlopen(request, timeout=60) as r:
        return r.read()


@pytest.mark.network
def test_the_image_digest_is_a_multi_platform_release_older_than_the_longest_cooldown(pack):
    """As the other pins are: the digest is the tag's multi-platform index (amd64 and arm64, so it runs on a
    laptop and in CI alike), built at least 7 days before the day it was read."""
    import hashlib

    name, _, digest = pack.images["postgres"].partition("@")
    tag = name.split(":")[1]
    data = registry_get(
        f"manifests/{digest}",
        "application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json",
    )
    assert f"sha256:{hashlib.sha256(data).hexdigest()}" == digest
    index = json.loads(data)
    platforms = {
        (m["platform"]["os"], m["platform"]["architecture"]): m.get("annotations", {})
        for m in index["manifests"]
        if m.get("platform", {}).get("os") == "linux"
    }
    assert {("linux", "amd64"), ("linux", "arm64")} <= set(platforms)
    amd64 = platforms[("linux", "amd64")]
    assert amd64["org.opencontainers.image.version"] == tag
    built = datetime.fromisoformat(amd64["org.opencontainers.image.created"].replace("Z", "+00:00"))
    day = datetime.combine(images_read_on(), datetime.min.time(), tzinfo=UTC)
    assert built <= day - LONGEST_COOLDOWN, f"postgres {tag} at {digest} was built {built.date()}"

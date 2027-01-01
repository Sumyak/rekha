#!/usr/bin/env python3
"""What is generated: the API client, the files written from the screen map, and the route tree.

    tools/api.py           export the backend's schema, regenerate frontend/src/shared/api/, write
                           backend/modules/accounts/role_screens.json from the screen map, and let the
                           router write frontend/src/app/routeTree.gen.ts from the route files
    tools/api.py --check   change nothing; exit 1 when either differs from what the code now says
                           (the `api-drift` step of `make verify`; `routes-drift` checks the route tree)

The client is replaced only when the export and the generator both succeed, so a broken backend
never leaves an empty or half-written client: the old one stays and the command fails. Written by
Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.append(str(Path(__file__).resolve().parent))
import routes  # noqa: E402
import screens  # noqa: E402
import worktree_env  # noqa: E402

CLIENT = Path("frontend/src/shared/api")
# openapi-ts is pinned exactly in frontend/package.json; these options are part of what "the same client" means.
GENERATOR_ARGS = ["-c", "@hey-api/client-fetch", "-p", "@hey-api/typescript", "@hey-api/sdk", "@tanstack/react-query"]


class ApiError(Exception):
    """Something to tell the person in plain words, with its fix."""


def run(argv: list[str], env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(argv, cwd=ROOT, env=env, text=True, capture_output=True, check=False)
    except FileNotFoundError:
        raise ApiError(
            f"`{argv[0]}` isn't installed. Fix: install it (see `make setup`), then run this again."
        ) from None


def export_schema(env: dict[str, str]) -> str:
    """The backend's OpenAPI schema as JSON text; ApiError if the backend can't give one."""
    done = run(["uv", "run", "python", "backend/manage.py", "export_openapi_schema"], env)
    try:
        schema = json.loads(done.stdout)
        ok = done.returncode == 0 and isinstance(schema, dict) and bool(schema.get("paths"))
    except json.JSONDecodeError:
        ok = False
    if not ok:
        detail = (done.stderr or done.stdout).strip().splitlines()[-5:]
        raise ApiError(
            "The backend couldn't export its API schema, so the client was left as it was.\n"
            + "\n".join(f"  {line}" for line in detail)
            + "\nFix: make `uv run python backend/manage.py check` pass, then run `make api` again."
        )
    return done.stdout


def generate(schema_text: str, out: Path, env: dict[str, str]) -> None:
    """Run the generator into `out` (an empty folder); ApiError unless it wrote a client."""
    schema_file = out.parent / "openapi.json"
    schema_file.write_text(schema_text, encoding="utf-8")
    done = run(
        ["pnpm", "--dir", "frontend", "exec", "openapi-ts", "-i", str(schema_file), "-o", str(out), "--no-log-file"]
        + GENERATOR_ARGS,
        env,
    )
    if done.returncode != 0 or not (out / "sdk.gen.ts").is_file():
        detail = (done.stderr or done.stdout).strip().splitlines()[-5:]
        raise ApiError(
            "The client generator failed, so the client was left as it was.\n"
            + "\n".join(f"  {line}" for line in detail)
            + "\nFix: run `make setup` (it installs the generator), then `make api` again."
        )


def tree(path: Path) -> dict[str, bytes]:
    return {p.relative_to(path).as_posix(): p.read_bytes() for p in sorted(path.rglob("*")) if p.is_file()}


def replace_folder(current: Path, staging: Path) -> None:
    """Swap `staging` in for `current`; if the swap fails the old folder is put back."""
    backup = current.with_name(current.name + ".old")
    shutil.rmtree(backup, ignore_errors=True)
    if current.exists():
        current.rename(backup)
    try:
        staging.rename(current)
    except OSError:
        if backup.exists():
            backup.rename(current)
        raise
    shutil.rmtree(backup, ignore_errors=True)


def new_client(env: dict[str, str]) -> tuple[Path, Path]:
    """Generate into a temporary folder; return (that folder, the temporary root to delete)."""
    work = Path(tempfile.mkdtemp(prefix="rekha-api-"))
    try:
        out = work / "api"
        out.mkdir()
        generate(export_schema(env), out, env)
        return out, work
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Regenerate the API client and the files written from the screen map.")
    parser.add_argument("--check", action="store_true", help="change nothing; exit 1 if anything is out of date")
    args = parser.parse_args(argv)
    try:
        env = {**os.environ, **worktree_env.current()}
    except (ValueError, RuntimeError) as e:
        print(str(e), file=sys.stderr)
        return 2
    try:
        problems: list[str] = []
        if (ROOT / screens.NAV).is_file():
            if args.check:
                problem = screens.check_role_screens(ROOT)
                if problem:
                    problems.append(problem)
            else:
                if screens.write_role_screens(ROOT):
                    print(f"{screens.ROLE_SCREENS}: written from {screens.NAV}")
                if routes.write(ROOT, env):
                    print(f"{routes.TREE.relative_to(ROOT).as_posix()}: written from the route files")
        out, work = new_client(env)
        try:
            current = ROOT / CLIENT
            if args.check:
                if not current.is_dir() or tree(current) != tree(out):
                    problems.append(
                        f"{CLIENT} doesn't match the backend's API. Fix: run `make api` and commit the result."
                    )
            else:
                staging = current.with_name(current.name + ".new")
                shutil.rmtree(staging, ignore_errors=True)
                shutil.copytree(out, staging)
                replace_folder(current, staging)
                print(f"{CLIENT}: regenerated")
        finally:
            shutil.rmtree(work, ignore_errors=True)
        if problems:
            print("\n".join(problems), file=sys.stderr)
            return 1
    except (ApiError, routes.RoutesError, screens.ScreenMapError) as e:
        print(str(e), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

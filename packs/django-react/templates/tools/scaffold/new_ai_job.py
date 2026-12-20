#!/usr/bin/env python3
"""make new-ai-job NAME=summarise_order: a new AI job's first prompt and its eval cases file.

Writes backend/modules/ai/prompts/<name>/v1.md and backend/modules/ai/eval_cases/<name>.json. The
job is not live: `live.toml` names a version only after its eval run (the go-live wrapper does that).

Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
from scaffold_common import (  # noqa: E402
    MODULES,
    ROOT,
    ScaffoldError,
    check_free,
    check_name,
    fail,
    fill,
    shape_text,
    title,
    write_new,
)


def create(root: Path, name: str) -> list[Path]:
    check_name(name, "AI job", reserved=set())
    ai = MODULES / "ai"
    if not (root / ai).is_dir():
        raise ScaffoldError("There's no ai module in this repo. Fix: it exists only when the product uses AI.")
    prompt, cases = ai / "prompts" / name / "v1.md", ai / "eval_cases" / f"{name}.json"
    check_free(root, [prompt, cases])  # both or neither
    tokens = {"NAME": name, "TITLE": title(name)}
    return [
        write_new(root, prompt, fill(shape_text("ai_job", "prompt.md"), tokens)),
        write_new(root, cases, fill(shape_text("ai_job", "eval_cases.json"), tokens)),
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Start a new AI job: its first prompt and eval cases file.")
    parser.add_argument("name", help="the job, like summarise_order")
    args = parser.parse_args(argv)
    try:
        files = create(ROOT, args.name)
    except ScaffoldError as e:
        return fail(e)
    for path in files:
        print(f"wrote {path.relative_to(ROOT).as_posix()}")
    print("Next: write the prompt and the eval cases; the job goes live only after its eval run.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

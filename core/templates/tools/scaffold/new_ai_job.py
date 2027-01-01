#!/usr/bin/env python3
"""make new-ai-job NAME=summarise_order [NEXT=1]: a new AI job, or an existing one's next version.

Writes, in the AI module: prompts/<name>/v1.md, answers/<name>_v1 (the shape of the answer, in the stack's own
language) and eval_cases/<name>.json. With NEXT=1: the next version's prompt and answer shape, as copies of the last
version's, since a version that was evaluated is never edited. Neither is live: `live.toml` says what is.

Written by Rekha; standard library only.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
from scaffold_common import (  # noqa: E402  # pyright: ignore[reportMissingImports]
    MODULES,
    ROOT,
    SHAPES,
    ScaffoldError,
    check_free,
    check_name,
    fail,
    fill,
    shape_text,
    title,
    write_new,
)


def create(root: Path, name: str, following: bool = False) -> list[Path]:
    check_name(name, "AI job", reserved=set())
    ai = MODULES / "ai"
    if not (root / ai).is_dir():
        raise ScaffoldError("There's no ai module in this repo. Fix: it exists only when the product uses AI.")
    if following:
        return _next_version(root, ai, name)
    prompt, answer, cases = *_files(ai, name, 1), ai / "eval_cases" / f"{name}.json"
    check_free(root, [prompt, answer, cases])  # all or none
    tokens = {"NAME": name, "TITLE": title(name), "V": "1"}
    return [
        write_new(root, prompt, fill(shape_text("ai_job", "prompt.md"), tokens)),
        write_new(root, answer, fill(shape_text("ai_job", answer_file()), tokens)),
        write_new(root, cases, fill(shape_text("ai_job", "eval_cases.json"), tokens)),
    ]


def answer_file() -> str:
    """The stack's own shape of an answer: answer.py or answer.ts."""
    return next(p.stem for p in (SHAPES / "ai_job").glob("answer.*.tmpl"))


def _files(ai: Path, name: str, version: int) -> tuple[Path, Path]:
    return ai / "prompts" / name / f"v{version}.md", ai / "answers" / f"{name}_v{version}{Path(answer_file()).suffix}"


def _next_version(root: Path, ai: Path, name: str) -> list[Path]:
    versions = [int(p.stem[1:]) for p in (root / ai / "prompts" / name).glob("v*.md") if p.stem[1:].isdigit()]
    if not versions:
        raise ScaffoldError(f"There's no AI job `{name}` yet. Fix: make new-ai-job NAME={name}, without NEXT.")
    last = max(versions)
    new = _files(ai, name, last + 1)
    check_free(root, list(new))
    texts = [(root / path).read_text(encoding="utf-8") for path in _files(ai, name, last)]
    texts[1] = texts[1].replace(f"`{name}` v{last} ", f"`{name}` v{last + 1} ")
    return [write_new(root, path, text) for path, text in zip(new, texts, strict=True)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Start a new AI job: its prompt, answer shape and eval cases.")
    parser.add_argument("name", help="the job, like summarise_order")
    parser.add_argument("--next", action="store_true", help="the next version of a job that is there")
    args = parser.parse_args(argv)
    try:
        files = create(ROOT, args.name, args.next)
    except ScaffoldError as e:
        return fail(e)
    for path in files:
        print(f"wrote {path.relative_to(ROOT).as_posix()}")
    print(
        f"Next: write them, name the version, its settings and prices in {(MODULES / 'ai' / 'live.toml').as_posix()}, "
        f"then `make ai-eval NAME={args.name}`. Callers get a Fallback until it is live."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

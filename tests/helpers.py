"""Shared helpers for Rekha's own tests (fixture profiles and small variants)."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def fixture(name: str) -> Path:
    return FIXTURES / "profiles" / name


def load(name: str) -> dict[str, Any]:
    return json.loads(fixture(name).read_text())


def with_answer(qid: str, value: Any, base: str = "full-high.json") -> dict[str, Any]:
    data = load(base)
    data["answers"][qid] = value
    return data


def with_answers(base: str = "full-high.json", **answers: Any) -> dict[str, Any]:
    data = load(base)
    data["answers"].update(answers)
    if "B1" in answers:
        data["strictness"] = answers["B1"]
    return data


def with_role(name: str, base: str = "full-high.json") -> dict[str, Any]:
    data = load(base)
    data["answers"]["A2"] = [name]
    return data


def with_layers(layers: list[list[str]], base: str = "full-high.json") -> dict[str, Any]:
    data = load(base)
    data["modules"]["layers"] = layers
    data["answers"]["H1"] = []
    data["modules"]["first"] = layers[0][0]
    data["nevers"] = [n for n in data["nevers"] if n["capability"] in ("banned-api", "prose-only")]
    for i, n in enumerate(data["nevers"], 1):
        n["id"] = f"R-NEVER-{i}"
    return data


def with_nevers(nevers: list[dict[str, Any]], base: str = "full-high.json") -> dict[str, Any]:
    data = load(base)
    data["nevers"] = copy.deepcopy(nevers)
    return data


def write_json(path: Path, data: dict[str, Any]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    return path

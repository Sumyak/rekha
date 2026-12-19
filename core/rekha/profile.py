"""The profile: every interview answer, validated (section 13, `.rekha/profile.json`).

The JSON Schema (`core/profile.schema.json`) covers shapes and choices; this module adds the
cross-field rules: names that become code, the layer map, never ids, v0's defaulted questions.
"""

from __future__ import annotations

import copy
import functools
import json
import keyword
import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import ValidationError

from rekha import CORE

if TYPE_CHECKING:
    from rekha.pack import Pack

SCHEMA_VERSION = 1
LEVELS = ("low", "medium", "high")
DEFAULT_LIMITS = {"question_budget": 3, "owner_wait_days": 7, "ci_rounds": 2, "doc_fresh_days": 90}
# Modules every pack writes itself; the profile's layer map holds only the product's own.
RESERVED_MODULES = ("core", "accounts", "ai")
NEVER_MENU = (
    "banned-api",
    "boundary",
    "immutable-record",
    "immutable-path",
    "generated-path",
    "scoped-data",
    "pii-guard",
    "ask-gate",
    "rule-test",
)
# One `_` between words: the frontend's router drops a `_` at the end of a name (`staff_` would lose its home page).
NAME_RE = re.compile(r"^[a-z][a-z0-9]*(_[a-z0-9]+)*$")
# The longest role, module or feature name. Every name is written into code lines (imports, routes, test titles); the
# rendered files are laid out to pass ruff and prettier up to this length (tests/pack/test_long_names.py).
CODE_NAME_MAX = 40
# Detailed questions a v0 profile may set to something other than the recommendation (SQ6).
V0_SETTABLE = ("B5", "E7", "F3")
KEY_ORDER = (
    "schema_version",
    "rekha_version",
    "pack",
    "adapters",
    "answers",
    "sources",
    "strictness",
    "nevers",
    "activated",
    "modules",
    "versions",
    "limits",
    "created",
    "identities",
)


def first_roles_and_source(answers: dict[str, Any], modules: dict[str, Any]) -> tuple[list[str], str]:
    """The roles the first feature's screen is for, in A2's order, and where they came from: `named` (the
    module map's `first_roles`, the owner's own list), `flow` (the roles the first flow, A3, names as words:
    `shift_lead` is "shift lead", a plural counts) or `all` (nothing names a role, so every role)."""
    roles = [r for r in answers.get("A2", []) if isinstance(r, str)]
    named = modules.get("first_roles")
    if isinstance(named, list) and named:
        return [r for r in roles if r in named], "named"
    flow = answers.get("A3")
    if isinstance(flow, str):
        said = [r for r in roles if re.search(rf"\b{re.escape(r.replace('_', ' '))}s?\b", flow, flags=re.I)]
        if said:
            return said, "flow"
    return roles, "all"


def first_roles(answers: dict[str, Any], modules: dict[str, Any]) -> list[str]:
    """The roles the first feature's screen is for (see `first_roles_and_source`). Reception checking a guest
    in puts check-in on reception's menu only."""
    return first_roles_and_source(answers, modules)[0]


def _strings_in(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings_in(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings_in(v)]
    return []


def modules_named(params: Any, modules: list[str]) -> list[str]:
    """The modules a rule's parameters name, in `modules`' order: a module itself (`orders`), a model in it
    (`orders.Receipt`), or a path in it (`backend/modules/orders/**`)."""
    said = _strings_in(params)
    return [
        m
        for m in modules
        if any(s == m or s.startswith(f"{m}.") or f"modules/{m}/" in s or s.endswith(f"modules/{m}") for s in said)
    ]


def nevers_by_module(nevers: list[Any], modules: list[str]) -> dict[str, list[dict[str, str]]]:
    """Each module's nevers (R067, its spec page): those whose parameters name it, or whose text names it
    as a word (`outside payments`, `the bookings module`)."""
    out: dict[str, list[dict[str, str]]] = {m: [] for m in modules}
    for never in nevers:
        if not isinstance(never, dict) or not isinstance(never.get("text"), str):
            continue
        named = set(modules_named(never.get("params"), modules))
        for m in modules:
            word = re.escape(m).replace("_", "[_ ]")
            if m in named or re.search(rf"\b{word}\b", never["text"], re.I):
                out[m].append({"id": str(never.get("id", "")), "text": never["text"]})
    return out


def flow_hints(flow: Any, modules: list[str]) -> list[str]:
    """Modules the first flow's text (A3) mentions as a word, singular or plural (`payment` for `payments`).
    Only hints (R070): "without charging payments" mentions payments too, so a hint never confirms or excludes."""
    text = flow if isinstance(flow, str) else ""
    out = []
    for m in modules:
        base = m.replace("_", " ")
        forms = {base, base[:-1] if base.endswith("s") else base + "s"}
        if any(re.search(rf"\b{re.escape(f)}\b", text, re.I) for f in forms):
            out.append(m)
    return out


def proposed_critical(nevers: list[Any], modules: dict[str, Any], records: Any = ()) -> list[str]:
    """Rekha's proposal for H1 when it isn't asked (R069): the product modules the owner's nevers name, by their
    parameters or as a word in their text (as each spec page lists them, `nevers_by_module`), and the modules
    holding a record that must never change (B5, `consent.ConsentRecord`). In layer order."""
    names = [m for layer in modules.get("layers", []) if isinstance(layer, list) for m in layer if isinstance(m, str)]
    named = {m for m, said in nevers_by_module(nevers, names).items() if said}
    named |= set(modules_named(records, names))
    return [m for m in names if m in named]


def no_deciding_later(data: dict[str, Any]) -> dict[str, Any]:
    """B6 once had "Decide later" (R083). Everyone now gets the basics (R084), so that answer, typed or saved
    then, is a skip: the basics, as a default. Left alone it would read as the owner's own words. Changes `data`."""
    said = data.get("answers", {}).get("B6")
    if isinstance(said, str) and said.strip().casefold() in ("later", "decide later"):
        data["answers"]["B6"] = "basics"
        data.setdefault("sources", {})["B6"] = "default"
    return data


@dataclass(frozen=True)
class Problem:
    path: str
    message: str
    fix: str


def format_problem(p: Problem) -> str:
    where = f"{p.path}: " if p.path else ""
    return f"{where}{p.message} Fix: {p.fix}"


class ProfileError(Exception):
    def __init__(self, problems: list[Problem]):
        self.problems = problems
        super().__init__("\n".join(format_problem(p) for p in problems))


@dataclass(frozen=True)
class Never:
    id: str
    text: str
    capability: str
    params: dict[str, Any]
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"id": self.id, "text": self.text, "capability": self.capability}
        if self.params or self.capability != "prose-only":
            out["params"] = self.params
        if self.reason is not None:
            out["reason"] = self.reason
        return out


@dataclass(frozen=True)
class Profile:
    schema_version: int
    rekha_version: str
    pack: str
    adapters: list[str]
    answers: dict[str, Any]
    sources: dict[str, str]
    strictness: str
    nevers: list[Never]
    modules: dict[str, Any]
    versions: dict[str, str]
    limits: dict[str, int]
    created: str
    identities: dict[str, Any] = field(default_factory=dict)
    # A rule's state has one home (plan 08 T0): each row says a target the rule waited for is written.
    activated: list[dict[str, str]] = field(default_factory=list)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Profile:
        """Build from data that `validate_profile` accepted; applies the limit defaults."""
        data = no_deciding_later(copy.deepcopy(data))
        return cls(
            schema_version=data["schema_version"],
            rekha_version=data["rekha_version"],
            pack=data["pack"],
            adapters=list(data["adapters"]),
            answers=copy.deepcopy(data["answers"]),
            sources=dict(data["sources"]),
            strictness=data["strictness"],
            nevers=[
                Never(
                    id=n["id"],
                    text=n["text"],
                    capability=n["capability"],
                    params=copy.deepcopy(n.get("params", {})),
                    reason=n.get("reason"),
                )
                for n in data["nevers"]
            ],
            modules=copy.deepcopy(data["modules"]),
            versions=dict(data["versions"]),
            limits=DEFAULT_LIMITS | data.get("limits", {}),
            created=data["created"],
            identities=dict(data.get("identities", {})),
            activated=[dict(a) for a in data.get("activated", [])],
        )

    @property
    def critical(self) -> list[str]:
        return list(self.answers.get("H1", []))

    @property
    def first_roles(self) -> list[str]:
        """The roles whose menus show the first feature's screen (see `first_roles`)."""
        return first_roles(self.answers, self.modules)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "schema_version": self.schema_version,
            "rekha_version": self.rekha_version,
            "pack": self.pack,
            "adapters": list(self.adapters),
            "answers": copy.deepcopy(self.answers),
            "sources": dict(self.sources),
            "strictness": self.strictness,
            "nevers": [n.to_dict() for n in self.nevers],
        }
        if self.activated:
            out["activated"] = [dict(a) for a in self.activated]
        out |= {
            "modules": copy.deepcopy(self.modules),
            "versions": dict(self.versions),
            "limits": dict(self.limits),
            "created": self.created,
        }
        if self.identities:
            out["identities"] = dict(self.identities)
        return out


def dump_profile(data: dict[str, Any]) -> str:
    """The profile file's text: keys in a fixed order, two-space indent, one trailing newline."""
    ordered = {k: data[k] for k in KEY_ORDER if k in data}
    ordered |= {k: v for k, v in data.items() if k not in ordered}
    return json.dumps(ordered, indent=2, ensure_ascii=False) + "\n"


def load_profile(path: Path) -> Profile:
    path = Path(path)
    data = read_json_object(path, what="profile")
    problems = validate_profile(data)
    if problems:
        raise ProfileError(problems)
    return Profile.from_dict(data)


def read_json_object(path: Path, *, what: str) -> dict[str, Any]:
    redo = "Fix the file, or re-create it with `rekha interview`."
    if not path.exists():
        raise ProfileError(
            [
                Problem(
                    "",
                    f"The {what} file {path} doesn't exist.",
                    f"Check the path; {redo[0].lower()}{redo[1:]}",
                )
            ]
        )
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise ProfileError([Problem("", f"The {what} file {path} isn't valid JSON (not UTF-8 text).", redo)]) from None
    except OSError as e:  # a folder, or no permission
        reason = e.strerror or type(e).__name__
        raise ProfileError(
            [Problem("", f"The {what} file {path} can't be read ({reason}).", "Point at the JSON file itself.")]
        ) from None
    try:
        data = json.loads(text)
    except json.JSONDecodeError as e:
        detail = f"{e.msg}, line {e.lineno}"
        raise ProfileError([Problem("", f"The {what} file {path} isn't valid JSON ({detail}).", redo)]) from None
    if not isinstance(data, dict):
        raise ProfileError([Problem("", f"The {what} file {path} must hold one JSON object.", redo)])
    return data


# --- validation -------------------------------------------------------------------------------


@functools.cache
def _schema() -> dict[str, Any]:
    return json.loads((CORE / "profile.schema.json").read_text(encoding="utf-8"))


def answer_is_list(qid: str) -> bool:
    """The profile stores this answer as a list (B2, A4, H1, ...)."""
    shape = _schema()["$defs"]["answers"]["properties"].get(qid, {})
    return shape.get("type") == "array"


def _whole_value_patterns(node: Any) -> None:
    """In place: every `pattern` ending in `$` ends in `\\Z` instead. JSON Schema's `$` is the end
    of the text, but Python's also matches before a final newline, which would let `"orders\\n"`
    pass as a name."""
    if isinstance(node, dict):
        pattern = node.get("pattern")
        if isinstance(pattern, str) and pattern.endswith("$") and not pattern.endswith("\\$"):
            node["pattern"] = pattern[:-1] + "\\Z"
        for value in node.values():
            _whole_value_patterns(value)
    elif isinstance(node, list):
        for value in node:
            _whole_value_patterns(value)


@functools.cache
def _validator(draft: bool) -> Draft202012Validator:
    schema = copy.deepcopy(_schema())
    _whole_value_patterns(schema)
    if draft:  # a draft is partly filled: nothing is required at the top or among the answers
        schema.pop("required", None)
        schema["$defs"]["answers"].pop("required", None)
    return Draft202012Validator(schema)


def validate_profile(data: dict[str, Any], *, draft: bool = False) -> list[Problem]:
    """Every problem with `data`, each with a one-sentence fix. `draft` allows missing answers."""
    if not isinstance(data, dict):
        return [Problem("", "A profile must be one JSON object.", "Re-create it with `rekha interview`.")]
    version = data.get("schema_version")
    if version != SCHEMA_VERSION:
        return [_version_problem(version)]
    problems = _schema_problems(data, draft)
    problems += _cross_field_problems(data)
    return _dedupe(problems)


def _version_problem(version: Any) -> Problem:
    if isinstance(version, int) and not isinstance(version, bool) and version > SCHEMA_VERSION:
        message = f"This profile needs a newer Rekha (schema_version {version}; this Rekha reads {SCHEMA_VERSION})."
        fix = "Update the Rekha plugin, then run the command again."
    else:
        message = (
            f"This profile has no valid schema_version (this Rekha reads {SCHEMA_VERSION}); "
            "it may come from a newer Rekha."
        )
        fix = f'Add "schema_version": {SCHEMA_VERSION} if this Rekha wrote it, or update the Rekha plugin.'
    return Problem("schema_version", message, fix)


def _dedupe(problems: list[Problem]) -> list[Problem]:
    seen: set[tuple[str, str]] = set()
    out = []
    for p in problems:
        if (p.path, p.message) not in seen:
            seen.add((p.path, p.message))
            out.append(p)
    return out


def _path(parts: Iterable[Any]) -> str:
    out = ""
    for part in parts:
        out += f"[{part}]" if isinstance(part, int) else (f".{part}" if out else str(part))
    return out


def _join(base: str, key: str) -> str:
    return f"{base}.{key}" if base else key


def _show(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _schema_problems(data: dict[str, Any], draft: bool) -> list[Problem]:
    errors = sorted(_validator(draft).iter_errors(data), key=lambda e: (_path(e.absolute_path), str(e.message)))
    out: list[Problem] = []
    for error in errors:
        out.extend(_problems_from(error))
    return out


_TYPE_WORDS = {
    "string": "text",
    "array": "a list",
    "object": "a JSON object",
    "boolean": "true or false",
    "integer": "a whole number",
}


def _problems_from(error: ValidationError) -> Iterator[Problem]:
    path = _path(error.absolute_path)
    schema = error.schema if isinstance(error.schema, dict) else {}
    custom = schema.get("x-fix")
    kind = error.validator
    instance: Any = error.instance
    expected: Any = error.validator_value
    if kind == "required":
        for name in expected:
            if isinstance(instance, dict) and name not in instance:
                where = _join(path, name)
                if path == "answers":
                    fix = _MISSING_ANSWER_FIX.get(name, f"Answer {name} in the interview.")
                else:
                    fix = f"Add `{name}`."
                yield Problem(where, "This is missing.", fix)
        return
    if kind == "additionalProperties":
        known = set(schema.get("properties", {}))
        for name in instance:
            if name not in known:
                yield Problem(_join(path, name), f"`{name}` isn't a field this Rekha reads.", f"Remove `{name}`.")
        return
    if kind == "enum":
        choices = ", ".join(_show(v) for v in expected)
        yield Problem(path, f"{_show(instance)} isn't one of the choices.", custom or f"Use one of: {choices}.")
        return
    if kind == "type":
        want = _TYPE_WORDS.get(str(expected), str(expected))
        yield Problem(path, f"{_show(instance)} should be {want}.", custom or f"Make it {want}.")
        return
    messages = {
        "minLength": ("This is empty.", "Fill it in."),
        "minItems": (
            "This list is too short.",
            f"Give at least {expected} item{'s' if expected != 1 else ''}.",
        ),
        "uniqueItems": ("This list repeats an item.", "Remove the repeated item."),
        "pattern": (
            f"{_show(instance)} doesn't have the expected shape.",
            "Use the shape shown in section 13.",
        ),
        "minProperties": ("This is empty.", "Fill it in."),
        "maxProperties": ("This should be empty.", "Remove what's in it."),
        "minimum": (f"{_show(instance)} is too small.", f"Use {expected} or more."),
        "maximum": (f"{_show(instance)} is too large.", f"Use {expected} or less."),
        "const": (f"{_show(instance)} isn't allowed here.", f"Use {_show(expected)}."),
    }
    message, fix = messages.get(str(kind), (f"{error.message}.", "Correct it to match core/profile.schema.json."))
    yield Problem(path, message, custom or fix)


# --- cross-field rules -------------------------------------------------------------------------


def suggest_name(text: str, kind: str) -> str:
    """A valid name close to `text`: ASCII, lower-case, `_` between words."""
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "_", folded.lower()).strip("_") or kind
    if slug[0].isdigit():
        slug = f"{kind}_{slug}"
    if keyword.iskeyword(slug) or slug in RESERVED_MODULES:
        slug = f"{slug}_{kind}"
    return slug[:CODE_NAME_MAX].rstrip("_")


def name_problem(value: Any, path: str, kind: str) -> Problem | None:
    """Names become Python and TypeScript identifiers and folder names."""
    if not isinstance(value, str):
        return None
    if NAME_RE.fullmatch(value) and not keyword.iskeyword(value) and len(value) <= CODE_NAME_MAX:
        return None
    if NAME_RE.fullmatch(value) and not keyword.iskeyword(value):
        return Problem(
            path,
            f"`{value}` is {len(value)} characters; the most for a {kind} name is {CODE_NAME_MAX}.",
            f"Use a shorter name, {CODE_NAME_MAX} characters or fewer, like `{value[:CODE_NAME_MAX].rstrip('_')}`.",
        )
    why = "is a Python keyword" if keyword.iskeyword(value) else "isn't a valid name"
    return Problem(
        path,
        f"`{value}` {why}: {kind} names become code and folder names.",
        f"Use a short name like `{suggest_name(value, kind)}`: lower-case letters and digits, starting with a letter, "
        "with one _ between words.",
    )


def names_taken(data: dict[str, Any], pack: Pack) -> dict[str, list[str]]:
    """The names the module map can't use: the one list `rekha interview next` tells the agent before it proposes
    the map, and `pack_name_problems` refuses. In a pack with screens the first feature can't share a role's name
    either: both become routes."""
    answers = data.get("answers") if isinstance(data.get("answers"), dict) else {}
    assert isinstance(answers, dict)
    roles = _strs(answers.get("A2")) if pack.flags.get("has_ui") else []
    return {
        "modules": sorted({*pack.reserved_modules, *RESERVED_MODULES}),
        "first_feature": sorted({*pack.reserved_features, *roles}),
    }


def pack_name_problems(data: dict[str, Any], pack: Pack) -> list[Problem]:
    """Module and first-feature names the pack's own stack already uses (its `reserved_*` lists):
    for Django, a module named like an installed app (`messages`) would share its label. In a pack
    with screens, the first feature can't share a role's name either: both become routes."""
    modules = data.get("modules") if isinstance(data.get("modules"), dict) else {}
    assert isinstance(modules, dict)
    out: list[Problem] = []
    taken = names_taken(data, pack)
    layers = modules.get("layers") if isinstance(modules.get("layers"), list) else []
    assert isinstance(layers, list)
    for li, layer in enumerate(layers):
        for mi, name in enumerate(_strs(layer)):
            if name in taken["modules"]:
                out.append(
                    Problem(
                        f"modules.layers[{li}][{mi}]",
                        f"`{name}` is a name the {pack.name} pack's own stack already uses, so it can't be a module.",
                        f"Use another name, like `{name}_module` or a word closer to the product's own.",
                    )
                )
    feature = modules.get("first_feature")
    if isinstance(feature, str) and feature in pack.reserved_features:
        out.append(
            Problem(
                "modules.first_feature",
                f"`{feature}` is the name of a file or folder every module already has.",
                f"Use another name, like `{feature}_feature` or the feature's verb (`place_order`).",
            )
        )
    answers = data.get("answers") if isinstance(data.get("answers"), dict) else {}
    assert isinstance(answers, dict)
    if pack.flags.get("has_ui") and isinstance(feature, str) and feature in _strs(answers.get("A2")):
        out.append(
            Problem(
                "modules.first_feature",
                f"`{feature}` is also the name of a role, and the feature's screen would take the place of "
                "that role's home page.",
                "Use another name, like the feature's verb (`place_order`).",
            )
        )
    return out


def _strs(value: Any) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


NAME_MAX = 60
# Every character `str.splitlines()` breaks on: tools read the rendered files line by line.
_NAME_LINE_BREAK = re.compile("[\n\r\x0b\x0c\x1c\x1d\x1e\x85\u2028\u2029]")
# Codes that change the direction of the text after them (embeddings, overrides, isolates). In a
# name they would reorder the letters of the header and of every line the name is written on.
_NAME_DIRECTION = re.compile("[\u202a-\u202e\u2066-\u2069]")
# A profile written before the name question (R027) has no A0, and its draft is gone by then.
_MISSING_ANSWER_FIX = {
    "A0": "Add the product's name to the profile's answers, like "
    f'"A0": "Corner Shop Orders" (one line, at most {NAME_MAX} characters).'
}


def _visible(ch: str) -> bool:
    """Not a space, a control or a format code (a zero-width space, a soft hyphen)."""
    return unicodedata.category(ch)[0] not in "CZ"


def _product_name_problems(name: Any) -> list[Problem]:
    """A0, the product's name: one short line of text. It goes into the app header, the browser tab,
    AGENTS.md and docs/product.md (R027)."""
    if not isinstance(name, str):
        return []  # a wrong type is the schema's problem
    where = "answers.A0"
    if name == "":
        return []  # the schema's minLength says so
    if not any(_visible(ch) for ch in name):  # only spaces or invisible codes
        return [Problem(where, "The name is empty.", "Give the product's name, like `Corner Shop Orders`.")]
    if _NAME_LINE_BREAK.search(name):
        return [Problem(where, "The name has a line break; it must be on one line.", "Write the name on one line.")]
    if any(unicodedata.category(ch) == "Cc" for ch in name) or _NAME_DIRECTION.search(name):
        return [Problem(where, "The name has a control character (a tab or another invisible code).", "Remove it.")]
    if len(name) > NAME_MAX:
        return [
            Problem(
                where,
                f"The name is {len(name)} characters; the most is {NAME_MAX}.",
                f"Use a shorter name, {NAME_MAX} characters or fewer.",
            )
        ]
    return []


def _cross_field_problems(data: dict[str, Any]) -> list[Problem]:
    out: list[Problem] = []
    answers = data.get("answers") if isinstance(data.get("answers"), dict) else {}
    assert isinstance(answers, dict)
    modules = data.get("modules") if isinstance(data.get("modules"), dict) else None

    out.extend(_product_name_problems(answers.get("A0")))

    # Names that become code.
    for i, role in enumerate(_strs(answers.get("A2"))):
        if p := name_problem(role, f"answers.A2[{i}]", "role"):
            out.append(p)
    known_modules: set[str] | None = None
    if modules is not None:
        known_modules = set()
        layers = modules.get("layers") if isinstance(modules.get("layers"), list) else []
        assert isinstance(layers, list)
        for li, layer in enumerate(layers):
            for mi, name in enumerate(_strs(layer)):
                path = f"modules.layers[{li}][{mi}]"
                if p := name_problem(name, path, "module"):
                    out.append(p)
                elif name in RESERVED_MODULES:
                    out.append(
                        Problem(
                            path,
                            f"`{name}` is a module the pack always writes itself.",
                            f"Use another name, like `{suggest_name(name, 'module')}`, or leave it out.",
                        )
                    )
                elif name in known_modules:
                    out.append(Problem(path, f"`{name}` is already in an earlier layer.", "List each module once."))
                known_modules.add(name)
        first = modules.get("first")
        if isinstance(first, str) and first not in known_modules:
            out.append(
                Problem(
                    "modules.first",
                    f"`{first}` isn't in modules.layers.",
                    "Use one of the modules in modules.layers.",
                )
            )
        if p := name_problem(modules.get("first_feature"), "modules.first_feature", "feature"):
            out.append(p)

    if modules is not None:
        roles = set(_strs(answers.get("A2")))
        for i, role in enumerate(_strs(modules.get("first_roles"))):
            if roles and role not in roles:
                out.append(
                    Problem(
                        f"modules.first_roles[{i}]",
                        f"`{role}` isn't one of the roles (A2).",
                        f"Use roles from A2: {', '.join(sorted(roles))}.",
                    )
                )

    if modules is not None:
        known = {m for layer in modules.get("layers", []) if isinstance(layer, list) for m in layer}
        for i, name in enumerate(_strs(modules.get("first_flow"))):
            if known and name not in known:
                out.append(
                    Problem(
                        f"modules.first_flow[{i}]",
                        f"`{name}` isn't in modules.layers.",
                        "Use modules from modules.layers.",
                    )
                )

    in_map = "Add it to modules.layers, or remove it from here."
    for i, name in enumerate(_strs(answers.get("H1"))):
        path = f"answers.H1[{i}]"
        if p := name_problem(name, path, "module"):
            out.append(p)
        elif known_modules is not None and name not in known_modules:
            out.append(Problem(path, f"Critical module `{name}` isn't in modules.layers.", in_map))

    def check_model(ref: Any, path: str) -> None:
        if known_modules is None or not isinstance(ref, str) or "." not in ref:
            return
        module = ref.split(".", 1)[0]
        if module not in known_modules and module not in RESERVED_MODULES:
            out.append(Problem(path, f"`{ref}` names module `{module}`, which isn't in modules.layers.", in_map))

    for i, ref in enumerate(_strs(answers.get("B5"))):
        check_model(ref, f"answers.B5[{i}]")

    # Strictness is B1.
    strictness, b1 = data.get("strictness"), answers.get("B1")
    if strictness in LEVELS and b1 in LEVELS and strictness != b1:
        out.append(
            Problem(
                "strictness",
                f"Strictness is {_show(strictness)} but the risk answer B1 is {_show(b1)}.",
                f'Set strictness to "{b1}": it always equals B1.',
            )
        )

    # Never ids and module references.
    nevers = data.get("nevers") if isinstance(data.get("nevers"), list) else []
    assert isinstance(nevers, list)
    for i, never in enumerate(nevers):
        if not isinstance(never, dict):
            continue
        want = f"R-NEVER-{i + 1}"
        if isinstance(never.get("id"), str) and never["id"] != want:
            out.append(
                Problem(
                    f"nevers[{i}].id",
                    f"Expected {want}, found {never['id']}: ids count up from R-NEVER-1 with no gaps or repeats.",
                    f"Number this one {want}.",
                )
            )
        params = never.get("params") if isinstance(never.get("params"), dict) else {}
        assert isinstance(params, dict)
        capability = never.get("capability")
        refs: list[tuple[str, Any]] = []
        if capability == "boundary":
            refs = [("from", params.get("from")), ("to", params.get("to"))]
        elif capability == "rule-test":
            refs = [("module", params.get("module"))]
        for key, name in refs:
            path = f"nevers[{i}].params.{key}"
            if p := name_problem(name, path, "module"):
                out.append(p)
            elif (
                known_modules is not None
                and isinstance(name, str)
                and name not in known_modules
                and name not in RESERVED_MODULES
            ):
                out.append(Problem(path, f"Module `{name}` isn't in modules.layers.", in_map))
        if capability == "immutable-record":
            check_model(params.get("table"), f"nevers[{i}].params.table")
        if capability == "scoped-data":
            for j, ref in enumerate(_strs(params.get("models"))):
                check_model(ref, f"nevers[{i}].params.models[{j}]")
            # A scoped-data rule is kept by the organisation guard, which is written only for E3.
            if answers.get("E3") is not True:
                asked = "E3" in answers  # not asked yet is not the same as "no"
                out.append(
                    Problem(
                        f"nevers[{i}].capability",
                        "A `scoped-data` rule keeps one organisation's rows from another, but "
                        + (
                            "this product has no organisations (E3 is no), so there is nothing to scope the rows by."
                            if asked
                            else "it isn't known yet whether many organisations share the app (E3 hasn't been asked)."
                        ),
                        (
                            "Answer yes to E3 if organisations share the app; or give this never another "
                            if asked
                            else "Ask E3 first (many organisations share one app?) and save its answer; if it is yes, "
                            "save this never again. Or give this never another "
                        )
                        + "capability: `rule-test` for who may see what (a table test in its module), or "
                        "`prose-only` with the reason.",
                    )
                )

    out.extend(_activated_problems(data, nevers))

    # v0 builds only the recommended answer of most detailed questions (SQ6).
    for qid, default in v0_defaults().items():
        if qid in answers and answers[qid] != default:
            out.append(
                Problem(
                    f"answers.{qid}",
                    f"{qid} = {_show(answers[qid])} is not supported in v0: "
                    "v0 builds only the recommended answer to this detailed question.",
                    f"Use {_show(default)} (the recommendation), or remove {qid}.",
                )
            )

    created = data.get("created")
    if isinstance(created, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", created):
        try:
            date.fromisoformat(created)
        except ValueError:
            out.append(
                Problem(
                    "created",
                    f"{_show(created)} isn't a real date.",
                    "Use the date the profile was confirmed, as YYYY-MM-DD.",
                )
            )
    return out


def _activated_problems(data: dict[str, Any], nevers: list[Any]) -> list[Problem]:
    """Each `activated` row names a rule the profile has, once, and for a never one of the targets it waits for
    (plan 08 T0). A default rule's targets follow the answers, so they are checked when the rules are resolved."""
    rows = data.get("activated") if isinstance(data.get("activated"), list) else []
    assert isinstance(rows, list)
    from rekha.shared import rules_tool  # the repo's tools/rules.py: the one map of what a rule waits for

    tool = rules_tool()
    by_id = {n.get("id"): n for n in nevers if isinstance(n, dict)}
    defaults = _default_rule_ids()
    fix = (
        "Remove the row, or correct it; `make rule-activate RULE=… TARGET=…` (with DECISION=… where the owner's yes "
        "is new) writes it."
    )
    out: list[Problem] = []
    seen: set[tuple[Any, Any]] = set()
    for i, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        rule, target, path = row.get("rule"), row.get("target"), f"activated[{i}]"
        if (rule, target) in seen:
            out.append(Problem(path, f"{rule} {target} is activated twice.", "Keep one row."))
        seen.add((rule, target))
        if not isinstance(rule, str) or not isinstance(target, str):
            continue
        never = by_id.get(rule)
        if never is None:
            if rule not in defaults:
                out.append(Problem(f"{path}.rule", f"{rule} isn't one of this profile's nevers or a Rekha rule.", fix))
            continue
        params = never.get("params") if isinstance(never.get("params"), dict) else {}
        capability = never.get("capability")
        targets = tool.targets_of(capability, params) if isinstance(capability, str) else []
        if not targets:
            out.append(
                Problem(
                    f"{path}.rule", f"{rule} waits for no code ({capability}), so it has nothing to activate.", fix
                )  # fmt: skip
            )
        elif target not in targets:
            out.append(Problem(f"{path}.target", f"{rule} waits for {', '.join(targets)}, not {target}.", fix))
    return out


@functools.cache
def _default_rule_ids() -> frozenset[str]:
    import tomllib

    data = tomllib.loads((CORE / "rules.toml").read_text(encoding="utf-8"))
    return frozenset(row["id"] for row in data.get("rule", []))


def v0_defaults() -> dict[str, Any]:
    """Detailed questions v0 renders only at their recommendation, with that recommendation (SQ6).
    Read from core/interview.toml, so the two can't disagree."""
    from rekha.interview import NO_VALUE, default_value, load_questions  # interview imports this module

    out = {}
    for q in load_questions():
        if q.tier == "detailed" and q.core_if is None and q.id not in V0_SETTABLE:
            value = default_value(q, {})
            if value is not NO_VALUE:
                out[q.id] = value
    return out

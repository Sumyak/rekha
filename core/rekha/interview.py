"""The interview as data (section 03): what to ask next, saving each answer at once, the playback,
and turning the draft into `.rekha/profile.json`. The questions live in `core/interview.toml`."""

from __future__ import annotations

import copy
import dataclasses
import functools
import json
import tomllib
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from rekha import CORE, __version__
from rekha.derive import derive
from rekha.fsutil import atomic_write_text
from rekha.pack import Pack
from rekha.profile import (
    DEFAULT_LIMITS,
    SCHEMA_VERSION,
    Profile,
    ProfileError,
    dump_profile,
    format_problem,
    pack_name_problems,
    validate_profile,
)
from rekha.rules import profile_flags, resolve_rules

DRAFT = Path(".rekha/profile.draft.json")
PROFILE = Path(".rekha/profile.json")
DEFAULT_PACK = "django-react"
DEFAULT_ADAPTERS = ["claude"]
SOURCES = ("owner", "default")
MAX_ROUND = 4  # the question tool's limit
RECOMMENDED = " (Recommended)"
NAMED = "*"  # an option whose answer the owner names (a list, say)
ANSWER_FILE_KEYS = {"answers", "nevers", "modules", "sources"}


class InterviewError(Exception):
    pass


@dataclass(frozen=True)
class Question:
    id: str
    header: str
    text: str
    options: list[str]
    recommend: str | None
    recommend_if: list[dict[str, Any]]
    depends_on: list[str]
    tier: str
    core_if: str | None
    derives: dict[str, Any]
    open: bool
    values: list[Any] = field(default_factory=list)
    multi: bool = False
    why: str | None = None
    only_if: str | None = None
    default: Any = None  # an open question's value when it isn't asked; None = no default


@functools.cache
def _questions() -> tuple[Question, ...]:
    data = tomllib.loads((CORE / "interview.toml").read_text(encoding="utf-8"))
    out = []
    for row in data["question"]:
        out.append(
            Question(
                id=row["id"],
                header=row["header"],
                text=row["text"],
                options=list(row.get("options", [])),
                recommend=row.get("recommend"),
                recommend_if=list(row.get("recommend_if", [])),
                depends_on=list(row.get("depends_on", [])),
                tier=row["tier"],
                core_if=row.get("core_if"),
                derives=dict(row.get("derives", {})),
                open=bool(row.get("open", False)),
                values=list(row.get("values", [])),
                multi=bool(row.get("multi", False)),
                why=row.get("why"),
                only_if=row.get("only_if"),
                default=row.get("default"),
            )
        )
    return tuple(out)


def load_questions() -> list[Question]:
    return list(_questions())


def question(qid: str) -> Question:
    for q in _questions():
        if q.id == qid:
            return q
    known = ", ".join(q.id for q in _questions())
    raise InterviewError(f"There's no question {qid}. Fix: use one of {known}, or `modules`.")


# --- recommendations and defaults --------------------------------------------------------------


def _matching_rule(q: Question, answers: dict[str, Any]) -> dict[str, Any] | None:
    for rule in q.recommend_if:
        if all(answers.get(k) == v for k, v in rule["when"].items()):
            return rule
    return None


def recommended(q: Question, answers: dict[str, Any]) -> str | None:
    """The recommended option's label, chosen from earlier answers; None for open questions."""
    if q.open:
        return None
    rule = _matching_rule(q, answers)
    return rule["recommend"] if rule else q.recommend


def _why(q: Question, answers: dict[str, Any]) -> str | None:
    rule = _matching_rule(q, answers)
    return rule.get("why", q.why) if rule else q.why


class _NoValue:
    def __repr__(self) -> str:
        return "<no value>"


NO_VALUE = _NoValue()


def default_value(q: Question, answers: dict[str, Any]) -> Any:
    """What skipping `q` records: the recommendation (or an open question's default), else NO_VALUE."""
    if q.open:
        return copy.deepcopy(q.default) if q.default is not None else NO_VALUE
    label = recommended(q, answers)
    if label is None:
        return NO_VALUE
    value = copy.deepcopy(q.values[q.options.index(label)])
    if q.multi:
        return value if isinstance(value, list) else [value]
    return value


def label_of(q: Question, value: Any) -> str:
    """How an answer reads in the playback."""
    if q.open:
        return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    if q.multi and isinstance(value, list):
        if not value:
            empty = [label for label, v in zip(q.options, q.values, strict=True) if v == []]
            return empty[0] if empty else "none"
        return ", ".join(label_of(dataclasses.replace(q, multi=False), v) for v in value)
    for label, v in zip(q.options, q.values, strict=True):
        if type(v) is type(value) and v == value:
            return label
    return json.dumps(value, ensure_ascii=False)


def _flag(name: str | None, flags: dict[str, bool]) -> bool:
    return bool(flags.get(name, False)) if name else True


def in_play(q: Question, flags: dict[str, bool]) -> bool:
    """The question exists for this pack (section 06: a pack without a UI has no F questions)."""
    return _flag(q.only_if, flags)


def asked(q: Question, flags: dict[str, bool]) -> bool:
    """Asked in v0: the core, plus detailed questions that are core for this pack."""
    return in_play(q, flags) and (q.tier == "core" or (q.core_if is not None and _flag(q.core_if, flags)))


def _answered(draft: dict[str, Any], qid: str) -> bool:
    return "nevers" in draft if qid == "B3" else qid in draft.get("answers", {})


def shown_questions(questions: list[Question], answers: dict[str, Any]) -> list[Question]:
    """The questions as the owner sees them: the recommended option first, with its why."""
    out = []
    for q in questions:
        label = recommended(q, answers)
        if label is None or not q.options:
            out.append(q)
            continue
        i = q.options.index(label)
        order = [i] + [j for j in range(len(q.options)) if j != i]
        out.append(
            dataclasses.replace(
                q,
                options=[q.options[j] for j in order],
                values=[q.values[j] for j in order],
                recommend=label,
                why=_why(q, answers),
            )
        )
    return out


def next_questions(draft: dict[str, Any], pack: Pack) -> list[Question]:
    """The next round: an open question alone (describe first), else up to 4 unlocked choices."""
    flags = dict(pack.flags)
    waiting = [
        q
        for q in _questions()
        if asked(q, flags) and not _answered(draft, q.id) and all(_answered(draft, d) for d in q.depends_on)
    ]
    if not waiting:
        return []
    batch = [waiting[0]] if waiting[0].open else [q for q in waiting if not q.open][:MAX_ROUND]
    return shown_questions(batch, draft.get("answers", {}))


def question_tool_json(questions: list[Question]) -> dict[str, Any]:
    """`rekha interview next` output: the shape the question tool takes, plus ids."""
    shown = []
    for q in questions:
        options = [
            {"label": label + (RECOMMENDED if i == 0 else ""), "description": (q.why or "") if i == 0 else ""}
            for i, label in enumerate(q.options)
        ]
        shown.append(
            {
                "id": q.id,
                "header": q.header,
                "question": q.text,
                "open": q.open,
                "multiSelect": q.multi,
                "options": options,
            }
        )
    return {"done": not questions, "questions": shown}


# --- answers ------------------------------------------------------------------------------------


def _plain_label(text: str) -> str:
    return text[: -len(RECOMMENDED)] if text.endswith(RECOMMENDED) else text


class _Unknown:
    pass


_UNKNOWN = _Unknown()


def _one_value(q: Question, given: Any) -> Any:
    if isinstance(given, str) and _plain_label(given) in q.options:
        value = q.values[q.options.index(_plain_label(given))]
        if value == NAMED:
            raise InterviewError(
                f"{q.id}: “{_plain_label(given)}” means the owner names them. "
                f"Fix: answer {q.id} with the value itself, for example a JSON list."
            )
        return copy.deepcopy(value)
    for value in q.values:
        if value != NAMED and type(value) is type(given) and value == given:
            return copy.deepcopy(value)
    return _UNKNOWN


def typed_value(qid: str, text: str) -> Any:
    """An answer as typed on the command line: JSON, or plain words taken as text. The name (A0) is
    always text, so a product called `2048` or `true` is that name, not a number or a yes."""
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return text
    if qid == "A0" and (value is None or isinstance(value, (bool, int, float))):
        return text
    return value


def normalize(q: Question, given: Any) -> Any:
    """An answer as the profile stores it. Accepts an option's label (with or without
    "(Recommended)") or its stored value."""
    if q.open:
        return given.strip(" ") if q.id == "A0" and isinstance(given, str) else given  # the name: no edge spaces
    offered = "; ".join(f"“{label}”" for label in q.options)
    not_offered = InterviewError(
        f"{q.id}: {json.dumps(given, ensure_ascii=False)} isn't one of the options. Fix: answer with one of {offered}."
    )
    if q.multi:
        if not isinstance(given, list):
            raise InterviewError(
                f"{q.id} takes a list (several options may be picked). Fix: answer like [“{q.options[0]}”]."
            )
        picked: list[Any] = []
        for item in given:
            value = _one_value(q, item)
            if value is _UNKNOWN:
                raise not_offered
            if isinstance(value, list):  # the "None" option
                if len(given) > 1:
                    raise InterviewError(
                        f"{q.id}: “None” can't be picked with other options. Fix: pick one or the other."
                    )
                return []
            if value not in picked:
                picked.append(value)
        return [v for v in q.values if v in picked]
    value = _one_value(q, given)
    if value is _UNKNOWN:
        if NAMED in q.values:
            return given  # the owner named it; the profile schema checks its shape
        raise not_offered
    return value


def _backup(path: Path) -> Path:
    return path.with_name(path.name.removesuffix(".json") + ".backup.json")


def _new_draft() -> dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "answers": {}, "sources": {}}


def read_draft(path: Path) -> dict[str, Any]:
    """The saved draft, or a new one. A draft that can't be read stops with what to do."""
    path = Path(path)
    if not path.exists():
        return _new_draft()
    backup = _backup(path)
    restore = (
        f"restore the last good draft: cp {backup} {path}"
        if backup.exists()
        else "restore it from your own copy (no last good draft was kept)"
    )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        detail = f"{e.msg}, line {e.lineno}" if isinstance(e, json.JSONDecodeError) else "not UTF-8 text"
        data = None
    else:
        detail = "it must hold one JSON object"
    if not isinstance(data, dict):
        raise InterviewError(
            f"Rekha can't read the draft {path} ({detail}). "
            f"Fix: start again (delete it and run the interview again), or {restore}."
        )
    problems = validate_profile(data, draft=True)
    if problems:
        lines = "\n".join(format_problem(p) for p in problems)
        raise InterviewError(
            f"Rekha can't read the draft {path}: it has problems.\n{lines}\n"
            f"Fix: correct them, start again (delete it), or {restore}."
        )
    data.setdefault("answers", {})
    data.setdefault("sources", {})
    return data


def _write_draft(path: Path, draft: dict[str, Any]) -> None:
    text = dump_profile(draft)
    atomic_write_text(path, text)
    atomic_write_text(_backup(path), text)  # the last good draft, in case the draft is damaged later


def _number_nevers(nevers: Any) -> list[dict[str, Any]]:
    if not isinstance(nevers, list) or not all(isinstance(n, dict) for n in nevers):
        raise InterviewError(
            'B3 takes a list of nevers, each like {"text": …, "capability": …, "params": {…}}. '
            "Fix: answer with a JSON list."
        )
    out = []
    for i, never in enumerate(nevers, 1):
        item: dict[str, Any] = {"id": f"R-NEVER-{i}"}
        item |= {k: never[k] for k in ("text", "capability", "params", "reason") if k in never}
        item |= {k: v for k, v in never.items() if k not in item}
        out.append(item)
    return out


def record_answer(draft_path: Path, qid: str, value: Any, *, source: str = "owner") -> None:
    """Save one answer to the draft at once (temp file + rename). `qid` is a question id, or
    `modules` for the module map (SQ1). B3's answer is the list of nevers; the script numbers them."""
    if source not in SOURCES:
        raise InterviewError(f"Source {source!r} isn't one of {', '.join(SOURCES)}. Fix: use one of them.")
    draft_path = Path(draft_path)
    draft = read_draft(draft_path)
    if qid == "modules":
        draft["modules"] = value
    elif qid == "B3":
        draft["nevers"] = _number_nevers(value)
        draft["sources"]["B3"] = source
    else:
        q = question(qid)
        stored = normalize(q, value)
        draft["answers"][qid] = stored
        draft["sources"][qid] = source
        if qid == "B1":
            draft["strictness"] = stored  # strictness always equals B1
    problems = validate_profile(draft, draft=True)
    if problems:
        lines = "\n".join(format_problem(p) for p in problems)
        raise InterviewError(f"{qid} wasn't saved:\n{lines}")
    _write_draft(draft_path, draft)


# --- completing, playback, confirm, replay -----------------------------------------------------


@dataclass
class _Completed:
    answers: dict[str, Any]
    sources: dict[str, str]
    missing: list[str]


def _complete(draft: dict[str, Any], pack: Pack) -> _Completed:
    """The draft with every unanswered question that has a recommendation filled in (skip)."""
    flags = dict(pack.flags)
    given, given_sources = draft.get("answers", {}), draft.get("sources", {})
    answers: dict[str, Any] = {}
    sources: dict[str, str] = {}
    missing: list[str] = []
    for q in _questions():
        if q.id == "B3":
            if "nevers" in draft:
                sources["B3"] = given_sources.get("B3", "owner")
            else:
                missing.append("B3")
            continue
        if not in_play(q, flags):
            continue
        if q.id in given:
            answers[q.id] = copy.deepcopy(given[q.id])
            sources[q.id] = given_sources.get(q.id, "owner")
            continue
        value = default_value(q, given | answers)
        if value is NO_VALUE:
            missing.append(q.id)
        else:
            answers[q.id] = value
            sources[q.id] = "default"
    return _Completed(answers, sources, missing)


def _missing_message(missing: list[str], has_modules: bool) -> str:
    lines = ["Can't confirm yet: these have no answer."]
    for qid in missing:
        q = question(qid)
        if qid in ("B3", "H1"):
            fix = (
                f"record the owner's answer, or your proposals: rekha interview answer {qid} '<json>' --source default"
            )
        else:
            fix = f"ask it, then: rekha interview answer {qid} '<json>'"
        lines.append(f"- {qid} ({q.header}): an open question; it can't be skipped. Fix: {fix}.")
    if not has_modules:
        lines.append(
            "- modules: the module map (layers, first module, first feature). Fix: record it: "
            'rekha interview answer modules \'{"layers": [["…"]], "first": "…", "first_feature": "…"}\'.'
        )
    return "\n".join(lines)


def _created(created: str | date | None) -> str:
    if created is None:
        return date.today().isoformat()
    if isinstance(created, date):
        return created.isoformat()
    try:
        return date.fromisoformat(created).isoformat()
    except ValueError:
        raise InterviewError(f"{created!r} isn't a date. Fix: use YYYY-MM-DD.") from None


def _profile_data(draft: dict[str, Any], done: _Completed, pack: Pack, created: str) -> dict[str, Any]:
    data: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "rekha_version": __version__,
        "pack": pack.name,
        "adapters": list(draft.get("adapters", DEFAULT_ADAPTERS)),
        "answers": done.answers,
        "sources": done.sources,
        "strictness": done.answers.get("B1"),
        "nevers": copy.deepcopy(draft.get("nevers", [])),
        "modules": copy.deepcopy(draft.get("modules", {})),
        "versions": dict(pack.versions),  # SQ2: the pack's exact pins, copied once
        "limits": DEFAULT_LIMITS | draft.get("limits", {}),
        "created": created,
    }
    if draft.get("identities"):
        data["identities"] = dict(draft["identities"])
    return data


def confirm(draft_path: Path, profile_path: Path, pack: Pack, *, created: str | date | None = None) -> Profile:
    """Turn the draft into the profile: unanswered questions take their recommendation (marked
    default); open questions and the module map must be answered. The draft is then removed."""
    draft_path, profile_path = Path(draft_path), Path(profile_path)
    if not draft_path.exists():
        raise InterviewError(f"There's no draft at {draft_path}. Fix: run the interview first.")
    draft = read_draft(draft_path)
    done = _complete(draft, pack)
    if done.missing or "modules" not in draft:
        raise InterviewError(_missing_message(done.missing, "modules" in draft))
    data = _profile_data(draft, done, pack, _created(created))
    problems = validate_profile(data) or pack_name_problems(data, pack)
    if problems:
        raise ProfileError(problems)
    atomic_write_text(profile_path, dump_profile(data))
    draft_path.unlink()
    _backup(draft_path).unlink(missing_ok=True)
    return Profile.from_dict(data)


def _provisional(draft: dict[str, Any], pack: Pack) -> Profile:
    """A profile from a draft that may be unfinished, for the playback."""
    done = _complete(draft, pack)
    answers = {"A2": [], "H1": []} | done.answers
    data = _profile_data(draft, _Completed(answers, done.sources, []), pack, created="")
    data["strictness"] = answers.get("B1", "high")
    data["modules"] = draft.get("modules", {"layers": [], "first": "", "first_feature": ""})
    return Profile.from_dict(data)


def playback(draft: dict[str, Any], pack: Pack) -> dict[str, Any]:
    """The one-page playback (sections 02 and 03): read it back, then ask what's wrong or missing."""
    profile = _provisional(draft, pack)
    given = draft.get("answers", {})
    sources = draft.get("sources", {})
    answers = profile.answers
    defaulted: dict[str, Any] = {}
    for q in _questions():
        if q.id == "B3" or q.id not in answers:
            continue
        if q.id in given and sources.get(q.id, "owner") != "default":
            continue
        if q.id not in given and default_value(q, answers) is NO_VALUE:
            continue
        reason = (
            "v0 asks only the core questions"
            if not asked(q, dict(pack.flags))
            else ("chosen as a default" if q.id in given else "not answered, so the recommendation is used")
        )
        defaulted[q.id] = {
            "header": q.header,
            "answer": label_of(q, answers[q.id]),
            "why": f"Rekha default, because {reason}",
        }
    rules = resolve_rules(profile, pack)
    flags = profile_flags(profile, pack)

    def shown(qid: str) -> dict[str, Any]:
        value = answers.get(qid)
        return {"value": value, "label": label_of(question(qid), value) if value is not None else None}

    return {
        "product": {
            "name": given.get("A0"),
            "what": given.get("A1"),
            "users": given.get("A2", []),
            "first_flow": given.get("A3"),
            "modules": draft.get("modules"),
            "critical": given.get("H1", []),
        },
        "stage": shown("S1"),
        "strictness": shown("B1"),
        "rules": [
            {
                "id": r.id,
                "text": r.text,
                "source": r.source,
                "checks": [c.capability for c in r.checks],
                "state": r.state,
                "reason": r.reason,
                "missing": r.missing,
            }
            for r in rules
        ],
        "decides": label_of(question("C1"), answers["C1"]) if "C1" in answers else None,
        "merges": label_of(question("C2"), answers["C2"]) if "C2" in answers else None,
        "ask_first": derive(profile, flags=flags).ask_first,
        "stack": {"pack": pack.name, "versions": dict(pack.versions)},
        "derived": dataclasses.asdict(derive(profile, flags=flags)),
        "defaulted": defaulted,
        "standing": _standing(pack, answers.get("C2")),
        "go_aheads": _go_aheads(answers.get("B1"), answers.get("C2")),
    }


def _go_aheads(level: Any, merges: Any) -> dict[str, Any] | None:
    """What the owner's yes takes (R056, R061): said when an agent merges at Medium or High, and at High."""
    agent_merges = merges == "agent" and level in ("medium", "high")
    if not agent_merges and level != "high":
        return None
    parts = [
        "When you say yes in chat, the agent writes your words down as a decision, and the guard checks that you "
        "really typed them, in that conversation, in answer to that question."
    ]
    if agent_merges:
        parts.append(
            "Because you chose that an agent merges, a pull request that records a decision no longer waits for "
            "your review. `make health` lists every decision merged since you last looked, so you can read them "
            "later. Changes to the agent's own rules (the guard, the checks, the workflows) still wait for you."
        )
    if level == "high":
        parts.append(
            "For anything on your ask-first list, the pull request also waits for one comment from you on GitHub, "
            "`yes` and the decision's number. Your chat yes lets the agent keep working meanwhile."
        )
    return {"title": "Your go-aheads", "text": " ".join(parts)}


def _standing(pack: Pack, merges: Any) -> dict[str, Any] | None:
    """The standing go-aheads the pack seeds (R058), and who merges the pull requests under them (R063)."""
    if not pack.standing:
        return None
    unattended = pack.standing.get("unattended", [])
    if merges == "person" or not unattended:
        who = "You merge each of these pull requests yourself."
    else:
        who = (
            f"The ones under {_joined(unattended)} merge on their own once the checks pass; you merge the GitHub "
            "Actions updates yourself."
        )
    return {
        "title": "Standing go-aheads Rekha starts you with",
        "decisions": list(pack.standing["decisions"]),
        "text": f"{pack.standing['says']} {who} Delete a decision's file, with a decision of its own, to take it back.",
    }


def _joined(items: list[str]) -> str:
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def replay(answers_path: Path, out_dir: Path, pack: Pack, *, created: str | date | None = None) -> Profile:
    """`rekha interview --answers FILE --out DIR`: replay an answers file without the question
    tool, through the same steps as the live interview, into DIR/.rekha/profile.json."""
    answers_path, out_dir = Path(answers_path), Path(out_dir)
    try:
        data = json.loads(answers_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise InterviewError(f"The answers file {answers_path} doesn't exist. Fix: check the path.") from None
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise InterviewError(f"The answers file {answers_path} isn't valid JSON. Fix: correct it.") from None
    if not isinstance(data, dict):
        raise InterviewError(f"The answers file {answers_path} must hold one JSON object. Fix: correct it.")
    unknown = sorted(set(data) - ANSWER_FILE_KEYS)
    if unknown:
        raise InterviewError(
            f"The answers file has unknown key {', '.join(unknown)}. "
            f"Fix: use only {', '.join(sorted(ANSWER_FILE_KEYS))}."
        )
    profile_path = out_dir / PROFILE
    if profile_path.exists():
        raise InterviewError(
            f"{out_dir} already has a profile ({profile_path}). Fix: replay into an empty folder, or remove it first."
        )
    draft_path = out_dir / DRAFT
    draft_path.unlink(missing_ok=True)
    _backup(draft_path).unlink(missing_ok=True)
    sources = data.get("sources", {})
    given = data.get("answers", {})
    if not isinstance(given, dict) or not isinstance(sources, dict):
        raise InterviewError("`answers` and `sources` must be JSON objects. Fix: correct the answers file.")
    order = {q.id: i for i, q in enumerate(_questions())}
    for qid in sorted(given, key=lambda k: (order.get(k, len(order)), k)):
        record_answer(draft_path, qid, given[qid], source=sources.get(qid, "owner"))
    if "nevers" in data:
        record_answer(draft_path, "B3", data["nevers"], source=sources.get("B3", "owner"))
    if "modules" in data:
        record_answer(draft_path, "modules", data["modules"])
    return confirm(draft_path, profile_path, pack, created=created)


def fill_defaults(answers: dict[str, Any], flags: dict[str, bool]) -> dict[str, Any]:
    """Every answer in play for a pack with these flags, in question order: the given ones, plus
    the recommendation (or default) for each one not given. Open questions with no default stay out."""
    out: dict[str, Any] = {}
    for q in _questions():
        if q.id == "B3" or not in_play(q, flags):
            continue
        if q.id in answers:
            out[q.id] = copy.deepcopy(answers[q.id])
            continue
        value = default_value(q, answers | out)
        if value is not NO_VALUE:
            out[q.id] = value
    for qid, value in answers.items():  # anything else the profile holds stays as it is
        out.setdefault(qid, copy.deepcopy(value))
    return out

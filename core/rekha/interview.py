"""The interview as data (section 03): what to ask next, saving each answer at once, the playback,
and turning the draft into `.rekha/profile.json`. The questions live in `core/interview.toml`."""

from __future__ import annotations

import copy
import dataclasses
import functools
import json
import re
import shlex
import tomllib
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from rekha import CORE, __version__
from rekha.derive import derive
from rekha.fsutil import atomic_write_text
from rekha.nevers import cant_see, looks_for, never_problems
from rekha.pack import Pack
from rekha.preflight import has_commit
from rekha.profile import (
    DEFAULT_LIMITS,
    SCHEMA_VERSION,
    Profile,
    ProfileError,
    answer_is_list,
    dump_profile,
    format_problem,
    no_deciding_later,
    pack_name_problems,
    proposed_critical,
    read_json_object,
    v0_defaults,
    validate_profile,
)
from rekha.rules import profile_flags, resolve_rules, unchecked_rules

DRAFT = Path(".rekha/profile.draft.json")
PROFILE = Path(".rekha/profile.json")
DEFAULT_PACK = "django-react"
DEFAULT_ADAPTERS = ["claude", "codex", "cursor", "gemini"]  # every repo: nobody knows who will open it, or with what
SOURCES = ("owner", "default")
MAX_ROUND = 4  # the question tool's limit
RECOMMENDED = " (Recommended)"
NAMED = "*"  # an option whose answer the owner names (a list, say)
ANSWER_FILE_KEYS = {"answers", "nevers", "modules", "sources", "pack"}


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
    only_if_answer: str | None = None
    ask_if: list[dict[str, Any]] = field(default_factory=list)  # asked only when one of these holds; [] = always
    default: Any = None  # what not answering records (an open question's value, B6's "basics"); None = no default
    default_why: str | None = None  # why a skip records that (C2), for the playback
    proposed: str | None = None  # an open question Rekha proposes an answer for (H1), said in words
    example: Any = None  # for a list in the owner's own words: a value a refusal shows after "like:"
    descriptions: list[str] = field(default_factory=list)  # one line per option, for the question tool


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
                only_if_answer=row.get("only_if_answer"),
                ask_if=list(row.get("ask_if", [])),
                default=row.get("default"),
                default_why=row.get("default_why"),
                proposed=row.get("proposed"),
                example=row.get("example"),
                descriptions=list(row.get("descriptions", [])),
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


def _holds(when: dict[str, Any], answers: dict[str, Any]) -> bool:
    """Every answer named is this value or, for a list of several (B2), has it in it."""
    return all(v in given if isinstance(given := answers.get(k), list) else given == v for k, v in when.items())


def _matching_rule(q: Question, answers: dict[str, Any]) -> dict[str, Any] | None:
    for rule in q.recommend_if:
        if _holds(rule["when"], answers):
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
    """What skipping `q` records: its own default if it has one, else the recommendation, else NO_VALUE."""
    if q.default is not None:
        return copy.deepcopy(q.default)
    if q.open:
        return NO_VALUE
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
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def _flag(name: str | None, flags: dict[str, bool]) -> bool:
    return bool(flags.get(name, False)) if name else True


def in_play(q: Question, flags: dict[str, bool], answers: dict[str, Any]) -> bool:
    """The question exists for this pack (section 06: a pack without a UI has no F questions) and these answers
    (B6 only when B2 names some sensitive data)."""
    return _flag(q.only_if, flags) and (q.only_if_answer is None or bool(answers.get(q.only_if_answer)))


def asked(q: Question, flags: dict[str, bool], answers: dict[str, Any] | None = None) -> bool:
    """Asked in v0: the core, detailed questions that are core for this pack, and the 6 more when the owner
    said yes to G1 (R069). B6 only where it matters (`ask_if`, R084)."""
    if not in_play(q, flags, answers or {}):
        return False
    if q.ask_if and not any(_holds(when, answers or {}) for when in q.ask_if):
        return False
    if q.tier == "more":
        return (answers or {}).get("G1") is True
    return q.tier == "core" or (q.core_if is not None and _flag(q.core_if, flags))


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
                descriptions=[q.descriptions[j] for j in order] if q.descriptions else [],
                recommend=label,
                why=_why(q, answers),
            )
        )
    return out


def next_questions(draft: dict[str, Any], pack: Pack) -> list[Question]:
    """The next round: an open question alone (describe first), else up to 4 unlocked choices."""
    flags = dict(pack.flags)
    given = draft.get("answers", {})
    questions = _questions()
    not_asked = {q.id for q in questions if not asked(q, flags, given)}  # a question that isn't asked never blocks
    waiting = [
        q
        for q in questions
        if asked(q, flags, given)
        and not _answered(draft, q.id)
        and all(_answered(draft, d) or d in not_asked for d in q.depends_on)
    ]
    if not waiting:
        return []
    batch = [waiting[0]] if waiting[0].open else [q for q in waiting if not q.open][:MAX_ROUND]
    return shown_questions(batch, draft.get("answers", {}))


def proposals(draft: dict[str, Any]) -> dict[str, Any]:
    """What Rekha proposes for the open questions it has a proposal for (H1: the modules the nevers name)."""
    answers = draft.get("answers", {})
    return {"H1": proposed_critical(draft.get("nevers", []), draft.get("modules", {}), answers.get("B5", []))}


def question_tool_json(questions: list[Question], proposed: dict[str, Any] | None = None) -> dict[str, Any]:
    """`rekha interview next` output: the shape the question tool takes, plus ids. An open question Rekha
    has a proposal for carries it (`proposal`), for the init skill to offer."""
    shown = []
    for q in questions:
        said = q.descriptions or [""] * len(q.options)
        options = [  # the recommended option first, with why it matters; each other with what it means
            {"label": label + (RECOMMENDED if i == 0 else ""), "description": (q.why or said[0]) if i == 0 else said[i]}
            for i, label in enumerate(q.options)
        ]
        item = {
            "id": q.id,
            "header": q.header,
            "question": q.text,
            "open": q.open,
            "multiSelect": q.multi,
            "options": options,
        }
        if q.proposed is not None and proposed is not None and q.id in proposed:
            item["proposal"] = {"value": proposed[q.id], "from": q.proposed}
        shown.append(item)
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
        if value == NAMED and isinstance(q.example, str):
            raise InterviewError(
                f"{q.id}: this one needs the owner's own words. Fix: ask for them and save them word for word, "
                f"like: {answer_command(q.id, q.example)}"
            )
        if value == NAMED:
            raise InterviewError(
                f"{q.id}: {json.dumps(_plain_label(given), ensure_ascii=False)} means the owner names them. "
                f"Fix: answer with the names themselves, as a JSON list, like: {answer_command(q.id, q.example)}"
            )
        return copy.deepcopy(value)
    for value in q.values:
        if value != NAMED and type(value) is type(given) and value == given:
            return copy.deepcopy(value)
    return _UNKNOWN


def answer_command(qid: str, value: Any) -> str:
    """A whole `rekha interview answer` command for `value`, quoted for the shell, to copy from a refusal."""
    return f"rekha interview answer {qid} {shlex.quote(json.dumps(value, ensure_ascii=False))}"


def _as_list(q: Question, given: Any) -> list[Any] | None:
    """What was given, read as the list `q` takes, or None when Rekha can't read it as one: several choices as
    the question tool gives them (the labels joined by commas), a list the owner names as words between commas,
    the critical modules as words (code names, like the users), the field's words one to a line."""
    if not isinstance(given, str) or not given.strip():
        return None
    if q.options:
        whole = _plain_label(given.strip())
        parts = [whole] if whole in q.options else [_plain_label(p.strip()) for p in given.split(",")]
        labels = [p for p in parts if p in q.options and q.values[q.options.index(p)] != NAMED]
        if len(labels) == len(parts):
            return list(dict.fromkeys(labels))
        if NAMED in q.values and not q.multi and not any(p in q.options for p in parts):
            return [p for p in parts if p] or None
        return None
    if q.id == "H1":
        return user_names(given) or None
    return [line.strip() for line in given.splitlines() if line.strip()]


def _list_fix(q: Question, given: Any) -> str:
    """A refusal's `Fix:` for a list answer: the command that saves what was given, where Rekha can read it;
    otherwise a command with an example value, offered after "like:" so nobody takes it for the answer."""
    value = _as_list(q, given)
    if value is not None:
        return f"Fix: {answer_command(q.id, value)}"
    if q.multi:
        return f"Fix: give the labels picked as a JSON list, like: {answer_command(q.id, [q.options[0]])}"
    return f"Fix: give the list as JSON, like: {answer_command(q.id, q.example)}"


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


def code_name(text: str) -> str:
    """Plain words as a code name: `Shop owner` -> `shop_owner`."""
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", folded.lower()).strip("_")


NOT_A_NAME = ("i", "me", "myself", "us", "we")  # true of the one who answers, and of nobody who reads the code


def user_names(given: Any) -> Any:
    """A2 as code names. Plain words are taken too: "Reception, porters and admins" (or a list of such
    words) gives `reception`, `porters`, `admins`. Anything else is left for the profile check to refuse."""
    items = [given] if isinstance(given, str) else given
    if not isinstance(items, list) or not all(isinstance(i, str) for i in items):
        return given
    out: list[str] = []
    for item in items:
        for part in re.split(r",|;|\n|/|&|\band\b", item):
            name = code_name(part) if part.strip() else ""
            if name and name not in out:
                out.append(name)
    return out


def _lost_letters(text: str) -> bool:
    """Letters a code name can't hold, which `code_name` would leave out: another script's, or ß and ł."""
    plain = unicodedata.normalize("NFKD", text)
    return any(c.isalnum() and not c.isascii() for c in plain)


def _refuse_lost_names(given: Any) -> None:
    """A2 in another script: dropping the word would drop that kind of user, so the agent gives the code name."""
    items = [given] if isinstance(given, str) else given if isinstance(given, list) else []
    if own := [n for n in user_names(items) if n in NOT_A_NAME]:
        raise InterviewError(
            f"A2: `{own[0]}` says who is answering, not what they do there, and it becomes a role in the app. Fix: "
            f"name the role, like: {answer_command('A2', ['owner', 'customer'])}"
        )
    lost = [p.strip() for i in items if isinstance(i, str) for p in re.split(r"[,;\n/&]", i) if _lost_letters(p)]
    if lost:
        raise InterviewError(
            f"A2: {', '.join(f'`{name}`' for name in lost)} can't become a code name, which has only the letters a to "
            "z. Fix: give every kind of user a short name in those letters, in the order the owner named them, like: "
            f"{answer_command('A2', ['shop_owner', 'customer'])}"
        )


def normalize(q: Question, given: Any) -> Any:
    """An answer as the profile stores it. Accepts an option's label (with or without
    "(Recommended)") or its stored value."""
    if q.id == "A2":
        _refuse_lost_names(given)
        return user_names(given)
    if answer_is_list(q.id) and isinstance(given, str) and not (NAMED in q.values and _plain_label(given) in q.options):
        raise InterviewError(
            f"{q.id} takes a JSON list{' (several options may be picked)' if q.multi else ''}. {_list_fix(q, given)}"
        )
    if q.open:
        return given.strip(" ") if q.id == "A0" and isinstance(given, str) else given  # the name: no edge spaces
    offered = ", ".join(json.dumps(label, ensure_ascii=False) for label in q.options)
    if q.multi:
        not_offered = InterviewError(
            f"{q.id}: {json.dumps(given, ensure_ascii=False)} isn't a list of the options' labels ({offered}). "
            f"{_list_fix(q, given)}"
        )
    else:
        not_offered = InterviewError(
            f"{q.id}: {json.dumps(given, ensure_ascii=False)} isn't one of the options. "
            f"Fix: answer with one of {offered}."
        )
    if q.multi:
        if not isinstance(given, list):
            raise not_offered
        picked: list[Any] = []
        for item in given:
            value = _one_value(q, item)
            if value is _UNKNOWN:
                raise not_offered
            if isinstance(value, list):  # the "None" option
                if len(given) > 1:
                    raise InterviewError(
                        f'{q.id}: "None" can\'t be picked with other options. Fix: pick one or the other.'
                    )
                return []
            if value not in picked:
                picked.append(value)
        return [v for v in q.values if v in picked]
    if NAMED in q.values and isinstance(given, str):  # an option typed by hand is that option, not the owner's words
        given = next((label for label in q.options if label.casefold() == given.strip().casefold()), given)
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
    return no_deciding_later(data)


def _write_draft(path: Path, draft: dict[str, Any]) -> None:
    text = dump_profile(draft)
    atomic_write_text(path, text)
    atomic_write_text(_backup(path), text)  # the last good draft, in case the draft is damaged later


def _number_nevers(nevers: Any) -> list[dict[str, Any]]:
    if not isinstance(nevers, list) or not all(isinstance(n, dict) for n in nevers):
        example = [{"text": "Never delete an order", "capability": "prose-only", "reason": "no check fits yet"}]
        raise InterviewError(
            "B3 takes a JSON list of nevers, each with its text, its kind of check and the check's params "
            "(a prose-only never has a reason instead). Fix: give the list as JSON, like: "
            f"{answer_command('B3', example)}"
        )
    out = []
    for i, never in enumerate(nevers, 1):
        item: dict[str, Any] = {"id": f"R-NEVER-{i}"}
        item |= {k: never[k] for k in ("text", "capability", "params", "reason") if k in never}
        item |= {k: v for k, v in never.items() if k not in item}
        out.append(item)
    return out


NAMES_CODE = ("A2", "modules")  # the answers whose names become code: checked against the pack's reserved names
PACK_CHECKED = (*NAMES_CODE, "B3")  # and the nevers: a check that can't keep one is refused at once (R080)


def record_answer(
    draft_path: Path,
    qid: str,
    value: Any,
    *,
    source: str = "owner",
    pack: Pack | None = None,
    stack: str | None = None,
) -> None:
    """Save one answer to the draft at once (temp file + rename). `qid` is a question id, or
    `modules` for the module map (SQ1). B3's answer is the list of nevers; the script numbers them. With the
    `pack`, a name its stack already uses is refused now, not at `confirm`, after the owner's yes; so is a never
    whose check wouldn't catch what it names (R080). `stack` is the pack named with this answer: the draft keeps it."""
    if source not in SOURCES:
        raise InterviewError(f"Source {source!r} isn't one of {', '.join(SOURCES)}. Fix: use one of them.")
    draft_path = Path(draft_path)
    refuse_if_confirmed(draft_path.with_name(PROFILE.name), "so its answers are fixed and no new draft is started")
    draft = read_draft(draft_path)
    if stack is not None:
        draft["pack"] = stack
    if qid == "modules":
        draft["modules"] = value
        if source == "default":  # R073: the agent's proposal, shown as proposed in the playback
            draft["sources"]["modules"] = source
        else:
            draft["sources"].pop("modules", None)  # the owner's own map: no entry, as before
    elif qid == "B3":
        draft["nevers"] = _number_nevers(value)
        draft["sources"]["B3"] = source
    else:
        q = question(qid)
        stored = normalize(q, value)
        draft["answers"][qid] = stored
        draft["sources"][qid] = source
        no_deciding_later(draft)
    problems = validate_profile(draft, draft=True)
    # With another stack named, what was saved before is checked against it too.
    if not problems and pack is not None and (stack or qid in NAMES_CODE):
        problems = pack_name_problems(draft, pack)
    if not problems and pack is not None and (stack or qid == "B3"):
        problems = never_problems(draft.get("nevers", []), pack)
    if problems:
        lines = "\n".join(format_problem(p) for p in problems)
        if qid == "modules" and any(
            "isn't in modules.layers" in p.message for p in problems if p.path[:7] != "modules"
        ):
            lines += (
                "\nTo rename a module: save the map with both names in it, save the answers above with the new name, "
                "then save the map without the old one."
            )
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
        if not in_play(q, flags, given | answers):
            continue
        if q.id in given:
            answers[q.id] = copy.deepcopy(given[q.id])
            sources[q.id] = given_sources.get(q.id, "owner")
            continue
        if q.id in (proposed := proposals(draft)) and not asked(q, flags, given):
            answers[q.id] = proposed[q.id]  # not asked: Rekha's proposal from the other answers (R069)
            sources[q.id] = "default"
            continue
        value = default_value(q, given | answers)
        if value is NO_VALUE:
            if q.tier != "more" or asked(q, flags, given):  # one of the 6 more, not taken up, may stay out
                missing.append(q.id)
        else:
            answers[q.id] = value
            sources[q.id] = "default"
    if given_sources.get("modules") == "default" and "modules" in draft:
        sources["modules"] = "default"
    return _Completed(answers, sources, missing)


def completed(data: dict[str, Any], pack: Pack) -> tuple[dict[str, Any], dict[str, str]]:
    """The answers and their sources of a profile, as `confirm` would complete them today."""
    done = _complete(data, pack)
    return done.answers, done.sources


def unanswered(data: dict[str, Any], pack: Pack) -> list[Question]:
    """The questions a profile needs an answer to, has none for, and has no recommended one for."""
    return [question(qid) for qid in _complete(data, pack).missing]


def _missing_message(missing: list[str], has_modules: bool) -> str:
    lines = ["Can't confirm yet: these have no answer."]
    for qid in missing:
        q = question(qid)
        if qid == "B3" or q.proposed is not None:  # the owner keeps or changes what was proposed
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
        "nevers": copy.deepcopy(draft.get("nevers", [])),
        "modules": copy.deepcopy(draft.get("modules", {})),
        "versions": dict(pack.versions),  # SQ2: the pack's exact pins, copied once
        "limits": DEFAULT_LIMITS | draft.get("limits", {}),
        "created": created,
    }
    if draft.get("identities"):
        data["identities"] = dict(draft["identities"])
    return data


RENDER_NEXT = "rekha render --profile .rekha/profile.json"


def refuse_if_confirmed(profile_path: Path, so: str) -> None:
    """Once there is a profile the interview is over: `answer`, `next` and `confirm` stop here, and none of them
    starts a new draft or reads one left beside the profile."""
    profile_path = Path(profile_path)
    if not profile_path.exists():
        return
    draft = profile_path.with_name(DRAFT.name)
    left = f" The draft beside it ({draft.name}) is left from before and isn't read." if draft.exists() else ""
    raise InterviewError(
        f"The interview is already confirmed ({profile_path}), {so}.{left} Fix: carry on the setup with "
        f"`{RENDER_NEXT}`. Before the first commit a never's kind of check changes with `rekha interview never`. "
        "Any other answer changes once the repo is rendered, with `rekha change`."
    )


def confirm(draft_path: Path, profile_path: Path, pack: Pack, *, created: str | date | None = None) -> Profile:
    """Turn the draft into the profile: unanswered questions take their recommendation (marked
    default); open questions and the module map must be answered. The draft is then removed."""
    draft_path, profile_path = Path(draft_path), Path(profile_path)
    refuse_if_confirmed(profile_path, "so there is nothing to confirm")
    if not draft_path.exists():
        raise InterviewError(f"There's no draft at {draft_path}. Fix: run the interview first.")
    draft = read_draft(draft_path)
    done = _complete(draft, pack)
    if done.missing or "modules" not in draft:
        raise InterviewError(_missing_message(done.missing, "modules" in draft))
    data = _profile_data(draft, done, pack, _created(created))
    problems = validate_profile(data) or pack_name_problems(data, pack) or never_problems(data["nevers"], pack)
    if problems:
        raise ProfileError(problems)
    atomic_write_text(profile_path, dump_profile(data))
    draft_path.unlink()
    _backup(draft_path).unlink(missing_ok=True)
    return Profile.from_dict(data)


def how_checked(nevers: list[dict[str, Any]], pack: Pack) -> list[str]:
    """What each never's check looks for and misses, for the agent, as soon as the nevers are saved (R080)."""
    return [
        f"{n['id']} {found}. It can't see: {cant_see(n, nevers, pack)}."
        for n in nevers
        if (found := looks_for(n, pack)) is not None
    ]


def change_never(
    profile_path: Path,
    rule: str,
    capability: str,
    *,
    params: dict[str, Any] | None = None,
    reason: str | None = None,
    pack: Pack | None = None,
) -> dict[str, Any]:
    """`rekha interview never`: change one never's kind of check in a confirmed profile, on the owner's word.
    For the setup only: it refuses once the repo has a commit, and for an activated never (each is in force).
    Its id and text stay; `params` and `reason` are replaced by what is given. Only `nevers` changes, which the
    profile's hash leaves out (`UNHASHED` in tools/rules.py): the never's fingerprint changes instead, so the
    repo's checks say the profile and the rendered checks differ until the next render. Written only if the
    whole profile stays valid. Returns the changed never."""
    profile_path = Path(profile_path)
    if not profile_path.exists():
        if profile_path.with_name(DRAFT.name).exists():
            raise InterviewError(
                "The interview isn't confirmed yet, so the nevers are still B3's answer. Fix: change the never in "
                "the list and save the whole list again: rekha interview answer B3 '<the list, as JSON>'."
            )
        raise InterviewError(f"There's no profile at {profile_path}. Fix: run the interview first.")
    data = read_json_object(profile_path, what="profile")
    raw = data.get("nevers")
    nevers: list[Any] = raw if isinstance(raw, list) else []
    rid = f"R-NEVER-{rule}" if rule.isdigit() else rule
    ids = [n.get("id") if isinstance(n, dict) else None for n in nevers]
    if rid not in ids:
        known = ", ".join(str(i) for i in ids if i) or "none"
        raise InterviewError(f"There's no never {rid} in {profile_path}. Fix: use one of: {known}.")
    rows = [r for r in data.get("activated") or [] if isinstance(r, dict) and r.get("rule") == rid]
    in_force = None
    if rows:
        in_force = f"{rid} is activated"
    elif has_commit(profile_path.parent.parent):
        in_force = f"The setup here is committed, and {rid} with it"
    if in_force:
        raise InterviewError(
            f"{in_force}: it is in force in the repo, so changing its check takes a decision of its own. "
            "Fix: ask the owner, then change it in the repo with its add-check skill."
        )
    i = ids.index(rid)
    old = nevers[i]
    new: dict[str, Any] = {"id": rid, "text": old.get("text"), "capability": capability}
    if params is not None:
        new["params"] = params
    if reason is not None:
        new["reason"] = reason
    changed = {k: ([*nevers[:i], new, *nevers[i + 1 :]] if k == "nevers" else v) for k, v in data.items()}
    problems = validate_profile(changed)
    if not problems and pack is not None:
        problems = pack_name_problems(changed, pack) or [
            p for p in never_problems(changed["nevers"], pack) if f"[{i}]" in p.path
        ]
    if problems:
        raise ProfileError(problems)
    if new != old:
        atomic_write_text(profile_path, json.dumps(changed, indent=2, ensure_ascii=False) + "\n")
    return new


def _provisional(draft: dict[str, Any], pack: Pack) -> Profile:
    """A profile from a draft that may be unfinished (or from the confirmed profile), for the playback."""
    done = _complete(draft, pack)
    answers = {"A2": [], "H1": []} | done.answers
    data = _profile_data(draft, _Completed(answers, done.sources, []), pack, created="")
    data["modules"] = draft.get("modules", {"layers": [], "first": "", "first_feature": ""})
    if draft.get("activated"):  # a confirmed profile played back: a never switched on since isn't pending
        data["activated"] = copy.deepcopy(draft["activated"])
    return Profile.from_dict(data)


def playback(draft: dict[str, Any], pack: Pack) -> dict[str, Any]:
    """The one-page playback (sections 02 and 03): read it back, then ask what's wrong or missing."""
    draft = no_deciding_later(copy.deepcopy(draft))  # a confirmed profile is played back as it was saved
    profile = _provisional(draft, pack)
    given = draft.get("answers", {})
    sources = draft.get("sources", {})
    answers = profile.answers
    proposed = proposals(draft)
    defaulted: dict[str, Any] = {}
    fixed: dict[str, Any] = {}  # answers v0 refuses to change: what the CLI accepts decides, not a list here
    fixed_ids = v0_defaults()
    records_named = any(n.get("capability") == "immutable-record" for n in draft.get("nevers", []))
    for q in _questions():
        if q.id == "B3" or q.id not in answers:
            continue
        if q.id == "B5" and records_named and not answers[q.id]:
            continue  # a never already names the records that must not change: "Records: No" would contradict it
        if q.id in given and sources.get(q.id, "owner") != "default":
            continue
        if q.id not in given and q.id not in proposed and default_value(q, answers) is NO_VALUE:
            continue
        if q.id in proposed and q.id not in given:
            reason = f"it wasn't asked, so Rekha proposes {q.proposed or 'it'}"
        elif q.options and q.default is not None and q.id not in given:
            skipped = asked(q, dict(pack.flags), given)
            reason = (
                f"the question was skipped, and {q.default_why or 'everyone gets at least this'}"
                if skipped
                else "it wasn't asked, as no earlier answer calls for more"
            )
        elif q.tier == "more" and not asked(q, dict(pack.flags), given):
            reason = "you skipped the 6 more questions"
        elif not asked(q, dict(pack.flags), given):
            reason = "v0 asks only the core questions"
        else:
            reason = "chosen as a default" if q.id in given else "not answered, so the recommendation is used"
        (fixed if q.id in fixed_ids else defaulted)[q.id] = {
            "header": q.header,
            "answer": label_of(q, answers[q.id]),
            "why": f"Rekha default, because {reason}",
        }
        # the owner may never have seen this question (R084), or is about to keep less than Rekha suggests (R086)
        if q.ask_if or q.default_why:
            defaulted[q.id]["means"] = _means(q, answers)
    rules = resolve_rules(profile, pack)
    nevers = [n for n in draft.get("nevers", []) if isinstance(n, dict)]
    searched = {str(n.get("id")): looks_for(n, pack) for n in nevers}
    missed = {str(n.get("id")): cant_see(n, nevers, pack) for n in nevers}
    flags = profile_flags(profile, pack)

    def shown(qid: str) -> dict[str, Any]:
        value = answers.get(qid)
        return {"value": value, "label": label_of(question(qid), value) if value is not None else None}

    data = {
        "product": {
            "name": given.get("A0"),
            "what": given.get("A1"),
            "users": given.get("A2", []),
            "first_flow": given.get("A3"),
            "modules": draft.get("modules"),
            "modules_proposed": bool(draft.get("modules")) and sources.get("modules") == "default",
            "first_screen_for": profile.first_roles if draft.get("modules") else [],
            "critical": answers.get("H1", []),
            "critical_from": "owner" if "H1" in given and sources.get("H1", "owner") == "owner" else "proposed",
        },
        "stage": shown("S1"),
        "spec_gaps": shown("C3") if "C3" in answers else None,
        "data_safety": shown("B6") if "B6" in answers else None,
        "rules": [
            {
                "id": r.id,
                "text": r.text,
                "source": r.source,
                "proposed": r.source == "never" and sources.get("B3") == "default",  # R073
                "checks": [c.capability for c in r.checks],
                "kept_by": _kept_by(r.checks[0]) if r.source == "never" and r.checks else None,
                "looks_for": searched.get(r.id),  # what its check searches for, for the owner to correct (R080)
                "cant_see": missed.get(r.id),  # and what that misses
                "state": r.state,
                "reason": r.reason,
                "missing": r.missing,
            }
            for r in rules
        ],
        "dropped": [{"id": r.id, "text": r.text} for r in unchecked_rules(profile, pack) if r.whole],
        "partly": [
            {"id": r.id, "text": r.text, "missing": list(r.missing)}
            for r in unchecked_rules(profile, pack)
            if not r.whole
        ],
        "others": [
            {"header": q.header, "answer": label_of(q, answers[q.id]), "means": _in_words(q, answers[q.id])}
            for q in _questions()
            if q.id in given and q.id not in (*ON_THE_PAGE, *defaulted, *fixed) and q.id in answers
        ],
        "decides": label_of(question("C1"), answers["C1"]) if "C1" in answers else None,
        "merges": label_of(question("C2"), answers["C2"]) if "C2" in answers else None,
        "ask_first": derive(profile, flags=flags).ask_first,
        "stack": {"pack": pack.name, "versions": dict(pack.versions)},
        "derived": dataclasses.asdict(derive(profile, flags=flags)),
        "defaulted": defaulted,
        "fixed": fixed,
        "go_aheads": _go_aheads(answers.get("C2")),
    }
    data["page"] = playback_page(data)
    return data


def _means(q: Question, answers: dict[str, Any]) -> str:
    """What a defaulted choice means in a line, and what Rekha suggests where that is another option."""
    label = label_of(q, answers[q.id])
    if label not in q.options:
        return ""  # words of the owner's own say what they mean
    means = q.descriptions[q.options.index(label)].rstrip(".")
    better = recommended(q, answers)
    return means if better in (None, label) else f'{means}. Rekha suggests "{better}" here'


def _in_words(q: Question, value: Any) -> str:
    """What a yes or a no says about the app: "Jobs: No" alone can't be checked by its owner."""
    return q.descriptions[q.values.index(value)].rstrip(".") if isinstance(value, bool) and q.descriptions else ""


# Answers the repo doesn't follow as they are given: the page says what it really does, rather than read as
# something the owner is about to get. The alerts' other routes and the watchdog are v0.1.
REALLY = {
    "E8": "on GitHub, the nightly run opens an issue when something isn't right; without GitHub nothing runs at night "
    "until you switch it on with `make nightly-on`, and nothing alerts you"
}


# C2 can change later, both ways (R086): the words to say, by whether agents merge now.
SWITCH = {
    True: 'You can change this any time: tell the agent "from now on I want to approve every change"',
    False: 'You can change this any time: tell the agent "from now on let changes go in by themselves"',
}


# The answers with a line of their own on the page. Every other answer the owner gave is listed by its header: one that
# isn't read back can't be corrected.
ON_THE_PAGE = ("A0", "A1", "A2", "A3", "B3", "B6", "C2", "C3", "G1", "H1", "S1")


def _said(value: Any, empty: str = "not said yet") -> str:
    if isinstance(value, list):
        return ", ".join(str(v) for v in value) if value else empty
    return str(value) if value not in (None, "") else empty


def _plain(label: str) -> str:
    """A defaulted answer for the page: a list an open question holds reads as words, not as JSON."""
    try:
        value = json.loads(label) if label.startswith("[") else label
    except json.JSONDecodeError:
        return label
    return _said(value, "none") if isinstance(value, list) and all(isinstance(v, str) for v in value) else label


def playback_page(data: dict[str, Any]) -> list[str]:
    """The playback as one page of plain lines, in section 03's order, for the init skill to show (or to
    phrase in its own words) and for `rekha interview playback --text`. Everything comes from `data`."""
    product = data["product"]
    lines = [
        f"Name: {_said(product['name'])}",
        f"What it is: {_said(product['what'])}",
        f"Who uses it: {_said(product['users'])}",
        f"First flow: {_said(product['first_flow'], 'not said yet (agents ask when they build it)')}",
    ]
    lines += _module_lines(product.get("modules") or {}, bool(product.get("modules_proposed")))
    if product.get("first_screen_for"):
        lines.append(f"The first screen is on the menu of: {_said(product['first_screen_for'])}")
    critical = _said(product["critical"], "none")
    whose = "the agent's" if any(rule.get("proposed") for rule in data["rules"]) else "your"  # R073
    how = "your answer" if product.get("critical_from") == "owner" else f"proposed from {whose} nevers"
    lines.append(f"Critical modules ({how}): {critical}")
    if data["stage"]["label"]:
        lines.append(f"Stage: {data['stage']['label']}")
    derived = data["derived"]
    if derived["stakes"]:
        lines.append(f"At stake: {', '.join(derived['stakes_said'])}. So {derived['adds']}.")
    else:
        lines.append("At stake: nothing yet, from your answers. If that changes, `make health` says what to add.")
    if data["data_safety"] and "B6" not in data["defaulted"]:
        own = " (your words)" if data["data_safety"]["value"] not in question("B6").values else ""
        lines.append(f"Data safety{own}: {' '.join(data['data_safety']['label'].split())}")
    nevers = [rule for rule in data["rules"] if rule["source"] == "never" and not rule.get("proposed")]
    proposed_nevers = [rule for rule in data["rules"] if rule["source"] == "never" and rule.get("proposed")]
    standard = [rule for rule in data["rules"] if rule["source"] != "never"]
    if nevers or not proposed_nevers:
        lines.append("Your nevers, and how each is checked:" if nevers else "Your nevers: none")
        lines += [line for rule in nevers for line in _never_lines(rule)]
    if proposed_nevers:  # R073: the agent's own proposals are never shown as the owner's
        lines.append("Nevers proposed by the agent (say if wrong), and how each is checked:")
        lines += [line for rule in proposed_nevers for line in _never_lines(rule)]
    if standard:
        waiting = sum(rule["state"] == "pending" for rule in standard)
        later = f"; {waiting} of them wait for code that isn't written yet" if waiting else ""
        lines.append(
            f"Rekha's standard rules: {len(standard)} more, each with its own check{later}. "
            "Read them in docs/rules.md once the repo is written."
        )
    if data["dropped"]:
        lines.append(
            f"Standard rules this stack has no check for, so the repo doesn't get them ({len(data['dropped'])}):"
        )
        lines += [f"- {rule['text']}" for rule in data["dropped"]]
    if data["partly"]:
        lines.append(f"Standard rules this stack checks only in part ({len(data['partly'])}):")
        lines += [f"- {rule['text']} Not here: {', '.join(rule['missing'])}." for rule in data["partly"]]
    if data["merges"]:
        person = data["merges"] == label_of(question("C2"), "person")
        lines.append(f"Who merges: {data['merges']}. {SWITCH[not person]}")
    if data["spec_gaps"]:
        lines.append(f"When the spec doesn't say: {data['spec_gaps']['label']}")
    # as docs/facts.md joins them: an item may hold commas of its own (R082)
    lines.append("Always asked first: " + ("; ".join(data["ask_first"]) or "nothing"))
    lines += [
        f"{row['header']}: {_plain(row['answer'])}" + (f" ({row['means']})" if row["means"] else "")
        for row in data["others"]
    ]
    lines.append(f"Stack: the {data['stack']['pack']} pack")
    if data["defaulted"]:
        lines.append("Defaulted (say if any is wrong):")
        lines += [
            f"- {row['header']}: {_plain(row['answer'])}" + (f" ({row['means']})" if row.get("means") else "")
            for row in data["defaulted"].values()
        ]
    if data["fixed"]:
        lines.append("Fixed in this version (v0 builds only these; they can't be changed yet):")
        lines += [f"- {row['header']}: {REALLY.get(q) or _plain(row['answer'])}" for q, row in data["fixed"].items()]
    lines.append(f"Your yes: {data['go_aheads']}")
    lines.append("What's wrong or missing?")
    return lines


# What keeps a never, in words for an owner who reads no code, and how far it reaches: one test in one module was
# taken for the whole app, and "never delete" for a record that can still be corrected.
KEPT_BY = {
    "boundary": "a check that the code of {from} never uses {to}",
    "banned-api": "a search of the code",
    "generated-path": "a check that stops an edit of {glob}, unless a decision of yours names the file",
    "immutable-path": "a check that stops an edit of {glob}",
    "immutable-record": "the database refuses to change or delete {table}, so a mistake in one is put right with a "
    "new one",
    "scoped-data": "every list and page of {models} is kept to one organisation, and the app "
    "refuses to open another's while it answers somebody, unless you said yes to that page",
    "pii-guard": "a search for {patterns}, in {places} and nowhere else",
    "ask-gate": "an agent stops and asks you first, for these commands and files only: {commands} {paths}",
    "rule-test": "tests in the module `{module}`, and in no other",
}


def _kept_by(check: Any) -> str:
    said = KEPT_BY.get(str(check.capability), str(check.capability))
    for name in re.findall(r"{(\w+)}", said):
        said = said.replace(f"{{{name}}}", _said(check.params.get(name), ""))
    return " ".join(said.split())


def _never_lines(rule: dict[str, Any]) -> list[str]:
    how_checked = rule.get("kept_by") or "written down only"
    if rule["checks"] and rule.get("looks_for"):
        how_checked += f": {rule['looks_for']}"
    waits = f"; pending: {rule['missing']}" if rule["state"] == "pending" and rule.get("missing") else ""
    misses = [f"  What it can't see: {rule['cant_see']}."] if rule["checks"] and rule.get("cant_see") else []
    return [f"- {rule['id']}: {rule['text']} ({how_checked}{waits})", *misses]


def _module_lines(modules: dict[str, Any], proposed: bool = False) -> list[str]:
    """The module map in words: the layers, top to bottom, then the first module, its first feature and the other
    modules the owner named as taking part in the first flow (`first_flow`)."""
    layers = [layer for layer in modules.get("layers", []) if isinstance(layer, list) and layer]
    if not layers:
        return []
    note = " (proposed by the agent, say if wrong)" if proposed else ""
    order = "each may use only the ones below it" + ("; proposed by the agent, say if wrong" if proposed else "")
    lines = [
        f"Modules, top to bottom ({order}): " + ", then ".join(_joined([str(m) for m in layer]) for layer in layers)
    ]
    if modules.get("first"):
        first = f"First module: {modules['first']}"
        if modules.get("first_feature"):
            first += f", first feature {modules['first_feature']}"
        if modules.get("first_flow"):
            first += f"; also in the first flow: {_said(modules['first_flow'])}"
        lines.append(first + note)
    return lines


def _go_aheads(merges: Any) -> str:
    """How the owner's yes works, and what they give up when agents merge."""
    said = (
        "the agent asks in plain words and waits, and writes your answer down, word for word, as a decision in the "
        "repo. What can't be undone (deleting a database, anything on the live system) you do yourself."
    )
    if merges in ("agent", "agent-low-risk"):
        said += " Because changes go in by themselves, you see most of them afterwards, and checks can miss something."
    return said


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
        record_answer(draft_path, "B3", data["nevers"], source=sources.get("B3", "owner"), pack=pack)
    if "modules" in data:
        record_answer(draft_path, "modules", data["modules"], source=sources.get("modules", "owner"))
    return confirm(draft_path, profile_path, pack, created=created)


def fill_defaults(answers: dict[str, Any], flags: dict[str, bool]) -> dict[str, Any]:
    """Every answer in play for a pack with these flags, in question order: the given ones, plus
    the recommendation (or default) for each one not given. Open questions with no default stay out."""
    out: dict[str, Any] = {}
    for q in _questions():
        if q.id == "B3" or not in_play(q, flags, answers | out):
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

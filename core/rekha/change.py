"""`rekha change`: one setup answer changed after the setup (section 02).

The same render is planned twice, with the answer as it was and as it will be; what differs is what the answer
decides, and nothing else. Owned files are written by the render. In a file the team owns, only the lines that
differ between the two renders change, and only where the team left them as Rekha wrote them; every other place is
listed with its line, for a person or an agent. Migrations are never rewritten or removed: a database may have run
them. Without `--apply` nothing is written."""

from __future__ import annotations

import ast
import copy
import functools
import re
import subprocess
import tomllib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import rekha
from rekha import interview, unpack
from rekha.context import build_context
from rekha.derive import derive
from rekha.expr import truth
from rekha.fsutil import atomic_write_bytes, atomic_write_text
from rekha.manifest import PATH as MANIFEST_PATH
from rekha.manifest import Manifest, file_drift, sha256_bytes
from rekha.pack import Pack, load_pack
from rekha.preflight import has_commit
from rekha.profile import (
    Profile,
    ProfileError,
    answer_is_list,
    dump_profile,
    load_profile,
    pack_name_problems,
    read_json_object,
    validate_profile,
)
from rekha.render import (
    RULES_MD,
    Planned,
    RenderResult,
    is_migration,
    pack_tools,
    plan,
    prune_empty_parents,
    render,
    rules_md_rules,
)
from rekha.shared import repo_tool

SHOWN = 40  # places listed for one kind of finding; the rest are counted
DECISIONS = "docs/decisions/"  # a merged decision never changes
HISTORY = (DECISIONS, "docs/plans/", "docs/handoffs/", ".rekha/")  # what was said then, and Rekha's own files
GENERATED = re.compile(r"\.gen\.\w+$")  # the repo's own commands write these again (`make api`)
YOUR_VERSION = "your own version of a file of Rekha's: make the change in it yourself"
UNORDERED = ("B2", "B5", "H1")  # lists whose order says nothing
GONE = "moved or taken out since; where it is now"
OUTLIVED = "written for the old answer and changed since: take out what no longer applies"
ELSEWHERE = {
    "B3": "a never is added or changed with the repo's add-check skill, which also writes its check",
    "G1": "it only chose how many questions the interview asked. Change the answer itself",
    "modules": "a module is added with `make new-module`",
}


class ChangeError(Exception):
    """Each says what to do."""


@dataclass(frozen=True)
class Place:
    """A place in a file of the team's that still goes by the old answer."""

    path: str
    line: int  # 1-based, in the file as it is now; 0 for the whole file
    says: str

    def __str__(self) -> str:
        return f"{self.path}:{self.line}: {self.says}" if self.line else f"{self.path}: {self.says}"


def together(places: list[Place]) -> list[str]:
    """The places as they are listed: those of one file that say the same in one line."""
    lines: dict[tuple[str, str], list[int]] = {}
    for p in places:
        lines.setdefault((p.path, p.says), []).append(p.line)
    return [
        f"{path}:{', '.join(map(str, at))}: {says}" if any(at) else f"{path}: {says}"
        for (path, says), at in lines.items()
    ]


@dataclass
class Change:
    qid: str
    header: str
    before: str
    after: str
    also: list[str]  # answers that came or went with it, in words
    data: dict[str, Any]  # the profile with the answer changed
    stakes: tuple[list[str], list[str]]
    rules_added: list[str]
    rules_gone: list[str]
    rules_changed: list[str]
    owned: list[str]
    has_api: bool  # the stack makes files from its API (`make api`)
    merged: dict[str, bytes] = field(default_factory=dict)  # the team's files whose untouched lines change
    created: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)  # written for the old answer, and never touched since
    by_hand: list[Place] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)  # their app goes: left in the database, with what they hold
    dropped: list[str] = field(default_factory=list)  # their app stays: its next migration deletes them
    kept_migrations: list[str] = field(default_factory=list)
    work: list[str] = field(default_factory=list)


@dataclass
class Applied:
    change: Change
    result: RenderResult
    decision: str | None
    plan: str | None


@functools.cache
def _work() -> tuple[dict[str, str], ...]:
    return tuple(tomllib.loads((rekha.CORE / "change.toml").read_text(encoding="utf-8"))["work"])


# --- the three-way merge -----------------------------------------------------------------------


def merge(path: str, base: str, new: str, current: str) -> tuple[str, list[Place]]:
    """`current` with each change from `base` to `new` made where `current` still has the base's own lines, and the
    places where it doesn't. A place that already says the new thing is neither."""
    was, will, now = (text.splitlines(keepends=True) for text in (base, new, current))
    at: dict[int, int] = {}  # a line of the base -> the same line in the file as it is now
    for block in SequenceMatcher(None, was, now, autojunk=False).get_matching_blocks():
        at |= {block.a + i: block.b + i for i in range(block.size)}
    at[-1], at[len(was)] = -1, len(now)  # the file's two ends
    edits: list[tuple[int, int, list[str]]] = []
    places: list[Place] = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, was, will, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        # The lines themselves, and the one on each side when nothing but an insertion ties them to a place.
        first, last = (i1, i2 - 1) if i2 > i1 else (i1 - 1, i1)
        spot = [at.get(i) for i in range(first, last + 1)]
        start = spot[0]
        if start is not None and all(s == start + k for k, s in enumerate(spot)):
            begin = start if i2 > i1 else start + 1
            edits.append((begin, begin + i2 - i1, will[j1:j2]))
            continue
        before = max((at[i] for i in range(-1, i1) if i in at), default=-1)
        after = min((at[i] for i in range(i2, len(was) + 1) if i in at), default=len(now))
        if will[j1:j2] and "".join(will[j1:j2]) in "".join(now[before + 1 : after]):
            continue  # the team already wrote it
        places.append(Place(path, max(before + 2, 1), _wanted(was[i1:i2], will[j1:j2])))
    for begin, end, lines in reversed(edits):
        now[begin:end] = lines
    return "".join(now), places


def _wanted(was: list[str], will: list[str]) -> str:
    def said(lines: list[str]) -> str:
        text = " / ".join(line.strip() for line in lines if line.strip())
        return text if len(text) <= 160 else text[:157] + "..."

    if not said(was):
        return f"add `{said(will)}`"
    return f"`{said(was)}` becomes `{said(will)}`" if said(will) else f"take out `{said(was)}`"


# --- what the answer changes -------------------------------------------------------------------


def _planned(data: dict[str, Any], pack: Pack, root: Path) -> dict[str, Planned]:
    profile = Profile.from_dict(data)
    return {p.dest: p for p in pack_tools(plan(build_context(profile, pack), pack, profile.adapters, root))[0]}


def _with_answer(data: dict[str, Any], qid: str, value: Any, pack: Pack) -> dict[str, Any]:
    """The profile with the answer changed, and with the questions that come or go with it (B6 exists only while
    some sensitive data is named). Raises ProfileError where the interview would refuse the answer."""
    new = copy.deepcopy(data)
    new["answers"][qid] = value
    new["sources"][qid] = "owner"
    was, will = interview.completed(data, pack), interview.completed(new, pack)
    for other in [*was[0], *will[0]]:
        if other == qid or was[0].get(other) == will[0].get(other):
            continue
        if other in will[0] and other not in was[0]:
            new["answers"].setdefault(other, will[0][other])
            new["sources"].setdefault(other, will[1][other])
        elif other not in will[0]:
            new["answers"].pop(other, None)
            new["sources"].pop(other, None)
    problems = validate_profile(new) or pack_name_problems(new, pack)
    if problems:
        raise ProfileError(problems)
    return new


def _tracked(repo: Path) -> list[str]:
    found = _git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    return [] if found is None else [f for f in found.split("\0") if f]


def _git(repo: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else None


def _text(path: Path) -> str | None:
    if path.is_symlink() or not path.is_file():
        return None
    try:
        return path.read_bytes().decode("utf-8")
    except UnicodeDecodeError:
        return None


def _check_rendered(old: dict[str, Planned], manifest: Manifest, repo: Path) -> None:
    """The files Rekha owns are those this Rekha writes for the profile as it is; else the change would carry an
    upgrade, or an answer nobody rendered, along with it."""
    if not manifest.files:
        raise ChangeError(f"{repo} has no manifest, so nothing was rendered here. Fix: run `{interview.RENDER_NEXT}`.")
    other = [
        dest
        for dest, p in old.items()
        if p.kind == "owned" and not is_migration(dest)
        if (entry := manifest.get(dest)) is None or (not entry.edited and entry.sha256 != sha256_bytes(p.data))
    ]
    if other:
        raise ChangeError(
            f"The files here aren't the ones this Rekha writes for the profile as it is ({len(other)} differ, "
            f"{other[0]} first): another version of Rekha wrote them, or the profile was edited and never rendered. "
            f"Fix: run `{interview.RENDER_NEXT}` and `make verify`, in a pull request of its own, then "
            "change the answer."
        )


def _check_ours(old: dict[str, Planned], new: dict[str, Planned], manifest: Manifest, repo: Path) -> None:
    """Each file of Rekha's is as it was written, or the change would pass over what somebody did to it, and no file
    of the team's is where a new one of Rekha's goes."""
    drifted = [
        dest
        for dest, entry in sorted(manifest.files.items())
        if entry.kind == "owned" and dest in old and not GENERATED.search(dest) and file_drift(repo / dest, entry)
    ]
    if drifted:
        raise ChangeError(
            f"{drifted[0]} was changed by hand{f' (and {len(drifted) - 1} more)' if len(drifted) > 1 else ''}, and "
            f"Rekha writes it. Fix: take the edit back (`git log -- {drifted[0]}`). Or keep it as your own version: "
            f"`{interview.RENDER_NEXT} --keep-edits`, in a pull request of its own, then change the answer."
        )
    for dest, p in new.items():
        target = repo / dest
        if (
            p.kind != "owned"
            or manifest.get(dest)
            or is_migration(dest)
            or not (target.exists() or target.is_symlink())
        ):
            continue
        if target.is_symlink() or not target.is_file() or target.read_bytes() != p.data:
            raise ChangeError(f"{dest} is a file of yours, and Rekha would write its own there. Fix: move yours first.")


def preview(profile_path: Path, qid: str, value: str, rekha_root: Path | None = None) -> Change:
    """What changing the answer would do. Reads only."""
    root = rekha_root or rekha.ROOT
    repo = Path(profile_path).resolve().parent.parent
    if qid in ELSEWHERE:
        raise ChangeError(f"{qid} isn't changed here: {ELSEWHERE[qid]}.")
    question = interview.question(qid)
    load_profile(Path(profile_path))  # refuses a profile with problems
    data = read_json_object(Path(profile_path), what="profile")
    pack = load_pack(root, data["pack"])
    before = data["answers"].get(qid)
    given = interview.typed_value(qid, value)
    if isinstance(given, str):  # `yes` is meant as `Yes`
        given = next((o for o in question.options if o.casefold() == given.casefold()), given)
    after = interview.normalize(question, given)
    same_set = qid in UNORDERED and sorted(after) == sorted(before or [])
    if after == before or same_set:
        raise ChangeError(f"{qid} already is {interview.label_of(question, before)}, so there is nothing to change.")
    new_data = _with_answer(data, qid, after, pack)
    old, new = _planned(data, pack, root), _planned(new_data, pack, root)
    manifest = Manifest.load(repo)
    _check_rendered(old, manifest, repo)
    _check_ours(old, new, manifest, repo)

    top = _git(repo, "rev-parse", "--show-toplevel")
    if top and Path(top.strip()).resolve() != repo and _git(repo, "ls-files", ".rekha"):
        raise ChangeError(
            f"{repo} is a folder inside the git repo {top.strip()}. Rekha's repo has to be one of its own."
        )
    committed = has_commit(repo)
    said = [derive(Profile.from_dict(d)).stakes_said for d in (data, new_data)]
    rules = [rules_md_rules(p[RULES_MD].data.decode("utf-8")) if RULES_MD in p else {} for p in (old, new)]
    change = Change(
        qid=qid,
        header=question.header,
        before=_label(question, before),
        after=_label(question, after),
        also=_also(data, new_data, qid),
        data=new_data,
        stakes=(said[0], said[1]),
        rules_added=[f"{r}: {t[0]}" for r, t in rules[1].items() if r not in rules[0]],
        rules_gone=[f"{r}: {t[0]}" for r, t in rules[0].items() if r not in rules[1]],
        rules_changed=[r for r, t in rules[1].items() if r in rules[0] and t != rules[0][r]],
        owned=[],
        has_api="api" in pack.commands,
    )
    for dest in sorted(old.keys() | new.keys()):
        was, will = old.get(dest), new.get(dest)
        if GENERATED.search(dest):
            continue
        if was and will and was.data == will.data:
            continue
        folder = dest.split("migrations/")[0]  # its app, for a migration
        stays = any(d.startswith(folder) and d.endswith("/models.py") or d == f"{folder}apps.py" for d in new)
        _one_file(change, repo, manifest, dest, was, will, committed=committed, app_stays=stays)
    word = "organisation" if qid == "E3" and not after else None
    _still_there(change, repo, manifest, old, new, _name_gone(qid, before, after), word)
    if qid == "E3":  # the column is on every table of the team's that holds an organisation's rows
        ours = [p for p in _tracked(repo) if is_migration(p) and p not in old]
        change.kept_migrations = sorted({*change.kept_migrations, *ours})
    lists = answer_is_list(qid)
    was_list, now_list = (list(before or []), list(after)) if lists else ([], [])
    names = {
        "added": [str(a) for a in now_list if a not in was_list],
        "gone": [str(b) for b in was_list if b not in now_list],
    }
    for row in _work():
        if row["question"] == qid and truth(row["when"], {"before": before, "after": after, **names}):
            text = row["says"]
            for key, items in names.items():
                text = text.replace("{" + key + "}", ", ".join(items))
            change.work.append(text)
    return change


def _label(question: interview.Question, value: Any) -> str:
    if value is None:
        return "not answered"
    return interview.label_of(question, value)


def _also(data: dict[str, Any], new: dict[str, Any], qid: str) -> list[str]:
    """What the change does to the other answers: one that comes or goes with it, and one that stays where Rekha
    would recommend another from now on."""
    out = []
    was, will = data["answers"], new["answers"]
    roles = [r for r in was[qid] if r not in will[qid]] if qid == "A2" else []
    gone = re.compile(rf"\b(?:{'|'.join(map(re.escape, roles))})\b", re.IGNORECASE) if roles else None
    for q in interview.load_questions():
        if q.id == qid or (q.id not in was and q.id not in will):
            continue
        name = f"{q.id} ({q.header})"
        if q.id not in will:
            out.append(f"{name} no longer applies, and its answer goes")
            continue
        if gone and isinstance(will[q.id], str) and (role := gone.search(will[q.id])):
            out.append(f"{name} still speaks of {role.group()}: change it too")
        label, pick = _label(q, will[q.id]), interview.recommended(q, will)
        better = pick is not None and pick != label and (q.id not in was or pick != interview.recommended(q, was))
        if q.id not in was or better:
            say = f"{name} {'stays' if q.id in was else 'is now'} {label}"
            out.append(f"{say}. Rekha recommends {pick} here: ask the owner" if better else say)
    return out


def _one_file(
    change: Change,
    repo: Path,
    manifest: Manifest,
    dest: str,
    was: Planned | None,
    will: Planned | None,
    *,
    committed: bool,
    app_stays: bool,
) -> None:
    some = will or was
    assert some is not None
    target = repo / dest
    there = target.is_file() or target.is_symlink()
    if is_migration(dest) and committed:
        if was or there:  # one that isn't there any more was renamed or squashed into another
            change.kept_migrations.append(dest)
            if was and will is None:
                app = dest.split("/migrations/")[0].rsplit("/", 1)[-1]
                models = re.findall(r'CreateModel\(\s*name="(\w+)"', was.data.decode("utf-8", "replace"))
                (change.dropped if app_stays else change.tables).extend(f"{app}.{m}" for m in models)
        else:
            change.created.append(dest)
        return
    if some.kind != "seeded":
        entry = manifest.get(dest)
        if entry is not None and entry.edited:
            change.by_hand.append(Place(dest, 0, YOUR_VERSION if will else OUTLIVED))
        else:
            verb = "new" if was is None else "goes" if will is None else "changes"
            change.owned.append(f"{dest} ({verb})")
        return
    if dest.startswith(DECISIONS) and committed:
        return
    if was is None:
        if there:
            change.by_hand.append(Place(dest, 0, "Rekha would write this file now, and there is one already"))
        else:
            change.created.append(dest)
        return
    if not there:
        if will:
            _, places = merge(dest, was.data.decode("utf-8"), will.data.decode("utf-8"), "")
            wanted = list(dict.fromkeys(p.says for p in places))
            change.by_hand += [Place(dest, 0, f"{GONE}: {says}") for says in wanted]
        return
    current = _text(target)
    if will is None:
        if target.is_symlink() or target.read_bytes() != was.data:
            change.by_hand.append(Place(dest, 0, OUTLIVED))
        else:
            change.deleted.append(dest)
        return
    if current is None:
        change.by_hand.append(Place(dest, 0, "a link, or not text: compare it with the new answer yourself"))
        return
    merged, places = merge(dest, was.data.decode("utf-8"), will.data.decode("utf-8"), current)
    if merged != current:
        change.merged[dest] = merged.encode("utf-8")
    change.by_hand += places


def _name_gone(qid: str, before: Any, after: Any) -> re.Pattern[str] | None:
    """A name that is gone, to look for in the team's files: the product's as it is, a role's only as code writes
    one (`"staff"`, `Role.STAFF`), since most roles are everyday words too."""
    if qid == "A0":
        return re.compile(rf"(?<!\w){re.escape(before)}(?!\w)")
    if qid == "A2" and (gone := [b for b in before if b not in after]):
        names = "|".join(re.escape(g) for g in gone)
        return re.compile(rf"""(["'`])(?:{names})\1|(?<=\.)(?:{names.upper()})\b""")
    return None


def _exports(files: dict[str, Planned]) -> dict[str, set[str]]:
    """What each Python file the render writes offers in its `__all__`, by its import path's last two parts
    (`core.api`); a module folder with no such file isn't in it."""
    out: dict[str, set[str]] = {}
    for dest, p in files.items():
        if dest.endswith("/api.py") and "/modules/" in dest:
            names = re.search(rb"^__all__(?:: list\[str\])? = [\[(](.*?)[\])]", p.data, re.S | re.M)
            found = re.findall(r"""["'](\w+)["']""", names.group(1).decode("utf-8")) if names else []
            out[dest.split("/modules/")[1].removesuffix("/api.py")] = set(found)
    return out


def _still_there(
    change: Change,
    repo: Path,
    manifest: Manifest,
    old: dict[str, Planned],
    new: dict[str, Planned],
    name: re.Pattern[str] | None,
    word: str | None = None,
) -> None:
    """Each place in the team's files that, once the change is made, still says a name that is gone, or imports
    what Rekha's modules no longer offer, or whose Python uses a name with `word` in it."""
    was, will = _exports(old), _exports(new)
    offers = {m: was[m] - will[m] if m in will else None for m in was if was[m] - will.get(m, set()) or m not in will}
    known = {(p.path, p.line) for p in change.by_hand}
    for path in _tracked(repo):
        entry = manifest.get(path)
        if path.startswith(HISTORY) or is_migration(path) or GENERATED.search(path) or path in change.deleted:
            continue
        if entry is not None and entry.kind != "seeded":
            continue
        code = path.endswith(".py") and bool(offers or word)
        if not name and not code:
            continue
        text = (change.merged[path].decode("utf-8") if path in change.merged else _text(repo / path)) or ""
        places = _imports(text, offers) if code else []
        if code and word:
            places += [(n, f"uses {used}") for n, used in _uses(text, word) if n not in {line for line, _ in places}]
        for n, line in enumerate(text.splitlines() if name else [], start=1):
            if name and (found := name.search(line)):
                places.append((n, f"still says {found.group()}"))
        change.by_hand += [Place(path, n, says) for n, says in places if (path, n) not in known]


def _imports(text: str, offers: dict[str, set[str] | None]) -> list[tuple[int, str]]:
    """The imports of what is gone: of some names (`offers[module]`), or of the whole module (None)."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Import, ast.ImportFrom)):
            continue
        for alias in node.names:
            path = f"{node.module or ''}.{alias.name}" if isinstance(node, ast.ImportFrom) else alias.name
            parts = path.split(".")
            if len(parts) < 2 or parts[0] != "modules" or parts[1] not in offers:
                continue
            names = offers[parts[1]]
            if names is None or parts[-1] in names:
                out.append((node.lineno, f"imports {path}, which goes"))
    return out


def _uses(text: str, word: str) -> list[tuple[int, str]]:
    """Each line whose code has a name with `word` in it: a variable, an attribute, an argument, a lookup, or a
    string that is only a name. Comments and sentences don't count."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    found: dict[int, str] = {}
    for node in ast.walk(tree):
        names = [getattr(node, field, None) for field in ("id", "attr", "arg", "name", "value")]
        for name in names:
            if isinstance(name, str) and re.fullmatch(r"[\w.]+", name) and word in name.casefold():
                found.setdefault(getattr(node, "lineno", 0), name)
    return sorted(found.items())


# --- writing it --------------------------------------------------------------------------------


def _check_branch(repo: Path) -> None:
    branch = (_git(repo, "symbolic-ref", "--short", "-q", "HEAD") or "").strip()
    default = (_git(repo, "symbolic-ref", "--short", "-q", "refs/remotes/origin/HEAD") or "").strip()
    if branch in ("", "main", "master", default.removeprefix("origin/")):
        raise ChangeError(
            f"A changed answer goes through a pull request, and this is {branch or 'no branch'}. "
            "Fix: git switch -c change-setup, then run it again."
        )
    if _git(repo, "rev-parse", "-q", "--verify", "MERGE_HEAD"):
        raise ChangeError("A merge is under way here. Fix: finish it first (`git merge --continue`).")
    if _git(repo, "status", "--porcelain", "--untracked-files=all") != "":
        raise ChangeError("There is work here that isn't committed. Fix: commit it first, so this change stands alone.")


def apply(
    profile_path: Path, qid: str, value: str, *, words: str | None, today: date, rekha_root: Path | None = None
) -> Applied:
    """Write the change: the profile, the render, the team's files where nobody touched the lines, a decision with
    the owner's words, and a plan for the work left. Before the first commit there is no decision to record."""
    profile_path = Path(profile_path).resolve()
    repo = profile_path.parent.parent
    committed = has_commit(repo)
    if committed:
        if not (words and words.strip()):
            raise ChangeError('The owner\'s own words are the yes. Fix: add --words "<what they said>".')
        _check_branch(repo)
    change = preview(profile_path, qid, value, rekha_root)
    with _all_or_nothing(repo, change):
        manifest = Manifest.load(repo)
        for dest in [*change.created, *change.deleted]:
            manifest.remove(dest)  # so that the render writes it, now or when the answer is changed back
        atomic_write_text(profile_path, dump_profile(change.data))
        manifest.save(repo)
        result = render(profile_path, repo, rekha_root=rekha_root)
        for dest, data in change.merged.items():
            mode = (repo / dest).stat().st_mode & 0o777
            atomic_write_bytes(repo / dest, data, mode=mode)
        for dest in change.deleted:
            (repo / dest).unlink(missing_ok=True)
        if not committed:
            return Applied(change, result, None, None)
        decision = _write_decision(repo, change, words or "", today)
        return Applied(change, result, decision, _write_plan(repo, change))


@contextmanager
def _all_or_nothing(repo: Path, change: Change) -> Iterator[None]:
    """A change that fails on the way leaves every file as it was."""

    def written() -> set[str]:
        folders = [repo / DECISIONS, repo / "docs/plans/active"]
        found = {f.relative_to(repo).as_posix() for folder in folders if folder.is_dir() for f in folder.iterdir()}
        return found | touched

    touched = {
        *Manifest.load(repo).files,
        MANIFEST_PATH.as_posix(),
        interview.PROFILE.as_posix(),
        *change.created,
        *change.merged,
    }
    touched |= {line.rsplit(" (", 1)[0] for line in change.owned}
    before = {p: (f.read_bytes(), f.stat().st_mode & 0o777) for p in written() if (f := repo / p).is_file()}
    try:
        yield
    except BaseException as e:
        for path in written():
            file = repo / path
            if path not in before and file.is_file():
                file.unlink()
                prune_empty_parents(repo, path)
            elif path in before and (not file.is_file() or file.read_bytes() != before[path][0]):
                atomic_write_bytes(file, before[path][0], mode=before[path][1])
        if (repo / unpack.ARCHIVE).is_file():
            unpack.unpack(repo)
        if isinstance(e, (OSError, ValueError, LookupError, SystemExit)):
            raise ChangeError(f"It stopped on the way, and every file is as it was before. What stopped it: {e}") from e
        raise


def _write_decision(repo: Path, change: Change, words: str, today: date) -> str:
    tool = repo_tool("decision")
    path: Path = tool.new_decision(
        repo,
        f"change-{change.qid.lower()}",
        f"The setup's answer on {change.header} changed",
        today,
        modules=_modules(repo, change) or ["repo"],
    )
    changed = _in_short(change)
    if change.rules_added:
        changed += f" Rules added: {', '.join(r.split(':')[0] for r in change.rules_added)}."
    if change.rules_gone:
        changed += f" No longer checked: {', '.join(r.split(':')[0] for r in change.rules_gone)}."
    text = path.read_text(encoding="utf-8")
    text = text.replace("- The owner's words: \n", f'- The owner\'s words: "{" ".join(words.split())}"\n')
    text = text.replace("- What changed: \n", f"- What changed: {changed}\n")
    path.write_text(text, encoding="utf-8", newline="\n")
    return path.relative_to(repo).as_posix()


def left(change: Change) -> list[str]:
    """The work left, one line each, for the plan and the report."""
    out = list(change.work)
    if change.by_hand:
        files = len({p.path for p in change.by_hand})
        places = f"{_count(len(change.by_hand), 'place')} in {_count(files, 'file')}"
        out.append(f"{places} changed by hand to fit the new answer.")
    if change.tables:
        out.append(
            f"{', '.join(change.tables)}: the code goes and the database keeps the table with what it holds. "
            "Dropping it deletes stored data, so ask first."
        )
    apps = {m.split("/migrations/")[0].rsplit("/", 1)[-1] for m in change.kept_migrations}
    if stale := ", ".join(sorted(apps - {t.split(".")[0] for t in change.tables})):
        drops = f" It deletes {', '.join(change.dropped)} with what it holds: ask first." if change.dropped else ""
        out.append(
            f"A new migration where the tables changed: make new-migration MODULE=<name>, for {stale}, and for any "
            f"other module whose tables change with them.{drops}"
        )
    return out


def _in_short(change: Change) -> str:
    was, will = (" ".join(text.split()) for text in (change.before, change.after))
    return f"{change.qid} ({change.header}) was {was} and is now {will}."


def _count(n: int, what: str) -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"


def _module_names(repo: Path) -> list[str]:
    found = repo_tool("decision").layer_names(repo)
    return list(found[0]) if found else []


def _modules(repo: Path, change: Change) -> list[str]:
    """The modules with a file the change touches or leaves to do."""
    paths = [*change.merged, *change.kept_migrations, *(p.path for p in change.by_hand)]
    return [n for n in _module_names(repo) if any(f"modules/{n}/" in p for p in paths)]


def _write_plan(repo: Path, change: Change) -> str | None:
    work = left(change)
    if not work:
        return None
    tool = repo_tool("plan")
    names = _module_names(repo)
    modules = _modules(repo, change) or [n for n in names if n == change.data["modules"]["first"]] or names[:1]
    name, n = f"change-{change.qid.lower()}", 2
    while any((repo / folder / f"{name}.md").exists() for folder in ("docs/plans/active", "docs/plans/done")):
        name, n = f"change-{change.qid.lower()}-{n}", n + 1
    by_hand = together(change.by_hand)
    notes = [f"- {p}" for p in by_hand[: tool.MAX_NOTES - 1]]
    if len(by_hand) > len(notes):
        notes.append(f"- and {len(by_hand) - len(notes)} more: `git grep` the old words.")
    lines = [
        f"# Plan: {change.header}, changed to {' '.join(change.after.split())}",
        "- Task: the owner's words, in the decision of the same name",
        "- Status: active",
        f"- Modules: {', '.join(modules)}",
        "- Features: none",
        "- Last verified commit: none yet",
        "- Next step: the first item below that isn't done; `make verify` says what is still open.",
        "",
        "## Goal",
        f"The app goes by the new answer everywhere. {_in_short(change)}",
        "",
        "## Acceptance",
        "| Id | Item | Status | Evidence |",
        "|---|---|---|---|",
        *(f"| A{i} | {w.replace('|', '/')} | not started | |" for i, w in enumerate(work, start=1)),
        "",
        "## Slices",
        "| # | Slice | Covers | Status | PR |",
        "|---|---|---|---|---|",
        f"| 1 | The new answer and what it leaves | {', '.join(f'A{i}' for i in range(1, len(work) + 1))} | open | |",
        "",
        "## Open questions",
        "| Id | Kind | Module | Point | Pick | Files | Status |",
        "|---|---|---|---|---|---|---|",
        "",
        "## Notes",
        *notes,
    ]
    path = repo / "docs/plans/active" / f"{name}.md"
    atomic_write_text(path, "\n".join(lines) + "\n")
    return path.relative_to(repo).as_posix()


# --- in words ----------------------------------------------------------------------------------


def page(change: Change) -> list[str]:
    """The change on one page, for the agent to put to the owner."""

    def some(title: str, items: list[str]) -> list[str]:
        if not items:
            return []
        rest = [f"- and {len(items) - SHOWN} more"] if len(items) > SHOWN else []
        return ["", f"{title}:", *(f"- {i}" for i in items[:SHOWN]), *rest]

    was, will = change.stakes
    out = [f"{change.qid} ({change.header}): {change.before} -> {change.after}", *(f"- {a}" for a in change.also)]
    if was != will:
        out.append("")
        for when, stakes in (("before", was), ("after", will)):
            out.append(f"At stake {when}: {', '.join(stakes) or 'nothing'}.")
    out += some("Checked from now on", change.rules_added)
    out += some("No longer checked", change.rules_gone)
    out += some("Checked in another way", change.rules_changed)
    out += some("Files Rekha writes", change.owned)
    out += some("New files, yours from then on", change.created)
    out += some("Your files, changed only in lines Rekha wrote and nobody touched", sorted(change.merged))
    out += some("Files that go (written for the old answer, never touched)", change.deleted)
    out += some("To change by hand", together(change.by_hand))
    out += some("Work left", left(change))
    return out


def next_steps(change: Change) -> str:
    """What brings the repo up to date, in an order that works: `make setup` runs the app, which can't start while
    code still imports what is gone, and needs the files `make api` makes."""
    lock = ["uv lock"] if "pyproject.toml" in change.merged else []
    hand = ["the changes by hand"] if change.by_hand else []
    new = ["the new migrations"] if change.kept_migrations else []
    api = ["make api"] if change.has_api else []
    return ", ".join([*hand, *new, *(f"`{c}`" for c in [*lock, *api, "make setup"])])

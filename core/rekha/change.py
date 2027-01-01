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
import signal
import subprocess
import threading
import tomllib
from collections import Counter
from collections.abc import Collection, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import rekha
from rekha import interview, unpack, written
from rekha.context import build_context
from rekha.derive import derive
from rekha.expr import truth
from rekha.fsutil import atomic_write_bytes, atomic_write_text, write_link
from rekha.manifest import AS_WRITTEN, LINK, Manifest, content, file_drift, sha256_bytes
from rekha.manifest import PATH as MANIFEST_PATH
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
    other_version,
    pack_tools,
    plan,
    prune_empty_parents,
    render,
    rules_md_rules,
)
from rekha.shared import repo_tool

SHOWN = 40  # places listed for one kind of finding; the rest are counted
DECISIONS = "docs/decisions/"
DECISION = re.compile(rf"{DECISIONS}\d")  # a merged decision never changes
HISTORY = (DECISIONS, "docs/plans/", "docs/handoffs/", ".rekha/")  # what was said then, and Rekha's own files
GENERATED = re.compile(r"\.gen\.\w+$")  # the repo's own commands write these again (`make api`)
YOUR_VERSION = "your own version of a file of Rekha's: make the change in it yourself"
SQL_TABLE = re.compile(r'^create table (?:if not exists )?"?(\w+)"?', re.M | re.I)
SCRIPT = (".ts", ".tsx")
UNORDERED = ("B2", "B5", "H1")  # lists whose order says nothing
GONE = "moved or taken out since; where it is now"
OUTLIVED = "written for the old answer and changed since: take out what no longer applies"
# Lines whose order says nothing: a whole import on one line, and a name in `__all__`.
IMPORT = re.compile(r"(?!from __future__)(?:from [\w.]+ import [\w, ]+|import [\w., ]+|import [^()]* from \"[^\"]+\";)")
OFFERED = re.compile(r"""\s+["']\w+["'],""")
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
    was: tuple[str, ...] = ()  # the lines the merge couldn't place, whole: `says` cuts long ones
    will: tuple[str, ...] = ()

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


@dataclass(kw_only=True)
class Difference:
    """What one render writes and another doesn't, as it lands on a repo a team works in. `rekha change` compares two
    answers, `rekha upgrade` two versions of Rekha."""

    data: dict[str, Any]  # the profile as it will be
    new: dict[str, Planned]  # the render as it will be
    has_api: bool = True  # the stack makes files from its API (`make api`)
    bases: dict[str, bytes] = field(default_factory=dict)  # from now on, what Rekha last wrote for these files
    outlived: str = OUTLIVED
    goes: str = "written for the old answer, never touched"
    fits: str = "the new answer"
    rules_added: list[str] = field(default_factory=list)
    rules_gone: list[str] = field(default_factory=list)
    rules_changed: list[str] = field(default_factory=list)
    owned: list[str] = field(default_factory=list)
    merged: dict[str, bytes] = field(default_factory=dict)  # the team's files whose untouched lines change
    created: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)  # nobody ever touched them
    by_hand: list[Place] = field(default_factory=list)
    tables: list[str] = field(default_factory=list)  # their app goes: left in the database, with what they hold
    dropped: list[str] = field(default_factory=list)  # their app stays: its next migration deletes them
    kept_migrations: list[str] = field(default_factory=list)
    work: list[str] = field(default_factory=list)

    def touched(self) -> set[str]:
        """Every file that is another one afterwards, whoever writes it: Rekha, the merge, or the team by hand."""
        return {f.rsplit(" (", 1)[0] for f in self.owned} | set(self.merged) | {p.path for p in self.by_hand}


@dataclass(kw_only=True)
class Change(Difference):
    qid: str
    header: str
    before: str
    after: str
    also: list[str]  # answers that came or went with it, in words
    stakes: tuple[list[str], list[str]]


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
    once = {line for line, n in Counter(was).items() if n == 1} & {line for line, n in Counter(now).items() if n == 1}

    def sure(i: int) -> bool:
        """Whether the lines that match around this one are the same lines, not a copy elsewhere (`return None`)."""
        for step in (-1, 1):
            k = i
            while k in at and at[k] - at[i] == k - i:
                if k in (-1, len(was)) or was[k] in once:
                    return True
                k += step
        return False

    def alone(gone: list[str], wanted: list[str], i1: int, i2: int) -> bool:
        """Whether the team wrote nothing right beside the lines that change. A line of theirs at the end of a block
        that goes would be left behind in the block above."""
        if gone and all(IMPORT.fullmatch(line.rstrip()) for line in gone):
            return True
        if not (gone and wanted):  # lines that come or go can be read a little higher or lower, where some are alike
            low, high = _slides(was, gone or wanted, i1, i2)
            if any(line.strip() for line in [*was[low:i1], *was[i2:high]]):
                i1, i2 = low, high
        begin = at.get(i1)
        if begin is None or any(at.get(i) != begin + i - i1 for i in range(i1, i2)):
            return False
        end = begin + i2 - i1
        above = at.get(i1 - 1) == begin - 1 or not now[begin - 1].strip()
        return above and (at.get(i2) == end or not now[end].strip())

    edits: list[tuple[int, int, list[str]]] = []
    places: list[Place] = []
    for tag, i1, i2, j1, j2 in SequenceMatcher(None, was, will, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        gone, wanted = was[i1:i2], will[j1:j2]
        before = max((at[i] for i in range(-1, i1) if i in at), default=-1)
        after = min((at[i] for i in range(i2, len(was) + 1) if i in at), default=len(now))
        page = path.endswith(".md")
        theirs = page and any(x.startswith("#") and x in now and x not in was for x in wanted)
        if theirs and _holds(now, wanted):
            continue  # the same section already
        if page and not theirs and not gone and (found := _own_section(was, wanted, i1, at, now)):
            edits.append((found[0], found[0], found[1]))
            continue
        # The lines themselves, and the one on each side when nothing but an insertion ties them to a place.
        first, last = (i1, i2 - 1) if gone else (i1 - 1, i1)
        spot = [at.get(i) for i in range(first, last + 1)]
        start = spot[0]
        here = start is not None and all(s == start + k for k, s in enumerate(spot)) and sure(first) and not theirs
        if start is not None and here and alone(gone, wanted, i1, i2):
            begin = start if gone else start + 1
            edits.append((begin, begin + len(gone), wanted))
            continue
        between = now[before + 1 : after]
        if _holds(between, wanted) if wanted else not "".join(between).strip():
            continue  # the team already wrote it, or took it out
        if not gone and (found := _anywhere(wanted, now, before, after)):
            edits.append((found[0], found[0], found[1]))
            continue
        lines = tuple(gone), tuple(wanted)
        places.append(Place(path, max(before + 2, 1), _wanted(*lines), *lines))
    for begin, end, lines in reversed(edits):
        now[begin:end] = lines
    return "".join(now), places


def _slides(was: list[str], lines: list[str], i1: int, i2: int) -> tuple[int, int]:
    """How far up and down lines that come or go at `i1:i2` could stand as well, with the same page as the outcome."""
    low, high, n = i1, i2, len(lines)
    while low > 0 and was[low - 1] == lines[(low - 1 - i1) % n]:
        low -= 1
    while high < len(was) and was[high] == lines[(high - i2) % n]:
        high += 1
    return low, high


def _holds(text: list[str], lines: list[str]) -> bool:
    """Whether `lines` stand in `text`, one after the other; empty lines don't count."""
    here, want = ([x.rstrip() for x in some if x.strip()] for some in (text, lines))
    return any(here[i : i + len(want)] == want for i in range(len(here) - len(want) + 1))


def _own_section(
    was: list[str], lines: list[str], i: int, at: dict[int, int], now: list[str]
) -> tuple[int, list[str]] | None:
    """Where a new section of a page goes when the team wrote more under the heading above it, and its lines: below
    theirs, which would otherwise stand under the new heading. None where nothing of theirs is there."""
    text = "".join(lines).strip("\n").splitlines(keepends=True)
    k = next((k for k in range(i, len(was)) if was[k].strip()), len(was))  # the heading that follows, or the end
    if not (text and text[0].startswith("#") and k in at) or k < len(was) and not was[k].startswith("#"):
        return None
    last = max((at[j] for j in range(-1, i) if j in at and (j < 0 or was[j].strip())), default=-1)
    theirs = [line for line in now[last + 1 : at[k]] if line.strip()]
    deep = len(text[0]) - len(text[0].lstrip("#"))
    if not theirs or not now[at[k] - 1].endswith("\n"):
        return None
    if any(0 < len(x) - len(x.lstrip("#")) < deep for x in theirs):
        return None
    text[-1] = text[-1].rstrip("\n") + "\n"
    above = [] if not now[at[k] - 1].strip() else ["\n"]
    return at[k], [*above, *text, *(["\n"] if k < len(was) else [])]


def _anywhere(lines: list[str], now: list[str], before: int, after: int) -> tuple[int, list[str]] | None:
    """Where new lines go whose order says nothing, next to a line of their kind, though the team wrote some there
    too; and which of them, without those that stand there already. None for any other line."""
    for kind in (IMPORT, OFFERED):
        if not all(kind.fullmatch(line.rstrip()) for line in lines):
            continue
        for near, spot in ((before, before + 1), (after, after)):
            if not (0 <= near < len(now) and kind.fullmatch(now[near].rstrip())):
                continue
            if kind is IMPORT:
                return spot, [line for line in lines if line not in now]
            outer = [i for i, x in enumerate(now) if x.strip() and not x[0].isspace()]
            top = max((i for i in outer if i < near), default=0)
            if now[top].startswith("__all__"):
                names = now[top : min((i for i in outer if i > near), default=len(now))]
                return spot, [line for line in lines if line not in names]
    return None


def _wanted(was: tuple[str, ...], will: tuple[str, ...]) -> str:
    def said(lines: tuple[str, ...]) -> str:
        text = " / ".join(line.strip() for line in lines if line.strip())
        return text if len(text) <= 160 else text[:157] + "..."

    if not said(was):
        return f"add `{said(will)}`"
    return f"`{said(was)}` becomes `{said(will)}`" if said(will) else f"take out `{said(was)}`"


# --- what the answer changes -------------------------------------------------------------------


def planned_for(data: dict[str, Any], pack: Pack, root: Path) -> dict[str, Planned]:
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


def tracked(repo: Path) -> list[str]:
    found = git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    return [] if found is None else [f for f in found.split("\0") if f]


def git(repo: Path, *args: str) -> str | None:
    try:
        done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else None


def read_text(path: Path) -> str | None:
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
            f"{other[0]} first): another copy of this version wrote them, or the profile was edited and never "
            "rendered. Fix: run `rekha upgrade`, which shows the difference, or, for an edited profile, "
            f"`{interview.RENDER_NEXT}`, in a pull request of its own, then change the answer."
        )


def check_ours(old: Collection[str], new: dict[str, Planned], manifest: Manifest, repo: Path) -> None:
    """Each file of Rekha's is as it was written, or the change would pass over what somebody did to it, and no file
    of the team's is where a new one of Rekha's goes."""
    if drifted := changed_by_hand(old, manifest, repo):
        raise ChangeError(
            f"{first_of(drifted)} was changed by hand, and Rekha writes it. Fix: take the edit back "
            f"(`git log -- {drifted[0]}`). Or keep it as your own version: `{interview.RENDER_NEXT} --keep-edits`, in "
            "a pull request of its own, then change the answer."
        )
    check_in_the_way(new, manifest, repo)


def changed_by_hand(old: Collection[str], manifest: Manifest, repo: Path) -> list[str]:
    """Rekha's own files that aren't as it wrote them, and aren't recorded as the team's own version."""
    return [
        dest
        for dest, entry in sorted(manifest.files.items())
        if entry.kind == "owned" and dest in old and not GENERATED.search(dest) and file_drift(repo / dest, entry)
    ]


def first_of(paths: list[str]) -> str:
    return f"{paths[0]} (and {len(paths) - 1} more)" if len(paths) > 1 else paths[0]


def check_in_the_way(new: dict[str, Planned], manifest: Manifest, repo: Path) -> None:
    for dest, p in new.items():
        target = repo / dest
        if (
            p.kind != "owned"
            or manifest.get(dest)
            or is_migration(dest)
            or not (target.exists() or target.is_symlink())
        ):
            continue
        if content(target, p.mode) != p.data:
            if p.mode == LINK and target.is_dir():
                raise ChangeError(
                    f"{dest} is a folder of yours, and Rekha makes a link there. Fix: move what is in it to where the "
                    f"link goes ({(target.parent / p.data.decode()).resolve().relative_to(repo).as_posix()}), then "
                    "remove the folder, in a pull request of its own."
                )
            raise ChangeError(f"{dest} is a file of yours, and Rekha would write its own there. Fix: move yours first.")


def check_own_repo(repo: Path) -> None:
    top = git(repo, "rev-parse", "--show-toplevel")
    if top and Path(top.strip()).resolve() != repo and git(repo, "ls-files", ".rekha"):
        raise ChangeError(
            f"{repo} is a folder inside the git repo {top.strip()}. Rekha's repo has to be one of its own."
        )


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
    old, new = planned_for(data, pack, root), planned_for(new_data, pack, root)
    manifest = Manifest.load(repo)
    if why := other_version(manifest, data["rekha_version"]):
        raise ChangeError(why)
    _check_rendered(old, manifest, repo)
    check_ours(old, new, manifest, repo)

    check_own_repo(repo)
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
        new=new,
        stakes=(said[0], said[1]),
        rules_added=[f"{r}: {t[0]}" for r, t in rules[1].items() if r not in rules[0]],
        rules_gone=[f"{r}: {t[0]}" for r, t in rules[0].items() if r not in rules[1]],
        has_api="api" in pack.commands,
        rules_changed=[f"{r}: {t[0]}" for r, t in rules[1].items() if r in rules[0] and t != rules[0][r]],
    )
    turned: list[str] = []
    for dest in sorted(old.keys() | new.keys()):
        was, will = old.get(dest), new.get(dest)
        if GENERATED.search(dest):
            continue
        if was and will and was.data == will.data:
            continue
        one_file(change, repo, manifest, dest, was, will, committed=committed)
        if was and will and was.kind == will.kind == "seeded":
            turned.append(dest)
    for dest, base in written.originals(repo, manifest, turned).items():  # written by an older Rekha, perhaps
        lines = (d.decode("utf-8") for d in (old[dest].data, new[dest].data, base))
        change.bases[dest] = merge(dest, *lines)[0].encode("utf-8")
    word = "organisation" if qid == "E3" and not after else None
    still_there(change, repo, manifest, old, new, _name_gone(qid, before, after), word)
    if qid == "E3":  # the column is on every table of the team's that holds an organisation's rows
        ours = [p for p in tracked(repo) if is_migration(p) and p not in old]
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


def one_file(
    change: Difference,
    repo: Path,
    manifest: Manifest,
    dest: str,
    was: Planned | None,
    will: Planned | None,
    *,
    committed: bool,
) -> None:
    """One file the two renders don't write alike: into the part of `change` it belongs to."""
    some = will or was
    assert some is not None
    target = repo / dest
    there = target.is_file() or target.is_symlink()
    if is_migration(dest) and committed:
        if was or there:  # one that isn't there any more was renamed or squashed into another
            change.kept_migrations.append(dest)
            if was and will is None:
                folder = dest.split("migrations/")[0]
                app = folder.rstrip("/").rsplit("/", 1)[-1]
                app_stays = any(
                    d.startswith(folder) and d.endswith("/models.py") or d == f"{folder}apps.py" for d in change.new
                )
                models = re.findall(r'CreateModel\(\s*name="(\w+)"', was.data.decode("utf-8", "replace"))
                (change.dropped if app_stays else change.tables).extend(f"{app}.{m}" for m in models)
            elif was and will:  # a stack whose first migration holds every module's tables
                made = [SQL_TABLE.findall(side.data.decode("utf-8", "replace")) for side in (was, will)]
                change.dropped += [table for table in made[0] if table not in made[1]]
        else:
            change.created.append(dest)
        return
    if some.kind != "seeded":
        entry = manifest.get(dest)
        if entry is not None and entry.edited:
            change.by_hand.append(Place(dest, 0, YOUR_VERSION if will else change.outlived))
        else:
            verb = "new" if was is None else "goes" if will is None else "changes"
            change.owned.append(f"{dest} ({verb})")
        return
    if DECISION.match(dest) and committed:
        return
    if was is None:
        if there and read_text(target) != some.data.decode("utf-8"):
            change.by_hand.append(Place(dest, 0, "Rekha would write this file now, and there is one already"))
        elif not there:
            change.created.append(dest)
        return
    if not there:
        if will:
            lines = [p.data.decode("utf-8").splitlines(keepends=True) for p in (was, will)]
            parts = SequenceMatcher(None, *lines, autojunk=False).get_opcodes()
            wanted = [(tuple(lines[0][a:b]), tuple(lines[1][c:d])) for tag, a, b, c, d in parts if tag != "equal"]
            change.by_hand += [Place(dest, 0, f"{GONE}: {_wanted(*w)}", *w) for w in dict.fromkeys(wanted)]
        return
    current = read_text(target)
    if will is None:
        if target.is_symlink() or target.read_bytes() != was.data:
            change.by_hand.append(Place(dest, 0, change.outlived))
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
    """What each module's api.py offers in its `__all__`, or its api.ts in its `export { ... }`; a module folder
    with no such file isn't in it."""
    out: dict[str, set[str]] = {}
    for dest, p in files.items():
        if dest.endswith("/api.py") and "/modules/" in dest:
            names = re.search(rb"^__all__(?:: list\[str\])? = [\[(](.*?)[\])]", p.data, re.S | re.M)
            found = re.findall(r"""["'](\w+)["']""", names.group(1).decode("utf-8")) if names else []
            out[dest.split("/modules/")[1].removesuffix("/api.py")] = set(found)
        elif dest.endswith("/api.ts") and "/modules/" in dest:
            lists = re.findall(r"^export (?:type )?\{(.*?)\}", p.data.decode("utf-8"), re.S | re.M)
            out[dest.split("/modules/")[1].removesuffix("/api.ts")] = {n for text in lists for n in _named(text, 1)}
    return out


def still_there(
    change: Difference,
    repo: Path,
    manifest: Manifest,
    old: dict[str, Planned],
    new: dict[str, Planned],
    name: re.Pattern[str] | None,
    word: str | None = None,
) -> None:
    """Each place in the team's files that, once the change is made, still says a name that is gone, or imports
    what Rekha's modules no longer offer, or whose code uses a name with `word` in it."""
    was, will = _exports(old), _exports(new)
    offers = {m: was[m] - will[m] if m in will else None for m in was if was[m] - will.get(m, set()) or m not in will}
    known = {(p.path, p.line) for p in change.by_hand}
    for path in tracked(repo):
        entry = manifest.get(path)
        if path.startswith(HISTORY) or is_migration(path) or GENERATED.search(path) or path in change.deleted:
            continue
        ours = change.new.get(path)
        if entry is not None and entry.kind != "seeded" or ours is not None and ours.kind != "seeded":
            continue
        script = path.endswith(SCRIPT)
        code = (script or path.endswith(".py")) and bool(offers or word)
        if not name and not code:
            continue
        text = (change.merged[path].decode("utf-8") if path in change.merged else read_text(repo / path)) or ""
        imports, uses = (_script_imports, _script_uses) if script else (_imports, _uses)
        places = imports(text, offers) if code else []
        if code and word:
            places += [(n, f"uses {used}") for n, used in uses(text, word) if n not in {line for line, _ in places}]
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


def _named(text: str, side: int) -> list[str]:
    """The names in the braces of a TypeScript import or export: of `a as b`, `a` (0) or `b` (1)."""
    items = (re.split(r"\s+as\s+", i.strip().removeprefix("type ")) for i in text.split(",") if i.strip())
    return [i[0 if side == 0 else -1].strip() for i in items]


FROM = re.compile(
    r"(?:^(?:import|export)\b([^;]*?)\bfrom\s+|\bimport\(\s*)"
    r"[\"'](?:(?:#|[./]+/)modules/|(?:\.\./)+)(\w+)/([\w./-]+)[\"']",
    re.M,
)


def _script_imports(text: str, offers: dict[str, set[str] | None]) -> list[tuple[int, str]]:
    """`_imports`, of TypeScript: through `#modules/core/api.ts` or `../core/api.ts`, an `export ... from` too."""
    out = []
    for found in FROM.finditer(text):
        what, module, file = found.groups()
        if module not in offers:
            continue
        line, names = text.count("\n", 0, found.start()) + 1, offers[module]
        if names is None:
            out.append((line, f"imports modules/{module}/{file}, which goes"))
            continue
        braces = re.search(r"\{(.*)\}", what or "*", re.S)
        if braces is None and names:  # `import * as`, `export *` or `import()`
            out.append((line, f"imports all of modules/{module}, of which {', '.join(sorted(names))} goes"))
        used = [n for n in _named(braces[1], 0) if n in names] if braces else []
        out += [(line, f"imports {n} of modules/{module}, which goes") for n in used]
    return out


SAID = re.compile(r"/\*.*?\*/|//[^\n]*|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'", re.S)  # a comment or a text


def _script_uses(text: str, word: str) -> list[tuple[int, str]]:
    """`_uses`, of TypeScript, read as words: a comment or a text that is more than a name doesn't count."""

    def kept(found: re.Match[str]) -> str:
        said = found.group()
        return said if re.fullmatch(r"([\"'])[\w.]+\1", said) else "\n" * said.count("\n")

    out: dict[int, str] = {}
    for n, line in enumerate(SAID.sub(kept, text).split("\n"), start=1):
        for name in re.findall(r"[\w$]+", line):
            if word in name.casefold():
                out.setdefault(n, name)
    return sorted(out.items())


# --- writing it --------------------------------------------------------------------------------


def check_branch(repo: Path, what: str = "A changed answer", branch_name: str = "change-setup") -> None:
    branch = (git(repo, "symbolic-ref", "--short", "-q", "HEAD") or "").strip()
    default = (git(repo, "symbolic-ref", "--short", "-q", "refs/remotes/origin/HEAD") or "").strip()
    if branch in ("", "main", "master", default.removeprefix("origin/")):
        raise ChangeError(
            f"{what} goes through a pull request, and this is {branch or 'no branch'}. "
            f"Fix: git switch -c {branch_name}, then run it again."
        )
    if git(repo, "rev-parse", "-q", "--verify", "MERGE_HEAD"):
        raise ChangeError("A merge is under way here. Fix: finish it first (`git merge --continue`).")
    if git(repo, "status", "--porcelain", "--untracked-files=all") != "":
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
        check_branch(repo)
    change = preview(profile_path, qid, value, rekha_root)
    with all_or_nothing(repo, change):
        result = write(profile_path, repo, change, rekha_root)
        if not committed:
            return Applied(change, result, None, None)
        decision = _write_decision(repo, change, words or "", today)
        return Applied(change, result, decision, _write_plan(repo, change))


def write(profile_path: Path, repo: Path, change: Difference, rekha_root: Path | None) -> RenderResult:
    """The profile, the render, and the team's files. Inside `all_or_nothing`."""
    manifest = Manifest.load(repo)
    for dest in [*change.created, *change.deleted]:
        manifest.remove(dest)  # so that the render writes it, now or when the answer is changed back
    manifest.rekha_version = rekha.__version__
    atomic_write_text(profile_path, dump_profile(change.data))
    manifest.save(repo)
    result = render(profile_path, repo, rekha_root=rekha_root)
    for dest, data in change.merged.items():
        mode = (repo / dest).stat().st_mode & 0o777
        atomic_write_bytes(repo / dest, data, mode=mode)
    for dest in change.deleted:
        (repo / dest).unlink(missing_ok=True)
    written.record(repo, change.bases)
    return result


@contextmanager
def all_or_nothing(repo: Path, change: Difference) -> Iterator[None]:
    """A change that fails on the way, or is told to stop, leaves every file as it was."""

    def stop(number: int, _frame: object) -> None:
        raise SystemExit(f"it was told to stop (signal {number})")

    def present() -> set[str]:
        folders = [repo / DECISIONS, repo / "docs/plans/active"]
        found = {f.relative_to(repo).as_posix() for folder in folders if folder.is_dir() for f in folder.iterdir()}
        return found | touched

    touched = {
        *Manifest.load(repo).files,
        MANIFEST_PATH.as_posix(),
        interview.PROFILE.as_posix(),
        AS_WRITTEN,
        *change.created,
        *change.merged,
    }
    touched |= {line.rsplit(" (", 1)[0] for line in change.owned}

    def there(path: str) -> tuple[bytes, int | None] | None:
        file = repo / path
        if file.is_symlink():
            return content(file, LINK) or b"", None
        return (file.read_bytes(), file.stat().st_mode & 0o777) if file.is_file() else None

    before = {p: now for p in present() if (now := there(p))}
    listens = threading.current_thread() is threading.main_thread()
    was = signal.signal(signal.SIGTERM, stop) if listens else None  # what ends a command that took too long
    try:
        yield
    except BaseException as e:
        for path in present():
            file, now, then = repo / path, there(path), before.get(path)
            if then is None and now:
                file.unlink()
                prune_empty_parents(repo, path)
            elif then and then != now:
                data, mode = then
                if now:
                    file.unlink()
                if mode is None:
                    write_link(file, data.decode("utf-8"))
                else:
                    atomic_write_bytes(file, data, mode=mode)
        if (repo / unpack.ARCHIVE).is_file():
            unpack.unpack(repo)
        if isinstance(e, (OSError, ValueError, LookupError, SystemExit)):
            raise ChangeError(f"It stopped on the way, and every file is as it was before. What stopped it: {e}") from e
        raise
    finally:
        if listens:
            signal.signal(signal.SIGTERM, was)


def _write_decision(repo: Path, change: Change, words: str, today: date) -> str:
    tool = repo_tool("decision")
    path: Path = tool.new_decision(
        repo,
        f"change-{change.qid.lower()}",
        f"The setup's answer on {change.header} changed",
        today,
        modules=modules_touched(repo, change) or ["repo"],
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


def left(change: Difference) -> list[str]:
    """The work left, one line each, for the plan and the report."""
    out = list(change.work)
    if change.by_hand:
        files = len({p.path for p in change.by_hand})
        places = f"{count(len(change.by_hand), 'place')} in {count(files, 'file')}"
        out.append(f"{places} changed by hand to fit {change.fits}.")
    if change.tables:
        out.append(
            f"{', '.join(change.tables)}: the code goes and the database keeps the table with what it holds. "
            "Dropping it deletes stored data, so ask first."
        )
    apps = {m.split("/migrations/")[0].rsplit("/", 1)[-1] for m in change.kept_migrations}
    one_folder = bool(change.kept_migrations) and not any("/modules/" in m for m in change.kept_migrations)
    if stale := ", ".join(sorted(apps - {t.split(".")[0] for t in change.tables})):
        drops = f" It deletes {', '.join(change.dropped)} with what it holds: ask first." if change.dropped else ""
        out.append(
            f"A new migration for what changed in the tables: make new-migration MODULE=<name>.{drops}"
            if one_folder
            else f"A new migration where the tables changed: make new-migration MODULE=<name>, for {stale}, and for "
            f"any other module whose tables change with them.{drops}"
        )
    return out


def _in_short(change: Change) -> str:
    was, will = (" ".join(text.split()) for text in (change.before, change.after))
    return f"{change.qid} ({change.header}) was {was} and is now {will}."


def count(n: int, what: str) -> str:
    return f"{n} {what}{'' if n == 1 else 's'}"


def module_names(repo: Path) -> list[str]:
    found = repo_tool("decision").layer_names(repo)
    return list(found[0]) if found else []


def modules_touched(repo: Path, change: Difference) -> list[str]:
    """The modules with a file the change touches or leaves to do."""
    paths = [*change.merged, *change.kept_migrations, *(p.path for p in change.by_hand)]
    return [n for n in module_names(repo) if any(f"modules/{n}/" in p for p in paths)]


def _write_plan(repo: Path, change: Change) -> str | None:
    return write_plan(
        repo,
        change,
        name=f"change-{change.qid.lower()}",
        title=f"{change.header}, changed to {' '.join(change.after.split())}",
        task="the owner's words, in the decision of the same name",
        goal=f"The app goes by the new answer everywhere. {_in_short(change)}",
    )


def write_plan(repo: Path, change: Difference, *, name: str, title: str, task: str, goal: str) -> str | None:
    """A plan for the work left, in docs/plans/active/; None when there is none."""
    work = left(change)
    if not work:
        return None
    tool = repo_tool("plan")
    names = module_names(repo)
    modules = modules_touched(repo, change) or [n for n in names if n == change.data["modules"]["first"]] or names[:1]
    first, n = name, 2
    while any((repo / folder / f"{name}.md").exists() for folder in ("docs/plans/active", "docs/plans/done")):
        name, n = f"{first}-{n}", n + 1
    by_hand = together(change.by_hand)
    notes = [f"- {p}" for p in by_hand[: tool.MAX_NOTES - 1]]
    if len(by_hand) > len(notes):
        notes.append(f"- and {len(by_hand) - len(notes)} more: `git grep` the old words.")
    covers = ", ".join(f"A{i}" for i in range(1, len(work) + 1))
    lines = [
        f"# Plan: {title}",
        f"- Task: {task}",
        "- Status: active",
        f"- Modules: {', '.join(modules)}",
        "- Features: none",
        "- Last verified commit: none yet",
        "- Next step: the first item below that isn't done; `make verify` says what is still open.",
        "",
        "## Goal",
        goal,
        "",
        "## Acceptance",
        "| Id | Item | Status | Evidence |",
        "|---|---|---|---|",
        *(f"| A{i} | {w.replace('|', '/')} | not started | |" for i, w in enumerate(work, start=1)),
        "",
        "## Slices",
        "| # | Slice | Covers | Status | PR |",
        "|---|---|---|---|---|",
        f"| 1 | {change.fits[0].upper()}{change.fits[1:]} and what it leaves | {covers} | open | |",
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
    was, will = change.stakes
    out = [f"{change.qid} ({change.header}): {change.before} -> {change.after}", *(f"- {a}" for a in change.also)]
    if was != will:
        out.append("")
        for when, stakes in (("before", was), ("after", will)):
            out.append(f"At stake {when}: {', '.join(stakes) or 'nothing'}.")
    return out + what_changes(change)


def some(title: str, items: list[str]) -> list[str]:
    if not items:
        return []
    rest = [f"- and {len(items) - SHOWN} more"] if len(items) > SHOWN else []
    return ["", f"{title}:", *(f"- {i}" for i in items[:SHOWN]), *rest]


def what_changes(change: Difference) -> list[str]:
    return [
        *some("Checked from now on", change.rules_added),
        *some("No longer checked", change.rules_gone),
        *some("Checked in another way", change.rules_changed),
        *some("Files Rekha writes", change.owned),
        *some("New files, yours from then on", change.created),
        *some("Your files, changed only in lines Rekha wrote and nobody touched", sorted(change.merged)),
        *some(f"Files that go ({change.goes})", change.deleted),
        *some("To change by hand", together(change.by_hand)),
        *some("Work left", left(change)),
    ]


def next_steps(change: Difference, last: tuple[str, ...] = ("make api", "make setup")) -> str:
    """What brings the repo up to date, in an order that works: `make setup` runs the app, which can't start while
    code still imports what is gone, and needs the files `make api` makes."""
    semgrep = "tools/checks/scanners/semgrep"
    locks = {
        "uv lock": {"pyproject.toml"},
        f"uv lock --project {semgrep}": {f"{semgrep}/pyproject.toml"},
        "pnpm install --lockfile-only": {"frontend/package.json", "pnpm-workspace.yaml"},
    }
    touched = change.touched()
    lock = [command for command, files in locks.items() if files & touched]
    hand = ["the changes by hand"] if change.by_hand else []
    new = ["the new migrations"] if change.kept_migrations else []
    return ", ".join([*hand, *new, *(f"`{c}`" for c in [*lock, *last] if c != "make api" or change.has_api)])

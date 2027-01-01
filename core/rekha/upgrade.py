"""`rekha upgrade`: a repo an older Rekha set up, brought up to this one (section 02).

Rekha's own files are written again. In the team's, the lines that Rekha wrote and nobody touched become what this
Rekha writes, and every other place is listed: the merge of `rekha change`, from what the older Rekha wrote
(rekha/written.py) to what this one writes. Nothing of the older Rekha has to be fetched or run. Without `--apply`
nothing is written."""

from __future__ import annotations

import copy
import functools
import re
import tomllib
from dataclasses import dataclass, field, replace
from difflib import unified_diff
from pathlib import Path
from typing import Any

import rekha
from rekha import interview, unpack, written
from rekha.change import (
    GENERATED,
    GONE,
    ChangeError,
    Difference,
    Place,
    all_or_nothing,
    changed_by_hand,
    check_branch,
    check_in_the_way,
    check_own_repo,
    first_of,
    git,
    merge,
    next_steps,
    one_file,
    planned_for,
    read_text,
    some,
    still_there,
    what_changes,
    write,
    write_plan,
)
from rekha.expr import truth
from rekha.fsutil import atomic_write_bytes, atomic_write_text
from rekha.manifest import LINK, Entry, Manifest, content, file_drift, sha256_bytes, version_number
from rekha.manifest import VERSION as VERSION_TEXT
from rekha.pack import Pack, load_pack
from rekha.preflight import has_commit
from rekha.profile import ProfileError, pack_name_problems, read_json_object, validate_profile
from rekha.render import RULES_MD, Planned, is_migration, other_version, rules_md_rules

NOTES = rekha.CORE / "upgrades"
LAST = ("make setup", "make api", "make fix")  # setup first: the installed packages are the older Rekha's
UNKNOWN = "what Rekha first wrote here isn't known any more: compare it with the new version yourself"
NO_LONGER = "Rekha no longer writes this file, and you changed it: take it out, or keep it as yours"
NUMBERED = re.compile(r"/migrations/\d+\w*\.py$")
MODULE = re.compile(r"(?:^|/)modules/([a-z][a-z0-9_]*)/|^docs/spec/([a-z][a-z0-9_]*)\.md$")
VERSION = re.compile(r"\d+(?:\.\d+)+")


@dataclass(kw_only=True)
class Upgrade(Difference):
    before: str  # Rekha's version, then and now
    after: str
    notes: list[str]  # what changes for a person, in words
    answers: list[str]  # questions that came or went
    own: dict[str, bytes] = field(default_factory=dict)  # the team's versions of Rekha's files, as they will be
    carried: list[str] = field(default_factory=list)  # those of them that change, or are the team's from now on
    unknown: list[str] = field(default_factory=list)
    same: bool = False  # nothing to do at all

    def touched(self) -> set[str]:
        return super().touched() | set(self.carried)


@dataclass
class Upgraded:
    upgrade: Upgrade
    plan: str | None
    places: Path | None  # each place to change by hand, in full


@functools.cache
def release_notes() -> tuple[tuple[tuple[int, ...], dict[str, Any]], ...]:
    """(version, what core/upgrades/<version>.toml says), oldest first."""
    found = ((version_number(p.stem), tomllib.loads(p.read_text(encoding="utf-8"))) for p in NOTES.glob("*.toml"))
    return tuple(sorted(found, key=lambda pair: pair[0]))


def preview(
    profile_path: Path,
    *,
    keep_edits: bool = False,
    answers: dict[str, str] | None = None,
    rekha_root: Path | None = None,
) -> Upgrade:
    """What the upgrade would do. Reads only."""
    root = rekha_root or rekha.ROOT
    repo = Path(profile_path).resolve().parent.parent
    data = read_json_object(Path(profile_path), what="profile")
    manifest = Manifest.load(repo)
    before = _check_version(data, manifest, repo)
    check_own_repo(repo)
    pack = load_pack(root, str(data.get("pack")))
    new_data, came_or_went = _profile_now(data, pack, answers or {})
    new = planned_for(new_data, pack, root)
    drifted = changed_by_hand(manifest.files, manifest, repo)
    _check_edits(drifted, manifest, repo, keep_edits)
    check_in_the_way(new, manifest, repo)

    upgrade = Upgrade(
        data=new_data,
        new=new,
        has_api="api" in pack.commands,
        outlived=NO_LONGER,
        goes="Rekha no longer writes them, and nobody touched them",
        fits=f"Rekha {rekha.__version__}",
        before=before,
        after=rekha.__version__,
        notes=[],
        answers=came_or_went,
    )
    for version, said in release_notes():
        if version_number(before) < version <= version_number(rekha.__version__):
            about = {"answers": new_data["answers"]}
            changes = [c for c in said["change"] if "when" not in c or truth(c["when"], about)]
            upgrade.notes += [c["says"] for c in changes]
            upgrade.work += [c["work"] for c in changes if "work" in c]

    bases = written.originals(repo, manifest, manifest.files)
    _check_history(bases, new, manifest, repo)
    old = {
        dest: Planned(dest, entry.kind, bases[dest], entry.mode, {}, "as written")
        for dest, entry in manifest.files.items()
        if dest in bases
    }
    committed = has_commit(repo)
    for dest in sorted(manifest.files.keys() | new.keys()):
        if GENERATED.search(dest):
            continue
        entry, will = manifest.get(dest), new.get(dest)
        if entry is None and will and will.kind == "seeded" and _module_of_theirs(dest, manifest):
            continue
        if is_migration(dest):
            if entry and dest not in old:
                continue  # rewritten by the team, or squashed: their own history of the database
            if not (dest in old and will and old[dest].data == will.data):
                one_file(upgrade, repo, manifest, dest, old.get(dest), will, committed=committed)
        elif entry is None:
            assert will is not None
            if will.kind != "seeded":
                upgrade.owned.append(f"{dest} (new)")
            else:
                one_file(upgrade, repo, manifest, dest, None, will, committed=committed)
        elif _their_version(repo, dest, entry, will, drifted):
            _own_version(upgrade, repo, dest, entry, bases.get(dest), will)
        elif entry.kind == "seeded" or (will and will.kind == "seeded"):
            _team_file(upgrade, repo, manifest, dest, entry, old.get(dest), will, committed=committed)
        elif will is None:
            upgrade.owned.append(f"{dest} (goes)")
        elif (entry.sha256, entry.mode) != (sha256_bytes(will.data), will.mode):
            upgrade.owned.append(f"{dest} (changes)")
    _rules(upgrade, repo, old.get(RULES_MD))
    upgrade.work += _two_ends(upgrade, repo, manifest)
    upgrade.by_hand = [p for p in upgrade.by_hand if not _newer_already(p, repo)]
    still_there(upgrade, repo, manifest, old, new, None)
    found = (upgrade.owned, upgrade.merged, upgrade.created, upgrade.deleted, upgrade.by_hand, upgrade.kept_migrations)
    upgrade.same = not any((*found, upgrade.carried)) and new_data == data and before == rekha.__version__
    return upgrade


def _two_ends(upgrade: Upgrade, repo: Path, manifest: Manifest) -> list[str]:
    """Rekha's new migrations that land in a folder where the team has written some of its own since."""
    out = []
    for folder in sorted({d.rsplit("/", 1)[0] for d in upgrade.created if NUMBERED.search(d)}):
        ours = [f for f in (repo / folder).glob("0*.py") if manifest.get(f"{folder}/{f.name}") is None]
        if ours:
            app = folder.split("/")[-2]
            out.append(
                f"{app} has a new migration of Rekha's beside yours: `uv run python backend/manage.py makemigrations "
                f"--merge {app}` joins them."
            )
    return out


def _check_version(data: dict[str, Any], manifest: Manifest, repo: Path) -> str:
    """The version that set the repo up, where this Rekha can take it on from there."""
    asked_by = data.get("rekha_version")
    if not manifest.files or not isinstance(asked_by, str) or not VERSION_TEXT.fullmatch(asked_by):
        raise ChangeError(f"{repo} isn't a repo Rekha has written. Fix: run this in the folder of one.")
    wrote = manifest.written_by(asked_by) or ()
    if wrote > version_number(rekha.__version__):
        raise ChangeError(str(other_version(manifest, asked_by)))
    if unpack.ARCHIVE not in manifest.files:
        raise ChangeError(
            "This repo is from before Rekha kept its tools in one file, which is too old to bring up to date. Fix: set "
            "up a new folder with the same answers (.rekha/profile.json), then move your own modules over."
        )
    return ".".join(map(str, wrote))


def _check_history(bases: dict[str, bytes], new: dict[str, Planned], manifest: Manifest, repo: Path) -> None:
    """A clone that holds only the last commits can't say what Rekha first wrote, where the repo keeps no copy."""
    short = (git(repo, "rev-parse", "--is-shallow-repository") or "").strip() == "true"
    if short and any(
        e.kind == "seeded" and d not in bases and (d not in new or e.sha256 != sha256_bytes(new[d].data))
        for d, e in manifest.files.items()
        if not GENERATED.search(d)
    ):
        raise ChangeError(
            "This clone holds only part of the repo's history, and what Rekha first wrote is in the rest. "
            "Fix: `git fetch --unshallow`, then run it again."
        )


def _check_edits(drifted: list[str], manifest: Manifest, repo: Path, keep_edits: bool) -> None:
    gone = [d for d in drifted if file_drift(repo / d, manifest.files[d]) == "missing"]
    if gone:
        raise ChangeError(
            f"{first_of(gone)}: Rekha's, and missing here. Fix: put it back from git (`git log -- {gone[0]}`)."
        )
    if drifted and not keep_edits:
        raise ChangeError(
            f"{first_of(drifted)} was changed by hand, and Rekha writes it. Fix: take the edit back "
            f"(`git log -- {drifted[0]}`), or add --keep-edits, where the owner decided it: yours then stays, with "
            "what the new Rekha changes carried into it."
        )


def _profile_now(data: dict[str, Any], pack: Pack, given: dict[str, str]) -> tuple[dict[str, Any], list[str]]:
    """The profile as this Rekha would write it from the same answers, and which questions came or went."""
    new = copy.deepcopy(data)
    for qid, value in given.items():
        if qid in new["answers"]:
            raise ChangeError(f"{qid} has its answer already. Fix: change it with `rekha change`, after the upgrade.")
        new["answers"][qid] = interview.normalize(interview.question(qid), interview.typed_value(qid, value))
        new["sources"][qid] = "owner"
    if missing := interview.unanswered(new, pack):
        asks = "; ".join(f"{q.id} ({q.header}): {q.text}" for q in missing)
        raise ChangeError(
            f"This Rekha asks what the older one didn't: {asks}. Fix: ask the owner, then add "
            + " ".join(f"--answer {q.id}='<their answer>'" for q in missing)
        )
    answers, sources = interview.completed(new, pack)
    came = [q for q in interview.load_questions() if q.id in answers and q.id not in data["answers"]]
    went = [qid for qid in data["answers"] if qid not in answers]
    new["answers"] = {
        **{k: v for k, v in new["answers"].items() if k in answers},
        **{q.id: answers[q.id] for q in came},
    }
    new["sources"] = {k: v for k, v in new["sources"].items() if k not in went} | {q.id: sources[q.id] for q in came}
    tools = [*new["adapters"], *(a for a in interview.DEFAULT_ADAPTERS if a not in new["adapters"])]  # never asked
    was = data.get("versions") or {}  # in the order the profile has them: a diff shows only what moved
    versions = {k: pack.versions[k] for k in was if k in pack.versions} | dict(pack.versions)
    new |= {"rekha_version": rekha.__version__, "versions": versions, "adapters": tools}
    problems = validate_profile(new) or pack_name_problems(new, pack)
    if problems:
        raise ProfileError(problems)
    said = [
        f"{q.id} ({q.header}): {interview.label_of(q, answers[q.id])}"
        + ("" if q.id in given else ", Rekha's own pick: ask the owner, and change it with `rekha change`")
        for q in came
    ]
    return new, [*said, *(f"{qid} is no longer asked, and its answer goes" for qid in went)]


def _module_of_theirs(dest: str, manifest: Manifest) -> bool:
    """A file of a module that `make new-module` wrote: it was never Rekha's render's, so there is nothing to merge."""
    found = MODULE.search(dest)
    name = (found[1] or found[2]) if found else None
    return name is not None and not any((m := MODULE.search(d)) and name in m.groups() for d in manifest.files)


def _their_version(repo: Path, dest: str, entry: Entry, will: Planned | None, drifted: list[str]) -> bool:
    """A file of Rekha's that the team made its own, or one of theirs they changed that is Rekha's from now on."""
    if entry.edited or dest in drifted:
        return True
    return (
        entry.kind == "seeded"
        and will is not None
        and will.kind == "owned"
        and file_drift(repo / dest, entry) == "changed"
    )


def _own_version(
    upgrade: Upgrade, repo: Path, dest: str, entry: Entry, base: bytes | None, will: Planned | None
) -> None:
    """The team's own version of a file of Rekha's, with what the new Rekha changes carried into it."""
    now = content(repo / dest, entry.mode) or b""
    if will is None:
        upgrade.by_hand.append(Place(dest, 0, NO_LONGER))
        return
    upgrade.own[dest] = now
    upgrade.bases[dest] = will.data
    current = read_text(repo / dest)
    if not entry.edited or will.data not in (base, now):
        upgrade.carried.append(dest)
    if will.data in (base, now):
        return
    if base is None or current is None:
        upgrade.by_hand.append(Place(dest, 0, UNKNOWN))
        upgrade.unknown.append(dest)
        return
    text, places = merge(dest, base.decode("utf-8"), will.data.decode("utf-8"), current)
    upgrade.own[dest] = text.encode("utf-8")
    upgrade.by_hand += places


def _team_file(
    upgrade: Upgrade,
    repo: Path,
    manifest: Manifest,
    dest: str,
    entry: Entry,
    was: Planned | None,
    will: Planned | None,
    *,
    committed: bool,
) -> None:
    target = repo / dest
    if will is not None:
        if entry.sha256 == sha256_bytes(will.data):
            return
        upgrade.bases[dest] = will.data
    if was is not None:
        one_file(upgrade, repo, manifest, dest, was, will, committed=committed)
    elif will and not target.exists():
        upgrade.by_hand.append(Place(dest, 0, f"{GONE}, and {UNKNOWN}"))
        upgrade.unknown.append(dest)
    elif target.is_file() and not (will and target.read_bytes() == will.data):
        upgrade.by_hand.append(Place(dest, 0, UNKNOWN if will else NO_LONGER))
        if will:
            upgrade.unknown.append(dest)


def _rules(upgrade: Upgrade, repo: Path, was: Planned | None) -> None:
    """Which rules the new Rekha checks that the old one didn't. The owner's nevers are theirs, and no news."""
    new, now = upgrade.new.get(RULES_MD), read_text(repo / RULES_MD)
    if was is None or new is None:
        return
    old, will = (
        {r: t for r, t in rules_md_rules(p.data.decode("utf-8")).items() if not r.startswith("R-NEVER-")}
        for p in (was, new)
    )
    here = rules_md_rules(now or "")
    upgrade.rules_added = [f"{r}: {t[0]}" for r, t in will.items() if r not in old and r not in here]
    upgrade.rules_gone = [f"{r}: {t[0]}" for r, t in old.items() if r not in will]
    upgrade.rules_changed = [f"{r}: {t[0]}" for r, t in will.items() if r in old and t != old[r] and t != here.get(r)]


def _newer_already(place: Place, repo: Path) -> bool:
    """Whether the lines differ only in version numbers, and the team's are at least as new: their own updates."""
    wanted = [line for line in place.will if line.strip()]
    if not wanted or [VERSION.sub("#", x) for x in wanted] != [VERSION.sub("#", x) for x in place.was if x.strip()]:
        return False
    have: dict[str, list[tuple[int, ...]]] = {}
    for line in (read_text(repo / place.path) or "").splitlines():
        have.setdefault(VERSION.sub("#", line).strip(), []).append(_versions(line))
    return all(any(h >= _versions(line) for h in have.get(VERSION.sub("#", line).strip(), [])) for line in wanted)


def _versions(line: str) -> tuple[int, ...]:
    return tuple(int(n) for v in VERSION.findall(line) for n in v.split("."))


# --- writing it --------------------------------------------------------------------------------


def apply(
    profile_path: Path,
    *,
    keep_edits: bool = False,
    answers: dict[str, str] | None = None,
    rekha_root: Path | None = None,
) -> Upgraded:
    """Write the upgrade, on a branch, and a plan for the work left."""
    profile_path = Path(profile_path).resolve()
    repo = profile_path.parent.parent
    if has_commit(repo):
        check_branch(repo, "An upgrade", "upgrade-rekha")
    upgrade = preview(profile_path, keep_edits=keep_edits, answers=answers, rekha_root=rekha_root)
    if upgrade.same:
        return Upgraded(upgrade, None, None)
    full = _in_full(upgrade, repo)
    with all_or_nothing(repo, upgrade):
        manifest, outlived = Manifest.load(repo), {p.path for p in upgrade.by_hand if p.says == NO_LONGER}
        for dest, entry in list(manifest.files.items()):
            will = upgrade.new.get(dest)
            if will is None and (entry.kind == "seeded" or dest in outlived):
                manifest.remove(dest)  # Rekha no longer writes it: what is left of it is the team's alone
            elif dest in upgrade.own:
                sha = sha256_bytes(content(repo / dest, entry.mode) or b"")
                manifest.files[dest] = replace(entry, kind="owned", sha256=sha, edited="yes")
            elif entry.kind == "seeded" and will and will.kind == "owned" and not (repo / dest).exists():
                manifest.remove(dest)  # Rekha's from now on, so it is written again
        manifest.save(repo)
        write(profile_path, repo, upgrade, rekha_root)
        _record_own(upgrade, repo)
        plan = write_plan(
            repo,
            upgrade,
            name=f"upgrade-{upgrade.after.replace('.', '-')}",
            title=f"Rekha {upgrade.before} to {upgrade.after}",
            task="`/rekha:upgrade`: bring this repo up to the newer Rekha",
            goal=f"The repo works as Rekha {upgrade.after} sets one up, with the team's own changes kept.",
        )
    return Upgraded(upgrade, plan, _write_places(repo, full))


def _record_own(upgrade: Upgrade, repo: Path) -> None:
    manifest = Manifest.load(repo)
    for dest, data in upgrade.own.items():
        if manifest.files[dest].mode != LINK:  # a link of theirs is as they left it
            atomic_write_bytes(repo / dest, data, mode=(repo / dest).stat().st_mode & 0o777)
        edited = None if data == upgrade.new[dest].data else "yes"  # the same as Rekha's again
        manifest.files[dest] = replace(manifest.files[dest], sha256=sha256_bytes(data), edited=edited)
    manifest.save(repo)


def _in_full(upgrade: Upgrade, repo: Path) -> str:
    """What the new Rekha wants in each place it left alone, whole: the list cuts long lines. Then all it changes in
    each of those files: the lines around a place may have changed already."""
    out = []
    for p in upgrade.by_hand:
        if p.was or p.will:
            out.append(f"=== {p}".split(": ")[0])
            out += [f"{sign}{line.rstrip()}" for sign, lines in (("-", p.was), ("+", p.will)) for line in lines]
    bases = written.originals(repo, manifest := Manifest.load(repo), manifest.files)
    for dest in dict.fromkeys(p.path for p in upgrade.by_hand if p.was or p.will):
        was, will = (d.decode("utf-8", "replace").splitlines() for d in (bases[dest], upgrade.new[dest].data))
        title = f"=== {dest}, all that Rekha changes in it"
        out += [title, *unified_diff(was, will, f"Rekha {upgrade.before}", f"Rekha {upgrade.after}", lineterm="")]
    for dest in upgrade.unknown:
        now = (read_text(repo / dest) or "").splitlines()
        wanted = upgrade.new[dest].data.decode("utf-8", "replace").splitlines()
        out += [f"=== {dest}", *unified_diff(now, wanted, "yours", "Rekha's now", lineterm="")]
    return "\n".join(out) + "\n" if out else ""


def _write_places(repo: Path, full: str) -> Path | None:
    """In git's own folder, so that it is never committed."""
    where = git(repo, "rev-parse", "--git-path", "rekha-upgrade.diff")
    if not full or not where:
        return None
    path = repo / where.strip()
    atomic_write_text(path, full)
    return path


# --- in words ----------------------------------------------------------------------------------


def page(upgrade: Upgrade) -> list[str]:
    """The upgrade on one page, for the agent to put to the owner."""
    if upgrade.same:
        return [f"This repo is as Rekha {upgrade.after} writes it: there is nothing to bring up to date."]
    return [
        f"Rekha {upgrade.before} -> {upgrade.after}",
        *some("What changes for you", upgrade.notes),
        *some("Questions", upgrade.answers),
        *some("Rekha's files that you changed: yours stay, with what is new in them", upgrade.carried),
        *what_changes(upgrade),
    ]


__all__ = ["Upgrade", "Upgraded", "apply", "next_steps", "page", "preview", "release_notes"]

"""The `rekha` command line. Exit codes: 0 ok, 1 problems found, 2 usage, 3 owned-file drift."""

from __future__ import annotations

import argparse
import io
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

import rekha
from rekha import __version__

OK, PROBLEMS, USAGE, DRIFT = 0, 1, 2, 3
NOT_RECORDED = 4  # health: a Rekha folder this computer has no record of the owner setting up (rekha.owned)


class UsageError(Exception):
    pass


def _date(text: str) -> str:
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} isn't a date; use YYYY-MM-DD") from None


def _shared(p: argparse.ArgumentParser, *, suppress: bool) -> None:
    """--pack and --date work before or after an interview action."""
    default: Any = argparse.SUPPRESS if suppress else None
    p.add_argument("--pack", default=default, help="the stack pack (default: the draft's, else django-react)")
    p.add_argument("--date", type=_date, default=default, help="the profile's `created` date (default: today)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rekha", description="Rekha: set up an agent-native repo.")
    parser.add_argument("--version", action="version", version=f"rekha {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="{interview,render,change,upgrade,check,identities,health}")

    iv = sub.add_parser("interview", help="the interview, as data (reads and writes .rekha/profile.draft.json)")
    iv.add_argument("--answers", type=Path, help="replay an answers file without the question tool")
    iv.add_argument("--out", type=Path, help="with --answers: the folder to write .rekha/profile.json in")
    _shared(iv, suppress=False)
    actions = iv.add_subparsers(dest="action", metavar="{next,answer,playback,confirm,never}")
    _shared(actions.add_parser("next", help="the next round of questions, as JSON"), suppress=True)
    answer = actions.add_parser("answer", help="save one answer at once")
    answer.add_argument("qid", help="a question id, or `modules`")
    answer.add_argument("value", help="JSON (plain text is taken as a string)")
    answer.add_argument("--source", choices=["owner", "default"], default="owner")
    _shared(answer, suppress=True)
    pb = actions.add_parser("playback", help="the one-page playback, as JSON (--text: as plain lines)")
    pb.add_argument("--text", action="store_true", help="print the page as plain lines, not JSON")
    _shared(pb, suppress=True)
    _shared(actions.add_parser("confirm", help="turn the draft into .rekha/profile.json"), suppress=True)
    nv = actions.add_parser("never", help="after confirm, before the first commit: change one never's kind of check")
    nv.add_argument("rule", help="the never: its number (2) or its id (R-NEVER-2)")
    nv.add_argument("--capability", required=True, help="its new kind of check, or prose-only")
    nv.add_argument("--params", help="the check's parameters, as a JSON object (not for prose-only)")
    nv.add_argument("--reason", help="why no check fits (prose-only)")
    _shared(nv, suppress=True)

    rd = sub.add_parser("render", help="turn a profile into a repo (no AI, the same every time)")
    rd.add_argument("--profile", type=Path, required=True, help="the profile (.rekha/profile.json)")
    rd.add_argument("--out", type=Path, help="the repo folder (default: the profile's repo, else this folder)")
    edited = rd.add_mutually_exclusive_group()
    edited.add_argument("--overwrite-owned", action="store_true", help="replace owned files that were edited")
    edited.add_argument(
        "--keep-edits",
        action="store_true",
        help="keep owned files that were edited, as the team's own version from now on",
    )

    ch = sub.add_parser("change", help="change one answer after the setup: says what it does, writes only with --apply")
    ch.add_argument("qid", help="the question's id, like B2")
    ch.add_argument("value", help="the new answer, as `rekha interview answer` takes it (a list is given whole)")
    ch.add_argument("--profile", type=Path, default=Path(".rekha/profile.json"), help="default: this folder's")
    ch.add_argument("--apply", action="store_true", help="write it, on a branch")
    ch.add_argument("--words", help="with --apply: the owner's own words for the change, kept as a decision")
    ch.add_argument("--date", type=date.fromisoformat, default=None, help=argparse.SUPPRESS)

    up = sub.add_parser("upgrade", help="bring a repo an older Rekha set up to this one: says what it does first")
    up.add_argument("--profile", type=Path, default=Path(".rekha/profile.json"), help="default: this folder's")
    up.add_argument("--apply", action="store_true", help="write it, on a branch")
    up.add_argument(
        "--keep-edits",
        action="store_true",
        help="files of Rekha's that were changed by hand stay as the team's own, with what is new carried in",
    )
    up.add_argument(
        "--answer",
        action="append",
        default=[],
        metavar="ID=ANSWER",
        help="the owner's answer to a question that is new and has no recommended one",
    )

    ad = sub.add_parser("adopt", help="set up an app that already exists, beside what it has")
    ad.add_argument(
        "step",
        choices=("look", "plan", "write"),
        help="look: the facts its files show, as JSON; plan: what .rekha/setup.json would write; write: write it",
    )
    ad.add_argument("--repo", type=Path, default=Path("."), metavar="PATH", help="the app's folder (default: this one)")

    ids = sub.add_parser("identities", help="write which repository the project lives in, and nothing else")
    ids.add_argument("--profile", type=Path, required=True, help="the profile (.rekha/profile.json)")
    where = ids.add_mutually_exclusive_group(required=True)
    where.add_argument("--repository", help="the project's repository, as <host>/<owner>/<name>")
    where.add_argument("--from-origin", action="store_true", help="take the repository from the origin remote")
    ids.add_argument(
        "--no-github-checks",
        action="store_true",
        help="GitHub's automatic checks (Actions) don't run there: `make merge` runs them here first (R086)",
    )

    hl = sub.add_parser(
        "health",
        help="the read-only readiness score of a repo Rekha didn't set up (a Rekha repo: its own `make health`)",
    )
    hl.add_argument("--repo", type=Path, default=Path("."), help="the repo (default: this folder)")
    hl.add_argument("--json", action="store_true", help="print JSON")
    hl.add_argument(
        "--mine",
        type=Path,
        metavar="FOLDER",
        help="record a Rekha folder as yours, set up by you (typed by the owner at a terminal; an agent is refused)",
    )

    ck = sub.add_parser("check", help="preflight and profile checks")
    checks = ck.add_subparsers(dest="check", metavar="{preflight,profile}", required=True)
    pf = checks.add_parser("preflight", help="init step 1: the folder's state and the tools")
    pf.add_argument("dir", nargs="?", type=Path, default=Path("."), help="the folder (default: this one)")
    pf.add_argument("--json", action="store_true", help="print JSON")
    pf.add_argument("--pack", help="the stack pack (default: the folder's profile's, else django-react)")
    pr = checks.add_parser("profile", help="check a profile against the schema and its rules")
    pr.add_argument("file", type=Path)
    pr.add_argument("--draft", action="store_true", help="a draft: missing answers are fine")
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):  # a terminal that isn't UTF-8 gets `\u203a`, never a traceback
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:  # argparse exits on --version (0) and on usage errors (2)
        return e.code if isinstance(e.code, int) else USAGE
    if args.command is None:
        parser.print_usage(sys.stderr)
        return USAGE
    from rekha.adopt import AdoptError
    from rekha.change import ChangeError
    from rekha.identities import IdentitiesError
    from rekha.interview import InterviewError
    from rekha.joined import JoinError
    from rekha.manifest import ManifestError
    from rekha.pack import PackError
    from rekha.profile import ProfileError
    from rekha.render import OwnedDrift, RenderError
    from rekha.rules import RulesDataError

    try:
        if args.command == "interview":
            return _interview(args)
        if args.command == "render":
            return _render(args)
        if args.command == "change":
            return _change(args)
        if args.command == "upgrade":
            return _upgrade(args)
        if args.command == "identities":
            return _identities(args)
        if args.command == "health":
            return _health(args)
        if args.command == "adopt":
            return _adopt(args)
        return _check(args)
    except UsageError as e:
        print(f"rekha: {e}", file=sys.stderr)
        return USAGE
    except ProfileError as e:
        print("rekha: the profile has problems; nothing was written.", file=sys.stderr)
        print(str(e), file=sys.stderr)
        return PROBLEMS
    except OwnedDrift as e:
        print(f"rekha: {e}", file=sys.stderr)
        return DRIFT
    except (
        AdoptError,
        JoinError,
        ChangeError,
        InterviewError,
        PackError,
        RenderError,
        ManifestError,
        RulesDataError,
        IdentitiesError,
        OSError,
    ) as e:
        print(f"rekha: {e}", file=sys.stderr)  # each says what to do; never a traceback
        return PROBLEMS


def _health(args: argparse.Namespace) -> int:
    """R100: reads the repo and prints its readiness; writes nothing and runs nothing of it. A Rekha folder gets
    which path it takes instead: its own `make health` (exit 2) only when this computer recorded it as the owner's,
    else nothing of it is run (exit 4). `--mine` makes that record, for the owner at a terminal."""
    from rekha import owned
    from rekha.readiness import rekha_setup, score
    from rekha.readiness.files import find_root
    from rekha.readiness.report import as_json, as_text

    if args.mine is not None:
        return _mine(args.mine)
    if not args.repo.is_dir():
        raise UsageError(f"{args.repo} isn't a folder. Fix: give the repo's folder with --repo")
    if setup := rekha_setup(args.repo):
        mine = owned.is_mine(setup.folder)
        message = setup.message(mine)
        if args.json:
            data = {"kind": "rekha-setup", "setup": setup.setup, "mine": mine, "message": message}
            _write(json.dumps(data, indent=2, ensure_ascii=False) + "\n", json_text=True)
        print(f"rekha: {message}", file=sys.stderr)
        return USAGE if mine else NOT_RECORDED
    report = score(find_root(args.repo))
    _write(as_json(report) if args.json else as_text(report), json_text=args.json)
    return OK


def _mine(folder: Path) -> int:
    from rekha import owned
    from rekha.readiness import rekha_setup

    if not folder.is_dir():
        raise UsageError(f"{folder} isn't a folder. Fix: give the repo's folder")
    setup = rekha_setup(folder)
    if setup is None:
        raise UsageError(f"{folder} has no Rekha profile or unfinished interview, so there is nothing to record")
    if why := owned.refusal():
        raise UsageError(f"{why}. Nothing was recorded. Fix: the owner types this command in their own terminal")
    owned.record(setup.folder)
    print(f"Recorded {setup.folder} as yours, set up with Rekha: /rekha:health now runs its own checks.")
    return OK


def _write(text: str, *, json_text: bool) -> None:
    """Standard output, whatever it can hold: JSON goes as ASCII where it isn't UTF-8 (`\\u` escapes stay JSON;
    the backslash replacement main() sets would not, past U+FFFF)."""
    encoding = (getattr(sys.stdout, "encoding", None) or "").lower().replace("-", "").replace("_", "")
    if json_text and encoding != "utf8":
        text = json.dumps(json.loads(text), indent=2, ensure_ascii=True) + "\n"
    sys.stdout.write(text)


def _pack_name(args: argparse.Namespace, draft: dict[str, Any] | None = None) -> str:
    from rekha.interview import DEFAULT_PACK

    return getattr(args, "pack", None) or (draft or {}).get("pack") or DEFAULT_PACK


def _interview(args: argparse.Namespace) -> int:
    from rekha import interview, owned
    from rekha.pack import load_pack
    from rekha.profile import ProfileError, names_taken, read_json_object, validate_profile

    if args.answers is not None or args.out is not None:
        if args.action is not None or args.answers is None or args.out is None:
            raise UsageError("replay takes --answers FILE --out DIR and no action")
        named = read_json_object(args.answers, what="answers file") if args.answers.is_file() else {}
        pack = load_pack(rekha.ROOT, _pack_name(args, named))
        interview.replay(args.answers, args.out, pack, created=args.date)
        print(f"Wrote {args.out / interview.PROFILE}")
        return OK
    if args.action is None:
        raise UsageError(
            "say what to do: rekha interview next|answer|playback|confirm|never, or --answers FILE --out DIR"
        )

    draft_path = interview.DRAFT
    if args.action == "answer":
        value = interview.typed_value(args.qid, args.value)  # JSON, or plain words for open questions
        # The users' names and the module map are checked against the names the stack already uses, now.
        # The draft keeps the stack it was started with, so every later command finds it there.
        stack, checked = getattr(args, "pack", None), args.qid in interview.PACK_CHECKED
        name = _pack_name(args, interview.read_draft(draft_path)) if checked else stack
        pack = load_pack(rekha.ROOT, name) if name else None  # also so that a wrong name isn't kept
        interview.record_answer(draft_path, args.qid, value, source=args.source, pack=pack, stack=stack)
        owned.record(Path.cwd())  # the owner's own interview, begun here (rekha.owned): it refused beside a profile
        print(f"Saved {args.qid} to {draft_path}")
        if args.qid == "B3" and pack is not None:
            for line in interview.how_checked(interview.read_draft(draft_path)["nevers"], pack):
                print(line)
        return OK

    if args.action == "never":
        return _never(args)
    if args.action == "playback" and interview.PROFILE.exists():
        draft = read_json_object(interview.PROFILE, what="profile")  # after confirm: play back what was confirmed
        problems = validate_profile(draft)
        if problems:
            raise ProfileError(problems)
    else:
        if args.action == "next":
            interview.refuse_if_confirmed(interview.PROFILE, "so there is nothing left to ask")
        draft = interview.read_draft(draft_path)
    pack = load_pack(rekha.ROOT, _pack_name(args, draft))
    if args.action == "next":
        shown = interview.question_tool_json(interview.next_questions(draft, pack), interview.proposals(draft))
        if "modules" not in draft:  # the agent proposes the module map: it needs to know what would be refused
            shown["names_taken"] = names_taken(draft, pack)
        print(json.dumps(shown, indent=2, ensure_ascii=False))
    elif args.action == "playback":
        page = interview.playback(draft, pack)
        if getattr(args, "text", False):
            print("\n".join(page["page"]))
        else:
            print(json.dumps(page, indent=2, ensure_ascii=False))
    else:  # confirm
        interview.confirm(draft_path, interview.PROFILE, pack, created=getattr(args, "date", None))
        print(f"Wrote {interview.PROFILE}")
    return OK


def _never(args: argparse.Namespace) -> int:
    from rekha import interview
    from rekha.pack import load_pack
    from rekha.profile import read_json_object

    params = None
    if args.params is not None:
        try:
            params = json.loads(args.params)
        except json.JSONDecodeError:
            raise UsageError(
                f'--params isn\'t JSON: {args.params!r}. Fix: give a JSON object, like \'{{"glob": "docs/x/**"}}\'.'
            ) from None
    pack = None
    if interview.PROFILE.exists():
        pack = load_pack(rekha.ROOT, _pack_name(args, read_json_object(interview.PROFILE, what="profile")))
    never = interview.change_never(
        interview.PROFILE, args.rule, args.capability, params=params, reason=args.reason, pack=pack
    )
    how = "written down only" if never["capability"] == "prose-only" else never["capability"]
    print(f"Saved {never['id']} to {interview.PROFILE}: {never['text']} ({how})")
    print(
        f"A render is needed: run `{interview.RENDER_NEXT}`, then `make verify`. Until then the repo's checks "
        "don't match the profile. Where docs/rules.md exists, the render prints the entry that replaces the old one."
    )
    return OK


def _render(args: argparse.Namespace) -> int:
    from rekha.render import render

    profile: Path = args.profile
    if args.out is not None:
        out = args.out
    elif profile.parent.name == ".rekha":
        out = profile.parent.parent  # the repo the profile belongs to
    else:
        out = Path(".")
    result = render(profile, out, overwrite_owned=args.overwrite_owned, keep_edits=args.keep_edits)
    print(
        f"Rendered {len(result.written)} files into {out} "
        f"(kept {len(result.kept_seeded)} seeded, removed {len(result.removed)})."
    )
    for label, paths in (
        ("Removed (no longer produced)", result.removed),
        ("Replaced (edited since Rekha wrote them)", [d.path for d in result.drift]),
        ("Kept (your own version)", result.kept_edited),
    ):
        if paths:
            print(f"{label}:")
            for path in paths:
                print(f"- {path}")
    for replace, say in (
        (False, "Add these entries to it:"),
        (True, "Replace these entries in it (each shows another check than the profile gives its never):"),
    ):
        notes = [note for note in result.notes if note.replace is replace]
        if notes:
            print(f"docs/rules.md is the team's file, so it was kept as it is. {say}")
            for note in notes:
                print(f"\n{note.entry}")
    return OK


def _change(args: argparse.Namespace) -> int:
    from rekha import change

    if not args.apply:
        print("\n".join(change.page(change.preview(args.profile, args.qid, args.value))))
        print('\nNothing was written. On the owner\'s yes: the same line with --apply --words "<what they said>".')
        return OK
    done = change.apply(args.profile, args.qid, args.value, words=args.words, today=args.date or date.today())
    print("\n".join(change.page(done.change)))
    print("")
    for what, path in (("The decision", done.decision), ("The plan for the work left", done.plan)):
        if path:
            print(f"{what}: {path}")
    print(f"Written. Next: {change.next_steps(done.change)}, then `make verify`: it says what is still missing.")
    return OK


def _upgrade(args: argparse.Namespace) -> int:
    from rekha import upgrade

    answers = dict(given.partition("=")[::2] for given in args.answer)
    if not args.apply:
        found = upgrade.preview(args.profile, keep_edits=args.keep_edits, answers=answers)
        print("\n".join(upgrade.page(found)))
        if not found.same:
            print("\nNothing was written. To write it, on a branch: the same line with --apply.")
        return OK
    done = upgrade.apply(args.profile, keep_edits=args.keep_edits, answers=answers)
    print("\n".join(upgrade.page(done.upgrade)))
    if done.upgrade.same:
        return OK
    print("")
    if done.places:
        print(f"Each place to change by hand, in full: {done.places}")
    if done.plan:
        print(f"The plan for the work left: {done.plan}")
    steps = upgrade.next_steps(done.upgrade, upgrade.LAST)
    print(f"Written. Next: {steps}, then `make verify`: it says what is still missing.")
    return OK


def _adopt(args: argparse.Namespace) -> int:
    from rekha import adopt, found

    root = args.repo.resolve()
    if args.step == "look":
        if (root / ".rekha/profile.json").exists():
            raise adopt.AdoptError("Rekha set this repo up from the start. Fix: /rekha:change changes an answer.")
        _write(found.look(root).as_json() + "\n", json_text=True)
        return OK
    setup = adopt.read_setup(root)
    if args.step == "plan":
        _write(adopt.page(root, setup), json_text=False)
        return OK
    wrote = adopt.write(root, setup)
    print(f"Wrote {len(wrote)} files:" if wrote else "Nothing to write: the setup is as the answers say.")
    for path in wrote:
        print(f"- {path}")
    return OK


def _identities(args: argparse.Namespace) -> int:
    from rekha import identities

    profile: Path = args.profile
    repository = args.repository
    if args.from_origin:
        repository = identities.from_origin(profile.parent.parent if profile.parent.name == ".rekha" else Path("."))
    found = identities.write(profile, repository, github_checks=not args.no_github_checks)
    print(f"Wrote the identities in {profile}: {', '.join(f'{k} {v}' for k, v in found.items())}.")
    print(f"Run rekha render --profile {profile} next.")
    if args.no_github_checks:
        print("After it, `make merge PR=<number>` runs the checks here before it merges.")
    return OK


def _check(args: argparse.Namespace) -> int:
    if args.check == "profile":
        from rekha.profile import format_problem, read_json_object, validate_profile

        problems = validate_profile(read_json_object(args.file, what="profile"), draft=args.draft)
        if problems:
            for p in problems:
                print(format_problem(p), file=sys.stderr)
            return PROBLEMS
        print(f"{args.file}: valid.")
        return OK

    from rekha.pack import load_pack
    from rekha.preflight import describe, preflight

    folder: Path = args.dir
    name = args.pack
    if name is None:
        for candidate in (folder / ".rekha/profile.json", folder / ".rekha/profile.draft.json"):
            try:
                name = json.loads(candidate.read_text(encoding="utf-8")).get("pack")
            except (OSError, ValueError, AttributeError):
                continue
            if name:
                break
    report = preflight(folder, load_pack(rekha.ROOT, name or _pack_name(args)))
    if args.json:
        shown = {
            "state": report.state,
            "ok": report.ok,
            "missing": [{"tool": t, "install": how} for t, how in report.missing],
            "gh_logged_in": report.gh_logged_in,
            "cloud": report.cloud,
            "makes_repos": report.makes_repos,
            "message": describe(report),
        }
        print(json.dumps(shown, indent=2, ensure_ascii=False))
    else:
        print(describe(report))
    return OK if report.ok else PROBLEMS

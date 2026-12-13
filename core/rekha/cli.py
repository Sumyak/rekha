"""The `rekha` command line. Exit codes: 0 ok, 1 problems found, 2 usage, 3 owned-file drift."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

import rekha
from rekha import __version__

OK, PROBLEMS, USAGE, DRIFT = 0, 1, 2, 3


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
    sub = parser.add_subparsers(dest="command", metavar="{interview,render,check}")

    iv = sub.add_parser("interview", help="the interview, as data (reads and writes .rekha/profile.draft.json)")
    iv.add_argument("--answers", type=Path, help="replay an answers file without the question tool")
    iv.add_argument("--out", type=Path, help="with --answers: the folder to write .rekha/profile.json in")
    _shared(iv, suppress=False)
    actions = iv.add_subparsers(dest="action", metavar="{next,answer,playback,confirm}")
    _shared(actions.add_parser("next", help="the next round of questions, as JSON"), suppress=True)
    answer = actions.add_parser("answer", help="save one answer at once")
    answer.add_argument("qid", help="a question id, or `modules`")
    answer.add_argument("value", help="JSON (plain text is taken as a string)")
    answer.add_argument("--source", choices=["owner", "default"], default="owner")
    _shared(answer, suppress=True)
    _shared(actions.add_parser("playback", help="the one-page playback, as JSON"), suppress=True)
    _shared(actions.add_parser("confirm", help="turn the draft into .rekha/profile.json"), suppress=True)

    sub.add_parser("render", help="turn a profile into a repo")
    sub.add_parser("check", help="preflight and profile checks")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as e:  # argparse exits on --version (0) and on usage errors (2)
        return e.code if isinstance(e.code, int) else USAGE
    if args.command is None:
        parser.print_usage(sys.stderr)
        return USAGE
    from rekha.interview import InterviewError
    from rekha.pack import PackError
    from rekha.profile import ProfileError

    try:
        if args.command == "interview":
            return _interview(args)
        print(f"rekha {args.command}: not built yet", file=sys.stderr)
        return USAGE
    except UsageError as e:
        print(f"rekha: {e}", file=sys.stderr)
        return USAGE
    except (InterviewError, PackError, ProfileError, OSError) as e:  # each says what to do; no traceback
        print(f"rekha: {e}", file=sys.stderr)
        return PROBLEMS


def _pack_name(args: argparse.Namespace, draft: dict[str, Any] | None = None) -> str:
    from rekha.interview import DEFAULT_PACK

    return getattr(args, "pack", None) or (draft or {}).get("pack") or DEFAULT_PACK


def _interview(args: argparse.Namespace) -> int:
    from rekha import interview
    from rekha.pack import load_pack

    if args.answers is not None or args.out is not None:
        if args.action is not None or args.answers is None or args.out is None:
            raise UsageError("replay takes --answers FILE --out DIR and no action")
        pack = load_pack(rekha.ROOT, _pack_name(args))
        interview.replay(args.answers, args.out, pack, created=args.date)
        print(f"Wrote {args.out / interview.PROFILE}")
        return OK
    if args.action is None:
        raise UsageError("say what to do: rekha interview next|answer|playback|confirm, or --answers FILE --out DIR")

    draft_path = interview.DRAFT
    if args.action == "answer":
        try:
            value = json.loads(args.value)
        except json.JSONDecodeError:
            value = args.value  # plain words, for open questions
        interview.record_answer(draft_path, args.qid, value, source=args.source)
        print(f"Saved {args.qid} to {draft_path}")
        return OK

    draft = interview.read_draft(draft_path)
    pack = load_pack(rekha.ROOT, _pack_name(args, draft))
    if args.action == "next":
        shown = interview.question_tool_json(interview.next_questions(draft, pack))
        print(json.dumps(shown, indent=2, ensure_ascii=False))
    elif args.action == "playback":
        print(json.dumps(interview.playback(draft, pack), indent=2, ensure_ascii=False))
    else:  # confirm
        interview.confirm(draft_path, interview.PROFILE, pack, created=getattr(args, "date", None))
        print(f"Wrote {interview.PROFILE}")
    return OK

"""The `rekha` command line. Exit codes: 0 ok, 1 problems found, 2 usage, 3 owned-file drift."""

from __future__ import annotations

import argparse
import sys

from rekha import __version__

OK, PROBLEMS, USAGE, DRIFT = 0, 1, 2, 3


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="rekha", description="Rekha: set up an agent-native repo.")
    parser.add_argument("--version", action="version", version=f"rekha {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="{interview,render,check}")
    sub.add_parser("interview", help="the interview, as data")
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
    print(f"rekha {args.command}: not built yet", file=sys.stderr)
    return USAGE

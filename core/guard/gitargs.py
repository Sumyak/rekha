"""git's own arguments: the global options before the subcommand (section 05: the git guard "parses
only the git command's own arguments; works in worktrees and with `git -C`")."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from guard.shell import Unparseable, program

# Global options that take a value (as the next word, or after `=` for the long ones).
_WITH_VALUE = {
    "-C",
    "-c",
    "--git-dir",
    "--work-tree",
    "--namespace",
    "--super-prefix",
    "--config-env",
    "--attr-source",
    "--list-cmds",
}
_FLAGS = {
    "-p", "--paginate", "-P", "--no-pager", "--bare", "--no-replace-objects", "--literal-pathspecs",
    "--glob-pathspecs", "--noglob-pathspecs", "--icase-pathspecs", "--no-optional-locks", "--no-advice",
    "--no-lazy-fetch", "--exec-path", "--html-path", "--man-path", "--info-path", "-v", "--version",
    "-h", "--help",
}  # fmt: skip


@dataclass(frozen=True)
class GitCall:
    """A git command: its subcommand ("" when none), the subcommand's arguments, the folder it runs
    in (after every `-C`), the `-c` settings it passes, and `--git-dir` / `--work-tree` if given."""

    subcommand: str
    args: list[str]
    cwd: Path
    config: dict[str, str] = field(default_factory=dict)
    git_dir: Path | None = None
    work_tree: Path | None = None


def parse_git(argv: list[str], cwd: Path) -> GitCall | None:
    """The git call in `argv`, or None when argv doesn't run git. Raises Unparseable for a global
    option the guard doesn't know."""
    if not argv or program(argv[0]) != "git":
        return None
    config: dict[str, str] = {}
    git_dir: Path | None = None
    work_tree: Path | None = None
    i = 1
    while i < len(argv):
        arg = argv[i]
        if not arg.startswith("-"):
            return GitCall(arg, argv[i + 1 :], cwd, config, git_dir, work_tree)
        key, eq, attached = arg.partition("=")
        if key in _WITH_VALUE and key.startswith("--") and eq:
            value = attached
            i += 1
        elif arg in _WITH_VALUE:
            if i + 1 >= len(argv):
                raise Unparseable(f"git {arg} with no value")
            value = argv[i + 1]
            i += 2
        elif key in _FLAGS:
            i += 1
            continue
        else:
            raise Unparseable(f"git's option {key} isn't one the guard knows")
        if key == "-C":
            cwd = cwd / Path(value).expanduser() if value else cwd
        elif key == "-c":
            name, has_value, setting = value.partition("=")
            config[name] = setting if has_value else "true"
        elif key == "--config-env":
            name, _, env_name = value.partition("=")
            config[name] = f"${env_name}"
        elif key == "--git-dir":
            git_dir = cwd / Path(value).expanduser()
        elif key == "--work-tree":
            work_tree = cwd / Path(value).expanduser()
    return GitCall("", [], cwd, config, git_dir, work_tree)

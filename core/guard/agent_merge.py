"""What an agent's `make merge` may merge without the owner, and what the owner reads when it may not (R086).

The owner chose that agents merge (C2, config.toml `[merge] agents`), and GitHub's checks don't run. owner_merge.py
has main's guard read the pull request, sorts what it changes and runs every check, for an agent as for the owner.
There is nobody to type yes, so this stands in the question's place:

- the product's own code, tests and docs, a new module's registration and the lockfiles need nobody: the same checks
  judge them as on GitHub, where they merge by themselves too. What agents follow as instructions (an AGENTS.md in any
  folder) and the wording of docs/rules.md are never among them;
- a decision the pull request adds, and a file that decision names, need the owner's plain yes in chat (`agent`, not
  `agent-low-risk`). The hook reads it in the session's transcript (rules/ask_gate.py merge_unsaid) before the command
  runs, for the decisions and the commit the command names; here both must be exactly what this pull request holds;
- the guard's own files are the owner's, as CODEOWNERS says on GitHub (R056): no chat yes covers them;
- any other file no decision names is the owner's too.

Standard library only."""

from __future__ import annotations

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from guard import paths
from guard.config import Config
from guard.decisions import DECISIONS, names

SMALL = "agent-low-risk"  # C2: agents merge what needs nobody, and nothing else
LOCKED = ("python", "node")  # the grants whose lockfiles the checks judge (R-LOCK, R-COOLDOWN, R-CVE)
RECORD = ".rekha/manifest.json"  # it changes with every file Rekha keeps, so it tells the owner nothing beside one
NAMED = 3  # files the owner is shown by name
# Kinds of file a tool runs, or reads its settings from, and a name with no kind (Makefile). Beside these, a file the
# lists don't have is only unknown: it can't change a check, so the owner isn't told that it may.
TELLS_A_TOOL = re.compile(
    r"py|py[icdx]|pth|so|dylib|[cm]?js|jsx|[cm]?ts|tsx|sh|bash|zsh|fish|toml|cfg|ini|conf|json|json5|jsonc|ya?ml|xml|"
    r"plist|lock|env|mk|rules|example|template"
)


@dataclass(frozen=True)
class Added:
    """A decision the pull request adds: its id, its `- What changed:` and the owner's words it quotes."""

    id: str
    changed: str
    words: str | None


@dataclass(frozen=True)
class Waits:
    """What an agent can't merge by itself."""

    guard: tuple[str, ...]  # the guard's own files
    others: tuple[str, ...]  # files no decision with the owner's words names
    decisions: tuple[Added, ...]  # each needs the owner's yes
    chat: bool  # whether a yes in chat is enough for all of it
    unknown: bool = False  # `others` are all files of a kind Rekha doesn't know, and can't change a check

    @property
    def nothing(self) -> bool:
        return not (self.guard or self.others or self.decisions)


def can_tell_a_tool(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1].casefold()
    _, dot, kind = name.rpartition(".")
    return not dot or TELLS_A_TOOL.fullmatch(kind) is not None or name.startswith(("dockerfile.", "makefile."))


def waits(
    cfg: Config, decisions: Sequence[Added], files: Sequence[str], unknown: Collection[str] = frozenset()
) -> Waits:
    """Sorted by main's settings. `files`: what owner_merge.asks() names, so nothing ordinary is among them;
    `unknown`: those of them that can't change a check."""
    locks = {rel for grant in cfg.standing if grant.kind in LOCKED for rel in grant.lockfiles}
    guard = tuple(
        rel
        for rel in files
        if not rel.startswith(f"{DECISIONS}/") and paths.matching_rel(rel, cfg.guard_files, ignore_case=True)
    )
    said = [  # a standing grant for a bot is never the yes for anything else (R052)
        d.changed for d in decisions if d.words and not any(names(d.changed, g.grant) for g in cfg.standing)
    ]
    rest = [rel for rel in files if rel not in guard and rel not in locks]
    small = cfg.merge.agents == SMALL
    writes = dict(cfg.merge.written_by)

    def agreed(rel: str) -> bool:
        return any(names(changed, what) for changed in said for what in (rel, writes.get(rel, "")))

    others = tuple(rel for rel in rest if small or not agreed(rel))
    chat = not small and not guard and not others and bool(decisions) and all(d.words for d in decisions)
    return Waits(guard, others, tuple(decisions), chat, unknown=bool(others) and set(others) <= set(unknown))


def _list(files: Sequence[str]) -> str:
    files = [rel for rel in files if rel != RECORD] or files
    more = len(files) - NAMED
    return ", ".join(files[:NAMED]) + (f" and {more} more" if more > 0 else "")


def for_the_owner(number: str, title: str, waiting: Waits) -> str:
    """What the owner reads: what it changes, and the risk. The title and the decisions' words are the pull request's
    own, so the caller shows all of it as a quote, and the command apart from it."""
    what: list[str] = [" ".join(d.changed.split()).rstrip(".") for d in waiting.decisions]
    risk = "what you agree to here holds from now on"
    if waiting.unknown:
        what.append(f"other files ({_list(waiting.others)})")
        risk = "Rekha doesn't know this kind of file, so nothing here says what it is for"
    elif waiting.others:
        what.append(f"files outside the product's own code ({_list(waiting.others)})")
        risk = "a wrong setting there can hide a mistake in the product"
    if waiting.guard:
        what.append(f"the files that check this project's work ({_list(waiting.guard)})")
        risk = "a mistake there can let later mistakes go in unnoticed"
    said = f"Pull request {number} needs you: {title}", f"It changes: {'; '.join(what)}.", f"The risk: {risk}."
    return "\n".join(said)

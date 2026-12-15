"""The guard's settings: tools/guard/config.toml (from the profile's rules, written by Rekha's core)
merged with tools/guard/stack.toml (the stack's paths and commands, written by the pack).

Any missing file, bad TOML or wrong value raises ConfigError; the PreToolUse hook then blocks every
call until it's fixed, because a guard with no settings would let everything through."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CONFIG = "tools/guard/config.toml"
STACK = "tools/guard/stack.toml"
LEVELS = ("low", "medium", "high")
GATES = ("warn", "block", "ask")
RESTORE = "Fix: restore it from git (git checkout -- {path}) or re-render the repo, then run make health"
# R054: `<host>/<owner>/<name>`, as the profile's identities.repository holds it (no scheme, no `.git` needed).
REPOSITORY = re.compile(
    r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,252})(?::[0-9]{1,5})?/[A-Za-z0-9._-]{1,100}/[A-Za-z0-9._-]{1,100}"
)


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class PathRule:
    """Files a rule protects. `committed_only`: only files already on origin/main (R-MIGR).
    `sources`: for generated files, what they are made from; CI (ci.py) wants one of these changed in
    the same PR. Empty means unknown, and then the PR needs a decision."""

    rule: str
    globs: tuple[str, ...]
    fix: str
    committed_only: bool = False
    sources: tuple[str, ...] = ()


@dataclass(frozen=True)
class AskItem:
    """Something that waits for the owner's yes: edits to `paths`, new files at `new_paths`, and
    commands starting with one of `commands`.

    The yes is spoken (R034): a decision on this branch that quotes the owner's words and names the
    file or command lets the call through, and without one the hook blocks with the fix. `click` items
    (the guard's own files and the agent's permission settings) wait for the owner's click in Claude
    Code instead, whatever a decision says."""

    rule: str
    paths: tuple[str, ...] = ()
    new_paths: tuple[str, ...] = ()
    commands: tuple[str, ...] = ()
    click: bool = False


@dataclass(frozen=True)
class TestsConfig:
    __test__ = False  # not a pytest class

    enabled: bool
    globs: tuple[str, ...]
    # What decides which tests run (CI wants an edit named in the PR's Tests section): whole files, and
    # dotted keys inside files shared with other settings, by glob ({"**/pyproject.toml": ("tool.pytest",)}).
    config: tuple[str, ...] = ()
    config_keys: dict[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class DepConfig:
    enabled: bool
    gate: str  # warn | block | ask: what make add-dep does with a doubtful package
    files: tuple[str, ...]  # dependency files nobody edits by hand
    hosts: tuple[str, ...]  # the only hosts make add-dep may contact
    min_age_days: int
    min_downloads: int
    # The stack's locked add per registry (stack.toml [dep.add]), with {name} and {version}.
    add: dict[str, tuple[str, ...]] = field(default_factory=dict)
    cooldown_days: int = 0  # R-COOLDOWN: make add-dep adds the newest release at least this old


@dataclass(frozen=True)
class StopConfig:
    enabled: bool
    command: tuple[str, ...]  # what the Stop hook runs (the stack's verify-fast)
    cap_s: int
    max_blocks: int


@dataclass(frozen=True)
class MergeConfig:
    enabled: bool  # R-MERGE: agents never merge
    required_checks: tuple[str, ...]  # every one must pass before merge.py merges (spec 05 moment 6)


@dataclass(frozen=True)
class ActionPins:
    """R052: the owner's standing decision for a bot's moves of pinned GitHub Actions (stack.toml
    [action_pins]): in `files`, a pull request by `author` from a branch starting `branch_prefix` that only
    moves pins (guard/pins.py) passes R-GUARDS once accept_edit.py records it under a decision whose
    `- What changed:` names `grant`. Such a decision is never a yes for anything else."""

    files: tuple[str, ...]
    grant: str
    author: str
    branch_prefix: str


@dataclass(frozen=True)
class Config:
    root: Path
    level: str
    rules: frozenset[str]
    protected_branches: tuple[str, ...]
    deny_read: tuple[str, ...]
    generated: tuple[PathRule, ...]
    immutable: tuple[PathRule, ...]
    tests: TestsConfig
    ask: tuple[AskItem, ...]
    dep: DepConfig
    stop: StopConfig
    merge: MergeConfig
    format: dict[str, tuple[str, ...]] = field(default_factory=dict)
    # R-GUARDS' files for CI (ci.py), from the stack (stack.toml [guard] files): the one list the stack's
    # CODEOWNERS takes too. Wider than the hook's click list ([ask] paths).
    guard_files: tuple[str, ...] = ()
    action_pins: ActionPins | None = None  # R052: the stack's standing grant for a bot's pin moves
    # R054: the project's repository, `<host>/<owner>/<name>` (the profile's identities.repository); push.py
    # pushes only where every push URL of origin is this one. "" until `rekha identities` records it.
    repository: str = ""

    def on(self, rule_id: str) -> bool:
        return rule_id in self.rules


# --- reading -------------------------------------------------------------------------------------


def _read(root: Path, rel: str) -> dict[str, Any]:
    path = root / rel
    fix = RESTORE.format(path=rel)
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(f"{rel} is missing, so the guard can't tell what to check. {fix}.") from None
    except (OSError, UnicodeDecodeError) as e:
        raise ConfigError(f"{rel} can't be read ({type(e).__name__}). {fix}.") from None
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"{rel} isn't valid TOML ({e}). {fix}.") from None
    if data.get("schema_version") != 1:
        raise ConfigError(
            f"{rel} has schema_version {data.get('schema_version')!r}; this guard reads 1. "
            "Fix: re-render the repo with the Rekha version that wrote it, then run make health."
        )
    return data


class _Reader:
    """Typed access to one file's tables, with errors that name the key and say the fix."""

    def __init__(self, rel: str, data: dict[str, Any]):
        self.rel = rel
        self.data = data

    def _bad(self, key: str, want: str) -> ConfigError:
        return ConfigError(f"{self.rel}: `{key}` must be {want}. {RESTORE.format(path=self.rel)}.")

    def table(self, key: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
        value = (self.data if data is None else data).get(key, {})
        if not isinstance(value, dict):
            raise self._bad(key, "a table")
        return value

    def strs(self, key: str, data: dict[str, Any] | None = None, *, name: str | None = None) -> tuple[str, ...]:
        value = (self.data if data is None else data).get(key, [])
        if not isinstance(value, list) or not all(isinstance(v, str) and v for v in value):
            raise self._bad(name or key, "a list of text")
        return tuple(value)

    def text(self, key: str, data: dict[str, Any] | None = None, *, default: str = "", name: str | None = None) -> str:
        value = (self.data if data is None else data).get(key, default)
        if not isinstance(value, str):
            raise self._bad(name or key, "text")
        return value

    def int_(self, key: str, data: dict[str, Any], default: int, *, name: str) -> int:
        value = data.get(key, default)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise self._bad(name, "a whole number, 0 or more")
        return value

    def bool_(self, key: str, data: dict[str, Any], *, name: str) -> bool:
        value = data.get(key, False)
        if not isinstance(value, bool):
            raise self._bad(name, "true or false")
        return value

    def items(self, key: str, data: dict[str, Any], *, name: str) -> list[dict[str, Any]]:
        value = data.get(key, [])
        if not isinstance(value, list) or not all(isinstance(v, dict) for v in value):
            raise self._bad(name, "a list of tables")
        return value


def _by_source(
    r: _Reader, rule: str, globs: tuple[str, ...], fix: str, table: dict[str, Any], fixes: dict[str, Any]
) -> list[PathRule]:
    """One PathRule per generated glob that lists its sources ([generated.sources], keyed by the glob)
    or its own fix ([generated.fixes]), then one for the rest. A key that isn't one of the globs is an
    error, so a typo can't hide one."""
    for name, keyed in (("sources", table), ("fixes", fixes)):
        stray = [key for key in keyed if key not in globs]
        if stray:
            raise r._bad(f"generated.{name}.{stray[0]}", "keyed by one of generated.globs")

    def own_fix(glob: str) -> str:
        return r.text(glob, fixes, default=fix, name=f"generated.fixes.{glob}") or fix

    out = [
        PathRule(rule, (glob,), own_fix(glob), sources=r.strs(glob, table, name=f"generated.sources.{glob}"))
        for glob in globs
        if glob in table
    ]
    out += [PathRule(rule, (glob,), own_fix(glob)) for glob in globs if glob in fixes and glob not in table]
    rest = tuple(glob for glob in globs if glob not in table and glob not in fixes)
    return [*out, PathRule(rule, rest, fix)] if rest else out


def load_config(root: Path) -> Config:
    root = Path(root)
    c = _Reader(CONFIG, _read(root, CONFIG))
    s = _Reader(STACK, _read(root, STACK))

    level = c.text("level")
    if level not in LEVELS:
        raise c._bad("level", f"one of {', '.join(LEVELS)}")
    rules = frozenset(c.strs("rules"))
    protected = c.strs("protected_branches")
    if not protected:
        raise c._bad("protected_branches", "a list naming at least one branch")
    repository = c.text("repository")
    if repository and not REPOSITORY.fullmatch(repository):
        raise c._bad("repository", "the project's repository as <host>/<owner>/<name>, like github.com/example/shop")

    deny_read = c.strs("globs", c.table("deny_read"), name="deny_read.globs") if "R-SECRETS" in rules else ()

    gen_stack = s.table("generated")
    generated: list[PathRule] = []
    if "R-GEN" in rules:
        globs = s.strs("globs", gen_stack, name="generated.globs")
        if globs:
            fix = s.text("fix", gen_stack, default="change the source the file is generated from, then regenerate it")
            generated += _by_source(s, "R-GEN", globs, fix, s.table("sources", gen_stack), s.table("fixes", gen_stack))
    for item in c.items("never", c.table("generated"), name="generated.never"):
        rule = c.text("rule", item, name="generated.never.rule")
        globs = c.strs("globs", item, name="generated.never.globs")
        fix = c.text("fix", item, default="change the source the file is generated from", name="generated.never.fix")
        sources = c.strs("sources", item, name="generated.never.sources")
        generated.append(PathRule(rule, globs, fix, sources=sources))

    migrations = s.table("migrations")
    migration_globs = s.strs("globs", migrations, name="migrations.globs")
    immutable: list[PathRule] = []
    if "R-MIGR" in rules and migration_globs:
        fix = s.text("fix", migrations, default="add a new migration instead", name="migrations.fix")
        immutable.append(PathRule("R-MIGR", migration_globs, fix, committed_only=True))
    for item in c.items("never", c.table("immutable"), name="immutable.never"):
        rule = c.text("rule", item, name="immutable.never.rule")
        globs = c.strs("globs", item, name="immutable.never.globs")
        fix = c.text(
            "fix", item, default="leave the file as it is; add a new one if needed", name="immutable.never.fix"
        )
        immutable.append(PathRule(rule, globs, fix, committed_only=True))

    tests_stack = s.table("tests")
    keys_table = s.table("config_keys", tests_stack)
    tests = TestsConfig(
        "R-TESTS" in rules,
        s.strs("globs", tests_stack, name="tests.globs"),
        config=s.strs("config", tests_stack, name="tests.config"),
        config_keys={f: s.strs(f, keys_table, name=f"tests.config_keys.{f}") for f in keys_table},
    )

    ask_table = c.table("ask")
    ask: list[AskItem] = []
    if "R-ASK" in rules:
        production = s.strs("paths", s.table("production"), name="production.paths")
        item = AskItem(
            "R-ASK",
            paths=production if c.bool_("production_settings", ask_table, name="ask.production_settings") else (),
            new_paths=migration_globs if c.bool_("new_migrations", ask_table, name="ask.new_migrations") else (),
            commands=c.strs("commands", ask_table, name="ask.commands"),
        )
        if item.paths or item.new_paths or item.commands:
            ask.append(item)
    # The guard's own files and the agent's permission settings: a click at every level (R034). Listed
    # paths ask whatever `rules` says: taking R-GUARDS out of the list must not be the way to lift them.
    guard_files = c.strs("paths", ask_table, name="ask.paths")
    if guard_files:
        ask.append(AskItem("R-GUARDS", paths=guard_files, click=True))
    for item in c.items("never", ask_table, name="ask.never"):
        ask.append(
            AskItem(
                c.text("rule", item, name="ask.never.rule"),
                paths=c.strs("paths", item, name="ask.never.paths"),
                commands=c.strs("commands", item, name="ask.never.commands"),
            )
        )

    dep = c.table("dep")
    gate = c.text("gate", dep, default="block", name="dep.gate")
    if gate not in GATES:
        raise c._bad("dep.gate", f"one of {', '.join(GATES)}")
    dep_stack = s.table("dep")
    add_table = s.table("add", dep_stack)
    dep_config = DepConfig(
        enabled="R-DEPS" in rules,
        gate=gate,
        files=s.strs("files", dep_stack, name="dep.files"),
        hosts=c.strs("hosts", dep, name="dep.hosts"),
        min_age_days=c.int_("min_age_days", dep, 90, name="dep.min_age_days"),
        min_downloads=c.int_("min_downloads", dep, 1000, name="dep.min_downloads"),
        add={eco: s.strs(eco, add_table, name=f"dep.add.{eco}") for eco in add_table},
        cooldown_days=c.int_("cooldown_days", dep, 0, name="dep.cooldown_days"),
    )

    stop = c.table("stop")
    stop_config = StopConfig(
        enabled="R-DONE" in rules,
        command=s.strs("command", s.table("stop"), name="stop.command"),
        cap_s=c.int_("cap_s", stop, 60, name="stop.cap_s"),
        max_blocks=c.int_("max_blocks", stop, 3, name="stop.max_blocks"),
    )

    merge = c.table("merge")
    if "required_checks" in merge:
        required = c.strs("required_checks", merge, name="merge.required_checks")
        if not required:
            raise c._bad("merge.required_checks", "a list naming at least one check")
    else:  # an older config.toml: one check
        required = (c.text("required_check", merge, default="verify", name="merge.required_check"),)
    merge_config = MergeConfig("R-MERGE" in rules, required)

    fmt_table = s.table("format")
    fmt = {ext: s.strs(ext, fmt_table, name=f"format.{ext}") for ext in fmt_table}
    guard_files = s.strs("files", s.table("guard"), name="guard.files")
    pins_table = s.table("action_pins")
    action_pins = None
    if s.strs("files", pins_table, name="action_pins.files"):
        fields = {
            key: s.text(key, pins_table, name=f"action_pins.{key}") for key in ("grant", "author", "branch_prefix")
        }
        for key, value in fields.items():
            if not value.strip() or any(c.isspace() for c in value):
                raise s._bad(f"action_pins.{key}", "text with no spaces")
        action_pins = ActionPins(s.strs("files", pins_table, name="action_pins.files"), **fields)

    return Config(
        root=root,
        level=level,
        rules=rules,
        protected_branches=protected,
        deny_read=deny_read,
        generated=tuple(generated),
        immutable=tuple(immutable),
        tests=tests,
        ask=tuple(ask),
        dep=dep_config,
        stop=stop_config,
        merge=merge_config,
        format=fmt,
        guard_files=guard_files,
        action_pins=action_pins,
        repository=repository,
    )

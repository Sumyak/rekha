"""The guard's settings: tools/guard/config.toml (from the profile's rules, written by Rekha's core)
merged with tools/guard/stack.toml (the stack's paths and commands, written by the pack).

Any missing file, bad TOML or wrong value raises ConfigError; the PreToolUse hook then blocks every
call until it's fixed, because a guard with no settings would let everything through."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

CONFIG = "tools/guard/config.toml"
STACK = "tools/guard/stack.toml"
LEVELS = ("low", "medium", "high")
GATES = ("warn", "block", "ask")
RESTORE = "Fix: restore it from git (git checkout -- {path}) or re-render the repo, then run make verify"
# R054: `<host>/<owner>/<name>`, as the profile's identities.repository holds it (no scheme, no `.git` needed).
REPOSITORY = re.compile(
    r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,252})(?::[0-9]{1,5})?/[A-Za-z0-9._-]{1,100}/[A-Za-z0-9._-]{1,100}"
)


FIX_DECISION = "restore it (`git checkout origin/main -- <path>`) and write a new decision with `SUPERSEDES=<id>`"


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class PathRule:
    """Files a rule protects. `committed_only`: only files already on origin/main (R-MIGR, R-MAP's decisions).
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
    Code instead, whatever a decision says.

    `add_only`: the stack's kind of migration (stack.toml `[migrations] add_only`). A new file at `new_paths`
    that guard/migrations.py reads as only adding tables or columns needs no yes (R071.2); "" when the stack
    names none, and then every new one waits. `new_table_defaults`: the stack's own callables it may name as a
    new table's defaults."""

    rule: str
    paths: tuple[str, ...] = ()
    new_paths: tuple[str, ...] = ()
    commands: tuple[str, ...] = ()
    click: bool = False
    add_only: str = ""
    new_table_defaults: tuple[str, ...] = ()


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
class StopService:
    """A service the check needs (stack.toml [stop.service]), so that "it is down" isn't read as a failing
    test. Both must hold: the step that stopped the run never started and said `says`, and `probe` fails."""

    name: str
    probe: tuple[str, ...]
    says: str
    fix: str  # what the owner does about it


@dataclass(frozen=True)
class StopConfig:
    enabled: bool
    command: tuple[str, ...]  # what the Stop hook runs (the stack's verify-fast)
    cap_s: int
    max_blocks: int
    noise: tuple[str, ...] = ()  # texts whose lines the Stop hook leaves out of the output it shows
    service: StopService | None = None


@dataclass(frozen=True)
class MergeStep:
    """One thing `make merge` runs on the pull request's commit (stack.toml [[merge.step]], R086)."""

    says: str  # what the owner reads while it runs
    run: tuple[str, ...]
    takes: str = ""  # how long a laptop needs, in words ("10 to 20 minutes")
    skips: str = ""  # for a lighter step: what it leaves out and why, in the owner's words
    only: tuple[str, ...] = ()  # for a lighter step: it stands in only when every changed path is one of these
    light: MergeStep | None = None  # what runs in its place then
    # For a step that runs a list of checks: its last line, without the time it took, and the file with that list.
    # Exit code 0 without that line, or without a line for each check main's list has, isn't a pass.
    ends: str = ""
    ladder: str = ""


@dataclass(frozen=True)
class Register:
    """A file where something new is listed (stack.toml [[merge.registers]], R086): guard/registers.py tells a new
    name there from any other change. One of `line`, `layers` and `value`."""

    path: str
    line: str = ""  # the whole of such a line, as a regular expression
    layers: str = ""  # the key of a TOML list of lists of names
    value: str = ""  # how a line starts whose value alone may change
    but: str = ""  # with `value` (the key is `except`): how the new value may not start


@dataclass(frozen=True)
class Shape:
    """A file the scaffold writes from a shape (stack.toml [[merge.shapes]], R086): `@NAME@` in both is its name."""

    path: str
    shape: str


AGENTS_MERGE = ("agent", "agent-low-risk")  # C2's answers that let agents merge


@dataclass(frozen=True)
class MergeConfig:
    enabled: bool  # the raw ways to merge are refused: R-MERGE, or where GitHub's checks don't run (R086)
    required_checks: tuple[str, ...]  # every one must pass before merge.py merges (spec 05 moment 6)
    github_checks: bool = True  # whether GitHub's automatic checks run there (R086)
    steps: tuple[MergeStep, ...] = ()  # what `make merge` runs where they don't
    ordinary: tuple[str, ...] = ()  # the product's own code, tests and docs: `make merge` names any other file
    instructions: tuple[str, ...] = ()  # names of files agents follow: always named, but as the scaffold writes them
    shapes: tuple[Shape, ...] = ()
    registers: tuple[Register, ...] = ()  # files where a new name alone needn't be named either
    written_by: tuple[tuple[str, str], ...] = ()  # (file, the wrapper that writes it): a yes for that covers it
    agents: str = ""  # C2 where an agent may run `make merge` too: "agent" or "agent-low-risk"; "" = only the owner


# The kinds of standing grant a stack may give a bot (R052, R058): one table each in stack.toml.
GRANT_KINDS = ("action_pins", "python", "node", "image_digest")


@dataclass(frozen=True)
class StandingGrant:
    """A standing decision for one kind of a bot's change to owned files (stack.toml): in `files`, a pull
    request by `author` from a branch starting `branch_prefix` that changes nothing but that kind (guard/pins.py)
    passes R-GUARDS once accept_edit.py records it under a decision whose `- What changed:` names `grant`. Such a
    decision is never a yes for anything else, nor for another kind.

    `kind`: `action_pins` (R052, [action_pins]: the commits the GitHub Actions are pinned to), `python` and
    `node` (R058's follow-ups, [dependency_pins.python] and [dependency_pins.node]: versions of packages already
    listed), `image_digest` (R058, [image_digest]: the digest of `image`, its name and tag unchanged).
    `lockfiles`: what else such a pull request may change (the kind's lockfile, which Rekha doesn't own). For the
    dependency and image kinds nothing else may change at all; the action pins keep R052's rules."""

    files: tuple[str, ...]
    grant: str
    author: str
    branch_prefix: str
    kind: str = "action_pins"
    lockfiles: tuple[str, ...] = ()
    image: str = ""


ActionPins = StandingGrant  # R052's name for the first kind


@dataclass(frozen=True)
class PlantedNever:
    """The planted test the stack writes for an owner's never (stack.toml [planted_never]): its path and its
    whole text, with {slug}, {rule}, {capability} and {function} (the kind of check as a Python name) to fill
    in. CI takes no other file for one an activation adds (ci.py, R071.1)."""

    path: str
    text: str

    def file(self, rule: str, capability: str) -> tuple[str, str]:
        given = {
            "{slug}": rule.lower().replace("-", "_"),
            "{rule}": rule,
            "{capability}": capability,
            "{function}": capability.replace("-", "_"),
        }
        path, text = self.path, self.text
        for name, value in given.items():
            path, text = path.replace(name, value), text.replace(name, value)
        return path, text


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
    action_pins: StandingGrant | None = None  # R052: the stack's standing grant for a bot's pin moves
    # Every standing grant the stack gives a bot (R052, R058), the action pins first: one per kind.
    standing: tuple[StandingGrant, ...] = ()
    # R054: the project's repository, `<host>/<owner>/<name>` (the profile's identities.repository); push.py
    # pushes only where every push URL of origin is this one. "" until `rekha identities` records it.
    repository: str = ""
    planted_never: PlantedNever | None = None  # R071.1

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
            "Fix: re-render the repo with the Rekha version that wrote it, then run make verify."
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


def _merge_step(s: _Reader, item: dict[str, Any], name: str) -> MergeStep:
    def text(key: str) -> str:
        return s.text(key, item, name=f"{name}.{key}")

    argv = s.strs("run", item, name=f"{name}.run")
    if not argv:
        raise s._bad(f"{name}.run", "a command, as a list of words")
    if bool(text("ends")) != bool(text("ladder")):
        raise s._bad(f"{name}.ends", "given together with `ladder`")
    only = s.strs("only", item, name=f"{name}.only")
    return MergeStep(text("says"), argv, text("takes"), text("skips"), only, ends=text("ends"), ladder=text("ladder"))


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


def _grant(s: _Reader, table: dict[str, Any], name: str, kind: str) -> StandingGrant | None:
    """One standing grant from its stack.toml table; None when it lists no files."""
    files = s.strs("files", table, name=f"{name}.files")
    if not files:
        return None
    keys = {"files", "grant", "author", "branch_prefix"} | {"python": {"lockfiles"}, "node": {"lockfiles"}}.get(
        kind, set()
    )
    if kind == "image_digest":
        keys.add("image")
    stray = sorted(set(table) - keys)
    if stray:
        raise s._bad(f"{name}.{stray[0]}", f"left out: [{name}] takes only {', '.join(sorted(keys))}")
    fields = {key: s.text(key, table, name=f"{name}.{key}") for key in ("grant", "author", "branch_prefix")}
    if kind == "image_digest":
        fields["image"] = s.text("image", table, name=f"{name}.image")
    for key, value in fields.items():
        if not value.strip() or any(c.isspace() for c in value):
            raise s._bad(f"{name}.{key}", "text with no spaces")
    lockfiles = s.strs("lockfiles", table, name=f"{name}.lockfiles") if "lockfiles" in keys else ()
    return StandingGrant(files, kind=kind, lockfiles=lockfiles, **fields)


def _standing(s: _Reader) -> tuple[StandingGrant, ...]:
    """The stack's standing grants: [action_pins], [dependency_pins.python], [dependency_pins.node] and
    [image_digest], each optional. A grant name used twice, or a dependency kind the guard doesn't know, is
    an error, so no grant can answer for another."""
    found = [_grant(s, s.table("action_pins"), "action_pins", "action_pins")]
    deps = s.table("dependency_pins")
    for eco in deps:
        if eco not in ("python", "node"):
            raise s._bad(f"dependency_pins.{eco}", "left out: the kinds are python and node")
        found.append(_grant(s, s.table(eco, deps), f"dependency_pins.{eco}", eco))
    found.append(_grant(s, s.table("image_digest"), "image_digest", "image_digest"))
    grants = tuple(g for g in found if g is not None)
    seen: set[str] = set()
    for g in grants:
        if g.grant.casefold() in seen:
            raise s._bad(f"{g.kind}.grant", "a name no other standing grant uses")
        seen.add(g.grant.casefold())
    return grants


def _service(s: _Reader, table: dict[str, Any]) -> StopService | None:
    if not table:
        return None
    name, says, fix = (s.text(key, table, name=f"stop.service.{key}") for key in ("name", "says", "fix"))
    return StopService(name, s.strs("probe", table, name="stop.service.probe"), says, fix)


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
    immutable_table = c.table("immutable")
    decision_globs = c.strs("decisions", immutable_table, name="immutable.decisions")
    if "R-MAP" in rules and decision_globs:  # R041: a merged decision never changes; a newer one supersedes it
        immutable.append(PathRule("R-MAP", decision_globs, FIX_DECISION, committed_only=True))
    for item in c.items("never", immutable_table, name="immutable.never"):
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
            add_only=s.text("add_only", migrations, name="migrations.add_only"),
            new_table_defaults=s.strs("new_table_defaults", migrations, name="migrations.new_table_defaults"),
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
    stop_stack = s.table("stop")
    stop_config = StopConfig(
        enabled="R-DONE" in rules,
        command=s.strs("command", stop_stack, name="stop.command"),
        cap_s=c.int_("cap_s", stop, 60, name="stop.cap_s"),
        max_blocks=c.int_("max_blocks", stop, 3, name="stop.max_blocks"),
        noise=s.strs("noise", stop_stack, name="stop.noise"),
        service=_service(s, s.table("service", stop_stack)),
    )

    planted = s.table("planted_never")
    planted_path = s.text("path", planted, name="planted_never.path")
    planted_text = s.text("text", planted, name="planted_never.text")
    planted_never = PlantedNever(planted_path, planted_text) if planted_path and planted_text else None

    merge = c.table("merge")
    if "required_checks" in merge:
        required = c.strs("required_checks", merge, name="merge.required_checks")
        if not required:
            raise c._bad("merge.required_checks", "a list naming at least one check")
    else:  # an older config.toml: one check
        required = (c.text("required_check", merge, default="verify", name="merge.required_check"),)
    github_checks = merge.get("github_checks", True)
    if not isinstance(github_checks, bool):
        raise c._bad("merge.github_checks", "true or false")
    agents = c.text("agents", merge, name="merge.agents")
    if agents and agents not in AGENTS_MERGE:
        raise c._bad("merge.agents", " or ".join(f'"{answer}"' for answer in AGENTS_MERGE))
    if github_checks or "R-MERGE" in rules:
        agents = ""  # there merge.py merges, or a person does
    ordinary = s.strs("ordinary", s.table("merge"), name="merge.ordinary")
    registers = []
    for item in s.items("registers", s.table("merge"), name="merge.registers"):
        keys = ("path", "line", "layers", "value", "except")
        register = Register(*(s.text(key, item, name=f"merge.registers.{key}") for key in keys))
        one = [how for how in (register.line, register.layers, register.value) if how]
        if not register.path or len(one) != 1 or (register.but and not register.value):
            raise s._bad("merge.registers", "a `path` with one of `line`, `layers` and `value`")
        registers.append(register)
    shapes = []
    for item in s.items("shapes", s.table("merge"), name="merge.shapes"):
        shape = Shape(*(s.text(key, item, name=f"merge.shapes.{key}") for key in ("path", "shape")))
        if shape.path.count("@NAME@") != 1 or not shape.shape:
            raise s._bad("merge.shapes", "a `path` with one @NAME@, and its `shape`")
        shapes.append(shape)
    steps = []
    for item in s.items("step", s.table("merge"), name="merge.step"):
        step = _merge_step(s, item, "merge.step")
        light = s.table("light", item)
        if light:
            lighter = _merge_step(s, light, "merge.step.light")
            if not lighter.only or not all("/" in glob for glob in lighter.only) or not lighter.skips:
                raise s._bad("merge.step.light", "a step with `skips`, and `only` as paths with a folder")
            step = replace(step, light=lighter)
        steps.append(step)
    wrappers = s.table("merge").get("written_by", {})
    if not isinstance(wrappers, dict) or not all(isinstance(name, str) and name for name in wrappers.values()):
        raise s._bad("merge.written_by", "a file and the name of the wrapper that writes it, on each line")
    enabled = "R-MERGE" in rules or not github_checks
    merge_config = MergeConfig(
        enabled=enabled,
        required_checks=required,
        github_checks=github_checks,
        steps=tuple(steps),
        ordinary=ordinary,
        instructions=s.strs("instructions", s.table("merge"), name="merge.instructions"),
        shapes=tuple(shapes),
        registers=tuple(registers),
        written_by=tuple(wrappers.items()),
        agents=agents,
    )

    fmt_table = s.table("format")
    fmt = {ext: s.strs(ext, fmt_table, name=f"format.{ext}") for ext in fmt_table}
    guard_files = s.strs("files", s.table("guard"), name="guard.files")
    standing = _standing(s)
    action_pins = next((g for g in standing if g.kind == "action_pins"), None)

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
        standing=standing,
        repository=repository,
        planted_never=planted_never,
    )

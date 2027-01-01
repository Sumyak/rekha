"""The render: a profile in, a repo out (section 02). A plain script, the same every time: no
model, no network, no clock, no randomness. Output depends only on the profile and the plugin's
files. Layers are core -> pack -> each adapter; everything is rendered to memory first and
written only if nothing failed and no owned file drifted."""

from __future__ import annotations

import functools
import json
import os
import re
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path, PurePosixPath
from typing import Any

from jinja2 import ChoiceLoader, FileSystemLoader, PrefixLoader
from jinja2.exceptions import SecurityError, TemplateError, TemplateNotFound, TemplateSyntaxError, UndefinedError
from jinja2.sandbox import SandboxedEnvironment

import rekha
from rekha import toolbox, unpack, written
from rekha.context import CONTEXT_KEYS, build_context, check_dest, planted_dest
from rekha.expr import ExprError, evaluate, truth
from rekha.fsutil import atomic_write_bytes, write_link
from rekha.manifest import (
    KINDS,
    LINK,
    MODES,
    Drift,
    Manifest,
    ManifestError,
    check_rel_path,
    content,
    file_drift,
    sha256_bytes,
    version_number,
)
from rekha.manifest import PATH as MANIFEST_PATH
from rekha.pack import Pack, load_pack
from rekha.preflight import has_commit
from rekha.profile import ProfileError, load_profile, pack_name_problems
from rekha.shared import rules_tool
from rekha.templating import make_env

FILE_KEYS = {
    "src", "dest", "kind", "when", "mode", "for_each", "as", "source", "commit", "license", "role", "built_by",
}  # fmt: skip
TREE_KEYS = {"src", "dest", "kind", "when", "mode", "source", "commit", "license", "role", "built_by", "skip"}
# `role` (plan 08 T2): what a template may read. An instruction file (CLAUDE.md, AGENTS.md, skills) or a product
# document (seeded from the answers).
ROLES = ("instruction", "product")
# `built_by` (plan 08 T0): the plan's task that writes the entry's source. Until it is there the entry is skipped,
# so the integration owner registers every file before the lanes start ("Shared files have one owner").
BUILT_BY = re.compile(r"plan 0[0-9] T[0-9]+")
VENDOR_META = ("source", "commit", "license")
SKIP_IN_TREES = {"__pycache__", ".DS_Store"}
NAME_RE = re.compile(r"^[a-z_][a-z0-9_]*$")
RULES_MD = "docs/rules.md"
UPDATE = (
    "update the Rekha plugin (in a terminal: `claude plugin marketplace update rekha`, then `claude plugin update "
    "rekha@rekha`) and start a new session"
)
_ENTRY_HEAD = re.compile(r"^### (\S+): ", re.M)


def is_migration(rel: str) -> bool:
    """A migration, or the record beside them of the tables they come to (`schema.json`), which tells the next one
    what changed: neither is written again once the repo has a commit."""
    return "/migrations/" in rel and rel.endswith((".py", ".sql", "/schema.json"))


class RenderError(Exception):
    pass


class OwnedDrift(RenderError):
    """Owned or vendored files changed since Rekha wrote them. The CLI exits 3."""

    def __init__(self, drift: list[Drift]):
        self.drift = drift
        self.paths = [d.path for d in drift]
        lines = "\n".join(f"- {d.path} ({d.kind}, {d.state})" for d in drift)
        super().__init__(
            "These files belong to Rekha and were changed by hand, so nothing was written:\n"
            f"{lines}\n"
            "Fix: re-run with --overwrite-owned to replace them, or with --keep-edits to keep yours from now on."
        )


@dataclass(frozen=True)
class RuleNote:
    """A rule the team's docs/rules.md lacks, with the entry to add, or (`replace`) an owner's never whose
    check changed in the profile, with the entry to put in place of its old one. The file itself is seeded,
    so the render never rewrites it."""

    rule: str
    entry: str
    replace: bool = False


@dataclass
class RenderResult:
    written: list[str]
    kept_seeded: list[str]
    removed: list[str]
    drift: list[Drift]  # what --overwrite-owned replaced; empty otherwise
    kept_edited: list[str] = field(default_factory=list)  # owned files the team made its own (--keep-edits)
    notes: list[RuleNote] = field(default_factory=list)  # rules a kept docs/rules.md lacks


@dataclass(frozen=True)
class Layer:
    name: str  # "core", "pack <name>", "adapter <name>"
    root: Path
    env: SandboxedEnvironment


@dataclass(frozen=True)
class Planned:
    dest: str
    kind: str
    data: bytes
    mode: str
    meta: dict[str, str]
    origin: str
    role: str | None = None  # the entry's `role` (plan 08 T2): instruction or product; owned files have none


# --- reading files.toml ----------------------------------------------------------------------


@functools.cache  # so that a second render (`rekha change` plans two) compiles no template again
def _layer(name: str, root: Path, others: tuple[tuple[str, Path], ...] = ()) -> Layer:
    """A layer's templates may include its own (`checks/x.j2`) and those of `others` by name (`core/checks/x.j2`)."""
    shared = PrefixLoader({other: FileSystemLoader(str(folder)) for other, folder in others})
    return Layer(name=name, root=root, env=make_env(ChoiceLoader([FileSystemLoader(str(root)), shared])))


def _files_toml(layer: Layer) -> dict[str, Any]:
    path = layer.root / "files.toml"
    if not path.is_file():
        raise RenderError(f"{layer.name}: {path} is missing. Fix: add it (schema_version = 1 and its files).")
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as e:
        raise RenderError(f"{layer.name}: files.toml isn't valid TOML ({e}). Fix: correct it.") from None
    if data.get("schema_version") != 1:
        raise RenderError(f"{layer.name}: files.toml needs schema_version = 1. Fix: add it.")
    extra = sorted(set(data) - {"schema_version", "file", "tree"})
    if extra:
        raise RenderError(f"{layer.name}: files.toml has unknown key {', '.join(extra)}. Fix: remove it.")
    return data


def _check_entry(layer: Layer, entry: Any, allowed: set[str], what: str) -> tuple[str, str, str | None]:
    if not isinstance(entry, dict) or not isinstance(entry.get("src"), str) or not isinstance(entry.get("dest"), str):
        raise RenderError(f"{layer.name}: every [[{what}]] in files.toml needs src and dest. Fix: add them.")
    where = f"{layer.name}: files.toml [[{what}]] {entry['src']}"
    extra = sorted(set(entry) - allowed)
    if extra:
        raise RenderError(f"{where}: unknown key {', '.join(extra)}. Fix: use only {', '.join(sorted(allowed))}.")
    kind = entry.get("kind", "owned")
    if kind not in KINDS:
        raise RenderError(f"{where}: kind {kind!r} isn't one of {', '.join(KINDS)}. Fix: use one of them.")
    mode = entry.get("mode")
    if mode is not None and mode not in MODES:
        raise RenderError(f"{where}: mode {mode!r} isn't one of {', '.join(MODES)}. Fix: use one of them.")
    if kind == "vendored":
        for key in VENDOR_META:
            if not isinstance(entry.get(key), str) or not entry[key]:
                raise RenderError(f'{where}: a vendored entry needs its {key}. Fix: add {key} = "…".')
    elif any(key in entry for key in VENDOR_META):
        raise RenderError(f"{where}: source, commit and license are for vendored files. Fix: remove them.")
    if "role" in entry and entry["role"] not in ROLES:
        raise RenderError(f"{where}: role {entry['role']!r} isn't one of {', '.join(ROLES)}. Fix: use one of them.")
    if "built_by" in entry and not (isinstance(entry["built_by"], str) and BUILT_BY.fullmatch(entry["built_by"])):
        raise RenderError(f'{where}: built_by names the task that writes it, like "plan 08 T4". Fix: write it so.')
    return where, kind, mode


def _not_built_yet(layer: Layer, entry: dict[str, Any], where: str) -> bool:
    """An entry a later task builds (`built_by`) whose source isn't there yet: skipped, not an error. A source
    written under the other spelling (`x.j2` for `x`, or the reverse) is an error: the entry would be skipped
    for good, and no render would say so."""
    if "built_by" not in entry:
        return False
    path = _source_path(layer, entry["src"], where)
    if path.exists():
        return False
    name = path.name
    other = path.with_name(name.removesuffix(".j2") if name.endswith(".j2") else f"{name}.j2")
    if other.exists():
        raise RenderError(
            f"{where}: {entry['src']} isn't there, and {other.name} is, so the entry would never be rendered. "
            f"Fix: name the file {name}, or change src to the name it has."
        )
    return True


def _source_path(layer: Layer, src: str, where: str) -> Path:
    """The file `src` names, which must sit inside the layer's own folder."""
    rel = PurePosixPath(src)
    if rel.is_absolute() or ".." in rel.parts:
        raise RenderError(f"{where}: src points outside the layer's folder. Fix: keep src inside {layer.root}.")
    path = layer.root / src
    try:
        path.resolve().relative_to(layer.root.resolve())
    except ValueError:
        raise RenderError(f"{where}: src resolves outside the layer's folder. Fix: keep src inside it.") from None
    return path


def _check_dest(dest: str, where: str) -> str:
    """A dest must be a relative path inside the repo, and never Rekha's own files or git's."""
    try:
        return check_rel_path(dest)
    except ValueError as e:
        raise RenderError(f"{where}: dest can't be used: {e}. Fix: choose another dest.") from None


# --- rendering ------------------------------------------------------------------------------------


def _template_line(exc: BaseException, filename: str | None) -> int | None:
    tb = exc.__traceback__
    line = None
    while tb is not None:
        if filename and tb.tb_frame.f_code.co_filename == filename:
            line = tb.tb_lineno
        tb = tb.tb_next
    return line


def _text_bytes(text: str) -> bytes:
    """LF line ends and exactly one trailing newline (an empty result stays empty)."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    return (text.rstrip("\n") + "\n").encode("utf-8") if text.strip() else b""


def _render_template(layer: Layer, src: str, scope: dict[str, Any]) -> bytes:
    where = f"{layer.name}: {src}"
    _source_path(layer, src, where)
    template = None
    try:
        template = layer.env.get_template(src)
        return _text_bytes(template.render(scope))
    except TemplateSyntaxError as e:
        raise RenderError(f"{where}:{e.lineno}: {e.message}. Fix: correct the template.") from None
    except TemplateNotFound as e:
        what = "the template" if e.name == src else f"`{e.name}`, which it takes in,"
        raise RenderError(f"{where}: {what} doesn't exist. Fix: add it or correct the name.") from None
    except (UndefinedError, SecurityError) as e:
        line = _template_line(e, template.filename if template else None)
        at = f":{line}" if line else ""
        raise RenderError(
            f"{where}{at}: {e.message}. Fix: use only the render context keys ({', '.join(CONTEXT_KEYS)})."
        ) from None
    except (TemplateError, TypeError, ValueError) as e:
        line = _template_line(e, template.filename if template else None)
        at = f":{line}" if line else ""
        raise RenderError(f"{where}{at}: {e}. Fix: correct the template.") from None


def _render_string(source: str, scope: dict[str, Any], where: str) -> str:
    if "{" not in source:
        return source
    try:
        return make_env().from_string(source).render(scope)
    except (TemplateError, TypeError, ValueError) as e:
        raise RenderError(f"{where}: {source!r}: {e}. Fix: correct it.") from None


def _plan_files(layer: Layer, data: dict[str, Any], ctx: dict[str, Any]) -> list[Planned]:
    out: list[Planned] = []
    for entry in data.get("file", []):
        where, kind, mode = _check_entry(layer, entry, FILE_KEYS, "file")
        if _not_built_yet(layer, entry, where):
            continue
        try:
            if "when" in entry and not truth(entry["when"], ctx):
                continue
            items = evaluate(entry["for_each"], ctx) if "for_each" in entry else [None]
        except ExprError as e:
            raise RenderError(f"{where}: {e} Fix: correct the expression.") from None
        if not isinstance(items, list | tuple):
            raise RenderError(f"{where}: for_each must give a list, not {type(items).__name__}. Fix: correct it.")
        name = entry.get("as", "item")
        if not isinstance(name, str) or not NAME_RE.fullmatch(name) or name in CONTEXT_KEYS:
            raise RenderError(f"{where}: `as` must be a new name, not {name!r}. Fix: pick another name.")
        is_template = kind != "vendored" and entry["src"].endswith(".j2")  # vendored files are never rendered
        for item in items:
            scope = ctx | {name: item} if "for_each" in entry else ctx
            dest = _check_dest(_render_string(entry["dest"], scope, where), where)
            if is_template:
                body = _render_template(layer, entry["src"], scope)
            else:
                path = _source_path(layer, entry["src"], where)
                if not path.is_file():
                    raise RenderError(f"{where}: {entry['src']} doesn't exist. Fix: add it or correct src.")
                body = path.read_bytes()
            meta = {k: entry[k] for k in VENDOR_META if k in entry}
            origin = f"{layer.name}: {entry['src']}"
            out.append(Planned(dest, kind, body, mode or "644", meta, origin, entry.get("role")))
    for entry in data.get("tree", []):
        out += _plan_tree(layer, entry, ctx)
    return out


def _plan_tree(layer: Layer, entry: Any, ctx: dict[str, Any]) -> list[Planned]:
    where, kind, mode = _check_entry(layer, entry, TREE_KEYS, "tree")
    if _not_built_yet(layer, entry, where):
        return []
    try:
        if "when" in entry and not truth(entry["when"], ctx):
            return []
    except ExprError as e:
        raise RenderError(f"{where}: {e} Fix: correct the expression.") from None
    top = _source_path(layer, entry["src"], where)
    if top.is_symlink() or not top.is_dir():
        raise RenderError(f"{where}: {entry['src']} isn't a folder. Fix: point src at a folder.")
    skip = entry.get("skip", [])
    if not isinstance(skip, list) or not all(isinstance(name, str) and (top / name).is_dir() for name in skip):
        raise RenderError(f"{where}: skip must list folders in {entry['src']}. Fix: correct it.")
    left_out = {top / name for name in skip}
    meta = {k: entry[k] for k in VENDOR_META if k in entry}
    out = []
    for dirpath, dirnames, filenames in os.walk(top):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_IN_TREES and Path(dirpath, d) not in left_out)
        for d in dirnames:
            if (Path(dirpath) / d).is_symlink():
                raise RenderError(f"{where}: {Path(dirpath, d)} is a symlink. Fix: copy the folder in instead.")
        for filename in sorted(filenames):
            if filename in SKIP_IN_TREES or filename.endswith(".pyc"):
                continue
            path = Path(dirpath) / filename
            if path.is_symlink():
                raise RenderError(f"{where}: {path} is a symlink. Fix: copy the file in instead.")
            rel = path.relative_to(top).as_posix()
            src = f"{entry['src'].rstrip('/')}/{rel}"
            render_it = kind != "vendored" and filename.endswith(".j2")  # vendored files are never rendered
            dest_rel = rel.removesuffix(".j2") if render_it else rel
            dest = _check_dest(f"{_render_string(entry['dest'], ctx, where).rstrip('/')}/{dest_rel}", where)
            body = _render_template(layer, src, ctx) if render_it else path.read_bytes()
            file_mode = mode or ("755" if os.stat(path).st_mode & 0o100 else "644")
            out.append(Planned(dest, kind, body, file_mode, dict(meta), f"{layer.name}: {src}", entry.get("role")))
    return out


def _plan_capabilities(layers: dict[str, Layer], pack: Pack, ctx: dict[str, Any]) -> list[Planned]:
    """Per capability with instances: its template once, with `instances`; its planted violation
    once per active rule, with `rule` (and `check`, `checks`)."""
    out = []
    for cap_id in sorted(pack.capabilities):
        impl = pack.capabilities[cap_id]
        instances = ctx["checks_by_capability"].get(cap_id, [])
        if not instances:
            continue
        where = f"pack {pack.name}: [capabilities.{cap_id}]"
        if impl.template:
            at, _, src = pack.source(impl.template)
            layer = layers[at]
            try:
                dest = check_dest(pack, cap_id)
            except (TemplateError, TypeError, ValueError) as e:
                raise RenderError(f"{where}: dest: {e}. Fix: correct it.") from None
            dest = _check_dest(dest, where)
            body = _render_template(layer, src, ctx | {"capability": cap_id, "instances": instances})
            out.append(Planned(dest, "owned", body, "644", {}, f"{layer.name}: {src}"))
        if impl.planted:
            at, _, src = pack.source(impl.planted)
            layer = layers[at]
            by_rule: dict[str, list[dict[str, Any]]] = {}
            for instance in instances:
                if instance["rule"]["state"] == "active":
                    by_rule.setdefault(instance["rule"]["id"], []).append(instance)
            for checks in by_rule.values():
                rule, check = checks[0]["rule"], checks[0]
                try:
                    dest = planted_dest(pack, cap_id, rule, check)
                except (TemplateError, TypeError, ValueError) as e:
                    raise RenderError(f"{where}: planted_dest: {e}. Fix: correct it.") from None
                assert dest is not None
                dest = _check_dest(dest, where)
                scope = ctx | {"capability": cap_id, "rule": rule, "check": check, "checks": checks}
                body = _render_template(layer, src, scope)
                out.append(Planned(dest, "owned", body, "644", {}, f"{layer.name}: {src}"))
    return out


def _layers(root: Path, pack: Pack, adapters: list[str]) -> dict[str, Layer]:
    """Every layer by the name a pack's capability calls it: core, each part, the pack, each adapter."""
    folders = {"core": rekha.CORE, **pack.parts, "pack": pack.root}
    said = {"core": "core", "pack": f"pack {pack.name}"}
    layers = {name: _layer(said.get(name, f"part {name}"), at, tuple(folders.items())) for name, at in folders.items()}
    for name in adapters:
        path = root / "adapters" / name
        if not path.is_dir():
            raise RenderError(
                f"There's no adapter `{name}` in {root / 'adapters'}. Fix: use an adapter that exists there."
            )
        layers[f"adapter {name}"] = _layer(f"adapter {name}", path, tuple(folders.items()))
    if "claude" not in adapters:
        raise RenderError("The other adapters run the guard that `claude` brings. Fix: add `claude` to `adapters`.")
    return layers


def plan(ctx: dict[str, Any], pack: Pack, adapters: list[str], root: Path) -> list[Planned]:
    """Every file the render writes, in memory, sorted by dest. Two writers of one dest is an error."""
    planned: dict[str, Planned] = {}
    layers = _layers(root, pack, adapters)
    for name, layer in layers.items():
        items = _plan_files(layer, _files_toml(layer), ctx)
        if name == "pack":
            items += _plan_capabilities(layers, pack, ctx)
        for item in items:
            if item.dest in planned:
                raise RenderError(
                    f"{item.dest} is written by both {planned[item.dest].origin} and {item.origin}. "
                    "Fix: write it from one place only."
                )
            planned[item.dest] = item
    return [planned[d] for d in sorted(planned)]


def pack_tools(planned: list[Planned]) -> tuple[list[Planned], dict[str, tuple[bytes, str]]]:
    """The files as they are written, with Rekha's own tools in their one archive, and those tools."""
    tools = {p.dest: (p.data, p.mode) for p in planned if toolbox.packed(p.dest, p.kind)}
    if not tools:
        return planned, {}
    archive = Planned(unpack.ARCHIVE, "owned", toolbox.build(tools), "644", {}, "Rekha's own tools")
    return sorted([archive, *(p for p in planned if p.dest not in tools)], key=lambda p: p.dest), tools


# --- writing -----------------------------------------------------------------------------------


def _check_target(out: Path, rel: str, mode: str = "644") -> None:
    """Refuse to write through a symlink, or where a folder sits. A link of Rekha's own may be there already."""
    path = out
    parts = rel.split("/")
    for part in parts[:-1]:
        path = path / part
        if path.is_symlink():
            raise RenderError(
                f"{rel}: {path} is a symlink, so the file could land outside {out}. Fix: remove the link."
            )
        if path.exists() and not path.is_dir():
            raise RenderError(f"{rel}: {path} is a file where a folder should be. Fix: move it away.")
    path = path / parts[-1]
    if path.is_symlink() and mode == LINK:
        return
    if path.is_symlink():
        raise RenderError(f"{rel}: {path} is a symlink. Fix: remove the link; Rekha writes plain files only.")
    if path.is_dir() and mode == LINK:
        raise RenderError(
            f"{rel}: {path} is a folder, and Rekha makes a link there. Fix: move what is in it to where the link goes "
            "(for .agents/skills that is .claude/skills), then remove the folder."
        )
    if path.is_dir():
        raise RenderError(f"{rel}: {path} is a folder where a file should be. Fix: move it away.")


def _entries(text: str) -> dict[str, list[str]]:
    """Each rule's entry in a docs/rules.md: its anchor line (plan 08 T3), its `### <ID>: ` heading and the
    bullet lines under it."""
    out: dict[str, list[str]] = {}
    lines = text.splitlines()
    for i, line in enumerate(lines):
        m = _ENTRY_HEAD.match(line)
        if not m:
            continue
        start = i - 1 if i and lines[i - 1] == rules_tool().anchor_line(m.group(1)) else i
        end = i + 1
        while end < len(lines) and lines[end].startswith("- "):
            end += 1
        out.setdefault(m.group(1), lines[start:end])
    return out


def rules_md_rules(text: str) -> dict[str, list[str]]:
    """Each rule in a docs/rules.md: what it says, then the lines under it."""
    out = {}
    for rule, entry in _entries(text).items():
        head = next(i for i, line in enumerate(entry) if _ENTRY_HEAD.match(line))
        out[rule] = [_ENTRY_HEAD.sub("", entry[head]), *entry[head + 1 :]]
    return out


def _capability_line(entry: list[str]) -> str | None:
    return next((line for line in entry if line.startswith("- Capability:")), None)


def rules_md_notes(rendered: str, current: str) -> list[RuleNote]:
    """The entries of a freshly rendered docs/rules.md whose rule id has no heading in `current` (to add), and
    those of the owner's nevers whose `- Capability:` line differs from `current`'s (to replace: the never's
    check changed in the profile after the first render)."""
    have = _entries(current)
    notes: list[RuleNote] = []
    for rule, entry in _entries(rendered).items():
        if rule not in have:
            notes.append(RuleNote(rule, "\n".join(entry)))
        elif rule.startswith("R-NEVER-") and _capability_line(entry) != _capability_line(have[rule]):
            notes.append(RuleNote(rule, "\n".join(entry), replace=True))
    return notes


def prune_empty_parents(out: Path, rel: str) -> None:
    path = (out / rel).parent
    while path != out and path.is_dir() and not any(path.iterdir()):
        path.rmdir()
        path = path.parent


# The profile's hash in the manifest (plan 08 T3): the repo's tools/rules.py computes it, so the `render-fresh`
# check in the repo and the render can't hash differently.
UNHASHED = rules_tool().UNHASHED


def profile_sha256(profile: dict[str, Any]) -> str:
    """The SHA-256 of the profile file's data as canonical JSON (sorted keys, no spaces, UTF-8) without
    `UNHASHED` (tools/rules.py). The `render-fresh` check compares it with the profile on disk."""
    return rules_tool().profile_sha256(profile)


def other_version(manifest: Manifest, asked_by: str) -> str | None:
    """Why this Rekha writes nothing in a repo another version wrote. A render leaves the team's files as they are, so
    the newer Rekha's own files would land among older ones, and the app no longer starts."""
    wrote, this = manifest.written_by(asked_by), version_number(rekha.__version__)
    if wrote is None or wrote == this:
        return None
    other = ".".join(map(str, wrote))
    if wrote > this:
        return f"Rekha {other} wrote this repo, and this is {rekha.__version__}. Fix: {UPDATE}."
    return (
        f"Rekha {other} wrote this repo, and this is {rekha.__version__}. Fix: bring the repo up to it first, in "
        "a pull request of its own: `/rekha:upgrade`, or `rekha upgrade`, which shows what that changes."
    )


def render(
    profile_path: Path,
    out_dir: Path,
    *,
    overwrite_owned: bool = False,
    keep_edits: bool = False,
    rekha_root: Path | None = None,
) -> RenderResult:
    """Render the profile into `out_dir`. `rekha_root` is where packs/ and adapters/ live
    (default: this plugin). `keep_edits` keeps the owned files a team changed, now and in later renders. Raises
    ProfileError, PackError, RenderError or OwnedDrift."""
    root = Path(rekha_root) if rekha_root is not None else rekha.ROOT
    profile = load_profile(Path(profile_path))
    pack = load_pack(root, profile.pack)
    problems = pack_name_problems(profile.to_dict(), pack)
    if problems:
        raise ProfileError(problems)
    ctx = build_context(profile, pack)
    planned = plan(ctx, pack, profile.adapters, root)
    planned, tools = pack_tools(planned)

    out = Path(out_dir).resolve()
    _check_target(out, MANIFEST_PATH.as_posix())  # never read or write the manifest through a symlink
    try:
        manifest = Manifest.load(out)
    except ManifestError as e:
        raise RenderError(str(e)) from None

    if why := other_version(manifest, profile.rekha_version):
        raise RenderError(why)

    committed = has_commit(out)  # then a database may have run the migrations
    writes: list[Planned] = []
    kept_seeded: list[str] = []
    kept_edited: list[str] = []
    replaced_edited: list[Drift] = []
    drift: list[Drift] = []
    made_own: dict[str, str] = {}  # the owned files the team makes its own now: the hash of what Rekha had written
    produced = {p.dest for p in planned}
    for p in planned:
        _check_target(out, p.dest, p.mode)
        target = out / p.dest
        entry = manifest.get(p.dest)
        if p.kind == "seeded":
            if entry is not None or target.exists():
                kept_seeded.append(p.dest)  # the team's after the first render
                if entry is not None and entry.kind != "seeded":
                    manifest.files[p.dest] = replace(entry, kind="seeded")
            else:
                writes.append(p)
            continue
        if committed and is_migration(p.dest) and target.is_file():
            if entry is not None and file_drift(target, entry):
                drift.append(Drift(p.dest, p.kind, "changed"))
            continue  # never rewritten: a model that changed gets a new migration
        if entry is None:
            if (target.exists() or target.is_symlink()) and content(target, p.mode) != p.data:
                drift.append(Drift(p.dest, p.kind, "changed"))  # a file Rekha didn't write is in the way
            writes.append(p)
            continue
        state = file_drift(target, entry)
        if state == "changed" and keep_edits and entry.kind == "owned":
            if not entry.edited:
                made_own[p.dest] = entry.sha256
            manifest.files[p.dest] = replace(entry, sha256=sha256_bytes(content(target, p.mode) or b""), edited="yes")
            kept_edited.append(p.dest)
            continue
        if state:
            drift.append(Drift(p.dest, entry.kind, state))
        elif entry.edited and entry.sha256 != sha256_bytes(p.data):
            if not overwrite_owned:
                kept_edited.append(p.dest)
                continue
            replaced_edited.append(Drift(p.dest, entry.kind, "changed"))
        writes.append(p)

    unpacked = set(unpack.listed(out)[1])
    for rel, (data, _) in tools.items():
        _check_target(out, rel)
        if rel not in unpacked and rel not in manifest.files and (out / rel).exists():
            if (out / rel).read_bytes() != data:
                drift.append(Drift(rel, "owned", "changed"))  # the team has a file where one of Rekha's tools goes

    notes: list[RuleNote] = []
    rules_md = out / RULES_MD
    if RULES_MD in kept_seeded and rules_md.is_file() and not rules_md.is_symlink():
        fresh = next(p for p in planned if p.dest == RULES_MD).data.decode("utf-8")
        notes = rules_md_notes(fresh, rules_md.read_text(encoding="utf-8", errors="replace"))

    removals: list[str] = []
    own: list[str] = []
    for rel in sorted(manifest.files):
        entry = manifest.files[rel]
        if rel in produced or entry.kind == "seeded":
            continue
        _check_target(out, rel, entry.mode)
        removals.append(rel)
        if entry.edited and not overwrite_owned:  # the team's own version: theirs from now on
            own.append(rel)
            continue
        state = file_drift(out / rel, entry)
        if state == "changed":
            drift.append(Drift(rel, entry.kind, "changed"))
    kept = {*own, *(rel for rel in removals if committed and is_migration(rel))}  # a migration's table is still there

    drift.sort(key=lambda d: d.path)
    if drift and not overwrite_owned:
        raise OwnedDrift(drift)

    fresh_bytes = {p.dest: p.data for p in planned}
    given = {rel: fresh_bytes[rel] for rel, sha in made_own.items() if sha256_bytes(fresh_bytes[rel]) == sha}
    given |= written.from_history(out, {rel: sha for rel, sha in made_own.items() if rel not in given})

    out.mkdir(parents=True, exist_ok=True)
    for p in writes:
        if p.mode == LINK:
            write_link(out / p.dest, p.data.decode("utf-8"))
        else:
            atomic_write_bytes(out / p.dest, p.data, mode=int(p.mode, 8))
        manifest.record(p.dest, p.kind, p.data, p.mode, **p.meta)
    for rel in removals:
        target = out / rel
        if rel not in kept and content(target, manifest.files[rel].mode) is not None:
            target.unlink()
        manifest.remove(rel)
        prune_empty_parents(out, rel)
    manifest.profile_sha256 = profile_sha256(json.loads(Path(profile_path).read_text(encoding="utf-8")))
    manifest.rekha_version = rekha.__version__
    manifest.save(out)
    written.after_render(out, manifest, fresh_bytes, given)
    if tools:
        unpack.unpack(out)
    return RenderResult(
        written=[p.dest for p in writes],
        kept_seeded=kept_seeded,
        removed=[rel for rel in removals if rel not in own],
        drift=sorted(drift + replaced_edited, key=lambda d: d.path) if overwrite_owned else [],
        kept_edited=[*kept_edited, *own],
        notes=notes,
    )

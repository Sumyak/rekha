"""The accessibility check (section 05: R-A11Y). The browser half is frontend/e2e/rules/a11y.spec.ts (axe on
every screen of the map, as each role that has it, failing on serious and critical findings, with the
WCAG tags the accessibility level asks for) and keyboard.spec.ts (the first flow with the keyboard only).
This check is the cheap half, read from the code before a browser is needed:

- an image with no `alt`; a button, link or `role=button` with no text or label; a control (`Input`, `Select`,
  `Textarea` or the raw ones) with no label, `id` or `aria-label`; an `<iframe>` with no `title`
- a click handler on something a keyboard can't reach (`div`, `span`, ... with `onClick` and no `role` and `tabIndex`)
- `tabIndex` above 0; `aria-hidden` on something that takes focus; `autoPlay`, `<marquee>`, `<blink>`
- a focus ring removed (`outline-none`, or `outline: none` in CSS) with no `focus-visible:` ring or outline in
  its place
- an animation not wrapped in `motion-safe:` (reduced motion)
- a touch target under 44px: `min-h-N` or `min-w-N` under 11 on a `Button`; any `h-`, `w-`, `size-` or `min-`
  under 11 on a raw button, link or control (`h-[24px]`, `min-h-px` and `min-h-auto` count too);
  `shared/ui/Button.tsx` keeps `min-h-11` and `min-w-11`
- index.html: `lang`, a `<title>`, and a viewport that doesn't stop zooming
- the browser specs exist, and every axe run in the spec takes the tags the level asks for (`tags` in the
  data), written out, and switches no rule off

The [[instance]] in tools/checks/a11y.toml: `level` (aa or basic), `tags`, `spec`, `keyboard`, `button`, `html`,
`message`, `fix`. Written by Rekha; standard library only, plus Node (ui_facts.mjs).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import checklib
import uilib
from report import Violation

CAPABILITY = "a11y"
NAMED = {"button", "a", "Button", "Link"}
CONTROLS = {"input", "select", "textarea", "Input", "Select", "Textarea"}
NOT_FOCUSABLE = {
    "div",
    "span",
    "li",
    "ul",
    "p",
    "section",
    "article",
    "header",
    "footer",
    "main",
    "td",
    "tr",
    "img",
    "svg",
    "label",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
}
FOCUSABLE = NAMED | CONTROLS
BUTTON_TYPES = ("hidden", "submit", "button", "reset", "image")
MIN_TARGET = 11  # in Tailwind's spacing steps: 11 x 4px = 44px
# h-8, min-w-11, size-6, and the written ones: h-[24px], min-h-[2rem], min-h-px. In Tailwind's 4px steps.
SIZE = re.compile(r"^(min-)?(?:h|w|size)-(\d+(?:\.\d+)?|px|auto|fit|min|max|\[\s*\d*\.?\d+(?:px|rem|em)\s*\])$")
OUTLINE_OFF = re.compile(r"^(?:outline-none|outline-hidden|outline-0)$")
FOCUS_RING = re.compile(r"^(?:focus|focus-visible|focus-within):(?:ring|outline)-(?!none$|hidden$|0$)")
ANIMATION = re.compile(r"^animate-(?!none$)")


def validate(instance: dict[str, Any]) -> None:
    where = f"{checklib.data_path(CAPABILITY)}: {instance['rule']}"
    if instance.get("level") not in ("aa", "basic"):
        raise checklib.DataError(f'{where}: `level` is "aa" or "basic". Fix: set it to the accessibility level.')
    if not checklib.strings(instance.get("tags"), f"{where}: tags"):
        raise checklib.DataError(
            f'{where}: `tags` names the axe tags. Fix: tags = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"].'
        )
    for key in ("spec", "keyboard", "button", "html"):
        if not isinstance(instance.get(key), str):
            raise checklib.DataError(f"{where}: `{key}` is a path. Fix: set it.")


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    return [instance["spec"], instance["keyboard"], instance["button"], instance["html"]]


def steps(value: str, minimum: bool) -> float | None:
    """A size class's value in 4px steps; None when it doesn't fix a size (`h-auto`, `w-fit`). A minimum of
    auto, fit, min or max is no floor at all, so it counts as 0."""
    if re.fullmatch(r"\d+(?:\.\d+)?", value):
        return float(value)
    if value == "px":
        return 0.25
    if value in ("auto", "fit", "min", "max"):
        return 0.0 if minimum else None
    m = re.fullmatch(r"\[\s*(\d*\.?\d+)(px|rem|em)\s*\]", value)
    if m:
        return float(m.group(1)) / 4 if m.group(2) == "px" else float(m.group(1)) * 4
    return None


def sized(classes: list[str]) -> list[tuple[str, float, str]]:
    """(kind, steps, class) for each height, width or size among the classes, variants dropped when they are
    only states; a size under a breakpoint still counts (a phone matters most)."""
    out = []
    for c in classes:
        _, utility = uilib.split_variants(c)
        m = SIZE.match(utility.lstrip("!"))
        if m:
            kind = "min" if m.group(1) else "fixed"
            value = steps(m.group(2), kind == "min")
            if value is not None:
                out.append((kind, value, c))
    return out


def element_problems(el: dict[str, Any]) -> list[str]:
    name, attrs, classes = el["name"], el["attrs"], el["classes"]
    out: list[str] = []
    role = attrs.get("role", {}).get("value", "")
    if name in ("img", "Image") and "alt" not in attrs and not el["spread"]:
        out.append(f'`<{name}>` has no `alt` (use alt="" for a picture that only decorates)')
    if (name in NAMED or role in ("button", "link")) and el["named"] == "none":
        out.append(f"`<{name}>` has no text or label, so a screen reader says nothing for it")
    naming = {"aria-label", "aria-labelledby", "id", "title"}
    given = {n for n in naming & set(attrs) if not (attrs[n]["kind"] == "str" and not attrs[n]["value"].strip())}
    unlabelled = not given and not el["spread"]
    if name in CONTROLS and unlabelled and attrs.get("type", {}).get("value") not in BUTTON_TYPES:
        out.append(f"`<{name}>` has no label: wrap it in a Field, or give it an id and a label, or aria-label")
    if name == "iframe" and "title" not in attrs:
        out.append("`<iframe>` has no `title`")
    if name in NOT_FOCUSABLE and "onClick" in attrs and "role" not in attrs and "tabIndex" not in attrs:
        out.append(f"`<{name} onClick>` can't be reached or used with a keyboard: use a Button")
    if name == "a" and "onClick" in attrs and "href" not in attrs and "tabIndex" not in attrs and not el["spread"]:
        out.append(
            "`<a onClick>` with no href can't be reached or used with a keyboard: use a Button, or give it an href"
        )
    if role in ("button", "link") and name in NOT_FOCUSABLE and "tabIndex" not in attrs:
        out.append(f'`<{name} role="{role}">` can\'t take focus: use a Button or a link')
    tab = attrs.get("tabIndex")
    if tab and tab["kind"] in ("str", "lit") and re.fullmatch(r"[1-9]\d*", tab["value"]):
        out.append(f"`tabIndex={tab['value']}` puts it ahead of the page's own order")
    hidden = attrs.get("aria-hidden")
    if hidden and hidden["value"] in ("true", "") and (name in FOCUSABLE or role in ("button", "link")):
        out.append(f"`<{name} aria-hidden>` hides something that still takes focus")
    if name in ("video", "audio") and "autoPlay" in attrs:
        out.append(f"`<{name} autoPlay>` plays without being asked")
    if name in ("marquee", "blink"):
        out.append(f"`<{name}>` moves with no way to stop it")
    # Touch targets: the shared Button keeps 44px unless min-h or min-w is lowered; the raw ones have no floor.
    sizes = sized(classes)
    if name == "Button":
        out += [
            f'`<Button className="{c}">` is under 44px'
            for kind, steps, c in sizes
            if kind == "min" and steps < MIN_TARGET
        ]
    elif name in FOCUSABLE and not any(kind == "min" and steps >= MIN_TARGET for kind, steps, _ in sizes):
        out += [
            f'`<{name} className="{c}">` is under 44px (min-h-11 and min-w-11 are 44px)'
            for _, steps, c in sizes
            if steps < MIN_TARGET
        ]
    outline_off = any(OUTLINE_OFF.match(uilib.split_variants(c)[1].lstrip("!")) for c in classes)
    if outline_off and not any(FOCUS_RING.match(c) for c in classes):
        out.append("a focus outline is removed with nothing in its place")
    if any(
        ANIMATION.match(uilib.split_variants(c)[1])
        and not {"motion-safe", "motion-reduce"} & set(uilib.split_variants(c)[0])
        for c in classes
    ):
        out.append("an animation that isn't under `motion-safe:`, so it can't be switched off")
    return out


def string_problems(value: str) -> list[str]:
    """The class-name rules for strings that aren't on an element (a cva base, a constant)."""
    words = value.split()
    out: list[str] = []
    if any(OUTLINE_OFF.match(uilib.split_variants(w)[1].lstrip("!")) for w in words) and not any(
        FOCUS_RING.match(w) for w in words
    ):
        out.append("a focus outline is removed with nothing in its place")
    for w in words:
        variants, utility = uilib.split_variants(w)
        if ANIMATION.match(utility) and not {"motion-safe", "motion-reduce"} & set(variants):
            out.append(f"`{w}` is an animation that isn't under `motion-safe:`")
    return out


OUTLINE_OFF_CSS = re.compile(
    r"(?:^|[;{\s])outline(?:-style|-width)?\s*:\s*(?:none|0(?:px)?)\s*(?:!important\s*)?(?:;|$)"
)


def css_focus_problems(text: str) -> list[int]:
    """The lines where a CSS rule takes the focus outline away with nothing in its place: no box-shadow in the
    same rule, and not a rule for mouse focus only (`:focus:not(:focus-visible)`)."""
    code = re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)
    out = []
    for block in re.finditer(r"([^{}]*)\{([^{}]*)\}", code):
        selector, body = block.group(1), block.group(2)
        off = OUTLINE_OFF_CSS.search(body)
        if off and ":not(:focus-visible)" not in selector.replace(" ", "") and not re.search(r"box-shadow\s*:", body):
            out.append(code.count("\n", 0, block.start(2) + off.start()) + 1)
    return out


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    for instance in instances:
        validate(instance)
    universe = checklib.checked(files if files is not None else checklib.all_files(root))
    whole = files is None
    found: list[Violation] = []
    for instance in instances:

        def add(path: str, line: int | None, what: str, fix: str, instance: dict[str, Any] = instance) -> None:
            found.append(Violation(instance["rule"], path, line, f"{instance['message']}: {what}", fix))

        code_files = [f for f in uilib.ui_files(universe) if (root / f).is_file()]
        for rel, fact in uilib.facts(root, code_files).items():
            for el in fact["jsx"]:
                for problem in element_problems(el):
                    add(
                        rel,
                        el["line"],
                        problem,
                        "give it a text or label, use the shared components, and keep targets at 44px",
                    )
            on_elements = {s for el in fact["jsx"] for s in el["classes"]}
            for s in fact["strings"]:
                if not (set(s["value"].split()) <= on_elements):  # strings that aren't only an element's classes
                    for problem in string_problems(s["value"]):
                        add(rel, s["line"], problem, "keep a visible focus ring, and put animation under motion-safe:")
        for rel in universe:
            if rel.startswith("frontend/src/") and rel.endswith(".css") and (root / rel).is_file():
                for line in css_focus_problems((root / rel).read_text(encoding="utf-8", errors="replace")):
                    add(
                        rel,
                        line,
                        "a focus outline is removed in CSS with nothing in its place",
                        "keep the outline (src/styles/app.css draws one for :focus-visible), or remove it only for "
                        "`:focus:not(:focus-visible)`",
                    )
        if whole or instance["button"] in universe:
            text = (
                (root / instance["button"]).read_text(encoding="utf-8", errors="replace")
                if (root / instance["button"]).is_file()
                else ""
            )
            if text and not all(re.search(rf"(?<![\w-]){n}(?![\w-])", text) for n in ("min-h-11", "min-w-11")):
                add(
                    instance["button"],
                    1,
                    "the shared Button no longer keeps `min-h-11 min-w-11`",
                    "keep a 44px floor in the Button's base classes",
                )
        if whole or instance["html"] in universe:
            html = (
                (root / instance["html"]).read_text(encoding="utf-8", errors="replace")
                if (root / instance["html"]).is_file()
                else ""
            )
            if html:
                if not re.search(r"<html[^>]*\slang=\"[a-zA-Z-]+\"", html):
                    add(
                        instance["html"], 1, "<html> has no lang", 'write <html lang="en"> (or the product\'s language)'
                    )
                if not re.search(r"<title>\s*\S", html):
                    add(instance["html"], 1, "the page has no <title>", "give the page a <title>")
                if re.search(r"user-scalable\s*=\s*(?:no|0)|maximum-scale\s*=\s*1(?:\.0)?\b", html):
                    add(
                        instance["html"],
                        1,
                        "the viewport stops people zooming",
                        "remove user-scalable=no and maximum-scale from the viewport",
                    )
        for key, why in (("spec", "axe on every screen"), ("keyboard", "the first flow by keyboard")):
            rel = instance[key]
            if whole or rel in universe:
                if not (root / rel).is_file():
                    add(rel, None, f"the browser spec for {why} is missing", "restore it from git")
                elif key == "spec":
                    for line, problem, fix in axe_runs((root / rel).read_text(encoding="utf-8"), instance):
                        add(rel, line, problem, fix)
    return found


WITH_TAGS = re.compile(r"\.withTags\(([^)]*)\)")
TAG_LIST = re.compile(r"\s*\[([^\]]*)\]\s*,?\s*")
DISABLE = re.compile(r"\.disableRules\(")


def axe_runs(text: str, instance: dict[str, Any]) -> list[tuple[int, str, str]]:
    """Every axe run in the spec takes the level's tags, written out, and switches no rule off: a second run,
    a variable or a disableRules call could otherwise check less than the level asks for."""
    want = sorted(instance["tags"])
    level = f"(level {instance['level']})"
    fix = "set withTags to the tags the accessibility level asks for, written out in the call"
    runs = list(WITH_TAGS.finditer(text))
    if not runs:
        return [(1, f"its axe tags are [], not {want} {level}", fix)]
    found: list[tuple[int, str, str]] = []
    for run in runs:
        line = text.count("\n", 0, run.start()) + 1
        listed = TAG_LIST.fullmatch(run.group(1))
        got = sorted(re.findall(r"[\"']([\w-]+)[\"']", listed.group(1))) if listed else None
        if got is None:
            found.append((line, f"its axe tags are `{run.group(1).strip()}`, not the list {want} {level}", fix))
        elif got != want:
            found.append((line, f"its axe tags are {got}, not {want} {level}", fix))
    for off in DISABLE.finditer(text):
        line = text.count("\n", 0, off.start()) + 1
        found.append(
            (line, "an axe run switches rules off (disableRules)", "remove disableRules; fix the page instead")
        )
    return found


BUTTON = 'import { Button } from "../../shared/ui/Button";\n\n'
EXAMPLES = {
    "image.tsx": 'export const Planted = () => <img src="/planted.png" />;\n',
    "button.tsx": BUTTON + "export const Planted = () => <Button onClick={() => undefined} />;\n",
    "click.tsx": "export const Planted = () => <div onClick={() => undefined}>planted</div>;\n",
    "target.tsx": BUTTON + 'export const Planted = () => <Button className="min-h-8">Planted</Button>;\n',
    "focus.tsx": 'export const Planted = () => <a href="/planted" className="outline-none">Planted</a>;\n',
    "focus.css": ".planted:focus {\n  outline: none;\n}\n",
}


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """One file for each kind of finding: an image with no alt, a button with no name, a click handler on a
    div, a target under 44px, and a removed focus ring (in a class and in CSS)."""
    validate(instance)
    tag = f"planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    return {f"frontend/src/features/{tag}/{name}": text for name, text in EXAMPLES.items()}

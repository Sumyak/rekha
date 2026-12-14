"""The design-token check (section 05: R-TOKENS): styles come from the tokens in `src/styles/theme.css`
and from the shared components in `src/shared/ui`, and from nothing else.

What it refuses, wherever the frontend's own code is (tests and the generated client aside):
- a Tailwind class with an arbitrary value (`bg-[#fff]`, `p-[13px]`, `min-[640px]:flex`, `[color:red]`), in
  any string, template or `cva`/`cn` call, not only in `className`; `bg-(--token)` and
  `bg-[var(--token)]` are fine when theme.css defines the token;
- a class from Tailwind's default palette or scales that theme.css switched off (`bg-red-500`, `text-3xl`,
  `rounded-2xl`, `font-serif`);
- the `style` prop, a `<style>` element, `.style`/`innerHTML` writes, `dangerouslySetInnerHTML`;
- a raw colour in code (`#1a2b3c`, `rgb(...)`, `fill="red"`);
- a raw `<button>`, `<input>`, `<select>`, `<textarea>` or `<table>` outside `src/shared/ui`, however it is
  made (`createElement("button")`);
- in CSS (`*.css` besides theme.css): a raw colour (in a property or a variable of the page's own, also inside
  a one-line `@media`/`@layer`), a font family that isn't a `--font-*` token, a raw length (except in the
  `sizes` files), a class `@apply` names that the rules above refuse, `@theme` or `@config` outside theme.css;
  a `tailwind.config.*` file;
- theme.css losing the lines (`--color-*: initial;` and its kin) that switch Tailwind's defaults off.

The [[instance]] in tools/checks/design_tokens.toml: `theme`, `shared_ui` (globs where raw elements may be),
`raw_elements`, `sizes` (CSS files that may hold raw lengths: the base layer), `message`, `fix`. Written by
Rekha; standard library only, plus Node (ui_facts.mjs).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import checklib
import uilib
from report import Violation

CAPABILITY = "design-tokens"
WIPE = ("--color-*", "--font-*", "--text-*", "--radius-*")
PALETTE = (
    r"(?:slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|"
    r"violet|purple|fuchsia|pink|rose)-\d{2,3}|black|white"
)
COLOUR_UTILITIES = (
    r"(?:bg|text|border(?:-[xytblrse])?|ring|ring-offset|outline|fill|stroke|from|via|to|decoration|divide|accent|"
    r"caret|placeholder)"
)
RADIUS_SIDES = r"(?:-(?:t|b|l|r|s|e|tl|tr|bl|br|ss|se|es|ee))?"
ARBITRARY = re.compile(r"^!?-?([a-z][a-z0-9]*(?:-[a-z0-9]+)*)-\[(.+)\](?:/[\w.%\[\]-]+)?!?$")
# `bg-(--x)`, with or without a type hint: `bg-(color:--x)`.
ARBITRARY_VAR = re.compile(r"^!?-?[a-z][a-z0-9]*(?:-[a-z0-9]+)*-\((?:[a-z-]+:)?(--[\w-]+)\)(?:/[\w.%\[\]-]+)?!?$")
ARBITRARY_PROPERTY = re.compile(r"^!?\[[a-z-]+:.+\]!?$")
RAW_VARIANT = re.compile(r"^(?:@?min|@?max)-\[.*\]$")
VAR_OF_TOKEN = re.compile(r"^var\((--[\w-]+)(?:\s*,[^)]*)?\)$")
COLOUR_FUNCTION = re.compile(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color-mix|color)\(", re.I)
HEX = re.compile(r"#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{4}|[0-9a-fA-F]{3})(?![\w-])")
COLOUR_ATTRS = {"fill", "stroke", "color", "stopColor", "floodColor", "lightingColor", "bgcolor", "bgColor"}
COLOUR_OK = {"currentColor", "currentcolor", "none", "transparent", "inherit", "initial", "unset", "context-fill"}
LENGTH = re.compile(r"(?<![\w.#-])-?\d*\.?\d+(?:px|rem|em|vh|vw|pt|ch|ex|cm|mm|in|vmin|vmax)\b")
_COLOUR_NAMES = (
    "aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue blueviolet "
    "brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk crimson cyan darkblue "
    "darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta darkolivegreen darkorange "
    "darkorchid darkred darksalmon darkseagreen darkslateblue darkslategray darkslategrey darkturquoise "
    "darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite forestgreen "
    "fuchsia gainsboro ghostwhite gold goldenrod gray green greenyellow grey honeydew hotpink indianred "
    "indigo ivory khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan "
    "lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen "
    "lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen magenta "
    "maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue "
    "mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin "
    "navajowhite navy oldlace olive olivedrab orange orangered orchid palegoldenrod palegreen "
    "paleturquoise palevioletred papayawhip peachpuff peru pink plum powderblue purple rebeccapurple red "
    "rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell sienna silver skyblue slateblue "
    "slategray slategrey snow springgreen steelblue tan teal thistle tomato turquoise violet wheat white "
    "whitesmoke yellow yellowgreen "
)
NAMED_COLOURS = set(_COLOUR_NAMES.split())
COLOUR_PROPERTIES = (
    "color|background|background-color|border|border-color|border-top-color|border-right-color|border-bottom-color|"
    "border-left-color|outline|outline-color|fill|stroke|caret-color|accent-color|text-decoration-color|"
    "column-rule-color|stop-color|flood-color|lighting-color"
)


STYLING_PACKAGES = (
    "styled-components",
    "@emotion/",
    "styled-jsx",
    "@stitches/",
    "@vanilla-extract/",
    "goober",
    "@linaria/",
    "aphrodite",
    "jss",
    "react-jss",
    "@mui/",
    "@chakra-ui/",
    "@mantine/",
    "antd",
    "react-bootstrap",
    "bootstrap",
)


def validate(instance: dict[str, Any]) -> None:
    where = f"{checklib.data_path(CAPABILITY)}: {instance['rule']}"
    if not isinstance(instance.get("theme"), str) or not instance["theme"]:
        raise checklib.DataError(
            f'{where}: `theme` names the token file. Fix: theme = "frontend/src/styles/theme.css".'
        )
    for key in ("shared_ui", "raw_elements", "sizes"):
        checklib.strings(instance.get(key), f"{where}: {key}")
    if not checklib.strings(instance.get("raw_elements"), "raw_elements"):
        raise checklib.DataError(
            f"{where}: `raw_elements` names the elements the shared components replace. Fix: set it."
        )


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    return [instance["theme"], *checklib.strings(instance.get("shared_ui"), "shared_ui")]


# --- classes ----------------------------------------------------------------------------------------------------


def class_problems(token: str, tokens: dict[str, set[str]]) -> list[str]:
    """What is wrong with one Tailwind class name, as short phrases (nothing if it is fine)."""
    variants, utility = uilib.split_variants(token)
    out: list[str] = []
    for v in variants:
        if RAW_VARIANT.match(v):
            out.append(f"the breakpoint `{v}:` is a raw size")
    if ARBITRARY_PROPERTY.match(utility):
        return [*out, f"`{token}` is an arbitrary CSS property"]
    m = ARBITRARY.match(utility)
    if m:
        value = m.group(2)
        ref = VAR_OF_TOKEN.match(value)
        if ref and ref.group(1)[2:] in known_names(tokens):
            return out
        return [*out, f"`{token}` is an arbitrary value"]
    m = ARBITRARY_VAR.match(utility)
    if m:
        if m.group(1)[2:] in known_names(tokens):
            return out
        return [*out, f"`{token}` refers to a variable theme.css doesn't define"]
    bare = utility.lstrip("!").removeprefix("-").removesuffix("!")
    opacity = r"(?:/[\w.]+)?"
    if re.fullmatch(rf"{COLOUR_UTILITIES}-(?:{PALETTE}){opacity}", bare):
        out.append(f"`{token}` is a colour of Tailwind's default palette, which theme.css switched off")
    elif m2 := re.fullmatch(r"text-(xs|sm|base|lg|xl|\d+xl)", bare):
        if m2.group(1) not in tokens["text"]:
            out.append(f"`{token}` is a text size theme.css doesn't define")
    elif m2 := re.fullmatch(rf"rounded{RADIUS_SIDES}-(xs|sm|md|lg|xl|\d+xl|full|none)", bare):
        if m2.group(1) != "none" and m2.group(1) not in tokens["radius"]:
            out.append(f"`{token}` is a corner radius theme.css doesn't define")
    elif (m2 := re.fullmatch(r"font-(sans|serif|mono)", bare)) and m2.group(1) not in tokens["font"]:
        out.append(f"`{token}` is a font theme.css doesn't define")
    return out


def known_names(tokens: dict[str, set[str]]) -> set[str]:
    names = {f"{group}-{name}" for group in ("color", "font", "text", "radius") for name in tokens[group]}
    return names | tokens["other"]


def is_class_like(token: str) -> bool:
    """Whether a word of a string could be a Tailwind class (so prose and selectors aren't read as classes)."""
    return bool(re.fullmatch(r"[\w!@\[\]():./%#,='\"&>*+~^$|-]+", token)) and not token.startswith(("http", "//"))


def string_problems(value: str, tokens: dict[str, set[str]]) -> list[str]:
    out: list[str] = []
    for word in value.split():
        if is_class_like(word) and ("[" in word or "-" in word or ":" in word):
            out += class_problems(word, tokens)
    return out


# --- colours in code ----------------------------------------------------------------------------------------------


def colour_in_text(value: str) -> str | None:
    """A raw colour written in a string that isn't a class list, or None."""
    text = value.strip()
    if HEX.fullmatch(text):
        return text
    if COLOUR_FUNCTION.search(text):
        return COLOUR_FUNCTION.search(text).group(0) + "...)"  # type: ignore[union-attr]
    if (":" in text or ";" in text) and (m := HEX.search(text)):
        return m.group(0)
    return None


# --- CSS --------------------------------------------------------------------------------------------------------------


def strip_css_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", lambda m: re.sub(r"[^\n]", " ", m.group(0)), text, flags=re.S)


AT_RULES = ("@media", "@container", "@supports", "@import", "@layer", "@custom-media", "@starting-style")


def css_problems(text: str, sizes: bool, tokens: dict[str, set[str]]) -> list[tuple[int, str]]:
    out: list[tuple[int, str]] = []
    code = re.sub(r"url\([^)]*\)", "url()", strip_css_comments(text))
    for n, line in enumerate(code.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("@theme") or re.match(r"@config\b", stripped):
            out.append((n, "defines tokens or a config outside theme.css"))
        if stripped.startswith(AT_RULES):
            # The at-rule's own condition (`(min-width: 40rem)`) is not a style; what follows its `{` is.
            line = line.split("{", 1)[1] if "{" in line else ""
        if HEX.search(line) or COLOUR_FUNCTION.search(line):
            out.append((n, "a raw colour"))
        # A colour property, or a variable of the page's own (`--brand: tomato`), set to a named colour.
        for m in re.finditer(rf"(?:^|[{{;\s])(?:{COLOUR_PROPERTIES}|--[\w-]+)\s*:\s*([^;}}]+)", line):
            value = re.sub(r"var\([^)]*\)", "", m.group(1)).lower()
            if any(w in NAMED_COLOURS for w in re.findall(r"[a-z]+", value)):
                out.append((n, "a named colour"))
                break
        fam = re.search(r"font-family\s*:\s*([^;}]+)", line)
        if fam and not re.match(r"\s*(var\(--font-[\w-]+\)|inherit|initial|unset|revert)\s*$", fam.group(1)):
            out.append((n, "a font family that isn't a --font token"))
        if sizes and LENGTH.search(re.sub(r"var\([^)]*\)", "", line)) and ":" in line:
            out.append((n, "a raw length"))
        for apply in re.findall(r"@apply\s+([^;}]+)", line):
            for word in apply.split():
                out += [(n, p) for p in class_problems(word, tokens)]
    return out


# --- the check -------------------------------------------------------------------------------------------------------


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    for instance in instances:
        validate(instance)
    # A changed token file can change what every class means, so everything is read again.
    wide = files is None or any(f == i["theme"] for i in instances for f in files)
    universe = checklib.checked(checklib.all_files(root) if wide else files or [])
    found: list[Violation] = []
    for instance in instances:
        found += one(instance, universe, root, wide)
    return found


def one(instance: dict[str, Any], universe: list[str], root: Path, whole: bool) -> list[Violation]:
    found: list[Violation] = []

    def add(path: str, line: int | None, what: str, fix: str | None = None) -> None:
        found.append(Violation(instance["rule"], path, line, f"{instance['message']}: {what}", fix or instance["fix"]))

    theme = instance["theme"]
    theme_text = (root / theme).read_text(encoding="utf-8", errors="replace") if (root / theme).is_file() else ""
    tokens = uilib.theme_tokens(theme_text)
    if not theme_text:
        add(theme, None, "the token file is missing", "restore frontend/src/styles/theme.css from git")
    elif whole or theme in universe:
        code = strip_css_comments(theme_text)
        for wipe in WIPE:
            if not re.search(rf"{re.escape(wipe)}\s*:\s*initial\s*;", code):
                add(
                    theme,
                    1,
                    f"`{wipe}: initial;` is gone, so Tailwind's default values are back",
                    f"put `{wipe}: initial;` back in @theme, then name the tokens",
                )
        for group in ("color", "font", "text", "radius"):
            if not tokens[group]:
                add(theme, 1, f"no --{group}-* token is defined", f"define the --{group}-* tokens the product uses")
    allowed_elements = checklib.strings(instance.get("shared_ui"), "shared_ui")
    raw = set(checklib.strings(instance.get("raw_elements"), "raw_elements"))
    sizes_files = checklib.strings(instance.get("sizes"), "sizes")

    code_files = [f for f in uilib.ui_files(universe) if (root / f).is_file()]
    for rel, fact in uilib.facts(root, code_files).items():
        elements_ok = checklib.matches(rel, allowed_elements)
        for imp in fact["imports"]:
            if imp["source"] in STYLING_PACKAGES or imp["source"].startswith(STYLING_PACKAGES):
                add(
                    rel,
                    imp["line"],
                    f"`{imp['source']}` is a second way to style the page",
                    "style with the token classes and the components in src/shared/ui; one design system, not two",
                )
        for s in fact["strings"]:
            for problem in string_problems(s["value"], tokens):
                add(
                    rel,
                    s["line"],
                    problem,
                    "use a token class (bg-accent, p-4, text-lg, rounded-md), "
                    "or add the token to src/styles/theme.css with the owner's decision",
                )
            colour = colour_in_text(s["value"]) if not is_class_list(s["value"]) else None
            if colour:
                add(
                    rel,
                    s["line"],
                    f"the raw colour `{colour}`",
                    "use a colour token (text-ink, bg-surface), or add one to src/styles/theme.css",
                )
        for el in fact["jsx"]:
            name, attrs = el["name"], el["attrs"]
            if "style" in attrs:
                add(
                    rel,
                    el["line"],
                    f"`<{name} style=...>` styles it inline",
                    "use token classes; the style prop skips the design tokens",
                )
            if name == "style":
                add(
                    rel, el["line"], "a `<style>` element", "put styles in src/styles as token classes, not in the page"
                )
            if "dangerouslySetInnerHTML" in attrs:
                add(
                    rel,
                    el["line"],
                    f"`<{name} dangerouslySetInnerHTML>` writes markup that skips the shared components",
                    "render components, not an HTML string",
                )
            if name in raw and not elements_ok:
                add(
                    rel,
                    el["line"],
                    f"a raw `<{name}>` outside src/shared/ui",
                    "use the shared component (Button, Input with Field, Select, Table) from src/shared/ui, "
                    "or add it there",
                )
            for attr in COLOUR_ATTRS & set(attrs):
                a = attrs[attr]
                if a["kind"] == "str" and a["value"] not in COLOUR_OK and not a["value"].startswith("var(--"):
                    add(
                        rel,
                        el["line"],
                        f'`{attr}="{a["value"]}"` is a raw colour',
                        "use currentColor with a text-* token class, or a colour token",
                    )
        for call in fact["calls"]:
            if call["name"] in ("createElement", "jsx", "jsxs", "h") and call["arg0"] in raw and not elements_ok:
                add(
                    rel,
                    call["line"],
                    f"a raw `{call['arg0']}` made with {call['name']}() outside src/shared/ui",
                    "use the shared component from src/shared/ui",
                )
            if call["name"] == "insertAdjacentHTML":
                add(
                    rel,
                    call["line"],
                    "`insertAdjacentHTML` writes markup that skips the shared components",
                    "render components, not an HTML string",
                )
        for member in ("innerHTML", "outerHTML", "style"):
            if member in fact["members"]:
                add(
                    rel,
                    fact["members"][member],
                    f"`.{member}` is used to change the page outside the shared components and tokens",
                    "use token classes and components; the browser's own style and markup writes "
                    "skip the design tokens",
                )

    for rel in universe:
        if rel.startswith("frontend/") and rel.endswith(".css") and rel != theme and (root / rel).is_file():
            text = (root / rel).read_text(encoding="utf-8", errors="replace")
            for line, what in css_problems(text, not checklib.matches(rel, sizes_files), tokens):
                add(
                    rel,
                    line,
                    what,
                    "use var(--color-…), var(--font-…) or a token class, and define new ones in src/styles/theme.css",
                )
        elif (
            rel.endswith("tailwind.config.js")
            or rel.endswith("tailwind.config.ts")
            or rel.endswith("tailwind.config.mjs")
        ):
            add(
                rel,
                None,
                "a Tailwind config file; tokens live in src/styles/theme.css",
                "delete it and put the tokens in theme.css",
            )
        elif rel == "frontend/index.html" and (root / rel).is_file():
            html = (root / rel).read_text(encoding="utf-8", errors="replace")
            if re.search(r"<style\b|\sstyle\s*=", html):
                n = html[: re.search(r"<style\b|\sstyle\s*=", html).start()].count("\n") + 1  # type: ignore[union-attr]
                add(rel, n, "inline styles in index.html", "put styles in src/styles as token classes")
    return found


def is_class_list(value: str) -> bool:
    """Whether a string reads as a list of class names rather than as CSS: no `:` followed by a space."""
    return bool(value.strip()) and not re.search(r":\s|;", value) and not COLOUR_FUNCTION.search(value)


# --- the planted examples ----------------------------------------------------------------------------------------

EXAMPLES = {
    "class.tsx": 'export const Planted = () => <div className="p-[13px] bg-[#fff]">planted</div>;\n',
    "style.tsx": 'export const Planted = () => <div style={{ color: "red" }}>planted</div>;\n',
    "button.tsx": "export const Planted = () => <button>planted</button>;\n",
    "palette.tsx": 'export const Planted = () => <p className="text-3xl text-red-500">planted</p>;\n',
    "colour.css": ".planted {\n  color: #123456;\n  font-family: Georgia, serif;\n}\n",
}


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """One file for each way round the tokens: an arbitrary value, the style prop, a raw button, a default
    palette class, and a raw colour and font in CSS."""
    validate(instance)
    tag = f"planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    return {f"frontend/src/features/{tag}/{name}": text for name, text in EXAMPLES.items()}

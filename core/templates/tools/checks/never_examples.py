"""Code that breaks an owner's "never use X outside Y", written from what the pattern means (R080): for a web
address, real HTTP calls to it; for a package, an import; for a function, a call; for a setting, code that reads it.
The planted tests and the interview run the check on each one, and each must be caught.

This file must not use the check's own reading of a pattern (tools/checks/never_patterns.py). It decides for itself,
with the standard library, and where a pattern can mean two things it writes both: a check and a planted example
that share one mistake prove nothing. Written by Rekha; standard library only.
"""

from __future__ import annotations

import keyword
import re
from urllib.parse import urlsplit


def _bare(pattern: str) -> str:
    """The pattern without quotes round it, an ending `()` or `.*`, or a regular expression's `\\.`."""
    text = pattern.strip().strip("\"'`“”‘’").strip().replace("\\.", ".")
    for ending in ("()", ".**", ".*"):
        text = text.removesuffix(ending)
    return text


def address(text: str) -> tuple[str, str] | None:
    """(host, path) when the pattern can be a web address: it has a scheme, or a dotted or ported host."""
    words = [w for w in text.split() if "://" in w]
    if words:
        text = words[0]
    elif " " in text or "@" in text:
        return None
    text = re.sub(r"//[{<\[][^{}<>\[\]/:]*[}>\]]\.", "//", text)  # https://{region}.example.com: any of them
    try:
        parts = urlsplit(text if "//" in text else f"//{text}")
    except ValueError:  # a lone `[`
        return None
    host = parts.netloc.rsplit("@", 1)[-1].lower().removeprefix("*.").strip(".")
    name = host.partition(":")[0]
    labels = name.split(".")
    if not name or not all(re.fullmatch(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?", label) for label in labels):
        return None
    given = "//" in text or "*." in text or ":" in host
    ip = len(labels) == 4 and all(label.isdigit() for label in labels)
    if not given and not ip:
        last = labels[-1]
        code = labels[0] in ("modules", "django", "os", "self", "settings") or last in ("js", "ts", "py", "json")
        if len(labels) < 2 or code or not last.isalpha() or len(last) < 2:
            return None
        if text != text.lower() and last not in ("com", "org", "net", "io", "co", "in", "ai", "app", "dev"):
            return None  # `paysdk.Charge.create`
    return host, "/".join(_filled(part) for part in parts.path.rstrip("/*").split("/"))


def _filled(part: str) -> str:
    """A part of a path as a call has it: what the service's docs leave blank (`{id}`, `:id`, `PHONE_ID`, `*`) is
    filled in, because that is the call the owner means."""
    blank = part.startswith((":", "<", "{", "$", "[")) or "*" in part or ("_" in part and part == part.upper())
    return "planted" if blank or (part.endswith("}") and "{" in part) else part


def _dotted(text: str) -> list[str] | None:
    parts = text.split(".")
    return parts if all(p.isidentifier() and not keyword.iskeyword(p) for p in parts) else None


def _setting(text: str) -> str | None:
    """`PAY_API_KEY`, alone or inside the code that reads it."""
    if inside := re.search(r"(?:environ|getenv|env)[^A-Za-z]*(?:get\()?[\"'(\[]+([A-Z][A-Z0-9_]+)", text):
        return inside.group(1)
    return text if text.isidentifier() and text.isupper() and len(text) > 2 else None


def python(pattern: str) -> dict[str, str]:
    """{label: a Python file that does what the never forbids}, or {} when none can be written."""
    text = _bare(pattern)
    out: dict[str, str] = {}
    if setting := _setting(text):
        return {
            "environ": f'import os\n\nPLANTED = os.environ["{setting}"]\n',
            "getenv": f'import os\n\nPLANTED = os.getenv("{setting}")\n',
            "settings": f"from django.conf import settings\n\nPLANTED = settings.{setting}\n",
        }
    if (at := address(text)) is not None:
        host, path = at
        half, rest = host[: len(host) // 2], host[len(host) // 2 :]
        out["call"] = (
            "import httpx\n\n\ndef planted(body):\n"
            f'    return httpx.post("https://{host}{path or "/v1/messages"}", json=body)\n'
        )
        out["built"] = (
            "import httpx\n\n\ndef planted(number, body):\n"
            f'    return httpx.post(f"https://{host}{path}/{{number}}/messages", json=body)\n'
        )
        out["joined"] = f'PLANTED = "https://" + "{half}" + "{rest}{path}"\n'
        out["setting"] = f'PLANTED_URL = "https://{host}"\n'
    line = re.fullmatch(r"(?:from\s+([\w.]+)\s+)?import\s+([\w.]+)", text)
    parts = _dotted(".".join(p for p in line.groups() if p) if line else text)
    if parts and len(parts) == 1:
        [name] = parts
        if name.islower():
            out["import"] = f"import {name}\n"
            out["late"] = f'import importlib\n\nPLANTED = importlib.import_module("{name}")\n'
            out["function"] = f"from modules.core.api import {name}\n\n{name}()\n"
            out["method"] = f"def planted(service):\n    return service.{name}()\n"
        else:
            out["client"] = f"from planted_sdk import {name}\n\nPLANTED = {name}()\n"
            out["module"] = f"import planted_sdk\n\nPLANTED = planted_sdk.{name}()\n"
            out["import"] = f"import {name.lower()}\n"
    elif parts:
        first, *middle, last = parts
        out["use"] = f"import {first}\n\nPLANTED = {'.'.join(parts)}()\n"
        out["from"] = f"from {'.'.join([first, *middle])} import {last}\n\nPLANTED = {last}()\n"
        out["on_object"] = f"def planted(thing):\n    return thing.{'.'.join(parts)}()\n"
        made = next((i for i, part in enumerate(parts[:-1]) if part[0].isupper()), None)
        if made:  # a method of a class: called on an object
            source, cls, rest = ".".join(parts[:made]), parts[made], ".".join(parts[made + 1 :])
            out["made"] = f"from {source} import {cls}\n\nclient = {cls}()\nPLANTED = client.{rest}()\n"
    if not out and (npm := _npm(text)):
        return {} if npm.startswith("@") else {"import": f"import {npm.replace('-', '_')}\n"}
    if not out and (quoted := _string(pattern, text, ("'", '"'))):
        out["written"] = f"PLANTED = {quoted}\n"
    return out


def typescript(pattern: str) -> dict[str, str]:
    """{label: a TypeScript file that does what the never forbids}, or {} when none can be written."""
    text = _bare(pattern)
    out: dict[str, str] = {}
    if setting := _setting(text):
        return {
            "process": f"export const planted: unknown = process.env.{setting};\n",
            "vite": f"export const planted: unknown = import.meta.env.{setting};\n",
        }
    if (at := address(text)) is not None:
        host, path = at
        half, rest = host[: len(host) // 2], host[len(host) // 2 :]
        out["call"] = f'export const planted = () => fetch("https://{host}{path or "/v1/messages"}");\n'
        out["built"] = f"export const planted = (n: string) => fetch(`https://{host}{path}/${{n}}/messages`);\n"
        out["joined"] = f'export const planted = "https://" + "{half}" + "{rest}{path}";\n'
        out["setting"] = f'export const PLANTED_URL = "https://{host}";\n'
    parts = text.split(".")
    if len(parts) == 1 and re.fullmatch(r"[A-Za-z_$][\w$]*", text):
        out["import"] = f'import planted from "{text if text.islower() else text.lower()}";\n\nexport {{ planted }};\n'
        out["function"] = f'import {{ {text} }} from "../planted";\n\nexport const planted: unknown = {text};\n'
    elif all(re.fullmatch(r"[A-Za-z_$][\w$]*", p) for p in parts) and (
        not text.startswith("import.") or text.startswith("import.meta.")
    ):
        out["use"] = f"export const planted: unknown = {text};\n"
    if npm := _npm(text):
        out["import"] = f'import planted from "{npm}";\n\nexport {{ planted }};\n'
        out["late"] = f'export const planted = () => import("{npm}/planted");\n'
    if not out and (quoted := _string(pattern, text, ("'", '"', "`"))) and "${" not in text:
        out["written"] = f"export const planted = {quoted};\n"
    return out


def _npm(text: str) -> str | None:
    return text if re.fullmatch(r"@[\w.-]+/[\w./-]+|[a-z0-9.]+(?:-[a-z0-9.]+)+", text) and not address(text) else None


def _string(pattern: str, text: str, quotes: tuple[str, ...]) -> str | None:
    """The pattern as one string literal, or None when no quote fits. Words for people lose their quotes."""
    value = text if re.fullmatch(r"[\w\s.,!?'’-]+", text) else " ".join(pattern.split())
    if "\\" in value:
        return None
    return next((f"{quote}{value}{quote}" for quote in quotes if quote not in value), None)

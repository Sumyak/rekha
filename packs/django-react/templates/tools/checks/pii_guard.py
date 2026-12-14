"""The pii-guard check: no personal data in logs, fixtures or prompts (section 05: R-PII and the owner's
"never log or send personal data" rules).

Two scans, by the instance's `places`:
- `fixtures` and `prompts`: the text of test files, fixtures, seed data, prompts, eval cases and research
  notes is searched for real-looking values of each `kinds` entry: `email`, `phone`, `id-number`, `card`.
  Made-up values pass: email on example.com, .org or .net (or under them), or on a domain ending in
  .test, .example, .invalid or .localhost; phone numbers holding 555; card numbers on the
  providers' published test lists. The value found is never printed, only its kind and line.
- `logs` and `prompts`: backend code (tests and seed data aside) is read for a personal field (`fields`:
  `user.email`, `phone_number`, `data["address"]` ...) reaching a log call or print, an exception's
  message (it ends up in the logs), or, for `prompts`, a call into modules.ai.api. A field passed
  through a function named like mask, redact or hash is taken as masked.
`texts` are the owner's own words to keep out (matched literally, case ignored) in the same places.

At run time modules/core/logging.py masks email addresses and phone numbers in every log line; this
check keeps them out of the code and the data in the first place.

The [[instance]] in tools/checks/pii_guard.toml: `places`, `kinds`, `fields`, `texts`, and the globs
`logs`, `fixtures`, `prompts` each place reads; `message`, `fix`. Written by Rekha; standard library only.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import checklib
from report import Violation

CAPABILITY = "pii-guard"
PLACES = ("logs", "fixtures", "prompts")
KINDS = ("email", "phone", "id-number", "card")
NOT_CODE = ("**/tests/**", "**/test_*.py", "**/conftest.py", "backend/seed.py")
MAX_BYTES = 2_000_000

# --- values ------------------------------------------------------------------------------------------------

EMAIL = re.compile(
    r"(?<![\w.%+-])[A-Za-z0-9][A-Za-z0-9._%+-]*@((?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,})(?![\w-])"
)
RESERVED_DOMAINS = ("example.com", "example.org", "example.net")
RESERVED_ENDINGS = (".test", ".example", ".invalid", ".localhost")
FILE_ENDINGS = {
    "png", "jpg", "jpeg", "gif", "svg", "webp", "ico", "js", "mjs", "cjs", "ts", "tsx", "jsx", "py", "css",
    "json", "md", "html", "map", "txt", "toml", "yaml", "yml", "lock", "woff", "woff2",
}  # fmt: skip
# +44 20 7946 0958, +919876543210
PHONE_INTL = re.compile(r"(?<![\w+])\+\d[\d ().-]{6,20}\d(?![\w])")
# (415) 867-5309, 415-867-5309, 98765 43210, 020 7946 0958: two or three groups of digits.
PHONE_GROUPED = re.compile(
    r"(?<![\w.+-])(?<!\d )(?:\(\d{2,5}\)[ .-]?|\d{2,5}[ .-])\d{2,5}(?:[ .-]\d{2,5})?(?![\w.-])(?![ ]\d)"
)
# phone: "9876543210", "mobile_no": '07700900123'
PHONE_KEYED = re.compile(
    r"(?i)\b(?:phone|mobile|tel|telephone|whatsapp|msisdn|cell)(?:_?(?:number|no|num))?"
    r"[\"']?\s*[:=]\s*[\"']?(\+?\d[\d ().-]{5,}\d)"
)
SSN = re.compile(r"(?<![\w-])(\d{3})-(\d{2})-(\d{4})(?![\w-])")
TWELVE = re.compile(r"(?<![\w-])(?<!\d )\d{4} \d{4} \d{4}(?![\w-])(?! \d)")
ID_KEYED = re.compile(
    r"(?i)\b(?:ssn|national_id|id_number|passport(?:_number|_no)?|tax_id|aadhaar|pan_number)[\"']?\s*[:=]\s*[\"']([A-Za-z0-9-]{6,})[\"']"
)
CARD = re.compile(r"(?<![\w-])(?:\d[ -]?){12,18}\d(?![\w-])")
# The card providers' published test numbers (Stripe, Adyen, Braintree, PayPal).
TEST_CARDS = {
    "4242424242424242", "4000056655665556", "5555555555554444", "2223003122003222", "5200828282828210",
    "5105105105105100", "378282246310005", "371449635398431", "6011111111111117", "6011000990139424",
    "3056930009020004", "36227206271667", "3566002020360505", "6200000000000005", "4111111111111111",
    "4012888888881881", "4000000000000002", "4000000000009995", "4000000000000077", "5454545454545454",
    "4444333322221111", "4917610000000000", "4988438843884305", "4400000000000008", "4000000000003220",
}  # fmt: skip


def digits(text: str) -> str:
    return re.sub(r"\D", "", text)


def _email_ok(domain: str) -> bool:
    domain = domain.lower()
    if domain.rsplit(".", 1)[-1] in FILE_ENDINGS:
        return True  # logo@2x.png: a file name, not an address
    if any(domain == d or domain.endswith("." + d) for d in RESERVED_DOMAINS):
        return True
    return domain.endswith(RESERVED_ENDINGS)


def _phone_ok(number: str) -> bool:
    return "555" in digits(number)


def luhn(number: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(number)):
        d = int(ch)
        if i % 2:
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def _card_brand(number: str) -> bool:
    """Visa, Mastercard, Amex, Discover, Diners, JCB or UnionPay by its first digits (so a long id or a
    timestamp isn't taken for a card)."""
    two, four = int(number[:2]), int(number[:4])
    return (
        number[0] == "4"
        or 51 <= two <= 55
        or 2221 <= four <= 2720
        or two in (34, 37, 36, 38, 62, 65)
        or number.startswith(("6011", "300", "301", "302", "303", "304", "305"))
        or 3528 <= four <= 3589
    )


def values(text: str, kinds: list[str]) -> Iterator[tuple[int, str]]:
    """(offset, what) for each real-looking personal value in `text`, one per place. `what` never holds
    the value."""
    seen: set[int] = set()

    def new(offset: int) -> bool:
        if offset in seen:
            return False
        seen.add(offset)
        return True

    if "email" in kinds:
        for m in EMAIL.finditer(text):
            if not _email_ok(m.group(1)):
                yield m.start(), f"a real-looking email address (on {m.group(1).lower()})"
    if "id-number" in kinds:
        for m in SSN.finditer(text):
            area, group, serial = m.groups()
            if not (area in ("000", "666") or area >= "900" or group == "00" or serial == "0000") and new(m.start()):
                yield m.start(), "a real-looking national id number"
        for m in TWELVE.finditer(text):
            if m.group(0)[0] not in "01" and new(m.start()):
                yield m.start(), "a real-looking national id number"
        for m in ID_KEYED.finditer(text):
            value = m.group(1).upper()
            real = len(set(value)) > 2 and not any(w in value for w in ("TEST", "EXAMPLE", "FAKE", "000000"))
            if real and new(m.start(1)):
                yield m.start(1), "a real-looking id number"
    if "card" in kinds:
        for m in CARD.finditer(text):
            number = digits(m.group(0))
            card = 13 <= len(number) <= 19 and number not in TEST_CARDS and _card_brand(number) and luhn(number)
            if card and new(m.start()):
                yield m.start(), "a real-looking card number"
    if "phone" in kinds:
        for pattern, low, high in ((PHONE_INTL, 8, 15), (PHONE_GROUPED, 9, 13)):
            for m in pattern.finditer(text):
                if SSN.fullmatch(m.group(0)) or TWELVE.fullmatch(m.group(0)):
                    continue  # an id number's shape: judged as one when ids are looked for
                n = len(digits(m.group(0)))
                if low <= n <= high and not _phone_ok(m.group(0)) and new(m.start()):
                    yield m.start(), "a real-looking phone number"
        for m in PHONE_KEYED.finditer(text):
            if len(digits(m.group(1))) >= 7 and not _phone_ok(m.group(1)) and new(m.start(1)):
                yield m.start(1), "a real-looking phone number"


def words(text: str, texts: list[str]) -> Iterator[tuple[int, str]]:
    lowered = text.lower()
    for word in texts:
        start = lowered.find(word.lower())
        while start != -1:
            yield start, f"`{word}`, which the owner's rule keeps out"
            start = lowered.find(word.lower(), start + 1)


def line_of(text: str, offset: int) -> int:
    return text.count("\n", 0, offset) + 1


# --- code ----------------------------------------------------------------------------------------------------

MASKED = re.compile(r"(?i)mask|redact|hash|anonymi[sz]e|^len$|^bool$|^count$")
LOG_OPTIONS = {"exc_info", "stack_info", "stacklevel"}


def _is_field(name: str, fields: list[str]) -> str | None:
    name = name.lower()
    for field in fields:
        for form in (field, field + "s"):
            if name == form or name.endswith("_" + form):
                return field
    return None


def _callee(call: ast.Call) -> str:
    func = call.func
    return func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""


def personal(node: ast.AST, fields: list[str]) -> str | None:
    """The first personal field named inside `node`, or None. Calls to a masking function, and the names
    of called functions, don't count."""
    if isinstance(node, ast.Call):
        callee = _callee(node)
        if MASKED.search(callee):
            return None
        if callee.startswith("get_") and (found := _is_field(callee.removeprefix("get_"), fields)):
            return found  # user.get_full_name()
        if callee == "getattr" and len(node.args) > 1:
            name = node.args[1]
            if (
                isinstance(name, ast.Constant)
                and isinstance(name.value, str)
                and (found := _is_field(name.value, fields))
            ):
                return found  # getattr(user, "email")
        parts: list[ast.AST] = [*node.args, *(k.value for k in node.keywords)]
        if isinstance(node.func, ast.Attribute):
            parts.append(node.func.value)  # user.email.lower(): the email is still there
        for k in node.keywords:
            if k.arg and (found := _is_field(k.arg, fields)):
                return found  # "{email}".format(email=...)
        for part in parts:
            if found := personal(part, fields):
                return found
        return None
    if isinstance(node, ast.Name) and (found := _is_field(node.id, fields)):
        return found
    if isinstance(node, ast.Attribute) and (found := _is_field(node.attr, fields)):
        return found
    key = node.slice if isinstance(node, ast.Subscript) else None
    if isinstance(key, ast.Constant) and isinstance(key.value, str) and (found := _is_field(key.value, fields)):
        return found
    if isinstance(node, ast.Dict):
        for key in node.keys:
            if isinstance(key, ast.Constant) and isinstance(key.value, str) and (found := _is_field(key.value, fields)):
                return found
    for child in ast.iter_child_nodes(node):
        if found := personal(child, fields):
            return found
    return None


def _strings(node: ast.AST) -> Iterator[str]:
    for child in ast.walk(node):
        if isinstance(child, ast.Constant) and isinstance(child.value, str):
            yield child.value


def _ai_names(tree: ast.Module) -> tuple[set[str], set[str]]:
    """(names bound to modules.ai.api, names bound to its functions)."""
    modules: set[str] = set()
    functions: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.level == 0:
            for alias in node.names:
                if node.module == "modules.ai" and alias.name == "api":
                    modules.add(alias.asname or "api")
                elif node.module == "modules.ai.api":
                    functions.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name == "modules.ai.api":
                    modules.add(alias.asname or "modules")
    return modules, functions


def _calls_ai(call: ast.Call, modules: set[str], functions: set[str]) -> bool:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id in functions
    if isinstance(func, ast.Attribute):
        base = func.value
        while isinstance(base, ast.Attribute):
            base = base.value
        return isinstance(base, ast.Name) and base.id in modules
    return False


def code_problems(text: str, places: list[str], fields: list[str], kinds: list[str], texts: list[str]):
    """(line, what) for personal data reaching a log line, an error message or a prompt."""
    tree = checklib.parse(text)
    if tree is None:
        return []
    sinks: list[tuple[ast.Call, list[ast.expr], str]] = []
    if "logs" in places:
        logged = {id(c.node) for c in checklib.log_calls(tree)}
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and (id(node) in logged or _callee(node) == "print"):
                sinks.append(
                    (node, [*node.args, *(k.value for k in node.keywords if k.arg not in LOG_OPTIONS)], "a log line")
                )
            elif isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                sinks.append((node.exc, [*node.exc.args, *(k.value for k in node.exc.keywords)], "an error message"))
    if "prompts" in places:
        modules, functions = _ai_names(tree)
        if modules or functions:
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and _calls_ai(node, modules, functions):
                    parts = [*node.args, *(k.value for k in node.keywords)]
                    sinks.append((node, parts, "a prompt (modules.ai.api)"))
    out: list[tuple[int, str]] = []
    for call, parts, where in sinks:
        named = [k.arg for k in call.keywords if k.arg and k.arg not in LOG_OPTIONS]
        found = next((f for name in named if (f := _is_field(name, fields))), None)
        found = found or next((f for part in parts if (f := personal(part, fields))), None)
        if found:
            out.append((call.lineno, f"the personal field `{found}` goes into {where}"))
            continue
        for part in parts:
            hit = next((h for value in _strings(part) for h in [*values(value, kinds), *words(value, texts)]), None)
            if hit:
                out.append((call.lineno, f"{hit[1]} is written into {where}"))
                break
    return out


# --- the check -----------------------------------------------------------------------------------------------


def globs(instance: dict[str, Any]) -> dict[str, list[str]]:
    """What each scan reads: `code` (for logs and prompts), `fixtures`, `prompts` (the prompt files)."""
    places = checklib.strings(instance.get("places"), "places")
    wanted = {
        "code": "logs" in places or "prompts" in places,
        "fixtures": "fixtures" in places,
        "prompts": "prompts" in places,
    }
    return {key: checklib.strings(instance.get(key), key) for key, on in wanted.items() if on}


def validate(instance: dict[str, Any]) -> None:
    where = f"{checklib.data_path(CAPABILITY)}: {instance['rule']}"
    places = checklib.strings(instance.get("places"), f"{where}: places")
    if not places or set(places) - set(PLACES):
        raise checklib.DataError(f"{where}: `places` lists some of {', '.join(PLACES)}. Fix: correct it.")
    kinds = checklib.strings(instance.get("kinds"), f"{where}: kinds")
    if set(kinds) - set(KINDS):
        raise checklib.DataError(f"{where}: `kinds` lists some of {', '.join(KINDS)}. Fix: correct it.")
    fields = checklib.strings(instance.get("fields"), f"{where}: fields")
    texts = checklib.strings(instance.get("texts"), f"{where}: texts")
    if not (kinds or fields or texts):
        raise checklib.DataError(f"{where}: give `kinds`, `fields` or `texts`, or nothing is looked for. Fix: add one.")
    for key, patterns in globs(instance).items():
        if not patterns:
            raise checklib.DataError(f"{where}: `{key}` names the files it reads (globs). Fix: add them.")


def targets(instance: dict[str, Any]) -> list[str]:
    validate(instance)
    return [g for patterns in globs(instance).values() for g in patterns]


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path = checklib.ROOT) -> list[Violation]:
    found: list[Violation] = []
    universe = checklib.checked(files if files is not None else checklib.all_files(root))
    for instance in instances:
        validate(instance)
        places = checklib.strings(instance["places"], "places")
        kinds = checklib.strings(instance.get("kinds"), "kinds")
        fields = [f.lower() for f in checklib.strings(instance.get("fields"), "fields")]
        texts = checklib.strings(instance.get("texts"), "texts")
        read = globs(instance)
        data_globs = read.get("fixtures", []) + read.get("prompts", [])
        code_globs = read.get("code", [])
        for rel in universe:
            as_data = checklib.matches(rel, data_globs)
            as_code = rel.endswith(".py") and checklib.matches(rel, code_globs) and not checklib.matches(rel, NOT_CODE)
            path = root / rel
            if not (as_data or as_code) or not path.is_file() or path.stat().st_size > MAX_BYTES:
                continue
            raw = path.read_bytes()
            if b"\0" in raw:
                continue
            text = raw.decode("utf-8", errors="replace")
            if as_data:
                hits = sorted({(line_of(text, o), what) for o, what in [*values(text, kinds), *words(text, texts)]})
                for line, what in hits:
                    found.append(
                        Violation(
                            instance["rule"],
                            rel,
                            line,
                            f"{instance['message']}: {what}",
                            "use made-up values: email on example.com or a .test domain, phone numbers with 555, "
                            "the card providers' test numbers; never copy real records into tests, fixtures or prompts",
                        )
                    )
            if as_code:
                for line, what in sorted(set(code_problems(text, places, fields, kinds, texts))):
                    found.append(
                        Violation(instance["rule"], rel, line, f"{instance['message']}: {what}", instance["fix"])
                    )
    return found


# --- the planted example -------------------------------------------------------------------------------------


def _made_up(kind: str) -> str:
    """A made-up value this check takes for real (none of these is anyone's)."""
    if kind == "email":
        return "shop.buyer@gmail.com"
    if kind == "phone":
        return "+44 7700 900123"  # the UK's range set aside for drama: no one has it
    if kind == "id-number":
        return "123-45-6789"
    body = "492900000000000"  # a card number made up here, with its check digit
    check_digit = next(d for d in "0123456789" if luhn(body + d))
    number = body + check_digit
    return " ".join(number[i : i + 4] for i in range(0, 16, 4))


def planted(instance: dict[str, Any], n: int, root: Path = checklib.ROOT) -> dict[str, str]:
    """For each place: a personal field logged (and put in an error, and sent to the AI module), and a
    real-looking value in a test file and a prompt."""
    validate(instance)
    tag = f"_planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    places = checklib.strings(instance["places"], "places")
    kinds = checklib.strings(instance.get("kinds"), "kinds")
    fields = checklib.strings(instance.get("fields"), "fields")
    texts = checklib.strings(instance.get("texts"), "texts")
    value = _made_up(kinds[0]) if kinds else texts[0] if texts else None
    files: dict[str, str] = {}

    def code(field: str | None, sink: str) -> str:
        if field is not None:
            return f"user.{field}" if sink != "format" else f'f"... {{user.{field}}}"'
        return repr(f"sent to {value}")

    if "logs" in places:
        logged = code(fields[0] if fields else None, "plain")
        files[f"backend/modules/core/{tag}_log.py"] = (
            "import logging\n\nlogger = logging.getLogger(__name__)\n\n\n"
            f'def planted(user):\n    logger.info("planted %s", {logged})\n'
        )
        raised = code(fields[0] if fields else None, "format")
        files[f"backend/modules/core/{tag}_error.py"] = f"def planted(user):\n    raise ValueError({raised})\n"
    if "fixtures" in places and value is not None:
        files[f"backend/modules/core/tests/{tag}_fixture.py"] = f"PLANTED = {value!r}\n"
    if "prompts" in places:
        if value is not None:
            folder = static_folder(checklib.strings(instance["prompts"], "prompts"))
            files[f"{folder}/{tag}/v1.md"] = f"Write to the buyer at {value} about the order.\n"
        if fields and (root / "backend/modules/ai/api.py").is_file():
            files[f"backend/modules/ai/{tag}_prompt.py"] = (
                f'from modules.ai import api\n\n\ndef planted(user):\n    return api.run("planted", user.{fields[0]})\n'
            )
    read = globs(instance)
    for path in files:
        is_code = path.endswith(".py") and not checklib.matches(path, NOT_CODE)
        where = read.get("code", []) if is_code else read.get("fixtures", []) + read.get("prompts", [])
        if not checklib.matches(path, where):
            raise checklib.DataError(
                f"{instance['rule']}: the planted example {path} is outside the places the rule reads. "
                "Fix: let the instance's globs cover backend/ and its tests."
            )
    if not files:
        raise checklib.DataError(f"{instance['rule']}: there is nothing to plant. Fix: give the rule kinds or fields.")
    return files


def static_folder(globs: list[str]) -> str:
    """The first prompt glob's fixed folder: `backend/modules/ai/prompts/**` -> `backend/modules/ai/prompts`."""
    for pattern in globs:
        prefix = checklib.static_prefix(pattern)
        if prefix and "*" in pattern:
            return prefix
    raise checklib.DataError(
        "pii-guard: no prompt folder to plant in. Fix: list one in `prompts`, like `backend/modules/ai/prompts/**`."
    )

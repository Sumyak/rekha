"""The pii-guard check: no personal data in logs, fixtures or prompts (section 05: R-PII and the owner's
"never log or send personal data" rules).

Two scans, by the instance's `places`:
- `fixtures` and `prompts`: the text of test files, fixtures, seed data, prompts, eval cases and research
  notes is searched for real-looking values of each `kinds` entry: `email`, `phone`, `id-number`, `card`.
  Made-up values pass: email on example.com, .org or .net (or under them), or on a domain ending in
  .test, .example, .invalid or .localhost; phone numbers holding 555 (the US), made of one digit
  repeated after the country code (+91 99999 99999), or in the UK's ranges for drama (07700 900xxx,
  020 7946 0xxx, 01632 960xxx); card numbers on the providers' published test lists. The value found
  is never printed, only its kind and line.
- `logs` and `prompts`: backend code (tests and seed data aside) is read for a personal field (`fields`:
  `user.email`, `phone_number`, `data["address"]`, `rows.values("email")` ...) reaching a log call,
  print, a warning or a write to the screen, an exception's or an assert's message (it ends up in
  the logs), or, for `prompts`, a call into modules.ai.api. A value kept under another name in the
  same function (`who = user.email`) is followed to where it is used. A field passed through a
  function named like mask, redact or hash is taken as masked, and a yes or no about it
  (`user.email is None`) isn't the value.
  For `logs`, two more: a whole record written out (`vars(user)`, `user.__dict__`, `request.POST`,
  `payload.model_dump()`), whatever it holds; and a class whose `__str__` or `__repr__` returns a
  personal field, because that text is in every log line and error that names the row.
What it can't see: a value passed through a function of your own, or a row logged as it is
(`logger.info("%s", row)`) when the row's text is built elsewhere.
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


# Numbers a country sets aside for fiction, as national numbers: the UK's drama ranges (Ofcom), mobile,
# London and the no-area range, each 0000-0999 after the prefix. The US's 555 is any number holding 555.
FICTION_PREFIXES = ("07700900", "02079460", "01632960")


def _phone_ok(number: str) -> bool:
    """Plainly made up: it holds 555 (the US), it is one digit repeated after the country code
    (+91 99999 99999), or it is in a range set aside for fiction (the UK's 07700 900xxx)."""
    d = digits(number)
    if "555" in d:
        return True
    # One digit repeated, after a country code (+91 99999 99999) or a national 0 (099999 99999) only: after
    # an area code it is a real-looking line ((212) 777-7777, 020 7777 7777).
    lead = range(1, 4) if number.lstrip().startswith("+") else range(0, 2 if d.startswith("0") else 1)
    if any(len(d) - i >= 7 and len(set(d[i:])) == 1 for i in lead):
        return True
    national = "0" + d[3:] if d.startswith("440") else "0" + d[2:] if d.startswith("44") else d
    return len(national) == 11 and national.startswith(FICTION_PREFIXES)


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
BY_NAME = {"get", "pop", "getlist", "values", "values_list", "only"}  # data.get("email"), rows.values("email")
# What gives back the text it was given, so a value kept from it is still the value: f"{x}".lower().
CARRIERS = {
    "str", "repr", "format", "join", "lower", "upper", "strip", "lstrip", "rstrip", "title", "capitalize",
    "casefold", "replace", "split", "splitlines", "encode", "decode", "list", "tuple", "set", "sorted", "dict",
}  # fmt: skip
WHOLE_CALLS = {"vars", "model_to_dict", "asdict"}
WHOLE_METHODS = {"model_dump", "model_dump_json", "dict"}
WHOLE_ATTRS = {"__dict__", "cleaned_data"}
REQUEST_ATTRS = {"POST", "GET", "body", "META", "headers", "COOKIES"}
PRINTS_AS = {"__str__", "__repr__", "__format__"}
SCREEN = {"stdout", "stderr"}

# What an owner's words for a person's details are called in code, by the last of the words: (kinds, fields).
NAMES = ("first_name", "last_name", "full_name", "given_name", "family_name", "surname", "customer_name")
BORN = ("date_of_birth", "dob", "birth_date", "birthday")
CALLED: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "name": ((), NAMES),
    "address": ((), ("street", "postcode", "postal_code", "zip_code")),
    "birth": ((), BORN),
    "birthday": ((), BORN),
    "email": (("email",), ("email", "email_address")),
    "email_address": (("email",), ("email",)),
    "phone": (("phone",), ("phone", "phone_number", "mobile")),
    "phone_number": (("phone",), ("phone", "phone_number", "mobile")),
    "mobile_number": (("phone",), ("phone", "phone_number", "mobile")),
    "id_number": (("id-number",), ("id_number", "national_id", "passport")),
    "card_number": (("card",), ("card_number", "iban", "account_number")),
}


# Whose name is a person's. A bare `name` is most often a file's, a setting's or a task's, so for an owner who says only
# "names", a name counts with one of these before it: `member.name`, `patient_name`.
PEOPLE = (
    "user", "person", "customer", "client", "patient", "member", "contact", "guest", "visitor", "student", "teacher",
    "parent", "child", "guardian", "staff", "employee", "doctor", "driver", "buyer", "seller", "owner", "recipient",
    "sender", "subscriber", "applicant", "resident", "passenger", "author", "profile", "candidate", "participant",
    "donor", "caller", "nurse", "relative",
)  # fmt: skip


def _one(word: str) -> str:
    """The singular of an English word: `names` -> `name`, `addresses` -> `address`, `allergies` -> `allergy`."""
    for ending, instead in (("sses", "ss"), ("ies", "y"), ("ss", "ss"), ("us", "us"), ("is", "is"), ("s", "")):
        if word.endswith(ending) and len(word) > len(ending) + 1:
            return word.removesuffix(ending) + instead
    return word


def said(words_for_it: list[str]) -> tuple[list[str], list[str]]:
    """(kinds, fields) an owner's words mean in code (R080): `patient names` is `patient_name`, `patient.name` and
    the fields that hold a person's name. Words no field could be called (a number, a symbol) mean themselves only."""
    kinds: list[str] = []
    fields: list[str] = []
    for text in words_for_it:
        parts = re.findall(r"[a-z0-9]+", text.lower())
        if not parts or not parts[0][0].isalpha() or not re.fullmatch(r"[\w\s'’-]+", text):
            continue
        whole = "_".join(parts)
        parts[-1] = _one(parts[-1])
        if parts == ["name"]:
            fields += [*NAMES, *(f"{who}{dot}name" for who in PEOPLE for dot in "._")]
            continue
        fields += ["_".join(parts), whole]
        if len(parts) > 1:
            fields.append("_".join(parts[:-1]) + "." + parts[-1])
        for tail in ("_".join(parts[-2:]), parts[-1]):
            if tail in CALLED:
                kinds += CALLED[tail][0]
                fields += CALLED[tail][1]
                break
    return list(dict.fromkeys(kinds)), list(dict.fromkeys(fields))


def a_detail(text: str) -> bool:
    """Whether an owner's words say which detail of a person (`patient names`) rather than being the secret itself
    (`Secret Shopper`). A prompt that says "never write patient names" gives nobody's away."""
    parts = re.findall(r"[a-z0-9]+", text.lower())
    parts[-1:] = [_one(part) for part in parts[-1:]]
    return "_".join(parts[-2:]) in CALLED or (bool(parts) and parts[-1] in CALLED)


def looked_for(instance: dict[str, Any]) -> tuple[list[str], list[str], list[str]]:
    """(kinds, fields, texts) of an instance; an owner's never also takes what its words mean in code."""
    kinds = checklib.strings(instance.get("kinds"), "kinds")
    fields = [f.lower() for f in checklib.strings(instance.get("fields"), "fields")]
    texts = checklib.strings(instance.get("texts"), "texts")
    if str(instance.get("rule", "")).startswith("R-NEVER-"):
        more_kinds, more_fields = said(fields + texts)
        own = [f for f in fields if f not in ("name", "names")]
        kinds, fields = list(dict.fromkeys(kinds + more_kinds)), list(dict.fromkeys(own + more_fields))
        texts = [t for t in texts if not a_detail(t)]
    return kinds, fields, texts


Kept = dict[str, str]  # a name in the function -> the personal field kept under it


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


def _last(node: ast.AST) -> str:
    return node.attr if isinstance(node, ast.Attribute) else node.id if isinstance(node, ast.Name) else ""


def _dotted(node: ast.AST) -> str | None:
    """`who` or `self.who`: the names a value can be kept under."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
        return f"{node.value.id}.{node.attr}"
    return None


def _yes_or_no(node: ast.AST) -> bool:
    """`x is None`, `a == b`, `not x`: a fact about the value, not the value."""
    return isinstance(node, ast.Compare) or (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not))


def personal(node: ast.AST, fields: list[str], kept: Kept | None = None, text_only: bool = False) -> str | None:
    """The first personal field named inside `node`, or None. Calls to a masking function, and the names
    of called functions, don't count. `kept`: names the function keeps a personal value under.
    `text_only`: a call counts only when it gives back the text it was given (`.lower()`, `str()`), so
    `user = find(email=email)` doesn't make `user` personal."""
    kept = kept or {}
    if _yes_or_no(node):
        return None
    if (name := _dotted(node)) is not None and name in kept:
        return kept[name]
    if isinstance(node, ast.Call):
        callee = _callee(node)
        if MASKED.search(callee):
            return None
        if callee.startswith("get_") and (found := _is_field(callee.removeprefix("get_"), fields)):
            return found  # user.get_full_name()
        named = node.args[1:2] if callee == "getattr" else node.args if callee in BY_NAME else []
        for arg in named:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and (found := _is_field(arg.value, fields)):
                return found  # getattr(user, "email"), data.get("email"), rows.values_list("email")
        if text_only and callee not in CARRIERS:
            return None
        parts: list[ast.AST] = [*node.args, *(k.value for k in node.keywords)]
        if isinstance(node.func, ast.Attribute):
            parts.append(node.func.value)  # user.email.lower(): the email is still there
        for k in node.keywords:
            if k.arg and (found := _is_field(k.arg, fields)):
                return found  # "{email}".format(email=...)
        for part in parts:
            if found := personal(part, fields, kept, text_only):
                return found
        return None
    if isinstance(node, ast.Name) and (found := _is_field(node.id, fields)):
        return found
    if isinstance(node, ast.Attribute) and (found := _is_field(node.attr, fields)):
        return found
    if isinstance(node, ast.Attribute) and (found := _is_field(f"{_last(node.value)}.{node.attr}", fields)):
        return found  # patient.name, where the rule is about a patient's name
    key = node.slice if isinstance(node, ast.Subscript) else None
    if isinstance(key, ast.Constant) and isinstance(key.value, str) and (found := _is_field(key.value, fields)):
        return found
    if isinstance(node, ast.Dict):
        for key in node.keys:
            if isinstance(key, ast.Constant) and isinstance(key.value, str) and (found := _is_field(key.value, fields)):
                return found
    for child in ast.iter_child_nodes(node):
        if found := personal(child, fields, kept, text_only):
            return found
    return None


def whole(node: ast.AST) -> str | None:
    """How `node` writes out a whole record (`vars(user)`, `request.POST`), or None."""
    if _yes_or_no(node):
        return None
    if isinstance(node, ast.Call):
        callee = _callee(node)
        if MASKED.search(callee):
            return None
        if isinstance(node.func, ast.Name) and callee in WHOLE_CALLS and node.args:
            return f"{callee}(...)"
        narrowed = node.args or any(k.arg == "include" for k in node.keywords)
        if isinstance(node.func, ast.Attribute) and callee in WHOLE_METHODS and not narrowed:
            return f".{callee}()"
    if isinstance(node, ast.Attribute):
        if node.attr in WHOLE_ATTRS:
            return f".{node.attr}"
        base = node.value
        base_name = base.id if isinstance(base, ast.Name) else base.attr if isinstance(base, ast.Attribute) else ""
        if node.attr in REQUEST_ATTRS and base_name == "request":
            return f"request.{node.attr}"
    for child in ast.iter_child_nodes(node):
        if found := whole(child):
            return found
    return None


SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


def _own(scope: ast.AST) -> Iterator[ast.AST]:
    """The nodes of one function (or of the file outside every function), not those of functions inside it."""
    stack = list(ast.iter_child_nodes(scope))
    while stack:
        node = stack.pop()
        yield node
        if not isinstance(node, SCOPES):
            stack.extend(ast.iter_child_nodes(node))


def _pairs(target: ast.expr, value: ast.expr) -> list[tuple[ast.expr, ast.expr]]:
    """`a, b = x, y` is a = x and b = y."""
    both = isinstance(target, ast.Tuple | ast.List) and isinstance(value, ast.Tuple | ast.List)
    if both and len(target.elts) == len(value.elts):  # pyright: ignore[reportAttributeAccessIssue]
        return [p for t, v in zip(target.elts, value.elts, strict=True) for p in _pairs(t, v)]  # pyright: ignore[reportAttributeAccessIssue]
    return [(target, value)]


def _assigned(node: ast.AST) -> list[tuple[ast.expr, ast.expr]]:
    """(name, value) for what `node` assigns: `a = x`, `a: str = x`, `(a := x)`, `for a in xs`."""
    if isinstance(node, ast.Assign):
        return [p for target in node.targets for p in _pairs(target, node.value)]
    if isinstance(node, ast.AnnAssign | ast.AugAssign | ast.NamedExpr) and node.value is not None:
        return [(node.target, node.value)]
    if isinstance(node, ast.For | ast.AsyncFor | ast.comprehension):
        return [(node.target, node.iter)]
    return []


def kept_in(scope: ast.AST, fields: list[str], outer: Kept) -> Kept:
    """The names `scope` keeps a personal value under: `who = user.email`, then `line = f"to {who}"`."""
    kept = dict(outer)
    pairs = [pair for node in _own(scope) for pair in _assigned(node)]
    for _ in range(4):  # a value passed from name to name
        before = len(kept)
        for target, value in pairs:
            name = _dotted(target)
            if name is not None and name not in kept and (found := personal(value, fields, kept, text_only=True)):
                kept[name] = found
        if len(kept) == before:
            break
    return kept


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


def _writes_out(call: ast.Call, finder: Any, warn_names: set[str]) -> bool:
    """print(...), sys.stderr.write(...), warnings.warn(...), and structlog's `log.bind(...)`."""
    func = call.func
    callee = _callee(call)
    if isinstance(func, ast.Name):
        return callee == "print" or callee in warn_names or callee == "bind_contextvars"
    if not isinstance(func, ast.Attribute):
        return False
    base = func.value
    base_name = base.id if isinstance(base, ast.Name) else base.attr if isinstance(base, ast.Attribute) else ""
    if callee == "write":
        return base_name in SCREEN
    if callee == "warn":
        return base_name == "warnings"
    return callee in ("bind", "new", "msg", "bind_contextvars") and (
        finder.is_logger(base) or base_name in ("structlog", "contextvars")
    )


def code_problems(text: str, places: list[str], fields: list[str], kinds: list[str], texts: list[str]):
    """(line, what) for personal data reaching a log line, an error message or a prompt."""
    tree = checklib.parse(text)
    if tree is None:
        return []
    out: list[tuple[int, str]] = []
    modules, functions = _ai_names(tree) if "prompts" in places else (set(), set())
    logged = {id(c.node) for c in checklib.log_calls(tree)}
    finder = checklib.LogFinder(tree)
    warn_names = {
        alias.asname or alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "warnings"
        for alias in node.names
        if alias.name == "warn"
    }

    def scan(scope: ast.AST, outer: Kept) -> None:
        kept = kept_in(scope, fields, outer) if fields else {}
        # (line, the values written, the names they are given by, where they go)
        sinks: list[tuple[int, list[ast.expr], list[str], str]] = []

        def sink(call: ast.Call, where: str, line: int | None = None) -> None:
            options = LOG_OPTIONS if where == "a log line" else set()
            parts = [*call.args, *(k.value for k in call.keywords if k.arg not in options)]
            named = [k.arg for k in call.keywords if k.arg and k.arg not in options]
            sinks.append((line or call.lineno, parts, named, where))

        for node in _own(scope):
            if isinstance(node, SCOPES):
                scan(node, kept)
            if "logs" in places:
                if isinstance(node, ast.Call) and (id(node) in logged or _writes_out(node, finder, warn_names)):
                    sink(node, "a log line")
                elif isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
                    sink(node.exc, "an error message")
                elif isinstance(node, ast.Raise) and isinstance(node.exc, ast.Name):
                    for made in _own(scope):  # problem = ValueError(...); raise problem
                        for target, value in _assigned(made):
                            if _dotted(target) == node.exc.id and isinstance(value, ast.Call):
                                sink(value, "an error message", node.lineno)
                elif isinstance(node, ast.Assert) and node.msg is not None:
                    sinks.append((node.lineno, [node.msg], [], "an error message"))
            if (modules or functions) and isinstance(node, ast.Call) and _calls_ai(node, modules, functions):
                sink(node, "a prompt (modules.ai.api)")
        for line, parts, named, where in sinks:
            found = next((f for name in named if (f := _is_field(name, fields))), None)
            found = found or next((f for part in parts if (f := personal(part, fields, kept))), None)
            if found:
                out.append((line, f"the personal field `{found}` goes into {where}"))
                continue
            dumped = next((w for part in parts if (w := whole(part))), None) if fields else None
            if dumped and where != "a prompt (modules.ai.api)":
                out.append((line, f"a whole record (`{dumped}`) goes into {where}, with every personal field it holds"))
                continue
            for part in parts:
                hit = next((h for value in _strings(part) for h in [*values(value, kinds), *words(value, texts)]), None)
                if hit:
                    out.append((line, f"{hit[1]} is written into {where}"))
                    break

    scan(tree, {})
    if "logs" in places and fields:
        for cls in ast.walk(tree):
            if not isinstance(cls, ast.ClassDef):
                continue
            for fn in cls.body:
                if not isinstance(fn, ast.FunctionDef) or fn.name not in PRINTS_AS:
                    continue
                kept = kept_in(fn, fields, {})
                for node in _own(fn):
                    if not isinstance(node, ast.Return) or node.value is None:
                        continue
                    if found := personal(node.value, fields, kept):
                        out.append(
                            (
                                node.lineno,
                                f"the personal field `{found}` is what a {cls.name} prints as (`{fn.name}`), so it "
                                "goes into every log line and error that names one; return its pk there instead",
                            )
                        )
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
        kinds, fields, texts = looked_for(instance)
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
                            "use made-up values: email on example.com or a .test domain; a phone number made of one "
                            "digit repeated after the country code (+91 99999 99999) or from a range set aside for "
                            "fiction (US 555-01xx, UK 07700 900xxx); the card providers' test numbers. Never copy "
                            "real records into tests, fixtures or prompts",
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
        return "+1 212 012 3456"  # a North American exchange can't start with 0, so no one has it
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
    literal = looked_for(instance)[2]
    value = _made_up(kinds[0]) if kinds else literal[0] if literal else None
    files: dict[str, str] = {}

    def code(field: str | None, sink: str) -> str:
        if field is not None:
            return f"user.{field}" if sink != "format" else f'f"... {{user.{field}}}"'
        return repr(f"sent to {value}")

    if "logs" in places and (fields or value is not None):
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
    if str(instance["rule"]).startswith("R-NEVER-"):
        files |= _owners(tag, places, kinds, fields + texts, (root / "backend/modules/ai/api.py").is_file())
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


def _owners(tag: str, places: list[str], kinds: list[str], given: list[str], ai: bool = False) -> dict[str, str]:
    """An example for each thing an owner's never names, not only the first (R080): the field a Django model would
    keep it in, logged; and a real-looking value of each kind in a test file. Written from the words, not from
    `said()`, the check's own reading of them."""
    files: dict[str, str] = {}
    for at, word in enumerate(given):
        field = re.sub(r"[^a-z0-9]+", "_", word.lower()).strip("_")
        if not field.isidentifier():
            continue
        singular = field[:-2] if field.endswith("sses") else field[:-1] if re.search(r"[^siu]s$", field) else field
        owner, _, last = singular.rpartition("_")
        uses = [f"user.{field}", f"user.{singular}"] + ([f"{owner}.{last}"] if owner else [])
        if "prompts" in places and ai:
            files[f"backend/modules/ai/{tag}_said_{at}.py"] = (
                f'from modules.ai import api\n\n\ndef planted(user):\n    return api.run("planted", user.{singular})\n'
            )
        for way, use in enumerate(dict.fromkeys(uses) if "logs" in places else []):
            files[f"backend/modules/core/{tag}_said_{at}_{way}.py"] = (
                "import logging\n\nlogger = logging.getLogger(__name__)\n\n\n"
                f'def planted({use.split(".")[0]}):\n    logger.info("planted %s", {use})\n'
            )
    for kind in kinds if "fixtures" in places else []:
        name = kind.replace("-", "_")
        files[f"backend/modules/core/tests/{tag}_kind_{name}.py"] = f"PLANTED = {_made_up(kind)!r}\n"
    return files


# --- at the interview (Rekha runs this; R080) -------------------------------------------------------------------


def never_problem(never: dict[str, Any], entries: list[dict[str, Any]]) -> tuple[str, str] | None:
    """(what, fix) when the check can't find what an owner's never names, so it is never saved as on."""
    params = never["params"]
    places = [p.lower() for p in checklib.strings(params.get("places"), "places")]
    if unknown := [p for p in places if p not in PLACES]:
        return f"it looks in {', '.join(PLACES)}, not in `{unknown[0]}`", f"use {', '.join(PLACES)}"
    for word in checklib.strings(params.get("patterns"), "patterns"):
        if len(word.split()) > 4:
            return (
                f"`{word}` is a sentence, not a name for something",
                "name each detail, like `patient name` or `email`",
            )
        instance = {"rule": str(never.get("id", "R-NEVER-0")), "texts": [word]}
        kinds, fields, texts = looked_for(instance)
        if not kinds and fields and "logs" not in places:
            return (
                f"a `{word}` in {' or '.join(places)} can't be told from a made-up one (only emails, phone numbers, ID "
                "numbers and card numbers can)",
                "add `logs` to its places, where the field itself is looked for",
            )
        for path, text in _owners("planted", ["logs"], [], [word]).items():
            if not code_problems(text, ["logs"], fields, kinds, texts):
                return (
                    f"the check doesn't catch `{word}` written to a log ({path})",
                    "name the field, like `patient_name`",
                )
    return None


def static_folder(globs: list[str]) -> str:
    """The first prompt glob's fixed folder: `backend/modules/ai/prompts/**` -> `backend/modules/ai/prompts`."""
    for pattern in globs:
        prefix = checklib.static_prefix(pattern)
        if prefix and "*" in pattern:
            return prefix
    raise checklib.DataError(
        "pii-guard: no prompt folder to plant in. Fix: list one in `prompts`, like `backend/modules/ai/prompts/**`."
    )

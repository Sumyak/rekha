"""The stack-neutral half of the pii-guard check (section 05: R-PII and the owner's "never log or send personal data"
rules): what a real-looking value is, what an owner's words for a detail are called in code, the scan of test files,
fixtures and prompts, and the planted examples. A pack's tools/checks/pii_guard.py reads its own language (`Code`) and
says at its top what the whole check does. Written by Rekha; standard library only."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import checklib
import stack
from report import Violation

CAPABILITY = "pii-guard"
PLACES = ("logs", "fixtures", "prompts")
KINDS = ("email", "phone", "id-number", "card")
MAX_BYTES = 2_000_000

MASKED = re.compile(r"(?i)mask|redact|hash|anonymi[sz]e|^len$|^bool$|^count$")
Problems = list[tuple[int, str]]  # (line, what)


@dataclass(frozen=True)
class Code:
    """How the stack's own code is read for a person's details, and how it is written in a planted example. A `use` is
    an expression over `who`, like `user.email`; `value` is text to write out where there is none."""

    endings: tuple[str, ...]  # of a code file, the first one for a planted file
    not_code: tuple[str, ...]  # tests and demo data: read as data
    ai_module: str  # the file that asks an AI, if the repo has one
    problems: Callable[[Path, list[str], list[str], list[str], list[str], list[str]], dict[str, Problems]]
    # The same for one text, at the interview, where there is no repo yet; None where the language can't be read there.
    text_problems: Callable[[str, list[str], list[str], list[str], list[str]], Problems] | None
    logs: Callable[[str, str | None, str | None], str]
    raises: Callable[[str, str | None, str | None], str]
    asks_ai: Callable[[str, str], str]
    fixture: Callable[[str], str]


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


# --- what the details are called in code ----------------------------------------------------------------------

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


def is_field(name: str, fields: list[str]) -> str | None:
    name = name.lower()
    for field in fields:
        for form in (field, field + "s"):
            if name == form or name.endswith("_" + form):
                return field
    return None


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


def check(instances: list[dict[str, Any]], files: list[str] | None, root: Path, code: Code) -> list[Violation]:
    found: list[Violation] = []
    universe = checklib.checked(files if files is not None else checklib.all_files(root))
    for instance in instances:
        validate(instance)
        places = checklib.strings(instance["places"], "places")
        kinds, fields, texts = looked_for(instance)
        read = globs(instance)
        data_globs = read.get("fixtures", []) + read.get("prompts", [])
        code_globs = read.get("code", [])
        as_code = [f for f in universe if _as_code(f, code_globs, code) and _readable(root / f) is not None]
        for rel, problems in code.problems(root, as_code, places, fields, kinds, texts).items() if as_code else ():
            for line, what in sorted(set(problems)):
                found.append(Violation(instance["rule"], rel, line, f"{instance['message']}: {what}", instance["fix"]))
        for rel in universe:
            text = _readable(root / rel) if checklib.matches(rel, data_globs) else None
            if text is not None:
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
    return found


def _as_code(rel: str, globs: list[str], code: Code) -> bool:
    return rel.endswith(code.endings) and checklib.matches(rel, globs) and not checklib.matches(rel, code.not_code)


def _readable(path: Path) -> str | None:
    """The file's text; None for a folder, a file too large to read, and one that isn't text."""
    if not path.is_file() or path.stat().st_size > MAX_BYTES:
        return None
    raw = path.read_bytes()
    return None if b"\0" in raw else raw.decode("utf-8", errors="replace")


# --- the planted example -------------------------------------------------------------------------------------


def made_up(kind: str) -> str:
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


def planted(instance: dict[str, Any], n: int, root: Path, code: Code) -> dict[str, str]:
    """For each place: a personal field logged (and put in an error, and sent to the AI module), and a
    real-looking value in a test file and a prompt."""
    validate(instance)
    tag = f"_planted_{instance['rule'].lower().replace('-', '_')}_{n}"
    places = checklib.strings(instance["places"], "places")
    kinds = checklib.strings(instance.get("kinds"), "kinds")
    fields = checklib.strings(instance.get("fields"), "fields")
    texts = checklib.strings(instance.get("texts"), "texts")
    literal = looked_for(instance)[2]
    value = made_up(kinds[0]) if kinds else literal[0] if literal else None
    files: dict[str, str] = {}

    core, ai = f"{stack.MODULES}/core", code.ai_module if (root / code.ai_module).is_file() else None
    use = f"user.{fields[0]}" if fields else None
    if "logs" in places and (use or value is not None):
        files[f"{core}/{tag}_log{code.endings[0]}"] = code.logs("user", use, value)
        files[f"{core}/{tag}_error{code.endings[0]}"] = code.raises("user", use, value)
    if "fixtures" in places and value is not None:
        files[f"{core}/tests/{tag}_fixture{code.endings[0]}"] = code.fixture(value)
    if "prompts" in places:
        if value is not None:
            folder = static_folder(checklib.strings(instance["prompts"], "prompts"))
            files[f"{folder}/{tag}/v1.md"] = f"Write to the buyer at {value} about the order.\n"
        if use and ai:
            files[f"{stack.MODULES}/ai/{tag}_prompt{code.endings[0]}"] = code.asks_ai("user", use)
    if str(instance["rule"]).startswith("R-NEVER-"):
        files |= _owners(tag, places, kinds, fields + texts, code, ai is not None)
    read = globs(instance)
    for path in files:
        is_code = path.endswith(code.endings) and not checklib.matches(path, code.not_code)
        where = read.get("code", []) if is_code else read.get("fixtures", []) + read.get("prompts", [])
        if not checklib.matches(path, where):
            raise checklib.DataError(
                f"{instance['rule']}: the planted example {path} is outside the places the rule reads. "
                "Fix: let the instance's globs cover the modules and their tests."
            )
    if not files:
        raise checklib.DataError(f"{instance['rule']}: there is nothing to plant. Fix: give the rule kinds or fields.")
    return files


def _owners(
    tag: str, places: list[str], kinds: list[str], given: list[str], code: Code, ai: bool = False
) -> dict[str, str]:
    """An example for each thing an owner's never names, not only the first (R080): the field it would
    be kept in, logged; and a real-looking value of each kind in a test file. Written from the words, not from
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
            files[f"{stack.MODULES}/ai/{tag}_said_{at}{code.endings[0]}"] = code.asks_ai("user", f"user.{singular}")
        for way, use in enumerate(dict.fromkeys(uses) if "logs" in places else []):
            path = f"{stack.MODULES}/core/{tag}_said_{at}_{way}{code.endings[0]}"
            files[path] = code.logs(use.split(".")[0], use, None)
    for kind in kinds if "fixtures" in places else []:
        name = kind.replace("-", "_")
        files[f"{stack.MODULES}/core/tests/{tag}_kind_{name}{code.endings[0]}"] = code.fixture(made_up(kind))
    return files


# --- at the interview (Rekha runs this; R080) -------------------------------------------------------------------


def never_problem(never: dict[str, Any], code: Code) -> tuple[str, str] | None:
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
        examples = _owners("planted", ["logs"], [], [word], code) if code.text_problems else {}
        for path, text in examples.items():
            if code.text_problems and not code.text_problems(text, ["logs"], fields, kinds, texts):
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

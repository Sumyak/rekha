"""Grow a shop that an agent built with Rekha: copies of one real module, each under its own names.

    python grow.py REPO COPIES

A copy is a whole module with its table, migration, API, tests, spec page, eleven pages, links and demo data (three
features), so the checks meet real code and not empty scaffolds. The module copied is `shifts`, the one that needs
only the sign-in and the core. REPO is a throwaway copy of the shop; it is changed in place, and `make api` and a
migration check come after.
"""

import re
import string
import sys
from pathlib import Path

STEMS = re.compile(r"(shift|swap(?!pable)|member|team)", re.I)
# Only on the home pages, which don't grow with the app.
LEFT_OUT = {"MyShifts.tsx", "SwapsToAnswer.tsx"}
LINKS = ("weekPlanLink", "dayLink")


def camel(name: str) -> str:
    first, *rest = name.split("_")
    return first + "".join(part.capitalize() for part in rest)


class Copy:
    def __init__(self, repo: Path, suffix: str):
        self.repo, self.suffix = repo, suffix
        names = set(LINKS)
        for path in (repo / "backend/modules/shifts").rglob("*.py"):
            text = path.read_text()
            names |= set(re.findall(r"^class (\w+)", text, re.M))
            if path.name == "endpoint.py":
                names |= (ops := set(re.findall(r"^def (\w+)", text, re.M))) | {camel(op) for op in ops}
        names = {n for n in names if not STEMS.search(n)} - {"Meta", "Migration"}
        ends = r"(?=Options\b|Mutation\b|QueryKey\b|Infinite|Data\b|Response\b|\b)"
        self.names = re.compile(rf"\b({'|'.join(sorted(names, key=len, reverse=True))}){ends}")

    def words(self, text: str) -> str:
        text = self.names.sub(lambda m: m.group() + self.suffix, text)
        return STEMS.sub(lambda m: m.group() + self.suffix, text)

    def files(self) -> None:
        listed = [
            *(self.repo / "backend/modules/shifts").rglob("*"),
            *(self.repo / "frontend/src/features/shifts").rglob("*"),
            *(p for w in ("shifts", "swaps", "team") for p in (self.repo / "frontend/src/app/routes").glob(f"{w}.*")),
            self.repo / "docs/spec/shifts.md",
        ]
        for path in listed:
            if not path.is_file() or path.suffix == ".pyc" or path.name in LEFT_OUT:
                continue
            rel = path.relative_to(self.repo)
            new = self.repo / self.words(rel.as_posix())
            new.parent.mkdir(parents=True, exist_ok=True)
            new.write_text(
                self.words(path.read_text()).replace('SCREEN_ID = "day"', f'SCREEN_ID = "day-{self.suffix}"')
            )

    def inside(self, rel: str, found: str, put: str | None = None) -> None:
        """Copy the lines that `found` matches, renamed, right after them."""
        path = self.repo / rel
        text = path.read_text()
        m = re.search(found, text, re.M | re.S)
        if m is None:
            raise SystemExit(f"{rel}: nothing matches {found!r}")
        made = self.words(m.group()) if put is None else put
        path.write_text(text[: m.end()] + made + text[m.end() :])

    def shared(self) -> None:
        s = self.suffix
        self.inside("architecture/layers.toml", r'"shifts"(?=[^\n]*\n)', f', "shift{s}s"')
        self.inside("backend/config/api.py", r'^api\.add_router\("/team".*?"/swaps"[^\n]*\n')
        self.inside("backend/config/settings/base.py", r'^    "modules\.shifts",\n')
        api = f"import modules.shift{s}s.api as the_{s}  # noqa: E402\n"
        self.inside("backend/seed.py", r"^from modules\.shifts\.api import [^\n]*\n", api)
        self.inside("backend/seed.py", r"^    seed_shifts\(\)\n")
        block = r"^def seed_shifts.*?(?=^def (?:days_from_now|seed_shift[a-z]{2}s)\b)"
        seeds = re.search(block, (self.repo / "backend/seed.py").read_text(), re.M | re.S)
        made = re.sub(r"\b(add_member|add_shift|answer|ask)\(", r"THE.\1(", seeds.group() if seeds else "")
        made = self.words(made).replace("THE.", f"the_{s}.").replace(f"TEAM{s}", "TEAM")
        self.inside("backend/seed.py", block, made)
        self.inside("frontend/src/shared/links.ts", r'^  "shift",\n  "swap",\n  "staff-member",\n')
        self.inside("frontend/src/shared/links.ts", r"\bSwapState(?=[ ,])", f", Swap{s}State")
        links = r"^/\*\* The plan of the week that.*?^export function editMemberLink.*?^\}\n\n"
        self.inside("frontend/src/shared/links.ts", links)
        # Only a home page uses it.
        drop = self.repo / "frontend/src/shared/links.ts"
        gone = rf"^export function swap{s}sLink.*?^\}}\n\n"
        drop.write_text(re.sub(gone, "", drop.read_text(), flags=re.M | re.S))
        self.inside("frontend/src/test/states.ts", r'^  "/api/team": .*?^  "/api/swaps": emptyPage,\n')
        nav = self.repo / "frontend/src/app/nav.ts"
        text = nav.read_text()
        mine = [
            b
            for b in re.findall(r"^  \{\n.*?^  \},\n", text, re.M | re.S)
            if re.search(r'to: "/(?:shifts|swaps|team)\b', b)
        ]
        made = self.words("".join(mine)).replace('id: "day"', f'id: "day-{s}"')
        made = re.sub(r'label: "([^"]+)"', lambda m: f'label: "{m.group(1)}"', made).replace(
            'label: "Day"', f'label: "Day {s}"'
        )
        end = text.index(mine[-1]) + len(mine[-1])
        nav.write_text(text[:end] + made + text[end:])


def main() -> None:
    repo, copies = Path(sys.argv[1]).resolve(), int(sys.argv[2])
    letters = [a + b for a in "qxz" for b in string.ascii_lowercase]
    for suffix in letters[:copies]:
        if f'"shift{suffix}s"' in (repo / "architecture/layers.toml").read_text():
            continue
        one = Copy(repo, suffix)
        one.files()
        one.shared()
    print(f"{copies} copies of the shifts module in {repo.name}")


if __name__ == "__main__":
    main()

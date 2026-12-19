"""The product's name (A0, R027) in the rendered repo: the app header, the browser tab title,
AGENTS.md and docs/product.md. Owner text goes through one_line and the right escaping for each place."""

import html.parser
import json
import re
import sys

import pytest

from tests.pack.conftest import compose_down, make_setup, render_variant, run

NASTY = 'Bob\'s <b>R&D</b> "Orders" `x` \\ {{ 7*7 }} ${y}'
# The longest name allowed, with both kinds of quote: the formatter would re-quote and re-wrap it.
LONGEST = 'Bob\'s "Best" <b>R&D</b> \\ {{7}} ${y} Café 店: order & packing'
HEADER = "frontend/src/app/shell/Shell.tsx"
NAME_LINE = re.compile(r'^( *)<p className="[^"]*\bfont-medium\b[^"]*">\{(".*")\}</p>$', re.M)


def header_name(repo) -> str:
    """The name as the header's JSX string literal means it."""
    found = NAME_LINE.search((repo / HEADER).read_text())
    assert found, "the header holds the name as one JSX string expression on its own line"
    return json.loads(found.group(2))


def test_the_name_shows_in_the_header_the_title_and_both_documents(repo):
    name = json.loads((repo / ".rekha/profile.json").read_text())["answers"]["A0"]
    assert f"<title>{name}</title>" in (repo / "frontend/index.html").read_text()
    assert header_name(repo) == name
    agents = (repo / "AGENTS.md").read_text()
    assert agents.startswith(f"# {name}: notes for agents\n")
    assert f"The product is called {name}." in agents
    assert f"\nName: {name}\n" in (repo / "docs/product.md").read_text()
    assert (
        "<title>App</title>" not in (repo / "frontend/index.html").read_text()
        and ">App<" not in (repo / HEADER).read_text()
    )


class _Title(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_title, self.text = False, ""

    def handle_starttag(self, tag, attrs):
        self.in_title = tag == "title"

    def handle_endtag(self, tag):
        self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.text += data


@pytest.fixture(scope="module")
def nasty(tmp_path_factory):
    return render_variant(tmp_path_factory.mktemp("name"), "nasty", lambda d: d["answers"].update(A0=NASTY))


def test_html_title_is_escaped_and_reads_back_as_the_name(nasty):
    page = (nasty / "frontend/index.html").read_text()
    assert "<b>" not in page and "&lt;b&gt;R&amp;D&lt;/b&gt;" in page and "&#34;Orders&#34;" in page
    parser = _Title()
    parser.feed(page)
    assert parser.text == NASTY


def test_tsx_holds_the_name_as_one_string_literal(nasty):
    source = (nasty / HEADER).read_text()
    m = NAME_LINE.search(source)
    assert m, "the name is a JSX string expression"
    assert json.loads(m.group(2)) == NASTY == header_name(nasty)  # the literal is valid and means exactly the name
    assert "R&D" in m.group(2) and "</b>" in m.group(2)  # inside a string, so it is text, not markup
    assert "{{ 7*7 }}" in source and "49" not in source


def test_markdown_cannot_be_opened_by_the_name(nasty):
    agents = (nasty / "AGENTS.md").read_text()
    title = agents.splitlines()[0]
    assert title == '# Bob\'s \\<b>R&D\\</b> "Orders" \\`x\\` \\\\ {{ 7*7 }} ${y}: notes for agents'
    assert "The product is called Bob's \\<b>R&D" in agents
    product = (nasty / "docs/product.md").read_text()
    assert '\nName: Bob\'s \\<b>R&D\\</b> "Orders" \\`x\\` \\\\ {{ 7*7 }} ${y}\n' in product
    assert "49" not in agents + product


def test_the_name_stays_on_one_line_even_if_the_profile_has_spaces_around_it(tmp_path_factory):
    out = render_variant(
        tmp_path_factory.mktemp("name"), "spaced", lambda d: d["answers"].update(A0="  Shelf   Counter ")
    )
    assert "<title>Shelf Counter</title>" in (out / "frontend/index.html").read_text()
    assert (out / "AGENTS.md").read_text().startswith("# Shelf Counter: notes for agents\n")


# --- the repo's own formatter must leave the name alone -----------------------------------------


@pytest.fixture(scope="module")
def longest(tmp_path_factory):
    assert len(LONGEST) == 60
    return render_variant(tmp_path_factory.mktemp("name"), "longest", lambda d: d["answers"].update(A0=LONGEST))


def test_the_formatter_is_told_to_leave_the_name_line_alone(repo, nasty, longest):
    """Prettier would switch a name with double quotes to single quotes, and wrap a long one over
    three lines, so `make verify` failed on a fresh repo. The line before the name says to skip it."""
    for out in (repo, nasty, longest):
        lines = (out / HEADER).read_text().splitlines()
        at = next(i for i, line in enumerate(lines) if NAME_LINE.match(line))
        indent = NAME_LINE.match(lines[at]).group(1)  # type: ignore[union-attr]
        assert lines[at - 1] == indent + "{/* prettier-ignore */}", out.name
        page = (out / "frontend/index.html").read_text().splitlines()
        title = next(i for i, line in enumerate(page) if line.strip().startswith("<title>"))
        assert page[title - 1].strip() == "<!-- prettier-ignore -->" and page[title].rstrip().endswith("</title>")
    assert header_name(longest) == LONGEST


def test_the_header_lets_a_long_name_wrap_and_keeps_the_sign_out_button_whole(repo):
    """At 390 px the name, "Signed in as" and the button shared one row: the button's label broke over
    two lines, and a long name with no spaces would push the page sideways."""
    source = (repo / HEADER).read_text()
    name_classes = re.search(r'<p className="([^"]*)">\{"', source).group(1).split()  # type: ignore[union-attr]
    assert {"min-w-0", "max-w-full", "break-words"} <= set(name_classes)
    row = re.search(r'<div className="([^"]*\bjustify-between\b[^"]*)"', source).group(1).split()  # type: ignore[union-attr]
    assert "flex-wrap" in row
    button = re.search(r"<Button\b[\s\S]*?Sign out", source).group(0)  # type: ignore[union-attr]
    assert "whitespace-nowrap" in button and "shrink-0" in button


def test_the_header_names_the_role_in_a_persons_words(repo):
    """Try 4: "Signed in as clinic_administrator". The code name is for the code; a person reads words."""
    source = (repo / HEADER).read_text()
    assert "Signed in as" in source and "{roleName(me.role)}" in source and "{me.role}</" not in source
    assert "export function roleName(role: string): string" in (repo / "frontend/src/shared/roles.ts").read_text()


def test_no_screen_shows_a_roles_code_name(repo):
    """A role written as a page's text (between tags) is always `roleName(...)`; a prop (`role={...}`) is code."""
    for page in (repo / "frontend/src").rglob("*.tsx"):
        shown = re.findall(r"(?<![=($])\{(?:\w+\.)*role\}", page.read_text())
        assert not shown, (page.name, shown)


def test_the_browser_test_checks_the_name_is_in_the_header(repo):
    spec = (repo / "frontend/e2e/sign-in.spec.ts").read_text()
    assert 'getByRole("banner")' in spec and "page.title()" in spec


@pytest.mark.sample
def test_the_longest_name_with_both_quotes_passes_format_lint_and_types(rendered, longest):
    """The real check: the installed repo's own Prettier, ESLint and tsc on the header and the page title."""
    repo = rendered("min-low")
    files = [HEADER, "frontend/index.html"]
    before = {rel: (repo / rel).read_text() for rel in files}
    try:
        make_setup(repo)
        for rel in files:
            (repo / rel).write_text((longest / rel).read_text())
        for group in ("format", "lint", "types"):
            done = run(repo, sys.executable, "tools/verify.py", "--only", group)
            assert done.returncode == 0, (group, done.stdout[-2000:], done.stderr[-2000:])
    finally:
        for rel, text in before.items():
            (repo / rel).write_text(text)
        compose_down(repo)

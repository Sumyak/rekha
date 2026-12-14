"""The product's name (A0, R027) in the rendered repo: the app header, the browser tab title,
AGENTS.md and docs/product.md. Owner text goes through one_line and the right escaping for each place."""

import html.parser
import json
import re

import pytest

from tests.pack.conftest import render_variant

NASTY = 'Bob\'s <b>R&D</b> "Orders" `x` \\ {{ 7*7 }} ${y}'
HEADER = "frontend/src/app/shell/Shell.tsx"


def test_the_name_shows_in_the_header_the_title_and_both_documents(repo):
    name = json.loads((repo / ".rekha/profile.json").read_text())["answers"]["A0"]
    assert f"<title>{name}</title>" in (repo / "frontend/index.html").read_text()
    assert f'<p className="text-base font-medium">{{"{name}"}}</p>' in (repo / HEADER).read_text()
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
    m = re.search(r'<p className="text-base font-medium">\{(".*")\}</p>', source)
    assert m, "the name is a JSX string expression"
    assert json.loads(m.group(1)) == NASTY  # the literal is valid and means exactly the name
    assert "R&D" in m.group(1) and "</b>" in m.group(1)  # inside a string, so it is text, not markup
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

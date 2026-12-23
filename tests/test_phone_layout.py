"""The phone layout's pieces fit together: every page is reachable and named, and
both themes get the phone's sizes."""
from __future__ import annotations

import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
HTML = (ROOT / "static/index.html").read_text(encoding="utf-8")
CSS = re.sub(r"/\*.*?\*/", "", (ROOT / "static/css/style.css").read_text(encoding="utf-8"), flags=re.S)


def _tokens(body: str) -> set[str]:
    return {m["name"] for m in re.finditer(r"(?P<name>--[\w-]+)\s*:", body)}


def _media_blocks() -> list[str]:
    out = []
    for m in re.finditer(r"@media[^{]*\{", CSS):
        depth, i = 1, m.end()
        while depth:
            depth += {"{": 1, "}": -1}.get(CSS[i], 0)
            i += 1
        out.append(CSS[m.end():i - 1])
    return out


def test_screen_size_tokens_reach_the_dark_theme() -> None:
    """`:root[data-theme="dark"]` sets every token and outranks a plain `:root`, so
    a token changed there for small screens changed in the light theme only."""
    dark = re.search(r':root,\s*:root\[data-theme="dark"]\s*\{(?P<body>[^}]*)}', CSS)
    assert dark
    themed = _tokens(dark["body"])
    changed = 0
    for block in _media_blocks():
        for rule in re.finditer(r"(?P<selector>[^{}]*:root[^{}]*)\{(?P<body>[^}]*)}", block):
            lost = themed & _tokens(rule["body"])
            changed += len(lost)
            assert not lost or '[data-theme="dark"]' in rule["selector"], (rule["selector"].strip(), sorted(lost))
    assert changed, "the phone sizes are gone, or this test no longer finds them"


def test_every_page_has_a_title_and_every_list_a_search() -> None:
    """The phone's header names the page and holds its only search box."""
    names = json.loads((ROOT / "static/i18n/en.json").read_text(encoding="utf-8"))["nav"]
    js = "".join(p.read_text(encoding="utf-8") for p in sorted((ROOT / "static/js").glob("app*.js")))
    nav = re.search(r"\bnavItems\(\) \{(?P<body>.*?)\n  }", js, flags=re.S)
    fields = re.search(r"SEARCH_FIELD = \{(?P<body>.*?)}", js)
    assert nav and fields
    pages = {m["page"] for m in re.finditer(r"\['(?P<page>[a-z]+)'", nav["body"])}
    assert "stacks" in pages
    assert pages == {m["page"] for m in re.finditer(r"(?P<page>\w+): '", fields["body"])} | {"history"}
    for page in pages | {"settings", "admin", "stats"}:
        assert names[page]


def test_nothing_with_a_binding_sits_outside_the_app() -> None:
    """Alpine fills in text only inside the app's root. A link above it had no name."""
    before = re.sub(r"<!--.*?-->|<script.*?</script>", "", HTML.split('x-data="app()"')[0], flags=re.S)
    assert not re.search(r"\sx-text=|\s:[a-z-]+=\"", before)


def test_two_quick_taps_on_controls_both_count() -> None:
    """The double-tap guard may not cancel a tap on a button or checkbox."""
    guard = HTML[HTML.index("addEventListener('touchend'"):][:900]
    assert "onControl" in guard and "input" in guard and "!onControl" in guard

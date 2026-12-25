"""Areas are told apart by surface and shadow, not by an outline.

A filled, outlined box inside another one, on every page, is what made the app
look boxy. `panel`, `panel--float`, `well` and `seg` are the shared areas.
"""
from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
CSS = re.sub(r"/\*.*?\*/", "", (ROOT / "static/css/style.css").read_text(encoding="utf-8"), flags=re.S)
PAGES = [ROOT / "static/index.html", *sorted((ROOT / "static/_partials").rglob("*.html"))]


def test_no_page_draws_a_filled_box_with_an_outline() -> None:
    found = []
    for page in PAGES:
        for m in re.finditer(r'(?<![:\w])class="(?P<names>[^"]*)"', page.read_text(encoding="utf-8")):
            names = set(m['names'].split())
            # `px-2` marks a form field: it keeps its outline.
            if {"border", "border-[var(--border)]"} <= names and "px-2" not in names \
                    and names & {"bg-[var(--surface)]", "bg-[var(--surface-2)]", "bg-[var(--surface-3)]"}:
                found.append((page.name, m['names']))
    assert not found, found


def test_the_shared_areas_exist_and_both_themes_give_them_depth() -> None:
    for name in ("panel", "panel--float", "well", "seg"):
        assert re.search(rf"\n\.{name} \{{", CSS), name
    blocks = re.findall(r':root\[data-theme="(?P<theme>dark|light)"]\s*\{(?P<body>[^}]*)}', CSS)
    for theme in ("dark", "light"):
        body = next(b for t, b in blocks if t == theme and "--surface:" in b)
        for token in ("--shadow-card", "--shadow-raised", "--shadow-float", "--seg-active", "--primary-text"):
            assert f"{token}:" in body, (theme, token)


def test_the_closed_assistant_panel_casts_no_shadow() -> None:
    """It waits just off the screen's edge, and its shadow fell on every page."""
    closed = re.search(r"\n\.ai-sidebar-drawer \{(?P<body>[^}]*)}", CSS)
    opened = re.search(r"\n\.ai-sidebar-drawer\.open \{(?P<body>[^}]*)}", CSS)
    assert closed and "box-shadow" not in closed['body']
    assert opened and "box-shadow" in opened['body']

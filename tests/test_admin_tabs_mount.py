"""Only the active Admin tab is mounted.

Every Admin partial used to be an always-present ``x-show`` block, so
entering Admin built all ~26 tabs (about 10,000 elements; the Asset
Inventory table alone is 7,500 once the asset list has loaded) and kept
every binding live while hidden. ``static/index.html`` now wraps each
include in ``<template x-if="adminTab==='<tab>'">``.

``x-if`` mounts the template's FIRST element only, so a wrapped partial
with two root elements would silently lose its second half. This test
holds that line.
"""
from __future__ import annotations

import pathlib
import re
from html.parser import HTMLParser

ROOT = pathlib.Path(__file__).resolve().parents[1]
INDEX = (ROOT / "static" / "index.html").read_text(encoding="utf-8")
PARTIALS = ROOT / "static" / "_partials"

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link",
         "meta", "source", "track", "wbr"}

_WRAPPED = re.compile(
    r"<template x-if=\"adminTab==='(?P<tab>[a-z_]+)'\"><!-- INCLUDE: (?P<rel>[^ ]+) --></template>"
)


class _Roots(HTMLParser):
    """Counts top-level elements; SVG children self-close in partials, so
    track depth only for tags that are not void and not self-closed."""

    def __init__(self) -> None:
        super().__init__()
        self.depth = 0
        self.roots: list[str] = []

    def handle_starttag(self, tag, attrs):
        if self.depth == 0:
            self.roots.append(tag)
        if tag not in _VOID:
            self.depth += 1

    def handle_startendtag(self, tag, attrs):
        if self.depth == 0:
            self.roots.append(tag)

    def handle_endtag(self, tag):
        if tag not in _VOID:
            self.depth -= 1


def _wrapped():
    return [(m["tab"], m["rel"]) for m in _WRAPPED.finditer(INDEX)]


def test_the_admin_tabs_are_mounted_on_demand():
    tabs = [tab for tab, _ in _wrapped()]
    assert len(tabs) >= 20, "the admin includes are no longer wrapped in x-if"
    for heavy in ("assets", "host_groups", "config", "ai", "apps", "hosts"):
        assert heavy in tabs


def test_every_wrapped_admin_partial_has_exactly_one_root_element():
    for tab, rel in _wrapped():
        p = _Roots()
        p.feed((PARTIALS / rel).read_text(encoding="utf-8"))
        assert p.roots and len(p.roots) == 1, f"{rel}: x-if would mount only {p.roots[:1]} of {p.roots}"
        assert p.depth == 0, f"{rel}: unbalanced markup"


def test_each_wrapper_matches_its_partials_own_tab():
    """A copy-paste slip (`adminTab==='ssh'` around oidc.html) would mount the
    wrong tab's content."""
    for tab, rel in _wrapped():
        src = (PARTIALS / rel).read_text(encoding="utf-8")
        own = re.search(r"x-show=\"adminTab ?=== ?'(?P<tab>[a-z_]+)'\"", src)
        assert own and own.group("tab") == tab, f"{rel} is wrapped as '{tab}'"

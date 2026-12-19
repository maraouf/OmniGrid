"""The SSH terminal fills its window, with no black block or light strip.

Seen on the opnsense terminal: under the prompt sat a black block with a
light strip on its right. Two causes, both fixed:

* The stylesheet forced xterm's ``.xterm-viewport`` and ``.xterm-screen`` to
  100% of the box. xterm 6 paints the viewport ``#000`` in its own CSS, so the
  stretched viewport showed as black wherever no row was drawn, and its native
  scrollbar showed as the light strip.
* The resize code divided the box by GUESSED cell metrics (7.85 × 17.5 px),
  ~17% too tall on a Mac (real 7.15 × 15), so it asked for too few rows.

The resize now reads the real cell size from ``.xterm-screen``, which xterm
sizes to exactly cols × rows cells — which is why that element must NOT be
forced to 100% again.
"""
from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
# Comments stripped: they mention the selectors they explain.
CSS = re.sub(r"/\*.*?\*/", "", (ROOT / "static" / "css" / "style.css").read_text(encoding="utf-8"), flags=re.S)
SSH_JS = (ROOT / "static" / "js" / "app-ssh.js").read_text(encoding="utf-8")


def _rules(selector_part: str) -> list[str]:
    return [m.group(0) for m in re.finditer(r"[^{}]*\{[^{}]*\}", CSS)
            if selector_part in m.group(0).split("{", 1)[0]]


def test_xterm_internals_are_not_forced_to_full_size():
    for rule in _rules(".terminal-host"):
        sel = rule.split("{", 1)[0]
        if ".xterm-screen" in sel or ".xterm-viewport" in sel:
            body = rule.split("{", 1)[1]
            assert "100%" not in body, f"xterm sizes this itself: {sel.strip()}"


def test_the_viewport_uses_the_terminal_background_and_hides_its_native_scrollbar():
    rules = [r for r in _rules(".xterm-viewport") if ".terminal-host" in r.split("{", 1)[0]]
    assert rules, "no .terminal-host viewport rule"
    body = " ".join(r.split("{", 1)[1] for r in rules)
    assert "var(--terminal-bg)" in body
    assert "scrollbar-width: none" in body


def test_resize_measures_the_real_cell_size():
    measure = SSH_JS.split("const measureAndResize = () => {", 1)[1].split("\n    };", 1)[0]
    assert "cellSize()" in measure
    assert "/ _MANUAL_CELL_W" not in measure and "/ _MANUAL_CELL_H" not in measure

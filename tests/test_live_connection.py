"""A page that is left lets go of its live-update connection, and takes it up again when shown."""
from __future__ import annotations

import pathlib

from tests.support import run_page

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_leaving_a_page_closes_its_stream_and_coming_back_opens_one(tmp_path) -> None:
    out = run_page(tmp_path, """
    const {page} = make({answer: () => ({})});
    let opened = 0, closed = 0;
    globalThis.EventSource = class { constructor() { opened++; } addEventListener() {} close() { closed++; } };
    const log = [], step = (f) => { f(); log.push([opened, closed, Boolean(page._sse)]); };
    step(() => page._initSSE());
    step(() => page._parkSSE());
    step(() => page._unparkSSE());
    step(() => page._unparkSSE());
    // Live updates switched off by the user stay off.
    step(() => page._disconnectSSE());
    step(() => { page._parkSSE(); page._unparkSSE(); });
    done(log);
    """)
    assert out == [[1, 0, True], [1, 1, False], [2, 1, True], [2, 1, True], [2, 2, False], [2, 2, False]]


def test_the_page_does_so_when_it_is_hidden_and_shown() -> None:
    js = (ROOT / "static/js/app.js").read_text(encoding="utf-8")
    assert "addEventListener('pagehide', () => this._parkSSE())" in js
    assert "addEventListener('pageshow', () => this._unparkSSE())" in js

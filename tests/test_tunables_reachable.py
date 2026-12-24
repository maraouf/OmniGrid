"""Every tunable can be changed in the app.

The Config page shows the keys in its own list, and a save drops a key that
``SettingsIn`` doesn't declare. Settings had been added to ``TUNABLES`` with a
label and documentation but without one of the two, so nobody could change them.
"""
from __future__ import annotations

import json
import pathlib

import pytest

import main
from logic.tuning import TUNABLES

STATIC = pathlib.Path(__file__).resolve().parents[1] / "static"


@pytest.fixture(scope="module")
def ui():
    files = [*(STATIC / "js").rglob("*.js"), *STATIC.glob("*.html"), *(STATIC / "_partials").rglob("*.html")]
    return "".join(p.read_text(encoding="utf-8") for p in files)


def test_every_tunable_is_on_a_page(ui):
    # Quoted, so a key that is the start of a longer one doesn't count.
    assert [k for k in TUNABLES if f"'{k}'" not in ui and f'"{k}"' not in ui and f".{k}" not in ui] == []


def test_every_tunable_can_be_saved():
    assert [k for k in TUNABLES if k not in main.SettingsIn.model_fields] == []


def test_every_tunable_has_a_label():
    en = json.dumps(json.loads((STATIC / "i18n" / "en.json").read_text(encoding="utf-8")))
    assert [k for k in TUNABLES if f'"{k}": {{"label": "' not in en] == []

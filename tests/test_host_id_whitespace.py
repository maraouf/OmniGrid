"""Host ids may not contain spaces — except ones already stored that way.

A host id is the last-resort ping / SSH hostname and a URL path segment.
"Fill from asset" used to set it to the asset's full name, so two live hosts
ended up as "Aqara Hub M3 (Ziad Room)" and "Somfy TaHoma switch". Leading
and trailing spaces were always trimmed; spaces INSIDE the id were not.

New or edited ids with whitespace are now refused (editor and server). An id
already stored with spaces keeps saving: renaming it would detach its sample
history, so that is left to the operator, prompted by a hint.
"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

import main_pkg.hosts_routes as hr


@pytest.fixture
def stored(monkeypatch):
    saved = {}
    monkeypatch.setattr(hr, "_load_hosts_config", lambda: [{"id": "Somfy TaHoma switch"}, {"id": "plex"}])
    monkeypatch.setattr(hr, "set_setting", lambda k, v: saved.__setitem__("v", v))
    monkeypatch.setattr(hr, "_preserve_chip_api_keys", lambda rows: None)
    return saved


def test_a_new_id_with_spaces_is_refused(stored):
    with pytest.raises(HTTPException) as e:
        hr._save_hosts_config([{"id": "plex"}, {"id": "Aqara Camera G100 (Office Room)"}])
    assert e.value.status_code == 400
    assert "Aqara Camera G100 (Office Room)" in str(e.value.detail)
    assert "v" not in stored, "nothing may be written when the save is refused"


def test_an_id_already_stored_with_spaces_keeps_saving(stored):
    out = hr._save_hosts_config([{"id": "Somfy TaHoma switch"}, {"id": "plex"}])
    assert [h["id"] for h in out] == ["Somfy TaHoma switch", "plex"]


def test_surrounding_spaces_are_trimmed_and_label_spaces_collapsed(stored):
    out = hr._save_hosts_config([{"id": "  plex  ", "label": "  Plex   Media\tServer "}])
    assert out[0]["id"] == "plex"
    assert out[0]["label"] == "Plex Media Server"

"""Testing a new host must not run an SNMP walk the operator didn't tick.

Reported: "when adding a new host then click testing, loads forever". The
per-row Test's SNMP gate only consulted the SAVED row, and a new host is not
saved yet — so with an address filled in (Fill from asset now fills it) and
SNMP unticked, the test walked SNMP against that address for up to its 50 s
budget. The editor now sends the row's current ``snmp_enabled``, which wins
over the saved row.
"""
from __future__ import annotations

import asyncio

import pytest

import main_pkg.hosts_routes as hr
from logic import snmp as _snmp


@pytest.fixture
def probes(monkeypatch):
    calls = []

    async def fake_probe(target, **_kw):
        calls.append(target)
        return {"hosts": {}, "error": "stub"}

    monkeypatch.setattr(_snmp, "probe_snmp", fake_probe)
    monkeypatch.setattr(_snmp, "has_snmp_support", lambda: True)
    monkeypatch.setattr(hr, "get_setting", lambda key, default=None: "snmp" if getattr(key, "value", key) == "host_stats_source" else default)
    monkeypatch.setattr(hr, "_load_hosts_config", lambda: [])   # the new host is not saved
    return calls


def _test(body):
    return asyncio.run(hr.api_hosts_test(body, _u=None))


def test_a_new_host_with_snmp_unticked_is_not_walked(probes):
    out = _test({"host_id": "new-host", "address": "10.0.8.36", "snmp_target": "10.0.8.36", "snmp_enabled": False})
    assert probes == [], "an SNMP walk ran although SNMP is not ticked on the row"
    assert out["snmp"] == {"ok": False, "skipped": True, "detail": "per-host SNMP disabled"}


def test_the_editor_sends_the_rows_current_snmp_switch():
    import pathlib
    js = (pathlib.Path(__file__).resolve().parents[1] / "static" / "js" / "app-hosts-editor.js").read_text(encoding="utf-8")
    body = js.split("async testHostRow(idx) {", 1)[1].split("\n  },", 1)[0]
    assert "snmp_enabled: !!(row.snmp && row.snmp.enabled === true)" in body


def test_a_new_host_with_snmp_ticked_is_walked(probes):
    _test({"host_id": "new-host", "address": "10.0.8.36", "snmp_target": "10.0.8.36", "snmp_enabled": True})
    assert probes == ["10.0.8.36"]

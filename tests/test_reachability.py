"""Probe-derived "reachable for" — the uptime fallback for Ping / HTTP-only hosts.

Routers and ONTs watched only by Ping and the HTTP probe showed "—" in the
Hosts uptime column. ``logic/reachability.py`` derives how long such a host
has answered without a break. These tests pin the rules that keep that
number honest: a failing tick or a long gap ends the streak, running out of
history marks it "at least", a down or silent host gets nothing, and an HTTP
error status still counts as the device being up.
"""
from __future__ import annotations

import contextlib
import sqlite3

import pytest

from logic import reachability as r

IV = 60          # sample interval used by the tests
GAP = 3 * IV     # what the module allows between ticks
NOW = 1_000_000


def streak(samples):
    return r.streak_start(samples, now=NOW, max_gap_s=GAP)


def test_streak_runs_back_to_the_newest_failure():
    s = [(NOW - 10, True), (NOW - 70, True), (NOW - 130, False), (NOW - 190, True)]
    assert streak(s) == (NOW - 70, False)


def test_no_failure_in_history_is_flagged_at_least():
    s = [(NOW - 10, True), (NOW - 70, True), (NOW - 130, True)]
    assert streak(s) == (NOW - 130, True)


def test_a_host_that_is_down_now_has_no_streak():
    assert streak([(NOW - 10, False), (NOW - 70, True)]) is None


def test_a_probe_that_stopped_reporting_has_no_streak():
    """No recent sample is no evidence — not proof the host is up."""
    assert streak([(NOW - GAP - 1, True), (NOW - GAP - 61, True)]) is None


def test_a_gap_in_the_history_ends_the_streak():
    """Ping switched off for a day: continuity across the hole is unknown."""
    s = [(NOW - 10, True), (NOW - 70, True), (NOW - 70 - GAP - 1, True)]
    assert streak(s) == (NOW - 70, False)


def test_no_samples_no_streak():
    assert streak([]) is None


@pytest.fixture
def mem_db(monkeypatch):
    conn = sqlite3.connect(":memory:")
    conn.executescript(
        """
        CREATE TABLE ping_samples (ts INTEGER, host_id TEXT, alive INTEGER,
            rtt_ms REAL, rtt_min_ms REAL, rtt_max_ms REAL, loss_pct REAL);
        CREATE TABLE host_http_samples (ts INTEGER, host_id TEXT, url TEXT,
            status_code INTEGER, status_ok INTEGER NOT NULL DEFAULT 0,
            content_match_ok INTEGER NOT NULL DEFAULT 0,
            dns_resolved INTEGER NOT NULL DEFAULT 1);
        """
    )

    @contextlib.contextmanager
    def fake_conn():
        yield conn

    monkeypatch.setattr(r, "db_conn", fake_conn)
    monkeypatch.setattr(r.tuning, "tuning_int", lambda _k: 7)
    monkeypatch.setattr(r.tuning, "resolve_provider_interval", lambda _k: IV)
    import logic.ping_sampler as ps
    monkeypatch.setattr(ps, "sample_interval_seconds", lambda: IV)
    return conn


def test_build_reads_ping_then_http(mem_db):
    mem_db.executemany(
        "INSERT INTO ping_samples (ts, host_id, alive) VALUES (?, ?, ?)",
        [(NOW - 10, "ftth1", 1), (NOW - 70, "ftth1", 1), (NOW - 130, "ftth1", 0),
         (NOW - 10, "down", 0)],
    )
    # HTTP-only host: a 401 at one URL and a refused connection at another
    # in the same tick is still "the device answered".
    mem_db.executemany(
        "INSERT INTO host_http_samples (ts, host_id, url, status_code) VALUES (?, ?, ?, ?)",
        [(NOW - 10, "ont", "https://a", 401), (NOW - 10, "ont", "https://b", None),
         (NOW - 70, "ont", "https://a", None), (NOW - 70, "ont", "https://b", None),
         # ftth1 also has HTTP rows: ping must win.
         (NOW - 10, "ftth1", "https://x", 200), (NOW - 600, "ftth1", "https://x", 200)],
    )
    out = r._build(NOW)
    assert out["ftth1"] == {"since_ts": NOW - 70, "capped": False, "source": "ping"}
    assert out["ont"] == {"since_ts": NOW - 10, "capped": False, "source": "http"}
    assert out["down"] is None, "asked just now, no answer"


def test_the_rebuild_never_runs_on_the_callers_thread(monkeypatch):
    """The map is read inside async request handlers; a 150–190 ms rebuild
    run inline stalled every other request. A stale map must be rebuilt on a
    background thread while the caller gets the current map immediately —
    and only one rebuild may run at a time."""
    import threading
    import time as _t

    started = threading.Event()
    release = threading.Event()
    calls = []

    def slow_build(now):
        calls.append(threading.current_thread().name)
        started.set()
        release.wait(5)
        return {"h": {"since_ts": 1, "capped": False, "source": "ping"}}

    import logic.ping_sampler as ps
    monkeypatch.setattr(ps, "sample_interval_seconds", lambda: 60)
    monkeypatch.setattr(r, "_build", slow_build)
    monkeypatch.setattr(r, "_cache", {"ts": 0.0, "map": {"old": {}}, "building": False})

    t0 = _t.perf_counter()
    first = r.reachable_map()
    assert _t.perf_counter() - t0 < 0.1, "the caller waited for the rebuild"
    assert first == {"old": {}}, "the current map is served while rebuilding"
    assert started.wait(2)
    r.reachable_map()                       # a second caller during the build
    release.set()
    for _ in range(50):
        if not r._cache["building"]:
            break
        _t.sleep(0.02)
    assert calls == ["reachability-rebuild"], "one background rebuild, never inline"
    assert r.reachable_map() == {"h": {"since_ts": 1, "capped": False, "source": "ping"}}


def test_every_host_api_row_carries_the_fields():
    """The row shaper serves the list, the per-host and the legacy endpoints;
    the fields must come from it rather than from one endpoint."""
    import pathlib
    src = (pathlib.Path(__file__).resolve().parents[1] / "main_pkg" / "hosts_merge_routes.py").read_text(encoding="utf-8")
    body = src.split("def _shape_host_api_row(", 1)[1]
    assert "**_reachability_fields(h[\"id\"])" in body

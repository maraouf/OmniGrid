"""What the samplers store, given devices that answer wrongly, partly or never.

A gap in a chart is honest. A flat line made of old numbers, a missing busy hour
or a burst that never happened is not.
"""
from __future__ import annotations

import asyncio
import time

import pytest

from logic import (counter_rate, host_beszel_sampler, host_metrics_sampler, host_pulse_sampler,
                   http_probe, service_sampler, triage)
from tests.support import PRELUDE, run_isolated

GB = 1024 ** 3


@pytest.fixture(autouse=True)
def every_five_minutes(monkeypatch):
    monkeypatch.setattr(counter_rate, "longest_gap", lambda: 900.0)


def test_the_metrics_sampler_still_passes_its_own_check():
    assert host_metrics_sampler._smoke_test() == 0


def test_a_busy_link_is_recorded():
    seen: dict = {}
    counter_rate.pair_rate(seen, "nas", 0, 5, 5)
    # 13 GB in three minutes: a NAS copying at 580 Mbit/s.
    rx, tx = counter_rate.pair_rate(seen, "nas", 180, 5 + GB, 5 + 13 * GB)
    assert tx == pytest.approx(13 * GB / 180) and rx == pytest.approx(GB / 180)


@pytest.mark.parametrize("now, rx, tx", [
    (180, 50, 50),            # counted down: a restart
    (5000, 9000, 9000),       # hours later
    (180, 1000, None),        # half an answer
    (180, 10 ** 18, 10 ** 18),  # nonsense
])
def test_a_reading_that_gives_no_honest_rate_gives_none(now, rx, tx):
    seen: dict = {}
    counter_rate.pair_rate(seen, "h", 0, 1000, 1000)
    assert counter_rate.pair_rate(seen, "h", now, rx, tx) == (None, None)


def test_a_missing_counter_is_not_a_burst_later():
    seen: dict = {}
    counter_rate.pair_rate(seen, "h", 0, 4 * GB, 4 * GB)
    counter_rate.pair_rate(seen, "h", 180, 0, 0)  # the exporter left them out
    rx, _tx = counter_rate.pair_rate(seen, "h", 360, 4 * GB + 360, 4 * GB + 360)
    assert rx == pytest.approx(1.0)

    full = {"host_mem_total": 8 * GB, "host_mem_used": GB}
    net = {"host_net_rx_total": 4 * GB, "host_net_tx_total": 4 * GB}
    _row, prev = host_metrics_sampler._compute_row("h", 0, {**full, "host_disk_read_total": 5, "host_disk_write_total": 5}, None)
    row, _ = host_metrics_sampler._compute_row("h", 180, {**full, **net}, prev)
    assert row and row["net_rx_bps"] is None


@pytest.mark.parametrize("sampler, state", [
    (host_beszel_sampler, {"beszel_status": "down"}),
    (host_pulse_sampler, {"pulse_status": "offline"}),
])
def test_a_dead_machines_last_numbers_are_not_stored_again(monkeypatch, sampler, state):
    stored = []
    numbers = {"host_cpu_percent": 12.0, "host_mem_total": 8 * GB, "host_mem_used": GB}

    async def hub():
        return {"dead": {**numbers, **state}, "alive": numbers}

    async def keep(rows):
        stored.extend(r[1] for r in rows)
        raise asyncio.CancelledError

    name = "beszel" if sampler is host_beszel_sampler else "pulse"
    monkeypatch.setattr(sampler, "_active_providers", lambda: {name})
    monkeypatch.setattr(sampler, f"_curated_{name}_hosts",
                        lambda: [{"id": h, f"{name}_name": h} for h in ("dead", "alive")])
    monkeypatch.setattr(sampler, "_probe_one_tick", hub)
    monkeypatch.setattr(sampler, "_persist_tick", keep)
    monkeypatch.setattr(sampler.tuning, "tuning_int", lambda _k: 300)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(getattr(sampler, f"host_{name}_sampler_loop")())
    assert stored == ["alive"]


async def _endless(_reader, writer):
    """A camera: answers at once and never stops sending."""
    try:
        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: video/mpeg\r\n\r\n")
        while True:
            writer.write(b"frame ")
            await writer.drain()
            await asyncio.sleep(0.02)
    except ConnectionError:
        pass


def test_an_address_that_never_stops_sending_does_not_hold_up_the_round():
    async def three_probes():
        server = await asyncio.start_server(_endless, "127.0.0.1", 0)
        url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/live"
        started = time.monotonic()
        out = [await http_probe.probe_http_health(url, timeout=1, dns_timeout=1),
               await http_probe.probe_http_health(url, timeout=1, dns_timeout=1, content_match="frame"),
               await service_sampler._probe_http(url, 0, 1)]
        server.close()
        return *out, time.monotonic() - started

    plain, found, chip, took = asyncio.run(asyncio.wait_for(three_probes(), 30))
    assert plain["ok"] and found["ok"] and found["content_match_ok"]
    assert took < 8, took
    assert chip["alive"] in (True, False)


@pytest.mark.parametrize("text, kind", [
    ("connect to 10.0.0.5:5000 timed out", "timeout"),
    ("no answer after 1500ms: timed out", "timeout"),
    ("HTTP 503 from the hub", "server-error"),
    ("lookup nas.lan: no such host", "dns"),
])
def test_an_error_is_filed_under_its_real_cause(text, kind):
    assert triage._classify_error(text) == kind


def test_history_keeps_the_newest_readings_and_real_load(tmp_path):
    run_isolated(tmp_path, prelude=PRELUDE, body=r'''
from logic import host_beszel_sampler as b, host_http_sampler as w, ping_sampler as p, db
now = int(time.time())
for i in range(10):
    sql("INSERT INTO host_beszel_samples (ts, host_id, cpu_percent, load_1m) VALUES (?,?,?,?)", now - 100 + i, "h", i, 4.0)
    sql("INSERT INTO ping_samples (ts, host_id, alive, loss_pct) VALUES (?,?,1,0)", now - 100 + i, "h")
    sql("INSERT INTO host_http_samples (ts, host_id, url, status_ok, content_match_ok, dns_resolved) VALUES (?,?,'http://x',1,1,1)", now - 100 + i, "h")
newest = [now - 93, now - 92, now - 91]
assert [r["ts"] for r in b.last_samples("h", 3)] == newest[::-1]
for mod in (b, w, p):
    assert [r["ts"] for r in mod.recent_samples("h", 0, limit=3)] == newest, mod
sql("INSERT INTO host_snapshots (host, ts, data) VALUES ('h', ?, ?)", now, json.dumps({"host_cores": 16}))
from logic import gather; gather.forget_cached_snapshots()
assert b.history_series("h", 1)[-1]["la1_pct"] == 25.0
''')

"""The newest speed test is the latest one, whatever order Speedtest Tracker answers in."""
from __future__ import annotations

import asyncio
import json

import pytest

from logic.apps import speedtest_tracker as st
from tests.support import run_isolated, run_page

# As Speedtest Tracker answers without an order: the oldest first.
ROWS = [{"id": i, "created_at": f"2026-12-{i:02d}T20:10:01.000000+02:00", "healthy": True,
         "data": {"download": {"bandwidth": i * 125_000}, "upload": {"bandwidth": 125_000}, "ping": {"latency": 9}}}
        for i in range(1, 30)]


@pytest.fixture
def asked(monkeypatch):
    seen: list = []

    class Reply:
        status_code = 200

        @staticmethod
        def json():
            return {"data": ROWS}

    class Client:
        def __init__(self, **_kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

        async def get(self, url, headers=None, params=None):
            seen.append(params)
            return Reply()

    monkeypatch.setattr(st, "AppClient", Client)
    monkeypatch.setattr(st, "fetch_preamble", lambda *_a: ("http://speedtest.invalid", None))
    st._data_cache.clear()
    return seen


def _fetch(**kw):
    return asyncio.run(st.fetch_data({"id": "h"}, {"api_key": "k"}, host_id="h", service_idx=0, **kw))


def test_the_latest_result_is_the_newest(asked) -> None:
    out = _fetch()
    assert out["latest"]["ts"].startswith("2026-12-29") and round(out["latest"]["download"]) == 29
    assert round(out["averages"]["download"], 1) == 24.5  # the last ten, 20 to 29
    days = [p["ts"] for p in out["series"]]
    assert days == sorted(days)  # the chart runs from old to new


def test_it_asks_for_the_newest_first_in_every_release_s_words(asked) -> None:
    _fetch()
    assert asked == [{"sort": "-created_at", "per_page": 60, "page[size]": 60}]


def test_a_long_read_for_the_history_is_not_the_card_s(asked) -> None:
    _fetch(count=500)
    assert asked[0]["per_page"] == 500 and not st._data_cache


def test_a_failed_test_is_no_part_of_the_average(asked, monkeypatch) -> None:
    failed = {"id": 30, "created_at": "2026-12-30T20:10:01.000000+02:00", "status": "failed", "healthy": False, "data": {}}
    monkeypatch.setattr("tests.test_speedtest_latest.ROWS", [*ROWS, failed])
    out = _fetch()
    assert out["latest"]["download"] == 0  # the newest test is the failed one
    assert round(out["averages"]["download"], 1) == 24.5


def test_the_chart_breaks_at_a_failed_test_and_keeps_true_distances(tmp_path) -> None:
    out = run_page(tmp_path, """
    const {page} = make({answer: () => ({})});
    const day = (d, down) => ({ts: `2026-12-${d}T12:00:00Z`, download: down, upload: down / 2, ping: 53});
    const data = {series: [day(10, 974), day(11, 500), day(12, 0), day(20, 800)],
      trend: {series: [900, 800], series_upload: [500, 400], series_ping: [50, 53], bucket_days: 3,
        series_from: [100000, 900000], series_to: [300000, 1100000]}};
    const c = page.speedtestChart(data, 'recent'), l = page.speedtestChart(data, 'long');
    done({x: c.points.map(p => p.x), top: c.top, pingTop: c.pingTop, down: c.down, failed: c.failed, n: c.failedCount,
      same: page.speedtestChart(data, 'recent') === c, long: [l.days, l.from, l.to, l.last.from, l.points.length],
      none: page.speedtestChart({series: [day(10, 1)]}, 'recent'),
      at: page.speedtestPointAt({clientX: 95, currentTarget: {getBoundingClientRect: () => ({left: 0, width: 100})}}, c).down,
      url: [{url: 'https://st.example/'}, {url: 'https://st.example/admin'}, {url: ''},
        {url: '', host_address: 'st.example', port_results: [{port: 1, protocol: 'tcp'}, {port: 5050, protocol: 'http', open_url: true, probe_path: '/'}]},
      ].map(i => page.speedtestFailedUrl(i))});
    """)
    assert out["x"] == [0, 100, 200, 1000]
    assert (out["top"], out["pingTop"], out["n"], out["same"], out["none"], out["at"]) == (1000, 60, 1, True, None, 800)
    assert out["down"] == "M0,2.6L100,50.0M1000,20.0" and out["failed"] == "M200,100V88"
    assert out["long"] == [3, 200000, 1000000, 900000, 2]
    link = "/admin/results?filters%5Bstatus%5D%5Bvalues%5D%5B0%5D=failed"
    # An entry without an address of its own opens through its port.
    assert out["url"] == ["https://st.example" + link, "https://st.example" + link, "", "http://st.example:5050" + link]


def test_the_long_history_uses_every_result(tmp_path) -> None:
    """It used to pick 90 days out of a year and leave the others out."""
    out = json.loads(run_isolated(tmp_path, """
import json, time
from logic import schema
from logic.db import db_conn
import main
from logic.apps.speedtest_tracker_sampler import trend_summary
schema.init_db()
day0 = int(time.time()) // 86400 * 86400 - 99 * 86400
with db_conn() as c:
    c.executemany("INSERT INTO speedtest_samples (ts, host_id, service_idx, download, upload, ping, jitter, packet_loss) VALUES (?, 'h', 0, ?, 5, 9, 0, 0)",
                  [(day0 + d * 86400 + 3600, 0 if d == 50 else 100 + d % 3) for d in range(100) if not 20 <= d < 30])
    c.commit()
t = trend_summary("h", 0)
print("OUT" + json.dumps([t["bucket_days"], len(t["series"]), len(t["series_ping"]), set(t["series"]) == {101.0}, t["failed_count"],
                          t["series_from"][0] - day0, max(b - a for a, b in zip(t["series_to"], t["series_from"][1:])) // 86400]))
""").split("OUT")[1])
    assert out[:3] == [3, 31, 31] and out[4:] == [1, 3600, 11], out

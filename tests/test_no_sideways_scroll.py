"""Admin and Stats tables adapt to the width, and the samples chart has readable dates."""
from __future__ import annotations

import json
import pathlib
import re

import pytest

from tests.support import run_isolated, run_page

ROOT = pathlib.Path(__file__).resolve().parent.parent
PARTIALS = sorted(p for d in ("admin", "stats") for p in (ROOT / "static/_partials" / d).glob("*.html"))


@pytest.mark.parametrize("path", PARTIALS, ids=lambda p: f"{p.parent.name}-{p.stem}")
def test_no_table_sits_in_a_sideways_scroller(path) -> None:
    html = re.sub(r"<!--.*?-->", "", path.read_text(encoding="utf-8"), flags=re.S)
    assert "overflow-x-auto" not in html
    # A table that turns into cards names every cell but the first and its actions.
    for table in re.findall(r'<table\b[^>]*class="row-table w-full.*?</table>', html, flags=re.S):
        head, body = table.split("</thead>", 1)
        row = re.search(r"<template x-for.*?</template>\s*(?=<tr x-show|</tbody>)", body, flags=re.S)
        assert row
        cells = re.findall(r"<td\b[^>]*", row[0])
        assert len(cells) == len(re.findall(r"<th\b(?!ead)", head))
        named = ["data-label" in c for c in cells]
        assert not named[0] and all(named[1:-1]), path.name


def test_a_session_names_its_device(tmp_path) -> None:
    out = run_page(tmp_path, """
    const {page} = make({answer: () => ({})});
    const show = (platform, browser, user_agent) => page.sessionDevice({device: {platform, browser}, user_agent});
    done([show('Mac', 'Chrome', 'Mozilla/5.0 long'), show('Other', 'Other', 'python-httpx/0.29.0'),
      page.sessionDevice({user_agent: ''})]);
    """)
    assert "Chrome" in out[0].title() and "Mozilla" not in out[0]
    assert out[1:] == ["python-httpx/0.29.0", "—"]


def test_ninety_days_are_thirteen_weeks(tmp_path) -> None:
    """Rows were counted per day and the empty bars filled in per week: 92 bars."""
    # In UTC: rows 24 hours apart are one a day only where the clocks never change.
    out = json.loads(run_isolated(tmp_path, """
import json, os, time
os.environ["TZ"] = "UTC"
getattr(time, "tzset", lambda: None)()  # Windows has none
from logic import schema
from logic.db import db_conn
import main
from main_pkg.admin_stats_routes import _compute_admin_stats_samples as samples
schema.init_db()
now = int(time.time())
with db_conn() as c:
    c.executemany("INSERT INTO ping_samples (ts, host_id, alive, rtt_ms) VALUES (?, 'a', 1, 1)",
                  [(now - d * 86400 - 60,) for d in range(89)])
    c.commit()
res = {r: samples(r)["bucket_totals"] for r in ("90d", "30d", "7d", "24h")}
print("OUT" + json.dumps({r: [len(b), sum(x["total"] for x in b), max(x["total"] for x in b),
                                [x["date"] for x in b] == sorted({x["date"] for x in b})] for r, b in res.items()}))
""").split("OUT")[1])
    assert out["90d"] == [13, 89, 7, True]
    assert out["30d"][0] in (30, 31) and out["30d"][1:] == [30, 1, True]
    assert out["7d"][1] == 7 and out["24h"][1] == 1


def test_the_samples_chart_labels_do_not_touch(tmp_path) -> None:
    out = run_page(tmp_path, """
    const {page} = make({answer: () => ({})});
    page.me = {ui_prefs: {}};
    const day = i => new Date(Date.UTC(2026, 8, 28 + i)).toISOString().slice(0, 10);
    const draw = (n, step, range, format) => { page.me.ui_prefs.datetime_format = format;
      const svg = page._renderSamplesBucketChartBuild(Array.from({length: n}, (_, i) => ({date: day(i * step), total: i})), range);
      return {turned: svg.includes('rotate('), at: [...svg.matchAll(/x="([\\d.]+)" y="212"[^>]*>([^<]*)</g)].map(m => [Number(m[1]), m[2]])}; };
    done({weeks: draw(13, 7, '90d', 'dd/MM/yyyy, HH:mm'), month: draw(31, 1, '30d', 'dd/MM/yyyy, HH:mm'),
      long: draw(13, 7, '90d', 'EEEE dd MMMM yyyy, HH:mm'), one: draw(1, 1, '7d', 'dd/MM/yyyy, HH:mm')});
    """, {"TZ": "America/New_York"})
    for name, chart in out.items():
        assert not chart["turned"] and chart["at"], name
        for (x1, a), (x2, b) in zip(chart["at"], chart["at"][1:]):
            assert x2 - x1 > (len(a) + len(b)) / 2 * 6, (name, a, b)
    # A day keeps its own name west of Greenwich.
    assert out["one"]["at"][0][1] == "28/09/2026"
    # The newest bar is always named, and a week by both its ends.
    assert out["weeks"]["at"][-1][1] == "21/12 – 27/12"
    assert out["month"]["at"][-1][1] == "28/10/2026"


def test_a_day_starts_at_midnight_in_omnigrid_s_time_zone(tmp_path) -> None:
    """Days were cut at midnight UTC, so an evening in New York was already tomorrow."""
    out = json.loads(run_isolated(tmp_path, """
import calendar, json
from logic import schema
from logic.db import set_setting
from logic.settings_keys import Settings
import main
from main_pkg.admin_stats_routes import _bar_at, _stats_bars
schema.init_db()
set_setting(Settings.SCHEDULER_TIMEZONE, "America/New_York")
now = calendar.timegm((2026, 12, 30, 2, 0, 0))  # still the 29th there
res = {}
for name, step, days in (("week", 7 * 86400, 90), ("day", 86400, 7)):
    bars = _stats_bars(step, now - days * 86400, now)
    res[name] = [len(bars), bars[0][1], bars[-1][1], bars[-1][0], bars[_bar_at(bars, now)][1],
                 bars[_bar_at(bars, bars[1][0] - 1)][1]]
res["hours"] = [b[1] for b in _stats_bars(3600, now - 3600, now)]
print("OUT" + json.dumps(res))
""").split("OUT")[1])
    assert out["day"] == [8, "2026-12-22", "2026-12-29", 1798520400, "2026-12-29", "2026-12-22"]
    assert out["week"][:3] == [13, "2026-09-30", "2026-12-23"]
    assert out["hours"] == ["2026-12-30T01:00", "2026-12-30T02:00"]


def test_traffic_is_averaged_over_the_time_that_was_measured(tmp_path) -> None:
    """Today's figure was divided by a whole day, however early it was."""
    out = json.loads(run_isolated(tmp_path, """
import asyncio, json, time
from logic import schema
from logic.db import db_conn
import main
from main_pkg.admin_stats_routes import api_admin_stats_network as page
schema.init_db()
now = int(time.time())
with db_conn() as c:
    c.executemany("INSERT INTO host_net_samples (ts, host_id, rx_bytes_per_s, tx_bytes_per_s) VALUES (?, 'a', 100, 50)",
                  [(now - i * 300,) for i in range(1, 500)])
    c.commit()
out = asyncio.run(page(hours=168, _admin=None))
print("OUT" + json.dumps([[round(p["rx_bps"]), round(p["tx_bps"]), p["date"][:2]] for p in out["timeseries"]]))
""").split("OUT")[1])
    assert len(out) >= 2 and all(p == [100, 50, "20"] for p in out), out


@pytest.mark.parametrize("path", sorted((ROOT / "static/_partials/admin").glob("*.html")), ids=lambda p: p.stem)
def test_an_admin_page_uses_its_whole_width(path) -> None:
    """Prayer Times stopped at half the page. Only a dialog has a width of its own."""
    for tag in re.findall(r"<[a-z]+\b[^>]*\bmax-w-\[[4-9]\d\dpx\][^>]*>", path.read_text(encoding="utf-8")):
        assert "panel--float" in tag, tag

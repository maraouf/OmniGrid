"""Forgejo's contributions calendar: a square per day of the last 12 months."""
from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

from logic import schedules
from logic.apps import forgejo
from tests.support import run_page

CAIRO = ZoneInfo("Africa/Cairo")
NOW = datetime(2027, 1, 1, 20, 0, tzinfo=CAIRO).timestamp()  # a Friday


def _at(*when) -> int:
    return int(datetime(*when, tzinfo=CAIRO).timestamp())


def test_a_year_of_days_in_the_home_time_zone(monkeypatch) -> None:
    monkeypatch.setattr(schedules, "_scheduler_tz", lambda: CAIRO)
    year = forgejo._heatmap_year([
        {"timestamp": _at(2027, 1, 1, 0, 15), "contributions": 2},  # still 31 December in UTC
        {"timestamp": _at(2027, 1, 1, 19, 0), "contributions": 3},
        {"timestamp": _at(2026, 12, 30, 12, 0), "contributions": 4},
        {"timestamp": _at(2025, 11, 1, 12, 0), "contributions": 99},  # before the calendar
    ], NOW)
    first = date.fromisoformat(year["from"])
    assert first == date(2025, 12, 28) and first.isoweekday() == 7
    assert len(year["counts"]) == 52 * 7 + 6
    assert year["counts"][-3:] == [4, 0, 5] and sum(year["counts"]) == 9
    assert forgejo._heatmap_year([], NOW) is None


def test_the_calendar_on_the_page(tmp_path) -> None:
    out = run_page(tmp_path, """
    const {page} = make();
    const counts = Array(370).fill(0);
    [1, 2, 3, 4, 5, 6, 7, 900].forEach((n, i) => { counts[100 + i] = n; });
    const days = {from: '2025-12-28', counts};
    const cal = page.appsCalendar(days);
    const squares = cal.levels.map(p => (p.match(/M/g) || []).length);
    const box = {currentTarget: {getBoundingClientRect: () => ({left: 0, top: 0, width: 528, height: 68})}};
    const on = (x, y) => page.appsCalendarDayAt({...box, clientX: x, clientY: y}, cal);
    const d = on(143, 23);  // week 14, row 2 = day 100
    done({squares, total: cal.total, same: page.appsCalendar(days) === cal, count: d.count, day: new Date(d.ts * 1000).toDateString(),
      future: on(525, 65), months: cal.months.length, first: cal.months[0], week: cal.weekdays,
      none: [page.appsCalendar(null), page.appsCalendar({from: '2025-12-28', counts: []})],
      label: [page.forgejoDayLabel(d), page.forgejoDayLabel({...d, count: 0})]});
    """, {"TZ": "America/New_York"})
    # One exceptional day doesn't push the others into one shade.
    assert out["squares"] == [362, 2, 2, 2, 2]
    assert (out["total"], out["count"], out["day"]) == (928, 1, "Tue Apr 07 2026")
    assert out["same"] is True and out["future"] is None and out["none"] == [None, None]
    assert out["months"] == 12 and out["first"]["week"] == 0 and out["week"] == ["Mon", "Wed", "Fri"]
    assert out["label"][0].startswith("apps.forgejo.day_one · ") and out["label"][1].startswith("apps.forgejo.day_none")

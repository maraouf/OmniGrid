"""History totals per calendar day, notifications marked read by type, their
display names, and the number shortcuts."""
from __future__ import annotations

import json
import pathlib
import re

from tests.support import run_isolated

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_day_totals_cover_the_whole_day_in_the_viewers_zone(tmp_path: pathlib.Path) -> None:
    run_isolated(tmp_path, r'''
import datetime as dt
from zoneinfo import ZoneInfo
sql("DELETE FROM history")
def add(y, m, d, h, op, status, actor="a"):
    ts = dt.datetime(y, m, d, h, tzinfo=dt.timezone.utc).timestamp()
    sql("INSERT INTO history (ts, op_type, target_kind, target_name, status, duration, events, actor)"
        " VALUES (?,?,?,?,?,?,?,?)", ts, op, "stack", "web", status, 1.0, "[]", actor)
add(2026, 3, 1, 23, "update_stack", "success")       # already 2 March in Cairo
add(2026, 3, 2, 8, "update_container", "success")
add(2026, 3, 2, 9, "update_stack", "error")
add(2026, 3, 2, 10, "restart_service", "success", "b")
def days(**q):
    r = c.get("/api/history", params={"stack": "", **q}); assert r.status_code == 200, r.text
    return r.json()["days"]
utc = days(tz="UTC")
assert utc == [{"day": "2026-03-02", "total": 3, "updates": 1, "failed": 1},
               {"day": "2026-03-01", "total": 1, "updates": 1, "failed": 0}], utc
assert days(tz="Africa/Cairo") == [{"day": "2026-03-02", "total": 4, "updates": 2, "failed": 1}]
# A page that shows one row of a day still reports the whole day...
assert days(tz="UTC", limit=1) == utc[:1]
# ...but only what the filters let through.
assert days(tz="UTC", actor="b") == [{"day": "2026-03-02", "total": 1, "updates": 0, "failed": 0}]
# The search box finds what a row shows: its action (as the page spells it or as
# it is stored) and who did it.
assert days(tz="UTC", q="restart service") == days(tz="UTC", q="restart_service") == days(tz="UTC", actor="b")
assert days(tz="UTC", q="nobody") == []
# No zone, or one nobody knows: no totals, not an error.
assert days() == [] and days(tz="Mars/Olympus") == [] and days(tz="../etc") == []
''')


def test_mark_one_type_read_leaves_the_others(tmp_path: pathlib.Path) -> None:
    run_isolated(tmp_path, r'''
sql("DELETE FROM notifications")
for ev in ("host_paused", "host_paused", "schedule_failed"):
    sql("INSERT INTO notifications (ts, event, severity, title, body) VALUES (1, ?, 'info', 't', 'b')", ev)
r = J("POST", "/api/notifications/read-all?event=host_paused")
assert r.json() == {"count": 2, "unread_count": 1}, r.text
assert sql("SELECT event FROM notifications WHERE read_at IS NULL") == [("schedule_failed",)]
assert J("POST", "/api/notifications/read-all").json() == {"count": 1, "unread_count": 0}
''')


def test_every_notification_type_has_a_name(tmp_path: pathlib.Path) -> None:
    body = "from logic.ops import NOTIFY_EVENT_NAMES\nprint(json.dumps(list(NOTIFY_EVENT_NAMES)))\n"
    out = run_isolated(tmp_path, body, prelude="import json, os, sys\nsys.path.insert(0, os.getcwd())\n")
    events = json.loads(out)
    names = json.loads((ROOT / "static/i18n/en.json").read_text(encoding="utf-8"))["notifications"]["event_names"]
    assert events
    assert not [e for e in events if not names.get(e)]


def test_number_shortcuts_follow_the_menu() -> None:
    js = (ROOT / "static/js/app-keyboard.js").read_text(encoding="utf-8")
    assert "this.navItems()" in js
    labels = json.loads((ROOT / "static/i18n/en.json").read_text(encoding="utf-8"))["hotkeys"]["items"]
    admin = (ROOT / "static/js/app-admin.js").read_text(encoding="utf-8")
    start = admin.index("  navItems() {")
    views = re.findall(r"\['(?P<view>\w+)', this\.t\(", admin[start:admin.index("    ];", start)])
    assert len(views) == 6
    assert not [v for v in views if not labels.get(f"view_{v}")]

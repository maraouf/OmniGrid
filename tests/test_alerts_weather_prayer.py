"""Alerts, weather and prayer times when a service refuses, stalls or sends junk."""
from __future__ import annotations

import asyncio
from datetime import datetime
from zoneinfo import ZoneInfo

import httpx
import pytest

from logic import logs, ops, prayer_reminders, prayer_times, weather

KEY = "0123456789abcdef0123456789"


def replies(monkeypatch, module, answer):
    real = httpx.AsyncClient
    monkeypatch.setattr(module.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(answer), **kw))


@pytest.mark.parametrize("status, body, says", [
    (401, {"error": {"code": 2006, "message": "API key is invalid."}}, "API key is invalid."),
    (500, None, "HTTP 500"),
    (200, "<html>sign in</html>", "isn't weather data"),
    (200, ["odd"], None),
])
def test_the_weather_key_is_never_shown(monkeypatch, capsys, status, body, says):
    monkeypatch.setattr(weather, "get_setting", lambda *_a: KEY)
    monkeypatch.setattr(weather, "base_url", lambda: "https://weather.example")
    monkeypatch.setattr(weather, "provider", lambda: "weatherapi")
    monkeypatch.setattr(weather, "is_enabled", lambda: True)
    monkeypatch.setattr(weather, "_fetch_timeout", lambda: 2.0)
    replies(monkeypatch, weather, lambda _r: httpx.Response(
        status, text=body) if isinstance(body, str) or body is None else httpx.Response(status, json=body))
    out = asyncio.run(weather.fetch(1.0, 2.0))
    if says:
        assert says in out["error"]
    assert KEY not in str(out) + capsys.readouterr().out


def test_a_key_in_an_address_is_hidden_from_the_assistant():
    assert KEY not in logs.redact_secrets(f"GET https://x.example/a.json?key={KEY}&q=1 failed")


def day(isha: str) -> dict:
    times = {"Fajr": "02:40", "Sunrise": "04:50", "Dhuhr": "13:00", "Asr": "17:20",
             "Maghrib": "22:05", "Isha": isha}
    return prayer_times._normalise({"data": {"timings": times, "date": {"gregorian": {"date": "21-06-2026"}},
                                             "meta": {"timezone": "Europe/Oslo"}}},
                                   lat=60, lon=10, label="", method=3, school=0, fetched_at=0)


def test_isha_after_midnight_is_the_same_night():
    body = day("00:34")
    late = int(datetime(2026, 6, 21, 23, 50, tzinfo=ZoneInfo("Europe/Oslo")).timestamp())
    assert prayer_times._compute_next(body["timings"], late)["key"] == "isha"
    assert body["timings"]["isha"]["ts"] - late == 44 * 60
    # Twenty past twelve: Isha is still to come, so this day's times still count.
    assert prayer_times._cached_body_date_stale(body, late + 30 * 60) is False
    assert prayer_times._cached_body_date_stale(body, late + 60 * 60) is True
    assert prayer_times._cached_body_date_stale(day("23:30"), late + 11 * 60) is True


def test_a_reminder_that_did_not_arrive_is_sent_again(monkeypatch):
    now, said, sent = 1_000_000, [], set()
    results = [{"sent": [], "failed": {"telegram": "down"}, "skipped": ""},
               {"sent": ["telegram"], "failed": {}, "skipped": ""}]

    async def notify(_title, body, **_kw):
        said.append(body)
        return results.pop(0)

    async def times(*_a, **_k):
        return {"configured": True, "gregorian": {"date": "2026-01-01"},
                "timings": {"asr": {"name": "Asr", "time": "15:00", "ts": now + 600}}}

    monkeypatch.setattr(ops, "notify", notify)
    monkeypatch.setattr(prayer_reminders._pt, "fetch", times)
    monkeypatch.setattr(prayer_reminders, "_located_users",
                        lambda: [{"username": "alex", "lat": 1, "lon": 2, "label": ""}])
    monkeypatch.setattr(prayer_reminders, "_format_prayer_time", lambda _u, t: t)
    monkeypatch.setattr(prayer_reminders, "_already_sent", lambda *a: a in sent)
    monkeypatch.setattr(prayer_reminders, "_mark_sent", lambda *a: sent.add(a))
    for later in (0, 420, 450):
        asyncio.run(prayer_reminders._send_due(10, now + later))
    # The second one says what is really left, and there is no third.
    assert [s.rsplit("in ", 1)[1] for s in said] == ["10 minutes", "3 minutes"]


def test_a_channel_that_was_never_set_up_is_not_a_failed_alert(monkeypatch):
    async def in_app(**_kw):
        return {"ok": True}

    async def unset(**_kw):
        return {"ok": False, "skipped": "no_url"}

    async def refused(**_kw):
        return {"ok": False, "status": 500, "detail": "Apprise answered HTTP 500"}

    monkeypatch.setattr(ops, "_is_medium_enabled", lambda _m: True)
    monkeypatch.setattr(ops, "NOTIFY_MEDIUMS", {"app": in_app, "apprise": unset})
    assert asyncio.run(ops.notify("t", "b")) == {"sent": ["app"], "failed": {}, "skipped": ""}
    monkeypatch.setattr(ops, "NOTIFY_MEDIUMS", {"apprise": unset})
    assert "set up" in asyncio.run(ops.notify("t", "b"))["skipped"]
    monkeypatch.setattr(ops, "NOTIFY_MEDIUMS", {"app": in_app, "apprise": refused})
    assert asyncio.run(ops.notify("t", "b"))["failed"] == {"apprise": "Apprise answered HTTP 500"}

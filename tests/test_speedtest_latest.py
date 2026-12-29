"""The newest speed test is the latest one, whatever order Speedtest Tracker answers in."""
from __future__ import annotations

import asyncio

import pytest

from logic.apps import speedtest_tracker as st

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

"""What an AI call costs: the model's own price on the day, and "unknown" when there is none."""
from __future__ import annotations

import asyncio
import calendar
import json

from logic import ai
from tests.support import run_isolated, run_page

LAST_DAY = calendar.timegm((2026, 12, 31, 23, 59, 59))
M = 1_000_000


def test_the_price_is_that_model_s_on_that_day() -> None:
    cost = ai.compute_cost_usd
    assert cost("gemini", "gemini-3.8-flash", M, M, LAST_DAY) == 4.5
    assert cost("gemini", "gemini-3.8-flash", M, M, LAST_DAY + 1) == 9.0
    assert cost("claude", "claude-sonnet-5-6", M, M) == 12.0
    assert cost("claude", "claude-opus-4-7-20260101", M, 0) == 5.0
    assert cost("claude", "claude-opus-4-1", M, 0) == 15.0


def test_a_long_prompt_has_its_own_price() -> None:
    assert ai.compute_cost_usd("claude", "claude-haiku-5-5", 100_000, 0) == 0.01
    assert ai.compute_cost_usd("claude", "claude-haiku-5-5", 200_000, 0) == 0.1


def test_a_model_without_a_price_has_no_cost() -> None:
    assert ai.compute_cost_usd("gemini", "gemini-99", M, M) is None
    assert ai.compute_cost_usd("", "", 1, 1) is None


def test_gemini_thinking_counts_as_output(monkeypatch) -> None:
    class Reply:
        status_code = 200

        @staticmethod
        def json():
            return {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "hi"}]}}],
                    "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 3, "thoughtsTokenCount": 40}}

    class Client:
        def __init__(self, **_kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

        async def post(self, *_a, **_kw):
            return Reply()

    monkeypatch.setattr(ai.httpx, "AsyncClient", Client)
    out = asyncio.run(ai._chat_gemini("k", "gemini-3.8-flash", "", "q", "", 100, 5.0))
    assert out["tokens"] == {"prompt": 10, "completion": 43}


def test_stored_calls_are_priced_again_and_unknown_stays_unknown(tmp_path) -> None:
    out = json.loads(run_isolated(tmp_path, """
import asyncio, json, time
from logic import migrations, schema
from logic.db import db_conn
import main
from main_pkg.admin_stats_routes import api_admin_stats_ai_cost as page
schema.init_db()
now = int(time.time())
with db_conn() as c:
    for model, provider, cost in (("gemini-3.6-flash", "gemini", None), ("claude-sonnet-5-6", "claude", 9.0),
                                  ("gemini-99", "gemini", None), ("old-one", "claude", 0.5)):
        c.execute("INSERT INTO ai_jobs (ts, provider, model, kind, status, prompt_tokens, completion_tokens, total_tokens, cost_usd)"
                  " VALUES (?, ?, ?, 'palette', 'success', 1000000, 0, 1000000, ?)", (now - 60, provider, model, cost))
    migrations._migration_010_price_ai_calls_again(c)
    c.commit()
rows = asyncio.run(page(range="30d", _admin=None))["tokens_by_provider_model"]
print("OUT" + json.dumps({r["model"]: r["cost_usd"] for r in rows}))
""").split("OUT")[1])
    assert out.pop("gemini-3.6-flash") in (0.75, 1.5)
    assert out == {"claude-sonnet-5-6": 2.0, "gemini-99": None, "old-one": 0.5}


def test_an_unknown_cost_is_a_dash(tmp_path) -> None:
    out = run_page(tmp_path, """
    const {page} = make({answer: () => ({})});
    done([page.aiFormatCost(null), page.aiFormatCost(0.6096)]);
    """)
    assert out == ["—", "$0.6096"]


def test_a_day_without_a_call_keeps_its_place(tmp_path) -> None:
    """The 13th stood right beside the 29th, as if nothing lay between them."""
    out = json.loads(run_isolated(tmp_path, """
import asyncio, json, time
from datetime import date
from logic import schema
from logic.db import db_conn
import main
from main_pkg.admin_stats_routes import api_admin_stats_ai_cost as page
schema.init_db()
ask = lambda r: asyncio.run(page(range=r, _admin=None))["avg_response_time_trend"]
before = ask("30d")
now = int(time.time())
with db_conn() as c:
    for days, ms in ((16, 2000), (16, 4000), (0, 15000)):
        c.execute("INSERT INTO ai_jobs (ts, provider, model, kind, status, response_time_ms) VALUES (?, 'claude', 'm', 'palette', 'success', ?)",
                  (now - days * 86400, ms))
    c.commit()
rows = ask("30d")
days = [date.fromisoformat(r["date"]) for r in rows]
print("OUT" + json.dumps([before, {(b - a).days for a, b in zip(days, days[1:])} == {1}, len(ask("90d")),
                          [(len(rows) - 1 - i, r["avg_ms"], r["jobs"]) for i, r in enumerate(rows) if r["jobs"]],
                          {r["avg_ms"] for r in rows if not r["jobs"]} == {None}]))
""").split("OUT")[1])
    assert out == [[], True, 13, [[16, 3000.0, 2], [0, 15000.0, 1]], True]

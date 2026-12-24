"""The assistant, with its provider replaced by a script of replies.

Each check asks a question through the real route and looks at what the page
would act on, what the model was sent, and what was written down.
"""
from __future__ import annotations

import asyncio
import html
import json
import re

import httpx
import pytest

from logic import ai, ai_extras, notify_telegram
from tests.support import PRELUDE, run_isolated

ASSISTANT = PRELUDE + r'''
from logic import ai, db
db.set_setting("ai_enabled", "true")
db.set_setting("ai_active_provider", "gemini")
for p in ("gemini", "claude"):
    db.set_setting(f"ai_provider_{p}_enabled", "true")
    db.set_setting(f"ai_provider_{p}_api_key", "k-" + p)
    db.set_setting(f"ai_provider_{p}_model", p + "-model")
db.set_setting("hosts_config", json.dumps([
    {"id": "h1", "label": "web01", "enabled": True},
    {"id": "h2", "label": "plexserver", "enabled": True}]))
SENT = []
def script(*replies):
    left = list(replies); SENT.clear()
    async def answer(provider, *, prompt, **_kw):
        SENT.append((provider, prompt))
        r = left.pop(0)
        return r if isinstance(r, dict) else {
            "ok": True, "status": 200, "text": r, "provider": provider,
            "tokens": {"prompt": 100, "completion": 10}, "response_time_ms": 5}
    ai.ask_provider = answer
def ask(q):
    r = J("POST", "/api/ai/palette", {"query": q, "context": {}})
    assert r.status_code == 200, r.text
    return r.json()
'''


def test_everything_written_after_the_action_line_is_used(tmp_path):
    run_isolated(tmp_path, prelude=ASSISTANT, body=r'''
script("Rebooting it.\nACTION: reboot_host\nACTION_HOSTS: web01\nMEMORY: web01 needs a slow reboot")
a = ask("restart that web box")
assert a["actions"] == ["reboot_host"] and a["action_hosts"] == ["h1"], a
assert a["text"].strip() == "Rebooting it.", a["text"]
assert a["memories_saved"] == ["web01 needs a slow reboot"], a

script("Moving it.\nACTION: retag_image\nACTION_ITEM: plex\nACTION_TAG: latest")
a = ask("use the latest tag for plex")
assert (a["action_item"], a["action_tag"]) == ("plex", "latest"), a
''')


def test_a_docker_update_never_becomes_an_update_of_a_machine(tmp_path):
    run_isolated(tmp_path, prelude=ASSISTANT, body=r'''
script("I'll update every stack.\nACTION: update_all_stacks")
assert "osupdate_host" not in (ask("update all stacks").get("actions") or [])
script("Plex is already current on plexserver.")
assert not ask("update plex").get("actions")
script("On it.")
a = ask("update web01 and reboot")
assert a["actions"] == ["osupdate_host"] and a["action_hosts"] == ["h1"], a
assert a["action_data"] == {"reboot": True, "firmware": False}, a
''')


def test_a_second_lookup_reaches_the_model(tmp_path):
    run_isolated(tmp_path, prelude=ASSISTANT, body=r'''
sql("INSERT INTO host_failure_events (ts, host_id, provider, kind, error) VALUES (?,?,?,?,?)",
    time.time() - 60, "h1", "ping", "paused", "no answer for an hour")
script('Looking.\nTOOL: get_recent_history\nTOOL_ARGS: {}',
       'One more look.\nTOOL: get_failure_events\nTOOL_ARGS: {"host_id": "web01"}',
       "web01 stopped answering an hour ago.")
a = ask("why is web01 red?")
assert len(SENT) == 3, len(SENT)
assert "no answer for an hour" in SENT[2][1]
assert a["text"] == "web01 stopped answering an hour ago.", a["text"]
job = sql("SELECT provider, model, prompt_tokens, completion_tokens FROM ai_jobs")
assert job == [("gemini", "gemini-model", 300, 30)], job
''')


def test_the_provider_that_answered_is_the_one_recorded(tmp_path):
    run_isolated(tmp_path, prelude=ASSISTANT, body=r'''
db.set_setting("ai_fallback_enabled", "true")
db.set_setting("ai_fallback_order", "claude")
script({"ok": False, "status": 503, "provider": "gemini", "detail": "busy"}, "Hello.")
a = ask("hi there")
assert a["ok"] and a.get("fallback_used") is True, a
job = sql("SELECT provider, model FROM ai_jobs")
assert job == [("claude", "claude-model")], job
''')


def test_lookups_find_what_is_there(tmp_path):
    run_isolated(tmp_path, prelude=ASSISTANT, env={"LOG_DIR": str(tmp_path / "logs")}, body=r'''
from logic import ai_extras as x, logs
now = int(time.time())
stamp = lambda s: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(s))
path = logs._today_log_path()
os.makedirs(os.path.dirname(path), exist_ok=True)
with open(path, "a", encoding="utf-8") as f:
    f.write(f"{stamp(now - 50)} ERROR [demoapp] login failed Authorization: Bearer abcdef0123456789abcdef\n")
    for _ in range(3000):
        f.write(f"{stamp(now - 5)} INFO  [demoapp] all fine\n")
got = x._tool_get_recent_logs({"hours": 1, "severity_min": "ERROR", "tag_prefix": "demoapp"}, {})
assert got["count"] == 1 and "login failed" in got["lines"][0]["message"], got
assert "abcdef0123456789abcdef" not in str(got), got

for i, used in enumerate((10, 90, 20)):
    sql("INSERT INTO host_metrics_samples (ts, host_id, cpu_percent, mem_used, mem_total) VALUES (?,?,?,?,?)",
        now - 300 * (3 - i), "h1", 5.0, used, 100)
got = x._tool_get_host_metrics_recent({"host_id": "web01", "metric": "mem_percent", "hours": 2}, {})
assert (got["min"], got["max"], got["avg"], got["count"]) == (10, 90, 40, 3), got

sql("INSERT INTO host_failure_events (ts, host_id, provider, kind, error) VALUES (?,?,?,?,?)",
    now - 60, "h1", "ping", "paused", "gone")
got = asyncio.run(x._tool_get_host_detail({"host_id": "web01"}, {}))
assert [e["reason"] for e in got["host"]["recent_failure_events"]] == ["gone"], got
''')


def test_a_template_test_says_when_nothing_was_delivered(tmp_path):
    run_isolated(tmp_path, prelude=PRELUDE, body=r'''
from logic import ops
import main_pkg.admin_ai_routes as routes
event = sorted(routes._NOTIFY_EVENT_NAMES)[0]
async def outcome(*_a, **_k):
    return {"sent": ["app"], "failed": {"telegram": "chat not found"}, "skipped": ""}
routes.notify = outcome
r = J("POST", f"/api/admin/notify-templates/{event}/test", {}).json()
assert r["ok"] is False and "chat not found" in r["error"], r
''')


def test_a_dropped_connection_is_tried_again(monkeypatch):
    calls = []

    async def flaky(*_a, **_k):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ConnectError("reset")
        return {"ok": True, "status": 200, "text": "hi"}

    from logic import tuning
    real = tuning.tuning_int
    monkeypatch.setattr(tuning, "tuning_int",
                        lambda key: 0 if "backoff" in str(getattr(key, "value", key)) else real(key))
    monkeypatch.setattr(ai, "_chat_gemini", flaky)
    out = asyncio.run(ai.ask_provider("gemini", api_key="k", prompt="hello"))
    assert out["ok"] and len(calls) == 2


def test_two_lookups_in_one_reply_are_both_read():
    calls, _ = ai_extras.parse_palette_tool_calls(
        "TOOL: get_recent_history\nTOOL_ARGS: {}\nTOOL: get_recent_logs\nTOOL_ARGS: {\"hours\": 2}")
    assert [(c["name"], c["args"]) for c in calls] == [
        ("get_recent_history", {}), ("get_recent_logs", {"hours": 2})]


@pytest.mark.parametrize("missing_topic", [True, False])
def test_an_alert_reaches_a_chat_that_lacks_the_topic(monkeypatch, missing_topic):
    posts = []

    def answer(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        posts.append(body)
        if missing_topic and body.get("message_thread_id"):
            return httpx.Response(400, json={"ok": False, "description": "Bad Request: message thread not found"})
        return httpx.Response(200, json={"ok": True, "result": {}})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
            return await notify_telegram._send_one(
                client=client, token="t", chat="1", text="disk full", thread="7", event="host_down")

    monkeypatch.setattr(notify_telegram, "_telegram_api_base", lambda: "https://api.example.com")
    out = asyncio.run(go())
    assert out["ok"] is True
    assert len(posts) == (2 if missing_topic else 1)
    assert "message_thread_id" not in posts[-1] or not missing_topic


def test_a_very_long_alert_still_fits_in_one_message():
    text = notify_telegram._format_message("T" * 900, "<line> & more\n" * 2000, "error")
    # Telegram counts what is shown: tags don't count and "&lt;" is one character.
    assert len(html.unescape(re.sub(r"<[^>]+>", "", text))) <= 4096

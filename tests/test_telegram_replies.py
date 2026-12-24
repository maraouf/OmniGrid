"""What the Telegram bot says back: every message arrives, in the chat it came
from, and says what an action really came to. Telegram and the model are fakes."""
import asyncio
import time

import pytest

from logic import ai, db, telegram_ai, telegram_handlers as handlers, telegram_listener as bot
from logic.apps import registry


class Telegram:
    """Answers like the Bot API and keeps what it was sent."""

    def __init__(self, refuse=None):
        self.sent, self.refuse = [], refuse

    async def post(self, url, json: dict, **_kw):
        self.sent.append((url.rsplit("/", 1)[-1], json))
        problem = self.refuse(json) if self.refuse else ""
        if not problem and len(json.get("text") or "") > 4096:
            problem = "Bad Request: message is too long"
        body = {"ok": False, "description": problem} if problem else {"ok": True, "result": {"message_id": 7}}
        return type("R", (), {"status_code": 400 if problem else 200, "text": problem,
                              "json": staticmethod(lambda: body)})

    def said(self):
        return "\n".join(p["text"] for m, p in self.sent if m in ("sendMessage", "editMessageText"))


@pytest.fixture(autouse=True)
def bot_setup(monkeypatch, tmp_path):
    kv = {"telegram_bot_token": "t", "telegram_chat_id": "1,2", "telegram_thread_id": "55"}
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(db, "get_setting", lambda k, d="": kv.get(str(getattr(k, "value", k)), d))
    monkeypatch.setattr(db, "get_setting_bool", lambda k, d=False: kv.get(str(getattr(k, "value", k)), d) is True)
    monkeypatch.setattr(bot, "_DESTRUCTIVE_COOLDOWN", bot._Cooldown(seconds=0.0001))
    monkeypatch.setattr(bot, "is_admin_username", lambda _u: True)
    monkeypatch.setattr(bot, "_lookup_omnigrid_user", lambda _i: "alex")
    return kv


def message(chat=1, **extra):
    return {"chat": {"id": chat}, "from": {"id": 9}, "date": time.time(), **extra}


def test_a_long_reply_arrives_in_several_messages():
    tg = Telegram()
    lines = [f"<code>host{n:03}</code> — a machine in the rack" for n in range(200)]
    asyncio.run(bot._send_reply(tg, "\n".join(lines), {"inline_keyboard": []}))
    assert len(tg.sent) > 1 and tg.said().split("\n") == lines
    assert ["reply_markup" in p for _m, p in tg.sent] == [False] * (len(tg.sent) - 1) + [True]


def test_formatting_telegram_cannot_read_is_dropped_not_the_message():
    tg = Telegram(lambda p: "Bad Request: can't parse entities: x" if p.get("parse_mode") else "")
    asyncio.run(bot._send_reply(tg, "<b>5 &lt; 6"))
    assert tg.sent[-1][1]["text"] == "5 < 6"


@pytest.mark.parametrize("inbound, topic", [
    (None, 55), (message(1), None), (message(2), None),
    (message(1, message_thread_id=8, is_topic_message=True), 8),
    (message(1, message_thread_id=8), None)])
def test_a_reply_goes_to_the_topic_it_was_asked_in(inbound, topic):
    async def go():
        if inbound:
            bot._set_inbound(inbound)
        return bot._reply_text("hi")
    assert asyncio.run(go()).get("message_thread_id") == topic


def gate(msg, **kw):
    tg = Telegram()
    kw = {"command": "restart", "confirm_command": "/restart confirm web01",
          "confirm_action_html": "reboot web01", "is_confirm": True, **kw}
    return asyncio.run(handlers._gate_destructive(tg, msg, **kw)), tg.said()


def test_a_destructive_command_needs_to_be_recent_and_exact(bot_setup):
    bot_setup["telegram_allow_destructive"] = True
    assert gate(message(), is_confirm=False) == (False, "")
    assert gate(message(), named=False)[0] is True
    stopped, said = gate({**message(), "date": time.time() - 7200})
    assert stopped and "did not run" in said
    host = {"id": "web01.lan", "label": "Web One", "address": "10.0.0.1"}
    assert [bot._names_host(host, t) for t in ("web01.lan", "web one", "10.0.0.1", "web", "")] == [
        True, True, True, False, False]


SKILLS = [{"id": "x_remove", "name": "Remove", "arg": True, "destructive": True},
          {"id": "x_status", "name": "Status"}]


@pytest.fixture
def two_apps(monkeypatch):
    ran = []

    async def run(_slug, skill, _host, _chip, **kw):
        ran.append((skill, kw["host_id"], kw["arg"]))
        return {"ok": True, "detail": "fine"}

    monkeypatch.setattr(registry, "available_app_skills_context", lambda *_a: [
        {"host_id": h, "host": n, "service_idx": 0, "slug": "x", "skills": SKILLS}
        for h, n in (("a.lan", "Media Server"), ("b.lan", "Attic"))])
    monkeypatch.setattr(registry, "skills_for_slug", lambda _s: SKILLS)
    monkeypatch.setattr(registry, "resolve_chip", lambda h, _i: ({"id": h}, {}, "x"))
    monkeypatch.setattr(registry, "run_app_skill", run)
    return ran


def command(text):
    tg = Telegram()
    head, *args = text.split()
    asyncio.run(handlers._try_dispatch_skill_command(tg, head, args, message()))
    return tg.said()


def test_an_app_command_finds_its_host_by_a_name_with_spaces(two_apps):
    command("/x_status media server")
    command("/x_status b.lan")
    assert two_apps == [("x_status", "a.lan", ""), ("x_status", "b.lan", "")]
    assert "isn't available on" in command("/x_status cellar")


def test_the_confirm_command_keeps_what_to_remove(two_apps):
    said = command("/x_remove attic The Big Film")
    assert "/x_remove Attic The Big Film confirm" in said and not two_apps
    command("/x_remove Attic The Big Film confirm")
    assert two_apps == [("x_remove", "b.lan", "The Big Film")]


def ask(monkeypatch, bot_setup, answer, **patches):
    bot_setup.update({"ai_enabled": True, "ai_active_provider": "claude", "ai_provider_claude_api_key": "k"})

    async def provider(*_a, **_k):
        return {"ok": True, "text": answer}

    async def context(_user):
        return {"hosts": [], "items": []}

    monkeypatch.setattr(ai, "ask_provider", provider)
    monkeypatch.setattr(ai, "record_ai_call", lambda **_k: None)
    monkeypatch.setattr(ai, "build_palette_user_prompt", lambda *_a, **_k: "")
    monkeypatch.setattr(telegram_ai, "_build_telegram_ai_context", context)
    monkeypatch.setattr(telegram_ai, "_ai_rate_limit_check", lambda *_a: (True, 0))
    monkeypatch.setattr(bot, "_load_hosts_config", lambda: [{"id": "web01"}, {"id": "web02"}])
    for name, value in patches.items():
        monkeypatch.setattr(bot, name, value)
    tg = Telegram()
    asyncio.run(telegram_ai._ai_reply(tg, "please", message(), "alex"))
    return tg.said()


def reboots(monkeypatch, result):
    from logic import ssh
    done = []

    async def reboot(host, *_a, **_k):
        done.append(host)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(ssh, "reboot_host", reboot)
    monkeypatch.setattr(ssh, "write_reboot_audit", lambda *_a: None)
    return done


def test_the_assistant_never_leaves_its_own_sentence_as_the_result(monkeypatch, bot_setup):
    bot_setup["telegram_allow_destructive"] = True
    done = reboots(monkeypatch, RuntimeError("no route"))
    said = ask(monkeypatch, bot_setup, "Rebooting web01.\nACTION: reboot_host\nACTION_HOSTS: web01")
    assert done == ["web01"] and "did not finish" in said and "no route" in said
    said = ask(monkeypatch, bot_setup, "Restarted plex.\nACTION: restart_service")
    assert "Nothing was changed" in said


def test_the_result_of_an_action_is_never_cut_or_lost(monkeypatch, bot_setup):
    bot_setup["telegram_allow_destructive"] = True
    done = reboots(monkeypatch, {"ok": True, "command": "reload"})
    trailer = "\nACTION: reboot_switch\nACTION_HOSTS: web01, web02"
    for prose in ("", "word " * 1500):
        said = ask(monkeypatch, bot_setup, prose + trailer)
        assert "Reboot command" in said and "nothing was done to <code>web02</code>" in said
    assert done == ["web01", "web01"]


def test_a_reboot_the_assistant_hears_about_late_is_not_run(monkeypatch, bot_setup):
    bot_setup["telegram_allow_destructive"] = True
    done = reboots(monkeypatch, {"ok": True})
    said = ask(monkeypatch, bot_setup, "Ok.\nACTION: reboot_host\nACTION_HOSTS: web01",
               _sent_long_ago=lambda _m: True)
    assert not done and "/restart web01" in said


def test_a_line_break_tag_becomes_a_line_break():
    assert telegram_ai._markdown_to_telegram_html("a<br>b<br/>c") == "a\nb\nc"


@pytest.mark.parametrize("sunrise, shown", [
    ("2026-05-17T05:47", "05:47"), ("05:47 AM", "05:47"), ("", "")])
def test_weather_shows_sunrise_from_either_provider(monkeypatch, sunrise, shown):
    from types import SimpleNamespace
    import sys

    async def weather(**_kw):
        return {"configured": True, "temp_c": 20, "condition": "Clear",
                "forecast": [{"date": "2026-05-17", "sunrise": sunrise}]}

    monkeypatch.setitem(sys.modules, "main", SimpleNamespace(api_weather=weather))
    monkeypatch.setattr(bot, "_load_user_weather_pref", lambda _u: {"lat": 1, "lon": 2, "label": "Home"})
    monkeypatch.setattr(handlers, "_user_dt_fmt", lambda _u: "dd/MM/yyyy HH:mm:ss")
    tg = Telegram()
    asyncio.run(handlers._cmd_weather(tg, [], message()))
    assert (f"Sunrise <b>{shown}</b>" if shown else "Next 3 days") in tg.said()
    assert ("Sunrise" in tg.said()) is bool(shown)

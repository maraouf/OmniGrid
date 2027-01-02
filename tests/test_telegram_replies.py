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


CHANGE = [{"service": "web", "field": "command", "running": "sh -c 'a && b'", "stored": "<b>"},
          {"service": "old", "field": "removed", "running": "", "stored": ""}]


@pytest.fixture
def update(monkeypatch, bot_setup):
    """``/update`` on stacks 1 and 2 and a container; stack 2's saved copy differs."""
    import main
    from logic import gather, ops, stack_drift
    started, compared = [], []
    item = {"status": "update", "type": "service"}
    monkeypatch.setitem(gather._cache, "items", [
        {**item, "name": "one_web", "raw_id": "a", "stack": "one", "stack_id": 1},
        {**item, "name": "two_web", "raw_id": "b", "stack": "two", "stack_id": 2},
        {**item, "name": "two_db", "raw_id": "c", "stack": "two", "stack_id": 2},
        {**item, "name": "alone", "raw_id": "d", "stack": "", "stack_id": 9, "type": "container"}])

    async def preview(sid):
        compared.append(sid)
        return {"checked": sid != 7, "changes": CHANGE if sid == 2 else []}

    def spawn(coro, label):
        coro.close()
        started.append(label.removeprefix("telegram-update-").removeprefix("stack-from-service-"))

    monkeypatch.setattr(stack_drift, "preview", preview)
    monkeypatch.setattr(ops, "new_op", lambda *_a, **_kw: object())
    monkeypatch.setattr(ops, "do_update_stack", lambda *_a: None)
    monkeypatch.setattr(ops, "do_update_container", lambda *_a: None)
    monkeypatch.setattr(main, "spawn_background_task", spawn)

    def go(text, **settings):
        bot_setup.update(settings)
        started.clear()
        compared.clear()
        tg = Telegram()
        asyncio.run(handlers._cmd_update(tg, text.split(), message()))
        return tg.said(), list(started), sorted(compared)
    return go


@pytest.mark.parametrize("allowed", [True, False])
def test_update_does_not_start_a_stack_that_would_change(update, allowed):
    said, started, compared = update("two_web confirm", telegram_allow_destructive=allowed)
    assert started == [] and compared == [2]
    assert "Not started" in said and "<code>/update two_web anyway</code>" in said
    assert "<code>sh -c 'a &amp;&amp; b'</code>" in said and "<code>&lt;b&gt;</code>" in said
    assert "<code>old</code> would be removed" in said
    # Without "confirm" it is the same answer, not a question before the question.
    assert update("two_web")[0] == said
    said, started, compared = update("two_web anyway")
    assert started == ["2"] and compared == [] and "Not started" not in said


def test_update_all_can_leave_out_what_would_change(update):
    said, started, compared = update("all confirm")
    assert started == [] and compared == [1, 2], "one comparison per stack, none for a container of its own"
    assert "only the 2 that don't differ" in said and said.count("<b>two</b>") == 1 and "<b>one</b>" not in said
    assert update("all others")[1] == ["1", "container-d"]
    assert update("all anyway")[1] == ["1", "2", "container-d"]


def test_update_of_a_stack_that_matches_works_as_before(update):
    said, started, _ = update("one_web", telegram_allow_destructive=False)
    assert started == [] and "/update one_web confirm" in said
    assert update("one_web confirm")[1] == ["1"]
    assert update("one_web", telegram_allow_destructive=True)[1] == ["1"]
    # The answer words mean nothing on their own, and "others" only goes with "all".
    for text in ("confirm", "anyway", "two_web others"):
        assert update(text)[1] == [], text


def test_update_with_nothing_to_update_says_so(update, monkeypatch):
    from logic import gather
    monkeypatch.setitem(gather._cache, "items", [{"name": "one_web", "raw_id": "a", "status": "up-to-date", "type": "service"}])
    for text in ("", "all", "all confirm"):
        assert "Nothing to update" in update(text)[0]
    assert "No updatable item matches" in update("one_web")[0]

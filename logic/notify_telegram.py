"""Telegram notification medium (Phase 1: send-only).

Architecture
------------
Third notification medium alongside the in-app store (``app``) and Apprise
(``apprise``). Implements the canonical ``async def send(...)`` contract
documented in ``logic/ops.py``'s ``NOTIFY_MEDIUMS`` registration.

Auth model
----------
Bot-token auth: the operator creates a Telegram bot via @BotFather on
Telegram, gets a token of the shape ``<bot_id>:<random-base64>``, and
adds the bot to the destination chat (DM / group / supergroup / forum
topic). The bot needs at minimum "send messages" permission inside the
chat — group/supergroup admins control that via the Telegram client.

Chat targeting
--------------
Telegram chat IDs have three flavours:

  - **Direct messages**: positive integers (the user's Telegram user_id).
  - **Groups**: negative integers (`-100...` range historically;
    Telegram migrates legacy groups to supergroups automatically).
  - **Supergroups + channels**: negative integers prefixed with ``-100``
    (e.g. ``-1001234567890``). Most modern groups end up here.

Forum topics
------------
A supergroup with "topics" enabled splits messages into named threads
(Telegram forum mode). To post into a specific topic, the Bot API
requires the optional ``message_thread_id`` int parameter alongside
``chat_id``. Topic IDs are surfaced in Telegram clients as
``message?thread=<id>`` query params; we expose this as
``telegram_thread_id`` in settings (a single global default — phase 1
keeps the configuration shape minimal).

Phase 1 scope (send-only)
-------------------------
Just ``POST /bot<token>/sendMessage`` with ``chat_id`` + optional
``message_thread_id`` + the rendered ``title`` / ``body`` text. Honours
the standard severity → emoji prefix convention used by Apprise so
notifications stay visually distinguishable.

Phase 2 (deferred): listen for inbound Telegram commands via webhook
or long-poll, so operators can ack / pause / resume from Telegram
itself. Not part of this module's surface yet.

Defence-in-depth
----------------
- Bot token is a write-only secret (``_set`` flag pattern in settings).
- HTTP errors fail the send but never raise — Telegram outages must
  not block the dispatcher.
- No retry inside this module — the dispatcher's ``asyncio.gather`` will
  log the failure outcome; transient retries belong to a higher layer.
"""
from __future__ import annotations

import asyncio
from typing import Optional
from logic.settings_keys import Settings
from logic.external_urls import ExternalURL

import httpx

# Telegram API base default. Tokens are appended as ``/bot<token>/<method>``.
# Operators can override via the ``telegram_api_base`` setting (Admin →
# Notifications → Telegram) for self-hosted Bot API gateways or proxy
# endpoints. Read at use-time via ``_telegram_api_base()`` so a UI edit
# takes effect on the next send without restart.
_TELEGRAM_API_BASE_DEFAULT = ExternalURL.TELEGRAM_API


def _telegram_api_base() -> str:
    """Resolve the Telegram Bot API base URL.

    Reads the operator-tunable ``telegram_api_base`` setting; falls
    back to the official upstream when blank. Trailing slashes are
    stripped so the per-send URL composition stays clean.
    """
    from logic.db import get_setting
    raw = (get_setting(Settings.TELEGRAM_API_BASE) or "").strip()
    if not raw:
        return _TELEGRAM_API_BASE_DEFAULT
    return raw.rstrip("/")


_MAX_BODY = 3500


def _severity_emoji(severity: str) -> str:
    """Match the Apprise prefix convention so operators see the same
    visual key across both channels."""
    sev = (severity or "").strip().lower()
    if sev in ("error", "critical", "fatal"):
        return "🔴"
    if sev in ("warn", "warning"):
        return "🟡"
    if sev in ("success", "ok"):
        return "✅"
    return "ℹ️"


def _format_message(title: str, body: str, severity: str) -> str:
    """Render the Telegram message body.

    Title goes on the first line in bold (HTML parse_mode), body
    follows. Severity emoji prefixes the title for at-a-glance
    triage — but ONLY when the title doesn't already lead with an
    emoji of its own. Many notification templates carry a
    semantic-specific emoji (🔄 restart, 🗑 remove, 🧹 prune,
    🔓 sign-in, 🔍 scan, etc.) that ISN'T just a severity marker;
    prepending the severity emoji on top of those produced
    "✅ ✅ Stack updated: ..." style double-emoji output flagged
    by operators.
    """
    emoji = _severity_emoji(severity)
    title_clean = (title or "").strip()[:300]
    body_clean = (body or "").strip()

    # Telegram's HTML mode requires &, <, > escapes. Body stays
    # plain-text (no markdown rendering) so operator-authored
    # messages don't accidentally break parse_mode.
    def _esc(s: str) -> str:
        return (s.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;"))

    # Detect an existing leading emoji. Cheap heuristic: any non-ASCII
    # first character (codepoint > 0x7F) is treated as "title already
    # has its own marker — don't prepend ours". Catches every emoji /
    # symbol used in NOTIFY_TEMPLATE_DEFAULTS without enumerating them.
    has_leading_emoji = bool(title_clean) and ord(title_clean[0]) > 0x7F
    if has_leading_emoji:
        head = f"<b>{_esc(title_clean)}</b>"
    elif title_clean:
        head = f"{emoji} <b>{_esc(title_clean)}</b>"
    else:
        head = emoji
    # Telegram refuses a message over 4096 characters, and the notification is
    # lost with it. Cut the plain text, never the markup.
    if len(body_clean) > _MAX_BODY:
        body_clean = body_clean[:_MAX_BODY].rstrip() + "…"
    if body_clean:
        return f"{head}\n{_esc(body_clean)}"
    return head


def _parse_chat_id_csv(raw: str) -> list[str]:
    """Parse the `telegram_chat_id` setting into an ordered list of
    chat IDs. Mirrors :func:`logic.telegram_listener._parse_chat_id_csv`
    (kept here as a sibling helper so this module imports nothing from
    the listener — they share the same CSV contract but no code)."""
    if not raw:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for piece in raw.split(","):
        s = piece.strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
    return out


async def _send_one(
    *,
    client: httpx.AsyncClient,
    token: str,
    chat: str,
    text: str,
    thread: str,
    event: str,
) -> dict:
    """POST a single sendMessage to one chat. Internal helper used by
    :func:`send`'s fan-out loop. Returns the canonical `{ok, detail,
    status}` shape per attempt."""
    payload: dict = {
        "chat_id": chat,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }
    if thread:
        try:
            payload["message_thread_id"] = int(thread)
        except (TypeError, ValueError):
            pass
    url = f"{_telegram_api_base()}/bot{token}/sendMessage"
    try:
        r = await client.post(url, json=payload)
        no_topic = ""
        if r.status_code == 400 and "message_thread_id" in payload and "thread not found" in r.text.lower():
            # One topic is configured for every chat, and this chat hasn't got it.
            payload.pop("message_thread_id")
            no_topic = f" (chat {chat} has no topic {thread}, so it went to the main chat)"
            r = await client.post(url, json=payload)
        if r.status_code == 200:
            try:
                j = r.json()
                if isinstance(j, dict) and j.get("ok"):
                    print(f"[notify] telegram ok event={event!r} chat={chat}{no_topic}")
                    return {"ok": True, "detail": "sent" + no_topic, "note": no_topic, "status": 200}
                detail = (j.get("description") if isinstance(j, dict) else "") or "telegram returned ok=false"
                print(f"[notify] telegram failed event={event!r} chat={chat}: {detail}")
                return {"ok": False, "detail": f"telegram chat {chat}: {detail}", "status": 200}
            except (ValueError, TypeError):
                print(f"[notify] telegram ok-but-not-json event={event!r} chat={chat}")
                return {"ok": True, "detail": "sent (non-JSON body)", "status": 200}
        try:
            j = r.json()
            detail = (j.get("description") if isinstance(j, dict) else "") or f"HTTP {r.status_code}"
        except (ValueError, TypeError):
            detail = f"HTTP {r.status_code}"
        print(f"[notify] telegram failed event={event!r} chat={chat}: {detail}")
        return {"ok": False, "detail": f"telegram chat {chat}: {detail}", "status": r.status_code}
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001 — log + drop
        print(f"[notify] telegram exception event={event!r} chat={chat}: {e}")
        return {"ok": False, "detail": f"telegram chat {chat}: {e}", "status": 0}


async def send(
    *,
    title: str,
    body: str,
    severity: str,
    event: str,
    actor_username: Optional[str] = None,
    target_kind: Optional[str] = None,
    target_id: Optional[str] = None,
    metadata: Optional[dict] = None,
    # Caller-supplied overrides (kept for parity with future per-event
    # routing — phase 1 only ever uses the global settings values).
    bot_token: Optional[str] = None,
    chat_id: Optional[str] = None,
    thread_id: Optional[str] = None,
) -> dict:
    """Send one Telegram message via the Bot API — fans out to every
    chat in the `telegram_chat_id` CSV so a deploy serving
    both a group AND 1:1 DMs delivers notifications to every audience.

    Returns ``{"ok": bool, "detail": str, "status": int}`` matching the
    shape every other medium uses. Aggregate semantics: ``ok=True`` if
    AT LEAST ONE chat accepted the message (partial-success is still
    useful — the operator-visible detail string names which chats
    failed). Never raises.
    """
    # `actor_username` / `target_kind` / `target_id` / `metadata` are
    # part of the notify-medium protocol contract (every medium's
    # `send` is invoked by `logic.ops.notify` with the same kwargs);
    # Telegram doesn't currently surface them into the rendered
    # message body but the signature stays for parity with Apprise +
    # any future medium. Touch them as a no-op read so static analysers
    # see them as "used" rather than dead parameters.
    _ = (actor_username, target_kind, target_id, metadata)

    # Lazy import — keeps module import cheap when Telegram isn't used.
    from logic.db import get_setting

    token = (bot_token or get_setting(Settings.TELEGRAM_BOT_TOKEN) or "").strip()
    raw_chat = (chat_id or get_setting(Settings.TELEGRAM_CHAT_ID) or "").strip()
    thread = (thread_id or get_setting(Settings.TELEGRAM_THREAD_ID) or "").strip()
    verify_tls = (get_setting(Settings.TELEGRAM_VERIFY_TLS, "true") or "true").strip().lower() != "false"

    if not token:
        return {"ok": False, "detail": "telegram: bot token not configured", "status": 0}
    chats = _parse_chat_id_csv(raw_chat)
    if not chats:
        return {"ok": False, "detail": "telegram: chat id not configured", "status": 0}

    text = _format_message(title, body, severity)
    # Fan-out to every configured chat. Each chat gets its own POST;
    # aggregate result is ok=True if any one succeeded. Sequential send
    # keeps the order predictable for log readers — fan-out volume is
    # typically 1-3 chats per notification, so parallel overhead would
    # buy nothing.
    try:
        async with httpx.AsyncClient(verify=verify_tls, timeout=15.0) as client:
            results = []
            for chat in chats:
                results.append(await _send_one(
                    client=client, token=token, chat=chat,
                    text=text, thread=thread, event=event,
                ))
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise

    ok_count = sum(1 for r in results if r.get("ok"))
    fail_count = len(results) - ok_count
    if ok_count == len(results):
        notes = "".join(r.get("note", "") for r in results)
        return {"ok": True, "detail": f"sent to {ok_count} chat(s){notes}", "status": 200}
    if ok_count == 0:
        # Every chat failed — return the first failure's detail + status
        # so the operator sees a concrete error in the toast.
        first_fail = next(r for r in results if not r.get("ok"))
        return {
            "ok": False,
            "detail": f"telegram: all {fail_count} chat(s) failed; first: {first_fail.get('detail', '')}",
            "status": first_fail.get("status", 0),
        }
    # Partial success — flag ok=True but summarise the failed chats so
    # the operator can fix them in Admin → Notifications.
    failed_details = "; ".join(r.get("detail", "") for r in results if not r.get("ok"))
    return {
        "ok": True,
        "detail": f"sent to {ok_count}/{len(results)} chat(s); failed: {failed_details}",
        "status": 200,
    }


async def probe(
    *,
    bot_token: Optional[str] = None,
    chat_id: Optional[str] = None,
    thread_id: Optional[str] = None,
) -> dict:
    """One-shot "Test connection" probe used by the admin Test button.

    Sends a minimal "OmniGrid connection test" message to the configured
    chat / thread. Returns the same ``{ok, detail, status}`` shape as
    ``send()``. The probe message is short and clearly labelled so it
    doesn't get mistaken for a real alert when the operator runs it
    from Admin → Notifications.
    """
    return await send(
        title="OmniGrid · Telegram test",
        body="Telegram test message — if you see this, the Telegram integration is wired correctly.",
        severity="info",
        event="telegram_test",
        bot_token=bot_token,
        chat_id=chat_id,
        thread_id=thread_id,
    )

"""A failed port bounce must be reported where the person asked for it, in
words that say what went wrong.

The report that prompted this: in the AI sidebar's Autonomous mode, "bounce
switch52mp gi42" produced "Bouncing interface gi42 …" and then nothing on that
turn — no status, no failure — while an unstyled line appeared under the chat
reading "❌ Interface bounce failed: switch52mp01 (switch52mp01) — investigate?".
The switch had accepted the login and closed the session, which reached the
person as "ChannelOpenError: SSH connection closed".

Three causes, pinned here:

1. Autonomous runs never attached the op watcher. The turn carries the AI's
   snake_case id (`bounce_interface`), the action descriptor the kebab one
   (`bounce-interface`); the equality check between them never matched, so the
   turn got neither its "Ran:" chip nor the live bounce status.
2. The incident chip's four classes had no CSS rules at all, and its title
   appended the host even when the notification title already named it.
3. A ChannelOpenError fell through to the generic transport classifier.
"""
from __future__ import annotations

import asyncio
import json
import pathlib
import re

import asyncssh

from logic import ssh

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 3. the device closing the session after login
# ---------------------------------------------------------------------------
def test_a_hang_up_after_login_names_the_device_side_cause():
    msg = ssh.describe_channel_open_error(
        "switch01.example.lan", asyncssh.ChannelOpenError(2, "SSH connection closed"))
    assert "accepted the SSH login" in msg and "connection closed" in msg
    assert "show users" in msg and "show ip ssh" in msg
    assert "ChannelOpenError" not in msg
    # A bare close is also how the SSH library reports rejecting the
    # device's reply (asyncssh >= 2.24.2, small max packet size) — the
    # message must not pin it on the device alone.
    assert "SSH library" in msg


def test_a_refusal_with_a_reason_quotes_the_device():
    msg = ssh.describe_channel_open_error(
        "sw1", asyncssh.ChannelOpenError(4, "Resource shortage"))
    assert "refused to open a session (Resource shortage)" in msg
    assert "SSH library" not in msg


def test_run_command_reports_the_readable_message(monkeypatch):
    """Drive the real run_command: the login succeeds, opening the shell
    fails the way switch52mp01 does."""
    monkeypatch.setattr(ssh, "resolve_ssh_params", lambda *a, **k: {
        "host": "switch01.example.lan", "user": "admin", "port": 22,
        "key_set": False, "password_set": True, "password_source": "global",
    })
    monkeypatch.setattr(ssh, "_in_cooldown", lambda *a: None)
    monkeypatch.setattr(ssh, "get_global_ssh_settings", lambda: {
        "private_key": "", "passphrase": "", "password": "pw", "known_hosts": ""})
    monkeypatch.setattr(ssh, "_resolve_password_for_host", lambda *a: ("pw", "global"))
    monkeypatch.setattr(ssh, "_stamp_server_fingerprint", lambda *a: None)

    class _Conn:
        async def create_process(self, **_kw):
            raise asyncssh.ChannelOpenError(2, "SSH connection closed")

    class _Ctx:
        async def __aenter__(self):
            return _Conn()

        async def __aexit__(self, *a):
            return False

    monkeypatch.setattr(ssh.asyncssh, "connect", lambda **kw: _Ctx())
    plan = {"steps": [("interface gi42", 0.0)], "failsafe": {}}
    result = asyncio.run(ssh.run_command("switch52mp01", "x", [], timeout=5.0,
                                         bounce_plan=plan))
    assert result["ok"] is False
    assert "accepted the SSH login" in (result["error"] or "")


# ---------------------------------------------------------------------------
# 1. autonomous runs follow the bounce to its outcome
# ---------------------------------------------------------------------------
def _run_action_body() -> str:
    src = _read("static/js/app-command-palette.js")
    start = src.index("const _runRet = await action.run({")
    return src[start:src.index("} catch (e) {", start)]


def test_the_sidebar_run_matches_the_turn_through_the_alias_resolver():
    body = _run_action_body()
    assert "this._turnActionMatches(turn, action)" in body, (
        "the turn is matched by raw equality again — an AI-run action (snake id) "
        "never matches its kebab descriptor")
    src = _read("static/js/app-command-palette.js")
    helper = src[src.index("_turnActionMatches(turn, action) {"):]
    helper = helper[:helper.index("\n  },")]
    assert "_actionDescriptorById(tid)" in helper, (
        "synonyms such as bounce_port no longer resolve to their descriptor")


def test_the_sidebar_run_attaches_the_op_watcher():
    assert "this._stampOpWatchFromResult(turn, _runRet)" in _run_action_body(), (
        "Autonomous / slash runs no longer follow a bounce to its result — only "
        "the confirm-then-run path does")


def test_the_alias_map_still_routes_the_ids_the_ai_emits():
    src = _read("static/js/app-command-palette.js")
    for alias in ("bounce_interface", "bounce_port"):
        assert re.search(rf"\b{alias}: 'bounce-interface'", src), alias


# ---------------------------------------------------------------------------
# 2. the incident chip is styled and does not repeat the host
# ---------------------------------------------------------------------------
def test_every_incident_chip_class_has_a_rule():
    html = _read("static/index.html")
    css = _read("static/css/style.css")
    chip = html[html.index('class="ai-sidebar-incident-chip"') - 200:]
    chip = chip[:chip.index("</div>")]
    classes = set(re.findall(r"\bai-(?:sidebar-)?incident-chip[\w-]*", chip))
    assert {"ai-sidebar-incident-chip", "ai-incident-chip-action",
            "ai-incident-chip-text", "ai-incident-chip-dismiss",
            "ai-sidebar-incident-chip--error"} <= classes
    for cls in classes:
        assert re.search(rf"\.{re.escape(cls)}\b[^{{]*\{{", css), f".{cls} has no CSS rule"


def test_the_host_is_not_appended_when_the_title_already_names_it():
    src = _read("static/js/app-sse.js")
    body = src[src.index("es.addEventListener('notification:created'"):]
    body = body[:body.index("es.addEventListener(", 10)]
    assert "title.toLowerCase().includes(hostId.toLowerCase())" in body
    assert "— investigate?" not in body, "the chip title is hardcoded English again"


def test_incident_chip_strings_are_translatable():
    sidebar = json.loads(_read("static/i18n/en.json"))["ai_sidebar"]
    for key in ("incident_host_state", "incident_notification",
                "incident_notification_host", "incident_notification_fallback"):
        assert key in sidebar, key
        assert f"ai_sidebar.{key}" in _read("static/js/app-sse.js"), f"{key} unused"

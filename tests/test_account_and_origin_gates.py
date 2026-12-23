"""Who may do what, and what a stranger's bytes may do on our own origin."""
from __future__ import annotations

from tests.support import run_isolated


def test_wrong_second_factor_codes_lock_the_account(tmp_path):
    run_isolated(tmp_path, r'''
from logic import totp, auth
from logic.db import db_conn
with db_conn() as d:
    uid = d.execute("SELECT id FROM users").fetchone()[0]
    auth.set_user_totp_secret(d, uid, totp.encrypt_secret(totp.generate_secret()), totp.encrypt_backup_codes(["12345678"]))
seen = []
for i in range(12):
    n = TestClient(main.app, headers={"X-Forwarded-For": f"10.1.1.{i}"})
    r = n.post("/api/local-auth/login", data={"username": "admin1", "password": PW})
    if r.status_code != 200:
        seen.append(r.status_code); continue
    seen.append(n.post("/api/local-auth/totp", data={"challenge_id": r.json()["challenge_id"], "code": "000000"}).status_code)
assert 423 in seen, seen
assert sql("SELECT totp_locked_until FROM users")[0][0] > time.time()
''')


def test_changing_the_claimed_address_does_not_beat_the_login_limit(tmp_path):
    run_isolated(tmp_path, r'''
codes = [TestClient(main.app, headers={"X-Forwarded-For": f"10.2.{i}.1"}).post(
    "/api/local-auth/login", data={"username": "admin1", "password": "wrong"}).status_code for i in range(60)]
assert codes[0] == 401 and codes[-1] == 429, codes
''')


def test_account_writes_need_the_csrf_header(tmp_path):
    run_isolated(tmp_path, r'''
assert c.patch("/api/me/ui-prefs", json={"prefs": {"x": 1}}).status_code == 403
assert J("PATCH", "/api/me/ui-prefs", {"prefs": {"x": 1}}).status_code == 200
assert c.get("/api/me").status_code == 200
''')


def test_a_proxied_svg_cannot_run_as_a_page(tmp_path):
    run_isolated(tmp_path, r'''
from logic import favicon_cache as fc, url_safety
async def fake(u, allow_host=None):
    return b"<svg xmlns='http://www.w3.org/2000/svg'><script>1</script></svg>", "image/svg+xml"
fc.fetch_favicon = fake
fc.get = lambda u, _s=[]: (b"<svg/>", "image/svg+xml") if _s or _s.append(1) else None
fc.put = lambda *a: None
fc.is_miss = lambda u: False
url_safety.host_resolves_public = lambda h: True
for _ in range(2):
    r = c.get("/api/widgets/favicon", params={"url": "https://site.example"})
    assert r.status_code == 200, r.text
    assert "sandbox" in r.headers["content-security-policy"], r.headers
    assert r.headers["x-content-type-options"] == "nosniff"
''')


def test_every_image_proxy_uses_the_shared_headers():
    import pathlib
    for name in ("scan_routes.py", "apps_routes.py"):
        text = pathlib.Path("main_pkg", name).read_text(encoding="utf-8")
        assert "X-OmniGrid-Cache" not in text, f"{name} builds its own image headers"


_TG = r'''
from logic import telegram_listener as tl, telegram_handlers as th
from logic.db import set_setting
from logic import auth
from logic.db import db_conn
set_setting("telegram_chat_id", "1")
with db_conn() as d:
    for u, role in (("viewer", "readonly"), ("gone", "admin"), ("off", "admin")):
        auth.create_user(d, u, None, PW, role, 'local')
    d.execute("UPDATE users SET disabled=1 WHERE username='off'")
tl._save_mappings({str(i): {"username": u, "linked_at_ms": 1}
                   for i, u in enumerate(("admin1", "viewer", "gone", "off"), 1)})
gone = sql("SELECT id FROM users WHERE username='gone'")[0][0]
assert J("DELETE", f"/api/users/{gone}").status_code == 200
assert "3" not in tl._load_mappings()
ran, sent, answered = [], [], []
async def handler(client, args, msg): ran.append((msg["from"]["id"], tuple(args)))
async def reply(client, text, **k): sent.append(text)
async def answer(client, cid, text="", **k): answered.append(text)
tl._send_reply, tl._answer_callback = reply, answer
_n = [0]
def send(uid, text, kind="message"):
    _n[0] += 1
    asyncio.run(tl._process_update(None, {"update_id": _n[0], kind: {"chat": {"id": 1}, "from": {"id": uid}, "text": text}}))
for name in ("/restart", "/cleanup"):
    tl._COMMANDS[name]["handler"] = handler
'''


def test_telegram_commands_follow_the_accounts_role_and_state(tmp_path):
    run_isolated(tmp_path, _TG + r'''
for uid in (1, 2, 3, 4):
    send(uid, "/restart web01 confirm")
assert ran == [(1, ("web01", "confirm"))], ran
assert "admin" in sent[0] and "Link your account" in sent[1], sent
ran.clear()
send(2, "/cleanup"); send(2, "/cleanup confirm"); send(1, "/cleanup confirm")
assert ran == [(2, ()), (1, ("confirm",))], ran
ran.clear()
send(1, "/restart web01 confirm", kind="edited_message")
assert not ran, "editing an old message ran its command"
''')


def test_telegram_buttons_need_an_admin(tmp_path):
    run_isolated(tmp_path, _TG + r'''
for uid, want in ((2, "Only an OmniGrid admin"), (4, "Link your"), (1, "expired")):
    _n[0] += 1
    asyncio.run(tl._process_update(None, {"update_id": _n[0], "callback_query": {
        "id": "x", "data": "ssr:none", "from": {"id": uid}, "message": {"chat": {"id": 1}}}}))
    assert want in answered[-1], (uid, answered)
''')


def test_a_bare_cleanup_only_lists_for_a_read_only_account(tmp_path):
    run_isolated(tmp_path, _TG + r'''
from logic import gather, ops, telegram_handlers as th
gather._cache["items"] = [{"id": "ctn:1", "raw_id": "abc", "name": "old-one", "type": "container", "removable": True}]
tl._allow_destructive = lambda: True
made = []
def new_op(kind, *a, **k):
    made.append(kind); raise RuntimeError("stop here")
ops.new_op = new_op
tl._COMMANDS["/cleanup"]["handler"] = th._cmd_cleanup
send(2, "/cleanup")
assert not made and "eligible for cleanup" in sent[-1], (made, sent)
send(1, "/cleanup")
assert made == ["remove_container"], (made, sent)
''')

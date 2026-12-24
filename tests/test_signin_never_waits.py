"""Signing a request in must not wait for a writer: it runs on the event loop, for
every request, so a wait there freezes every page."""
from __future__ import annotations

from tests.support import run_isolated

LOCKED = r'''
import httpx
from logic import auth
from logic.db import db_conn
tok = J("POST", "/api/tokens", {"name": "t", "role": "readonly"}).json()
raw = tok.get("token") or tok.get("raw")
assert raw, tok
B = {"Authorization": "Bearer " + raw}
auth._LAST_SEEN_WRITE_TS.clear()
COOKIES = dict(c.cookies)
# Setting up signed in twice; keep only the session these requests use.
sql("DELETE FROM sessions WHERE token_id<>?", auth.parse_session_cookie(COOKIES["og_session"]))
lock = sqlite3.connect(os.environ["DB_PATH"], timeout=10, isolation_level=None, check_same_thread=False)

async def answers(n, **kw):
    """n requests for a path that needs a login but does nothing, and the longest
    time the event loop was stuck meanwhile."""
    worst = 0.0
    stop = asyncio.Event()
    async def beat():
        nonlocal worst
        while not stop.is_set():
            t = time.perf_counter(); await asyncio.sleep(0.01)
            worst = max(worst, time.perf_counter() - t - 0.01)
    b = asyncio.create_task(beat())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://testserver", **kw) as h:
        out = [(await h.get("/api/no-such-path")).status_code for _ in range(n)]
    stop.set(); await b
    return out, worst
'''


def test_a_locked_database_neither_freezes_nor_refuses(tmp_path):
    run_isolated(tmp_path, LOCKED + r'''
async def go():
    await answers(1, headers=B)       # warm up
    auth._LAST_SEEN_WRITE_TS.clear()
    lock.execute("BEGIN IMMEDIATE")
    for kw in ({"headers": B}, {"cookies": COOKIES}):
        got, worst = await answers(5, **kw)
        assert set(got) == {404}, (kw.keys(), got)      # signed in, and past the gate
        assert worst < 0.5, (kw.keys(), worst)
    # Near its end the session can't be extended now, but it still works.
    lock.execute("ROLLBACK")
    sql("UPDATE sessions SET expires_at=?", int(time.time()) + 60)
    lock.execute("BEGIN IMMEDIATE")
    got, worst = await answers(1, cookies=COOKIES)
    assert got == [404] and worst < 0.5, (got, worst)
    lock.execute("ROLLBACK")
    assert sql("SELECT expires_at FROM sessions")[0][0] < time.time() + 120
    got, _ = await answers(1, cookies=COOKIES)
    assert got == [404]
    assert sql("SELECT expires_at FROM sessions")[0][0] > time.time() + 3600, "never extended after the lock"
asyncio.run(go())
''')


def test_the_times_are_still_recorded_and_not_on_every_request(tmp_path):
    run_isolated(tmp_path, LOCKED + r'''
async def go():
    sql("UPDATE sessions SET last_seen_at=1"); sql("UPDATE api_tokens SET last_used_at=1")
    await answers(3, headers=B); await answers(3, cookies=COOKIES)
asyncio.run(go())
assert sql("SELECT last_used_at FROM api_tokens")[0][0] > 1
assert sql("SELECT last_seen_at FROM sessions")[0][0] > 1
sql("UPDATE sessions SET last_seen_at=1"); sql("UPDATE api_tokens SET last_used_at=1")
asyncio.run(answers(3, headers=B)); asyncio.run(answers(3, cookies=COOKIES))
assert sql("SELECT last_used_at FROM api_tokens")[0][0] == 1, "written on every request"
assert sql("SELECT last_seen_at FROM sessions")[0][0] == 1, "written on every request"
''')


def test_a_disabled_account_and_an_unreadable_database(tmp_path):
    run_isolated(tmp_path, LOCKED + r'''
sql("UPDATE users SET disabled=1")
assert asyncio.run(answers(1, cookies=COOKIES))[0] == [401]
assert not sql("SELECT 1 FROM sessions"), "the session of a disabled account stays"
# The sign-in data can't be read: say so, don't send a signed-in user to the login page.
real = auth.verify_api_token
def broken(*_a):
    raise sqlite3.OperationalError("disk I/O error")
auth.verify_api_token = broken
assert asyncio.run(answers(1, headers=B))[0] == [503]
auth.verify_api_token = real
assert asyncio.run(answers(1, headers=B))[0] == [404]
''')


def test_a_read_only_reader_learns_only_whether_the_community_is_the_factory_one(tmp_path):
    run_isolated(tmp_path, LOCKED + r'''
def snmp():
    return c.get("/api/settings", headers=B, cookies={}).json()["snmp"]
c.cookies.clear()
assert snmp()["default_community_is_public"] is True
from logic.db import set_setting
from logic.settings_keys import Settings
set_setting(Settings.SNMP_DEFAULT_COMMUNITY, "my-private-name")
s = snmp()
assert s["default_community_is_public"] is False and s["default_community"] == ""
assert "my-private-name" not in json.dumps(s)
''')

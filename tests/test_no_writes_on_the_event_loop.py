"""A database write waits for SQLite's one writer lock. On the event loop that wait
stops every page, so writes run in worker threads (``logic/writes.py``)."""
from __future__ import annotations

import ast
import pathlib
import re
from collections import defaultdict

from tests.support import run_isolated

ROOT = pathlib.Path(__file__).resolve().parents[1]
WRITES = re.compile(r"\s*(?:INSERT|UPDATE|DELETE|REPLACE)\b", re.I)
# Start-up, before the first page is served.
STARTUP = {("main.py", "_lifespan"), ("main.py", "_seed_caches_bg")}
# Names too common to follow from a call to one function.
COMMON = {"get", "set", "update", "add", "run", "main", "close", "apply", "execute", "append",
          "pop", "clear", "load", "save", "publish", "start"}


def _own_nodes(fn):
    """The nodes of a function, without those of the functions inside it."""
    for child in ast.iter_child_nodes(fn):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        yield child
        yield from _own_nodes(child)


def _writes_on_the_loop(sources: dict[str, str]) -> list[str]:
    """Every ``async`` function that writes, itself or through a plain function."""
    functions = []
    by_name = defaultdict(list)
    for path, text in sources.items():
        for fn in ast.walk(ast.parse(text)):
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            nodes = list(_own_nodes(fn))
            awaited = {id(n.value) for n in nodes if isinstance(n, ast.Await)}
            calls = [(ast.unparse(n.func), n) for n in nodes if isinstance(n, ast.Call)]
            batch = any("WriteBatch" in name for name, _ in calls)  # collects now, stores later
            sql = any(name.endswith((".execute", ".executemany")) and n.args
                      and WRITES.match(ast.unparse(n.args[0]).lstrip("frb").strip("'\""))
                      for name, n in calls)
            row = {"path": path, "fn": fn, "sql": sql and not batch, "batch": batch,
                   "calls": {name.split(".")[-1] for name, n in calls if id(n) not in awaited}}
            functions.append(row)
            by_name[fn.name].append(row)

    def writer(name: str) -> bool:
        rows = by_name.get(name, [])
        return name not in COMMON and len(rows) == 1 and rows[0].get("writes", False)

    for row in functions:
        row["writes"] = row["sql"] and isinstance(row["fn"], ast.FunctionDef)
    changed = True
    while changed:
        changed = False
        for row in functions:
            if (not row["writes"] and not row["batch"] and isinstance(row["fn"], ast.FunctionDef)
                    and any(writer(n) for n in row["calls"])):
                row["writes"] = changed = True
    return [f"{r['path']}:{r['fn'].lineno} {r['fn'].name}: "
            + ("SQL" if r["sql"] else ", ".join(sorted(n for n in r["calls"] if writer(n))))
            for r in functions
            if isinstance(r["fn"], ast.AsyncFunctionDef) and not r["batch"]
            and (r["path"], r["fn"].name) not in STARTUP
            and (r["sql"] or any(writer(n) for n in r["calls"]))]


def test_nothing_async_writes_to_the_database():
    files = [ROOT / "main.py", *(ROOT / "main_pkg").glob("*.py"), *(ROOT / "logic").rglob("*.py")]
    found = _writes_on_the_loop({p.relative_to(ROOT).as_posix(): p.read_text(encoding="utf-8") for p in files})
    assert not found, "hand these over with run_write(), or make the route a plain def:\n" + "\n".join(found)


def test_the_check_itself_sees_a_write():
    bad = '''
def keep(c):
    c.execute("INSERT INTO t VALUES (1)")
def through():
    keep(None)
async def direct(c):
    c.execute("UPDATE t SET a=1")
async def hidden():
    through()
async def fine():
    await run_write(through)
'''
    assert [x.split(" ")[1] for x in _writes_on_the_loop({"x.py": bad})] == ["direct:", "hidden:"]


BUSY = r'''
import httpx, threading
from logic import events
COOKIES = dict(c.cookies)
sql("INSERT INTO notifications (ts, event, severity, title, body) VALUES (1,'user_login','info','t','b')")

def hold(seconds):
    """Take the writer lock, as a long write elsewhere does."""
    taken = threading.Event()
    def go():
        lock = sqlite3.connect(os.environ["DB_PATH"], timeout=10, isolation_level=None)
        lock.execute("BEGIN IMMEDIATE"); taken.set(); time.sleep(seconds)
        lock.execute("ROLLBACK"); lock.close()
    t = threading.Thread(target=go); t.start(); taken.wait(5)
    return t

async def during(requests, busy=0.0):
    """Send the requests together; returns the answers and the longest time the
    event loop stood still."""
    worst, stop = 0.0, False
    async def beat():
        nonlocal worst
        while not stop:
            t = time.perf_counter(); await asyncio.sleep(0.01)
            worst = max(worst, time.perf_counter() - t - 0.01)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://testserver",
                                 cookies=COOKIES, headers=H, timeout=30) as h:
        await h.get("/api/me")
        t = hold(busy) if busy else None
        b = asyncio.create_task(beat())
        out = await asyncio.gather(*[h.request(m, u, json=j) for m, u, j in requests])
        stop = True; await b
        if t: t.join()
    return out, worst
'''


def test_the_pages_keep_going_while_actions_wait(tmp_path):
    run_isolated(tmp_path, BUSY + r'''
asks = [("POST", "/api/notifications/read-all", None), ("POST", "/api/ignores", {"pattern": "x", "kind": "image"}),
        ("POST", "/api/settings", {"webmin_user": "x"}), ("DELETE", "/api/history", None),
        ("POST", "/api/ai/memory", {"text": "remember"}), ("PATCH", "/api/me/ui-prefs", {"prefs": {"a": 1}}),
        ("POST", "/api/tokens", {"name": "t", "role": "readonly"})]
out, worst = asyncio.run(during(asks, busy=1.0))
assert [r.status_code for r in out] == [200] * len(asks), [(r.status_code, r.text[:200]) for r in out]
assert worst < 0.4, worst
assert sql("SELECT read_at FROM notifications")[0][0]
''')


def test_two_changes_at_once_are_both_kept(tmp_path):
    # Each of these reads a stored list, changes it and puts it back.
    run_isolated(tmp_path, BUSY + r'''
asks = [("PATCH", "/api/me/ui-prefs", {"prefs": {f"k{i}": i}}) for i in range(25)]
out, _ = asyncio.run(during(asks))
assert {r.status_code for r in out} == {200}, out[0].text
prefs = c.get("/api/me").json()["ui_prefs"]
assert [k for k in (f"k{i}" for i in range(25)) if k not in prefs] == []
''')


def test_an_event_from_a_worker_thread_reaches_the_page_at_once(tmp_path):
    run_isolated(tmp_path, BUSY + r'''
async def go():
    got = asyncio.Queue()
    async def read():
        async for e in events.bus.subscribe():
            await got.put(e)
    t = asyncio.create_task(read()); await asyncio.sleep(0)
    def work():
        events.publish("x:y", {"id": "1"}); time.sleep(1.5)   # still busy: nothing wakes the loop
    w = threading.Thread(target=work); w.start()
    t0 = time.perf_counter()
    e = await asyncio.wait_for(got.get(), 5)
    assert e["type"] == "x:y" and time.perf_counter() - t0 < 0.7, time.perf_counter() - t0
    t.cancel(); w.join()
asyncio.run(go())
''')


def test_a_sign_in_challenge_works_once(tmp_path):
    run_isolated(tmp_path, BUSY + r'''
from logic import auth, totp
from logic.db import db_conn
import pyotp
secret = pyotp.random_base32()
uid = sql("SELECT id FROM users")[0][0]
with db_conn() as d:
    auth.set_user_totp_secret(d, uid, totp.encrypt_secret(secret), totp.encrypt_backup_codes([]))
r = c.post("/api/local-auth/login", data={"username": "admin1", "password": PW}).json()
assert r["step"] == "totp_required", r
async def go():
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://testserver") as h:
        form = {"challenge_id": r["challenge_id"], "code": pyotp.TOTP(secret).now()}
        return sorted([x.status_code for x in await asyncio.gather(*[h.post("/api/local-auth/totp", data=form) for _ in range(4)])])
got = asyncio.run(go())
assert got == [200, 400, 400, 400], got
''')


def test_an_operation_is_recorded_after_a_long_wait(tmp_path):
    # One attempt waits 2 s; this write holds the database for 3.
    run_isolated(tmp_path, BUSY + r'''
from logic import ops
op = ops.new_op("update_stack", "demo", "1", actor="admin1")
op.done("success")
t = hold(3.0); ops.persist_history(op); t.join()
assert sql("SELECT status FROM history WHERE op_type='update_stack'") == [("success",)]
''')

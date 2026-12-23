"""Database reads stay off the event loop, and no index repeats a primary key."""
from __future__ import annotations

from tests.support import run_isolated

_SCHEMA_ONLY = """
import os, sqlite3, sys
sys.path.insert(0, os.getcwd())
from logic import schema
schema.init_db()
db = sqlite3.connect(os.environ["DB_PATH"])
def ts_only():
    '''{table: index} for every plain (ts) index somebody created.'''
    out = {}
    for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
        for row in db.execute(f'PRAGMA index_list("{t}")').fetchall():
            cols = [r[2] for r in db.execute(f'PRAGMA index_info("{row[1]}")')]
            if row[3] == "c" and cols == ["ts"]:
                out[t] = row[1]
    return out
def first_key(t):
    return min(((r[5], r[1]) for r in db.execute(f'PRAGMA table_info("{t}")') if r[5]), default=(0, ""))[1]
"""


def test_read_only_routes_run_in_a_worker_thread(tmp_path):
    """FastAPI runs a plain ``def`` route in a thread; an ``async def`` that
    reads SQLite inline holds up every other request."""
    run_isolated(tmp_path, '''
import inspect
WANT = {
    "/api/history", "/api/history.json", "/api/history.csv", "/api/notifications",
    "/api/history/port-scan/{scan_id}/ports", "/api/hosts/config",
    "/api/hosts/{host_id}/http-probe/history", "/api/hosts/{host_id}/snmp/history",
    "/api/hosts/{host_id}/snmp/iface_history", "/api/hosts/{host_id}/snmp/temp_history",
    "/api/hosts/{host_id}/disk-projection", "/api/hosts/{host_id}/triage",
    "/api/hosts/{host_id}/timeline", "/api/services/{host_id}/{service_idx}/history",
    "/api/admin/ai/dashboard", "/api/admin/ai/jobs",
}
seen = {r.path: r.endpoint for r in main.app.routes
        if getattr(r, "path", "") in WANT and "GET" in (getattr(r, "methods", None) or ())}
assert set(seen) == WANT, WANT - set(seen)
blocking = [p for p, fn in seen.items() if inspect.iscoroutinefunction(fn)]
assert not blocking, blocking
# And they still answer.
sql("INSERT INTO history (ts, op_type, target_kind, target_name, target_id, status, duration, events)"
    " VALUES (?, 'port_scan', 'host', 'web01', 'web01', 'error', 1, '[]')", time.time())
for path in sorted(WANT):
    url = path.replace("{host_id}", "web01").replace("{service_idx}", "0").replace("{scan_id}", "x")
    r = c.get(url)
    assert r.status_code in (200, 404), (url, r.status_code, r.text[:200])
assert "web01" in c.get("/api/history.csv").text
''')


def test_every_sample_table_seeks_on_time_with_one_index(tmp_path):
    out = run_isolated(tmp_path, """
repeats = [t for t in ts_only() if first_key(t) == "ts"]
assert not repeats, repeats
tables = [t for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '%_samples'")]
assert len(tables) > 35
for t in tables:
    if "ts" not in [r[1] for r in db.execute(f'PRAGMA table_info("{t}")')]:
        continue
    plan = " ".join(r[3] for r in db.execute(f'EXPLAIN QUERY PLAN SELECT rowid FROM "{t}" WHERE ts < 0 LIMIT 10'))
    assert plan.startswith("SEARCH"), (t, plan)
print("ok")
""", prelude=_SCHEMA_ONLY)
    assert "ok" in out


def test_an_existing_database_loses_only_the_repeated_indexes(tmp_path):
    run_isolated(tmp_path, """
kept = ts_only()
assert "stats_samples" in kept and "host_net_samples" in kept and "history" in kept
# Put the database back to how the previous version left it.
db.execute("CREATE INDEX idx_ping_samples_ts ON ping_samples(ts)")
db.execute("CREATE INDEX idx_db_size_samples_ts ON db_size_samples(ts)")
db.execute("DELETE FROM schema_migrations WHERE version >= 9")
db.execute("INSERT INTO ping_samples (ts, host_id, alive) VALUES (1, 'web01', 1)")
db.commit()
schema.init_db()
assert ts_only() == kept
assert db.execute("SELECT COUNT(*) FROM ping_samples").fetchone()[0] == 1
""", prelude=_SCHEMA_ONLY)

"""A saved setting is kept, a refused save changes nothing, and nobody is
served the old value after a save has answered."""
from __future__ import annotations

from tests.support import run_isolated


def test_a_reader_during_the_commit_cannot_bring_the_old_value_back(tmp_path):
    run_isolated(tmp_path, r'''
import contextlib, threading
import logic.db as ldb
ldb.set_setting("webmin_user", "one")
real = ldb.db_conn
@contextlib.contextmanager
def slow():
    with real() as d:
        yield d
        if threading.current_thread() is threading.main_thread():
            # Another thread reloads the cache just before this commit.
            ldb._SETTINGS_KV_CACHE_TS = 0.0
            t = threading.Thread(target=ldb.get_setting, args=("webmin_user",)); t.start(); t.join()
ldb.db_conn = slow
ldb.set_setting("webmin_user", "two")
ldb.db_conn = real
assert ldb.get_setting("webmin_user") == "two"
assert sql("SELECT value FROM settings WHERE key='webmin_user'") == [("two",)]
''')


def test_a_refused_save_stores_none_of_its_fields(tmp_path):
    run_isolated(tmp_path, r'''
before = dict(sql("SELECT key, value FROM settings"))
r = J("POST", "/api/settings", {"webmin_user": "changed", "oidc_client_id": "changed", "tuning_ops_poll_interval_seconds": "99999"})
assert r.status_code == 400, r.text
after = dict(sql("SELECT key, value FROM settings"))
before.pop("_settings_version", None); after.pop("_settings_version", None)
assert after == before, {k: after[k] for k in after if after[k] != before.get(k)}
''')


def test_a_save_the_database_refuses_is_reported(tmp_path):
    run_isolated(tmp_path, r'''
import logic.db as ldb
real = ldb.db_conn
import contextlib
@contextlib.contextmanager
def locked():
    raise sqlite3.OperationalError("database is locked")
    yield
from logic import db
c.get("/api/settings")
async def inner(s, request, p):
    ldb.set_setting("webmin_user", "x")
    ldb.db_conn = locked
    return {"status": "ok"}
from main_pkg import settings_routes as sr
sr._api_set_settings_inner = inner
r = J("POST", "/api/settings", {"webmin_user": "x"})
ldb.db_conn = real
assert r.status_code == 503, (r.status_code, r.text)
''')


def test_clearing_a_secret_takes_effect_at_once(tmp_path):
    run_isolated(tmp_path, r'''
from logic import portainer, auth
from logic.db import db_conn
assert J("POST", "/api/settings", {"portainer_url": "https://p.example", "portainer_api_key": "k1", "oidc_client_secret": "s1"}).status_code == 200
assert portainer.get_portainer_settings()["portainer_api_key"] == "k1"
assert J("POST", "/api/settings", {"clear_portainer_api_key": True, "clear_oidc_client_secret": True}).status_code == 200
assert not portainer.get_portainer_settings()["portainer_api_key"]
with db_conn() as d:
    assert not auth.get_auth_settings(d)["oidc_client_secret"]
''')


def test_a_background_write_during_a_save_is_not_part_of_it(tmp_path):
    run_isolated(tmp_path, r'''
import threading
import logic.db as ldb
try:
    with ldb.batch_settings_writes():
        ldb.set_setting("webmin_user", "refused")
        t = threading.Thread(target=ldb.set_setting, args=("pulse_url", "kept")); t.start(); t.join()
        raise ValueError
except ValueError:
    pass
assert ldb.get_setting("pulse_url") == "kept" and ldb.get_setting("webmin_user") == ""
''')


def test_two_probes_failing_at_once_announce_one_pause(tmp_path):
    run_isolated(tmp_path, r'''
import threading
from logic import host_metrics_sampler as hm
for i in range(20):
    host, out = f"h{i}", []
    gate = threading.Barrier(4)
    def fail():
        gate.wait(); out.append(hm._record_failure_db(host, time.time(), "x", 4, 900, "snmp"))
    ts = [threading.Thread(target=fail) for _ in range(4)]
    [t.start() for t in ts]; [t.join() for t in ts]
    assert len([o for o in out if o]) == 1, out
    assert sql("SELECT consecutive_failures, paused FROM host_failure_state WHERE host_id=?", host) == [(4, 1)]
    assert sql("SELECT COUNT(*) FROM host_failure_events WHERE host_id=?", host) == [(1,)]
''')

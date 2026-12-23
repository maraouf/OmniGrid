"""The provider-state index derives "last OK" with one seek per host.

`_build_provider_state_index` is rebuilt inline by whichever request finds its
5 s cache expired. For the HTTP and app probes it falls back to the newest
SUCCESSFUL sample when no last-OK stamp exists, and it used to find that with a
`GROUP BY host_id` over every successful sample in the retention window - most
of the Hosts list's time on a request after a short idle.

Checked: the newest success wins over a newer failure, an explicit stamp always
wins, a host that never succeeded gets no entry, the answers equal the former
GROUP BY for every configured host, and both reads pin `host_id` in the index.

``logic.db`` reads ``DB_PATH`` at import time, so this runs in a subprocess.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]

_SCRIPT = r'''
import contextlib, json, os, sqlite3, sys
sys.path.insert(0, os.getcwd())
import main
from logic import schema
schema.init_db()
from logic.db import set_setting
from logic.settings_keys import Settings
from main_pkg import hosts_routes as hr

IDS = ["web", "db", "stamped", "down", "never"]
set_setting(Settings.HOSTS_CONFIG, json.dumps([{"id": i, "enabled": True} for i in IDS]))

db = sqlite3.connect(os.environ["DB_PATH"])
http, svc = [], []
for host, ok_until in (("web", 200), ("db", 300), ("stamped", 300), ("down", 0), ("retired", 300)):
    for ts in (100, 200, 300):
        ok = 1 if ts <= ok_until else 0
        for url in ("https://a/", "https://b/"):
            http.append((ts, host, url, ok))
        for port in (0, 443):
            svc.append((ts, host, 0, port, ok))
db.executemany("INSERT INTO host_http_samples (ts, host_id, url, status_ok, content_match_ok, "
               "dns_resolved) VALUES (?, ?, ?, ?, 1, 1)", http)
db.executemany("INSERT INTO service_samples (ts, host_id, service_idx, port, alive) "
               "VALUES (?, ?, ?, ?, ?)", svc)
db.executemany("INSERT INTO host_provider_last_ok (host_id, provider, last_ok_ts) VALUES (?, ?, ?)",
               [("stamped", "http_probe", 250), ("stamped", "service_probe", 250)])
db.commit()

plans = []
class Spy:
    def __init__(self, c): self._c = c
    def execute(self, sql, params=()):
        if "_samples" in sql:
            plans.append(" | ".join(r[3] for r in self._c.execute("EXPLAIN QUERY PLAN " + sql, params)))
        return self._c.execute(sql, params)
    def __getattr__(self, n): return getattr(self._c, n)
real = hr.db_conn
@contextlib.contextmanager
def spying(*a, **k):
    with real(*a, **k) as c:
        yield Spy(c)
hr.db_conn = spying

idx = hr._build_provider_state_index()
former = {
    "http_probe": dict(db.execute(
        "SELECT host_id, MAX(ts) FROM host_http_samples WHERE status_ok = 1 GROUP BY host_id")),
    "service_probe": dict(db.execute(
        "SELECT host_id, MAX(ts) FROM service_samples WHERE alive = 1 GROUP BY host_id")),
}
last_ok = {p: {h: idx[h][p]["last_ok_ts"] for h in IDS if p in idx.get(h, {})} for p in former}
print("RESULT " + json.dumps({"last_ok": last_ok, "former": former, "plans": plans}))
'''


def _run(tmp_path) -> dict:
    env = dict(os.environ)
    env["DB_PATH"] = str(tmp_path / "state.db")
    env["ENV_FILE_PATH"] = str(tmp_path / "none.env")
    env["SESSION_SECRET"] = "test-secret-provider-state"
    out = subprocess.run([sys.executable, "-c", _SCRIPT], cwd=ROOT, env=env,
                         capture_output=True, text=True, timeout=240, check=False)
    assert out.returncode == 0, out.stderr[-3000:]
    line = [ln for ln in (out.stdout + out.stderr).splitlines() if "RESULT {" in ln][-1]
    return json.loads(line[line.index("RESULT {") + len("RESULT "):])


def test_last_ok_is_the_newest_success_found_by_one_seek_per_host(tmp_path):
    r = _run(tmp_path)
    for provider in ("http_probe", "service_probe"):
        got = r["last_ok"][provider]
        # "web" failed at 300, so its last OK is 200; "stamped" keeps its
        # stamp; "down" and "never" have no success to derive from.
        assert got == {"web": 200, "db": 300, "stamped": 250}, provider
        # Same answer as the former query wherever no stamp overrides it.
        former = r["former"][provider]
        assert {h: former[h] for h in ("web", "db")} == {h: got[h] for h in ("web", "db")}
        assert "down" not in former
    assert len(r["plans"]) == 2, r["plans"]
    for plan in r["plans"]:
        # A plan without `host_id=?` walks every successful sample instead.
        assert "host_id=?" in plan, plan
        assert "SCAN host_http_samples" not in plan and "SCAN service_samples" not in plan, plan

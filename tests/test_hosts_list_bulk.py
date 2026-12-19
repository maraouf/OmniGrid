"""`/api/hosts/list` must not open a database connection per host.

It bulk-reads port scans and HTTP-probe results up front, but then fell
back to the per-host helper for every host MISSING from a bulk map — i.e.
every host never scanned / probed — and read each host's failure state on
its own. ~3 connections (connect + pragmas + close) per host: ~600 for a
194-host fleet, 2–3 s per request, on the endpoint behind the Hosts view and
the refresh after every Admin → Hosts save. Now: a handful of bulk reads.

``logic.db`` reads ``DB_PATH`` at import time, so the check runs in a
subprocess against a throwaway database.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]

_SCRIPT = r'''
import collections, contextlib, json, os, sqlite3, sys, time, traceback
sys.path.insert(0, os.getcwd())
from logic import schema
schema.init_db()
from fastapi.testclient import TestClient
import main
import logic.db as ldb

c = TestClient(main.app)
c.post("/api/local-auth/bootstrap", data={"username": "t", "password": "test-password-1"})
c.post("/api/local-auth/login", data={"username": "t", "password": "test-password-1"})
c.get("/api/me")
H = {"X-CSRF-Token": c.cookies.get("og_csrf") or ""}
hosts = [{"id": f"h{i:02d}", "custom_number": i, "address": f"10.0.0.{i}", "ping": {"enabled": True}}
         for i in range(1, 41)]
assert c.post("/api/hosts/config", json={"hosts": hosts}, headers=H).status_code == 200
db = sqlite3.connect(os.environ["DB_PATH"])
now = int(time.time())
db.execute("INSERT INTO host_port_scans (ts, host_id, scan_id, port, service_hint, banner_excerpt, protocol) "
           "VALUES (?, 'h05', 's1', 22, 'ssh', '', 'tcp')", (now,))
db.execute("INSERT INTO host_failure_state (host_id, provider, first_failure_ts, consecutive_failures, paused, "
           "paused_at, last_error, last_failure_ts) VALUES ('h07', '', ?, 6, 1, ?, 'timeout', ?)", (now, now, now))
db.commit(); db.close()

orig = ldb.db_conn
callers = collections.Counter()

@contextlib.contextmanager
def tracing(*a, **k):
    fr = [f for f in traceback.extract_stack(limit=8)[:-2]
          if "OmniGrid" in f.filename and "logic" + os.sep + "db.py" not in f.filename]
    callers[fr[-1].name if fr else "?"] += 1
    with orig(*a, **k) as cc:
        yield cc

for mod in list(sys.modules.values()):
    if mod is not None and getattr(mod, "db_conn", None) is orig:
        try:
            mod.db_conn = tracing
        except Exception:
            pass
c.get("/api/hosts/list")                      # warm the per-process caches
callers.clear()
r = c.get("/api/hosts/list")
rows = {h["id"]: h for h in r.json()["hosts"]}
print(json.dumps({"status": r.status_code, "callers": callers,
                  "timing": r.headers.get("server-timing") or "",
                  "h05_ports": [p["port"] for p in rows["h05"].get("detected_ports") or []],
                  "h07_paused": rows["h07"].get("sampling_paused")}))
'''


def test_the_hosts_list_does_bulk_reads_not_one_per_host(tmp_path):
    env = dict(os.environ)
    env["DB_PATH"] = str(tmp_path / "list.db")
    env["ENV_FILE_PATH"] = str(tmp_path / "none.env")
    env["SESSION_SECRET"] = "test-secret-hosts-list"
    out = subprocess.run([sys.executable, "-c", _SCRIPT], cwd=ROOT, env=env,
                         capture_output=True, text=True, timeout=240, check=False)
    assert out.returncode == 0, out.stderr[-3000:]
    # The app routes print() through its logger, which prefixes "INFO:".
    line = [ln for ln in (out.stdout + out.stderr).splitlines() if '{"status"' in ln][-1]
    res = json.loads(line[line.index('{"status"'):])
    assert res["status"] == 200
    per_host = {k: v for k, v in res["callers"].items()
                if k in ("_populate_detected_ports", "latest_for_host", "_failure_state_for_host")}
    assert per_host == {}, f"per-host DB reads on the list endpoint: {per_host}"
    assert sum(res["callers"].values()) <= 15, res["callers"]
    # The bulk paths still deliver the data.
    assert res["h05_ports"] == [22]
    assert res["h07_paused"] is True
    # Server-Timing names every phase, in order, each with a duration —
    # it is how the live route's time is split without shell access.
    phases = [p.strip().split(";dur=") for p in res["timing"].split(",")]
    assert [p[0] for p in phases] == ["state", "snapshots", "failures", "ports", "http", "apps",
                                      "rows", "encode", "total"], res["timing"]
    assert all(float(p[1]) >= 0 for p in phases)
    total = float(phases[-1][1])
    assert sum(float(p[1]) for p in phases[:-1]) <= total + 1.0

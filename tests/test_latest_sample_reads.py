"""The Hosts list's "latest sample" reads cost per host / per chip, not per
stored sample.

`bulk_latest_for_hosts` (HTTP probe) and `bulk_latest_for_chips` /
`bulk_latest_per_port_for_chips` (app probes) used to `GROUP BY` over every
sample in the retention window — ~500k rows on a ~180-host fleet over 7 days,
the bulk of what was left of the list's time once the per-host connections
were gone. They now seek each host's / chip's newest tick through an index.

Checked two ways: the answers (newest tick wins, every URL of that tick, the
per-port rows of the newest rollup tick, a removed port drops out) and the
query plans (no full SCAN of either sample table).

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
import json, os, sqlite3, sys
sys.path.insert(0, os.getcwd())
from logic import schema
schema.init_db()
from logic import host_http_sampler as hs, service_sampler as ss
from logic.db import db_conn

db = sqlite3.connect(os.environ["DB_PATH"])
http = []
for ts in (100, 200, 300):
    for url in ("https://a/", "https://b/"):
        http.append((ts, "web", url, 200 if ts == 300 else 500, 1 if ts == 300 else 0))
http.append((250, "db", "https://c/", 200, 1))
db.executemany("INSERT INTO host_http_samples (ts, host_id, url, status_code, status_ok, "
               "content_match_ok, dns_resolved) VALUES (?, ?, ?, ?, ?, 1, 1)", http)
svc = []
for ts in (100, 200, 300):
    svc.append((ts, "web", 0, 0, 1 if ts == 300 else 0))          # single-port chip
    svc.append((ts, "web", 1, 0, 1))                               # multi-port rollup
    svc.append((ts, "web", 1, 9000, 1))
    if ts < 300:
        svc.append((ts, "web", 1, 9443, 0))                        # port removed after tick 200
    svc.append((ts, "web", 1, 8080, 1 if ts == 300 else 0))
db.executemany("INSERT INTO service_samples (ts, host_id, service_idx, port, alive) "
               "VALUES (?, ?, ?, ?, ?)", svc)
db.commit()

out = {}
h = hs.bulk_latest_for_hosts(["web", "db", "never"])
out["http_hosts"] = sorted(h)
out["http_web_ts"] = h["web"]["ts"]
out["http_web_urls"] = sorted(u["url"] for u in h["web"]["urls"])
out["http_web_ok"] = h["web"]["url_count_ok"]
chips = [("web", 0), ("web", 1), ("web", 2), ("never", 0)]
a = ss.bulk_latest_for_chips(chips)
out["apps"] = {k: {str(i): [v["ts"], v["alive"]] for i, v in m.items()} for k, m in a.items()}
pp = ss.bulk_latest_per_port_for_chips(chips)
out["per_port"] = {f"{k[0]}/{k[1]}": [[r["port"], r["ts"], r["alive"]] for r in v] for k, v in pp.items()}
out["empty"] = [ss.bulk_latest_for_chips([]), ss.bulk_latest_per_port_for_chips([]),
                hs.bulk_latest_for_hosts([])]

# Query plans, captured by running EXPLAIN QUERY PLAN on what each function sends.
plans = []
orig = sqlite3.Connection.execute
class Spy:
    def __init__(self, c): self._c = c
    def execute(self, sql, params=()):
        if "json_each" in sql:
            plans.append(" | ".join(r[3] for r in self._c.execute("EXPLAIN QUERY PLAN " + sql, params)))
        return self._c.execute(sql, params)
    def __getattr__(self, n): return getattr(self._c, n)
import contextlib, logic.host_http_sampler as m1, logic.service_sampler as m2
real = m1.db_conn
@contextlib.contextmanager
def spying(*a, **k):
    with real(*a, **k) as c:
        yield Spy(c)
m1.db_conn = m2.db_conn = spying
hs.bulk_latest_for_hosts(["web", "db"])
ss.bulk_latest_for_chips(chips)
ss.bulk_latest_per_port_for_chips(chips)
out["plans"] = plans
print("RESULT " + json.dumps(out))
'''


def _run(tmp_path) -> dict:
    env = dict(os.environ)
    env["DB_PATH"] = str(tmp_path / "latest.db")
    env["ENV_FILE_PATH"] = str(tmp_path / "none.env")
    env["SESSION_SECRET"] = "test-secret-latest-reads"
    out = subprocess.run([sys.executable, "-c", _SCRIPT], cwd=ROOT, env=env,
                         capture_output=True, text=True, timeout=240, check=False)
    assert out.returncode == 0, out.stderr[-3000:]
    line = [ln for ln in (out.stdout + out.stderr).splitlines() if "RESULT {" in ln][-1]
    return json.loads(line[line.index("RESULT {") + len("RESULT "):])


def test_latest_reads_answer_from_the_newest_tick_and_never_scan_the_samples(tmp_path):
    r = _run(tmp_path)
    # HTTP: newest tick per host, every URL of that tick; unknown host absent.
    assert r["http_hosts"] == ["db", "web"]
    assert r["http_web_ts"] == 300
    assert r["http_web_urls"] == ["https://a/", "https://b/"]
    assert r["http_web_ok"] == 2
    # Apps: newest rollup per configured chip; chips with no samples absent.
    assert r["apps"] == {"web": {"0": [300, True], "1": [300, True]}}
    # Per-port: the newest rollup tick's ports, sorted; 9443 left the chip.
    assert r["per_port"] == {"web/1": [[8080, 300, True], [9000, 300, True]]}
    assert r["empty"] == [{}, {}, {}]
    # Every read seeks by index — no full SCAN of a sample table.
    assert len(r["plans"]) == 3, r["plans"]
    for plan in r["plans"]:
        assert "SCAN host_http_samples" not in plan and "SCAN service_samples" not in plan, plan
        assert "SCAN s " not in plan + " ", plan

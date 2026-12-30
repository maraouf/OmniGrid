"""One service-probe sampler tick: its database work stays off the event loop.

The tick used to open a connection and commit once per sample row — ~400 a
tick for ~170 probed apps — on the event loop, and opened with a ROW_NUMBER()
window that sorted every stored rollup row. On the production VM's disk a
slow commit stalled every request in flight. Now the tick reads each chip's
last state with one index seek per chip and writes the whole tick in one
transaction, both in a worker thread.

Runs ONE real tick of `service_sampler_loop` against a throwaway database,
with the network probes stubbed, and checks: the rows written (rollup + per
port, failures included), that no database connection of the sampler's was
opened on the event-loop thread, that `_persist_row` (per-row commit) was not
used, and that the healthy→failing notification still fires only for a chip
whose previous rollup was healthy.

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
import asyncio, contextlib, json, os, sqlite3, sys, threading, types
sys.path.insert(0, os.getcwd())
from logic import schema
schema.init_db()
import logic.service_sampler as ss
import logic.ops as ops

db = sqlite3.connect(os.environ["DB_PATH"])
# Previous tick (ts=100): chip 0 healthy, chip 1 already failing.
db.execute("INSERT INTO service_samples (ts, host_id, service_idx, port, alive) VALUES (100, 'web', 0, 0, 1)")
db.execute("INSERT INTO service_samples (ts, host_id, service_idx, port, alive) VALUES (100, 'web', 1, 0, 0)")
db.commit(); db.close()

def target(idx, port, sub_ports=()):
    return {"host_id": "web", "service_idx": idx, "service_name": f"app{idx}", "probe_type": "tcp",
            "url": "", "host": "10.0.0.9", "port": port, "path": "/", "expected_status": 0,
            "sub_ports": [{"host": "x", "port": p, "protocol": "tcp", "label": "", "probe_path": "/",
                           "probe_status": 0, "probe_type": "tcp"} for p in sub_ports],
            "beszel_agent": False, "beszel_name": "web"}

ss._curated_service_probe_targets = lambda: [target(0, 22), target(1, None, (80, 443))]
ss.get_setting_bool = lambda key: True

async def fake_tcp(host, port, timeout):
    # Everything down except port 443 — chip 0 fails (new), chip 1 is up.
    return {"alive": port == 443, "rtt_ms": 5 if port == 443 else None,
            "error": None if port == 443 else "refused"}
ss._probe_tcp = fake_tcp

per_row = []
_real_persist_row = ss._persist_row
ss._persist_row = lambda *a, **k: per_row.append(a)

main_thread = threading.main_thread()
on_loop = []
real_conn = ss.db_conn
@contextlib.contextmanager
def watching(*a, **k):
    if threading.current_thread() is main_thread:
        on_loop.append(1)
    with real_conn(*a, **k) as c:
        yield c
ss.db_conn = watching

notified = []
async def fake_notify(title, body, severity, **kw):
    notified.append(kw.get("metadata", {}).get("service_name"))
ops.notify = fake_notify

sleeps = []
real_asyncio = asyncio
async def fake_sleep(s):
    sleeps.append(s)
    if len(sleeps) > 1:          # 1st = first-tick delay; 2nd = after the tick
        raise asyncio.CancelledError
ss.asyncio = types.SimpleNamespace(**{n: getattr(real_asyncio, n) for n in dir(real_asyncio) if not n.startswith("__")})
ss.asyncio.sleep = fake_sleep

async def main():
    try:
        await ss.service_sampler_loop()
    except asyncio.CancelledError:
        pass
asyncio.run(main())

db = sqlite3.connect(os.environ["DB_PATH"])
rows = db.execute("SELECT service_idx, port, alive FROM service_samples WHERE ts > 100 "
                  "ORDER BY service_idx, port").fetchall()
print("RESULT " + json.dumps({"rows": rows, "per_row": len(per_row), "on_loop": len(on_loop),
                              "notified": notified, "ticks": len(sleeps)}))
'''


def test_one_tick_writes_in_one_batch_off_the_event_loop(tmp_path):
    env = dict(os.environ)
    env["DB_PATH"] = str(tmp_path / "tick.db")
    env["ENV_FILE_PATH"] = str(tmp_path / "none.env")
    env["SESSION_SECRET"] = "test-secret-service-tick"
    out = subprocess.run([sys.executable, "-c", _SCRIPT], cwd=ROOT, env=env,
                         capture_output=True, text=True, timeout=240, check=False)
    assert out.returncode == 0, out.stderr[-3000:]
    line = [ln for ln in (out.stdout + out.stderr).splitlines() if "RESULT {" in ln][-1]
    r = json.loads(line[line.index("RESULT {") + len("RESULT "):])
    assert r["ticks"] == 2, r
    # Chip 0 rollup (down) + chip 1 rollup (up) + chip 1's two ports.
    assert r["rows"] == [[0, 0, 0], [1, 0, 1], [1, 80, 0], [1, 443, 1]]
    assert r["per_row"] == 0, "the tick wrote through the per-row helper"
    assert r["on_loop"] == 0, "the tick opened a sampler DB connection on the event loop"
    # Chip 0 went healthy → failing: one notification. Chip 1 is up now.
    assert r["notified"] == ["app0"]

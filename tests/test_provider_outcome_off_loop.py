"""`record_provider_outcome` keeps its database work off the event loop.

Every probe result of every sampler — per host, per provider, per tick —
goes through it: a successful one cleared the failure row and stamped
`host_provider_last_ok`, a failed one read and updated the streak. All of it
ran on the event loop, hundreds of commits a tick on a ~180-host fleet, each
stalling every request in flight. Now the database half runs in a worker
thread; the pause notification and the SSE events, which need the loop,
stay on it.

Drives one host through fail → fail (auto-pause at 2 rounds) → ok and checks
the stored state, the events, the notification, and which thread did what.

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
import asyncio, contextlib, json, os, sqlite3, sys, threading
sys.path.insert(0, os.getcwd())
from logic import schema
schema.init_db()
import main
import logic.host_metrics_sampler as hms
from logic import events

main_thread = threading.main_thread()
on_loop = []
real_conn = hms.db_conn
@contextlib.contextmanager
def watching(*a, **k):
    if threading.current_thread() is main_thread:
        on_loop.append(1)
    with real_conn(*a, **k) as c:
        yield c
hms.db_conn = watching

published = []
real_publish = events.publish
def spy_publish(type_, payload=None, *a, **k):
    published.append([type_, (payload or {}).get("paused"), (payload or {}).get("cleared"),
                      threading.current_thread() is main_thread])
events.publish = spy_publish

spawned = []
def spy_spawn(coro, label=""):
    spawned.append([label, threading.current_thread() is main_thread])
    coro.close()
main.spawn_background_task = spy_spawn

def state():
    db = sqlite3.connect(os.environ["DB_PATH"])
    r = db.execute("SELECT consecutive_failures, paused FROM host_failure_state "
                   "WHERE host_id='h1' AND provider=''").fetchone()
    db.close()
    return list(r) if r else None

async def main_():
    out = {}
    await hms.record_provider_outcome("h1", "", False, error="timeout", round_threshold=2)
    out["after_1"] = state()
    await hms.record_provider_outcome("h1", "", False, error="timeout", round_threshold=2)
    out["after_2"] = state()
    await hms.record_provider_outcome("h1", "", True)
    out["after_ok"] = state()
    return out

out = asyncio.run(main_())
out.update({"on_loop": len(on_loop), "published": published, "spawned": spawned})
print("RESULT " + json.dumps(out))
'''


def test_outcomes_write_in_a_worker_thread_and_announce_on_the_loop(tmp_path):
    env = dict(os.environ)
    env["DB_PATH"] = str(tmp_path / "outcome.db")
    env["ENV_FILE_PATH"] = str(tmp_path / "none.env")
    env["SESSION_SECRET"] = "test-secret-outcome"
    out = subprocess.run([sys.executable, "-c", _SCRIPT], cwd=ROOT, env=env,
                         capture_output=True, text=True, timeout=240, check=False)
    assert out.returncode == 0, out.stderr[-3000:]
    line = [ln for ln in (out.stdout + out.stderr).splitlines() if "RESULT {" in ln][-1]
    r = json.loads(line[line.index("RESULT {") + len("RESULT "):])
    # The streak: recorded, then auto-paused at the 2nd round, then cleared.
    assert r["after_1"] == [1, 0]
    assert r["after_2"] == [2, 1]
    assert r["after_ok"] is None
    # No failure-state connection was opened on the event-loop thread.
    assert r["on_loop"] == 0, "record_provider_outcome touched the DB on the event loop"
    # Paused, then cleared — both published from the loop thread.
    changed = [p for p in r["published"] if p[0] == "host:failure_state_changed"]
    assert changed == [["host:failure_state_changed", True, None, True],
                       ["host:failure_state_changed", False, True, True]], r["published"]
    # One pause notification, spawned from the loop thread.
    assert len(r["spawned"]) == 1 and r["spawned"][0][1] is True, r["spawned"]

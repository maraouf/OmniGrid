"""A host whose node-exporter is dead stops being probed until it is resumed.

One machine that had been off for weeks was marked "node-exporter paused" and
still probed every round by both samplers, an error line each time: they only
looked at the whole-host row, and that one could never become paused, because
its failures were recorded with "0 rounds" ("never pause") in place of the
time window the setting promises.

Runs the real probe functions against a stub exporter and a throwaway database.
``logic.db`` reads ``DB_PATH`` at import time, so this runs in a subprocess.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]

_SCRIPT = r'''
import asyncio, json, os, sqlite3, sys, time
sys.path.insert(0, os.getcwd())
from logic import schema
schema.init_db()
import main
import logic.host_metrics_sampler as hms
import logic.host_net_sampler as net
from logic import host_resume
from logic.tuning import Tunable

HOST = {"id": "h1", "ne_url": "http://127.0.0.1:9/metrics", "enabled": True}
rounds, interval = int(sys.argv[1]), int(sys.argv[2])
hms._host_provider_config = lambda: {"h1": {"node_exporter"}}
real_tuning = hms.tuning.tuning_int
hms.tuning.tuning_int = lambda k, *a, **kw: (
    rounds if k == Tunable.NODE_EXPORTER_FAILURE_PAUSE_ROUNDS else real_tuning(k, *a, **kw))

probes = []
async def dead(_client, _url, timeout=0):
    probes.append(1)
    return {"exporter_error": "connection refused"}
hms._ne.probe_node = dead

notified = []
def spy_spawn(coro, label=""):
    notified.append(label)
    coro.close()
main.spawn_background_task = spy_spawn

clock, real_time = [0.0], time.time
time.time = lambda: real_time() + clock[0]

def rows():
    db = sqlite3.connect(os.environ["DB_PATH"])
    r = {p or "host": [n, paused] for p, n, paused in db.execute(
        "SELECT provider, consecutive_failures, paused FROM host_failure_state")}
    db.close()
    return r

async def ticks(n):
    before = len(probes)
    for _ in range(n):
        await hms._probe_one(None, HOST, asyncio.Semaphore(1))
        clock[0] += interval
    return len(probes) - before

async def main_():
    out = {"first": await ticks(20), "rows": rows(), "notified": len(notified)}
    before = len(probes)
    await net._probe_one(None, HOST)
    out["net_probes"] = len(probes) - before
    if sys.argv[3] == "web":
        import types
        import main_pkg.hosts_routes as hr
        hr._load_hosts_config = lambda: [HOST]
        await asyncio.to_thread(hr.api_hosts_provider_resume,
            "h1", "node_exporter", types.SimpleNamespace(headers={}, cookies={}),
            types.SimpleNamespace(username="admin"))
    else:
        host_resume.resume("h1", "node_exporter")
    out["rows_after_resume"] = rows()
    out["one_more"] = await ticks(1)
    out["rows_after_one_more"] = rows()
    return out

out = asyncio.run(main_())
sys.stdout.write("\nRESULT " + json.dumps(out) + "\n")
sys.stdout.flush()
os._exit(0)
'''


def _run(tmp_path, rounds: int, interval: int, resume: str = "chat") -> dict:
    env = {**os.environ, "DB_PATH": str(tmp_path / "og.db"), "PYTHONIOENCODING": "utf-8",
           "ENV_FILE_PATH": str(tmp_path / "none.env")}
    p = subprocess.run([sys.executable, "-c", _SCRIPT, str(rounds), str(interval), resume],
                       cwd=ROOT, env=env, capture_output=True, text=True,
                       encoding="utf-8", timeout=180)
    line = next((x for x in p.stdout.splitlines() if "RESULT " in x), None)
    assert line, p.stdout[-2000:] + p.stderr[-2000:]
    return json.loads(line.split("RESULT ", 1)[1])


@pytest.mark.parametrize("resume", ["web", "chat"])
def test_a_paused_node_exporter_is_not_probed_and_resume_starts_afresh(tmp_path, resume):
    # A round a minute: 5 rounds come long before the 15-minute window.
    out = _run(tmp_path, rounds=5, interval=60, resume=resume)
    assert out["first"] == 5
    assert out["rows"]["node_exporter"] == [5, 1]
    assert out["rows"]["host"][1] == 0
    assert out["notified"] == 1
    assert out["net_probes"] == 0
    # Resume forgets the old window too, so one failure does not pause again.
    assert out["rows_after_resume"] == {}
    assert out["one_more"] == 1
    assert out["rows_after_one_more"] == {"node_exporter": [1, 0], "host": [1, 0]}


@pytest.mark.parametrize("rounds", [0, 50])
def test_the_time_window_pauses_the_whole_host(tmp_path, rounds):
    # The rounds limit is off or far away: 900 s at 300 s a round is the 4th.
    out = _run(tmp_path, rounds=rounds, interval=300)
    assert out["first"] == 4
    assert out["rows"]["host"] == [4, 1]
    assert out["notified"] == 1
    assert out["net_probes"] == 0
    # Resuming node-exporter alone leaves a whole-host pause in place.
    assert out["rows_after_resume"] == {"host": [4, 1]}
    assert out["one_more"] == 0

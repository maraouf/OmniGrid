"""The Hosts list starts from the background readings, not from the last visit.

A host's full record is saved when somebody opens it. On 29 December the list
showed values 2 to 4 days old although every host had been measured minutes
before.
"""
from __future__ import annotations

import json

from tests.support import run_isolated

_BODY = r'''
GIB = 1024 ** 3
now = int(time.time()); old = now - 4 * 86400
hosts = [{"id": h, "custom_number": i, "address": f"192.0.2.{i}", "beszel_name": h}
         for i, h in enumerate(["nas", "idle", "gone", "new"], 1)]
assert J("POST", "/api/hosts/config", {"hosts": hosts}).status_code == 200
saved = {"host_cpu_percent": 90.0, "host_mem_total": 8 * GIB, "host_mem_used": 7 * GIB, "host_mem_percent": 87.5,
         "host_disk_total": 1000 * GIB, "host_disk_used": 100 * GIB, "host_disk_percent": 10.0, "host_kernel": "6.1"}
for h in ("nas", "idle", "gone"):
    sql("INSERT INTO host_snapshots(host, ts, data) VALUES (?,?,?)", h, old, json.dumps(saved))
# Two providers on `nas`: only SNMP counts the disk the page shows.
sql("INSERT INTO host_beszel_samples(ts,host_id,cpu_percent,mem_total,mem_used,disk_total,disk_used) VALUES (?,?,?,?,?,?,?)",
    now - 60, "nas", 5.0, 8 * GIB, 2 * GIB, 10 * GIB, 1 * GIB)
sql("INSERT INTO host_snmp_samples(ts,host_id,cpu_used_pct,mem_total,mem_used,disk_total,disk_used) VALUES (?,?,?,?,?,?,?)",
    now - 90, "nas", 6.0, 8 * GIB, 3 * GIB, 1000 * GIB, 920 * GIB)
# A real zero is a reading; one from two hours ago is not the present.
sql("INSERT INTO host_metrics_samples(ts,host_id,cpu_percent) VALUES (?,?,?)", now - 60, "idle", 0.0)
sql("INSERT INTO host_metrics_samples(ts,host_id,cpu_percent) VALUES (?,?,?)", now - 7200, "gone", 1.0)
from logic import gather
gather.forget_cached_snapshots()
rows = {h["id"]: h for h in c.get("/api/hosts/list").json()["hosts"]}
print("RESULT" + json.dumps({h: {k: rows[h].get(k) for k in
    ("cpu_percent", "mem_percent", "disk_percent", "status", "_stale_fields", "kernel")} for h in rows}))
'''


def _rows(tmp_path):
    out = run_isolated(tmp_path, _BODY)
    return json.loads(out[out.index("RESULT") + 6:].splitlines()[0])


def test_the_list_shows_the_newest_background_readings(tmp_path):
    rows = _rows(tmp_path)
    nas = rows["nas"]
    assert nas["cpu_percent"] == 5.0
    assert nas["mem_percent"] == 25.0
    assert nas["disk_percent"] == 92.0, "the disk must come from the provider that counts the page's disk"
    assert not {"host_cpu_percent", "host_mem_used", "host_disk_percent"} & set(nas["_stale_fields"])
    assert "host_kernel" in nas["_stale_fields"] and nas["kernel"] == "6.1"
    assert nas["status"] == "up"
    # Only the CPU was measured: the rest stays saved, and marked so.
    assert rows["idle"]["cpu_percent"] == 0
    assert "host_cpu_percent" not in rows["idle"]["_stale_fields"]
    assert rows["idle"]["mem_percent"] == 87.5 and "host_mem_percent" in rows["idle"]["_stale_fields"]
    assert rows["gone"]["cpu_percent"] == 90.0 and "host_cpu_percent" in rows["gone"]["_stale_fields"]
    assert rows["new"]["cpu_percent"] == 0


def test_a_sampler_round_dates_the_healthy_hosts_and_leaves_paused_ones_alone(tmp_path):
    out = run_isolated(tmp_path, r'''
from logic.host_metrics_sampler import record_providers_ok
for h, n, p in (("failing", 2, 0), ("paused", 5, 1)):
    sql("INSERT INTO host_failure_state(host_id,provider,first_failure_ts,consecutive_failures,paused,paused_at,"
        "last_error,last_failure_ts) VALUES (?,'pulse',1,?,?,1,'x',1)", h, n, p)
asyncio.run(record_providers_ok(["ok", "failing", "paused"], "pulse"))
print("RESULT" + json.dumps({
    "dated": sorted(r[0] for r in sql("SELECT host_id FROM host_provider_last_ok WHERE provider='pulse'")),
    "failures": [list(r) for r in sql("SELECT host_id, paused FROM host_failure_state WHERE provider='pulse'")]}))
''')
    res = json.loads(out[out.index("RESULT") + 6:].splitlines()[0])
    assert res == {"dated": ["failing", "ok"], "failures": [["paused", 1]]}

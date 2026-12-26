"""A host is "up" because something reached it, not because it once was."""
from __future__ import annotations

from tests.support import run_isolated

_SETUP = r'''
import asyncio
from main_pkg import hosts_merge_routes as hm, hosts_routes as hr
from logic import gather
from logic.db import set_setting
H1 = {"id": "h1", "enabled": True, "beszel_name": "b1"}
set_setting("hosts_config", json.dumps([H1]))
def state(**kw):
    s = {k: "" for k in ("webmin_user", "webmin_password", "snmp_default_community", "snmp_default_version", "snmp_v3_user", "snmp_v3_auth_key", "snmp_v3_priv_key")}
    s.update(active={"beszel"}, beszel_map={}, pulse_map={}, errors={}, webmin_verify=True, webmin_creds_ok=False,
             webmin_aliases={}, snmp_default_port=161, snmp_aliases={}, **kw)
    return s
def status(st, h=H1):
    merged, hit = asyncio.run(hm._merge_one_host(h, st))
    hr._invalidate_provider_state_cache()
    return hm._shape_host_api_row(h, merged, hit, active=st["active"])["status"], merged
gather.save_host_snapshots({"h1": {"host_uptime_s": 1000, "host_cpu_percent": 5}})
'''


def test_a_down_host_with_old_figures_is_down(tmp_path):
    run_isolated(tmp_path, _SETUP + r'''
st = state(); st["beszel_map"] = {"b1": {"beszel_status": "down"}}
got, merged = status(st)
assert got == "down", got
assert "host_uptime_s" in merged["_stale_fields"]
row = c.get("/api/hosts/list").json()["hosts"][0]
assert row["status"] == "up", row["status"]          # skeleton: nobody was asked yet
''')


def test_no_answer_is_unknown_but_one_missed_round_is_not(tmp_path):
    run_isolated(tmp_path, _SETUP + r'''
assert status(state())[0] == "unknown"
sql("DELETE FROM host_failure_state")
sql("INSERT INTO host_provider_last_ok(host_id, provider, last_ok_ts) VALUES ('h1','beszel',?)", int(time.time()))
hr._invalidate_provider_state_cache()
assert status(state())[0] == "up"
assert status(state())[0] == "unknown"
''')


def test_one_hub_reply_counts_once(tmp_path):
    run_isolated(tmp_path, _SETUP + r'''
one = state()
for _ in range(6):
    status(one)
assert sql("SELECT consecutive_failures, paused FROM host_failure_state WHERE provider='beszel'") == [(1, 0)]
status(state())
assert sql("SELECT consecutive_failures FROM host_failure_state WHERE provider='beszel'") == [(2,)]
''')


def test_old_figures_expire_even_when_the_host_never_answers(tmp_path):
    run_isolated(tmp_path, _SETUP + r'''
ts = sql("SELECT ts FROM host_snapshots")
status(state())
assert sql("SELECT ts FROM host_snapshots") == ts
data = json.loads(sql("SELECT data FROM host_snapshots")[0][0])
assert data["_meta_stale_since"]["host_uptime_s"] > 0
data["_meta_stale_since"] = {k: time.time() - 90 * 86400 for k in data["_meta_stale_since"]}
sql("UPDATE host_snapshots SET data = ?", json.dumps(data)); gather.forget_cached_snapshots()
for _ in range(2):
    assert "host_uptime_s" not in status(state())[1]
''')


def test_a_value_the_device_stopped_sending_expires_while_it_answers(tmp_path):
    """Switches showed 100 % CPU they never reported. The device keeps answering
    and is looked at all day, and neither may start the value's day again."""
    run_isolated(tmp_path, _SETUP + r'''
from logic import snmp
SW = {"id": "sw", "enabled": True, "address": "192.0.2.9", "snmp_name": "sw", "snmp": {"enabled": True}}
set_setting("hosts_config", json.dumps([SW]))
async def answers(*_a, **_k):
    return {"hosts": {"sw": {"host_hostname": "sw", "host_uptime_s": 500, "snmp_name": "sw"}}, "error": None}
snmp.probe_snmp = answers
gather.save_host_snapshots({"sw": {"host_cpu_percent": 100.0, "host_uptime_s": 400}})
began = time.time(); clock = [began]; time.time = lambda: clock[0]
def cpu(hours):
    clock[0] = began + hours * 3600
    gather.forget_cached_snapshots()
    st = state(); st["active"] = {"snmp"}
    got, merged = status(st, SW)
    assert (got, merged["host_uptime_s"]) == ("up", 500), (hours, got, merged)
    return merged.get("host_cpu_percent"), "host_cpu_percent" in (merged.get("_stale_fields") or [])
for hours in (0, 1, 8, 16, 23):
    assert cpu(hours) == (100.0, True), hours
for hours in (25, 26, 60):
    assert cpu(hours) == (None, False), hours
assert "host_cpu_percent" not in json.loads(sql("SELECT data FROM host_snapshots WHERE host='sw'")[0][0])
''')


def test_the_list_does_not_call_a_silent_host_up(tmp_path):
    run_isolated(tmp_path, _SETUP + r'''
from logic import reachability
def listed():
    hr._invalidate_provider_state_cache()
    return c.get("/api/hosts/list").json()["hosts"][0]["status"]
def pinged(alive, ago=10):
    sql("DELETE FROM ping_samples")
    sql("INSERT INTO ping_samples(ts, host_id, alive) VALUES (?, 'h1', ?)", int(time.time()) - ago, alive)
    reachability._cache.update(ts=time.time(), map=reachability._build(time.time()), building=False)
pinged(1); assert listed() == "up"
pinged(0); assert listed() == "down"
# A ping round is recorded as done whether or not the host answered it.
sql("INSERT INTO host_provider_last_ok(host_id, provider, last_ok_ts) VALUES ('h1','ping',?)", int(time.time()))
assert listed() == "down"
# Ping is blocked, but the agent still reports.
sql("INSERT INTO host_provider_last_ok(host_id, provider, last_ok_ts) VALUES ('h1','beszel',?)", int(time.time()))
assert listed() == "up"
# An old failure says nothing about now.
sql("DELETE FROM host_provider_last_ok"); pinged(0, ago=86400); assert listed() == "up"
''')

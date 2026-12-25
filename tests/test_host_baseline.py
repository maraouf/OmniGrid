"""The arrow beside a host's CPU, memory and disk: is this usual for it?"""
from tests.support import run_isolated

SEED = r'''
from logic import host_baseline as hb
now = int(time.time())
db = sqlite3.connect(os.environ["DB_PATH"])
def fill(table, cpu_col, host, n=60):
    db.executemany(
        f"INSERT INTO {table} (ts, host_id, {cpu_col}, mem_used, mem_total, disk_used, disk_total) "
        "VALUES (?,?,?,?,?,?,?)",
        [(now - i * 60, host, 10 + i % 3, 400 + i % 3, 1000, 700, 1000) for i in range(n)])
    db.commit()
'''


def test_every_provider_table_feeds_the_baseline(tmp_path):
    run_isolated(tmp_path, SEED + r'''
tables = [t for t in hb._SOURCES if t != "ping_samples"]
assert len(tables) == 5
for i, table in enumerate(tables):
    fill(table, hb._SOURCES[table]["cpu_pct"], f"h{i}")
    bl = hb.compute_baselines(f"h{i}")
    assert set(bl) == {"cpu_pct", "mem_pct", "disk_pct"}, (table, bl)
    assert {b["source"] for b in bl.values()} == {table}, bl
    assert bl["cpu_pct"]["median"] == 11 and bl["cpu_pct"]["sample_count"] == 60, (table, bl)
    assert abs(bl["mem_pct"]["median"] - 40.1) < 0.01 and bl["disk_pct"]["median"] == 70, (table, bl)
''')


def test_a_value_is_judged_only_against_its_own_provider(tmp_path):
    """node-exporter counts every disk (70 %), Beszel one of them (14 %)."""
    run_isolated(tmp_path, SEED + r'''
fill("host_metrics_samples", "cpu_percent", "h")
fill("host_beszel_samples", "cpu_percent", "h")
db.execute("UPDATE host_beszel_samples SET disk_used = 140"); db.commit()
hb.compute_baselines("h")
got = hb.host_drift_for_api("h")
assert (got["disk_pct"]["median"], got["disk_pct"]["value"], got["disk_pct"]["indicator"]) == (70, 70, "━"), got
# node-exporter stops: the next round moves to Beszel, value and normal together
db.execute("UPDATE host_metrics_samples SET ts = ts - 90000"); db.commit()
assert hb.host_drift_for_api("h") == {}
hb.compute_baselines("h")
got = hb.host_drift_for_api("h")
assert (got["disk_pct"]["median"], got["disk_pct"]["value"]) == (14, 14), got
''')


def test_a_metric_one_provider_lacks_comes_from_the_next(tmp_path):
    run_isolated(tmp_path, SEED + r'''
fill("host_metrics_samples", "cpu_percent", "h")
db.execute("UPDATE host_metrics_samples SET cpu_percent = NULL, disk_total = 0"); db.commit()
values, source = hb._fetch_host_metric_samples(db, "h", 0)
assert not values["cpu_pct"] and not values["disk_pct"], values   # missing is not zero
fill("host_snmp_samples", "cpu_used_pct", "h")
source = {m: b["source"] for m, b in hb.compute_baselines("h").items()}
assert source == {"cpu_pct": "host_snmp_samples", "mem_pct": "host_metrics_samples",
                  "disk_pct": "host_snmp_samples"}, source
''')


def test_a_table_that_cannot_be_read_is_logged_and_costs_only_itself(tmp_path):
    out = run_isolated(tmp_path, SEED + r'''
fill("host_webmin_samples", "cpu_percent", "h")
db.execute("DROP TABLE host_pulse_samples"); db.commit()
assert len(hb._fetch_host_metric_samples(db, "h", 0)[0]["cpu_pct"]) == 60
''')
    assert "error reading host_pulse_samples for h" in out


def test_the_arrow_needs_a_real_difference(tmp_path):
    run_isolated(tmp_path, SEED + r'''
fill("host_metrics_samples", "cpu_percent", "h")
hb.compute_baselines("h")
def arrows(cpu, mem, disk):
    db.execute("UPDATE host_metrics_samples SET cpu_percent=?, mem_used=?, disk_used=? WHERE ts=?", (cpu, mem, disk, now))
    db.commit()
    d = hb.host_drift_for_api("h")
    return "".join(d[m]["indicator"] if m in d else "." for m in ("cpu_pct", "mem_pct", "disk_pct"))
assert arrows(15, 440, 740) == "━━━", arrows(15, 440, 740)
assert arrows(90, 700, 900) == "▲▲▲", arrows(90, 700, 900)
assert arrows(1, 100, 100) == "▼▼▼", arrows(1, 100, 100)
assert J("POST", "/api/settings", {"tuning_host_baseline_min_delta_pct": "0"}).status_code == 200
assert arrows(15, 440, 740) == "▲▲.", arrows(15, 440, 740)   # disk never moved: no range to judge by
''')


def test_a_usual_value_carries_no_arrow(tmp_path):
    from tests.support import run_page
    got = run_page(tmp_path, r'''
const {page: a} = make({answer: () => ({})});
const h = {id: "h", drift: {
  cpu_pct: {indicator: "▲", value: 90, median: 10.04}, mem_pct: {indicator: "━", value: 40, median: 40},
  disk_pct: {indicator: "▼", value: 1, median: 70}}};
done(["cpu_pct", "mem_pct", "disk_pct", "ping_rtt_ms"].map(m => a.hostDriftIndicator(h, m)));
''')
    assert got[1] is None and got[3] is None
    assert [got[0]["indicator"], got[0]["tone"], got[2]["tone"]] == ["▲", "drift-above", "drift-below"]

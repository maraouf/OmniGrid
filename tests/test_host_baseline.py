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
for i, (table, cpu) in enumerate(hb._SAMPLE_TABLES):
    fill(table, cpu, f"h{i}")
    bl = hb.compute_baselines(f"h{i}")
    assert set(bl) == {"cpu_pct", "mem_pct", "disk_pct"}, (table, bl)
    assert bl["cpu_pct"]["median"] == 11 and bl["cpu_pct"]["sample_count"] == 60, (table, bl)
    assert abs(bl["mem_pct"]["median"] - 40.1) < 0.01 and bl["disk_pct"]["median"] == 70, (table, bl)
''')


def test_a_missing_reading_is_not_a_zero(tmp_path):
    run_isolated(tmp_path, SEED + r'''
db.executemany("INSERT INTO host_metrics_samples (ts, host_id, cpu_percent, mem_used, mem_total) "
               "VALUES (?, 'h', NULL, 5, 0)", [(now - i * 60,) for i in range(60)])
db.commit()
got = hb._fetch_host_metric_samples(db, "h", 0)
assert got == {m: [] for m in hb.METRICS}, got
''')


def test_a_table_that_cannot_be_read_is_logged_and_costs_only_itself(tmp_path):
    out = run_isolated(tmp_path, SEED + r'''
fill("host_beszel_samples", "cpu_percent", "h")
db.execute("DROP TABLE host_pulse_samples"); db.commit()
assert len(hb._fetch_host_metric_samples(db, "h", 0)["cpu_pct"]) == 60
''')
    assert "error reading host_pulse_samples for h" in out


def test_the_arrow_needs_a_real_difference(tmp_path):
    run_isolated(tmp_path, SEED + r'''
fill("host_metrics_samples", "cpu_percent", "h")
hb.compute_baselines("h")
def arrows(cpu, mem, disk):
    d = hb.host_drift_for_api("h", {"host_cpu_percent": cpu, "host_mem_used": mem, "host_mem_total": 1000,
                                    "host_disk_used": disk, "host_disk_total": 1000})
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

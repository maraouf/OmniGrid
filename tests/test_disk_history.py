"""The disk chart, the forecast and the arrow follow the disk the page shows."""
from tests.support import run_isolated

SEED = r'''
from logic import disk_history as dh, gather, host_baseline as hb
now = int(time.time()); G = 1024 ** 3
db = sqlite3.connect(os.environ["DB_PATH"])
def disk(table, used, total, host="h", ago=0, step=60):
    db.executemany(f"INSERT INTO {table} (ts, host_id, mem_used, mem_total, disk_used, disk_total) VALUES (?,?,1,2,?,?)",
                   [(now - ago - i * step, host, int(used * G), int(total * G)) for i in range(60)]); db.commit()
def page(total, host="h"):
    gather.save_host_snapshots({host: {"host_disk_total": int(total * G)}})
def seen(query="system_id=x&"):
    pts = c.get(f"/api/hosts/history?{query}host_id=h&hours=1").json()["series"]
    chart = pts[-1]["dp"]
    f = c.get("/api/hosts/h/disk-projection?hours=24").json()
    hb.compute_baselines("h")
    return round(chart), round(f["current"]["used_pct"]), round(hb.host_drift_for_api("h")["disk_pct"]["value"]), f["source"]
'''


def test_all_three_follow_the_page(tmp_path):
    run_isolated(tmp_path, SEED + r'''
# A Beszel agent in a container sees 1 GB used of its own area; SNMP sees the pool.
disk("host_beszel_samples", 1, 1718); disk("host_snmp_samples", 4798, 6562); page(6562)
assert seen() == (73, 73, 73, "snmp"), seen()
''')


def test_the_bigger_disk_is_not_the_answer_by_itself(tmp_path):
    run_isolated(tmp_path, SEED + r'''
disk("host_beszel_samples", 169, 1208); disk("host_metrics_samples", 45, 59); page(59)
assert seen() == (76, 76, 76, "node_exporter"), seen()
assert seen("")[0] == 76
''')


def test_equal_sizes_follow_the_page_order(tmp_path):
    """Beszel leaves the space reserved for root out of `used`: 28 against 33 %."""
    run_isolated(tmp_path, SEED + r'''
disk("host_beszel_samples", 13.6, 47.5); disk("host_metrics_samples", 16, 48); page(48)
assert seen() == (33, 33, 33, "node_exporter"), seen()
''')


def test_a_provider_that_stopped_does_not_win(tmp_path):
    run_isolated(tmp_path, SEED + r'''
disk("host_metrics_samples", 40, 48, ago=90000); disk("host_beszel_samples", 13, 47); page(48)
assert dh.disk_table(db, "h") == "host_beszel_samples"
db.execute("DELETE FROM host_beszel_samples"); db.commit()
assert dh.disk_table(db, "h") == "host_metrics_samples"      # nothing current: the last known one
assert dh.disk_table(db, "nobody") is None
page(48, "other")
''')


def test_a_chart_point_without_a_reading_near_it_is_a_gap(tmp_path):
    run_isolated(tmp_path, SEED + r'''
disk("host_snmp_samples", 50, 100); page(100)
got = dh.use_page_disk(db, "h", [{"t": now - 9000, "dp": 1, "cpu": 5}, {"t": now - 70, "dp": 1, "cpu": 6}],
                       "host_beszel_samples", 0)
assert [(p["dp"], p["du"], p["cpu"]) for p in got] == [(None, None, 5), (50.0, 50.0, 6)], got
own = [{"t": now, "dp": 1}]
assert dh.use_page_disk(db, "h", own, "host_snmp_samples", 0) is own
''')

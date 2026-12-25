"""A host measured only by Beszel keeps its charts while its agent is silent.

The row then carries the configured Beszel name but no Beszel id.
"""
from __future__ import annotations

from tests.support import run_isolated, run_page


def test_the_stored_readings_are_found_without_an_id(tmp_path):
    run_isolated(tmp_path, r'''
now = int(time.time())
db = sqlite3.connect(os.environ["DB_PATH"])
def put(table, host, cpu):
    db.executemany(f"INSERT INTO {table} (ts, host_id, cpu_percent, mem_used, mem_total) VALUES (?,?,?,1,2)",
                   [(now - i * 300, host, cpu) for i in range(5)]); db.commit()
def ask(query):
    return c.get("/api/hosts/history?hours=1&" + query).json()
put("host_beszel_samples", "win", 40)
got = ask("host_id=win")
assert [p["cpu"] for p in got["series"]] == [40] * 5 and got["source"] == "beszel_local", got
assert got == ask("system_id=abc&host_id=win")
# node-exporter readings still come first, and a host with none has none.
put("host_beszel_samples", "both", 40); put("host_metrics_samples", "both", 7)
assert {p["cpu"] for p in ask("host_id=both")["series"]} == {7}
assert ask("host_id=nobody") == {"series": [], "collectors": ask("host_id=nobody")["collectors"], "error": None}
''')


def test_the_page_asks_for_them(tmp_path):
    got = run_page(tmp_path, r'''
const {page, asked} = make({answer: () => ({series: [{t: 1, cpu: 40}, {t: 2, cpu: 41}]})});
const silent = {id: 'win', host: 'win', beszel_id: '', beszel_name: 'win.lan', status: 'up', providers: []};
page.hosts = [silent]; page.drawerHost = silent;
await page.setHostHistoryRange(6);
const snmp = {...silent, id: 'sw', snmp_enabled: true};
page.hostSnmpHistory = {sw: {points: [{ts: 1}]}};
done({
  asked: asked.map(x => x.url).filter(u => u.startsWith('/api/hosts/history')),
  points: page.hostHistory.win?.series.length,
  has: [silent, {...silent, beszel_name: ''}, {id: 'a', beszel_id: 'x'}, {id: 'b', ne_url: 'u'}, null].map(h => page.hostHasHistory(h)),
  snmpStays: [page.hostHasSnmpCharts(snmp), page.hostHasHistory(snmp)],
});
''')
    assert got["asked"] == ["/api/hosts/history?system_id=&hours=6&host_id=win"]
    assert got["points"] == 2
    assert got["has"] == [True, False, True, True, False]
    assert got["snmpStays"] == [True, False]

"""Port scan can be turned off per host, and disabled hosts are never scanned."""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess

import pytest

from tests.support import run_isolated

NODE = shutil.which("node")
EDITOR = pathlib.Path(__file__).resolve().parents[1] / "static" / "js" / "app-hosts-editor.js"

SEED = '''
from logic.db import set_setting, get_setting
from logic.settings_keys import Settings
set_setting(Settings.PORT_SCAN_ENABLED, "true")
set_setting(Settings.HOSTS_CONFIG, json.dumps([
    {"id": "on01", "enabled": True},
    {"id": "off01", "enabled": True, "port_scan": {"enabled": False}},
    {"id": "gone01", "enabled": False},
]))
'''


def test_the_schedule_scans_only_hosts_that_are_on(tmp_path):
    run_isolated(tmp_path, SEED + '''
from logic import schedules
scanned = []
async def fake(*a, **kw):
    scanned.append(a[0] if a else kw.get("hid") or kw.get("host_id"))
main._run_port_scan_async = fake
async def go():
    _op, job = await schedules._run_port_scan_refresh({})
    await job
asyncio.run(go())
assert scanned == ["on01"], scanned
''')


def test_the_switch_is_saved_and_reaches_the_host_row(tmp_path):
    run_isolated(tmp_path, SEED + '''
def stored():
    return {h["id"]: h for h in json.loads(get_setting(Settings.HOSTS_CONFIG))}
for ts, hid, status in ((10, "on01", "error"), (20, "off01", "error"), (30, "off01", "success")):
    sql("INSERT INTO history (ts, op_type, target_kind, target_name, target_id, status, duration, events)"
        " VALUES (?, 'port_scan', 'host', ?, ?, ?, 1, '[]')", time.time() - 100 + ts, hid, hid, status)
# Only the latest scan counts.
assert c.get("/api/hosts/config").json()["port_scan_failing"] == ["on01"]
r = J("POST", "/api/hosts/config", {"hosts": [
    {"id": "on01", "orig_id": "on01", "port_scan": {"enabled": False, "ports": "22,80"}},
    {"id": "off01", "orig_id": "off01", "port_scan": {}}]})
assert r.status_code == 200
assert stored()["on01"]["port_scan"] == {"enabled": False, "ports": "22,80"}
assert "enabled" not in stored()["off01"]["port_scan"]
rows = {h["id"]: h for h in c.get("/api/hosts/list").json()["hosts"]}
assert rows["on01"]["port_scan_off"] is True and rows["off01"]["port_scan_off"] is False
r = J("POST", "/api/hosts/on01/port-scan", {})
assert r.status_code == 400 and "Admin" in r.text
''')


DRIVER = r"""
import mod from './mod.mjs';
const sent = [];
globalThis.fetch = async (url, o) => {
  sent.push(JSON.parse(o.body));
  return {ok: false, status: 500, json: async () => ({detail: 'stop here'})};
};
const row = (id, x) => ({id, _uid: id, _origId: id, enabled: true, ...x});
const app = Object.assign({}, mod, {
  hostsConfig: [row('a', {port_scan: {ports: '22'}}), row('b', {port_scan: {enabled: false}}),
    row('c', {}), row('d', {enabled: false})],
  hostsConfigScanFailing: ['a', 'b', 'd'], hostsConfigSortedOrder: [], hostsConfigExpanded: {},
  hostsConfigFilter: '', hostsConfigQuick: '', _filteredHostsConfigCache: {key: '', value: null},
  curatedHostProviderChips: () => [], isReadonly: () => false, showToast(m) { this.toast = m; },
  t: (k, a) => k + ' ' + JSON.stringify(a || {}), markHostRowDirty() { this.hostsConfigDirty = true; }, clearFieldErrorsByPrefix() {},
  fmtApiError: (j) => j.detail, setFieldError() {}, _hostsConfigSnapshot: () => '', settings: {},
});
const out = {before: app.hostsConfigQuickCount('scan_failed')};
app.setHostsConfigQuick('scan_failed');
out.listed = app.filteredHostsConfig().map(({row}) => row.id);
app.bulkSetPortScan(false);
out.toast = app.toast;
out.afterUnsaved = app.hostsConfigQuickCount('scan_failed');
app.hostsConfigQuick = '';
await app.saveHostsConfig();
out.sent = Object.fromEntries(sent[0].hosts.map(h => [h.id, 'port_scan' in h ? h.port_scan : null]));
app.bulkSetPortScan(true);
out.on = app.hostsConfig.map(r => app.hostPortScanOn(r));
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_the_editor_turns_off_exactly_what_is_listed(tmp_path):
    (tmp_path / "mod.mjs").write_text(EDITOR.read_text(encoding="utf-8"), encoding="utf-8")
    (tmp_path / "d.mjs").write_text(DRIVER, encoding="utf-8")
    r = subprocess.run([str(NODE), "d.mjs"], cwd=tmp_path, capture_output=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    # Off already (b) or disabled (d): nothing left to do for those.
    assert out["before"] == 1 and out["listed"] == ["a"]
    assert '"count":1' in out["toast"] and "off_done" in out["toast"]
    # The row stays listed until it is saved.
    assert out["afterUnsaved"] == 1
    # Sent only for the row changed here, with its other settings intact.
    assert out["sent"] == {"a": {"ports": "22", "enabled": False}, "b": None, "c": None, "d": None}
    assert out["on"] == [True, True, True, True]

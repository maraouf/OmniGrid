"""Admin → Hosts: a press of Save with nothing to save stores nothing.

The page redrew every row after a save and was frozen meanwhile. Each further
press was delivered afterwards and stored the unchanged list again, so a few
presses left many "Update hosts config" entries in History.
"""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess

import pytest

from tests.support import run_isolated

NODE = shutil.which("node")
JS = pathlib.Path(__file__).resolve().parents[1] / "static" / "js"

DRIVER = r"""
import editor from './editor.mjs';
const posts = [], toasts = [];
let release = null;
const app = Object.assign({}, editor, {
  hostsConfigFilter: '', hostsConfigPerPage: 25, hostsConfigPage: 1, hostsConfigExpanded: {},
  settings: {webmin_aliases: {}}, settingsLoaded: true,
  _filteredHostsConfigCache: {key: '', value: null},
  _mintRowUid() { this._n = (this._n || 0) + 1; return 'u' + this._n; },
  clearFieldErrorsByPrefix() {}, setFieldError() {}, focusFirstFieldError() {}, _revealHostsConfigRow() {},
  hostIdSlug: s => s, snmpVendorKeys: () => [], t: k => k, showToast(m) { toasts.push(m); }, loadHosts() {},
  // Same rule as app-views-helpers.js: client-only `_` fields don't count.
  _hostsConfigSnapshot() {
    return JSON.stringify(this.hostsConfig, (k, v) => (k.charAt(0) === '_' ? undefined : v));
  },
  _captureHostsConfigBaseline() { this._hostsConfigBaseline = this._hostsConfigSnapshot(); },
});
const row = (id, n) => {
  const r = {id, custom_number: n, label: id, enabled: true};
  app._hydrateHostsConfigRow(r);
  return Object.assign(r, {webmin_url: '', _uid: 'u-' + id, _origId: id});
};
app.hostsConfig = [row('a', 1), row('b', 2), row('c', 3)];
app.rebuildHostsConfigOrder();
app._captureHostsConfigBaseline();
globalThis.fetch = (url, init) => new Promise((resolve) => {
  const sent = JSON.parse(init.body).hosts;
  posts.push(sent.map(h => h.label));
  release = () => resolve({ok: true, json: async () => ({
    // The server answers with its own row shape and key order.
    hosts: sent.map(({orig_id, ...h}) => ({label: h.label.trim(), enabled: true, id: h.id, custom_number: h.custom_number})),
    count: sent.length})});
});
const out = {};
await app.saveHostsConfig();                       // nothing edited
out.untouched = posts.length;

const [a, b, c] = app.hostsConfig;
b.label = 'renamed';
app.hostsConfigDirty = true;
b._portScanEdited = true;
const first = app.saveHostsConfig();
const second = app.saveHostsConfig();              // pressed again while it runs
release();
await Promise.all([first, second]);
await app.saveHostsConfig();                       // and again once it is done
out.posts = posts;
out.toasts = [...toasts];
// The rows on screen stay, so nothing they show is drawn again.
out.kept = app.hostsConfig.map((r, i) => r === [a, b, c][i]);
out.note = '_portScanEdited' in app.hostsConfig[1];

app.hostsConfig[0].label = 'late edit';            // an edit nobody flagged
const third = app.saveHostsConfig();
release();
await third;
out.after_late_edit = posts.length;

app.hostsConfig[2].ssh.password = 'new';           // the answer never repeats a password
app.hostsConfigDirty = true;
const fourth = app.saveHostsConfig();
release();
await fourth;
out.password_left = app.hostsConfig[2].ssh.password || '';
out.dirty = app.hostsConfigDirty;
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_only_a_change_is_saved_and_only_once(tmp_path):
    src = (JS / "app-hosts-editor.js").read_text(encoding="utf-8")
    (tmp_path / "editor.mjs").write_text(src, encoding="utf-8")
    (tmp_path / "drive.mjs").write_text(DRIVER, encoding="utf-8")
    out = subprocess.run([str(NODE), str(tmp_path / "drive.mjs")],
                         capture_output=True, text=True, timeout=60, check=False)
    assert out.returncode == 0, out.stderr
    res = json.loads(out.stdout.strip().splitlines()[-1])
    assert res["untouched"] == 0
    assert res["posts"][0] == ["a", "renamed", "c"]
    assert res["toasts"] == ["admin_hosts.already_saved", "admin_hosts.saved_n", "admin_hosts.already_saved"]
    assert res["kept"] == [True, True, True] and res["note"] is False
    assert res["after_late_edit"] == 2, "an edit is saved even when nothing marked it"
    assert res["password_left"] == "" and res["dirty"] is False


def test_history_names_the_hosts_a_save_changed(tmp_path):
    run_isolated(tmp_path, '''
def save(*hosts):
    r = J("POST", "/api/hosts/config", {"hosts": [dict(h, orig_id=h["id"]) for h in hosts]})
    assert r.status_code == 200, r.text
    row = sql("SELECT events FROM history WHERE op_type = 'hosts_config_update' ORDER BY id DESC LIMIT 1")[0]
    return json.loads(row[0])[0]["msg"].split("persisted; ")[1]
a, b = {"id": "a01", "enabled": True}, {"id": "b01", "enabled": True}
assert save(a, b) == "added: a01, b01"
assert save(a, b) == "nothing changed"
assert save(dict(a, ssh={"password": "hunter2"})) == "removed: b01; changed: a01"
many = [{"id": f"m{i:02}", "enabled": True} for i in range(12)]
assert save(a, *many).endswith("m09 (+2 more)")
''')

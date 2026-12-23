"""Admin → Hosts: a new row must stay open while its id is typed, and the
Hosts view must list a group's hosts in custom-number order. Also pins the
SSH terminal's close codes.

**The fold-shut.** ``isHostConfigExpanded`` treats a row as open by default
only while its id is EMPTY. ``addHostRow`` did not mark the new row open, so
the first character typed into the id folded the form shut, focus went with
it, and every later keystroke was lost: the operator got a host with a
one-letter id, or one that seemed never to have been added.

**The order.** Hosts of equal status were tie-broken by display name, so a
"Routers" group listed "#2 Fiberhome …" above "#1 Huawei …".

**The terminal.** A refused SSH login closed the socket with 4401, the code
that means "your OmniGrid session is gone", and the terminal told the
operator to sign in again.

The JS tests run the real module code under Node rather than a Python mirror
of it — a mirror cannot notice the code drifting away from it.
"""
from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = ROOT / "static" / "js"
NODE = shutil.which("node")

needs_node = pytest.mark.skipif(NODE is None, reason="node is not installed")


# Shared by the editor drivers: the Admin → Hosts module's methods over a
# minimal component state, with `rows` sorted and `filter` typed. Prepended
# to every driver (a function declaration, so harmless where unused).
_EDITOR_APP_JS = r"""
function editorApp(mod, rows, filter) {
  const app = Object.assign({}, mod, {
    hostsConfig: rows, hostsConfigExpanded: {}, hostsConfigSortedOrder: [],
    hostsConfigFilter: filter, hostsConfigQuick: '',
    hostsConfigPerPage: 25, hostsConfigPage: 1,
    _filteredHostsConfigCache: {key: '', value: null},
    _mintRowUid() { return 'new1'; }, $nextTick() {}, hostsConfigGoToPage() {},
  });
  app.rebuildHostsConfigOrder();
  return app;
}
"""


def _run_node(tmp_path: pathlib.Path, module_src: str, driver: str) -> dict:
    """Write ``module_src`` as an ES module, import it from ``driver`` and
    return the JSON the driver prints."""
    if NODE is None:
        pytest.skip("node is not installed")
    (tmp_path / "mod.mjs").write_text(module_src, encoding="utf-8")
    (tmp_path / "drive.mjs").write_text(_EDITOR_APP_JS + driver, encoding="utf-8")
    out = subprocess.run(
        [NODE, str(tmp_path / "drive.mjs")],
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout.strip().splitlines()[-1])


EDITOR_DRIVER = r"""
import mod from './mod.mjs';
const app = Object.assign({}, mod, {
  hostsConfig: [{id: 'ftth1', custom_number: 1, _uid: 'u1'}],
  hostsConfigExpanded: {},
  hostsConfigSortedOrder: [],
  hostsConfigFilter: '',
  hostsConfigPerPage: 25,
  hostsConfigPage: 1,
  _filteredHostsConfigCache: {key: '', value: null},
  _mintRowUid() { this._n = (this._n || 0) + 1; return 'new' + this._n; },
  $nextTick() {},
  hostsConfigGoToPage() {},
  // Same rule as app-views-helpers.js: an id-less row is open by default.
  isOpen(row) { return !row.id || !!this.hostsConfigExpanded[row._uid]; },
});
app.addHostRow();
const added = app.hostsConfig[app.hostsConfig.length - 1];
added.id = 'z';                       // the operator's first keystroke
const addedOpen = app.isOpen(added);

app.duplicateHostRow(0);
const copy = app.hostsConfig[1];
const copyUidDistinct = copy._uid !== app.hostsConfig[0]._uid;
const copyOpen = app.isOpen(copy);

// Re-number a row and re-sort: the filtered list must follow. A fresh,
// settled list, so nothing but the re-sort can change the memo's key.
const b = Object.assign({}, app, {
  hostsConfig: [{id: 'a', custom_number: 1, _uid: 'a'}, {id: 'b', custom_number: 2, _uid: 'b'}],
  _filteredHostsConfigCache: {key: '', value: null},
});
b.rebuildHostsConfigOrder();
b.filteredHostsConfig();              // warm the memo
b.hostsConfig[1].custom_number = 0;
b.rebuildHostsConfigOrder();
const firstAfterResort = b.filteredHostsConfig()[0].row.id;

console.log(JSON.stringify({addedOpen, copyUidDistinct, copyOpen, firstAfterResort}));
"""


@needs_node
def test_a_new_row_stays_open_while_its_id_is_typed(tmp_path):
    src = (JS / "app-hosts-editor.js").read_text(encoding="utf-8")
    res = _run_node(tmp_path, src, EDITOR_DRIVER)
    assert res["addedOpen"], "typing the first id character folded the new row shut"


@needs_node
def test_a_duplicated_row_gets_its_own_identity_and_stays_open(tmp_path):
    src = (JS / "app-hosts-editor.js").read_text(encoding="utf-8")
    res = _run_node(tmp_path, src, EDITOR_DRIVER)
    assert res["copyUidDistinct"], "the copy shares the original's x-for key"
    assert res["copyOpen"]


@needs_node
def test_renumbering_a_row_moves_it_in_the_list(tmp_path):
    src = (JS / "app-hosts-editor.js").read_text(encoding="utf-8")
    res = _run_node(tmp_path, src, EDITOR_DRIVER)
    assert res["firstAfterResort"] == "b", "the memoised order outlived the re-sort"


FILTER_DRIVER = r"""
import mod from './mod.mjs';
const app = editorApp(mod, [{id: 'aqara01', custom_number: 137, _uid: 'a'}, {id: 'plex', custom_number: 30, _uid: 'p'}], 'aqara');
app.addHostRow();
const shown = app.filteredHostsConfig().map(({row}) => row._uid);
console.log(JSON.stringify({shown}));
"""


@needs_node
def test_a_new_row_is_visible_while_a_search_filter_is_active(tmp_path):
    """The asset-157 report: with a filter typed, "+ Add host" added a row the
    filter hid, so it could not be filled, and Save dropped it as empty."""
    src = (JS / "app-hosts-editor.js").read_text(encoding="utf-8")
    res = _run_node(tmp_path, src, FILTER_DRIVER)
    assert "new1" in res["shown"], "the new row is hidden by the search filter"
    assert "p" not in res["shown"], "the filter must still hide non-matching saved rows"


QUICK_DRIVER = r"""
import mod from './mod.mjs';
const app = editorApp(mod, [
  {id: 'on', custom_number: 1, enabled: true, _uid: 'on'},
  {id: 'off', custom_number: 2, enabled: false, _uid: 'off'},
], '');
app.setHostsConfigQuick('disabled');
const disabled = app.filteredHostsConfig().map(({row}) => row._uid);
const count = app.hostsConfigQuickCount('disabled');
app.addHostRow();
const withNew = app.filteredHostsConfig().map(({row}) => row._uid);
app.setHostsConfigQuick('disabled');   // toggles off
const all = app.filteredHostsConfig().length;
console.log(JSON.stringify({disabled, count, withNew, all}));
"""


@needs_node
def test_the_disabled_quick_filter_shows_disabled_hosts_and_new_rows(tmp_path):
    src = (JS / "app-hosts-editor.js").read_text(encoding="utf-8")
    res = _run_node(tmp_path, src, QUICK_DRIVER)
    assert res["disabled"] == ["off"]
    assert res["count"] == 1
    assert res["withNew"] == ["off", "new1"], "a new row must not be hidden by a quick filter"
    assert res["all"] == 3, "clicking the active chip again clears it"


def test_changing_a_custom_number_does_not_resort_while_editing():
    """Operator-flagged "jumping": no focus-out re-sort is wired any more."""
    html = (ROOT / "static" / "_partials" / "admin" / "hosts.html").read_text(encoding="utf-8")
    assert "onHostCardFocusOut" not in html
    assert "@focusout" not in html.split("pagedHostsConfig()", 1)[1].split(">", 2)[1]


ADMIN_TAB_DRIVER = r"""
import mod from './mod.mjs';
let runs = 0;
const app = Object.assign({}, mod, {
  async _openAdminTabImpl(tab) { runs++; await new Promise(r => setTimeout(r, 20)); return tab; },
  _holdForUnsaved: () => false, dirtyAdminForms: () => [],
});
const a = app.openAdminTab('hosts');
const b = app.openAdminTab('hosts');   // the view watcher's duplicate call
await Promise.all([a, b]);
await app.openAdminTab('hosts');       // a later, deliberate re-open still loads
console.log(JSON.stringify({runs, same: a === b}));
"""


@needs_node
def test_opening_an_admin_tab_twice_at_once_loads_it_once(tmp_path):
    """Entering Admin fired openAdminTab from the click AND the view watcher,
    so the 100 KB host list downloaded three times per open."""
    src = (JS / "app-admin.js").read_text(encoding="utf-8")
    res = _run_node(tmp_path, src, ADMIN_TAB_DRIVER)
    assert res["same"] and res["runs"] == 2


SPACED_ID_DRIVER = r"""
import mod from './mod.mjs';
const errors = {};
const app = editorApp(Object.assign({}, mod, {hostsConfigDirty: true}), [
  {id: 'Somfy TaHoma switch', custom_number: 1, _uid: 's', _origId: 'Somfy TaHoma switch'},
  {id: 'Aqara Camera G100 (Office Room)', custom_number: 2, _uid: 'n'},
], '');
Object.assign(app, {
  clearFieldErrorsByPrefix() {}, setFieldError(k, v) { errors[k] = v; }, focusFirstFieldError() {},
  t(k, p) { return k + ':' + (p && p.suggest || ''); },
  hostIdSlug(s) { return String(s).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, ''); },
});
let posted = false;
globalThis.fetch = async () => { posted = true; return {ok: false, json: async () => ({})}; };
await app.saveHostsConfig();
console.log(JSON.stringify({errors, posted}));
"""


@needs_node
def test_the_editor_refuses_a_new_id_with_spaces_and_keeps_a_stored_one(tmp_path):
    src = (JS / "app-hosts-editor.js").read_text(encoding="utf-8")
    res = _run_node(tmp_path, src, SPACED_ID_DRIVER)
    assert list(res["errors"]) == ["host_1_id"], "only the NEW spaced id is refused"
    assert res["errors"]["host_1_id"].endswith("aqara-camera-g100-office-room")
    assert res["posted"] is False, "a refused save must not reach the server"


SAVE_REQUESTS_DRIVER = r"""
import mod from './mod.mjs';
async function run(aliasesBefore, webminUrl) {
  const calls = [];
  // webmin_name too: a Webmin URL without one is refused before saving.
  const app = editorApp(mod, [{id: 'h1', custom_number: 1, _uid: 'h1', _origId: 'h1', webmin_name: 'h1', webmin_url: webminUrl}], '');
  Object.assign(app, {
    settings: {webmin_aliases: aliasesBefore}, settingsLoaded: true,
    clearFieldErrorsByPrefix() {}, setFieldError() {}, focusFirstFieldError() {},
    t(k) { return k; }, showToast() {}, _captureHostsConfigBaseline() {}, _revealHostsConfigRow() {},
    hostIdSlug(s) { return s; }, snmpVendorKeys() { return []; },
    _hostsConfigSnapshot() { return JSON.stringify(this.hostsConfig.map(({id, webmin_url}) => [id, webmin_url])); },
    loadHosts(force) { calls.push('loadHosts:' + (force ? 'force' : 'plain')); },
  });
  globalThis.fetch = async (url) => {
    calls.push(String(url));
    return {ok: true, json: async () => ({hosts: [{id: 'h1', custom_number: 1}], count: 1})};
  };
  await app.saveHostsConfig();
  return calls;
}
const unchanged = await run({h1: 'https://wm:10000'}, 'https://wm:10000/');
const changed = await run({}, 'https://wm:10000');
console.log(JSON.stringify({unchanged, changed}));
"""


@needs_node
def test_save_skips_the_settings_write_when_webmin_aliases_are_unchanged(tmp_path):
    """Every Save used to make a second full settings write (and a settings
    reload in every other open tab) for a map that rarely changes, then a
    FORCED Hosts refresh that re-probed every provider hub."""
    src = (JS / "app-hosts-editor.js").read_text(encoding="utf-8")
    res = _run_node(tmp_path, src, SAVE_REQUESTS_DRIVER)
    assert res["unchanged"] == ["/api/hosts/config", "loadHosts:plain"]
    assert res["changed"] == ["/api/hosts/config", "/api/settings", "loadHosts:plain"]


def test_a_row_with_only_an_address_is_not_dropped_silently():
    src = (JS / "app-hosts-editor.js").read_text(encoding="utf-8")
    block = src.split("const hasOtherData = (", 1)[1].split(");", 1)[0]
    assert "h.address" in block and "h.snmp_name" in block


AUTOFILL_DRIVER = r"""
import mod from './mod.mjs';
const mk = (asset) => Object.assign({}, mod, {
  hostsConfig: [{id: '', custom_number: 157, address: '', url: '', _uid: 'n'}],
  hostsConfigExpanded: {},
  assetForHost() { return asset; },
  markHostRowDirty() {}, showToast() {}, t(k) { return k; },
});
const a = mk({name: 'Aqara Camera G100 (Office Room)', hostnames: [], primary_ip: '10.0.8.36'});
a.autofillHostRowFromAsset(0);
const b = mk({name: 'x', hostnames: ['cam01.home.lan'], primary_ip: ''});
b.autofillHostRowFromAsset(0);
// The asset "Hostname" field is free text: a room name, no dot.
const c = mk({name: 'Apple TV 4K', hostnames: ['Master Bedroom'], primary_ip: ''});
c.autofillHostRowFromAsset(0);
console.log(JSON.stringify({nameId: a.hostsConfig[0].id, address: a.hostsConfig[0].address,
  ip: a.hostsConfig[0].ip || null, hostId: b.hostsConfig[0].id, freeTextHostId: c.hostsConfig[0].id}));
"""


@needs_node
def test_fill_from_asset_puts_the_ip_where_it_is_saved_and_slugs_a_name_id(tmp_path):
    src = (JS / "app-views-helpers.js").read_text(encoding="utf-8")
    res = _run_node(tmp_path, src, AUTOFILL_DRIVER)
    assert res["address"] == "10.0.8.36", "the asset IP must land in the saved probe-target field"
    assert res["ip"] is None, "row.ip is never saved; filling it loses the value"
    assert res["nameId"] == "aqara-camera-g100-office-room"
    assert res["hostId"] == "cam01", "a real hostname still wins, domain stripped"
    assert res["freeTextHostId"] == "master-bedroom", "a free-text hostname is slugged too"


SORT_DRIVER = r"""
import mod from './mod.mjs';
const hosts = [
  {id: 'zte',    custom_number: 4, status: 'up',   _name: 'zte gpon'},
  {id: 'fiber',  custom_number: 2, status: 'up',   _name: 'fiberhome gpon'},
  {id: 'huawei', custom_number: 1, status: 'up',   _name: 'huawei echolife'},
  {id: 'anon',   custom_number: null, status: 'up', _name: 'aaa unnumbered'},
  {id: 'dead',   custom_number: 0, status: 'down', _name: 'aaa down'},
];
const app = Object.assign({}, mod, {
  hosts, hostsSort: 'status', hostsSearch: '',
  hostDisplayName(h) { return h._name; },
});
console.log(JSON.stringify({order: app.filteredHosts().map(h => h.id)}));
"""


@needs_node
def test_hosts_of_equal_status_sort_by_custom_number(tmp_path):
    src = (JS / "app-hosts-grid.js").read_text(encoding="utf-8")
    # The module's one import is a static field list the sort never reads.
    src = re.sub(r"^import .*?;$", "const CURATED_REFRESH_FIELDS = [];", src, count=1, flags=re.M)
    res = _run_node(tmp_path, src, SORT_DRIVER)
    assert res["order"] == ["huawei", "fiber", "zte", "anon", "dead"]


def test_a_refused_ssh_login_is_not_reported_as_an_expired_session():
    routes = (ROOT / "main_pkg" / "hosts_ssh_routes.py").read_text(encoding="utf-8")
    block = routes.split("except _ssh.TerminalAuthError", 1)[1].split("except ", 1)[0]
    assert "code=4410" in block
    assert "code=4401" not in block
    # 4401 survives only for the missing-session upgrade rejection.
    assert routes.count("close(code=4401") == 1


def test_the_terminal_prefers_the_servers_error_text():
    js = (JS / "app-ssh.js").read_text(encoding="utf-8")
    close = js.split("ws.addEventListener('close'", 1)[1]
    guard = close.index("if (serverErrorShown)")
    assert guard < close.index("ev.code === 4400"), \
        "a close-code label would overwrite the server's diagnosis"

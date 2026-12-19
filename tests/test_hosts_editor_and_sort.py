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


def _run_node(tmp_path: pathlib.Path, module_src: str, driver: str) -> dict:
    """Write ``module_src`` as an ES module, import it from ``driver`` and
    return the JSON the driver prints."""
    if NODE is None:
        pytest.skip("node is not installed")
    (tmp_path / "mod.mjs").write_text(module_src, encoding="utf-8")
    (tmp_path / "drive.mjs").write_text(driver, encoding="utf-8")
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

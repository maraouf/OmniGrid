"""Leaving an Admin tab with unsaved edits asks first, whichever way out is
taken, and only for forms that really hold edits.

The guard reads one table of forms (``static/js/app-unsaved.js``). A misspelt
method name there would throw on every navigation, and a form missing from it
would lose edits silently, so the table is checked against the code it names.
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
SRC = (JS / "app-unsaved.js").read_text(encoding="utf-8")
ALL_JS = "\n".join(p.read_text(encoding="utf-8") for p in sorted(JS.glob("app*.js")) if p.name != "app-unsaved.js")
NODE = shutil.which("node")

DRIVER = r"""
import mod from './mod.mjs';
let answer = {}; const asked = [];
globalThis.Swal = {fire: async (o) => { asked.push(o); return answer; }};
const make = (over) => {
  const a = {
    settingsLoaded: true, tuningLoaded: true, me: null, _view: 'admin', _adminTab: 'public_ip', edits: true,
    get view() { return this._view; },
    set view(v) { if (v !== this._view && !this._holdForUnsaved(() => void (this.view = v))) this._view = v; },
    isAdmin: () => true, t: (k, v) => k + (v ? JSON.stringify(v) : ''), _cssVar: () => '', _pushRoute() {},
    async loadSettings() { this.edits = false; }, async loadTuning() {}, tuningDirty: () => false,
    publicIpSectionDirty() { return this.edits; }, async savePublicIpSection() { this.edits = !!this.refuse; },
    providersDirty() { return this.edits; }, perEventDirty() { return !!this.both; }, canSaveNotifications: () => false,
    get adminTab() { return this._adminTab; },
  };
  Object.defineProperties(a, Object.getOwnPropertyDescriptors(mod));
  return Object.assign(a, over);
};
const leave = async (over, reply) => {
  const a = make(over); answer = reply; asked.length = 0;
  a.view = 'hosts'; const during = a._view;
  a.view = 'apps';  // a second attempt while the question is up
  await new Promise(r => setTimeout(r, 5));
  return {during, after: a._view, asked: asked.length, save: asked[0] && asked[0].showConfirmButton, edits: a.edits};
};
console.log(JSON.stringify({
  clean: await leave({edits: false}, {}),
  unloaded: await leave({settingsLoaded: false}, {}),
  stay: await leave({}, {isDismissed: true}),
  discard: await leave({}, {isDenied: true}),
  save: await leave({}, {isConfirmed: true}),
  refused: await leave({refuse: true}, {isConfirmed: true}),
  untested: await leave({_adminTab: 'notifications'}, {isDismissed: true}),
  two: await leave({_adminTab: 'notifications', both: true, canSaveNotifications: () => true}, {isDismissed: true}),
}));
"""


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_what_each_answer_does(tmp_path: pathlib.Path) -> None:
    (tmp_path / "mod.mjs").write_text(SRC, encoding="utf-8")
    (tmp_path / "d.mjs").write_text(DRIVER, encoding="utf-8")
    r = subprocess.run([str(NODE), "d.mjs"], cwd=tmp_path, capture_output=True, encoding="utf-8", timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    out = json.loads(r.stdout)

    # Nothing to lose: no question.
    assert out["clean"]["asked"] == out["unloaded"]["asked"] == 0
    assert out["clean"]["after"] == "apps"
    # One question, however often leaving is tried, and nothing moves meanwhile.
    for case in ("stay", "discard", "save", "refused"):
        assert (out[case]["asked"], out[case]["during"]) == (1, "admin"), case
    assert (out["stay"]["after"], out["stay"]["edits"]) == ("admin", True)
    assert (out["discard"]["after"], out["discard"]["edits"]) == ("hosts", False)
    assert (out["save"]["after"], out["save"]["edits"]) == ("hosts", False)
    # A save the server refused must not carry the edits away.
    assert (out["refused"]["after"], out["refused"]["edits"]) == ("admin", True)
    # Save is offered for one form only, and only once its test has passed.
    assert out["save"]["save"] is True
    assert out["untested"]["save"] is False
    assert out["two"]["save"] is False


def test_the_form_table_names_real_tabs_and_methods() -> None:
    start = SRC.index("const ADMIN_FORMS")
    table = SRC[start:SRC.index("};", start)]
    app = (JS / "app.js").read_text(encoding="utf-8")
    sections = set(re.findall(r"(?<=\{id: ')[a-z_]+(?=', label:)", app[app.index("adminSections: ["):]))
    tabs = re.findall(r"^  (?P<tab>[a-z_]+): \[", table, re.M)
    assert len(tabs) > 20
    assert set(tabs) <= sections

    names = set(re.findall(r"(?:dirty|save|can|ready): '(?P<name>\w+)'", table))
    providers = re.search(r"providers: \[(?P<names>[^\]]+)\]\.map", table)
    assert providers
    for p in re.findall(r"(?<=')\w+(?=')", providers.group("names")):
        names |= {f"{p}SectionDirty", f"save{p[0].upper()}{p[1:]}Section"}
    missing = [n for n in sorted(names) if not re.search(rf"^\s+(?:async )?{n}(?:\(|:)", ALL_JS, re.M)]
    assert not missing

    # Every section that tracks its own edits is in the table.
    tracked = set(re.findall(r"^\s+(?P<name>\w+SectionDirty)\(\) \{", ALL_JS, re.M))
    assert tracked and not tracked - names


def test_every_admin_tab_loads_its_tunables() -> None:
    """A section save sends all of its tunables; blank ones reset to default."""
    admin = (JS / "app-admin.js").read_text(encoding="utf-8")
    body = admin[admin.index("async _openAdminTabImpl(tab) {"):admin.index("async _loadAdminTabData(tab) {")]
    assert "this.loadTuning()" in body
    assert "await tuning" in body

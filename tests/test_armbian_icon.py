"""Armbian hosts get the Armbian icon — explicitly set or auto-detected.

Armbian boards are usually named for their job, and in this deployment that
job is watching a UPS: id ``ups-pi-02``, asset "Orange Pi Zero LTS Armbian
Roof UPS". The keyword scan reached ``' ups'`` long before ``armbian``, so
both such hosts showed the UPS icon. Separately, the first Armbian mark used
(a dark chip with small red lettering) drew as an unreadable dark square at
row size; the icon is now Armbian's own 16x16 red "A".

Runs the real resolver module under Node.
"""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
NODE = shutil.which("node")

_DRIVER = r"""
import mod from './app-icon-resolvers.js';
const assets = {
  55: {name: 'Orange Pi Zero LTS Armbian Roof UPS', vendor: 'Orange Pi', type_short: ''},
  56: {name: 'ODYSSEY X86J4105 (Armbian)', vendor: 'Seeed', type_short: ''},
};
const app = Object.assign({}, mod, {
  themePref: 'dark', _iconCacheMissCount: 0,
  assetForHost(h) { return assets[h.custom_number] || null; },
  hostDisplayName(h) { return h.label || h.id; },
});
console.log(JSON.stringify({
  explicit: app.hostIconUrl({id: 'ups-pi-02', icon: 'armbian', custom_number: 55}),
  autoPi: app.hostIconUrl({id: 'ups-pi-02', icon: '', custom_number: 55}),
  autoX86: app.hostIconUrl({id: 'ups-px-01', icon: '', custom_number: 56}),
  overDebian: app.hostIconUrl({id: 'opi5', label: 'Armbian (Debian 12)'}),
  plainUps: app.hostIconUrl({id: 'rack-ups', label: 'Rack UPS'}),
  apcUps: app.hostIconUrl({id: 'apc1', label: 'APC UPS'}),
  debian: app.hostIconUrl({id: 'web01', label: 'Debian 13 web'}),
}));
"""


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_armbian_hosts_resolve_to_the_armbian_icon(tmp_path):
    for name in ("app-icons.js", "app-icon-resolvers.js"):
        shutil.copy(ROOT / "static" / "js" / name, tmp_path / name)
    (tmp_path / "package.json").write_text('{"type":"module"}', encoding="utf-8")
    (tmp_path / "drive.mjs").write_text(_DRIVER, encoding="utf-8")
    out = subprocess.run([str(NODE), str(tmp_path / "drive.mjs")], cwd=tmp_path,
                         capture_output=True, text=True, timeout=60, check=False)
    assert out.returncode == 0, out.stderr
    got = json.loads(out.stdout.strip().splitlines()[-1])
    armbian = "/img/icons/armbian.svg"
    assert got["explicit"] == armbian
    assert got["autoPi"] == armbian
    assert got["autoX86"] == armbian
    assert got["overDebian"] == armbian
    # Hosts that are not Armbian keep what they had.
    assert got["plainUps"] == "/img/icons/ups.svg"
    assert got["apcUps"] == "/img/icons/apc-ups.svg"
    assert got["debian"] == "/img/icons/debian.svg"


def test_the_icon_is_the_small_red_mark_not_the_chip():
    svg = (ROOT / "static" / "img" / "icons" / "armbian.svg").read_text(encoding="utf-8")
    assert 'viewBox="0 0 16 16"' in svg
    assert "#f60f00" in svg.lower()
    assert "#2a2323" not in svg.lower()      # the dark chip body of the first mark

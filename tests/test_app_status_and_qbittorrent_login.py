"""An app nobody checks isn't "degraded", and qBittorrent 5.2's login works.

Three databases with their check switched off read "degraded" and were counted
in the red badge on Apps. qBittorrent 5.2 answers a good login with 204 and no
body; OmniGrid took only 200, so those instances showed no data.
"""
from __future__ import annotations

import asyncio
import json
import pathlib
import shutil
import subprocess

import httpx
import pytest

from logic.apps import qbittorrent
from tests.support import run_isolated

NODE = shutil.which("node")
JS = pathlib.Path(__file__).resolve().parents[1] / "static" / "js"


def test_only_a_failed_check_makes_an_app_degraded(tmp_path):
    run_isolated(tmp_path, '''
from logic import service_catalog
from logic.db import set_setting
from logic.settings_keys import Settings
# What each instance of the app last reported; None is an instance without a result.
cases = {"alloff": [None, None], "up": [1, 1], "upandoff": [1, None], "mixed": [1, 0],
         "down": [0, 0], "downandoff": [0, None]}
hosts, samples = [], []
for name, results in cases.items():
    for i, alive in enumerate(results):
        hid = f"{name}{i}"
        hosts.append({"id": hid, "enabled": True, "services": [
            {"name": name, "url": "http://x.example/", "probe": {"enabled": alive is not None, "type": "tcp"}}]})
        if alive is not None:
            samples.append((hid, alive))
set_setting(Settings.HOSTS_CONFIG, json.dumps(hosts))
for hid, alive in samples:
    sql("INSERT INTO service_samples (ts, host_id, service_idx, alive) VALUES (?, ?, 0, ?)", int(time.time()), hid, alive)
got = {a["name"]: a["status"] for a in service_catalog.list_apps(force_refresh=True)}
assert got == {"alloff": "unknown", "up": "up", "upandoff": "up", "mixed": "degraded",
               "down": "down", "downandoff": "down"}, got
''')


LABEL_DRIVER = r"""
import fs from 'node:fs';
// The two methods' real text, run without the modules' browser imports.
const body = (file, name) => {
  const src = fs.readFileSync(file, 'utf8').replace(/\r\n/g, '\n');
  const from = src.indexOf('\n  ' + name + '(');
  return src.slice(from, src.indexOf('\n  },', from) + 4);
};
const app = eval('({' + body(process.argv[2], 'appStatusLabel') + '})');
app.t = k => k;
const off = {status: 'unknown', probe_enabled: false}, waiting = {status: 'unknown', probe_enabled: true};
console.log(JSON.stringify([
  off, waiting, {status: 'up', probe_enabled: false},
  {status: 'unknown', instances: [off, off]}, {status: 'unknown', instances: [off, waiting]},
  {status: 'unknown', apps: [off]},
  {status: 'unknown', probe: {enabled: false}}, {status: 'unknown', probe: {enabled: true}},
].map(x => app.appStatusLabel(x).replace('apps.status_', ''))));
"""


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_an_unchecked_app_says_so(tmp_path):
    (tmp_path / "drive.mjs").write_text(LABEL_DRIVER, encoding="utf-8")
    out = subprocess.run([str(NODE), str(tmp_path / "drive.mjs"), str(JS / "app-apps-card.js")],
                         capture_output=True, text=True, timeout=60, check=False)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == ["not_checked", "unknown", "up", "not_checked", "unknown",
                                      "not_checked", "not_checked", "unknown"]


def _login(status: int, body: str = "") -> httpx.Response:
    """Log in to a server that answers so; returns the next call's request."""
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/auth/login"):
            return httpx.Response(status, text=body, headers={"Set-Cookie": "QBT_SID_8090=abc; path=/"})
        return httpx.Response(200, text=request.headers.get("cookie", ""))

    async def go() -> httpx.Response:
        async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as cli:
            await qbittorrent._login(cli, "http://qbit.example", "admin", "secret")
            return await cli.get("http://qbit.example/api/v2/transfer/info")

    return asyncio.run(go())


@pytest.mark.parametrize("status,body", [(200, "Ok."), (204, "")])
def test_both_kinds_of_good_login_carry_the_session_on(status, body):
    assert _login(status, body).text == "QBT_SID_8090=abc"


@pytest.mark.parametrize("status,body", [(200, "Fails."), (401, ""), (403, ""), (500, "")])
def test_a_refused_login_is_still_refused(status, body):
    with pytest.raises(RuntimeError):
        _login(status, body)

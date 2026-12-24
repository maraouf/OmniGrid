"""The page's own code, run for real: what it sends, what it acts on, what it draws."""
from __future__ import annotations

from tests.support import run_isolated, run_page

SAVES = r'''
import {make, done} from HELPER;
const {page, asked} = make({base: process.env.BASE, headers: {Cookie: process.env.COOKIE, 'X-CSRF-Token': process.env.CSRF}});
await page.loadSettings(); await page.loadTuning();
const saves = Object.entries(Object.getOwnPropertyDescriptors(page)).filter(([, d]) => typeof d.value === 'function'
  && d.value.toString().includes("'/api/settings'") && /method:\s*['"]POST/.test(d.value.toString())).map(([k]) => k).sort();
const out = [];
for (const name of saves) {
  asked.length = 0;
  let err = '';
  try { await page[name](); } catch (e) { err = String(e); }
  out.push({name, err, posts: asked.filter(x => x.method === 'POST' && x.url === '/api/settings')});
  await page.loadSettings(); await page.loadTuning();
}
done(out);
'''


def test_every_settings_save_is_accepted_and_loses_nothing(tmp_path):
    # Presses every Save that posts to /api/settings, against a real server. A
    # body the server refuses, or a field it doesn't know (dropped in silence),
    # is a Save button that doesn't save.
    run_isolated(tmp_path, r'''
import pathlib, shutil, socket, subprocess, threading
import uvicorn
from logic import db
node = shutil.which("node")
if not node:
    sys.exit(0)
for k, v in {"beszel_hub_url": "http://b.test", "beszel_identity": "i", "beszel_password": "p",
             "pulse_url": "http://p.test", "pulse_token": "t", "webmin_user": "u", "webmin_password": "p",
             "host_stats_source": "beszel,node_exporter,ping,pulse,snmp,webmin",
             "node_exporter_overrides": json.dumps({"node1": "http://n1.test:9100/metrics"}),
             "pulse_aliases": json.dumps({"node1": "vm1"}),
             "telegram_bot_token": "1:a", "telegram_chat_id": "5", "apprise_url": "http://a.test",
             "ai_enabled": "true", "ai_active_provider": "claude", "ai_provider_claude_enabled": "true",
             "ai_provider_claude_api_key": "k", "weather_enabled": "true",
             "prayer_times_enabled": "true", "public_ip_enabled": "true"}.items():
    db.set_setting(k, v)
s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
srv = uvicorn.Server(uvicorn.Config(main.app, host="127.0.0.1", port=port, log_level="error", lifespan="off"))
threading.Thread(target=srv.run, daemon=True).start()
while not srv.started:
    time.sleep(0.05)
here = pathlib.Path(os.environ["DB_PATH"]).parent
helper = pathlib.Path("tests/page_env.mjs").resolve().as_uri()
(here / "saves.mjs").write_text(os.environ["SAVES"].replace("HELPER", json.dumps(helper)), encoding="utf-8")
r = subprocess.run([node, str(here / "saves.mjs")], capture_output=True, encoding="utf-8", errors="replace", timeout=150,
                   env={**os.environ, "BASE": f"http://127.0.0.1:{port}", "CSRF": H["X-CSRF-Token"],
                        "COOKIE": "; ".join(f"{k}={v}" for k, v in c.cookies.items())})
line = next((x for x in r.stdout.splitlines() if x.startswith("RESULT ")), None)
assert line, (r.stdout + r.stderr)[-3000:]
from main_pkg.ops_routes import SettingsIn
known = set(SettingsIn.model_fields)
bad = []
rows = json.loads(line[7:])
# These four save one thing they are handed, so pressing them bare sends nothing.
needs_a_target = {"_clearSecret", "saveHostsConfig", "saveNodeBeszelMapping", "saveServiceEnabled"}
for row in rows:
    if row["name"] in needs_a_target:
        continue
    if row["err"] or not row["posts"]:
        bad.append((row["name"], "sent nothing", row["err"]))
    for p in row["posts"]:
        if p["status"] >= 400:
            bad.append((row["name"], p["status"], p["text"]))
        # saveSettings hands back the whole settings object, read-only parts included.
        lost = sorted(set(p["body"]) - known)
        if lost and row["name"] != "saveSettings":
            bad.append((row["name"], "fields the server doesn't know", lost))
assert len(rows) > 20, [r["name"] for r in rows]
assert not bad, bad
assert json.loads(db.get_setting("node_exporter_overrides")) == {"node1": "http://n1.test:9100/metrics"}
assert json.loads(db.get_setting("pulse_aliases")) == {"node1": "vm1"}
''', env={"SAVES": SAVES})


def test_the_assistant_only_acts_on_what_it_named(tmp_path):
    out = run_page(tmp_path, r'''
const {page, asked} = make({answer: () => ({ok: true})});
page.items = [
  {id: 'svc:1', raw_id: '1', name: 'media_radarr', type: 'service', stack: 'media', stack_id: 7},
  {id: 'svc:2', raw_id: '2', name: 'media_sonarr', type: 'service', stack: 'media', stack_id: 7},
  {id: 'svc:3', raw_id: '3', name: 'dozzle_dozzle', type: 'service', stack: 'dozzle', stack_id: 8},
];
page.drawerItem = page.items[0];
const find = (verb, name) => (page._aiFindItem(verb, name) || {}).name || null;
const r = {
  exact: find('restart_service', 'MEDIA_SONARR'), only: find('restart_service', 'dozzle'),
  many: find('restart_service', 'media'), stack: find('update_stack', 'media'),
  unknown: find('restart_service', 'nothing-here'), unnamed: find('restart_service', ''),
};
await page._aiItemDispatch('restart_service', {actionItem: 'nothing-here', skipConfirm: true});
r.asked = asked.length; r.toasts = page.toasts.map(t => t[1]);
done(r);
''')
    assert out["exact"] == "media_sonarr" and out["only"] == "dozzle_dozzle"
    assert out["stack"] in ("media_radarr", "media_sonarr")
    assert out["many"] is None and out["unknown"] is None, "it guessed, or used the open drawer"
    assert out["unnamed"] == "media_radarr"
    assert out["asked"] == 0
    assert any("media_radarr, media_sonarr" in t for t in out["toasts"])


def test_the_command_box_passes_the_name_and_asks_before_a_risky_app_action(tmp_path):
    out = run_page(tmp_path, r'''
const reply = {ok: true, text: 'ok', actions: ['restart_service'], action_item: 'dozzle', action_tag: '', hosts: []};
const {page} = make({answer: () => reply});
page.me.client_config = {ai: {enabled: true, active_provider: 'claude'}, app_skills: {
  a: [{id: 'x_remove'}], b: [{id: 'x_remove', destructive: true}]}};
page.settings.ai_enabled = true; page.settings.ai_active_provider = 'claude';
const ran = [];
page._runCommandPaletteAction = async (d, o) => ran.push([d.id, o.actionItem]);
await page._runCommandPaletteAi({query: 'restart dozzle'});
await new Promise(r => setTimeout(r, 20));
done({ran, risky: page._aiActionDescriptor('run_app_skill', {skill_id: 'x_remove'})?.destructive});
''')
    assert out["ran"] == [["restart-service", "dozzle"]]
    assert out["risky"] is True


def test_no_password_reaches_the_assistant(tmp_path):
    out = run_page(tmp_path, r'''
const {page} = make({answer: () => ({
  snmp: {default_community: 'SECRET-community', v3_user: 'u'},
  registry_credentials: [{host: 'r.test', username: 'SECRET-user', password_set: true}],
})});
await page.loadSettings();
page.settings.snmp_v3_auth_key = 'SECRET-auth'; page.settings.snmp_v3_priv_key = 'SECRET-priv';
page.settings.beszel_password = 'SECRET-pw'; page.settings.pulse_token = 'SECRET-token';
page.settings.beszel_hub_url = 'http://hub.test';
const text = JSON.stringify(page._buildAiPaletteContext());
done({leaks: text.match(/SECRET-\w+/g), hub: text.includes('http://hub.test')});
''')
    assert out["leaks"] is None, out["leaks"]
    assert out["hub"], "the settings are missing altogether, so this proves nothing"


def test_a_compose_stack_lists_only_its_own_members(tmp_path):
    out = run_page(tmp_path, r'''
const {page} = make({answer: () => ({})});
page.items = [
  {id: 'ctn:1', name: 'dns-app', type: 'container', stack: 'dns', image: 'a:1', status: 'update'},
  {id: 'ctn:2', name: 'other', type: 'container', stack: 'elsewhere', image: 'b:1', status: 'update'},
  {id: 'ctn:3', name: 'loose', type: 'container', image: 'c:1', status: 'update'},
];
const stack = {name: 'dns', stack_id: null, compose_path: '/opt/dns/compose.yml'};
done({image: page._stackSingleUpdateImage(stack), html: page._renderStackBlastRadius(stack)});
''')
    assert out["image"] == "a:1"
    assert "dns-app" in out["html"] and "other" not in out["html"] and "loose" not in out["html"]


def test_a_reading_that_was_not_taken_is_a_gap(tmp_path):
    out = run_page(tmp_path, r'''
const {page} = make({answer: () => ({})});
const now = Math.floor(Date.now() / 1000);
const vals = [40, 41, null, 42, 43];
page.hostHistory = {h: {series: vals.map((v, i) => ({t: now - 1500 + i * 300, cpu: v}))},
                    none: {series: [1, 2, 3].map(i => ({t: now - i * 300, cpu: null}))}};
page.hostSnmpHistory = {h: {points: vals.map((v, i) => ({ts: now - 1500 + i * 300, mem_total: 100, mem_used: v}))}};
const c = page.hostChart('h', 'cpu', {min: 0, max: 100});
done({moves: (c.pathGapped.match(/M/g) || []).length, areas: (c.area.match(/Z/g) || []).length,
  stats: page.hostMetricStats('h', 'cpu'), nan: JSON.stringify(c).includes('NaN'), cur: c.current,
  none: page.hostChart('none', 'cpu', {min: 0, max: 100}).pathGapped, noneStats: page.hostMetricStats('none', 'cpu'),
  snmp: (page.snmpMemArea('h', 'used').match(/M/g) || []).length});
''')
    assert out["moves"] == 2 and out["areas"] == 2 and out["snmp"] == 2
    assert out["stats"]["min"] == "40.0%", "the missing reading counted as 0"
    assert not out["nan"] and out["cur"] == 43
    assert out["none"] == "" and out["noneStats"] is None


def test_a_node_line_does_not_count_a_container_twice(tmp_path):
    out = run_page(tmp_path, r'''
const {page} = make({answer: () => ({})});
page.items = [{id: 'a', name: 'a', node: 'n1', type: 'container'}];
page.itemsForNode = () => page.items;
const t0 = 1800000000;  // sampled every 3 minutes: one or two readings per 5-minute slot
page.sparks = {a: Array.from({length: 12}, (_, i) => ({ts: t0 + i * 180, cpu: 10, mem_used: 5, mem_limit: 10}))};
done(page.nodeSparkPoints('n1', 'cpu').split(' ').map(p => p.split(',')[1]));
''')
    assert len(out) > 3 and len(set(out)) == 1, f"steady use drawn as a saw: {out}"


def test_a_terminal_closed_while_loading_logs_in_nowhere(tmp_path):
    out = run_page(tmp_path, r'''
const {page} = make({answer: () => ({})});
let ready; let spawned = 0;
page._loadXtermDeps = () => new Promise(r => { ready = r; });
page._spawnTerminal = () => { spawned++; };
page.openHostTerminal({id: 'h1', label: 'one', ssh: {enabled: true}});
const opened = page.terminalModalOpen;
page.closeHostTerminal ? page.closeHostTerminal() : (page.terminalModalOpen = false);
ready(true);
await new Promise(r => setTimeout(r, 50));
done({opened, spawned});
''')
    assert out["opened"] and out["spawned"] == 0

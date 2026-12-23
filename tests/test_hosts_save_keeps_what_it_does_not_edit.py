"""The Hosts editor owns some of a host row. What it doesn't own must survive
its save, secrets must never reach the browser, and an app is changed only
when it is the app the caller meant."""
from tests.support import run_isolated

SEED = '''
import json
from logic.db import set_setting, get_setting
from logic.settings_keys import Settings
def stored():
    return {h["id"]: h for h in json.loads(get_setting(Settings.HOSTS_CONFIG))}
ALPHA, BETA, GAMMA = ({"name": n, "url": f"http://{n.lower()}.test"} for n in ("Alpha", "Beta", "Gamma"))
set_setting(Settings.HOSTS_CONFIG, json.dumps([{
    "id": "web01", "ip": "10.0.0.5", "enabled": True,
    "ssh": {"enabled": True, "password": "S3CRET-ssh"},
    "snmp": {"enabled": True, "v3_user": "u", "v3_auth_key": "S3CRET-auth", "v3_priv_key": "S3CRET-priv"},
    "port_scan": {"enabled": True, "ports": "22,80"},
    "services": [ALPHA, {**BETA, "api_key": "S3CRET-beta", "totp_secret": "S3CRET-totp"}, GAMMA],
}]))
'''


def test_secrets_stay_on_the_server(tmp_path):
    run_isolated(tmp_path, SEED + '''
r = J("GET", "/api/hosts/config")
assert "S3CRET" not in r.text
row = r.json()["hosts"][0]
assert row["ssh"]["password_set"] and row["snmp"]["v3_auth_key_set"] and row["services"][1]["api_key_set"]
r = J("POST", "/api/hosts/config", {"hosts": [row]})
assert r.status_code == 200 and "S3CRET" not in r.text
h = stored()["web01"]
assert h["ssh"]["password"] == "S3CRET-ssh" and h["snmp"]["v3_priv_key"] == "S3CRET-priv"
assert h["services"][1]["api_key"] == "S3CRET-beta" and h["services"][1]["totp_secret"] == "S3CRET-totp"
assert not any(k.endswith("_set") for k in h["ssh"])
row["ssh"] = {"enabled": True, "clear_password": True}
J("POST", "/api/hosts/config", {"hosts": [row]})
assert "password" not in stored()["web01"]["ssh"]
r = J("PATCH", "/api/services/web01/1", {"icon": "x"})
assert r.status_code == 200 and "S3CRET" not in r.text
assert stored()["web01"]["services"][1]["api_key"] == "S3CRET-beta"
''')


def test_a_save_leaves_apps_and_the_port_scan_override_alone(tmp_path):
    run_isolated(tmp_path, SEED + '''
# The page was opened, then an app was removed elsewhere, then the page saved.
assert J("DELETE", "/api/services/web01/0").status_code == 200
r = J("POST", "/api/hosts/config", {"hosts": [{"id": "web01", "label": "Web", "orig_id": "web01"}]})
assert r.status_code == 200
h = stored()["web01"]
assert [s["name"] for s in h["services"]] == ["Beta", "Gamma"]
assert h["port_scan"].get("ports") and h["ip"] == "10.0.0.5" and h["label"] == "Web"
# Renamed: everything follows. A new host that takes the old id starts clean.
r = J("POST", "/api/hosts/config", {"hosts": [
    {"id": "web02", "orig_id": "web01"}, {"id": "web01"}]})
assert r.status_code == 200
s = stored()
assert [x["name"] for x in s["web02"]["services"]] == ["Beta", "Gamma"]
assert s["web02"]["ssh"]["password"] == "S3CRET-ssh" and s["web02"]["services"][0]["api_key"] == "S3CRET-beta"
assert not s["web01"]["services"] and "password" not in s["web01"]["ssh"]
''')


def test_a_key_follows_its_app_not_its_position(tmp_path):
    run_isolated(tmp_path, SEED + '''
row = {"id": "web01", "services": [{"name": "Beta"}, {"name": "Gamma"}, {"name": "Alpha"}]}
assert J("POST", "/api/hosts/config", {"hosts": [row]}).status_code == 200
keys = {s["name"]: s.get("api_key") for s in stored()["web01"]["services"]}
assert keys == {"Beta": "S3CRET-beta", "Gamma": None, "Alpha": None}, keys
''')


def test_a_stale_page_cannot_change_the_neighbour(tmp_path):
    run_isolated(tmp_path, SEED + '''
from logic import service_catalog as sc
ref = sc.chip_ref(ALPHA)
assert J("DELETE", f"/api/services/web01/0?chip={ref}").status_code == 200
for m, path, body in (("DELETE", "", None), ("PATCH", "", {"api_key": "wrong"}), ("POST", "/probe", None)):
    r = J(m, f"/api/services/web01/0{path}?chip={ref}", body)
    assert r.status_code == 409, (m, path, r.status_code)
assert [s["name"] for s in stored()["web01"]["services"]] == ["Beta", "Gamma"]
assert stored()["web01"]["services"][0]["api_key"] == "S3CRET-beta"
assert J("PATCH", "/api/services/web01/1?chip=" + sc.chip_ref(GAMMA), {"standby_gateways": "WAN2"}).status_code == 200
assert stored()["web01"]["services"][1]["standby_gateways"] == "WAN2"
''')


def test_a_host_that_takes_over_an_id_does_not_get_its_keys(tmp_path):
    run_isolated(tmp_path, SEED + '''
same = {"name": "Beta"}
assert J("POST", "/api/hosts/config", {"hosts": [{"id": "web01"}, {"id": "other", "services": [same]}]}).status_code == 200
row = {"id": "web01", "orig_id": "other", "services": [same]}
assert J("POST", "/api/hosts/config", {"hosts": [row]}).status_code == 200
assert "S3CRET-beta" not in json.dumps(stored()), stored()
''')

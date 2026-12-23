"""A config snapshot holds no secret, and importing one loses none."""
from __future__ import annotations

from tests.support import run_isolated

_SEED = r'''
from logic import config_export as ce, portainer
from logic.db import get_setting, set_setting
M = "MARKER-SECRET"
hosts = [{"id": "h1", "ssh": {"password": M}, "snmp": {"community": M, "v3_auth_key": M, "v3_priv_key": M},
          "services": [{"catalog_id": 1, "url": "http://a", "api_key": M + "-a", "totp_secret": M},
                       {"catalog_id": 2, "url": "http://b", "api_key": M + "-b"}]}]
set_setting("hosts_config", json.dumps(hosts))
set_setting("registry_credentials", json.dumps([{"host": "r1", "username": "u", "password": M}]))
set_setting("host_groups", json.dumps([{"id": "g1", "name": "G", "ssh": {"user": "u", "password": M}}]))
for k in ("snmp_default_community", "snmp_v3_auth_key", "portainer_api_key"):
    set_setting(k, M)
set_setting("portainer_url", "https://old")
sql("INSERT INTO schedules(name, kind, interval_seconds, enabled, created_at, updated_at) VALUES ('mine','backup',3600,1,1,1)")
portainer.get_portainer_settings()
'''


def test_no_secret_is_exported_and_a_round_trip_keeps_them(tmp_path):
    run_isolated(tmp_path, _SEED + r'''
snap = c.get("/api/admin/config-backup/preview").json()
text = json.dumps(snap)
assert M not in text, text[text.index(M) - 80:][:120]
assert "http://a" in text and '"username": "u"' in json.dumps(json.loads(snap["settings"]["registry_credentials"]))
# The list came back in another order: secrets must follow their entry.
h = json.loads(snap["settings"]["hosts_config"]); h[0]["services"].reverse()
snap["settings"]["hosts_config"] = json.dumps(h)
r = J("POST", "/api/admin/config-backup/import", {"payload": snap})
assert r.status_code == 200 and r.json()["warnings"] == [], r.text
got = json.loads(get_setting("hosts_config"))[0]
assert [s["api_key"] for s in got["services"]] == [M + "-b", M + "-a"], got
assert got["ssh"]["password"] == M and got["snmp"]["v3_priv_key"] == M
assert get_setting("snmp_default_community") == M
''')


def test_import_is_live_at_once_and_leaves_unmentioned_tables_alone(tmp_path):
    run_isolated(tmp_path, _SEED + r'''
r = J("POST", "/api/admin/config-backup/import", {"payload": {"schema_version": 1, "settings": {"portainer_url": "https://new"}}})
assert r.status_code == 200, r.text
assert portainer.get_portainer_settings()["portainer_url"] == "https://new"
assert sql("SELECT COUNT(*) FROM schedules WHERE name='mine'") == [(1,)]
J("POST", "/api/admin/config-backup/import", {"payload": {"schema_version": 1, "schedules": []}})
assert sql("SELECT COUNT(*) FROM schedules") == [(0,)]
''')

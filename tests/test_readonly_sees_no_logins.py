"""A read-only account can see the settings pages' data, not the logins in it."""
from tests.support import run_isolated


def test_logins_are_for_administrators(tmp_path):
    run_isolated(tmp_path, '''
from logic import auth
from logic.db import db_conn, set_setting
from logic.settings_keys import Settings
set_setting(Settings.SNMP_DEFAULT_COMMUNITY, "M4RK-community")
set_setting(Settings.SSH_DEFAULT_USER, "M4RK-ssh")
set_setting(Settings.HOST_GROUPS, json.dumps([{"id": "g", "name": "G", "ssh": {"user": "M4RK-group"}}]))
set_setting(Settings.HOSTS_CONFIG, json.dumps([{"id": "h", "enabled": True,
    "services": [{"name": "App", "username": "M4RK-app"}]}]))
assert J("GET", "/api/settings").json()["snmp"]["default_community"] == "M4RK-community"
assert "M4RK-app" in J("GET", "/api/apps").text
with db_conn() as d:
    auth.create_user(d, "viewer", None, PW, "readonly", "local")
v = TestClient(main.app)
v.post("/api/local-auth/login", data={"username": "viewer", "password": PW})
for url in ("/api/settings", "/api/apps"):
    r = v.get(url)
    assert r.status_code == 200 and "M4RK" not in r.text, url
''')

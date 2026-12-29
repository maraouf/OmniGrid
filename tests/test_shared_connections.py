"""Things that used to be rebuilt for every request or write, and are not now."""
import asyncio
import ssl

from logic import tls
from tests.support import run_isolated


def test_a_certificate_bundle_is_read_once_however_many_urls(monkeypatch):
    built = []

    def build():
        built.append(1)
        return ssl.create_default_context()

    monkeypatch.setattr(tls, "_cache", {})
    monkeypatch.setitem(tls._BUILDERS, "http", build)

    async def ten():
        return [await tls.shared_context("http") for _ in range(10)]

    assert len({id(c) for c in asyncio.run(ten())}) == 1 == len(built)


def test_unchecked_kinds_do_not_check_and_checked_ones_do(monkeypatch):
    monkeypatch.setattr(tls, "_cache", {})
    kinds = {k: asyncio.run(tls.shared_context(k)).verify_mode for k in tls._BUILDERS}
    assert kinds == {"http": ssl.CERT_REQUIRED, "system": ssl.CERT_REQUIRED,
                     "public+system": ssl.CERT_REQUIRED,
                     "unverified": ssl.CERT_NONE, "legacy": ssl.CERT_NONE}


def test_a_restore_works_beside_the_connection_that_stays_open(tmp_path):
    run_isolated(tmp_path, '''
from logic import backups, db
from logic.settings_keys import Settings
db.hold_database_open()
db.set_setting(Settings.APPRISE_TAG, "before")
name = backups.create_backup()["name"]
db.set_setting(Settings.APPRISE_TAG, "after")
backups.restore_by_name(name)
assert db.get_setting(Settings.APPRISE_TAG) == "before"
db.set_setting(Settings.APPRISE_TAG, "later")
db.release_database()
assert sql("SELECT value FROM settings WHERE key='apprise_tag'")[0][0] == "later"
''')


def test_the_page_is_sent_once_and_then_confirmed(tmp_path):
    run_isolated(tmp_path, '''
r = c.get("/", headers={"Accept-Encoding": "gzip"})
assert r.status_code == 200 and r.headers["content-encoding"] == "gzip" and "</html>" in r.text
again = c.get("/", headers={"If-None-Match": r.headers["etag"]})
assert again.status_code == 304 and not again.content
plain = c.get("/", headers={"Accept-Encoding": "identity"})
assert "content-encoding" not in plain.headers and plain.text == r.text
''')


def test_the_reachability_scan_never_visits_the_rows(tmp_path):
    run_isolated(tmp_path, '''
plan = str([tuple(r) for r in sql("EXPLAIN QUERY PLAN SELECT host_id, ts, alive FROM ping_samples "
                                  "WHERE ts >= 1 ORDER BY host_id, ts DESC")])
assert "COVERING INDEX idx_ping_samples_host_ts_alive" in plan, plan
''')


def test_a_page_edited_while_the_server_runs_is_read_again(tmp_path):
    run_isolated(tmp_path, '''
import os
from types import SimpleNamespace
from main_pkg import users_routes
page = os.path.join(os.path.dirname(os.environ["DB_PATH"]), "page.html")
req = SimpleNamespace(headers={})
for n, text in enumerate(("first", "second")):
    with open(page, "w", encoding="utf-8") as f:
        f.write(text)
    os.utime(page, (1000 + n, 1000 + n))
    assert users_routes._render_shell(page, req).body == text.encode()
''')

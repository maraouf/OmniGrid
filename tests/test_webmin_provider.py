"""Webmin, read from a small fake server that answers the way a real one does.

The server speaks just enough of Miniserv: a login page that hands out a
session cookie, and four module pages that may answer with XML or with the
ordinary web page only.
"""
from __future__ import annotations

import asyncio
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest

from logic import webmin

LOGIN_FORM = ('<!DOCTYPE html><html><title>Login to Webmin</title><form action="/session_login.cgi">'
              '<input name=user><input name=pass type=password></form></html>')
STATUS_XML = ('<system hostname="box01" real_mem="8388608" free_mem="6291456" kernel="6.1" '
              'os="Debian 13" cpus="4" uptime="3600"/>')
SECRET = "c0ffee00deadbeef1234567890abcdef"


class Server(ThreadingHTTPServer):
    password = "right"
    pages: dict
    logins = 0


class Handler(BaseHTTPRequestHandler):
    server: Server

    def _send(self, body: str, kind="text/html", cookie: str = "", code: int = 200):
        raw = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(raw)))
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: N802
        parts = urlsplit(self.path)
        if parts.path == "/session_login.cgi":
            return self._send(LOGIN_FORM, cookie="testing=1; path=/")
        if f"sid={SECRET}" not in (self.headers.get("Cookie") or ""):
            return self._send(LOGIN_FORM)
        page = self.server.pages.get(parts.path.strip("/").split("/")[0])
        if page is None:
            return self._send("<html>not installed</html>", code=404)
        if page.startswith("<html"):
            return self._send(page)
        if "xml=1" in parts.query:
            return self._send(page, kind="text/xml")
        return self._send("<html>a page</html>")

    def do_POST(self):  # noqa: N802
        self.server.logins += 1
        form = parse_qs(self.rfile.read(int(self.headers["Content-Length"])).decode())
        if form.get("pass") == [self.server.password]:
            return self._send("<html>welcome</html>", cookie=f"sid={SECRET}; path=/")
        return self._send(LOGIN_FORM, cookie="sid=x; path=/")

    def log_message(self, *_args):
        pass


@pytest.fixture
def box():
    server = Server(("127.0.0.1", 0), Handler)
    server.pages = {"system-status": STATUS_XML}
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def probe(server: Server, password: str = "right") -> dict:
    return asyncio.run(webmin.probe_webmin(
        f"http://127.0.0.1:{server.server_port}", "root", password))


def test_the_login_is_never_written_to_the_log(box, capsys):
    result = probe(box)
    assert result["error"] is None
    logged = capsys.readouterr().out
    assert "SUCCESS" in logged
    assert SECRET[:8] not in logged


def test_a_part_that_did_not_answer_is_left_out(box):
    stats = probe(box)["hosts"]["box01"]
    assert stats["host_mem_total"] == 8 * 1024 ** 3
    assert stats["host_mem_used"] == 2 * 1024 ** 3
    for missing in ("host_updates_pending", "mounts", "network_ifaces", "host_disk_total"):
        assert missing not in stats
    assert webmin.update_count(stats) == "updates not reported"


def test_the_ordinary_web_page_is_read_when_there_is_no_xml(box):
    box.pages["package-updates"] = "<html><p>19 packages can be updated. 12 are security updates</p></html>"
    stats = probe(box)["hosts"]["box01"]
    assert webmin.update_count(stats) == "19 updates (12 sec)"

    box.pages["package-updates"] = "<html><p>All installed packages are up to date.</p></html>"
    assert probe(box)["hosts"]["box01"]["host_updates_pending"] == 0


def test_a_page_that_says_nothing_about_updates_is_not_zero_updates(box):
    box.pages["package-updates"] = "<html><p>Module is being configured</p></html>"
    result = probe(box)
    assert "host_updates_pending" not in result["hosts"]["box01"]
    assert any(e.startswith("package_updates") for e in result["partial_errors"])


def test_a_wrong_password_is_tried_once_then_left_alone(box):
    first = probe(box, "wrong")
    assert first["hosts"] == {} and "refused" in first["error"]
    tries = box.logins
    second = probe(box, "wrong")
    assert second.get("skipped_cooldown") is True
    assert box.logins == tries


def test_memory_without_a_free_figure_is_not_a_full_machine():
    stats = webmin.extract_system_status(webmin.ET.fromstring('<system real_mem="8388608"/>'))
    assert stats["host_mem_total"] == 8 * 1024 ** 3
    assert stats["host_mem_used"] == 0


def test_free_memory_uses_the_same_unit_as_the_total():
    gib = 1024 ** 3
    stats = webmin.extract_system_status(webmin.ET.fromstring(
        f'<system mem_total="{8 * gib}" mem_free="{gib}"/>'))
    assert stats["host_mem_total"] == 8 * gib
    assert stats["host_mem_used"] == 7 * gib


def test_a_pool_and_a_volume_mounted_twice_are_counted_once():
    gib = 1024 ** 3
    root = webmin.ET.Element("mounts")
    for path, size, used in (("/tank/a", 110, 10), ("/tank/b", 105, 5),
                             ("/data", 500, 300), ("/opt", 500, 300), ("/runner", 7, 2)):
        webmin.ET.SubElement(root, "mount", dir=path, size=str(size * gib), used=str(used * gib))
    stats = webmin.extract_stats({}, {}, webmin.extract_mounts(root), None)
    # Both tank datasets quote the same 100 GiB free; /data and /opt are one volume.
    assert stats["host_disk_total"] == (115 + 500 + 7) * gib
    assert stats["host_disk_used"] == (15 + 300 + 2) * gib

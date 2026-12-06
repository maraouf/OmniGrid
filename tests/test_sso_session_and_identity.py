"""SSO behaviour that follows the provider's integration guide (v1.22):
accounts keyed on ``sub``, a provider-owned profile, an ended session going
back through the provider (with a loop guard), sign-out ending the provider's
session, and the metadata OmniGrid self-registers with."""
import asyncio
import base64
import contextlib
import sqlite3
from urllib.parse import parse_qs, urlparse

import pytest
from starlette.requests import Request

from logic import auth, oidc
from logic import oidc_providers as P

UNIFIED = P.require("unifiedsso")
AUTHENTIK = P.require("authentik")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _db():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    auth.init_auth_schema(c)
    return c


def _request(path="/login", query="", host="omnigrid.example.com", scheme="https", cookies=None):
    headers = [(b"host", host.encode())]
    if cookies:
        headers.append((b"cookie", "; ".join(f"{k}={v}" for k, v in cookies.items()).encode()))
    return Request({
        "type": "http", "method": "GET", "path": path, "query_string": query.encode(),
        "headers": headers, "scheme": scheme, "server": (host, 443), "root_path": "",
    })


@pytest.fixture
def settings(monkeypatch):
    """A configured UnifiedSSO provider; tests edit the dict."""
    vals = {
        "issuer_url": "https://auth.example.com/oidc", "client_id": "cid",
        "client_secret": "sec", "enabled": True, "end_session": True,
        "redirect_uri": "", "login_hosts": "", "scopes": "openid profile email roles",
        "app_url": "", "app_url_lan": "", "registration_client_uri": "",
        "registration_access_token": "",
    }
    monkeypatch.setattr(oidc, "_pget", lambda p, name, default=None: vals.get(name, default))
    monkeypatch.setattr(oidc, "is_configured", lambda pid=None: True)
    return vals


def _provision(c, monkeypatch, provider, email, claims, username=None):
    monkeypatch.setattr(auth, "_oidc_target_role", lambda s, p, cl: "readonly")
    monkeypatch.setattr(auth, "get_auth_settings", lambda conn: {})
    return auth.auto_provision_oidc(c, provider, email, username or email, claims)


# ---------------------------------------------------------------------------
# accounts are matched on `sub`
# ---------------------------------------------------------------------------
def test_an_email_rename_at_the_provider_keeps_the_same_account(monkeypatch):
    c = _db()
    u1 = _provision(c, monkeypatch, UNIFIED, "a@x.io", {"sub": "S1", "name": "Ann"}, "ann")
    u2 = _provision(c, monkeypatch, UNIFIED, "new@x.io", {"sub": "S1", "name": "Ann B"}, "ann")
    assert u2.id == u1.id
    row = c.execute("SELECT email, display_name, username FROM users WHERE id=?", (u1.id,)).fetchone()
    assert (row["email"], row["display_name"], row["username"]) == ("new@x.io", "Ann B", "ann")


def test_an_account_from_before_sub_is_matched_by_email_once_then_by_sub(monkeypatch):
    c = _db()
    legacy = auth.create_user(c, "ann", "a@x.io", None, "readonly", "unifiedsso")
    u = _provision(c, monkeypatch, UNIFIED, "a@x.io", {"sub": "S1"}, "ann")
    assert u.id == legacy.id
    assert c.execute("SELECT oidc_sub FROM users WHERE id=?", (u.id,)).fetchone()[0] == "S1"
    # Email changes afterwards: still the same account, found by sub.
    assert _provision(c, monkeypatch, UNIFIED, "b@x.io", {"sub": "S1"}, "ann").id == legacy.id


def test_an_email_row_owned_by_another_sub_is_not_taken_over(monkeypatch):
    c = _db()
    first = _provision(c, monkeypatch, UNIFIED, "a@x.io", {"sub": "S1"}, "ann")
    other = _provision(c, monkeypatch, UNIFIED, "a@x.io", {"sub": "S2"}, "ann")
    assert other.id != first.id
    assert other.username != first.username  # collision got a suffix


def test_a_local_account_with_the_same_email_is_never_matched(monkeypatch):
    c = _db()
    local = auth.create_user(c, "ann", "a@x.io", "password123", "admin", "local")
    u = _provision(c, monkeypatch, UNIFIED, "a@x.io", {"sub": "S1"}, "ann")
    assert u.id != local.id and u.auth_source == "unifiedsso"


def test_display_name_follows_only_a_provider_that_owns_the_profile(monkeypatch):
    c = _db()
    u = _provision(c, monkeypatch, AUTHENTIK, "a@x.io", {"sub": "S1", "name": "From IdP"}, "ann")
    auth.update_user_profile(c, u.id, display_name="Mine")
    _provision(c, monkeypatch, AUTHENTIK, "a@x.io", {"sub": "S1", "name": "From IdP"}, "ann")
    assert c.execute("SELECT display_name FROM users WHERE id=?", (u.id,)).fetchone()[0] == "Mine"


# ---------------------------------------------------------------------------
# provider-owned profile
# ---------------------------------------------------------------------------
def test_managed_profile_links_the_provider_account_page(settings):
    m = oidc.managed_profile("unifiedsso")
    assert m == {"provider": "UnifiedSSO", "account_url": "https://auth.example.com/account"}
    assert oidc.managed_profile("authentik") is None
    assert oidc.managed_profile("local") is None
    assert P.account_url(UNIFIED, "not a url") == ""


def test_a_profile_owning_provider_clears_the_avatar_when_it_sends_none(monkeypatch, tmp_path):
    from logic import backups
    (tmp_path / "u7.png").write_bytes(b"old")
    saved = {}

    class _Client:
        def __init__(self, **kw):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

        async def get(self, url, headers=None):
            class R:
                status_code = 200

                @staticmethod
                def json():
                    return {}
            return R()

    monkeypatch.setattr(oidc.httpx, "AsyncClient", _Client)
    monkeypatch.setattr(backups, "AVATAR_DIR", str(tmp_path))
    monkeypatch.setattr(oidc, "db_conn", lambda: contextlib.nullcontext(None))
    monkeypatch.setattr(auth, "get_user_profile", lambda c, i: {"avatar_path": "u7.png"})
    monkeypatch.setattr(auth, "set_user_avatar_path", lambda c, i, p: saved.update(path=p))
    asyncio.run(oidc._sync_avatar(UNIFIED, 7, {}, "tok",
                                  {"userinfo_endpoint": "https://idp/userinfo"}, True))
    assert saved == {"path": None} and not (tmp_path / "u7.png").exists()


# ---------------------------------------------------------------------------
# an ended session goes back through the provider
# ---------------------------------------------------------------------------
def _no_live_session(monkeypatch):
    monkeypatch.setattr(oidc, "db_conn", lambda: contextlib.nullcontext(None))
    monkeypatch.setattr(auth, "parse_session_cookie", lambda v: None)


def test_no_hint_shows_the_form(settings, monkeypatch):
    _no_live_session(monkeypatch)
    assert oidc.reauth_redirect(_request(query="next=/hosts")) is None


def test_hint_without_a_session_goes_back_through_the_provider(settings, monkeypatch):
    _no_live_session(monkeypatch)
    resp = oidc.reauth_redirect(_request(query="next=/hosts?x=1",
                                         cookies={oidc.SSO_HINT_COOKIE: "unifiedsso"}))
    loc = urlparse(resp.headers["location"])
    assert loc.path == "/api/oidc/unifiedsso/login"
    assert parse_qs(loc.query)["next"] == ["/hosts?x=1"]
    assert f"{oidc.SSO_REAUTH_COOKIE}=1:" in resp.headers["set-cookie"]


def test_an_offsite_next_is_dropped(settings, monkeypatch):
    _no_live_session(monkeypatch)
    resp = oidc.reauth_redirect(_request(query="next=//evil.example/x",
                                         cookies={oidc.SSO_HINT_COOKIE: "unifiedsso"}))
    assert parse_qs(urlparse(resp.headers["location"]).query)["next"] == ["/"]


@pytest.mark.parametrize("query", ["local=1", "sso_error=provider_unreachable"])
def test_local_or_an_sso_error_shows_the_form(settings, monkeypatch, query):
    _no_live_session(monkeypatch)
    req = _request(query=query, cookies={oidc.SSO_HINT_COOKIE: "unifiedsso"})
    assert oidc.reauth_redirect(req) is None


def test_a_live_session_shows_the_form(settings, monkeypatch):
    monkeypatch.setattr(oidc, "db_conn", lambda: contextlib.nullcontext(None))
    monkeypatch.setattr(auth, "parse_session_cookie", lambda v: "tok")
    monkeypatch.setattr(auth, "get_active_session", lambda c, t: {"token_id": t})
    req = _request(cookies={oidc.SSO_HINT_COOKIE: "unifiedsso", auth.COOKIE_NAME: "x"})
    assert oidc.reauth_redirect(req) is None


def test_a_host_the_provider_is_not_offered_on_shows_the_form(settings, monkeypatch):
    _no_live_session(monkeypatch)
    settings["login_hosts"] = "other.example.com"
    assert oidc.reauth_redirect(_request(cookies={oidc.SSO_HINT_COOKIE: "unifiedsso"})) is None


def test_the_loop_guard_stops_after_two_round_trips(settings, monkeypatch):
    _no_live_session(monkeypatch)
    import time
    streak = f"{oidc.SSO_REAUTH_MAX}:{int(time.time()) - 5}"
    resp = oidc.reauth_redirect(_request(query="next=/hosts", cookies={
        oidc.SSO_HINT_COOKIE: "unifiedsso", oidc.SSO_REAUTH_COOKIE: streak}))
    loc = urlparse(resp.headers["location"])
    q = parse_qs(loc.query)
    assert loc.path == "/login" and q["sso_error"] == ["reauth_loop"] and q["next"] == ["/hosts"]
    # ...and the form it lands on is not redirected again.
    assert oidc.reauth_redirect(_request(query=loc.query,
                                         cookies={oidc.SSO_HINT_COOKIE: "unifiedsso"})) is None


def test_an_old_streak_starts_a_new_window():
    assert oidc._reauth_streak("5:100", 100 + oidc.SSO_REAUTH_WINDOW + 1) == (0, 131)
    assert oidc._reauth_streak("garbage", 50) == (0, 50)
    assert oidc._reauth_streak("1:40", 50) == (1, 40)


# ---------------------------------------------------------------------------
# sign-out ends the provider's session
# ---------------------------------------------------------------------------
def _discovery(monkeypatch, doc):
    async def fake(issuer, verify=True):
        return doc
    monkeypatch.setattr(oidc, "_fetch_discovery", fake)


def test_end_session_url_carries_the_hint_and_returns_to_a_registered_host(settings, monkeypatch):
    _discovery(monkeypatch, {"end_session_endpoint": "https://auth.example.com/oidc/session/end"})
    settings.update(app_url="https://omnigrid.example.com",
                    registration_client_uri="https://auth.example.com/oidc/reg/cid")
    url = asyncio.run(oidc.end_session_url(_request(), "unifiedsso", "IDTOKEN"))
    q = parse_qs(urlparse(url).query)
    assert url.startswith("https://auth.example.com/oidc/session/end?")
    assert q["id_token_hint"] == ["IDTOKEN"] and q["client_id"] == ["cid"]
    assert q["post_logout_redirect_uri"] == ["https://omnigrid.example.com/login"]


def test_a_hand_made_client_gets_no_return_uri(settings, monkeypatch):
    # No stored registration → the URI may not be registered → let the
    # provider show its own signed-out page rather than refuse the request.
    _discovery(monkeypatch, {"end_session_endpoint": "https://auth.example.com/oidc/session/end"})
    settings.update(app_url="https://omnigrid.example.com")
    q = parse_qs(urlparse(asyncio.run(oidc.end_session_url(_request(), "unifiedsso", "T"))).query)
    assert "post_logout_redirect_uri" not in q and q["id_token_hint"] == ["T"]


def test_end_session_off_or_unsupported_signs_out_of_omnigrid_only(settings, monkeypatch):
    _discovery(monkeypatch, {})
    assert asyncio.run(oidc.end_session_url(_request(), "unifiedsso", "T")) == ""
    settings["end_session"] = False
    _discovery(monkeypatch, {"end_session_endpoint": "https://auth.example.com/end"})
    assert asyncio.run(oidc.end_session_url(_request(), "unifiedsso", "T")) == ""
    assert asyncio.run(oidc.end_session_url(_request(), "", "T")) == ""


# ---------------------------------------------------------------------------
# self-registration metadata
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("host,lan", [("10.0.0.5", True), ("omnigrid.home.lan", True),
                                      ("omnigrid", True), ("omnigrid.example.com", False),
                                      ("8.8.8.8", False), ("", False)])
def test_lan_hosts(host, lan):
    assert oidc.is_lan_host(host) is lan


def test_registration_sends_launch_urls_logo_and_return_uris(settings, monkeypatch):
    settings["app_url_lan"] = "http://omnigrid.home.lan:9500"
    body = oidc.registration_metadata(_request(), UNIFIED)
    assert body["client_uri"] == "https://omnigrid.example.com"          # from this request
    assert body["client_uri_lan"] == "http://omnigrid.home.lan:9500"     # saved setting
    assert body["redirect_uris"] == ["https://omnigrid.example.com/api/oidc/unifiedsso/callback"]
    assert body["post_logout_redirect_uris"] == [
        "https://omnigrid.example.com/login", "http://omnigrid.home.lan:9500/login"]
    assert body["grant_types"] == ["authorization_code"]
    assert body["logo_data"].startswith("data:image/svg+xml;base64,")
    assert b"<svg" in base64.b64decode(body["logo_data"].split(",", 1)[1])


def test_a_lan_request_fills_only_the_lan_launch_url(settings):
    body = oidc.registration_metadata(_request(host="10.0.0.5:9500", scheme="http"), UNIFIED)
    assert body["client_uri_lan"] == "http://10.0.0.5:9500" and "client_uri" not in body


def test_registration_settings_exist_only_for_self_registering_providers():
    assert "registration_access_token" in P.provider_setting_names(UNIFIED)
    assert "registration_access_token" not in P.provider_setting_names(AUTHENTIK)
    assert "end_session" in P.provider_setting_names(AUTHENTIK)
    assert P.default_for(UNIFIED, "end_session") is True
    assert P.default_for(AUTHENTIK, "end_session") is False
    assert P.login_path(UNIFIED) == "/api/oidc/unifiedsso/login"
    assert P.login_path(AUTHENTIK) == "/api/oidc/login"

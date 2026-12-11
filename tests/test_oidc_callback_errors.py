"""The OIDC callback is a page the browser lands on, so every way it can fail
must answer with somewhere to go, never a bare JSON error. The common case is
the callback URL loading a second time (refresh, back / forward, a restored
tab) after its one-shot flow cookie was spent."""
import asyncio
import contextlib
from urllib.parse import parse_qs, urlparse

import pytest
from starlette.requests import Request

from logic import auth, oidc


def _request(query="code=c&state=s", cookies=None, host="omnigrid.example.com"):
    headers = [(b"host", host.encode())]
    if cookies:
        headers.append((b"cookie", "; ".join(f"{k}={v}" for k, v in cookies.items()).encode()))
    return Request({
        "type": "http", "method": "GET", "path": "/api/oidc/unifiedsso/callback",
        "query_string": query.encode(), "headers": headers, "scheme": "https",
        "server": (host, 443), "root_path": "",
    })


@pytest.fixture
def env(monkeypatch):
    """A configured provider, no rate limiting, and a switch for 'signed in'."""
    state = {"failures": 0, "signed_in": False}
    monkeypatch.setattr(oidc, "is_configured", lambda pid=None: True)
    monkeypatch.setattr(oidc, "_pget", lambda p, name, default=None: {
        "issuer_url": "https://auth.example.com/oidc", "client_id": "cid",
        "client_secret": "sec"}.get(name, default))
    monkeypatch.setattr(auth, "_client_ip", lambda r: "10.0.0.1")
    monkeypatch.setattr(auth, "rate_limit_check", lambda ip: None)
    monkeypatch.setattr(auth, "rate_limit_record_failure",
                        lambda ip: state.__setitem__("failures", state["failures"] + 1))
    monkeypatch.setattr(oidc, "db_conn", lambda: contextlib.nullcontext(None))
    monkeypatch.setattr(auth, "parse_session_cookie", lambda v: "tok")
    monkeypatch.setattr(auth, "get_active_session",
                        lambda c, t: {"token_id": t} if state["signed_in"] else None)
    return state


def _run(req):
    return asyncio.run(oidc.callback(req, provider_id="unifiedsso"))


def _clears_flow_cookie(resp):
    return any(v.startswith(f"{oidc.FLOW_COOKIE}=;") and "Max-Age=0" in v
               for k, v in resp.headers.items() if k == "set-cookie")


def test_a_reloaded_callback_while_signed_in_goes_to_the_app(env):
    env["signed_in"] = True
    resp = _run(_request(cookies={auth.COOKIE_NAME: "x"}))
    assert resp.status_code == 302 and resp.headers["location"] == "/"
    assert _clears_flow_cookie(resp)
    assert env["failures"] == 0


def test_a_reloaded_callback_without_a_session_goes_to_sign_in(env):
    resp = _run(_request())
    loc = urlparse(resp.headers["location"])
    q = parse_qs(loc.query)
    assert resp.status_code == 302 and loc.path == "/login"
    assert q["sso_error"] == ["flow_expired"] and q["sso_provider"] == ["UnifiedSSO"]
    # A missing cookie can't be brute-forced, so it isn't counted.
    assert env["failures"] == 0


def test_a_cookie_for_another_attempt_is_counted_and_sent_to_sign_in(env):
    import time
    cookie = oidc._encode_flow({"state": "other", "nonce": "n", "verifier": "v",
                                "provider": "unifiedsso", "exp": int(time.time()) + 60})
    resp = _run(_request(cookies={oidc.FLOW_COOKIE: cookie}))
    assert parse_qs(urlparse(resp.headers["location"]).query)["sso_error"] == ["flow_expired"]
    assert _clears_flow_cookie(resp)
    assert env["failures"] == 1


def test_the_provider_returning_an_error_is_shown_on_the_sign_in_page(env):
    resp = _run(_request(query="error=access_denied&error_description=User+cancelled&state=s"))
    q = parse_qs(urlparse(resp.headers["location"]).query)
    assert q["sso_error"] == ["provider_denied"]
    assert q["sso_detail"] == ["access_denied: User cancelled"]


def test_a_failure_while_completing_the_flow_is_a_redirect_not_json(env, monkeypatch):
    import time
    cookie = oidc._encode_flow({"state": "s", "nonce": "n", "verifier": "v",
                                "provider": "unifiedsso", "exp": int(time.time()) + 60})

    async def _down(*a, **kw):
        raise ConnectionError("provider unreachable")

    monkeypatch.setattr(oidc, "_fetch_discovery", _down)
    resp = _run(_request(cookies={oidc.FLOW_COOKIE: cookie}))
    q = parse_qs(urlparse(resp.headers["location"]).query)
    assert resp.status_code == 302 and q["sso_error"] == ["callback_failed"]
    assert "ConnectionError" in q["sso_detail"][0]
    assert _clears_flow_cookie(resp)


def test_an_unknown_provider_is_still_a_404():
    with pytest.raises(oidc.HTTPException) as ei:
        _run_unknown()
    assert ei.value.status_code == 404


def _run_unknown():
    return asyncio.run(oidc.callback(_request(), provider_id="nope"))

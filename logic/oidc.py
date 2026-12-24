"""OIDC (OpenID Connect) SSO for OmniGrid.

Authorization-code flow + PKCE (S256). Authentik is the reference IdP
but the implementation is issuer-agnostic — any compliant provider that
advertises ``.well-known/openid-configuration`` and signs id_tokens
with keys reachable via ``jwks_uri`` should work.

Config is UI-managed (DB-backed via :mod:`logic.auth`'s auth-settings
cache). No env-var reads for OIDC — first-time admins configure the
provider from the Settings panel after bootstrap login.

Library choice: ``PyJWT[crypto]`` + ``httpx``. Lighter than authlib and
we already own the discovery + token-exchange httpx calls. PyJWT handles
signature verification against the JWKS; we do issuer / audience /
expiry / nonce checks ourselves.

Flow:
  1. Browser hits /api/oidc/login?next=<path>. Server generates state,
     nonce, PKCE verifier, stores them in a short-lived HTTP-only
     cookie, 302s to the issuer's authorization_endpoint with the PKCE
     challenge.
  2. IdP prompts user, redirects back to /api/oidc/callback?code&state.
  3. Server verifies state + nonce + PKCE against the flow cookie,
     POSTs to token_endpoint with the code + verifier, receives
     id_token + access_token.
  4. Server validates the id_token (signature, issuer, audience, exp,
     nonce), extracts email / preferred_username / groups, calls
     ``auth.auto_provision_authentik()``, mints a normal ``og_session``
     cookie, 302s the browser to the validated ``next`` path.
"""
import asyncio
import base64
import hashlib
import hmac
import json
import re
import secrets
import time
from typing import Optional
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import HTTPException, Request
from fastapi.responses import RedirectResponse

from logic import auth
from logic import errors as _err
from logic import oidc_providers as _providers
from logic.db import db_conn
from logic.writes import run_write

# ----------------------------------------------------------------------------
# Flow cookie (PKCE verifier + state + nonce). The post-login
# redirect target (`next` path) is NOT stored in the cookie — it
# lives in a server-side ``_flow_paths`` dict keyed by ``state``
# (which is a server-generated 24-byte nonce). This keeps the user-
# controllable ``?next=`` value entirely off the request → response
# round-trip path that CodeQL's ``py/url-redirection`` taint tracker
# follows: the cookie is admin-grade signed but CodeQL doesn't model
# HMAC verification as a sanitiser, so previous rounds of fixes
# inside ``_safe_next`` (regex match → m.group(0)) still got
# flagged. The dict lookup at callback breaks the dataflow chain
# because the value came from server storage, not from the request.
# ----------------------------------------------------------------------------
FLOW_COOKIE = "og_oidc_flow"
FLOW_COOKIE_TTL = 300  # 5 minutes — enough for the user to click Approve on
# Authentik's consent screen, short enough to limit the
# blast radius of a stolen in-flight cookie.

# "Came from SSO" hint. Set when an SSO sign-in completes, cleared on an
# explicit sign-out or a local sign-in. It holds only the provider id (no
# identity). When an SSO user's OmniGrid session ends for any reason other than
# signing out (the hard lifetime cap, an admin revoking it), /login sees the
# hint and sends them straight back through their provider — which returns
# without showing a page while they are still signed in there — instead of
# showing OmniGrid's own sign-in form. It outlives OmniGrid's session and the
# provider's own session (UnifiedSSO: 14 days) on purpose; once the provider's
# session is gone the provider shows its sign-in page, which is correct.
SSO_HINT_COOKIE = "og_sso"
SSO_HINT_TTL = 30 * 24 * 3600
# Re-authentication loop guard (the provider's integration guide asks every
# app for one): more than SSO_REAUTH_MAX automatic round trips within
# SSO_REAUTH_WINDOW seconds stops redirecting and shows the sign-in page with
# the reason. The cookie holds "<count>:<first unix ts>".
SSO_REAUTH_COOKIE = "og_sso_reauth"
SSO_REAUTH_MAX = 2
SSO_REAUTH_WINDOW = 30

# state token → validated next-path. Populated at login start (after
# ``_safe_next`` has whitelisted the path); consumed at callback via
# ``.pop()`` so each entry is one-shot. Also pruned opportunistically
# at every login start when the dict grows past a small cap so a
# burst of half-finished flows can't accumulate forever.
_flow_paths: dict[str, tuple[str, float]] = {}
_FLOW_PATHS_MAX = 256  # opportunistic cap; cleanup walks this on overflow.


def _flow_paths_remember(state: str, path: str) -> None:
    """Stash a server-validated next-path under the server-generated
    state token. Idempotent + bounded — opportunistically prunes
    expired entries when the dict crosses ``_FLOW_PATHS_MAX``.
    """
    now = time.time()
    if len(_flow_paths) >= _FLOW_PATHS_MAX:
        cutoff = now - FLOW_COOKIE_TTL
        for k in [k for k, (_, ts) in _flow_paths.items() if ts < cutoff]:
            _flow_paths.pop(k, None)
    _flow_paths[state] = (path, now)


def _flow_paths_consume(state: str) -> str:
    """Pop the stored path for ``state`` and return it. Falls back to
    ``"/"`` if the entry is missing or expired. Returns a literal
    constant on every reject path so the value passed downstream to
    ``RedirectResponse(url=...)`` is either a server-stashed path
    (already vetted by ``_safe_next`` at login start) or a literal.
    Re-validates through ``_safe_next`` defensively in case the dict
    is ever populated by something other than the login route.
    """
    entry = _flow_paths.pop(state, None)
    if not entry:
        return "/"
    path, ts = entry
    if time.time() - ts > FLOW_COOKIE_TTL:
        return "/"
    return _safe_next(path)


# Discovery + JWKS caches. Keyed by issuer URL so a config change to a new
# issuer invalidates naturally. Swap in LRU if we ever serve multiple IdPs.
_discovery_cache: dict[str, tuple[dict, float]] = {}  # issuer -> (doc, expires_at)
_jwks_cache: dict[str, tuple[dict, float]] = {}  # issuer -> (jwks, expires_at)

DISCOVERY_TTL = 3600  # 1 hour — long enough to avoid hammering the IdP, short
# enough that an endpoint URL change propagates the same
# day. Admins who need instant refresh should click the
# "Test connection" button which calls invalidate_cache().
JWKS_TTL = 3600  # Same rationale. Unknown `kid` on a token forces a refresh
# mid-flow, so key rotation takes effect immediately
# without waiting out the TTL.

# Asymmetric signing algorithms allowed for id_token verification
# . Listed in the OIDC core spec as the set providers may use
# for id_tokens. Symmetric algorithms (HS256/HS384/HS512) are NOT in
# this set: they'd require the operator to share the client_secret as
# the verification key, and the spec prefers asymmetric so the JWKS
# remains the public source of truth. ``alg=none`` is never on the
# whitelist — even if PyJWT regresses, ``_validate_id_token`` rejects
# the token before reaching ``jwt.decode``.
_ALLOWED_ID_TOKEN_ALGORITHMS = frozenset({
    "RS256", "RS384", "RS512",
    "ES256", "ES384", "ES512",
    "PS256", "PS384", "PS512",
    "EdDSA",
})


def invalidate_cache() -> None:
    """Drop both the discovery and JWKS caches — call from POST /api/settings
    when OIDC keys change so the next flow picks up the new values."""
    _discovery_cache.clear()
    _jwks_cache.clear()


# ----------------------------------------------------------------------------
# Settings accessor — thin wrapper so callers don't have to thread a conn.
# ----------------------------------------------------------------------------
def _settings() -> dict:
    """Load the auth settings dict (opens its own DB connection)."""
    with db_conn() as c:
        return auth.get_auth_settings(c)


def _pget(provider, name: str, default=None):
    """Read a provider's namespaced setting by leaf ``name`` from the auth
    settings dict (e.g. ``issuer_url`` → ``oidc_issuer_url`` for Authentik,
    ``oidc_unifiedsso_issuer_url`` for UnifiedSSO)."""
    return _settings().get(_providers.setting_key(provider, name), default)


def _pget_str(provider, name: str, default: str = "") -> str:
    """Read a provider's STRING setting by leaf ``name``.

    `_pget` is untyped by necessity (the settings dict holds mixed
    types), so its value cannot be handed to a `str` parameter without
    a checker complaining. Every string-valued provider setting goes
    through here instead. A missing setting reads as the empty string,
    which fails the same way the previous None did — `is_configured()`
    gates these paths before either value is used.
    """
    v = _pget(provider, name, default)
    return v if isinstance(v, str) else (default if v is None else str(v))


def _verify_tls(provider) -> bool:
    """True when OmniGrid should verify this provider's issuer TLS cert (DB-backed
    per provider; defaults on so a public issuer isn't silently downgraded).
    Homelab installs behind an internal CA flip it off in the provider's panel."""
    return bool(_pget(provider, "verify_tls", True))


def _http_timeout_seconds() -> float:
    """Resolve the outbound HTTP wall-clock for every oidc.py call site.

    Per-use read of the ``tuning_oidc_http_timeout_seconds`` TUNABLE so
    a Save in Admin → Authentik OIDC takes effect on the next call
    without restart. Defensive fallback to legacy 15s on tunable-
    resolver failure — keeps OIDC working if the tuning module is
    misconfigured rather than blocking auth entirely.
    """
    try:
        from logic.tuning import Tunable, tuning_int as _tuning_int
        return float(_tuning_int(Tunable.OIDC_HTTP_TIMEOUT_SECONDS))
    except (ImportError, AttributeError, KeyError, TypeError, ValueError):
        return 15.0


def is_configured(provider_id: str = _providers.DEFAULT_PROVIDER_ID) -> bool:
    """True when the given provider is enabled AND its three mandatory values
    are set. The login button / SSO routes gate on this — a half-configured
    provider should 503 rather than blow up mid-flow with a cryptic error.
    An unknown provider id is treated as not-configured.
    """
    p = _providers.get(provider_id)
    if p is None:
        return False
    if not _pget(p, "enabled"):
        return False
    return bool(_pget(p, "issuer_url")) and bool(_pget(p, "client_id")) \
        and bool(_pget(p, "client_secret"))


# ----------------------------------------------------------------------------
# Discovery / JWKS fetching
# ----------------------------------------------------------------------------
async def _fetch_discovery(issuer: str, verify_tls: bool = True) -> dict:
    """GET ``{issuer}/.well-known/openid-configuration``. Cached per-issuer.

    Returns the full discovery document — callers pick out the endpoints
    they need (authorization_endpoint, token_endpoint, jwks_uri).
    ``verify_tls`` is the calling provider's TLS-verify setting.
    """
    now = time.time()
    cached = _discovery_cache.get(issuer)
    if cached and cached[1] > now:
        return cached[0]
    url = issuer.rstrip("/") + "/.well-known/openid-configuration"
    async with httpx.AsyncClient(timeout=_http_timeout_seconds(), verify=verify_tls) as client:
        r = await client.get(url)
        if r.status_code != 200:
            # Log before raising so a discovery failure (e.g. an upstream 502
            # from the IdP's proxy) shows in Admin → Logs — otherwise the
            # HTTPException surfaces only in the HTTP response, never the log.
            lvl = "error"
            print(f"[oidc] {lvl} discovery HTTP {r.status_code} from {url} "
                  f"— body {r.text[:200]!r}")
            raise HTTPException(
                status_code=502,
                detail=f"OIDC discovery failed: HTTP {r.status_code} from {url}",
            )
        doc = r.json()
    _discovery_cache[issuer] = (doc, now + DISCOVERY_TTL)
    return doc


async def _fetch_jwks(issuer: str, jwks_uri: str, verify_tls: bool = True, force: bool = False) -> dict:
    """Fetch JWKS; cached per-issuer. ``force=True`` bypasses the TTL — used
    when we encounter a `kid` that isn't in the cached set (key rotation).
    ``verify_tls`` is the calling provider's TLS-verify setting.
    """
    now = time.time()
    if not force:
        cached = _jwks_cache.get(issuer)
        if cached and cached[1] > now:
            return cached[0]
    async with httpx.AsyncClient(timeout=_http_timeout_seconds(), verify=verify_tls) as client:
        r = await client.get(jwks_uri)
        if r.status_code != 200:
            lvl = "error"
            print(f"[oidc] {lvl} JWKS HTTP {r.status_code} from {jwks_uri} "
                  f"— body {r.text[:200]!r}")
            raise HTTPException(
                status_code=502,
                detail=f"OIDC JWKS fetch failed: HTTP {r.status_code}",
            )
        jwks = r.json()
    _jwks_cache[issuer] = (jwks, now + JWKS_TTL)
    return jwks


# ----------------------------------------------------------------------------
# "Test connection" helper — pure discovery GET, no side effects.
# ----------------------------------------------------------------------------
async def test_discovery(issuer_url: str, verify_tls: Optional[bool] = None) -> dict:
    """GET the discovery doc and return a compact {ok, status, detail}.

    Called by the admin "Test connection" button in the Settings panel.
    Never raises — returns ok=False with the HTTP status / error for the
    admin to read. Bypasses the cache because the admin clicked Test to
    check the live endpoint.

    ``verify_tls`` overrides the default when supplied — the form sends the
    in-flight checkbox state so an admin can flip "Verify TLS" OFF, paste a
    self-signed issuer, and Test before saving. Default ``None`` verifies TLS
    (safe default); this is a provider-agnostic probe so it doesn't read any
    provider's saved setting.
    """
    if not issuer_url:
        return {"ok": False, "status": 0, "detail": "Issuer URL is empty"}
    # Defence-in-depth on the admin-only OIDC issuer URL. CodeQL
    # py/full-ssrf flags `client.get(url)` below — see
    # ``logic/url_safety.py`` for the threat-model rationale.
    from logic.url_safety import is_safe_http_url as _safe_url
    if not _safe_url(issuer_url):
        return {"ok": False, "status": 0,
                "detail": "Issuer URL must be http:// or https:// with a hostname"}
    url = issuer_url.rstrip("/") + "/.well-known/openid-configuration"
    effective_verify = True if verify_tls is None else bool(verify_tls)
    try:
        async with httpx.AsyncClient(timeout=_http_timeout_seconds(), verify=effective_verify) as client:
            r = await client.get(url)  # lgtm[py/full-ssrf]
        if r.status_code == 200:
            # Basic sanity check: discovery doc must advertise the three
            # endpoints we rely on, otherwise the flow will 500 later.
            # JSONDecodeError gets its own clearer branch — the SPA
            # showed a bare ✗ with no message on a 200-but-HTML
            # response (user pointed at the IdP login page instead of
            # the issuer root); now we tell them why.
            try:
                doc = r.json()
            except (ValueError, json.JSONDecodeError) as je:
                return {
                    "ok": False,
                    "status": 200,
                    "detail": (
                        f"Issuer URL returned HTTP 200 but the body is not JSON "
                        f"({type(je).__name__}). Likely pointing at the IdP "
                        f"login page or app dashboard instead of the issuer "
                        f"root. The OmniGrid backend appends "
                        f"`/.well-known/openid-configuration` automatically — "
                        f"paste just the issuer (e.g. "
                        f"`https://auth.example.com/application/o/<slug>/`)."
                    ),
                }
            required = ("authorization_endpoint", "token_endpoint", "jwks_uri")
            missing = [k for k in required if not doc.get(k)]
            if missing:
                return {
                    "ok": False,
                    "status": 200,
                    "detail": f"Discovery doc missing required keys: {', '.join(missing)}",
                }
            return {"ok": True, "status": 200, "detail": f"OK — issuer: {doc.get('issuer', 'unknown')}"}
        return {"ok": False, "status": r.status_code, "detail": f"HTTP {r.status_code} from {url}"}
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e: # noqa: BLE001
        # httpx ConnectTimeout / ConnectError frequently stringify to an
        # empty string, leaving the SPA with `detail: "ConnectTimeout: "`
        # — same anti-pattern that bit telegram_listener / registry.py
        # before they were patched. Fall back to the class name when
        # str(e) is empty so the user always sees an exception NAME at
        # minimum. Also detect the common DNS-failure pattern and
        # surface a copy-paste-ready remediation hint.
        msg = str(e).strip()
        klass = type(e).__name__
        lower = (msg + " " + klass).lower()
        # DNS resolution failure — matches the libc / asyncio resolver
        # error strings seen on Docker bridge networks.
        if ("name or service not known" in lower
                or "getaddrinfo failed" in lower
                or "temporary failure in name resolution" in lower
                or "nodename nor servname provided" in lower):
            return {"ok": False, "status": 0, "detail": (
                f"{klass}: DNS resolution failed for {url}. The container's "
                "libc resolver couldn't find this hostname. Use the FQDN "
                "(e.g. `auth.example.com`) instead of a short name, OR add "
                "a Docker `--dns` / compose `extra_hosts:` entry."
            )}
        # TCP connect timeout — host unreachable / firewall dropping
        # packets. node_exporter.py has the same diagnosis text.
        if "connecttimeout" in lower:
            return {"ok": False, "status": 0, "detail": (
                f"{klass}: TCP connect timeout to {url}. The kernel got no "
                "SYN-ACK back — host is offline, port is wrong, or a firewall "
                "is silently dropping packets from the OmniGrid container's "
                "network to this host."
            )}
        # Connection refused — host reachable, port closed.
        if "connectionrefused" in lower or "connection refused" in lower:
            return {"ok": False, "status": 0, "detail": (
                f"{klass}: connection refused at {url}. Host is reachable "
                "but NOTHING is listening on this port — wrong port number, "
                "or the IdP is bound to a different address."
            )}
        # Catch-all: include both class name AND msg when msg is
        # populated; fall back to class name alone when msg is empty.
        return {"ok": False, "status": 0,
                "detail": f"{klass}: {msg}" if msg else klass}


# ----------------------------------------------------------------------------
# Flow cookie: HMAC-signed JSON blob. We can't use the normal session
# cookie because the user isn't authenticated yet.
# ----------------------------------------------------------------------------
def _sign_flow(payload: str) -> str:
    """HMAC-SHA256 sign a flow-state payload with ``SESSION_SECRET`` (base64url,
    padding stripped)."""
    sig = hmac.new(auth.SESSION_SECRET, payload.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(sig).rstrip(b"=").decode("ascii")


def _encode_flow(data: dict) -> str:
    """Serialise + sign the OIDC flow-state dict into a ``<b64>.<sig>`` cookie
    value (carried across the redirect to the IdP and back)."""
    raw = json.dumps(data, separators=(",", ":"))
    b64 = base64.urlsafe_b64encode(raw.encode()).rstrip(b"=").decode("ascii")
    return f"{b64}.{_sign_flow(b64)}"


def _decode_flow(cookie: str) -> Optional[dict]:
    """Verify + decode a signed flow-state cookie; ``None`` on a bad signature /
    malformed value."""
    try:
        b64, sig = cookie.split(".", 1)
    except ValueError:
        return None
    if not hmac.compare_digest(sig, _sign_flow(b64)):
        return None
    pad = "=" * (-len(b64) % 4)
    try:
        raw = base64.urlsafe_b64decode(b64 + pad)
        data = json.loads(raw.decode())
    except (ValueError, json.JSONDecodeError):
        return None
    # Enforce TTL server-side too — cookies with expired TTLs shouldn't
    # survive a slow network hop that prevents the browser from clearing.
    if data.get("exp", 0) < int(time.time()):
        return None
    return data


# ----------------------------------------------------------------------------
# PKCE helpers (S256)
# ----------------------------------------------------------------------------
def _pkce_pair() -> tuple[str, str]:
    """Return (verifier, challenge). verifier is 43-128 url-safe chars,
    challenge is base64url-nopad of SHA-256(verifier)."""
    # 64 bytes → 86 chars url-safe; well within the 43-128 RFC range.
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(64)).rstrip(b"=").decode("ascii")
    challenge = base64.urlsafe_b64encode(
        hashlib.sha256(verifier.encode("ascii")).digest()
    ).rstrip(b"=").decode("ascii")
    return verifier, challenge


# ----------------------------------------------------------------------------
# `next` validation — open-redirect defense.
# ----------------------------------------------------------------------------
_SAFE_NEXT_PATH_RE = re.compile(r"/[A-Za-z0-9/_.~%?#&=:@!$'()*+,;\[\]\-]*")
_SAFE_NEXT_FALLBACK = "/"


def _safe_next(value: Optional[str]) -> str:
    """Return a same-origin relative path or ``/``.

    Three-stage validation chosen to satisfy CodeQL's
    ``py/url-redirection`` taint tracker (regex-allow-list-then-take-
    Match.group is the contract it recognises; previous attempts
    using `re.match` + return value verbatim were still flagged):

      1. Reject obvious off-site forms by prefix (no leading slash,
         protocol-relative ``//``, Windows-style ``/`` followed by a
         backslash, or any backslash anywhere — some user-agents
         normalise backslashes to forward slashes mid-flight, which
         can re-introduce a ``//attacker.example`` netloc after a
         pure prefix check has already passed).
      2. ``re.fullmatch`` the value against an allow-list of RFC 3986
         path / query / fragment characters. Anything outside that set
         — including a smuggled second-segment netloc like
         ``/foo/../@evil.example`` — fails closed.
      3. Return ``m.group(0)`` rather than the original ``value``, so
         the returned string flows from a Match object instead of the
         raw user input. This is the canonical CodeQL sanitiser
         pattern and matches the JS-side ``login.js:nextPath()`` fix.

    Defensive fallback constant ``_SAFE_NEXT_FALLBACK`` (``"/"``) is
    used for every reject path so the return values are either a
    Match-derived substring or a literal — never the raw input.
    """
    if not value:
        return _SAFE_NEXT_FALLBACK
    if not value.startswith("/"):
        return _SAFE_NEXT_FALLBACK
    if value.startswith("//") or value.startswith("/\\"):
        return _SAFE_NEXT_FALLBACK
    if "\\" in value:
        return _SAFE_NEXT_FALLBACK
    m = _SAFE_NEXT_PATH_RE.fullmatch(value)
    if m is None:
        return _SAFE_NEXT_FALLBACK
    return m.group()


# ----------------------------------------------------------------------------
# Route bodies — wired up in main.py.
# ----------------------------------------------------------------------------
def _sso_login_error_redirect(request: Request, provider, code: str, reason: str = "") -> RedirectResponse:
    """Redirect the browser back to ``/login`` with a readable SSO error instead
    of raising a bare 502 — which a fronting proxy (Cloudflare / NPM) masks into
    an opaque "Bad gateway" page with no clue what failed. The login page renders
    an i18n message keyed on ``sso_error`` plus the short, sanitised ``sso_detail``
    (the full reason is already in the ``[oidc]`` logs).

    ``code`` is a stable slug the login page maps to an i18n string
    (``provider_unreachable`` / ``provider_misconfigured`` / ``not_configured``).
    """
    safe_next = _safe_next(request.query_params.get("next"))
    # Sanitise the reason to a short printable token so nothing weird lands in
    # the query string or the rendered page (login.js renders via textContent).
    short = "".join(ch for ch in (reason or "") if ch.isprintable())[:160].strip()
    params = {"sso_error": code, "sso_provider": provider.label}
    if safe_next and safe_next != "/":
        params["next"] = safe_next
    if short:
        params["sso_detail"] = short
    return RedirectResponse(url=f"/login?{urlencode(params)}", status_code=302)


async def login(request: Request, provider_id: str = _providers.DEFAULT_PROVIDER_ID):
    """Start the OIDC flow. Generates state/nonce/PKCE, stashes them in a
    flow cookie, 302s to the IdP's authorization_endpoint.

    On a login-START failure (provider unreachable / misconfigured / not
    configured) we redirect back to ``/login`` with a readable message rather
    than returning a 502 the fronting proxy would mask — see
    :func:`_sso_login_error_redirect`.
    """
    provider = _providers.get(provider_id)
    if provider is None:
        raise HTTPException(status_code=404, detail=f"Unknown OIDC provider {provider_id!r}")
    if not is_configured(provider.id):
        return _sso_login_error_redirect(request, provider, "not_configured")
    issuer = _pget_str(provider, "issuer_url")
    client_id = _pget_str(provider, "client_id")
    configured_redirect = (_pget(provider, "redirect_uri") or "").strip()
    redirect_uri = _effective_redirect_uri(request, provider)
    scopes = _pget(provider, "scopes") or provider.default_scopes

    # Diagnostic log — prints to docker service logs so we can see
    # EXACTLY what redirect_uri we're sending to the IdP and whether it
    # came from the DB override or the request-origin auto-compute.
    # Paste this into the IdP's Redirect URIs allowlist byte-for-byte
    # if they don't match.
    source = "DB override" if configured_redirect else "auto-computed from request origin"
    host_hdr = request.headers.get("host") or "(no host)"
    fwd_host = request.headers.get("x-forwarded-host") or "(none)"
    fwd_proto = request.headers.get("x-forwarded-proto") or "(none)"
    print(
        f"[oidc] /login provider={provider.id} redirect_uri={redirect_uri!r} source={source} "
        f"host={host_hdr!r} x-forwarded-host={fwd_host!r} x-forwarded-proto={fwd_proto!r}"
    )

    try:
        doc = await _fetch_discovery(issuer, _verify_tls(provider))
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except HTTPException as he:
        # Discovery returned a non-200 (already logged in _fetch_discovery).
        # Redirect back to /login with a readable reason instead of bubbling a
        # 502 the fronting proxy would turn into an opaque Bad-gateway page.
        return _sso_login_error_redirect(request, provider, "provider_unreachable", str(he.detail))
    except Exception as e: # noqa: BLE001
        # Network-level failure (connect timeout / DNS / TLS / connection
        # reset) reaching the issuer — log it so the operator sees WHY the
        # login failed, then redirect back to /login with the reason.
        print(f"[oidc] error discovery fetch to {issuer!r} failed for provider "
              f"{provider.id}: {type(e).__name__}: {e}")
        return _sso_login_error_redirect(request, provider, "provider_unreachable", f"{type(e).__name__}: {e}")

    auth_ep = doc.get("authorization_endpoint")
    if not auth_ep:
        print(f"[oidc] error discovery for provider {provider.id} has no "
              f"authorization_endpoint (issuer={issuer!r})")
        return _sso_login_error_redirect(request, provider, "provider_misconfigured",
                                         "discovery has no authorization_endpoint")
    # Log the resolved authorization endpoint we're about to 302 the browser
    # to. If the browser then shows the IdP's own "502 Bad gateway" page, this
    # is the exact URL to reproduce against — the redirect leaves OmniGrid so
    # a provider-side failure there can't otherwise appear in these logs.
    print(f"[oidc] /login provider={provider.id} authorization_endpoint={auth_ep!r}")

    state = secrets.token_urlsafe(24)
    nonce = secrets.token_urlsafe(24)
    verifier, challenge = _pkce_pair()
    # `next` path is stashed server-side under the state token —
    # never round-trips through the cookie / browser. The callback
    # consumes it via `_flow_paths_consume(state)` after verifying
    # state matches the cookie. Keeps the post-login redirect target
    # off the request → response path that CodeQL's url-redirection
    # taint tracker walks. Defensive `_safe_next` validates the raw
    # `?next=` value before stashing.
    _flow_paths_remember(state, _safe_next(request.query_params.get("next")))

    flow = {
        "state": state,
        "nonce": nonce,
        "verifier": verifier,
        "provider": provider.id,
        "exp": int(time.time()) + FLOW_COOKIE_TTL,
    }
    params = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": scopes,
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    resp = RedirectResponse(url=f"{auth_ep}?{urlencode(params)}", status_code=302)
    resp.set_cookie(
        key=FLOW_COOKIE,
        value=_encode_flow(flow),
        max_age=FLOW_COOKIE_TTL,
        httponly=True,
        secure=_is_https(request),
        # `samesite` defaults to "lax" — the IdP redirect back carries the cookie
        path="/api/oidc/",  # scoped to the callback path — no other route needs it
    )
    return resp


def _flow_clear_cookie_header(request: Request) -> str:
    """Set-Cookie value that expires the flow cookie."""
    return (f"{FLOW_COOKIE}=; Path=/api/oidc/; Max-Age=0; HttpOnly; SameSite=Lax"
            + ("; Secure" if _is_https(request) else ""))


def _has_live_session(request: Request) -> bool:
    """True when the browser carries an OmniGrid session that is still active."""
    raw = request.cookies.get(auth.COOKIE_NAME)
    token_id = auth.parse_session_cookie(raw) if raw else None
    if not token_id:
        return False
    with db_conn() as c:
        return auth.get_active_session(c, token_id) is not None


def _stale_callback(request: Request, provider, reason: str, ip: str, *,
                    count_failure: bool) -> RedirectResponse:
    """Answer a callback that does not belong to a sign-in this browser has in
    progress: the flow cookie is gone, unreadable, or for another attempt.

    The usual cause is harmless — the callback URL loaded a second time (a
    refresh, back / forward, a restored tab, a second tab finishing first)
    after the one-shot flow cookie was spent. A browser that is already signed
    in goes to the app; one that is not goes to the sign-in page with a message
    saying to start again. Never a bare JSON error page.
    """
    signed_in = _has_live_session(request)
    print(f"[oidc] warning callback for provider {provider.id} ignored: {reason} "
          f"(host={request.url.hostname!r}, "
          f"{'already signed in — sending to the app' if signed_in else 'no session — back to sign-in'})")
    if signed_in:
        resp = RedirectResponse(url="/", status_code=302)
    else:
        if count_failure:
            auth.rate_limit_record_failure(ip)
        resp = RedirectResponse(
            url="/login?" + urlencode({"sso_error": "flow_expired", "sso_provider": provider.label}),
            status_code=302,
        )
    resp.headers.append("Set-Cookie", _flow_clear_cookie_header(request))
    return resp


async def callback(request: Request, provider_id: str = _providers.DEFAULT_PROVIDER_ID):
    """Complete the OIDC flow and mint an og_session cookie.

    The browser lands here from the provider, so a failure must come back as a
    page the person can act on, not a JSON body: every refusal raised while
    completing the flow is turned into a redirect to ``/login`` carrying a
    readable reason (the full detail is in the ``[oidc]`` logs).
    """
    provider = _providers.get(provider_id)
    if provider is None:
        raise HTTPException(status_code=404, detail=f"Unknown OIDC provider {provider_id!r}")
    try:
        return await _complete_callback(request, provider)
    except HTTPException as he:
        print(f"[oidc] error callback for provider {provider.id} failed: "
              f"HTTP {he.status_code} {he.detail}")
        resp = _sso_login_error_redirect(request, provider, "callback_failed", str(he.detail))
        resp.headers.append("Set-Cookie", _flow_clear_cookie_header(request))
        return resp
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001 — e.g. the provider unreachable mid-flow
        print(f"[oidc] error callback for provider {provider.id} failed: "
              f"{type(e).__name__}: {e}")
        resp = _sso_login_error_redirect(request, provider, "callback_failed",
                                         f"{type(e).__name__}: {e}")
        resp.headers.append("Set-Cookie", _flow_clear_cookie_header(request))
        return resp


async def _complete_callback(request: Request, provider):
    """Body of :func:`callback`: verify the flow, exchange the code, sign in."""
    if not is_configured(provider.id):
        return _sso_login_error_redirect(request, provider, "not_configured")

    # The provider sent the browser back with an error instead of a code —
    # the user cancelled, or the provider refused the request.
    idp_error = request.query_params.get("error")
    if idp_error:
        desc = request.query_params.get("error_description") or ""
        print(f"[oidc] warning provider {provider.id} returned error={idp_error!r} "
              f"description={desc!r}")
        resp = _sso_login_error_redirect(request, provider, "provider_denied",
                                         f"{idp_error}: {desc}" if desc else idp_error)
        resp.headers.append("Set-Cookie", _flow_clear_cookie_header(request))
        return resp

    # Rate-limit per IP the same way /api/local-auth/login does. Stops a
    # runaway loop from hammering the token endpoint on misconfigured
    # deploys, and makes bruteforcing the state/nonce pair pointless.
    # noinspection PyProtectedMember
    ip = auth._client_ip(request)
    auth.rate_limit_check(ip)

    # Pre-built Set-Cookie header that expires the flow cookie on every
    # error path. Pre-fix only the success branch ran
    # `delete_cookie`; failure paths (state mismatch, token-exchange
    # 401, id_token validation error, missing email claim) left a
    # dangling 5-min cookie that could confuse a subsequent flow if the
    # operator clicked through Authentik again before the TTL expired.
    # Passing this via `HTTPException(headers=...)` makes FastAPI's
    # default exception handler emit the Set-Cookie alongside the 4xx
    # response, so every error path now clears the cookie just like the
    # success path does.
    _flow_clear_headers = {"Set-Cookie": _flow_clear_cookie_header(request)}

    # A callback with no flow cookie, an unreadable one, or one for a
    # different attempt does not belong to a sign-in in progress here. A
    # missing cookie is the common, harmless case (the callback URL loaded a
    # second time after the one-shot cookie was spent) and cannot be
    # brute-forced, so it does not count against the rate limit; a cookie
    # that IS present but doesn't match still does.
    flow_cookie = request.cookies.get(FLOW_COOKIE)
    if not flow_cookie:
        return _stale_callback(request, provider, "no flow cookie (already used, expired, "
                               "or the sign-in started on another hostname)", ip,
                               count_failure=False)
    flow = _decode_flow(flow_cookie)
    if not flow:
        return _stale_callback(request, provider, "flow cookie unreadable or expired", ip,
                               count_failure=True)

    code = request.query_params.get("code")
    state = request.query_params.get("state")
    if not code or not state:
        return _stale_callback(request, provider, "no code/state in the callback", ip,
                               count_failure=True)
    if not hmac.compare_digest(state, flow["state"]):
        return _stale_callback(request, provider, "state belongs to a different sign-in attempt",
                               ip, count_failure=True)
    # Defence-in-depth: the flow cookie records which provider started the
    # flow; it must match the callback route's provider so a cookie minted
    # for provider A can't be replayed against provider B's callback.
    if flow.get("provider", _providers.DEFAULT_PROVIDER_ID) != provider.id:
        return _stale_callback(request, provider,
                               f"flow was started for provider {flow.get('provider')!r}",
                               ip, count_failure=True)

    issuer = _pget_str(provider, "issuer_url")
    client_id = _pget_str(provider, "client_id")
    client_secret = _pget(provider, "client_secret")
    redirect_uri = _effective_redirect_uri(request, provider)
    verify_tls = _verify_tls(provider)

    doc = await _fetch_discovery(issuer, verify_tls)
    _token_ep_raw = doc.get("token_endpoint")
    _jwks_uri_raw = doc.get("jwks_uri")
    if not isinstance(_token_ep_raw, str) or not isinstance(_jwks_uri_raw, str):
        raise HTTPException(
            status_code=502,
            detail="OIDC discovery missing token_endpoint / jwks_uri",
            headers=_flow_clear_headers,
        )
    token_ep: str = _token_ep_raw
    jwks_uri: str = _jwks_uri_raw

    # Token exchange. Providers accept client credentials in either the
    # Authorization header or the body; we use the body for clarity.
    try:
        async with httpx.AsyncClient(timeout=_http_timeout_seconds(), verify=verify_tls) as client:
            token_resp = await client.post(
                token_ep,
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": redirect_uri,
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code_verifier": flow["verifier"],
                },
                headers={"Accept": "application/json"},
            )
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e: # noqa: BLE001
        # Network-level failure reaching the token endpoint (connect timeout,
        # connection reset, TLS error) — log it so it shows in Admin → Logs
        # instead of surfacing only as a bare 500.
        auth.rate_limit_record_failure(ip)
        print(f"[oidc] error token exchange to {token_ep!r} failed for provider "
              f"{provider.id}: {type(e).__name__}: {e}")
        raise HTTPException(
            status_code=502,
            detail=f"OIDC token exchange error: {type(e).__name__}: {e}",
            headers=_flow_clear_headers,
        )
    if token_resp.status_code != 200:
        auth.rate_limit_record_failure(ip)
        # Log the token-exchange failure — this is a server-side call OmniGrid
        # makes, so an upstream 502 / 5xx here belongs in Admin → Logs (5xx =
        # infra/error; 4xx = usually a config issue like a redirect_uri or
        # client_secret mismatch = warning).
        lvl = "error"
        print(f"[oidc] {lvl} token exchange HTTP {token_resp.status_code} for "
              f"provider {provider.id} at {token_ep!r} — body {token_resp.text[:200]!r}")
        raise HTTPException(
            status_code=401,
            detail=f"OIDC token exchange failed: HTTP {token_resp.status_code} — {token_resp.text[:300]}",
            headers=_flow_clear_headers,
        )
    tok = token_resp.json()
    id_token = tok.get("id_token")
    if not id_token:
        auth.rate_limit_record_failure(ip)
        print(f"[oidc] error token response for provider {provider.id} missing "
              f"id_token (keys={list(tok.keys())})")
        raise HTTPException(
            status_code=502, detail="OIDC token response missing id_token",
            headers=_flow_clear_headers,
        )

    # --- Validate id_token -------------------------------------------------
    # Per RFC 8414 / OIDC Core, the `iss` claim MUST EXACTLY match the
    # value the discovery doc advertises — byte-for-byte, trailing slash
    # included. Do NOT strip anything from it; whatever the IdP publishes
    # in `openid-configuration.issuer` is what the id_token will carry.
    # Fall back to the admin-typed URL only if the doc is non-compliant.
    _iss_raw = doc.get("issuer")
    expected_iss: str = _iss_raw if isinstance(_iss_raw, str) and _iss_raw else issuer
    try:
        claims = await _validate_id_token(
            id_token, issuer=issuer, jwks_uri=jwks_uri,
            expected_iss=expected_iss, verify_tls=verify_tls,
            client_id=client_id, expected_nonce=flow["nonce"],
        )
    except jwt.InvalidIssuerError:
        # Dig out the actual iss in the token so the operator can spot
        # trailing-slash / host mismatches without reaching for jwt.io.
        # route through the errors catalog so Apprise +
        # UI tone come from the structured code instead of raw PyJWT
        # text.
        try:
            actual = jwt.decode(id_token, options={"verify_signature": False}).get("iss", "?")
        except (jwt.PyJWTError, ValueError, TypeError):
            actual = "?"
        auth.rate_limit_record_failure(ip)
        print(f"[oidc] error id_token issuer mismatch for provider {provider.id} "
              f"— expected {expected_iss!r}, got {actual!r}")
        raise HTTPException(
            status_code=401,
            detail=(f"[{_err.AUTH_OIDC_ISSUER_INVALID}] "
                    f"{_err.message_for(_err.AUTH_OIDC_ISSUER_INVALID)} "
                    f"Expected {expected_iss!r}, got {actual!r}."),
            headers=_flow_clear_headers,
        )
    except jwt.PyJWTError as e:
        auth.rate_limit_record_failure(ip)
        print(f"[oidc] error id_token validation failed for provider "
              f"{provider.id}: {type(e).__name__}: {e}")
        # Pattern-match on PyJWT's exception class to pick the most
        # specific code; falls back to the generic "validation failed"
        # bucket. .
        e_type = type(e).__name__
        e_msg = str(e)
        if e_type == "InvalidSignatureError":
            code = _err.AUTH_OIDC_SIGNATURE_INVALID
        elif e_type == "InvalidAudienceError":
            code = _err.AUTH_OIDC_AUDIENCE_MISMATCH
        elif e_type in ("ExpiredSignatureError", "ImmatureSignatureError"):
            code = _err.AUTH_OIDC_TOKEN_EXPIRED
        elif "nonce mismatch" in e_msg.lower():
            code = _err.AUTH_OIDC_NONCE_MISMATCH
        else:
            code = _err.AUTH_OIDC_TOKEN_VALIDATION_FAILED
        raise HTTPException(
            status_code=401,
            detail=f"[{code}] {_err.message_for(code)} ({e_msg})",
            headers=_flow_clear_headers,
        )

    email = (claims.get("email") or "").strip().lower()
    if not email:
        auth.rate_limit_record_failure(ip)
        raise HTTPException(
            status_code=400,
            detail="id_token missing 'email' claim — ensure the 'email' scope is granted",
            headers=_flow_clear_headers,
        )
    username = (claims.get("preferred_username") or claims.get("nickname") or email).strip()

    # Clear the rate-limit bucket only on fully-successful validation.
    auth.rate_limit_clear(ip)

    # --- Provision user + mint session ------------------------------------
    # `auto_provision_oidc` decides admin/readonly from the id_token claims
    # per this provider's admin mode (group membership for Authentik, the
    # `role` claim for UnifiedSSO) and keys the user by auth_source=provider.id.

    def _store():
        """The database part, run in a worker thread."""
        with db_conn() as c:
            _u = auth.auto_provision_oidc(c, provider, email, username, claims)
            if _u.disabled:
                raise HTTPException(
                    status_code=403, detail="Account disabled",
                    headers=_flow_clear_headers,
                )
            auth.touch_last_login(c, _u.id)
            _cookie_value, _expires_at = auth.create_session(
                c, _u.id, ip, request.headers.get("user-agent"),
                auth_method="oidc",
                sso_provider=provider.id,
                id_token=str(id_token),
            )
            # Audit-trail row — first-class forensic record of the
            # SSO sign-in. The Apprise `user_login` notification below
            # is a SEPARATE side-channel; the history row is the
            # canonical audit anchor. `oidc_login` op_type distinguishes
            # this from local-auth `user_login` rows so the History tab
            # can filter / report on SSO vs local separately.
            from logic.ops import write_admin_audit as _write_admin_audit
            _write_admin_audit(
                c, "oidc_login",
                target_kind="user", target_name=_u.username, target_id=_u.username,
                actor=_u.username,
                message=f"Signed in via {provider.label} SSO from {ip}",
            )
        return _u, _cookie_value, _expires_at

    u, cookie_value, expires_at = await run_write(_store)

    # Best-effort profile picture — never blocks or fails the sign-in.
    try:
        await _sync_avatar(provider, u.id, claims, str(tok.get("access_token") or ""),
                           doc, verify_tls)
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001
        print(f"[oidc] avatar sync skipped for {u.username}: {type(e).__name__}: {e}")

    # Server-side path retrieval — `state` is the server-generated
    # nonce already verified against the cookie above (line ~446's
    # `hmac.compare_digest(state, flow["state"])`). The path comes
    # from `_flow_paths` (populated at login start, validated by
    # `_safe_next` at stash-time + again on consume) — NOT from the
    # cookie or any other request-derived source. Breaks the dataflow
    # chain CodeQL's `py/url-redirection` walks: previous rounds
    # stored the path INSIDE the flow cookie, which CodeQL still saw
    # as request-derived even after HMAC verification (the analyser
    # doesn't model HMAC as a sanitiser).
    next_path = _flow_paths_consume(state)
    resp = RedirectResponse(url=next_path, status_code=302)
    auth.set_session_cookie(resp, cookie_value, expires_at, request)
    auth.set_csrf_cookie(resp, auth.generate_csrf_token(), expires_at, request)
    # Clear the flow cookie — one-shot.
    resp.delete_cookie(FLOW_COOKIE, path="/api/oidc/")
    set_sso_hint(resp, provider.id, request)
    # A completed round trip ends any re-authentication streak.
    resp.delete_cookie(SSO_REAUTH_COOKIE, path="/")
    # Security event — opt-in via Admin → Notifications. Fire-and-forget;
    # never let a notify exception break the redirect.
    try:
        from logic.ops import notify as _notify
        await _notify(
            f"🔓 {u.username} signed in",
            f"via {provider.label} SSO from {ip}",
            event="user_login",
            actor_username=u.username,
        )
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as _e: # noqa: BLE001
        print(f"[notify] user_login (oidc) failed: {_e}")
    return resp


async def _validate_id_token(
    id_token: str, *, issuer: str, jwks_uri: str,
    expected_iss: Optional[str] = None, verify_tls: bool = True,
    client_id: str, expected_nonce: str,
) -> dict:
    """Verify signature + standard claims. Returns decoded claims on
    success, raises jwt.PyJWTError otherwise.

    ``issuer`` is the configured URL (used as the JWKS cache key).
    ``expected_iss`` is what PyJWT checks the `iss` claim against — the
    discovery doc's `issuer` field, which the provider guarantees will
    match the id_token's `iss` byte-for-byte. Falls back to the raw
    ``issuer`` string if the caller didn't resolve one; never strip a
    trailing slash from it — the spec requires exact equality.

    JWKS is refreshed on unknown `kid` so mid-rotation tokens are
    accepted without waiting out the cache TTL.
    """
    # Peek at the header to find the `kid` without verifying yet.
    header = jwt.get_unverified_header(id_token)
    kid = header.get("kid")
    alg = header.get("alg")
    if not alg:
        raise jwt.InvalidTokenError("id_token missing 'alg' in header")
    # Whitelist asymmetric signing algorithms . The unverified header is
    # attacker-controlled — feeding it straight into PyJWT's
    # ``algorithms=[alg]`` kwarg is fragile: modern PyJWT (>=2.0)
    # refuses ``none`` even when listed, but a regression or pinned
    # pre-2.0 install would silently accept an unsigned token. Reject
    # anything outside the OIDC-spec asymmetric set BEFORE the decode
    # call so the contract holds independent of PyJWT's defaults.
    # Symmetric algorithms (HS256/HS384/HS512) deliberately excluded —
    # OIDC providers MUST sign id_tokens with their JWKS-published
    # asymmetric key, never the operator-side client_secret.
    if alg not in _ALLOWED_ID_TOKEN_ALGORITHMS:
        raise jwt.InvalidTokenError(
            f"id_token uses disallowed alg {alg!r}; expected one of "
            f"{sorted(_ALLOWED_ID_TOKEN_ALGORITHMS)}"
        )

    jwks = await _fetch_jwks(issuer, jwks_uri, verify_tls)
    key = _find_key(jwks, kid)
    if key is None:
        # Key rotation — bypass cache once. Log the refresh so operators
        # can see in Admin → Logs that key rotation actually hit this
        # path; without the line the cache-bypass is invisible
        print(f"[oidc] kid={kid!r} not in cached jwks — bypassing cache to refresh")
        jwks = await _fetch_jwks(issuer, jwks_uri, verify_tls, force=True)
        key = _find_key(jwks, kid)
    if key is None:
        raise jwt.InvalidTokenError(f"No matching JWKS key for kid={kid!r}")

    # Build a public key object PyJWT can verify with.
    public_key = jwt.PyJWK(key).key  # type: ignore[attr-defined]

    claims = jwt.decode(
        id_token,
        key=public_key,
        algorithms=[alg],
        audience=client_id,
        issuer=(expected_iss or issuer),
        options={"require": ["exp", "iat", "iss", "aud"]},
        leeway=30,  # small clock-skew tolerance — tokens usually live 5+ minutes anyway
    )
    # Nonce is not checked by PyJWT — it's an OIDC-specific claim.
    nonce = claims.get("nonce")
    if not nonce or not hmac.compare_digest(str(nonce), expected_nonce):
        raise jwt.InvalidTokenError("Nonce mismatch")
    return claims


def _find_key(jwks: dict, kid: Optional[str]) -> Optional[dict]:
    """Select the JWKS key whose ``kid`` matches; ``None`` when ``kid`` is absent
    or unmatched (rejecting a missing ``kid`` avoids a rotation-downgrade attack
    where a suppressed header forces verification against ``keys[0]``)."""
    # Reject `kid is None`. Pre-fix this returned
    # `keys[0]` blindly, which during a multi-key JWKS rotation lets an
    # attacker who suppresses the `kid` header force verification
    # against whichever key happens to be first in the array — typically
    # the older key. Authentik always emits `kid`, but a future IdP swap
    # or a misconfigured one would silently downgrade key selection.
    # `kid` is OPTIONAL per RFC 7515, but for an OIDC id_token signed by
    # an IdP that publishes a JWKS, requiring it is the conservative
    # choice — every spec-compliant IdP we'd integrate with does emit it.
    if not kid:
        return None
    keys = jwks.get("keys") or []
    for k in keys:
        if k.get("kid") == kid:
            return k
    return None


# ----------------------------------------------------------------------------
# Helpers used by both routes
# ----------------------------------------------------------------------------
def _is_https(request: Request) -> bool:
    """True when the request arrived over HTTPS (honours ``X-Forwarded-Proto``
    from the reverse proxy)."""
    proto = request.headers.get("x-forwarded-proto", "").lower()
    return proto == "https" or request.url.scheme == "https"


def _callback_path(provider) -> str:
    """The callback route path for a provider. The legacy Authentik provider
    keeps the bare ``/api/oidc/callback``; every other provider is namespaced
    under ``/api/oidc/<id>/callback``."""
    if provider.id == _providers.DEFAULT_PROVIDER_ID:
        return "/api/oidc/callback"
    return f"/api/oidc/{provider.id}/callback"


def _default_redirect_uri(request: Request, provider) -> str:
    """Compute a provider's callback URL from the request origin. Only used
    when the admin hasn't pinned one in Settings — pinning is strongly
    recommended because IdPs require redirect URIs to be exact-match
    allowlisted."""
    return f"{_request_origin(request)}{_callback_path(provider)}"


_AVATAR_EXT = {"image/png": "png", "image/jpeg": "jpg", "image/jpg": "jpg",
               "image/gif": "gif", "image/webp": "webp"}
_AVATAR_MAX_BYTES = 1_000_000  # same cap as a self-service upload


async def _sync_avatar(provider, user_id: int, claims: dict, access_token: str,
                       doc: dict, verify_tls: bool) -> None:
    """Fetch the provider's ``picture`` claim into the user's avatar.

    The id_token often omits ``picture`` (Authentik puts it only in the
    userinfo response), so when the id_token has none the userinfo endpoint is
    asked with the access token. The download follows no redirects, takes
    only an http(s) URL, and applies the same type allowlist and 1 MB cap as
    an upload.

    Two policies, by provider:

    * A provider that OWNS the profile (``owns_profile``, e.g. UnifiedSSO)
      is the source of truth: its picture replaces the stored avatar at every
      sign-in, and a sign-in with no picture clears it. Users of such a
      provider can't upload one in OmniGrid (they change it on the
      provider's account page).
    * Any other provider only fills an EMPTY avatar: a picture the user
      uploaded themselves is never overwritten by a sign-in.

    A picture that can't be fetched or used leaves the stored avatar as it
    is — a provider hiccup must not wipe someone's avatar.
    """
    import os  # noqa: PLC0415
    from logic import backups  # noqa: PLC0415
    owns = bool(getattr(provider, "owns_profile", False))
    with db_conn() as c:
        profile = auth.get_user_profile(c, user_id) or {}
    current = str(profile.get("avatar_path") or "")
    if current and not owns:
        return
    pic = str(claims.get("picture") or "").strip()
    async with httpx.AsyncClient(timeout=_http_timeout_seconds(), verify=verify_tls,
                                 follow_redirects=False) as client:
        ui_ep = doc.get("userinfo_endpoint")
        if not pic and access_token and isinstance(ui_ep, str):
            r = await client.get(ui_ep, headers={"Authorization": f"Bearer {access_token}",
                                                 "Accept": "application/json"})
            if r.status_code == 200:
                pic = str((r.json() or {}).get("picture") or "").strip()
        if not pic:
            if owns and current:
                await asyncio.to_thread(_remove_avatar_file, current)

                def _store():
                    """The database part, run in a worker thread."""
                    with db_conn() as _c:
                        auth.set_user_avatar_path(_c, user_id, None)

                await run_write(_store)
                print(f"[oidc] avatar: {provider.label} has no picture for user {user_id} "
                      f"— cleared the stored one")
            else:
                print(f"[oidc] avatar: {provider.id} sent no picture claim "
                      f"(is the 'profile' scope granted?)")
            return
        if not pic.lower().startswith(("http://", "https://")):
            return
        r = await client.get(pic, headers={"Accept": "image/*"})
        ext = _AVATAR_EXT.get(r.headers.get("content-type", "").split(";")[0].strip().lower())
        if r.status_code != 200 or not ext or not r.content or len(r.content) > _AVATAR_MAX_BYTES:
            print(f"[oidc] avatar: {provider.id} picture not usable "
                  f"(HTTP {r.status_code}, type {r.headers.get('content-type')!r}, "
                  f"{len(r.content)} bytes)")
            return
    os.makedirs(backups.AVATAR_DIR, exist_ok=True)
    fname = f"u{user_id}.{ext}"
    if current and current != fname:
        # Picture changed format (e.g. PNG → WebP): drop the old file.
        await asyncio.to_thread(_remove_avatar_file, current)
    await asyncio.to_thread(_write_file, os.path.join(backups.AVATAR_DIR, fname), r.content)

    def _store_2():
        """The database part, run in a worker thread."""
        with db_conn() as _c:
            auth.set_user_avatar_path(_c, user_id, fname)

    await run_write(_store_2)
    print(f"[oidc] avatar: stored {provider.label} picture for user {user_id} ({len(r.content)} bytes)")


def _remove_avatar_file(fname: str) -> None:
    """Delete a stored avatar by its basename. Best-effort; a basename with a
    path separator is refused so a tampered DB value can't reach outside the
    avatars directory."""
    import os  # noqa: PLC0415
    from logic import backups  # noqa: PLC0415
    if not fname or os.path.basename(fname) != fname:
        return
    try:
        os.remove(os.path.join(backups.AVATAR_DIR, fname))
    except FileNotFoundError:
        pass
    except OSError as e:
        print(f"[oidc] avatar: could not remove {fname!r}: {e}")


def managed_profile(auth_source: str) -> Optional[dict]:
    """``{"provider": <label>, "account_url": <url>}`` when ``auth_source``
    names an SSO provider that owns its users' profiles (their email, display
    name and picture are read-only in OmniGrid), else None. ``account_url``
    is ``""`` when the issuer URL isn't set."""
    p = _providers.get(auth_source) if auth_source and auth_source != "local" else None
    if p is None or not p.owns_profile:
        return None
    return {
        "provider": p.label,
        "account_url": _providers.account_url(p, _pget_str(p, "issuer_url")),
    }


# ----------------------------------------------------------------------------
# Session end: back through the provider, never OmniGrid's own sign-in form
# ----------------------------------------------------------------------------
def set_sso_hint(response, provider_id: str, request: Request) -> None:
    """Remember (identity-free) that this browser signs in through
    ``provider_id``. See :data:`SSO_HINT_COOKIE`."""
    response.set_cookie(
        key=SSO_HINT_COOKIE, value=provider_id, max_age=SSO_HINT_TTL,
        httponly=True, secure=_is_https(request), samesite="lax", path="/",
    )


def clear_sso_hint(response) -> None:
    """Forget the SSO hint — on an explicit sign-out or a local sign-in, so the
    next visit shows OmniGrid's own sign-in page instead of bouncing through
    the provider."""
    response.delete_cookie(SSO_HINT_COOKIE, path="/")
    response.delete_cookie(SSO_REAUTH_COOKIE, path="/")


def _reauth_streak(raw: Optional[str], now: int) -> tuple[int, int]:
    """Parse the loop-guard cookie into ``(count, first_ts)`` for the current
    window; a missing, malformed or expired value starts a new window."""
    try:
        count_s, first_s = str(raw or "").split(":", 1)
        count, first = int(count_s), int(first_s)
    except ValueError:
        return 0, now
    if count < 0 or now - first > SSO_REAUTH_WINDOW or first > now:
        return 0, now
    return count, first


def reauth_redirect(request: Request) -> Optional[RedirectResponse]:
    """For ``GET /login``: when this browser last signed in through an SSO
    provider and has no live OmniGrid session, send it straight back through
    that provider (to the page it was on) instead of serving the sign-in form.

    Returns None — serve the form — when there is no hint, the provider is no
    longer configured or not offered on this host, the caller asked for the
    form (``?local=1``), the page is showing an SSO error, the session is
    still live, or the loop guard has tripped (in which case the form shows
    why). The provider returns without showing a page while the user is
    still signed in there; otherwise it shows its own sign-in page.
    """
    q = request.query_params
    if q.get("local") or q.get("sso_error"):
        return None
    hint = (request.cookies.get(SSO_HINT_COOKIE) or "").strip()
    # `get("")` would resolve to the default provider — require a real id.
    provider = _providers.get(hint) if hint else None
    if provider is None or not is_configured(provider.id):
        return None
    if not _providers.host_allowed(_pget(provider, "login_hosts"), _pget(provider, "redirect_uri"),
                                   (request.url.hostname or "").strip().lower()):
        return None
    reason = "no session"
    raw_session = request.cookies.get(auth.COOKIE_NAME)
    if raw_session:
        token_id = auth.parse_session_cookie(raw_session)
        if token_id:
            with db_conn() as c:
                if auth.get_active_session(c, token_id) is not None:
                    return None  # still signed in — the page sends them on
            reason = "session revoked"
        else:
            reason = "session expired"
    next_path = _safe_next(q.get("next"))
    now = int(time.time())
    count, first = _reauth_streak(request.cookies.get(SSO_REAUTH_COOKIE), now)
    if count >= SSO_REAUTH_MAX:
        print(f"[oidc] warning re-authentication via {provider.label} stopped: "
              f"{count} round trips in {now - first}s without a session — showing the sign-in page")
        resp = RedirectResponse(
            url="/login?" + urlencode({"sso_error": "reauth_loop", "sso_provider": provider.label,
                                       "next": next_path}),
            status_code=302,
        )
        resp.delete_cookie(SSO_REAUTH_COOKIE, path="/")
        return resp
    print(f"[oidc] {reason} — re-authenticating via {provider.label} (next={next_path!r})")
    resp = RedirectResponse(
        url=f"{_providers.login_path(provider)}?{urlencode({'next': next_path})}",
        status_code=302,
    )
    resp.set_cookie(
        key=SSO_REAUTH_COOKIE, value=f"{count + 1}:{first}", max_age=SSO_REAUTH_WINDOW,
        httponly=True, secure=_is_https(request), samesite="lax", path="/",
    )
    return resp


async def end_session_url(request: Request, provider_id: str, id_token: Optional[str]) -> str:
    """The provider's RP-initiated-logout URL for a session that signed in
    through ``provider_id``, or ``""`` when the provider shouldn't be (or
    can't be) signed out too: unknown / unconfigured provider, its
    ``end_session`` setting off, or no ``end_session_endpoint`` in discovery.

    Carries ``id_token_hint`` (when the session kept one), ``client_id`` and a
    ``post_logout_redirect_uri`` of OmniGrid's ``/login`` on the host the user
    is on — register that URI with the provider (self-registration does).
    """
    provider = _providers.get(provider_id) if provider_id else None
    if provider is None or not is_configured(provider.id) or not _pget(provider, "end_session"):
        return ""
    try:
        doc = await _fetch_discovery(_pget_str(provider, "issuer_url"), _verify_tls(provider))
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001
        print(f"[oidc] warning sign-out: {provider.label} discovery unavailable, "
              f"ending the OmniGrid session only: {type(e).__name__}: {e}")
        return ""
    ep = doc.get("end_session_endpoint")
    if not isinstance(ep, str) or not ep.lower().startswith(("http://", "https://")):
        return ""
    params = {"client_id": _pget_str(provider, "client_id")}
    # Only ask to come back to a host whose /login is registered as a
    # post-logout URI; otherwise the provider shows its own signed-out page
    # rather than refusing an unregistered URI. For a self-registering
    # provider that means OmniGrid registered (or updated) itself with this
    # release's metadata — a client set up by hand, or registered by an older
    # OmniGrid, doesn't have the URI.
    registered = (not provider.supports_registration
                  or bool(_pget_str(provider, "registration_client_uri")))
    if registered and _request_origin(request) in await asyncio.to_thread(
            known_origins, request, provider, False):
        params["post_logout_redirect_uri"] = post_logout_redirect_uri(request)
    if id_token:
        params["id_token_hint"] = id_token
    sep = "&" if "?" in ep else "?"
    return f"{ep}{sep}{urlencode(params)}"


def post_logout_redirect_uri(request: Request) -> str:
    """Where a provider sends the browser after signing it out: OmniGrid's
    sign-in page on the origin the user is on."""
    return f"{_request_origin(request)}/login"


def _request_origin(request: Request) -> str:
    """``scheme://host[:port]`` the browser used, honouring the reverse
    proxy's forwarded scheme/host (same derivation as the redirect URI)."""
    scheme = "https" if _is_https(request) else "http"
    host = (request.headers.get("x-forwarded-host") or request.headers.get("host")
            or request.url.netloc or "").split(",")[0].strip()
    return f"{scheme}://{host}"


def _write_file(path: str, data: bytes) -> None:
    with open(path, "wb") as f:
        f.write(data)


def _effective_redirect_uri(request: Request, provider) -> str:
    """The callback URL to send for THIS request.

    A pinned redirect URI wins — unless the provider lists explicit
    ``login_hosts`` and the request came in on a different one of them, in
    which case the callback follows the request's own origin so each listed
    domain round-trips to itself (every one must be in the IdP's allowlist).
    """
    from urllib.parse import urlparse
    pinned = (_pget(provider, "redirect_uri") or "").strip()
    if not pinned:
        return _default_redirect_uri(request, provider)
    if _providers.parse_login_hosts(_pget(provider, "login_hosts")):
        host = (request.url.hostname or "").strip().lower()
        if (urlparse(pinned).hostname or "").strip().lower() != host:
            return _default_redirect_uri(request, provider)
    return pinned


def public_redirect_uri(request: Request, provider_id: str = _providers.DEFAULT_PROVIDER_ID) -> str:
    """What to display in the "Redirect URI" field of a provider's Settings
    panel when the admin hasn't pinned one. Computed from the request origin
    so the Copy button writes exactly what IdPs need in their allowlist.
    Falls back to the default provider's path for an unknown id."""
    provider = _providers.get(provider_id) or _providers.require(_providers.DEFAULT_PROVIDER_ID)
    return _default_redirect_uri(request, provider)


# ----------------------------------------------------------------------------
# RFC 7591 Dynamic Client Registration
# ----------------------------------------------------------------------------
async def register_client(provider_id: str, initial_access_token: str, request: Request) -> dict:
    """Register OmniGrid as a client with ``provider_id`` via RFC 7591 dynamic
    client registration, returning the issued ``client_id`` / ``client_secret``.

    The admin pastes an initial-access-token (issued by the IdP admin); OmniGrid
    reads the ``registration_endpoint`` from the provider's discovery doc and
    POSTs :func:`registration_metadata` (callback + post-logout URIs,
    authorization_code grant, client_secret_post auth, the provider's scopes,
    OmniGrid's launch URLs and logo). The route handler persists the returned
    credentials and RFC 7592 management token —
    this function only performs the exchange and never raises for a normal
    error path other than via ``HTTPException`` with an operator-readable
    detail. ``offline_access`` is intentionally not requested — OmniGrid mints
    its own session and never uses the OIDC refresh token.
    """
    provider = _providers.get(provider_id)
    if provider is None:
        raise HTTPException(status_code=404, detail=f"Unknown OIDC provider {provider_id!r}")
    if not provider.supports_registration:
        raise HTTPException(
            status_code=400,
            detail=f"{provider.label} does not support dynamic client registration.",
        )
    issuer = (_pget(provider, "issuer_url") or "").strip()
    if not issuer:
        raise HTTPException(
            status_code=400,
            detail="Set the issuer URL and run Test connection before auto-registering.",
        )
    verify = _verify_tls(provider)
    doc = await _fetch_discovery(issuer, verify)
    reg_ep = doc.get("registration_endpoint")
    if not isinstance(reg_ep, str) or not reg_ep:
        raise HTTPException(
            status_code=502,
            detail=("The issuer's discovery document has no registration_endpoint — "
                    "dynamic client registration isn't enabled on this provider. "
                    "Register the client manually and paste the client_id / secret."),
        )
    body = await asyncio.to_thread(registration_metadata, request, provider)
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    tok = (initial_access_token or "").strip()
    if tok:
        headers["Authorization"] = f"Bearer {tok}"
    try:
        async with httpx.AsyncClient(timeout=_http_timeout_seconds(), verify=verify) as client:
            r = await client.post(reg_ep, json=body, headers=headers)
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e: # noqa: BLE001
        print(f"[oidc] error client registration POST to {reg_ep!r} failed for "
              f"provider {provider.id}: {type(e).__name__}: {e}")
        raise HTTPException(
            status_code=502,
            detail=f"Client registration error: {type(e).__name__}: {e}",
        )
    if r.status_code not in (200, 201):
        # Detect the common misconfiguration: the Issuer URL was set to the
        # registration endpoint (…/reg) instead of the base issuer. Providers
        # like node-oidc-provider serve discovery at ANY path and compute
        # endpoints relative to it, so an issuer of `…/oidc/reg` yields a
        # doubled `registration_endpoint = …/oidc/reg/reg` that 404s.
        hint = ""
        if r.status_code == 404 or reg_ep.rstrip("/").endswith("/reg/reg"):
            hint = (f" — the registration endpoint resolved to a doubled path ({reg_ep}). "
                    "The Issuer URL is likely set to the registration endpoint; use the "
                    "BASE issuer (e.g. https://auth.example.com/oidc), NOT the …/reg endpoint.")
        print(f"[oidc] error client registration HTTP {r.status_code} for provider "
              f"{provider.id} at {reg_ep!r} — body {r.text[:200]!r}{hint}")
        raise HTTPException(
            status_code=502,
            detail=f"Client registration failed: HTTP {r.status_code} — {r.text[:300]}{hint}",
        )
    try:
        data = r.json()
    except (ValueError, json.JSONDecodeError):
        raise HTTPException(status_code=502, detail="Client registration returned a non-JSON body")
    client_id = data.get("client_id")
    if not client_id:
        raise HTTPException(status_code=502, detail="Registration response missing client_id")
    return {
        "client_id": str(client_id),
        "client_secret": str(data.get("client_secret") or ""),
        "registration_access_token": str(data.get("registration_access_token") or ""),
        "registration_client_uri": str(data.get("registration_client_uri") or ""),
    }


# OmniGrid's logo, sent inline as `logo_data` so the provider shows it on its
# sign-in screen and app list without fetching anything.
_LOGO_PATH = "static/img/logo/omnigrid.svg"


def _logo_data_uri() -> str:
    """``data:image/svg+xml;base64,…`` of OmniGrid's logo, or ``""`` when the
    file isn't there (a dev checkout without static assets)."""
    try:
        with open(_LOGO_PATH, "rb") as f:
            raw = f.read()
    except OSError:
        return ""
    return "data:image/svg+xml;base64," + base64.b64encode(raw).decode("ascii")


_LAN_SUFFIXES = (".lan", ".local", ".home", ".internal", ".localdomain", ".home.arpa")


def is_lan_host(host: str) -> bool:
    """True for an address only reachable at home: a private / loopback /
    link-local IP, a single-label name, or a LAN-only suffix (``.lan``,
    ``.local``, …). Same split the provider uses to pick which launch URL a
    user gets."""
    import ipaddress  # noqa: PLC0415
    h = (host or "").strip().lower().strip("[]")
    if not h:
        return False
    try:
        ip = ipaddress.ip_address(h)
        return ip.is_private or ip.is_loopback or ip.is_link_local
    except ValueError:
        pass
    return "." not in h or h.endswith(_LAN_SUFFIXES)


def launch_urls(request: Request, provider) -> tuple[str, str]:
    """OmniGrid's ``(internet_url, lan_url)`` for the provider's app list.

    The provider's ``app_url`` / ``app_url_lan`` settings win. A blank one is
    filled from the address this request came in on, when that address is of
    the matching kind (a LAN host fills the LAN URL, anything else the
    Internet one). Either may come back ``""``: the provider keeps whatever
    an admin typed there for a field that isn't sent.
    """
    from urllib.parse import urlparse  # noqa: PLC0415
    app_url = _pget_str(provider, "app_url").strip().rstrip("/")
    app_url_lan = _pget_str(provider, "app_url_lan").strip().rstrip("/")
    origin = _request_origin(request)
    if is_lan_host(urlparse(origin).hostname or ""):
        app_url_lan = app_url_lan or origin
    else:
        app_url = app_url or origin
    return app_url, app_url_lan


def known_origins(request: Request, provider, include_request: bool = True) -> list[str]:
    """Every origin OmniGrid is known to be reached at for ``provider``: the
    current request's (unless ``include_request`` is False), both launch
    URLs, and the pinned redirect URI's — in that order, without duplicates.
    Registered as post-logout redirect URIs so signing out returns to the
    host the user was on. With ``include_request=False`` only the SAVED
    addresses count (registration saves the launch URLs it derived), which is
    what sign-out checks against."""
    from urllib.parse import urlparse  # noqa: PLC0415
    out: list[str] = []
    if include_request:
        cands = [_request_origin(request), *launch_urls(request, provider)]
    else:
        cands = [_pget_str(provider, "app_url"), _pget_str(provider, "app_url_lan")]
    cands.append(_pget_str(provider, "redirect_uri").strip())
    for c in cands:
        u = urlparse(c or "")
        if u.scheme in ("http", "https") and u.netloc:
            o = f"{u.scheme}://{u.netloc}"
            if o not in out:
                out.append(o)
    return out


def registration_metadata(request: Request, provider) -> dict:
    """The RFC 7591 client metadata OmniGrid registers with (and re-sends on
    an update): its callback and post-logout URIs, the authorization-code
    grant only (OmniGrid mints its own session, so no refresh tokens and no
    ``offline_access``), its launch URLs and its logo."""
    body: dict = {
        "client_name": "OmniGrid",
        "redirect_uris": [_effective_redirect_uri(request, provider)],
        "post_logout_redirect_uris": [f"{o}/login" for o in known_origins(request, provider)],
        "grant_types": ["authorization_code"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "client_secret_post",
        "scope": _pget(provider, "scopes") or provider.default_scopes,
    }
    app_url, app_url_lan = launch_urls(request, provider)
    if app_url:
        body["client_uri"] = app_url
    if app_url_lan:
        body["client_uri_lan"] = app_url_lan
    logo = _logo_data_uri()
    if logo:
        body["logo_data"] = logo
    return body


async def update_registration(provider_id: str, request: Request) -> dict:
    """Re-send OmniGrid's registration metadata to the provider (RFC 7592
    ``PUT`` to the stored ``registration_client_uri`` with the stored
    ``registration_access_token``), so a changed launch URL, callback or
    logo reaches the provider without registering a new client. Returns
    ``{"ok": True}``; raises ``HTTPException`` with a readable detail."""
    provider = _providers.get(provider_id)
    if provider is None or not provider.supports_registration:
        raise HTTPException(status_code=404, detail=f"Unknown OIDC provider {provider_id!r}")
    reg_uri = _pget_str(provider, "registration_client_uri").strip()
    reg_token = _pget_str(provider, "registration_access_token").strip()
    client_id = _pget_str(provider, "client_id").strip()
    if not reg_uri or not reg_token or not client_id:
        raise HTTPException(
            status_code=400,
            detail=("OmniGrid has no registration to update — it was set up by hand, or before "
                    "OmniGrid kept its registration token. Register again with an initial "
                    "access token, or edit the app in the provider's console."),
        )
    if not reg_uri.lower().startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Stored registration URI is not an http(s) URL")
    body = await asyncio.to_thread(registration_metadata, request, provider)
    body["client_id"] = client_id
    secret = _pget_str(provider, "client_secret")
    if secret:
        body["client_secret"] = secret
    try:
        async with httpx.AsyncClient(timeout=_http_timeout_seconds(),
                                     verify=_verify_tls(provider)) as client:
            r = await client.put(reg_uri, json=body, headers={
                "Authorization": f"Bearer {reg_token}",
                "Content-Type": "application/json", "Accept": "application/json",
            })
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001
        print(f"[oidc] error registration update PUT to {reg_uri!r} failed for "
              f"provider {provider.id}: {type(e).__name__}: {e}")
        raise HTTPException(status_code=502, detail=f"Registration update error: {type(e).__name__}: {e}")
    if r.status_code != 200:
        print(f"[oidc] error registration update HTTP {r.status_code} for provider "
              f"{provider.id} — body {r.text[:200]!r}")
        raise HTTPException(
            status_code=502,
            detail=f"Registration update failed: HTTP {r.status_code} — {r.text[:300]}",
        )
    print(f"[oidc] {provider.id} registration updated (launch URLs, callback, logo)")
    return {"ok": True}

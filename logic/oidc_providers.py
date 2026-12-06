"""OIDC provider registry — the single source of truth for OmniGrid's
multi-provider SSO support.

OmniGrid supports N OpenID-Connect identity providers side by side. Each is an
immutable :class:`OidcProvider` descriptor in :data:`PROVIDERS`; everything
else — the auth-settings key space (:mod:`logic.auth`), the flow code
(:mod:`logic.oidc`), the ``/api/oidc/*`` routes, ``/api/auth/providers``, and
the settings API — reads its per-provider config through this registry, so
adding a third provider is one entry here plus its settings keys + i18n.

Settings-key scheme (:func:`setting_key`):

* The legacy **Authentik** provider has an EMPTY ``key_prefix`` so it keeps the
  original bare ``oidc_*`` setting keys and its existing ``/api/oidc/login``
  routes byte-for-byte — a deploy that already has Authentik configured is
  completely unaffected.
* Every other provider ``<id>`` namespaces its keys as ``oidc_<id>_*`` (e.g.
  ``oidc_unifiedsso_issuer_url``) and its routes as ``/api/oidc/<id>/login``.

Admin-role mapping is per-provider:

* ``admin_mode="group"`` — a user is admin iff a configured group name appears
  in the id_token ``groups`` claim (Authentik's model).
* ``admin_mode="role"`` — a user is admin iff the ``admin_role_claim`` claim
  equals ``admin_role_value`` (UnifiedSSO emits one ``role`` claim of
  ``"USER"`` / ``"ADMIN"``).

The ``id`` doubles as the ``users.auth_source`` value so each provider's users
are tracked separately and never conflated by a shared email.

This module is a dependency-free leaf (only the stdlib) so importing it can
never introduce a cycle with :mod:`logic.auth` / :mod:`logic.oidc`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class OidcProvider:
    """Immutable descriptor for one OIDC identity provider.

    ``id`` is the stable slug used as the route segment, the settings-key
    discriminator (via ``key_prefix``), and the ``users.auth_source`` value.
    """
    id: str
    label: str
    icon: str                       # icon slug under static/img/icons/
    key_prefix: str                 # "" for legacy authentik, "<id>_" otherwise
    admin_mode: str                 # "group" | "role"
    default_scopes: str
    supports_registration: bool = False   # RFC 7591 dynamic client registration
    admin_role_claim: str = "role"        # role-mode only
    admin_role_value: str = "ADMIN"       # role-mode only
    # Default for the per-provider ``end_session`` setting: signing out of
    # OmniGrid also ends the provider's own session (RP-initiated logout).
    end_session_default: bool = False
    # True when the provider owns the user's profile: email, display name and
    # picture come from its claims at every sign-in and are read-only in
    # OmniGrid, with ``account_path`` (joined to the issuer's origin) linked
    # as the place to change them.
    owns_profile: bool = False
    account_path: str = ""


# The registry. Order is the display order (login buttons, admin selector).
PROVIDERS: tuple[OidcProvider, ...] = (
    OidcProvider(
        id="authentik",
        label="Authentik",
        icon="authentik",
        key_prefix="",  # legacy bare oidc_* keys + /api/oidc/login routes
        admin_mode="group",
        default_scopes="openid email profile groups",
        supports_registration=False,
    ),
    OidcProvider(
        id="unifiedsso",
        label="UnifiedSSO",
        icon="unifiedsso",
        key_prefix="unifiedsso_",
        admin_mode="role",
        default_scopes="openid profile email roles",
        supports_registration=True,
        admin_role_claim="role",
        admin_role_value="ADMIN",
        end_session_default=True,
        owns_profile=True,
        account_path="/account",
    ),
)

DEFAULT_PROVIDER_ID = "authentik"

_BY_ID: dict[str, OidcProvider] = {p.id: p for p in PROVIDERS}


def all_providers() -> tuple[OidcProvider, ...]:
    """Every registered provider, in display order."""
    return PROVIDERS


def get(provider_id: Optional[str]) -> Optional[OidcProvider]:
    """Look up a provider by id. A blank / missing id resolves to the default
    (legacy Authentik) so the bare ``/api/oidc/login`` route keeps working."""
    if not provider_id:
        return _BY_ID.get(DEFAULT_PROVIDER_ID)
    return _BY_ID.get(provider_id)


def require(provider_id: Optional[str]) -> OidcProvider:
    """Like :func:`get` but raises ``KeyError`` on an unknown id — callers that
    have already validated the id (route handlers) use this."""
    p = get(provider_id)
    if p is None:
        raise KeyError(f"unknown OIDC provider: {provider_id!r}")
    return p


def valid_auth_sources() -> frozenset[str]:
    """The set of ``users.auth_source`` values OmniGrid mints — ``"local"``
    plus every provider id. Enforced application-side by
    :func:`logic.auth.create_user` now that the DB CHECK no longer enumerates
    values (migration 008)."""
    return frozenset({"local", *(p.id for p in PROVIDERS)})


# ---------------------------------------------------------------------------
# Settings-key namespacing
# ---------------------------------------------------------------------------
def setting_key(provider: OidcProvider, name: str) -> str:
    """Settings-table key for ``name`` on ``provider``.

    Authentik (empty prefix) → ``oidc_<name>``; others → ``oidc_<id>_<name>``.
    """
    return f"oidc_{provider.key_prefix}{name}"


# Per-provider settings leaf-names. COMMON applies to every provider; the
# admin-mode-specific set is appended by :func:`provider_setting_names`.
COMMON_KEYS: tuple[str, ...] = (
    "enabled", "issuer_url", "client_id", "client_secret",
    "redirect_uri", "scopes", "verify_tls", "login_hosts", "end_session",
)
GROUP_MODE_KEYS: tuple[str, ...] = ("admin_group", "group_case_sensitive")
ROLE_MODE_KEYS: tuple[str, ...] = ("admin_role_claim", "admin_role_value")
# Providers that support RFC 7591 registration also keep OmniGrid's own
# launch URLs (sent as ``client_uri`` / ``client_uri_lan``) and the RFC 7592
# management credentials returned at registration, so OmniGrid can update its
# own registration later. ``registration_access_token`` is a secret (the
# ``_token`` suffix keeps it write-only on the settings API).
REGISTRATION_KEYS: tuple[str, ...] = (
    "app_url", "app_url_lan", "registration_access_token", "registration_client_uri",
)
# Leaf-names stored as booleans (coerced from their stringified form on read).
BOOL_KEYS: frozenset[str] = frozenset({"enabled", "verify_tls", "group_case_sensitive", "end_session"})


def provider_setting_names(provider: OidcProvider) -> tuple[str, ...]:
    """The leaf-names that make up ``provider``'s settings block."""
    extra = GROUP_MODE_KEYS if provider.admin_mode == "group" else ROLE_MODE_KEYS
    reg = REGISTRATION_KEYS if provider.supports_registration else ()
    return COMMON_KEYS + extra + reg


def default_for(provider: OidcProvider, name: str) -> object:
    """Default value for the ``name`` leaf on ``provider`` (mirrors the legacy
    Authentik defaults byte-for-byte for the empty-prefix provider)."""
    if name == "enabled":
        return False
    if name in ("verify_tls", "group_case_sensitive"):
        return True
    if name == "end_session":
        return provider.end_session_default
    if name == "scopes":
        return provider.default_scopes
    if name == "admin_group":
        return "omnigrid-admins"
    if name == "admin_role_claim":
        return provider.admin_role_claim
    if name == "admin_role_value":
        return provider.admin_role_value
    # issuer_url / client_id / client_secret / redirect_uri
    return ""


def login_path(provider: OidcProvider) -> str:
    """The OmniGrid route that starts ``provider``'s sign-in. The legacy
    default provider keeps its original un-namespaced route."""
    if provider.id == DEFAULT_PROVIDER_ID:
        return "/api/oidc/login"
    return f"/api/oidc/{provider.id}/login"


def account_url(provider: OidcProvider, issuer_url: object) -> str:
    """The provider's own account page (where a user changes the name, email,
    password and picture the provider owns), or ``""`` when the provider
    doesn't own the profile or the issuer URL can't be parsed. Built from the
    issuer's ORIGIN, since the issuer itself may carry a path (``…/oidc``)."""
    from urllib.parse import urlparse
    if not provider.owns_profile or not provider.account_path:
        return ""
    u = urlparse(str(issuer_url or "").strip())
    if u.scheme not in ("http", "https") or not u.netloc:
        return ""
    return f"{u.scheme}://{u.netloc}{provider.account_path}"


# ---------------------------------------------------------------------------
# Which hostnames show a provider's login button
# ---------------------------------------------------------------------------
def parse_login_hosts(raw: object) -> list[str]:
    """Hostnames from the ``login_hosts`` setting: comma / space / newline
    separated, lower-cased; a pasted URL or ``host:port`` is reduced to the
    bare host. ``*`` stays as-is (every host)."""
    out: list[str] = []
    for tok in str(raw or "").replace(",", " ").split():
        tok = tok.strip().lower()
        if tok != "*":
            tok = tok.split("://", 1)[-1].split("/", 1)[0].split(":", 1)[0]
        if tok and tok not in out:
            out.append(tok)
    return out


def host_allowed(login_hosts: object, redirect_uri: object, request_host: str) -> bool:
    """Should this provider's button show for a request to ``request_host``?

    * ``login_hosts`` blank → the legacy rule: show only on the host of the
      pinned redirect URI (an IdP honours the flow for registered URIs only).
      A blank / unparseable redirect URI shows the button.
    * ``*`` → every host.
    * otherwise → only the listed hosts. This is how a provider that has BOTH
      an internal and an external callback registered is offered on both.
    """
    from urllib.parse import urlparse
    host = (request_host or "").strip().lower()
    listed = parse_login_hosts(login_hosts)
    if listed:
        return "*" in listed or host in listed
    expected = (urlparse(str(redirect_uri or "").strip()).hostname or "").strip().lower()
    return not (expected and host and expected != host)

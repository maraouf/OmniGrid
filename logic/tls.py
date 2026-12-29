"""Ready-made TLS contexts for outgoing connections.

Building a context that checks certificates reads the whole CA bundle, about
30 ms of CPU. Done per request on the event loop, 46 probed URLs held up every
other request for seconds. A context is meant to be shared, so each kind is
built once, in a worker thread, and kept for an hour (long enough to matter,
short enough to pick up a CA the operator installs without a restart).
"""
from __future__ import annotations

import asyncio
import ssl
import time
from typing import Callable

import httpx

_MAX_AGE_SECONDS = 3600.0
_cache: dict[str, tuple[float, ssl.SSLContext]] = {}


def _unverified() -> ssl.SSLContext:
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _legacy() -> ssl.SSLContext:
    """No certificate check, and old protocol versions and ciphers allowed."""
    ctx = _unverified()
    try:
        ctx.minimum_version = ssl.TLSVersion.TLSv1
    except (ValueError, AttributeError):
        pass
    try:
        ctx.set_ciphers("DEFAULT@SECLEVEL=0")
    except ssl.SSLError:
        pass
    return ctx


def _public_and_system() -> ssl.SSLContext:
    """Certificates checked against httpx's own CA list and the operating
    system's, which is where the owner installs the CA of the home network."""
    ctx = httpx.create_ssl_context()
    ctx.load_default_certs()
    return ctx


_BUILDERS: dict[str, Callable[[], ssl.SSLContext]] = {
    "http": httpx.create_ssl_context,  # what httpx itself uses for verify=True
    "system": ssl.create_default_context,  # the operating system's own CA list
    "public+system": _public_and_system,
    "unverified": _unverified,
    "legacy": _legacy,
}


async def shared_context(kind: str) -> ssl.SSLContext:
    """The shared context of one kind (see ``_BUILDERS``). Never modify it."""
    hit = _cache.get(kind)
    if hit and time.monotonic() - hit[0] < _MAX_AGE_SECONDS:
        return hit[1]
    ctx = await asyncio.to_thread(_BUILDERS[kind])
    _cache[kind] = (time.monotonic(), ctx)
    return ctx

"""A registry that doesn't answer must not turn a healthy item into an error.

One registry leaves requests hanging for minutes after a full hour. Each check waited out
the Portainer client's 60 seconds, which held up the whole refresh, and then
marked up-to-date items as errors until a later refresh. A registry that says
no (a missing password, an unknown tag) must still show as an error.
"""
from __future__ import annotations

import asyncio
import json
import time

import httpx
import pytest

from logic import gather, registry, tuning
from logic.tuning import Tunable

OLD, NEW = "sha256:" + "a" * 64, "sha256:" + "b" * 64
IMAGE = "registry.example.com/team/app:latest"


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    knobs = {Tunable.REGISTRY_CHECK_TIMEOUT_SECONDS: 0.05, Tunable.REGISTRY_KEEP_RESULT_HOURS: 24,
             Tunable.REGISTRY_DIGEST_CACHE_TTL_SECONDS: 0}
    monkeypatch.setattr(tuning, "tuning_int", lambda k: knobs[k])
    monkeypatch.setattr(registry, "verify_tls_for", lambda _h: True)
    monkeypatch.setattr(registry, "credentials_for", lambda _h: None)
    for cache in (registry._digest_cache, registry._token_cache, registry._platform_cache,
                  gather._last_checks):
        cache.clear()
    return knobs


async def hang(_req):
    await asyncio.sleep(30)


def says(code, digest=None):
    async def answer(_req):
        return httpx.Response(code, headers={"docker-content-digest": digest} if digest else {})
    return answer


def breaks(exc):
    async def answer(req):
        raise exc("boom", request=req)
    return answer


async def check(*answers, current=OLD, **item):
    """Classify one item against a registry that gives these answers in turn
    (the last one repeats). Returns the item and the number of requests."""
    n = 0

    async def handler(req):
        nonlocal n
        n += 1
        return await answers[min(n, len(answers)) - 1](req)

    row = {"id": "svc:1", "image": IMAGE, "current_digest": current, "placements": [], **item}
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), timeout=60) as c:
        await gather._classify_item_status(c, row)
    return row, n


@pytest.mark.anyio
@pytest.mark.parametrize("first", [hang, breaks(httpx.ReadTimeout), breaks(httpx.RemoteProtocolError)])
async def test_one_lost_answer_is_asked_again(first):
    row, n = await check(first, says(200, OLD))
    assert (row["status"], row["digest_check_error"], n) == ("up-to-date", "", 2)


@pytest.mark.anyio
@pytest.mark.parametrize("silence", [hang, breaks(httpx.ConnectError), says(503), says(429)])
@pytest.mark.parametrize("remote, status", [(OLD, "up-to-date"), (NEW, "update")])
async def test_the_last_result_stands_when_nothing_comes_back(silence, remote, status):
    before, _ = await check(says(200, remote))
    t = time.monotonic()
    row, n = await check(silence)
    assert time.monotonic() - t < 5
    assert n <= 2
    assert (row["status"], row["remote_digest"]) == (status, remote)
    assert row["digest_checked_ts"] == before["digest_checked_ts"] > 0
    assert row["digest_check_error"]


@pytest.mark.anyio
@pytest.mark.parametrize("refusal", [says(401), says(403), says(404), says(200)])
async def test_a_refusal_is_still_an_error(refusal):
    await check(says(200, OLD))
    row, _ = await check(refusal)
    assert (row["status"], row["remote_digest"]) == ("error", None)
    assert "the registry answered HTTP" in row["digest_check_error"]


@pytest.mark.anyio
async def test_a_certificate_the_server_refuses_is_an_error_and_not_asked_again():
    await check(says(200, OLD))

    async def bad_cert(req):
        raise httpx.ConnectError("[SSL: CERTIFICATE_VERIFY_FAILED] self-signed", request=req)

    row, n = await check(bad_cert)
    assert (row["status"], n) == ("error", 1)


@pytest.mark.anyio
async def test_a_result_that_no_longer_applies_is_not_used(_clean):
    assert (await check(hang))[0]["status"] == "error"                    # never answered yet
    await check(says(200, OLD))
    assert (await check(hang, current=NEW))[0]["status"] == "error"       # updated since
    assert (await check(hang, image=IMAGE + "2"))[0]["status"] == "error"  # another tag
    assert (await check(hang, id="svc:2"))[0]["status"] == "error"        # another item
    gather._last_checks["svc:1"]["digest_checked_ts"] -= 25 * 3600        # too old
    assert (await check(hang))[0]["status"] == "error"
    await check(says(200, OLD))
    _clean[Tunable.REGISTRY_KEEP_RESULT_HOURS] = 0                        # switched off
    assert (await check(hang))[0]["status"] == "error"
    assert gather._last_checks == {}


@pytest.mark.anyio
async def test_a_token_server_that_does_not_answer_counts_as_no_answer():
    await check(says(200, OLD))

    async def registry_with_dead_token_server(req):
        if req.url.path == "/token":
            return httpx.Response(502)
        return httpx.Response(401, headers={
            "www-authenticate": 'Bearer realm="https://registry.example.com/token",service="r"'})

    row, _ = await check(registry_with_dead_token_server)
    assert row["status"] == "up-to-date"
    assert "502" in row["digest_check_error"]


@pytest.mark.anyio
async def test_the_last_result_survives_a_restart(monkeypatch):
    row, _ = await check(says(200, OLD))
    gather._last_checks.clear()
    blob = json.dumps({"v": gather._ITEMS_SNAPSHOT_SCHEMA_VERSION, "items": [row], "ts": 1})

    class Conn:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, *a): return self
        def fetchone(self): return {"ts": 1, "data": blob}

    saved = dict(gather._cache)
    monkeypatch.setattr(gather, "db_conn", Conn)
    try:
        assert gather.seed_items_cache_from_snapshot() == 1
    finally:
        gather._cache.clear()
        gather._cache.update(saved)
    assert (await check(hang))[0]["status"] == "up-to-date"

"""A poster shown as a thumbnail is fetched as one, and in full only where a site has no small file."""
from __future__ import annotations

import json

import pytest

from logic.apps import _servarr, lidarr, radarr, readarr, sonarr
from tests.support import run_isolated, run_page

TMDB = "https://image.tmdb.org/t/p/"
TVDB = "https://artworks.thetvdb.com/banners/v4/series/1/posters/abc"


@pytest.mark.parametrize("ref, small", [
    (TMDB + "original/a.jpg", TMDB + "w185/a.jpg"),
    (TMDB + "w185/a.jpg", ""),
    (TVDB + ".jpg", TVDB + "_t.jpg"),
    (TVDB + "_t.jpg", ""),
    ("/MediaCover/7/poster.jpg?lastWrite=5", "/MediaCover/7/poster-250.jpg?lastWrite=5"),
    ("/MediaCover/Albums/7/cover.png", "/MediaCover/Albums/7/cover-250.png"),
    ("/MediaCover/7/poster-250.jpg", ""),
    ("https://coverartarchive.org/release/1/front-250", ""),
    ("", ""),
])
def test_the_small_version_of_a_poster(ref, small) -> None:
    assert _servarr.image_thumb(ref) == small


def test_every_arr_app_knows_it() -> None:
    assert all(m.image_thumb is _servarr.image_thumb for m in (radarr, sonarr, lidarr, readarr))


ROUTE = """
import asyncio, json, os, tempfile
import httpx, main
from logic import image_cache, schema
from logic.apps import radarr
from main_pkg import apps_routes as r
schema.init_db()
image_cache.CACHE_DIR = tempfile.mkdtemp()
asked = []
class Client:
    def __init__(self, **kw): asked.append(type(kw["verify"]).__name__)
    async def __aenter__(self): return self
    async def __aexit__(self, *a): return False
    async def get(self, url, headers=None):
        asked.append(url)
        return ANSWER(url)
def img(body): return httpx.Response(200, content=body, headers={"content-type": "image/jpeg"})
r.httpx = type("H", (), {"AsyncClient": Client, "HTTPError": httpx.HTTPError})
r._resolve_chip_app_module = lambda h, i: ({}, {}, radarr)
def show(path):
    asked.clear()
    try:
        a = asyncio.run(r.api_service_image_proxy("h", 0, None, path))
        return [a.body.decode(), a.headers["x-omnigrid-cache"], [u for u in asked if u.startswith("http")]]
    except r.HTTPException as e:
        return [e.status_code, "", [u for u in asked if u.startswith("http")]]
"""


def _route(tmp_path, body: str):
    return json.loads(run_isolated(tmp_path, ROUTE + body).split("OUT")[1])


def test_the_small_file_is_fetched_once(tmp_path) -> None:
    out = _route(tmp_path, """
ANSWER = lambda url: img(b"small" if "/w185/" in url else b"FULL")
p = "https://image.tmdb.org/t/p/original/a.jpg"
print("OUT" + json.dumps([show(p), show(p), "SSLContext"]))
""")
    assert out[0] == ["small", "miss", [TMDB + "w185/a.jpg"]]
    assert out[1] == ["small", "hit", []]


def test_a_site_without_a_small_file_gives_the_full_one(tmp_path) -> None:
    out = _route(tmp_path, """
ANSWER = lambda url: httpx.Response(403) if "_t." in url else img(b"FULL")
p = "https://artworks.thetvdb.com/banners/v4/series/1/posters/abc.jpg"
print("OUT" + json.dumps([show(p), show(p)]))
""")
    assert out[0] == ["FULL", "miss", [TVDB + "_t.jpg", TVDB + ".jpg"]]
    assert out[1] == ["FULL", "hit", []]  # and is not asked for again


def test_a_site_that_does_not_answer_is_asked_once(tmp_path) -> None:
    out = _route(tmp_path, """
def ANSWER(url): raise httpx.ConnectTimeout("x")
print("OUT" + json.dumps([show("https://image.tmdb.org/t/p/original/a.jpg"), show("https://evil.example/a.jpg")]))
""")
    assert out[0][0] == 502 and len(out[0][2]) == 1
    assert out[1] == [400, "", []]


def test_the_page_asks_for_the_size_it_shows(tmp_path) -> None:
    out = run_page(tmp_path, """
    const {page} = make({answer: () => ({})});
    const u = 'https://image.tmdb.org/t/p/w500/a.jpg', name = (s) => decodeURIComponent(s.split('url=')[1]);
    done([name(page.proxiedImageUrl(u, 'w185')), name(page.proxiedImageUrl(u)), page.proxiedImageUrl('/x.png', 'w185')]);
    """)
    assert out == [TMDB + "w185/a.jpg", TMDB + "w500/a.jpg", "/x.png"]

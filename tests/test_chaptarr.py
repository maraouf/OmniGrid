"""Chaptarr: Readarr's API with an e-book and an audiobook side to every author."""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from logic.apps import _books, chaptarr, readarr
from tests.support import run_page

CHIP = {"url": "http://books.example", "api_key": "invented"}
AUTHORS = [
    {"id": 1, "authorName": "Ann Example", "foreignAuthorId": "hc:1", "monitored": True,
     "statistics": {"bookFileCount": 5, "bookCount": 8, "sizeOnDisk": 1024 ** 3},
     "ebookStatistics": {"bookFileCount": 4, "bookCount": 5}, "audiobookStatistics": {"bookFileCount": 1, "bookCount": 3}},
    {"id": 2, "authorName": "Bo Example", "foreignAuthorId": "hc:2", "monitored": False, "statistics": None},
]
BOTH = {"path": "/books", "folderType": 0, "isEffectiveDefaultEbook": True, "ebookQualityProfileId": 4, "ebookMetadataProfileId": 6}
AUDIO = {"path": "/audio", "folderType": 1, "isEffectiveDefaultAudiobook": True, "audiobookQualityProfileId": None}


@pytest.fixture
def server(monkeypatch):
    """A book server that answers from ``data`` and keeps what it was sent."""
    data = {"/author": AUTHORS, "/rootfolder": [BOTH, AUDIO], "/author/lookup": [{"foreignAuthorId": "hc:9", "authorName": "New One"}],
            "/qualityprofile": [{"id": 4, "profileType": "ebook"}, {"id": 7, "profileType": "audiobook"}],
            "/metadataprofile": [{"id": 3}], "post": (201, {"id": 9})}
    sent = []

    def answer(r):
        path = r.url.path.removeprefix("/api/v1")
        if r.method != "GET":
            sent.append((r.method, path, dict(r.url.params), json.loads(r.content or b"{}")))
            status, body = data["post"] if r.method == "POST" else (200, {})
            return httpx.Response(status, json=body)
        return httpx.Response(200, json=data.get(path, {}))

    monkeypatch.setattr(_books, "AppClient", lambda **_kw: httpx.AsyncClient(transport=httpx.MockTransport(answer)))

    async def no_releases(*_a, **_kw):
        return data.get("calendar", [])

    async def none_today(*_a, **_kw):
        return 0

    monkeypatch.setattr(_books._servarr, "fetch_calendar", no_releases)
    monkeypatch.setattr(_books._servarr, "fetch_today_calendar_count", none_today)
    data["sent"] = sent
    return data


def run(module, skill, arg=None):
    return asyncio.run(module.run_skill(f"{module.SLUGS[0]}_{skill}", {}, CHIP, host_id="h", service_idx=0, arg=arg))


def test_e_books_and_audiobooks_are_counted_apart(server) -> None:
    out = asyncio.run(chaptarr.fetch_data({}, CHIP, host_id="h", service_idx=0, force=True))
    assert (out["authors_total"], out["books_have"], out["books_total"]) == (2, 5, 8)
    assert [out[k] for k in ("ebooks_have", "ebooks_total", "audiobooks_have", "audiobooks_total")] == [4, 5, 1, 3]
    assert "Audiobooks: 1 / 3" in run(chaptarr, "status")["detail"]
    plain = asyncio.run(readarr.fetch_data({}, CHIP, host_id="h", service_idx=0, force=True))
    assert plain["books_have"] == 5 and "ebooks_have" not in plain


def test_a_new_author_gets_the_folder_and_profiles_of_each_format(server) -> None:
    assert run(chaptarr, "add_author", "New One")["ok"] is True
    method, path, _params, body = server["sent"].pop()
    assert (method, path, body["foreignAuthorId"]) == ("POST", "/author", "hc:9")
    assert [body[k] for k in ("ebookRootFolderPath", "ebookQualityProfileId", "ebookMetadataProfileId")] == ["/books", 4, 6]
    # Its folder names no profile, so the first one for audiobooks is used.
    assert [body[k] for k in ("audiobookRootFolderPath", "audiobookQualityProfileId")] == ["/audio", 7]
    assert "audiobookMetadataProfileId" not in body and "rootFolderPath" not in body
    server["/rootfolder"] = [{"path": "/only", "folderType": 2, "ebookQualityProfileId": 4}]
    run(chaptarr, "add_author", "New One")
    assert not any(k.startswith("audiobook") for k in server["sent"].pop()[3])
    server["/rootfolder"] = []
    out = run(chaptarr, "add_author", "New One")
    assert out["ok"] is False and "no root folder" in out["detail"] and not server["sent"]


@pytest.mark.parametrize("answer, says", [
    ((202, {}), "still loading"), ((400, [{"errorMessage": "This author has already been added"}]), "already in"),
    ((404, {"message": "The author isn't available yet"}), "HTTP 404")])
def test_what_adding_came_to(server, answer, says) -> None:
    server["post"] = answer
    assert says in run(chaptarr, "add_author", "New One")["detail"]


def test_readarr_still_adds_and_removes_as_before(server) -> None:
    server["/rootfolder"] = [{"path": "/small", "freeSpace": 1}, {"path": "/big", "freeSpace": 2}]
    assert run(readarr, "add_author", "New One")["ok"] is True
    body = server["sent"].pop()[3]
    assert [body[k] for k in ("rootFolderPath", "qualityProfileId", "metadataProfileId")] == ["/big", 4, 3]
    run(readarr, "remove_author", "Ann Example")
    run(chaptarr, "remove_author", "Ann Example")
    first, second = (s[2] for s in server["sent"])
    assert first == {"deleteFiles": "false", "addImportListExclusion": "false"}
    assert second == {**first, "applyToBothFormats": "true"}


def test_a_book_in_two_formats_is_one_release(server) -> None:
    book = {"title": "A Book", "releaseDate": "2027-01-05T00:00:00Z", "author": {"id": 1, "authorName": "Ann Example", "titleSlug": "ann"}}
    server["calendar"] = [{**book, "mediaType": "ebook"}, {**book, "mediaType": "audiobook"}]
    rows = asyncio.run(chaptarr.calendar_items({}, CHIP, start="2027-01-01", end="2027-01-31"))
    assert [(r["title"], r["service_slug"], r["app_path"]) for r in rows] == [("A Book", "chaptarr", "/author/1")]
    assert asyncio.run(readarr.calendar_items({}, CHIP, start="", end=""))[0]["app_path"] == "/author/ann"


def test_each_book_app_has_its_own_card(tmp_path) -> None:
    out = run_page(tmp_path, """
    const {page} = make();
    page.appsAppData = () => ({available: true, authors_total: 12, ebooks_have: 4, audiobooks_have: 1, releases_this_week: 2, disks: []});
    const card = (slug, name) => { const app = {name, catalog: slug ? {slug} : null, instances: [{host_id: 'h', service_idx: 0}]};
      const g = page.appsGlance(app); return [g.value, g.stats.map(s => s.label.split('.').slice(-2).join('.'))]; };
    done({chaptarr: card('chaptarr', 'Books'), readarr: card('readarr', 'Books'), named: card('', 'My Chaptarr')[1][0],
      is: [page.chaptarrIsApp({catalog: {slug: 'readarr'}}), page.readarrIsApp({name: 'Readarr'})]});
    """)
    assert out["chaptarr"] == ["12", ["chaptarr.missing", "chaptarr.downloading", "chaptarr.ebooks", "chaptarr.audiobooks", "chaptarr.library_size"]]
    assert "readarr.this_week" in out["readarr"][1]
    assert out["named"] == "chaptarr.missing" and out["is"] == [False, True]

"""Chaptarr per-app module.

A maintained fork of Readarr for e-books AND audiobooks in one library: an author
has a side per format, each with its own folder, profiles and statistics.
Everything else is ``_books.py``; the page side is ``static/js/apps/_books.js``.
"""
from __future__ import annotations

import httpx

from logic.apps import _books, _servarr
from logic.apps._common import read_json
from logic.coerce import as_dict, safe_int

SLUGS: tuple[str, ...] = ("chaptarr",)
SKILLS = _books.book_skills("chaptarr", "Chaptarr")

# Per-(host_id, service_idx) data of the expanded card.
_data_cache: dict[str, tuple[float, dict]] = {}

# How its API names the two formats, and a root folder's ``folderType`` for each
# (0 holds both).
_FORMATS = (("ebook", 2), ("audiobook", 1))


class _Chaptarr(_books.BookApp):
    AUTHOR_PAGE = "id"
    # Without this it refuses to remove an author who has both formats.
    REMOVE_PARAMS = {"applyToBothFormats": "true"}
    FORMATS = (("E-books", "ebooks_have", "ebooks_total"), ("Audiobooks", "audiobooks_have", "audiobooks_total"))

    def format_counts(self, authors: list) -> dict:
        """Books on disk and wanted, per format."""
        out: dict[str, int] = {}
        for fmt, _folder in _FORMATS:
            stats = [as_dict(as_dict(a).get(fmt + "Statistics")) for a in authors]
            out[fmt + "s_have"] = sum(safe_int(s.get("bookFileCount")) for s in stats)
            out[fmt + "s_total"] = sum(safe_int(s.get("bookCount")) for s in stats)
        return out

    async def _add_settings(self, cli: httpx.AsyncClient, base: str, key: str) -> "tuple[dict, str]":
        """Each format has a root folder and two profiles of its own. They come from
        the folder Chaptarr itself uses for new authors; a format without a folder
        and a quality profile is left out."""
        async def rows(path: str) -> "list[dict]":
            got = read_json(await cli.get(base + "/api/v1/" + path, headers=_servarr.headers(key)))
            return [r for r in got if isinstance(r, dict)] if isinstance(got, list) else []

        folders, profiles = await rows("rootfolder"), await rows("qualityprofile")
        out: dict = {}
        for fmt, kind in _FORMATS:
            usable = [f for f in folders if f.get("path") and safe_int(f.get("folderType")) in (0, kind)]
            folder = next((f for f in usable if f.get("isEffectiveDefault" + fmt.capitalize())), usable[0] if usable else {})
            quality = safe_int(folder.get(fmt + "QualityProfileId")) or next(
                (safe_int(p.get("id")) for p in profiles if p.get("profileType") == fmt), 0)
            if not folder or not quality:
                continue
            out.update({fmt + "RootFolderPath": folder["path"], fmt + "QualityProfileId": quality, fmt + "Monitored": True})
            metadata = safe_int(folder.get(fmt + "MetadataProfileId"))
            if metadata:
                out[fmt + "MetadataProfileId"] = metadata
        return (out, "") if out else ({}, "Chaptarr has no root folder with a quality profile yet")


_app = _Chaptarr("chaptarr", "Chaptarr", _data_cache)
fetch_data = _app.fetch_data
peek_latest = _app.peek_latest
run_skill = _app.run_skill
calendar_items = _app.calendar_items

# Covers: an allowlisted public address without the key, or a local /MediaCover
# path with it.
image_proxy_url = _servarr.image_proxy_url
image_thumb = _servarr.image_thumb
image_redirect_allowed = _servarr.image_redirect_allowed


def requires_api_key() -> bool:
    """Every endpoint takes the X-Api-Key header."""
    return True


async def test_credential(host_row: dict, chip: dict, candidate_key: str, **_kw) -> dict:
    """Probe the auth-required ``/api/v1/system/status``."""
    return await _servarr.test_credential(host_row, chip, candidate_key,
                                          app_label="Chaptarr", api_version="v1")

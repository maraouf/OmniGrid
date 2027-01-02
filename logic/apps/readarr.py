"""Readarr per-app module.

The BOOK companion of the *arr family: authors + books on ``/api/v1``.
Everything else is ``_books.py``; the page side is ``static/js/apps/_books.js``.
"""
from __future__ import annotations

from logic.apps import _books, _servarr

SLUGS: tuple[str, ...] = ("readarr",)
SKILLS = _books.book_skills("readarr", "Readarr")

# Per-(host_id, service_idx) data of the expanded card.
_data_cache: dict[str, tuple[float, dict]] = {}

_app = _books.BookApp("readarr", "Readarr", _data_cache)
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
                                          app_label="Readarr", api_version="v1")

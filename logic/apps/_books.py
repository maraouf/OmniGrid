"""The book apps of the Servarr family: Readarr and its fork Chaptarr.

Both speak Readarr's ``/api/v1`` and manage AUTHORS + BOOKS, so everything they
share lives in ``BookApp``; a per-app module makes one, and overrides only what
its app does differently (``chaptarr.py`` keeps e-books and audiobooks apart).
What is common to ALL *arr apps stays in ``_servarr.py``.

API reference: <host>/api/v1 (Swagger at /api). Endpoints used:
    GET  /system/status, /author, /wanted/missing, /wanted/cutoff, /queue,
         /queue/status, /diskspace, /health, /calendar, /author/lookup,
         /qualityprofile, /metadataprofile, /rootfolder, /book/{id}
    POST /author, /command (MissingBookSearch / CutoffUnmetBookSearch /
         RefreshAuthor / AuthorSearch / BookSearch)
    DELETE /author/{id}, /queue/{id}
Every call takes the ``X-Api-Key`` header (Settings -> General -> API Key).
"""
from __future__ import annotations

import re
import time
from typing import Any, Optional

import httpx

from logic.apps import _servarr
from logic.apps._common import (
    AppClient, cache_key, fetch_gate, peek_cache, read_json, resolve_cache_ttl)
from logic.coerce import as_dict, as_list, safe_float, safe_int
from logic.external_urls import ExternalURL

# The author list is the heaviest call and changes slowly.
DEFAULT_CACHE_TTL_S = 60


def _book_isbn(book: Any) -> str:
    """First usable ISBN-13/10 from a book's ``editions`` list, for an
    Open Library cover lookup. ``""`` when none."""
    eds = book.get("editions") if isinstance(book, dict) else None
    if isinstance(eds, list):
        for e in eds:
            if isinstance(e, dict):
                isbn = str(e.get("isbn13") or e.get("isbn") or "").strip()
                if isbn.isdigit() and len(isbn) in (10, 13):
                    return isbn
    return ""



def _find_in_library(authors: Any, query: str) -> Optional[dict]:
    """Look one author up, for questions and searches. Never for removing one:
    that takes the exact entry (``_servarr.pick_title``)."""
    return _servarr.find_loosely(authors, query, id_field="foreignAuthorId",
                                 title_field="authorName")


def book_skills(slug: str, label: str) -> "tuple[dict, ...]":
    """The skills of a book app, named after it."""
    return (
        {
            "id": f"{slug}_status",
            "name": f"{label} status",
            "ai_phrases": (f"{slug} status, book library, how many authors, how "
                           f"many books are missing, missing books, {slug} health, "
                           f"book collection size, disk space {slug}, ebook library"),
            "destructive": False,
        },
        {
            "id": f"{slug}_upcoming",
            "name": "Upcoming books",
            "ai_phrases": (f"upcoming books, what books are coming out, {slug} "
                           "calendar, new book releases, upcoming reads, "
                           f"books releasing soon, what's releasing on {slug}"),
            "destructive": False,
        },
        {
            "id": f"{slug}_queue",
            "name": "Download queue",
            "ai_phrases": (f"what's downloading on {slug}, {slug} queue, {slug} "
                           "downloads, what books are downloading, "
                           f"download progress {slug}, queue details"),
            "destructive": False,
        },
        {
            "id": f"{slug}_queue_delete",
            "name": "Remove from queue",
            "ai_phrases": (f"remove from {slug} queue, cancel a {slug} download, "
                           "delete from download queue, cancel this download, "
                           "remove queued download"),
            "destructive": True,
            "arg": True,
            "arg_hint": ("the queue record id to remove (also removes it from the "
                         "download client); the drawer's per-row trash button supplies it"),
        },
        {
            "id": f"{slug}_queue_blocklist_search",
            "name": "Blocklist & search a stuck download",
            "ai_phrases": (f"blocklist and search {slug}, blocklist a stuck download, "
                           "this book download is stuck try another release, "
                           f"blocklist and re-search, force a new release {slug}"),
            "destructive": True,
            "arg": True,
            "arg_hint": ("the queue record id (the drawer's per-row blocklist button "
                         "supplies it as '<queue_id>:<book_id>')"),
        },
        {
            "id": f"{slug}_author_info",
            "name": "Look up an author",
            "ai_phrases": ("do i have <author>, is <author> in my library, "
                           "look up <author>, author info <author>, "
                           "status of <author>, do i have books by <author>, "
                           "is <author> monitored, how many books of <author>"),
            "destructive": False,
            "arg": True,
            "arg_hint": f"the author name to look up in the {label} library",
        },
        {
            "id": f"{slug}_add_author",
            "name": "Add an author",
            "ai_phrases": (f"add an author, add <author>, add <author> to {slug}, "
                           f"add <author> to the library, get <author> on {slug}, "
                           f"i want books by <author>, put <author> in {slug}"),
            "destructive": False,
            "arg": True,
            "arg_hint": "the author name to add",
        },
        {
            "id": f"{slug}_remove_author",
            "name": "Remove an author",
            "ai_phrases": ("remove an author, remove <author>, delete <author>, "
                           f"remove <author> from {slug}, take <author> off {slug}, "
                           "delete <author> from the library"),
            "destructive": True,
            "arg": True,
            "arg_hint": f"the author name to remove from the {label} library",
        },
        {
            "id": f"{slug}_search_author",
            "name": "Search for an author",
            "ai_phrases": ("search for <author>, grab books by <author>, "
                           f"find <author> now, search {slug} for <author>, "
                           "look for books by <author>, download <author> now"),
            "destructive": False,
            "arg": True,
            "arg_hint": "the author name to search for books now (must already "
                        f"be in the {label} library)",
        },
        {
            "id": f"{slug}_search_missing",
            "name": "Search for missing books",
            "ai_phrases": ("search for missing books, find missing books, "
                           f"search {slug} for missing, download missing books, "
                           "grab missing books, look for missing books"),
            "destructive": False,
        },
        {
            "id": f"{slug}_search_cutoff_unmet",
            "name": "Search cutoff-unmet books",
            "ai_phrases": ("search cutoff unmet books, upgrade my books, find "
                           "quality upgrades, search for better releases, grab "
                           f"quality upgrades {slug}, search below-cutoff books, "
                           "upgrade books below quality cutoff, re-grab books"),
            "destructive": False,
        },
        {
            "id": f"{slug}_refresh",
            "name": "Refresh book library",
            "ai_phrases": (f"refresh {slug}, rescan the book library, refresh "
                           f"authors, update {slug} library, rescan {slug}, "
                           "refresh and scan books"),
            "destructive": False,
        },
        # Manual-update skills — only for instances NOT linked to Docker (updates
        # for a native / non-Docker install are applied by hand).
        {
            "id": f"{slug}_check_update",
            "name": "Check for updates",
            "ai_phrases": (f"is {slug} up to date, check {slug} version, latest {slug} "
                           f"version, is there a {slug} update, {slug} update available, "
                           f"check for {slug} updates, what version of {slug} is running"),
            "destructive": False,
            "non_docker_only": True,
        },
        {
            "id": f"{slug}_update",
            "name": f"Update {label}",
            "ai_phrases": (f"update {slug}, upgrade {slug}, install the {slug} update, "
                           f"run the {slug} updater, update {slug} to the latest version, "
                           f"apply the {slug} update"),
            "destructive": True,
            "non_docker_only": True,
        },
    )


class BookApp:
    """One book app: its data, skills and calendar, under its own name."""

    # What a fork does differently.
    AUTHOR_PAGE = "titleSlug"  # the author field its page address is built from
    REMOVE_PARAMS: dict[str, str] = {}
    FORMATS: "tuple[tuple[str, str, str], ...]" = ()  # (name, have key, total key) per book format

    def __init__(self, slug: str, label: str, cache: dict) -> None:
        self.slug = slug
        self.label = label
        self.cache = cache

    def format_counts(self, _authors: list) -> dict:
        """Extra figures of a fork that keeps its book formats apart."""
        return {}

    async def _add_settings(self, cli: "httpx.AsyncClient", base: str, key: str) -> "tuple[dict, str]":
        """Profiles and root folder for a new author: ``(settings, "")``, or
        ``({}, what is missing)``."""
        qp = await cli.get(base + "/api/v1/qualityprofile", headers=_servarr.headers(key))
        profiles = read_json(qp)
        if not isinstance(profiles, list) or not profiles:
            return {}, f"no quality profile configured in {self.label}"
        profile_id = safe_int((profiles[0] or {}).get("id"))
        # Required here; Radarr and Sonarr have no metadata profile.
        mp = await cli.get(base + "/api/v1/metadataprofile", headers=_servarr.headers(key))
        mprofiles = read_json(mp)
        if not isinstance(mprofiles, list) or not mprofiles:
            return {}, f"no metadata profile configured in {self.label}"
        metadata_id = safe_int((mprofiles[0] or {}).get("id"))
        rf = await cli.get(base + "/api/v1/rootfolder", headers=_servarr.headers(key))
        folders = read_json(rf)
        folders = [f for f in folders if isinstance(f, dict) and f.get("path")] \
            if isinstance(folders, list) else []
        if not folders:
            return {}, f"no root folder configured in {self.label}"
        best = max(folders, key=lambda f: safe_float(f.get("freeSpace")))
        root_path = str(best.get("path") or "").strip()
        return {"qualityProfileId": profile_id, "metadataProfileId": metadata_id, "rootFolderPath": root_path}, ""

    async def _book_poster(self, cli: "httpx.AsyncClient", base: str, api_key: str,
                           bk: dict, au: dict) -> str:
        """Resolve a book's poster, MOST-RELIABLE-FIRST. The queue embed
        often TRIMS the book's ``images`` (or carries local-only art that 415s), so
        when the embed has no allowlisted remote cover: re-fetch the full book by id
        (it has the goodreads / amazon remoteUrl), then fall back to a PUBLIC Open
        Library cover by ISBN, then the local ``/MediaCover`` path. Order:
        remote(embed) → remote(full re-fetch) → OpenLibrary(ISBN) → local."""
        remote = _servarr.remote_poster_url(bk) or _servarr.remote_poster_url(au)
        if remote:
            return remote
        full: dict = {}
        bid = safe_int(bk.get("id"))
        if bid:
            try:
                rr = await cli.get(base + f"/api/v1/book/{bid}", headers=_servarr.headers(api_key))
                if rr.status_code == 200:
                    j = rr.json()
                    full = j if isinstance(j, dict) else {}
            except (httpx.HTTPError, OSError, ValueError, TypeError):
                full = {}
        remote = _servarr.remote_poster_url(full)
        if remote:
            return remote
        isbn = _book_isbn(full) or _book_isbn(bk)
        if isbn:
            return f"{ExternalURL.OPENLIBRARY_COVERS}/b/isbn/{isbn}-L.jpg"
        return (_servarr.local_poster_path_only(full)
                or _servarr.local_poster_path_only(bk)
                or _servarr.local_poster_path_only(au))

    async def _missing_book_count(self, cli: httpx.AsyncClient, base: str, key: str) -> int:
        """Total monitored-missing books via ``/api/v1/wanted/missing``
        (``totalRecords`` with ``pageSize=1`` — cheap). 0 on any failure."""
        try:
            r = await cli.get(base + "/api/v1/wanted/missing",
                              headers=_servarr.headers(key),
                              params={"page": "1", "pageSize": "1",
                                      "includeAuthor": "false"})
            if r.status_code != 200:
                return 0
            return safe_int((r.json() or {}).get("totalRecords"))
        except (httpx.HTTPError, OSError, ValueError, TypeError):
            return 0

    async def _fetch_releases_this_week(self, host_row: dict, chip: dict) -> int:
        """Book releases in the LAST 7 days (monitored authors) — the "newly
        published this week" count. One calendar fetch over ``[today-6d 00:00Z,
        tomorrow 00:00Z)`` (``fetch_calendar`` already filters to monitored). Returns
        the entry count; 0 on any failure (the shared fetch tolerates it). Never
        raises."""
        from datetime import datetime, timedelta, timezone  # noqa: PLC0415
        today0 = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        start = today0 - timedelta(days=6)
        end = today0 + timedelta(days=1)
        raw = await _servarr.fetch_calendar(
            host_row, chip, api_version="v1", app_label=self.label,
            start=start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            end=end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            extra_params={"includeAuthor": "false"})
        return len(raw)

    # noinspection DuplicatedCode
    # The upstream-error guard + JSON-parse block below is structurally shared
    # with every other per-app module's fetch_data (lidarr / sonarr / …) — the
    # deliberate per-app encapsulation pattern (CLAUDE.md). Content differs (app
    # name, endpoint, fields), so it stays inline rather than coupling modules.
    async def fetch_data(self, host_row: dict, chip: dict, *,
                         host_id: str, service_idx: int,
                         force: bool = False) -> dict:
        """Fetch the app's library summary for the expanded card.

        Returns ``{available, authors_total, monitored, missing, queue,
        disk_free_gb, disk_total_gb, disks, health_issues, version,
        fetched_at}``. Raises ``ValueError`` / ``RuntimeError`` when the chip's
        api_key is unset / the base URL won't resolve / the primary upstream call
        errors. The author list is load-bearing; the rest are tolerated."""
        api_key = (chip.get("api_key") or "").strip()
        now = time.time()
        base, hit = fetch_gate(host_row, chip, host_id, service_idx, self.cache,
                               resolve_cache_ttl(chip, DEFAULT_CACHE_TTL_S), now, force,
                               credential=api_key, log_tag=self.slug)
        if hit is not None:
            return hit
        author_url = base + "/api/v1/author"
        try:
            async with AppClient(verify=False, timeout=20.0,
                                 follow_redirects=True) as cli:
                r = await cli.get(author_url, headers=_servarr.headers(api_key))
                missing = await self._missing_book_count(cli, base, api_key)
                queue = 0
                try:
                    qr = await cli.get(base + "/api/v1/queue/status",
                                       headers=_servarr.headers(api_key))
                    if qr.status_code == 200:
                        queue = safe_int((qr.json() or {}).get("totalCount"))
                except (httpx.HTTPError, OSError, ValueError, TypeError):
                    queue = 0
                disks: list[dict] = []
                try:
                    dr = await cli.get(base + "/api/v1/diskspace",
                                       headers=_servarr.headers(api_key))
                    if dr.status_code == 200:
                        disks = _servarr.parse_disks(dr.json())
                except (httpx.HTTPError, OSError, ValueError, TypeError):
                    disks = []
                health_issues = 0
                health_messages: list[str] = []
                try:
                    hr = await cli.get(base + "/api/v1/health",
                                       headers=_servarr.headers(api_key))
                    if hr.status_code == 200:
                        _hj = hr.json()
                        if isinstance(_hj, list):
                            health_issues = len(_hj)
                            health_messages = [
                                str(h.get("message") or "").strip()
                                for h in _hj[:4] if isinstance(h, dict) and h.get("message")]
                except (httpx.HTTPError, OSError, ValueError, TypeError):
                    health_issues = 0
                # Cutoff-unmet — books that HAVE a file but below the quality
                # cutoff (distinct from "missing"). totalRecords from a 1-row page.
                cutoff_unmet = 0
                try:
                    cr = await cli.get(base + "/api/v1/wanted/cutoff",
                                       headers=_servarr.headers(api_key),
                                       params={"pageSize": "1", "includeAuthor": "false"})
                    if cr.status_code == 200:
                        cutoff_unmet = safe_int((cr.json() or {}).get("totalRecords"))
                except (httpx.HTTPError, OSError, ValueError, TypeError):
                    cutoff_unmet = 0
                ver = await _servarr.fetch_version(cli, base, api_key, api_version="v1")
        except (httpx.HTTPError, OSError) as e:  # noqa: BLE001
            print(f"[{self.slug}] error: fetch host={host_id} url={author_url} "
                  f"failed — {type(e).__name__}: {e}")
            raise RuntimeError(f"upstream fetch failed: {type(e).__name__}: {e}")
        if r.status_code != 200:
            print(f"[{self.slug}] error: fetch host={host_id} url={r.request.url} "
                  f"returned HTTP {r.status_code} (check the chip URL points at "
                  f"the {self.label} root, e.g. https://{self.slug}.example.com)")
            if r.status_code in (401, 403):
                raise RuntimeError(f"upstream auth failed: HTTP {r.status_code} "
                                   f"(check api_key) — {author_url}")
            raise RuntimeError(f"upstream returned HTTP {r.status_code} for {author_url}")
        try:
            authors = r.json()
        except (ValueError, TypeError):  # noqa: BLE001
            raise RuntimeError("upstream returned non-JSON")
        if not isinstance(authors, list):
            authors = []
        total = len(authors)
        monitored = 0
        books_have = 0
        books_total = 0
        size_bytes = 0.0
        # Monitored authors not fully downloaded (some monitored books missing) —
        # the "authors" half of the missing-books-vs-authors split.
        authors_incomplete = 0
        for a in authors:
            if not isinstance(a, dict):
                continue
            st = as_dict(a.get("statistics"))
            a_files = safe_int(st.get("bookFileCount"))
            a_books = safe_int(st.get("bookCount"))
            books_have += a_files
            books_total += a_books
            size_bytes += safe_float(st.get("sizeOnDisk"))
            if a.get("monitored"):
                monitored += 1
                if a_books > 0 and a_files < a_books:
                    authors_incomplete += 1
        books_pct = int(round(books_have / books_total * 100)) if books_total > 0 else 0
        library_size_gb = round(size_bytes / _servarr.GIB, 1)
        disk_free_gb, disk_total_gb = _servarr.primary_disk(disks)
        # Books releasing TODAY — one cheap calendar call, the card's "Today" chip.
        calendar_today = await _servarr.fetch_today_calendar_count(
            host_row, chip, api_version="v1", app_label=self.label)
        # Book releases in the last 7 days (one calendar fetch). Tolerated (0).
        releases_this_week = await self._fetch_releases_this_week(host_row, chip)
        out: dict[str, Any] = {
            "available": True,
            **self.format_counts(authors),
            "authors_total": total,
            "monitored": monitored,
            "missing": safe_int(missing),
            "authors_incomplete": safe_int(authors_incomplete),
            "cutoff_unmet": safe_int(cutoff_unmet),
            "calendar_today": safe_int(calendar_today),
            "releases_this_week": safe_int(releases_this_week),
            "books_have": books_have,
            "books_total": books_total,
            "books_pct": books_pct,
            "library_size_gb": library_size_gb,
            "queue": safe_int(queue),
            "disk_free_gb": disk_free_gb,
            "disk_total_gb": disk_total_gb,
            "disks": disks,
            "health_issues": safe_int(health_issues),
            "health_messages": health_messages,
            "version": ver,
            "fetched_at": int(now),
            # Library-growth + missing-backlog + disk-free-runway trend from the
            # shared servarr_samples retention table (drawer-only chart). Tolerated
            # on failure — the card renders fine without it.
            "trend": self._safe_trend(host_id, service_idx),
        }
        print(f"[{self.slug}] INFO fetched host={host_id} authors={total} books={books_total} "
              f"monitored={monitored} missing={out['missing']} incomplete={out['authors_incomplete']} "
              f"cutoff_unmet={out['cutoff_unmet']} releases_week={out['releases_this_week']} "
              f"have={books_have} size_gb={library_size_gb} queue={out['queue']} "
              f"mounts={len(disks)} disk_free_gb={disk_free_gb} "
              f"health={out['health_issues']}")
        self.cache[cache_key(host_id, service_idx)] = (now, out)
        return out

    def _safe_trend(self, host_id: str, service_idx: int) -> dict:
        """Best-effort library / backlog / disk trend from the shared *arr sampler.
        Returns the ``trend_summary`` dict, or ``{}`` on any failure (a missing
        sampler / empty table must never fail the card)."""
        try:
            from logic.apps import servarr_sampler  # noqa: PLC0415
            return servarr_sampler.trend_summary(str(host_id or ""), int(service_idx or 0))
        except Exception as e:  # noqa: BLE001
            print(f"[{self.slug}] warning: trend_summary failed — {type(e).__name__}: {e}")
            return {}

    def peek_latest(self, host_id: str, service_idx: int) -> Optional[dict]:
        """Cache-only peek (no upstream call) for the AI context's
        ``app_skills[].last``."""
        data = peek_cache(self.cache, host_id, service_idx)
        if not isinstance(data, dict) or not data.get("available"):
            return None
        return {
            "authors_total": safe_int(data.get("authors_total")),
            "monitored": safe_int(data.get("monitored")),
            "missing": safe_int(data.get("missing")),
            "authors_incomplete": safe_int(data.get("authors_incomplete")),
            "cutoff_unmet": safe_int(data.get("cutoff_unmet")),
            "releases_this_week": safe_int(data.get("releases_this_week")),
            "books_have": safe_int(data.get("books_have")),
            "books_total": safe_int(data.get("books_total")),
            "library_size_gb": safe_float(data.get("library_size_gb")),
            "queue": safe_int(data.get("queue")),
            "disk_free_gb": safe_float(data.get("disk_free_gb")),
            "disks": as_list(data.get("disks")),
            "health_issues": safe_int(data.get("health_issues")),
            "version": data.get("version") or "",
            "fetched_at": safe_int(data.get("fetched_at")),
        }

    async def run_skill(self, skill_id: str, host_row: dict, chip: dict, *,
                        host_id: Optional[str] = None,
                        service_idx: Optional[int] = None,
                        arg: Optional[str] = None,
                        actor_username: Optional[str] = None, **_kw) -> dict:
        """Dispatch one of this app's SKILLS. Raises ValueError on an unknown
        skill id. ``arg`` carries the free-form author name. ``actor_username`` is
        the invoking user — used to render dates in their Settings -> Profile ->
        Formats date format."""
        if skill_id == f"{self.slug}_status":
            return await self._status_skill(host_row, chip, host_id=host_id,
                                       service_idx=service_idx)
        if skill_id == f"{self.slug}_upcoming":
            return await self._upcoming_skill(host_row, chip, host_id=host_id,
                                         actor_username=actor_username)
        if skill_id == f"{self.slug}_queue":
            return await self._queue_skill(host_row, chip, host_id=host_id)
        if skill_id == f"{self.slug}_queue_delete":
            return await _servarr.queue_delete_skill(host_row, chip, arg=arg,
                                                     app_label=self.label, api_version="v1",
                                                     host_id=host_id)
        if skill_id == f"{self.slug}_queue_blocklist_search":
            return await _servarr.queue_blocklist_search_skill(
                host_row, chip, arg=arg, app_label=self.label, api_version="v1",
                parent_id_field="bookId", search_command="BookSearch",
                search_ids_field="bookIds", host_id=host_id)
        if skill_id == f"{self.slug}_author_info":
            return await self._author_info_skill(host_row, chip, arg=arg, host_id=host_id)
        if skill_id == f"{self.slug}_add_author":
            return await self._add_author_skill(host_row, chip, arg=arg, host_id=host_id)
        if skill_id == f"{self.slug}_remove_author":
            return await self._remove_author_skill(host_row, chip, arg=arg, host_id=host_id)
        if skill_id == f"{self.slug}_search_author":
            return await self._search_author_skill(host_row, chip, arg=arg, host_id=host_id)
        if skill_id == f"{self.slug}_search_missing":
            return await _servarr.command_skill(host_row, chip, app_label=self.label, api_version="v1", command="MissingBookSearch",
                                        started_msg="🔍 Started a search for all monitored "
                                                    f"missing books on {self.label}.",
                                        host_id=host_id)
        if skill_id == f"{self.slug}_search_cutoff_unmet":
            return await _servarr.command_skill(host_row, chip, app_label=self.label, api_version="v1", command="CutoffUnmetBookSearch",
                                        started_msg="📈 Started a search for quality upgrades "
                                                    f"(cutoff-unmet books) on {self.label}.",
                                        host_id=host_id)
        if skill_id == f"{self.slug}_refresh":
            return await _servarr.command_skill(host_row, chip, app_label=self.label, api_version="v1", command="RefreshAuthor",
                                        started_msg="🔄 Started a library refresh & disk "
                                                    f"scan on {self.label}.",
                                        host_id=host_id)
        if skill_id == f"{self.slug}_check_update":
            return await _servarr.check_update_skill(host_row, chip, app_label=self.label,
                                                     api_version="v1", host_id=host_id,
                                                     actor_username=actor_username)
        if skill_id == f"{self.slug}_update":
            return await _servarr.app_update_skill(host_row, chip, app_label=self.label,
                                                   api_version="v1", host_id=host_id)
        raise ValueError(f"unknown skill: {skill_id!r}")

    async def calendar_items(self, host_row: dict, chip: dict, *,
                             start: str, end: str) -> list[dict]:
        """Normalised upcoming-BOOK rows for the release-calendar widget — one row
        per the app ``/api/v1/calendar`` entry (``includeAuthor``) in the window:
        ``{date, title (book), subtitle (author), type, ...}``. Never raises
        (returns [] on any failure)."""
        raw = await _servarr.fetch_calendar(host_row, chip, api_version="v1",
                                            start=start, end=end, app_label=self.label,
                                            extra_params={"includeAuthor": "true"})
        web = _servarr.resolve_base_url(host_row, chip)
        out: list[dict] = []
        seen: set[tuple[str, str, str]] = set()
        for book in raw:
            if not isinstance(book, dict):
                continue
            when = str(book.get("releaseDate") or "")[:10]
            auth = as_dict(book.get("author"))
            author = str(auth.get("authorName") or "").strip()
            title = str(book.get("title") or "").strip()
            if not when or not (author or title):
                continue
            # One book can be there twice, as an e-book and as an audiobook.
            if (when, title, author) in seen:
                continue
            seen.add((when, title, author))
            page = str(auth.get(self.AUTHOR_PAGE) or "").strip()
            app_path = (f"/author/{page}" if page else "")
            out.append({
                "date": when,
                "title": title or author,
                "subtitle": author if title else "",
                "type": "book",
                "service_slug": self.slug,
                "poster": _servarr.poster_proxy_path(book),
                "poster_proxy": True,
                "overview": _servarr.clamp_overview(book.get("overview") or auth.get("overview")),
                "runtime": 0,
                "time": "",
                # See radarr.calendar_items — app_path lets the widget rebuild the
                # deep link against a friendly reverse-proxy URL override.
                "app_url": ((web + app_path) if (web and app_path) else web),
                "app_path": app_path,
                "imdb_url": "",
                "tmdb_url": "",
            })
        return out

    # noinspection DuplicatedCode
    async def _status_skill(self, host_row: dict, chip: dict, *,
                            host_id: Optional[str] = None,
                            service_idx: Optional[int] = None) -> dict:
        """Read-only: live-fetch the current library summary (force-bypasses the
        cache). Never raises."""
        print(f"[{self.slug}] INFO {self.slug}_status host={host_id} svc_idx={service_idx} (live fetch)")
        try:
            data = await self.fetch_data(host_row, chip,
                                    host_id=str(host_id or ""),
                                    service_idx=int(service_idx or 0),
                                    force=True)
        except (ValueError, RuntimeError) as e:
            print(f"[{self.slug}] warning: {self.slug}_status host={host_id} could not fetch — {e}")
            return {"ok": False, "detail": str(e), "status": 0}
        total = safe_int(data.get("authors_total"))
        monitored = safe_int(data.get("monitored"))
        missing = safe_int(data.get("missing"))
        authors_incomplete = safe_int(data.get("authors_incomplete"))
        cutoff_unmet = safe_int(data.get("cutoff_unmet"))
        releases_this_week = safe_int(data.get("releases_this_week"))
        books_have = safe_int(data.get("books_have"))
        books_total = safe_int(data.get("books_total"))
        books_pct = safe_int(data.get("books_pct"))
        library_size_gb = safe_float(data.get("library_size_gb"))
        queue = safe_int(data.get("queue"))
        free_gb = safe_float(data.get("disk_free_gb"))
        health = safe_int(data.get("health_issues"))
        disks = as_list(data.get("disks"))
        health_messages = as_list(data.get("health_messages"))
        lines = [
            f"📚 Authors: {total:,}",
            f"📁 Monitored: {monitored:,}",
        ]
        if books_total:
            lines.append(f"📖 Books: {books_have:,} / {books_total:,} ({books_pct}%)")
        for name, have_key, total_key in self.FORMATS:
            lines.append(f"   {name}: {safe_int(data.get(have_key)):,} / {safe_int(data.get(total_key)):,}")
        lines.append(f"{'❓' if missing else '✅'} Missing books: {missing:,}")
        if authors_incomplete:
            lines.append(f"👤 Incomplete authors: {authors_incomplete:,}")
        if releases_this_week:
            lines.append(f"🆕 Published this week: {releases_this_week:,}")
        if cutoff_unmet:
            lines.append(f"📉 Below quality cutoff: {cutoff_unmet:,}")
        if library_size_gb > 0:
            lines.append(f"📦 Library size: {_servarr.fmt_size_gib(library_size_gb)}")
        lines.append(f"⬇️ Downloading: {queue:,}")
        # Compact storage summary for the text surfaces (AI / Telegram); the web
        # drawer renders the per-mount CARDS from the result's `disks` field.
        storage_line = _servarr.storage_summary_line(disks, free_gb)
        if storage_line:
            lines.append(storage_line)
        lines.append(f"{'⚠️' if health else '✅'} Health issues: {health:,}")
        for msg in health_messages[:3]:
            if msg:
                lines.append(f"   • {msg}")
        return {
            "ok": True,
            "detail": "\n".join(lines),
            "status": 200,
            "authors_total": total, "monitored": monitored, "missing": missing,
            "cutoff_unmet": cutoff_unmet, "books_have": books_have,
            "books_total": books_total, "library_size_gb": library_size_gb,
            "queue": queue, "disk_free_gb": free_gb, "disks": disks,
            "health_issues": health, "health_messages": health_messages,
        }

    # noinspection DuplicatedCode
    async def _upcoming_skill(self, host_row: dict, chip: dict, *,
                              host_id: Optional[str] = None,
                              actor_username: Optional[str] = None) -> dict:
        """Read-only: the next ~30 days of upcoming book releases from
        ``/api/v1/calendar``. Never raises."""
        api_key, base, err = _servarr.resolve_skill_target(host_row, chip, self.label)
        if err:
            return err
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        params = {
            "start": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end": (now + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "unmonitored": "false", "includeAuthor": "true",
        }
        print(f"[{self.slug}] INFO {self.slug}_upcoming host={host_id} (live fetch)")
        try:
            async with AppClient(verify=False, timeout=15.0,
                                 follow_redirects=True) as cli:
                r = await cli.get(base + "/api/v1/calendar",
                                  headers=_servarr.headers(api_key), params=params)
        except (httpx.HTTPError, OSError) as e:  # noqa: BLE001
            return {"ok": False, "status": 0, "detail": f"calendar fetch failed: {type(e).__name__}: {e}"}
        if r.status_code in (401, 403):
            return {"ok": False, "status": r.status_code, "detail": "auth failed (check api_key)"}
        if r.status_code != 200:
            return {"ok": False, "status": r.status_code, "detail": f"HTTP {r.status_code}"}
        try:
            items = r.json()
        except (ValueError, TypeError):
            return {"ok": False, "status": 502, "detail": "non-JSON from upstream"}
        if not isinstance(items, list):
            items = []
        lines = []
        for bk in items[:12]:
            if not isinstance(bk, dict):
                continue
            au = as_dict(bk.get("author"))
            author = str(au.get("authorName") or "?").strip()
            book = str(bk.get("title") or "?").strip()
            when = str(bk.get("releaseDate") or "")[:10]
            when_fmt = _servarr.fmt_release_date(when, actor_username)
            lines.append(f"• {author} — {book}" + (f" ({when_fmt})" if when_fmt else ""))
        if not lines:
            return {"ok": True, "status": 200,
                    "detail": "📚 No book releases in the next 30 days."}
        return {"ok": True, "status": 200,
                "detail": "📚 Upcoming books (next 30 days):\n" + "\n".join(lines)}

    # noinspection DuplicatedCode
    async def _queue_skill(self, host_row: dict, chip: dict, *,
                           host_id: Optional[str] = None) -> dict:
        """Read-only: what's currently downloading + progress from
        ``/api/v1/queue``. Never raises."""
        api_key, base, err = _servarr.resolve_skill_target(host_row, chip, self.label)
        if err:
            return err
        print(f"[{self.slug}] INFO {self.slug}_queue host={host_id} (live fetch)")
        try:
            async with AppClient(verify=False, timeout=20.0,
                                 follow_redirects=True) as cli:
                r = await cli.get(base + "/api/v1/queue", headers=_servarr.headers(api_key),
                                  params={"pageSize": "20", "includeAuthor": "true",
                                          "includeBook": "true"})
                if r.status_code in (401, 403):
                    return {"ok": False, "status": r.status_code, "detail": "auth failed (check api_key)"}
                if r.status_code != 200:
                    return {"ok": False, "status": r.status_code, "detail": f"HTTP {r.status_code}"}
                try:
                    body = r.json()
                except (ValueError, TypeError):
                    return {"ok": False, "status": 502, "detail": "non-JSON from upstream"}
                records = body.get("records") if isinstance(body, dict) else None
                records = records if isinstance(records, list) else []
                if not records:
                    return {"ok": True, "status": 200, "detail": "⬇️ Nothing is downloading right now."}
                lines = []
                # Structured rows for the SPA's rich skill-result card — SAME
                # {title, subtitle, poster, progress} + per-row delete contract the
                # rest of the *arr family's download queues use. The queue record
                # embeds the `book` + `author` (includeBook / includeAuthor=true);
                # the poster is resolved most-reliable-first (re-fetch + Open Library
                # fallback) because the embed frequently trims the book's images.
                rich: list[dict] = []
                for q in records[:12]:
                    if not isinstance(q, dict):
                        continue
                    au = as_dict(q.get("author"))
                    bk = as_dict(q.get("book"))
                    author = str(au.get("authorName") or "?").strip()
                    book = str(bk.get("title") or q.get("title") or "").strip()
                    total = safe_float(q.get("size"))
                    left = safe_float(q.get("sizeleft"))
                    pct = int(round((1 - left / total) * 100)) if total > 0 else 0
                    st = str(q.get("status") or "").strip().lower()
                    label = f"{author}" + (f" — {book}" if book else "")
                    lines.append(f"• {label} — {pct}%"
                                 + (f" ({st})" if st and st != "downloading" else ""))
                    row: "dict[str, Any]" = {
                        "title": label,
                        "subtitle": f"{pct}%" + (f" · {st}" if st and st != "downloading" else ""),
                        "poster": await self._book_poster(cli, base, api_key, bk, au),
                        "poster_proxy": True,
                        "progress": pct}
                    qid = safe_int(q.get("id"))
                    if qid:
                        # Remove-from-queue + blocklist-&-search (the stuck-grab
                        # fix). The blocklist arg carries the parent bookId so the
                        # re-search needs no extra queue lookup.
                        pid = safe_int(q.get("bookId"))
                        row["row_actions"] = [
                            {"skill_id": f"{self.slug}_queue_delete", "arg": str(qid),
                             "icon": "trash-2", "destructive": True,
                             "confirm_i18n": f"apps.{self.slug}.queue_delete_confirm",
                             "title_i18n": f"apps.{self.slug}.queue_delete_title"},
                            {"skill_id": f"{self.slug}_queue_blocklist_search",
                             "arg": f"{qid}:{pid}", "icon": "refresh-cw",
                             "destructive": True,
                             "confirm_i18n": f"apps.{self.slug}.blocklist_search_confirm",
                             "title_i18n": f"apps.{self.slug}.blocklist_search_title"},
                        ]
                    rich.append(row)
        except (httpx.HTTPError, OSError) as e:  # noqa: BLE001
            return {"ok": False, "status": 0, "detail": f"queue fetch failed: {type(e).__name__}: {e}"}
        if rich:
            _b0 = as_dict(records[0].get("book"))
            print(f"[{self.slug}] INFO queue posters host={host_id} "
                  f"first_poster={rich[0].get('poster') or 'none'!r} "
                  f"book_images=[{_servarr.image_debug(_b0)}]")
        return {"ok": True, "status": 200,
                "detail": f"⬇️ Downloading ({len(records)}):\n" + "\n".join(lines),
                "count": len(records), "count_i18n": "apps.skills.downloading_count",
                "items": rich}

    # noinspection DuplicatedCode
    async def _author_lookup(self, cli: httpx.AsyncClient, base: str, api_key: str,
                              query: str) -> Optional[dict]:
        """Resolve an author via the app's Goodreads-backed lookup
        (``/api/v1/author/lookup?term=<name>``). Returns the author dict (which
        carries ``id > 0`` when already in the library) or ``None``."""
        return await _servarr.lookup_first(cli, base + "/api/v1/author/lookup", api_key,
                                           (query or "").strip(), id_field="foreignAuthorId")

    # noinspection DuplicatedCode
    async def _author_info_skill(self, host_row: dict, chip: dict, *,
                                 arg: Optional[str] = None,
                                 host_id: Optional[str] = None) -> dict:
        """Read-only: is ``<author>`` in the library, monitored, how complete? Looks
        it up in ``/api/v1/author``. Never raises."""
        query = (arg or "").strip()
        if not query:
            return {"ok": False, "status": 0, "detail": "no author name given — which author?"}
        api_key, base, err = _servarr.resolve_skill_target(host_row, chip, self.label)
        if err:
            return err
        print(f"[{self.slug}] INFO {self.slug}_author_info host={host_id} query={query!r}")
        try:
            async with AppClient(verify=False, timeout=20.0,
                                 follow_redirects=True) as cli:
                r = await cli.get(base + "/api/v1/author", headers=_servarr.headers(api_key))
        except (httpx.HTTPError, OSError) as e:  # noqa: BLE001
            return {"ok": False, "status": 0, "detail": f"lookup failed: {type(e).__name__}: {e}"}
        if r.status_code in (401, 403):
            return {"ok": False, "status": r.status_code, "detail": "auth failed (check api_key)"}
        if r.status_code != 200:
            return {"ok": False, "status": r.status_code, "detail": f"HTTP {r.status_code}"}
        try:
            authors = r.json()
        except (ValueError, TypeError):
            return {"ok": False, "status": 502, "detail": "non-JSON from upstream"}
        a = _find_in_library(authors, query)
        if not a:
            return {"ok": True, "status": 200,
                    "detail": f"❓ “{query}” is not in your {self.label} library. (Ask me to add it.)"}
        label = str(a.get("authorName") or query)
        monitored = bool(a.get("monitored"))
        stats = as_dict(a.get("statistics"))
        have = safe_int(stats.get("bookFileCount"))
        total_books = safe_int(stats.get("bookCount"))
        pct = safe_int(stats.get("percentOfBooks"))
        size_gib = safe_float(stats.get("sizeOnDisk")) / _servarr.GIB
        lines = [
            f"📚 {label}",
            "📁 Monitored" if monitored else "🚫 Not monitored",
            f"📖 Books: {have:,} / {total_books:,}" + (f" ({pct}%)" if total_books else ""),
        ]
        if size_gib > 0:
            lines.append(f"💾 {_servarr.fmt_size_gib(size_gib)}")
        return {"ok": True, "status": 200, "detail": "\n".join(lines)}

    # noinspection DuplicatedCode
    async def _add_author_skill(self, host_row: dict, chip: dict, *,
                                arg: Optional[str] = None,
                                host_id: Optional[str] = None) -> dict:
        """Action skill: add an author BY NAME. Looks it up, resolves the profiles
        and the root folder (``_add_settings``), then POSTs the
        author with ``addOptions.searchForMissingBooks``.
        Already-in-library is a friendly ok. Never raises."""
        query = (arg or "").strip()
        if not query:
            return {"ok": False, "status": 0,
                    "detail": "no author name given — tell me which author to add"}
        api_key, base, err = _servarr.resolve_skill_target(host_row, chip, self.label)
        if err:
            return err
        label = query
        try:
            async with AppClient(verify=False, timeout=25.0,
                                 follow_redirects=True) as cli:
                author = await self._author_lookup(cli, base, api_key, query)
                if not author:
                    return {"ok": False, "status": 404,
                            "detail": f"no author found matching “{query}”"}
                label = str(author.get("authorName") or query)
                if safe_int(author.get("id")) > 0:
                    return {"ok": True, "status": 200,
                            "detail": f"📚 {label} is already in your {self.label} library."}
                settings, why = await self._add_settings(cli, base, api_key)
                if why:
                    return {"ok": False, "status": 0, "detail": why}
                payload = dict(author)
                payload.update({
                    **settings,
                    "monitored": True,
                    "addOptions": {"searchForMissingBooks": True, "monitor": "all"},
                })
                print(f"[{self.slug}] INFO {self.slug}_add_author host={host_id} name={label!r} "
                      f"settings={settings}")
                pr = await cli.post(base + "/api/v1/author",
                                    headers=_servarr.headers(api_key), json=payload)
        except (httpx.HTTPError, OSError) as e:  # noqa: BLE001
            return {"ok": False, "status": 0, "detail": f"add failed: {type(e).__name__}: {e}"}
        if pr.status_code == 202:
            return {"ok": True, "status": 202,
                    "detail": f"📚 {self.label} accepted {label} and is still loading the list of books."}
        if pr.status_code in (200, 201):
            return {"ok": True, "status": pr.status_code,
                    "detail": f"📚 Added {label} to {self.label} — searching for books now."}
        if pr.status_code in (401, 403):
            return {"ok": False, "status": pr.status_code, "detail": "auth failed (check api_key)"}
        try:
            _body = (pr.text or "")[:200]
        except (ValueError, TypeError):
            _body = ""
        if pr.status_code == 400 and re.search("exist|already", _body, re.I):
            return {"ok": True, "status": 200,
                    "detail": f"📚 {label} is already in your {self.label} library."}
        return {"ok": False, "status": pr.status_code,
                "detail": f"{self.label} returned HTTP {pr.status_code} adding {label}"
                          + (f" — {_body}" if _body else "")}

    # noinspection DuplicatedCode
    async def _remove_author_skill(self, host_row: dict, chip: dict, *,
                                   arg: Optional[str] = None,
                                   host_id: Optional[str] = None) -> dict:
        """DESTRUCTIVE action skill: remove an author BY NAME from the the app
        library. Files on disk are KEPT (``deleteFiles=false``). Never raises."""
        query = (arg or "").strip()
        if not query:
            return {"ok": False, "status": 0,
                    "detail": "no author name given — tell me which author to remove"}
        api_key, base, err = _servarr.resolve_skill_target(host_row, chip, self.label)
        if err:
            return err
        try:
            async with AppClient(verify=False, timeout=20.0,
                                 follow_redirects=True) as cli:
                r = await cli.get(base + "/api/v1/author", headers=_servarr.headers(api_key))
                if r.status_code in (401, 403):
                    return {"ok": False, "status": r.status_code, "detail": "auth failed (check api_key)"}
                if r.status_code != 200:
                    return {"ok": False, "status": r.status_code, "detail": f"HTTP {r.status_code}"}
                try:
                    authors = r.json()
                except (ValueError, TypeError):
                    return {"ok": False, "status": 502, "detail": "non-JSON from upstream"}
                a, no_match = _servarr.pick_title(authors, query, what=f"author in {self.label}",
                                                  id_field="foreignAuthorId", title_field="authorName")
                if a is None:
                    return no_match
                aid = safe_int(a.get("id"))
                label = str(a.get("authorName") or query)
                print(f"[{self.slug}] INFO {self.slug}_remove_author host={host_id} id={aid} name={label!r}")
                dr = await cli.delete(base + f"/api/v1/author/{aid}",
                                      headers=_servarr.headers(api_key),
                                      params={"deleteFiles": "false",
                                              "addImportListExclusion": "false",
                                              **self.REMOVE_PARAMS})
        except (httpx.HTTPError, OSError) as e:  # noqa: BLE001
            return {"ok": False, "status": 0, "detail": f"remove failed: {type(e).__name__}: {e}"}
        if dr.status_code in (200, 202, 204):
            return {"ok": True, "status": 200,
                    "detail": f"🗑️ Removed {label} from {self.label} (files on disk kept)."}
        if dr.status_code in (401, 403):
            return {"ok": False, "status": dr.status_code, "detail": "auth failed (check api_key)"}
        return {"ok": False, "status": dr.status_code,
                "detail": f"{self.label} returned HTTP {dr.status_code} removing {label}"}

    # noinspection DuplicatedCode
    async def _search_author_skill(self, host_row: dict, chip: dict, *,
                                   arg: Optional[str] = None,
                                   host_id: Optional[str] = None) -> dict:
        """Action skill: trigger a release search for ONE author already in the
        library (``POST /api/v1/command {name: AuthorSearch, authorId: id}``). Looks
        the author up by name first; not-in-library is a friendly hint to add it.
        Non-destructive (queues a background search). Never raises."""
        query = (arg or "").strip()
        if not query:
            return {"ok": False, "status": 0,
                    "detail": "no author name given — which author should I search for?"}
        api_key, base, err = _servarr.resolve_skill_target(host_row, chip, self.label)
        if err:
            return err
        try:
            async with AppClient(verify=False, timeout=20.0,
                                 follow_redirects=True) as cli:
                r = await cli.get(base + "/api/v1/author", headers=_servarr.headers(api_key))
                if r.status_code in (401, 403):
                    return {"ok": False, "status": r.status_code, "detail": "auth failed (check api_key)"}
                if r.status_code != 200:
                    return {"ok": False, "status": r.status_code, "detail": f"HTTP {r.status_code}"}
                try:
                    authors = r.json()
                except (ValueError, TypeError):
                    return {"ok": False, "status": 502, "detail": "non-JSON from upstream"}
                a = _find_in_library(authors, query)
                if not a:
                    return {"ok": True, "status": 200,
                            "detail": f"❓ “{query}” is not in your {self.label} library yet. "
                                      f"(Ask me to add it — that searches automatically.)"}
                aid = safe_int(a.get("id"))
                label = str(a.get("authorName") or query)
                print(f"[{self.slug}] INFO {self.slug}_search_author host={host_id} id={aid} name={label!r}")
                pr = await cli.post(base + "/api/v1/command",
                                    headers=_servarr.headers(api_key),
                                    json={"name": "AuthorSearch", "authorId": aid})
        except (httpx.HTTPError, OSError) as e:  # noqa: BLE001
            return {"ok": False, "status": 0, "detail": f"search failed: {type(e).__name__}: {e}"}
        if pr.status_code in (200, 201):
            return {"ok": True, "status": pr.status_code,
                    "detail": f"🔍 Started a book search for {label} on {self.label}."}
        if pr.status_code in (401, 403):
            return {"ok": False, "status": pr.status_code, "detail": "auth failed (check api_key)"}
        return {"ok": False, "status": pr.status_code,
                "detail": f"{self.label} returned HTTP {pr.status_code} searching for {label}"}

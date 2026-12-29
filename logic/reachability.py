"""How long a host has been continuously reachable, from probe history.

Routers, ONTs and other appliances that OmniGrid watches only with Ping and
the HTTP probe never report an uptime of their own, so the Hosts view's
uptime column stayed "—" for them. Their probe history still says something
honest: "answering without a break since <ts>". This module derives that.

It is NOT device uptime and is never presented as one — a reboot that fits
between two probe ticks is invisible to it, and a probe blip (one tick with
every ping lost) resets it. The SPA labels it "reachable for" and only
falls back to it when no provider reported a real uptime.

Sources, in order of preference per host:

1. ``ping_samples`` — one row per tick, ``alive`` 0/1.
2. ``host_http_samples`` — one row per URL per tick. A tick counts as
   reachable when ANY URL got an HTTP response at all (``status_code`` set):
   a 401 or 503 still proves the device is up; only a connect / DNS / TLS
   failure does not.

The streak ends at the newest failing tick OR at a gap in the history longer
than ``_GAP_TICKS`` sample intervals (the probe was switched off, or OmniGrid
itself was down long enough that "no failure seen" stops meaning "up"). When
the walk runs out of history without meeting either, the result is flagged
``capped`` — "at least this long" — because retention, not the host, ended
the streak.

The map is rebuilt at most once per ping interval (the data only changes when
a probe ticks), on a background thread, so the per-row lookup in the Hosts API
is a dict read and never a query on the request path.
"""
from __future__ import annotations

import threading
import time
from typing import Iterable, Optional

from logic import tuning
from logic.db import db_conn
from logic.tuning import Tunable

# A gap longer than this many sample intervals breaks the streak. Three
# tolerates a slow or skipped tick (a redeploy, a busy event loop) without
# claiming continuity across a probe that was actually switched off.
_GAP_TICKS = 3

_lock = threading.Lock()
# ``silent``: host_id -> (when it last answered, or how far back it was asked if
# it never did; True for the second), for the hosts not answering now.
_cache: dict = {"ts": 0.0, "map": {}, "building": False, "silent": {}}


def streak_start(
    samples_newest_first: Iterable[tuple[int, bool]],
    *,
    now: float,
    max_gap_s: float,
) -> Optional[tuple[int, bool]]:
    """Return ``(since_ts, capped)`` for one host's samples, or ``None``.

    ``None`` means "not currently reachable, or no recent evidence": the
    newest sample failed, or it is older than ``max_gap_s`` (the probe
    stopped). ``capped`` is True when the history ran out before any
    failure or gap — the true streak may be longer.
    """
    it = iter(samples_newest_first)
    first = next(it, None)
    if first is None:
        return None
    newest_ts, newest_ok = first
    if not newest_ok or (now - newest_ts) > max_gap_s:
        return None
    since: int = newest_ts
    for ts, ok in it:
        if not ok or (since - ts) > max_gap_s:
            return since, False
        since = ts
    return since, True


def _walk(rows, now: float, max_gap_s: float, source: str, out: dict, silent: dict) -> None:
    """Group ``(host_id, ts, ok)`` rows (host-grouped, newest first) and
    record each host's streak in ``out`` unless it already has one. A host
    whose newest sample is current and failed is recorded as ``None``."""
    cur: Optional[str] = None
    buf: list[tuple[int, bool]] = []

    def flush() -> None:
        if cur is None or out.get(cur):
            return
        res = streak_start(buf, now=now, max_gap_s=max_gap_s)
        if res is not None:
            out[cur] = {"since_ts": res[0], "capped": res[1], "source": source}
        elif now - buf[0][0] <= max_gap_s:
            out[cur] = None
            answered = next((ts for ts, ok in buf if ok), None)
            seen = (buf[-1][0], True) if answered is None else (answered, False)
            silent[cur] = max(silent.get(cur, seen), seen)

    for host_id, ts, ok in rows:
        if host_id != cur:
            flush()
            cur, buf = host_id, []
        buf.append((int(ts), bool(ok)))
    flush()


def _build(now: float) -> dict:
    from logic.ping_sampler import sample_interval_seconds as _ping_iv
    days = tuning.tuning_int(Tunable.STATS_HISTORY_DAYS)
    cutoff = int(now - days * 86400)
    out: dict = {}
    silent: dict = {}
    with db_conn() as c:
        ping_rows = c.execute(
            "SELECT host_id, ts, alive FROM ping_samples "
            "WHERE ts >= ? ORDER BY host_id, ts DESC",
            (cutoff,),
        ).fetchall()
        _walk(((r[0], r[1], r[2]) for r in ping_rows),
              now, _GAP_TICKS * _ping_iv(), "ping", out, silent)
        http_rows = c.execute(
            "SELECT host_id, ts, MAX(status_code IS NOT NULL) "
            "FROM host_http_samples WHERE ts >= ? "
            "GROUP BY host_id, ts ORDER BY host_id, ts DESC",
            (cutoff,),
        ).fetchall()
        http_iv = tuning.resolve_provider_interval(Tunable.HTTP_PROBE_SAMPLE_INTERVAL_SECONDS)
        _walk(((r[0], r[1], r[2]) for r in http_rows),
              now, _GAP_TICKS * http_iv, "http", out, silent)
    _cache["silent"] = {h: seen for h, seen in silent.items() if not out.get(h)}
    return out


def _rebuild() -> None:
    """Background rebuild of the map (runs on a worker thread)."""
    now = time.time()
    try:
        fresh = _build(now)
    except Exception as e:  # noqa: BLE001 — a display aid must not fail anything
        print(f"[reachability] rebuild failed: {type(e).__name__}: {e}")
        fresh = None
    with _lock:
        _cache["ts"] = now
        if fresh is not None:
            _cache["map"] = fresh
        _cache["building"] = False


def reachable_map() -> dict:
    """``{host_id: {since_ts, capped, source}}`` for every host that is
    reachable right now by its probe history; ``None`` for one that was asked
    just now and did not answer. A host without a current sample is missing.

    NEVER queries on the caller's thread. This is read from
    ``_shape_host_api_row`` inside async request handlers, and the rebuild
    is a 150–190 ms scan of a week of samples — done inline it stalled the
    whole event loop (every other request) once per ping interval. When
    the map is older than one ping interval, a single background thread
    rebuilds it and this call returns the current map at once; the new
    values show on the next poll. Until the first build completes the map
    is empty, which reads as "no streak" — the same as no data.
    """
    now = time.time()
    try:
        from logic.ping_sampler import sample_interval_seconds as _ping_iv
        ttl = _ping_iv()
    except Exception:  # noqa: BLE001 — never let a tunable read break a row
        ttl = 60
    with _lock:
        current = _cache["map"]
        if now - _cache["ts"] < ttl or _cache.get("building"):
            return current
        _cache["building"] = True
    threading.Thread(target=_rebuild, name="reachability-rebuild", daemon=True).start()
    return current


def answering(host_id: str) -> Optional[bool]:
    """Did the host answer its latest ping / HTTP probe? ``None`` when there is
    no current sample to tell from."""
    known = reachable_map()
    return bool(known[host_id]) if host_id in known else None


def for_host(host_id: str, now: Optional[float] = None) -> dict:
    """Row fields for one host: ``reachable_for_s`` (seconds, server
    clock), ``reachable_capped`` and ``reachable_source``. All empty when
    the host has no current streak."""
    entry = reachable_map().get(host_id) if host_id else None
    if not entry:
        return {"reachable_for_s": 0, "reachable_capped": False, "reachable_source": ""}
    t = time.time() if now is None else now
    return {
        "reachable_for_s": max(0, int(t - entry["since_ts"])),
        "reachable_capped": bool(entry["capped"]),
        "reachable_source": entry["source"],
    }


def silence(host_id: str, now: Optional[float] = None) -> dict:
    """Row fields for a host that does not answer: ``no_answer_for_s`` and
    ``no_answer_capped`` ("at least": it answered nothing in all the history
    kept). Zero for one that answers or isn't asked."""
    seen = _cache.get("silent", {}).get(host_id)
    if not seen:
        return {"no_answer_for_s": 0, "no_answer_capped": False}
    t = time.time() if now is None else now
    return {"no_answer_for_s": max(0, int(t - seen[0])), "no_answer_capped": seen[1]}

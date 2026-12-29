"""Which stored disk readings belong to the disk a host's page shows.

Every provider keeps its own disk history, and they rarely count the same
disks: a Beszel agent in a container sees its own small area (0.1 % used) while
SNMP sees the storage pool (73 %). The page shows one of them; the disk chart,
the forecast and the unusual-value arrow each took whichever table they read
first. They all ask here instead: the readings whose size matches the page's.
"""
from __future__ import annotations

import bisect
import time

from logic.tuning import Tunable, tuning_int

# Table -> the provider's name. In the order the page prefers them (the merge
# order, last writer first), which settles a tie between equal sizes.
TABLES = {
    "host_webmin_samples": "webmin",
    "host_metrics_samples": "node_exporter",
    "host_beszel_samples": "beszel",
    "host_snmp_samples": "snmp",
    "host_pulse_samples": "pulse",
}
# Two providers round one disk's size differently; within this they agree.
_SAME_SIZE = 0.05
# How far a reading may be from the chart point it is drawn at.
_NEAR_SECONDS = 900


def current_since() -> int:
    """Readings older than this are not the host's present state: three
    sampling rounds, and never less than an hour."""
    return int(time.time()) - max(3600, 3 * tuning_int(Tunable.STATS_SAMPLE_INTERVAL_SECONDS))


def _shown_total(host_id: str) -> int:
    from logic.gather import load_host_snapshots
    data = (load_host_snapshots().get(host_id) or {}).get("data") or {}
    try:
        return int(data.get("host_disk_total") or 0)
    except (TypeError, ValueError):
        return 0


def disk_table(c, host_id: str, since: int = 0) -> str | None:
    """The table holding the disk history of the disk the page shows, or None
    when no provider has stored any since ``since``. Providers still reporting
    go before those that have stopped."""
    newest: list[tuple[str, int, int]] = []
    for table in TABLES:
        row = c.execute(
            f"SELECT ts, disk_total FROM {table} WHERE host_id = ? AND ts >= ? "
            "AND disk_total > 0 AND disk_used IS NOT NULL ORDER BY ts DESC LIMIT 1",
            (host_id, since),
        ).fetchone()
        if row is not None:
            newest.append((table, int(row[0]), int(row[1])))
    current = current_since()
    candidates = [n for n in newest if n[1] >= current] or newest
    if not candidates:
        return None
    shown = _shown_total(host_id)
    return min(candidates, key=lambda n: off_by(n[2], shown))[0]


def off_by(total: int, shown: int) -> float:
    """How far a size is from the page's; 0 when they agree or the page shows
    none, so that `min` keeps the order the candidates came in."""
    if shown <= 0:
        return 0.0
    off = abs(total - shown) / shown
    return 0.0 if off <= _SAME_SIZE else off


def readings(c, host_id: str, table: str, since: int) -> list[tuple[int, int, int]]:
    """``(ts, used, total)`` in bytes, oldest first."""
    if table not in TABLES:
        raise ValueError(f"not a disk table: {table!r}")
    return [(int(r[0]), int(r[1]), int(r[2])) for r in c.execute(
        f"SELECT ts, disk_used, disk_total FROM {table} WHERE host_id = ? AND ts >= ? "
        "AND disk_total > 0 AND disk_used IS NOT NULL ORDER BY ts", (host_id, since)).fetchall()]


def use_page_disk(c, host_id: str, series: list[dict], own_table: str, since: int) -> list[dict]:
    """A chart series read from ``own_table``, with its disk line taken from the
    table that matches the page. A point with no reading near it is a gap."""
    table = disk_table(c, host_id, since) if series else None
    if table is None or table == own_table:
        return series
    rows = readings(c, host_id, table, since)
    times = [r[0] for r in rows]
    out = []
    for point in series:
        t = int(point.get("t") or 0)
        i = bisect.bisect_left(times, t)
        pct = used_gib = None
        for ts, used, total in sorted(rows[max(0, i - 1):i + 1], key=lambda r: abs(r[0] - t))[:1]:
            if abs(ts - t) <= _NEAR_SECONDS:
                pct, used_gib = 100.0 * used / total, used / 1024 ** 3
        out.append({**point, "dp": pct, "du": used_gib})
    return out

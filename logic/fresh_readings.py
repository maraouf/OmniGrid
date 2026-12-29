"""The newest background readings, laid over a host's saved values.

A host's full record is saved when somebody opens it, so the Hosts list, which
asks no provider, started from figures as old as the last visit: days, on a
quiet week. The samplers store CPU, memory and disk every few minutes; those
are what the list shows until each row has been refreshed.
"""
from __future__ import annotations

import json
import sqlite3
import time
from typing import NamedTuple, Optional

from logic.db import db_conn
from logic.disk_history import TABLES, off_by
from logic.tuning import Tunable, tuning_int

_CPU_COLUMN = {"host_snmp_samples": "cpu_used_pct"}


class Reading(NamedTuple):
    """One provider's newest stored figures for one host."""
    table: str
    ts: int
    cpu: Optional[float]
    mem_total: Optional[int]
    mem_used: Optional[int]
    disk_total: Optional[int]
    disk_used: Optional[int]


def latest(host_ids: list[str]) -> dict[str, list[Reading]]:
    """``{host: readings}``, in the order the page prefers its providers. Only
    readings of the last three rounds: an older one is not the present state."""
    since = int(time.time()) - max(900, 3 * tuning_int(Tunable.STATS_SAMPLE_INTERVAL_SECONDS))
    ids = json.dumps(host_ids)
    out: dict[str, list[Reading]] = {}
    try:
        with db_conn() as c:
            for table in TABLES:
                # One index seek per host, not a scan of the week's readings.
                for host_id, *values in c.execute(
                        f"SELECT s.host_id, s.ts, s.{_CPU_COLUMN.get(table, 'cpu_percent')}, "
                        "s.mem_total, s.mem_used, s.disk_total, s.disk_used "
                        f"FROM json_each(?) AS h JOIN {table} AS s ON s.host_id = h.value "
                        f"AND s.ts = (SELECT MAX(ts) FROM {table} WHERE host_id = h.value AND ts >= ?)",
                        (ids, since)):
                    out.setdefault(host_id, []).append(Reading(table, *values))
    except sqlite3.Error as e:
        print(f"[hosts/list] newest readings failed: {e}")
    return out


def overlay(merged: dict, readings: list[Reading]) -> None:
    """Put the figures newer than the saved ones on ``merged`` (in place) and
    take them off its ``_stale_fields``. A host with nothing saved is left
    alone: its row is a skeleton until it is asked."""
    stale = merged.get("_stale_fields")
    if not stale:
        return
    saved_at = float(merged.get("_stale_ts") or 0)
    newer = [r for r in readings if r.ts > saved_at]
    if not newer:
        return
    fresh: dict[str, float] = {}
    # Webmin's CPU is the coarsest: the page uses it only when it is alone.
    by_cpu = sorted(newer, key=lambda r: r.table == "host_webmin_samples")
    cpu = next((r.cpu for r in by_cpu if r.cpu is not None), None)
    if cpu is not None:
        fresh["host_cpu_percent"] = cpu
    for name, left in (("mem", "host_mem_avail"), ("disk", "host_disk_free")):
        sized = [(getattr(r, f"{name}_total"), getattr(r, f"{name}_used")) for r in newer]
        sized = [(total, used) for total, used in sized if total and used is not None]
        if not sized:
            continue
        # Providers count different disks; take the one this page shows.
        shown = int(merged.get(f"host_{name}_total") or 0)
        total, used = min(sized, key=lambda pair: off_by(pair[0], shown))
        fresh.update({f"host_{name}_total": total, f"host_{name}_used": used,
                      f"host_{name}_percent": 100.0 * used / total, left: total - used})
    if fresh:
        merged.update(fresh)
        merged["_stale_fields"] = [k for k in stale if k not in fresh]
        merged["_fresh_ts"] = max(r.ts for r in newer)

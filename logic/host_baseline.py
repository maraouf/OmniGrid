"""Per-host rolling-baseline computer for drift detection.

Drift-from-baseline indicator. For each curated
host, computes the 30-day rolling median + IQR (interquartile range)
of four metrics — CPU% (`cpu_pct`), memory% (`mem_pct`), disk-fill%
(`disk_pct`), ping RTT in milliseconds (`ping_rtt_ms`). The Hosts
view renders a ▲ (above baseline) / ▼ (below) arrow, and nothing for
a usual value (━), next to CPU, memory and disk so operators can spot "is web01's CPU at
60% normal or abnormal?" at a glance — anomaly detection without ML
complexity, just statistics.

**Skip-don't-synthesize discipline.** When a host has too few
samples in the window (`_min_samples`), the baseline isn't computed —
we don't know what "normal" is yet, and no arrow is shown.

Hourly recompute via the lifespan-managed
`host_baseline_sampler`; per-host enrichment in `_merge_one_host`
compares the newest stored reading with the cached baseline and returns
``drift: {<metric>: '▲'|'▼'|'━'|null, ...}`` on the API row.
"""
from __future__ import annotations

import sqlite3
import time
from typing import Optional

from logic.db import db_conn
from logic.disk_history import current_since as _current_since, disk_table
from logic.tuning import Tunable, tuning_int

# Curated metric roster — the set we compute baselines for. Keeping it
# small + explicit prevents drift charts for every random `host_*`
# field (operator confusion if `host_battery_temp_c` got a chip).
METRICS = ("cpu_pct", "mem_pct", "disk_pct", "ping_rtt_ms")


def _min_samples() -> int:
    """Operator-tunable minimum sample count for IQR to be
    statistically meaningful. Below this, the metric stays unbaselined
    (frontend hides the chip). 20 is the practical minimum for a
    meaningful IQR (Tukey); pre-fix 50 meant the chip didn't surface
    until ~4 hours of consistent sampling on a fresh deploy. 20 =
    ~1.5 hours at the default 5-min cadence. Per-call read so an Admin
    → Config edit takes effect on the next sampler tick."""
    return tuning_int(Tunable.HOST_BASELINE_MIN_SAMPLES)


def _window_days() -> int:
    """Operator-tunable rolling window (days) for sample lookback.
    Operators rarely care about drift beyond a month; older samples
    drift the baseline toward stale values that don't match the
    current workload. Per-call read."""
    return tuning_int(Tunable.HOST_BASELINE_WINDOW_DAYS)


# Numeric-coercion helpers live in the dependency-free logic.coerce leaf
# module now; aliased to the legacy underscore names so call sites are
# unchanged. (Consolidated from the previously per-sampler duplicates.)
from logic.coerce import (  # noqa: E402
    safe_float as _safe_float,
    safe_int as _safe_int,
)


def _percentile(values: list[float], p: float) -> Optional[float]:
    """Linear-interpolation percentile. `values` must be sorted.

    Gate dependency note: in this module the helper is only ever called
    from `_baseline_for`, which short-circuits at `n < _min_samples()`
    (default 20). The empty-list + single-element branches below are
    defence-in-depth for callers added LATER; do NOT remove them. If
    you reuse this helper from a new call site, audit the input
    invariants — the implementation assumes a sorted, non-empty list
    of numeric values and skips bounds checks beyond the single-
    element early-return.
    """
    if not values:
        return None
    if len(values) == 1:
        return values[0]
    k = (len(values) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(values) - 1)
    if lo == hi:
        return values[lo]
    return values[lo] + (values[hi] - values[lo]) * (k - lo)


def _baseline_for(values: list[float]) -> Optional[tuple[float, float, int]]:
    """Returns (median, iqr, sample_count) or None when insufficient.
    `values` is the raw samples (unsorted); we sort here so callers
    don't have to.
    """
    n = len(values)
    if n < _min_samples():
        return None
    s = sorted(values)
    median = _percentile(s, 0.5) or 0.0
    q1 = _percentile(s, 0.25) or 0.0
    q3 = _percentile(s, 0.75) or 0.0
    iqr = max(0.0, q3 - q1)
    return median, iqr, n


# What each table can say about a host, as SQL. The order is the preference: a
# metric is taken from the FIRST table that has current readings of it, and
# judged against that table alone. Two providers rarely measure the same thing:
# on one host node-exporter counts every disk (76 %) and Beszel one of them
# (14 %), so a shared normal value flagged a disk that hadn't changed.
_MEM = "mem_used * 100.0 / NULLIF(mem_total, 0)"
_DISK = "disk_used * 100.0 / NULLIF(disk_total, 0)"
_SOURCES: dict[str, dict[str, str]] = {
    "host_metrics_samples": {"cpu_pct": "cpu_percent", "mem_pct": _MEM, "disk_pct": _DISK},
    "host_beszel_samples": {"cpu_pct": "cpu_percent", "mem_pct": _MEM, "disk_pct": _DISK},
    "host_snmp_samples": {"cpu_pct": "cpu_used_pct", "mem_pct": _MEM, "disk_pct": _DISK},
    "host_pulse_samples": {"cpu_pct": "cpu_percent", "mem_pct": _MEM, "disk_pct": _DISK},
    "host_webmin_samples": {"cpu_pct": "cpu_percent", "mem_pct": _MEM, "disk_pct": _DISK},
    "ping_samples": {"ping_rtt_ms": "rtt_ms"},
}
# The newest rows kept per table: bounds memory, and is far more than the
# window holds at any normal sampling rate.
_PER_TABLE_LIMIT = 20000


def _fetch_host_metric_samples(c, host_id: str, since_ts: int
                               ) -> tuple[dict[str, list[float]], dict[str, str]]:
    """One host's readings per metric, and the table each came from.

    One plain SELECT per table: a UNION ALL whose parts carry their own
    ORDER BY / LIMIT is refused by SQLite. A failing table is logged and
    costs only its own rows.
    """
    out: dict[str, list[float]] = {m: [] for m in METRICS}
    source: dict[str, str] = {}
    enough, current = _min_samples(), _current_since()
    try:
        page_disk = disk_table(c, host_id, since_ts)
    except sqlite3.Error as e:
        print(f"[host_baseline] error choosing the disk readings of {host_id}: {e}")
        page_disk = None
    for table, columns in _SOURCES.items():
        # Disk comes from the one table that holds the disk the page shows.
        wanted = [m for m in columns if len(out[m]) < enough
                  and (m != "disk_pct" or table == page_disk)]
        if not wanted:
            continue
        try:
            rows = c.execute(
                f"SELECT ts, {', '.join(columns[m] for m in wanted)} FROM {table} "
                "WHERE host_id = ? AND ts >= ? ORDER BY ts DESC LIMIT ?",
                (host_id, since_ts, _PER_TABLE_LIMIT),
            ).fetchall()
        except sqlite3.Error as e:
            print(f"[host_baseline] error reading {table} for {host_id}: {e}")
            continue
        if not rows or rows[0][0] < current:
            continue
        for k, metric in enumerate(wanted, start=1):
            values = [float(r[k]) for r in rows if r[k] is not None]
            if len(values) > len(out[metric]):
                out[metric], source[metric] = values, table
    return out, source


def _latest_readings(c, host_id: str, baselines: dict[str, dict]) -> dict[str, float]:
    """The newest reading of each metric, from the table its baseline is from."""
    out: dict[str, float] = {}
    for table, columns in _SOURCES.items():
        metrics = [m for m in columns if (baselines.get(m) or {}).get("source") == table]
        if not metrics:
            continue
        row = c.execute(
            f"SELECT {', '.join(columns[m] for m in metrics)} FROM {table} "
            "WHERE host_id = ? AND ts >= ? ORDER BY ts DESC LIMIT 1",
            (host_id, _current_since()),
        ).fetchone()
        for k, metric in enumerate(metrics):
            if row is not None and row[k] is not None:
                out[metric] = float(row[k])
    return out


def _compute_baselines_with_conn(c, host_id: str, target: str,
                                 since_ts: int,
                                 out: dict[str, dict]) -> dict[str, dict]:
    """Inner body of :func:`compute_baselines` -- runs the SELECT +
    UPSERT/DELETE pass against an EXISTING connection passed in by
    the sampler. Caller (`host_baseline_sampler._baseline_tick`)
    walks every curated host inside ONE shared `db_conn()` and
    commits at the END of the tick, so a 200-host fleet collapses
    200 connection-opens (each waiting on the writer-lock's PRAGMA
    setup) into ONE.

    Same SQL + same per-host log line as the self-opened path. Does
    NOT commit -- the caller commits after walking every host."""
    try:
        samples, source = _fetch_host_metric_samples(c, host_id, since_ts)
        counts = " ".join(
            f"{m}={len(samples.get(m, []))}" for m in METRICS
        )
        target_blurb = f" target={target}" if target else ""
        print(
            f"[host_baseline] {host_id}{target_blurb} sample counts: "
            f"{counts} (need >= {_min_samples()} per metric)"
        )
        for metric, vals in samples.items():
            bl = _baseline_for(vals)
            if bl is None:
                c.execute(
                    "DELETE FROM host_baselines WHERE host_id = ? AND metric = ?",
                    (host_id, metric),
                )
                continue
            median, iqr, n = bl
            c.execute(
                "INSERT OR REPLACE INTO host_baselines "
                "(host_id, metric, median, iqr, sample_count, computed_ts, source) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (host_id, metric, median, iqr, n, int(time.time()), source[metric]),
            )
            out[metric] = {
                "median": median, "iqr": iqr, "sample_count": n, "source": source[metric],
            }
    except (KeyboardInterrupt, SystemExit):
        raise
    except (sqlite3.Error, RuntimeError, OSError) as e:
        print(f"[host_baseline] {host_id} compute failed: {e}")
    return out


# noinspection DuplicatedCode
def compute_baselines(host_id: str, target: str = "", conn=None) -> dict[str, dict]:
    """Recompute baselines for ONE host. UPSERTs into `host_baselines`
    AND returns the in-memory map for the caller (sampler logs it).

    ``target`` (optional) — operator-facing FQDN / IP for the host;
    folded into the per-host diagnostic log line so the operator can
    spot a wrong-address bug (e.g. samples never accumulate for a
    host whose probe target points at the wrong IP).

    ``conn`` (optional) — pre-opened ``sqlite3.Connection`` to use
    instead of opening a fresh one. The baseline sampler walks the
    entire curated fleet inside ONE shared connection so a 200-host
    tick collapses 200 connection-opens (each waiting on the writer
    lock's PRAGMA setup) into ONE. When ``None``, opens its own
    connection (back-compat for any other caller). The shared-conn
    path commits at the END of the tick (caller's responsibility);
    the per-host self-opened path commits per-host as before.
    """
    if not host_id:
        return {}
    since_ts = int(time.time() - _window_days() * 86400)
    out: dict[str, dict] = {}
    if conn is not None:
        # Shared-connection path — caller owns commit lifecycle.
        return _compute_baselines_with_conn(conn, host_id, target, since_ts, out)
    # Self-opened path — delegate to the shared helper inside a
    # fresh `db_conn()`, then commit. Eliminates the body
    # duplication PyCharm's `DuplicatedCodeFragmentJS` inspection
    # flagged when this function had its own copy of the
    # SELECT + UPSERT/DELETE loop.
    try:
        with db_conn() as c:
            _compute_baselines_with_conn(c, host_id, target, since_ts, out)
            c.commit()
    except (KeyboardInterrupt, SystemExit):
        # NEVER swallow lifecycle exceptions — the asyncio sampler
        # task relies on CancelledError propagating to honour
        # shutdown signals (it's a sync function called from the
        # async sampler loop, but propagating the same family of
        # interpreter-control exceptions is the documented contract).
        raise
    except (sqlite3.Error, RuntimeError, OSError) as e:
        print(f"[host_baseline] {host_id} compute failed: {e}")
    return out


def load_baselines(c, host_id: str) -> dict[str, dict]:
    """The stored baselines of one host: `{metric: {median, iqr,
    sample_count, computed_ts, source}}`, empty when there are none yet."""
    return {
        r[0]: {"median": r[1], "iqr": r[2], "sample_count": _safe_int(r[3]),
               "computed_ts": _safe_int(r[4]), "source": r[5]}
        for r in c.execute(
            "SELECT metric, median, iqr, sample_count, computed_ts, source "
            "  FROM host_baselines WHERE host_id = ?", (host_id,)).fetchall()
    }


def drift_indicator(value: Optional[float], baseline: dict,
                    min_delta: float = 0.0) -> Optional[str]:
    """Classify ONE metric's drift state vs. the baseline. Returns:
      - '▲' when value > median + 1 × IQR
      - '▼' when value < median - 1 × IQR
      - '━' when within 1 IQR of median
      - None when value or baseline is missing / the band has no width

    ``min_delta`` is the smallest difference that counts. A host that always
    sits at 16.8 % memory has an IQR of 0.3, and without it 17.2 % is a red
    arrow: on a real fleet one arrow in five was lit at any moment.
    """
    if value is None or not isinstance(baseline, dict):
        return None
    median_raw = baseline.get("median")
    iqr_raw = baseline.get("iqr")
    if median_raw is None or iqr_raw is None:
        return None
    median = _safe_float(median_raw)
    band = max(_safe_float(iqr_raw), min_delta)
    # Identical samples and no minimum difference → nothing to measure
    # against. Returning None hides the chip.
    if band <= 0:
        return None
    delta = _safe_float(value) - median
    if delta > band:
        return "▲"
    if delta < -band:
        return "▼"
    return "━"


def host_drift_for_api(host_id: str) -> dict:
    """Compose the `drift` dict that `_shape_host_api_row` forwards to the
    SPA, keyed by metric. The value judged is the newest stored reading, not
    the merged one on the row: that one can come from another provider.
    """
    if not host_id:
        return {}
    try:
        with db_conn() as c:
            bl = load_baselines(c, host_id)
            latest = _latest_readings(c, host_id, bl) if bl else {}
    except sqlite3.Error as e:
        print(f"[host_baseline] {host_id} load failed: {e}")
        return {}
    out: dict[str, dict] = {}
    min_delta_pct = float(tuning_int(Tunable.HOST_BASELINE_MIN_DELTA_PCT))
    for metric, value in latest.items():
        # The minimum is in percentage points, so it doesn't apply to ping.
        ind = drift_indicator(value, bl[metric],
                              0.0 if metric == "ping_rtt_ms" else min_delta_pct)
        if ind is not None:
            out[metric] = {"indicator": ind, "value": value, **bl[metric]}
    return out

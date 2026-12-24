"""Bytes per second out of two readings of a counter that only goes up.

Shared by every sampler that stores a rate. A reading that can't give an honest
rate gives none (the chart shows a gap), never a zero:

  * the counter went down: the machine or its agent restarted;
  * too much time passed, so an average over it says nothing;
  * the jump is more than any link or disk array moves, so the reading is bad;
  * both counters of a pair are zero: the exporter didn't report them. Kept as a
    baseline, the next real reading would look like one huge burst.

The ceiling is a RATE. It used to be a flat 10 GB per reading, which at one
reading every three minutes is 450 Mbit/s: a NAS copying at full speed lost
exactly its busiest hours.
"""
from __future__ import annotations

from typing import Optional

from logic.coerce import float_or_none

MIN_SECONDS = 5.0
MAX_BYTES_PER_SECOND = 50 * 1024 ** 3


def longest_gap() -> float:
    """The longest time between two readings that still gives a rate: three
    sampling rounds, and at least 15 minutes."""
    from logic.tuning import Tunable, tuning_int  # noqa: PLC0415
    return max(900.0, 3.0 * tuning_int(Tunable.STATS_SAMPLE_INTERVAL_SECONDS))


def seconds_ok(seconds: float) -> bool:
    """True when two readings this far apart can give a rate."""
    return MIN_SECONDS <= seconds <= longest_gap()


def rate(before: Optional[float], after: Optional[float], seconds: float) -> Optional[float]:
    """Bytes per second between two readings, or None (see the module text)."""
    if before is None or after is None or not seconds_ok(seconds):
        return None
    per_second = (after - before) / seconds
    return per_second if 0 <= per_second <= MAX_BYTES_PER_SECOND else None


def pair_rate(store: dict, key: str, now: float, rx, tx) -> tuple[Optional[float], Optional[float]]:
    """Receive and send rates since the last call for ``key``, remembering this
    reading in ``store``. Both or neither: half a pair would plot as an idle link."""
    rx_now, tx_now = float_or_none(rx), float_or_none(tx)
    if rx_now is None or tx_now is None or not (rx_now or tx_now):
        return None, None
    prev = store.get(key)
    store[key] = (now, rx_now, tx_now)
    if prev is None:
        return None, None
    seconds = now - prev[0]
    rx_rate, tx_rate = rate(prev[1], rx_now, seconds), rate(prev[2], tx_now, seconds)
    return (None, None) if rx_rate is None or tx_rate is None else (rx_rate, tx_rate)

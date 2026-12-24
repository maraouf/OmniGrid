"""Generic dict-merging helpers for host-stats provider data.

Single source of truth for the "fold provider results into a merged
nodes_info row" pattern. Previously duplicated as private helpers in
``main.py`` and ``logic/gather.py`` because the original concern was
"don't introduce a cross-module dependency on a private helper" — but
moving them here as PUBLIC helpers makes that concern moot.

Both consumers (``logic/gather.py`` during the gather fan-out, and
``main.py`` when shaping the per-host API responses) import these so
the merge semantics stay byte-identical across paths. the project conventions's
provider-merge-order rule (Pulse → Beszel → node-exporter → Webmin)
relies on `_meaningful` matching exactly between the two sites; one
implementation removes that risk.
"""
from typing import Any, Callable, Optional


def is_meaningful(v: Any) -> bool:
    """True when ``v`` carries information.

    The canonical "this provider returned an actual value" test used
    by ``merge_best`` to decide whether to overwrite the destination.
    Treats zero / empty-string / empty-collection / None as
    not-meaningful so a provider that didn't see a metric can't
    clobber a provider that did. Booleans (BOTH True AND False) pass
    through as meaningful — a provider explicitly emitting `False`
    for a flag like `host_swap_active` is a real signal, not noise.
    Datetimes and custom objects also pass through.

    Bool short-circuit is BEFORE the int branch because Python's
    `bool ⊂ int` makes `isinstance(False, int)` true, and `False == 0`
    would otherwise route `False` through `v != 0` and report it as
    not-meaningful — exactly the opposite of the intended semantics.
    """
    if v is None:
        return False
    if isinstance(v, bool):
        return True
    if isinstance(v, (int, float)):
        return v != 0
    if isinstance(v, str):
        return v.strip() != ""
    if isinstance(v, (list, dict)):
        return len(v) > 0
    return True


def is_positive_number(v: Any) -> bool:
    """Strict-positive number test for host metrics.

    Used by ``logic.host_metrics_sampler`` to decide whether a CPU /
    memory / disk reading should be persisted. Differs from
    :func:`is_meaningful` in two ways: only numerics pass, and
    negatives are rejected (a negative metric is a buggy provider,
    not "no signal"). Lives here so the sampler doesn't carry its
    own duplicate of the same idea.
    """
    try:
        n = float(v)
    except (TypeError, ValueError):
        return False
    return n > 0


def normalize_arch(arch: str) -> str:
    """Harmonise architecture labels across providers.

    Different sources spell the same physical CPU architecture
    differently — FreeBSD's ``uname -m`` returns ``amd64``, Linux
    distros and most Beszel agents return ``x86_64``. Without
    normalisation, two providers reporting the same host disagree on
    the arch label (the merge order means one wins, but on hosts where
    the winning provider isn't enabled the operator sees the loser's
    spelling). This helper canonicalises every common alias to the
    Linux-style label so every provider extractor's `host_arch` is
    comparable downstream. Empty input passes through.
    """
    if not arch:
        return ""
    a = str(arch).strip().lower()
    if not a:
        return ""
    # FreeBSD-style → Linux-style. Most other arch labels (arm64,
    # aarch64, armv7l, riscv64, ppc64le, s390x) are already consistent
    # across uname / Beszel / NE; only x86_64-vs-amd64 needs unification
    # in practice today. Add more entries here as new arches arrive.
    aliases = {
        "amd64": "x86_64",
        "i386": "x86",
        "i686": "x86",
    }
    return aliases.get(a, a)


def lookup_host_tolerant(host_map: dict, needle: str) -> Optional[dict]:
    """Case / whitespace-tolerant key lookup over a provider's host map.

    Every host-stats provider (Beszel / Pulse / Webmin / SNMP / Ping)
    exposes a ``lookup(host_map, needle)`` helper with this exact
    contract — fast exact match first, then a case-insensitive +
    whitespace-trimmed walk. Implementing it once here lets each
    provider's public ``lookup`` re-export instead of carrying a
    parallel copy that drifts over time.
    """
    if not host_map or not needle:
        return None
    if needle in host_map:
        return host_map[needle]
    key = needle.strip().lower()
    if not key:
        return None
    for k, v in host_map.items():
        if k.strip().lower() == key:
            return v
    return None


def dedupe_shared_pool_totals(entries) -> tuple:
    """Sum filesystem sizes without counting a shared pool's free space twice.

    A pooled filesystem (ZFS is the one that bites here, btrfs behaves the
    same) reports every dataset as ``size = its own used + the POOL's free
    space``. The free space is one shared number quoted N times, so adding the
    sizes up multiplies it by N. A TrueNAS host with 18 datasets on one pool
    reported 24.5 TiB of storage against a real 6.5 TiB, and the giveaway was
    twelve mounts quoting an identical 1061.33 GiB.

    The correct total per pool is every dataset's own used, plus the pool's
    free space counted ONCE::

        /mnt/POOL1/Veeam   6508.48 total   5447.15 used   -> 1061.33 free
        /mnt/POOL1/homes   1061.33 total      0.00 used   -> 1061.33 free
        ...                                                  (same pool)

    Datasets are grouped by that free-space figure, in BYTES. This is an
    inference, and it is worth being clear that it is one: the caller here is
    SNMP, which reports neither a filesystem type nor a device name, so free
    space is the only signal that siblings share anything. Byte-exact equality
    is what makes it safe -- two unrelated filesystems agreeing to the byte on
    free space is a coincidence you will not see, whereas rounding to GiB first
    would merge things that merely look alike.

    Two properties worth keeping if this is ever edited:

    * A host with no pooling is untouched. Every filesystem has its own free
      figure, so every group holds one entry and the result equals the naive
      sum exactly.
    * Full filesystems are never merged. Several at zero free would otherwise
      group together; zero is excluded so each keeps its own size.

    The same volume mounted in two places (a NAS lists its data volume again
    under ``/opt``) is one row repeated: same size AND same used, to the byte.
    It is counted once; adding its used space again made a volume that is 72 %
    full read 84 %.

    ``node_exporter`` does NOT use this. It has the real fstype and device
    name, so it keys on the actual pool, which is strictly better than
    inferring. Do not migrate it to this helper.

    Takes an iterable of ``(total_bytes, used_bytes)``; returns
    ``(deduped_total, summed_used)``.
    """
    seen_free = set()
    seen_rows = set()
    total = 0
    used_sum = 0
    for raw_total, raw_used in entries:
        try:
            t = int(raw_total)
            u = int(raw_used)
        except (TypeError, ValueError):
            continue
        if t <= 0:
            continue
        u = max(0, min(u, t))
        free = t - u
        if free > 0 and (t, u) in seen_rows:
            continue
        seen_rows.add((t, u))
        used_sum += u
        if free > 0 and free in seen_free:
            # A sibling on a pool already accounted for: its own used only,
            # because the free space it quotes was counted with the first.
            total += u
        else:
            if free > 0:
                seen_free.add(free)
            total += t
    return total, used_sum


def resolve_probe_target(
    host_id: str,
    aliases: dict,
    row: object,
    name_field: str,
) -> str:
    """Resolve where to send a probe for one curated host.

    The chain, first non-empty wins:

        1. ``aliases[host_id]``  - the global name-to-target override map
        2. ``row[name_field]``   - this provider's per-host target override
        3. ``row["address"]``    - the curated provider-independent target
        4. ``""``                - SKIP; there is nothing to probe

    Every step is an operator-set field, so a host nobody configured returns
    "" and is skipped. That gate is load-bearing: falling through to the bare
    host id once fanned a fleet-wide enable out into a probe per host, almost
    all of which timed out against machines that do not speak the protocol.

    ``address`` is in the chain because it is the one field meaning "the
    address of this machine" regardless of provider, so turning one provider
    off cannot leave another without a target. It lives here, rather than
    inline at each call site, because it did diverge: the per-host path
    resolved ``address`` and the gather path stopped a step short, so a host
    configured that way had full figures in the Hosts view and none at all on
    its Node card. One resolver, one chain.
    """
    if not host_id:
        return ""
    candidates = [(aliases or {}).get(host_id) if isinstance(aliases, dict) else ""]
    if isinstance(row, dict):
        candidates.append(row.get(name_field))
        candidates.append(row.get("address"))
    for c in candidates:
        if isinstance(c, str) and c.strip():
            return c.strip()
    return ""


def parse_load_triple(
    values: list,
    parser: Callable[[Any], float] = float,
) -> tuple[float, float, float]:
    """Pull a ``(1m, 5m, 15m)`` tuple from an indexed sequence of load
    averages, gracefully degrading to ``0.0`` for any missing slot.

    Used by every provider that surfaces a load-average triple: Pulse
    (host.loadAverage), Webmin (cpu_load string split by whitespace),
    future SNMP path (UCD `laLoad`). ``parser`` lets each caller plug
    in its own coercer (``float`` for already-numeric arrays, the
    provider's ``_num`` helper for tolerant string parsing).
    """
    if not isinstance(values, list):
        return 0.0, 0.0, 0.0
    n = len(values)
    one = parser(values[0]) if n > 0 else 0.0
    five = parser(values[1]) if n > 1 else 0.0
    fifteen = parser(values[2]) if n > 2 else 0.0
    return one, five, fifteen


WEAK_KEYS_FIELD = "_weak_keys"

def merge_best(dst: dict, src: dict) -> None:
    """Fold ``src`` into ``dst``, overwriting only with meaningful values.

    For each key in ``src``: if the value is meaningful (per
    :func:`is_meaningful`), it overwrites ``dst[k]`` regardless of
    whether ``dst`` already had something. Non-meaningful values
    (None / 0 / "" / [] / {}) are written ONLY if ``dst`` doesn't
    already have a value — this lets the FIRST provider seed empty
    fields that subsequent providers might also leave empty, without
    a later provider blanking out a meaningful value an earlier
    provider set.

    Mutates ``dst`` in place. Returns None.

    Provider merge order matters (the project conventions "Hosts pipeline" rule):
    Pulse → SNMP → Beszel → node-exporter → Webmin → Ping. Each provider calls
    this with ``dst = nodes_info[host]`` and ``src = its_extracted_stats``.

    **Weak values.** Later-wins is right when every provider measures the
    same thing, and wrong when one of them measures a NARROWER thing. A
    provider may therefore declare some of its own keys low-confidence by
    listing them under ``src[WEAK_KEYS_FIELD]``; those seed an empty
    destination but never displace a value an earlier provider already
    established. The case this exists for: a Beszel agent with no
    ``EXTRA_FILESYSTEMS`` reports the total of its own primary filesystem,
    while SNMP and node-exporter report the total across every mounted
    filesystem, so on a NAS the single-filesystem figure would overwrite a
    whole-pool one purely because Beszel merges later. The declaration is
    in-band so the generic hub-merge helper needs no per-provider special
    case, and it is READ, never popped: the same extracted-stats dict is
    merged more than once (gather and the per-host path), so consuming the
    marker on first use would silently disarm it on the second.
    """
    if not src:
        return
    weak = src.get(WEAK_KEYS_FIELD)
    weak_set = (frozenset(weak)
                if isinstance(weak, (list, tuple, set, frozenset))
                else frozenset())
    for k, v in src.items():
        if k == WEAK_KEYS_FIELD:
            continue
        if k in weak_set and is_meaningful(dst.get(k)):
            continue
        if is_meaningful(v):
            dst[k] = v
        elif k not in dst:
            dst[k] = v

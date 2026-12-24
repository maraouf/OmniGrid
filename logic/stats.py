"""Live container stats (CPU / memory / disk) and time-series history.

Separate cache from :mod:`logic.gather` so a fast stats refresh doesn't
trigger the expensive registry-digest pass. Driven by:

  - ``gather_stats()`` — per-item aggregate for the UI, 30s default TTL
  - ``stats_sampler_loop()`` — lifespan task that snapshots into the
    ``stats_samples`` table every ``STATS_SAMPLE_INTERVAL_SECONDS``;
    prunes hourly to ``STATS_HISTORY_DAYS``
  - ``stats_history()`` — serves per-item sparklines from the sampled rows

Cache dict is exposed as ``_stats_cache`` for main.py's /api/stats route.
"""
import asyncio
import json
import socket
import time
from typing import Any, Optional

import httpx

from logic import gather as _gather_mod
from logic import portainer
from logic import tuning
from logic.tuning import Tunable
from logic.db import db_conn, get_setting, get_setting_bool, prune_rows_older_than
from logic.settings_keys import Settings

# The cache main.py's /api/stats route reads. Structure:
# stats: {item_id: {cpu_percent, mem_usage, mem_limit, size_root, size_rw,
#                   has_stats, has_size}}
# ts:    epoch seconds of last successful gather
_stats_cache: dict = {"stats": {}, "ts": 0.0}

# Per-Swarm-node "agent appears unreachable" tracker — populated at
# the end of every successful `gather_stats` based on what fraction
# of task-derived cids on each node returned stats. After N consecutive
# gathers where the node had running tasks but ZERO successful stats
# calls, surfaces in `/api/stats` as `unhealthy_agents` so the SPA
# banner can flag the operator. Common cause: Swarm manager bounced,
# Portainer agents on workers didn't re-register cleanly. Operator
# fix: `docker service update --force <portainer-agent-service>` on
# the manager. Auto-restart is tracked separately for LATER.
#
# Shape: {hostname: {fails: int, since_ts: float, task_cids: int}}
# - fails: consecutive bad gathers
# - since_ts: epoch of FIRST bad gather (how long has this been broken?)
# - task_cids: how many task-derived cids were observed on the node
#              during the most recent bad gather (operator-facing
#              hint for "N containers worth of metrics are missing")
_agent_health: dict[str, dict[str, Any]] = {}

# Per-Swarm-node fail cache for the per-node /containers/json sweep.
# When ANY Swarm worker is network-unreachable, its
# /containers/json call eats the full client timeout — and EVERY
# /api/stats call after the stats cache goes stale re-pays it. The
# fail cache short-circuits those callers for `tuning_stats_per_node_
# unreachable_ttl_seconds` (default 60s) after a ConnectTimeout /
# OSError, so the SPA's 15s poll cadence isn't paying 12s per
# unreachable worker on every other poll. Latches off on the next
# successful probe. Cache key is the hostname (`agent_target` header
# value); value is the epoch ts of the most-recent failure.
_per_node_unreachable: dict[str, float] = {}


def get_stats_cache() -> dict:
    """Return the shared module-level `_stats_cache` dict (per-item resource samples)."""
    return _stats_cache


def get_agent_health() -> dict:
    """Return the shared module-level `_agent_health` dict (per-node bad-gather state)."""
    return _agent_health


def seed_stats_cache_from_db() -> int:
    """Pre-populate ``_stats_cache`` with the most recent persisted
    sample per item_id so ``/api/stats`` has data to serve before the
    first live ``gather_stats()`` completes after a restart.

    Marks every seeded entry with ``_stale=True`` so the UI can dim
    the bar / sparkline until fresh values land. Sets ``_stats_cache``
    timestamp to 0 so the next ``/api/stats`` call still sees the TTL
    as expired and triggers an immediate live refresh — the seeded
    values are a placeholder, not authoritative.

    Returns the number of items seeded.
    """
    try:
        with db_conn() as c:
            # SQLite 3.25+ supports ROW_NUMBER OVER PARTITION BY — every
            # bundled python on a recent OS has it. The window pulls the
            # latest row per item_id in one query rather than N+1.
            rows = c.execute("""
                             SELECT item_id, ts, cpu, mem_used, mem_limit
                             FROM (SELECT item_id,
                                          ts,
                                          cpu,
                                          mem_used,
                                          mem_limit,
                                          ROW_NUMBER() OVER (
                               PARTITION BY item_id ORDER BY ts DESC
                           ) rn
                                   FROM stats_samples)
                             WHERE rn = 1
                             """).fetchall()
    except Exception as e:  # noqa: BLE001
        print(f"[sampler] seed_stats_cache_from_db failed: {e}")
        return 0
    if not rows:
        return 0
    seeded: dict[str, dict] = {}
    for r in rows:
        seeded[r["item_id"]] = {
            "cpu_percent": float(r["cpu"] or 0.0),
            "mem_usage": int(r["mem_used"] or 0),
            "mem_limit": int(r["mem_limit"] or 0),
            # size_root / size_rw aren't sampled into stats_samples (it's
            # a CPU/memory time-series table), so we report has_size=False
            # which lets the UI show "—" until the first live gather.
            "size_root": 0,
            "size_rw": 0,
            "has_stats": True,
            "has_size": False,
            "_stale": True,
            "_stale_ts": float(r["ts"] or 0.0),
        }
    _stats_cache["stats"] = seeded
    # Force the next gather_stats() to refresh — we don't want the TTL
    # to suppress a live poll just because we seeded the cache.
    _stats_cache["ts"] = 0.0
    return len(seeded)


# ---------------------------------------------------------------------
# Time-series sampler — writes `_stats_cache` into `stats_samples` every
# tuning_stats_sample_interval_seconds (DB > env > default), prunes old
# rows hourly. Runs as a lifespan task.
# ---------------------------------------------------------------------
def _snapshot_stats_to_db() -> int:
    """Write the current _stats_cache into stats_samples. Returns row count.

    Synchronous; the sampler loop calls the two halves separately so the
    insert runs in a worker thread (see `_stats_sample_rows`)."""
    return _insert_stats_rows(_stats_sample_rows())


# When the numbers last written to the history were measured.
_last_written_ts = 0.0


def _stats_sample_rows() -> list:
    """The current _stats_cache as `stats_samples` rows. Read it ON the event
    loop — the cache is mutated there — then hand the rows to
    `_insert_stats_rows` in a worker thread: the insert ran on the loop and
    took up to ~0.5 s on the production VM's disk, stalling every request."""
    snap = _stats_cache.get("stats") or {}
    if not snap:
        return []
    ts = _stats_cache.get("ts") or time.time()
    # Skip entries seeded from disk by ``seed_stats_cache_from_db`` —
    # they're flagged ``_stale=True`` and have not been overwritten by
    # a live ``gather_stats()`` yet. Persisting them would re-INSERT
    # the most-recent pre-restart sample with ``ts=now``, polluting
    # the time-series with phantom duplicates.
    rows = [
        (ts, item_id, s.get("cpu_percent") or 0.0,
         s.get("mem_usage") or 0, s.get("mem_limit") or 0,
         s.get("size_root") or 0)
        for item_id, s in snap.items()
        if s.get("has_stats") and not s.get("_stale")
    ]
    return rows


def _insert_stats_rows(rows: list) -> int:
    """Insert `_stats_sample_rows` output; returns the row count."""
    if not rows:
        return 0
    with db_conn() as c:
        c.executemany(
            "INSERT INTO stats_samples (ts, item_id, cpu, mem_used, mem_limit, size_root) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            rows,
        )
    return len(rows)


def _prune_old_samples() -> int:
    """Delete rows older than the current history-days setting. Returns rows removed."""
    days = tuning.tuning_int(Tunable.STATS_HISTORY_DAYS)
    cutoff = int(time.time() - days * 86400)
    # Chunked delete (writer lock released per chunk) — seeks idx_stats_samples_ts.
    return prune_rows_older_than("stats_samples", cutoff)


def _snapshot_db_size_to_db() -> bool:
    """Record the current SQLite database size into ``db_size_samples`` —
    but at most once per ``DB_SIZE_SAMPLE_INTERVAL_SECONDS`` (default daily).

    DB-size growth is a multi-day timescale, so writing on every 5-minute
    stats tick would bloat the table with near-identical rows. We throttle
    by checking the newest existing sample's age: only write when the table
    is empty OR the last row is older than the interval. Size is measured
    via ``PRAGMA page_count * page_size`` (the logical DB size — path-free,
    O(1) header read) rather than stat()-ing the file, so the sampler
    doesn't need the on-disk path. Returns True when a row was written.
    """
    interval = tuning.tuning_int(Tunable.DB_SIZE_SAMPLE_INTERVAL_SECONDS)
    now = int(time.time())
    with db_conn() as c:
        row = c.execute(
            "SELECT ts FROM db_size_samples ORDER BY ts DESC LIMIT 1"
        ).fetchone()
        if row is not None:
            last_ts = int(row["ts"] if hasattr(row, "keys") else row[0])
            if (now - last_ts) < interval:
                return False
        page_count = c.execute("PRAGMA page_count").fetchone()[0]
        page_size = c.execute("PRAGMA page_size").fetchone()[0]
        size_bytes = int(page_count or 0) * int(page_size or 0)
        # INSERT OR REPLACE on the ts PK is defensive against a same-second
        # double-write (the throttle makes that practically impossible, but
        # the PK keeps it idempotent regardless).
        c.execute(
            "INSERT OR REPLACE INTO db_size_samples (ts, bytes) VALUES (?, ?)",
            (now, size_bytes),
        )
    return True


def _prune_db_size_samples() -> int:
    """Delete db_size_samples rows older than DB_SIZE_HISTORY_DAYS. Returns rows
    removed. Tiny table (one row/day, capped at the retention window) so the
    chunked delete is effectively one chunk — routed through prune_rows_older_than
    for consistency (and so it never holds the lock behind a bigger delete)."""
    days = tuning.tuning_int(Tunable.DB_SIZE_HISTORY_DAYS)
    cutoff = int(time.time()) - days * 86400
    # Seeks the primary key.
    return prune_rows_older_than("db_size_samples", cutoff)


def db_size_history(days: int) -> list[dict]:
    """Return ``[{ts, bytes}, ...]`` DB-size samples within the last ``days``,
    oldest-first. Drives the actual (past) portion + the regression fit of the
    Stats -> Database growth projection."""
    cutoff = int(time.time()) - max(1, int(days)) * 86400
    with db_conn() as c:
        rows = c.execute(
            "SELECT ts, bytes FROM db_size_samples WHERE ts >= ? ORDER BY ts ASC",
            (cutoff,),
        ).fetchall()
    return [
        {
            "ts": int(r["ts"] if hasattr(r, "keys") else r[0]),
            "bytes": int(r["bytes"] if hasattr(r, "keys") else r[1]),
        }
        for r in rows
    ]


async def stats_sampler_loop() -> None:
    """Lifespan-managed loop that snapshots `_stats_cache` into `stats_samples` + prunes hourly."""
    # Wait a beat so the first gather_stats() has a chance to populate
    # _stats_cache before we write a row of zeros.
    interval = tuning.tuning_int(Tunable.STATS_SAMPLE_INTERVAL_SECONDS)
    await asyncio.sleep(min(60, interval))
    tick = 0
    from logic.sampler_metrics import record_tick as _record_tick
    while True:
        _tick_t0 = time.perf_counter()
        _tick_ok = True
        _tick_err = ""
        try:
            n = await asyncio.to_thread(_insert_stats_rows, await _measured_rows(interval))
            # Record a DB-size sample (self-throttled to ~daily) so the
            # Stats -> Database growth projection is fit on real history.
            # File stats + a write: worker thread too.
            try:
                if await asyncio.to_thread(_snapshot_db_size_to_db):
                    print("[sampler] recorded db-size sample")
            except Exception as db_e:  # noqa: BLE001
                print(f"[sampler] db-size sample skipped: {db_e}")
            interval = tuning.tuning_int(Tunable.STATS_SAMPLE_INTERVAL_SECONDS)
            days = tuning.tuning_int(Tunable.STATS_HISTORY_DAYS)
            # Prune hourly rather than every tick — single cheap DELETE,
            # but no need to churn on every 5-minute cycle.
            if tick % max(1, 3600 // interval) == 0:
                # Offload to worker thread — the DELETE can scan
                # hundreds of thousands of rows on a large fleet
                # (composite index can't seek on ts alone). Same
                # pattern as host_metrics_sampler.
                from logic.sampler_metrics import prune_with_metrics
                pruned = await prune_with_metrics("stats_sampler", _prune_old_samples)
                if pruned:
                    print(f"[sampler] pruned {pruned} rows older than {days}d")
                # db_size_samples is tiny (one row/day) so the DELETE itself
                # is trivial — BUT it's still a WRITER, and under SQLite
                # write-lock contention (a sampler mid-commit) the busy_timeout
                # can make it block for hundreds of ms. Run it via to_thread so
                # that wait happens OFF the event loop (a 640ms inline DELETE
                # was blocking the SSE heartbeat + /api/healthz — the same
                # event-loop-stall class the other sampler prunes avoid).
                try:
                    db_pruned = await asyncio.to_thread(_prune_db_size_samples)
                    if db_pruned:
                        print(f"[sampler] pruned {db_pruned} db-size sample(s)")
                except (asyncio.CancelledError, KeyboardInterrupt):
                    raise
                except Exception as dbp_e:  # noqa: BLE001
                    print(f"[sampler] db-size prune skipped: {dbp_e}")
            if n:
                print(f"[sampler] wrote {n} samples")
        except (asyncio.CancelledError, KeyboardInterrupt):
            raise
        except Exception as e:  # noqa: BLE001
            _tick_ok = False
            _tick_err = type(e).__name__
            print(f"[sampler] error: {e}")
        finally:
            _record_tick(
                "stats_sampler",
                (time.perf_counter() - _tick_t0) * 1000.0,
                ok=_tick_ok,
                error=_tick_err,
            )
        tick += 1
        try:
            await asyncio.sleep(interval)
        except asyncio.CancelledError:
            raise


def stats_history(item_ids: list[str], since: float) -> dict[str, list[dict]]:
    """Return ``{item_id: [{ts, cpu, mem_used, mem_limit, size_root}, ...]}``
    for the given ids back to ``since`` (epoch seconds), oldest-first.
    Empty list per missing id. `size_root` is the per-item image-disk
    footprint snapshot (bytes) — feeds the Disk sparkline on Stacks /
    Services / Nodes rows.
    """
    if not item_ids:
        return {}
    placeholders = ",".join("?" * len(item_ids))
    out: dict[str, list[dict]] = {i: [] for i in item_ids}
    with db_conn() as c:
        rows = c.execute(
            f"SELECT item_id, ts, cpu, mem_used, mem_limit, size_root FROM stats_samples "
            f"WHERE ts >= ? AND item_id IN ({placeholders}) "
            f"ORDER BY ts ASC",
            (since, *item_ids),
        ).fetchall()
    for r in rows:
        out[r["item_id"]].append({
            "ts": r["ts"],
            "cpu": r["cpu"],
            "mem_used": r["mem_used"],
            "mem_limit": r["mem_limit"],
            "size_root": r["size_root"],
        })
    return out


# ---------------------------------------------------------------------
# Live per-container stats polling.
# ---------------------------------------------------------------------
def _parse_stats_payload(s: dict) -> dict:
    """Parse a Docker ``/stats`` payload into ``cpu_percent`` / ``mem_usage`` / ``mem_limit``."""
    cpu_now = ((s.get("cpu_stats") or {}).get("cpu_usage") or {}).get("total_usage", 0)
    cpu_prev = ((s.get("precpu_stats") or {}).get("cpu_usage") or {}).get("total_usage", 0)
    sys_now = (s.get("cpu_stats") or {}).get("system_cpu_usage", 0)
    sys_prev = (s.get("precpu_stats") or {}).get("system_cpu_usage", 0)
    online = (
        (s.get("cpu_stats") or {}).get("online_cpus")
        or len(((s.get("cpu_stats") or {}).get("cpu_usage") or {}).get("percpu_usage") or [])
        or 1
    )
    cpu_delta = cpu_now - cpu_prev
    sys_delta = sys_now - sys_prev
    cpu_percent = 0.0
    if sys_delta > 0 and cpu_delta > 0:
        cpu_percent = (cpu_delta / sys_delta) * online * 100.0

    mem = s.get("memory_stats") or {}
    mem_usage = mem.get("usage", 0) or 0
    mem_limit = mem.get("limit", 0) or 0
    # Docker's `usage` includes page cache; subtract inactive_file to match `docker stats`.
    mstat = mem.get("stats") or {}
    cache = mstat.get("inactive_file", 0) or mstat.get("cache", 0) or 0
    mem_usage = max(0, mem_usage - cache)
    return {
        "cpu_percent": round(cpu_percent, 1),
        "mem_usage": int(mem_usage),
        "mem_limit": int(mem_limit),
    }


async def _docker_node_stats() -> dict:
    """Per-item CPU / memory / size for every direct-Docker (Portainer-less)
    container in the gather cache, fetched over SSH. Returns ``{item_id: {…}}``
    in the same shape the Portainer path produces — the caller merges it into
    the stats cache. Best-effort: a down node contributes nothing. Empty when no
    Docker node is configured."""
    items = _gather_mod.get_cache().get("items") or []
    docker_items = [it for it in items if isinstance(it, dict)
                    and (it.get("backend") or "").startswith("docker:")]
    if not docker_items:
        return {}
    nodes_by_backend = {f"docker:{n.get('id')}": n
                        for n in _gather_mod.load_docker_nodes_cfg()}
    by_backend: dict[str, list] = {}
    for it in docker_items:
        by_backend.setdefault(it.get("backend") or "", []).append(it)
    from logic import docker_direct  # noqa: PLC0415
    sem = asyncio.Semaphore(portainer.stats_concurrency())
    out: dict = {}

    async def _one(dcli: "docker_direct.AnyDockerClient", item: dict,
                   sroot: dict, srw: dict) -> None:
        cid = item.get("raw_id") or ""
        cpu = mem_u = mem_l = 0.0
        has_stats = False
        if (item.get("state") or "").lower() == "running" and cid:
            async with sem:
                try:
                    st, payload, _snip = await dcli.get(
                        f"/containers/{cid}/stats?stream=false")
                except docker_direct.DockerDirectError:
                    st, payload = 0, None
            if st == 200 and isinstance(payload, dict):
                p = _parse_stats_payload(payload)
                cpu, mem_u, mem_l, has_stats = (
                    p["cpu_percent"], p["mem_usage"], p["mem_limit"], True)
        out[item["id"]] = {
            "cpu_percent": round(cpu, 1),
            "mem_usage": int(mem_u),
            "mem_limit": int(mem_l),
            "size_root": int(sroot.get(cid, 0)),
            "size_rw": int(srw.get(cid, 0)),
            "has_stats": has_stats,
            "has_size": cid in sroot,
        }

    async def _one_node(backend: str, its: list) -> None:
        node = nodes_by_backend.get(backend)
        if not node:
            return
        try:
            async with docker_direct.connect(node) as cli:
                _cstatus, conts, _s = await cli.get("/containers/json?all=1&size=1")
                size_root: dict = {}
                size_rw: dict = {}
                for c in (conts if isinstance(conts, list) else []):
                    if isinstance(c, dict) and c.get("Id"):
                        size_root[c["Id"]] = int(c.get("SizeRootFs") or 0)
                        size_rw[c["Id"]] = int(c.get("SizeRw") or 0)
                await asyncio.gather(*(_one(cli, _it, size_root, size_rw) for _it in its))
        except (asyncio.CancelledError, KeyboardInterrupt):
            raise
        except Exception as e:  # noqa: BLE001
            print(f"[docker] stats {backend} failed: {type(e).__name__}: {e}")

    await asyncio.gather(*(_one_node(backend, its) for backend, its in by_backend.items()))
    return out


def _load_hosts_config_raw() -> list:
    """The full curated hosts_config list (including SSH-disabled / monitor-
    disabled rows) — `resolve_ssh_params` does its own per-host / group / master
    gating, so it needs every row to find a match + walk the group ladder."""
    try:
        parsed = json.loads(get_setting(Settings.HOSTS_CONFIG) or "[]")
        return parsed if isinstance(parsed, list) else []
    except (ValueError, TypeError):
        return []


def _host_part(v: Any) -> str:
    """Lowercased hostname extracted from a value that may be a bare host, a
    ``host:port``, or a full URL ('' when empty / unparseable)."""
    s = str(v or "").strip()
    if not s:
        return ""
    if "://" not in s:
        return s.split("/", 1)[0].split(":", 1)[0].strip().lower()
    from urllib.parse import urlsplit  # noqa: PLC0415
    try:
        return (urlsplit(s).hostname or "").strip().lower()
    except (ValueError, TypeError):
        return ""


def _swarm_host_index(hosts_config: list) -> "dict[str, str]":
    """Map every identifier a Swarm node hostname might present (host id / label /
    address / the hostname-part of address|ne_url|url / ssh fqdn|host / the
    provider-name aliases), lowercased, → the curated host's id — so a Portainer
    Swarm node can be matched to its curated host (and thence its SSH creds for
    the direct-Docker stats fallback). First host wins on a key collision."""
    idx: dict[str, str] = {}
    for h in (hosts_config or []):
        if not isinstance(h, dict):
            continue
        hid = str(h.get("id") or "").strip()
        if not hid:
            continue
        keys: set[str] = set()
        for raw in (h.get("id"), h.get("label"), h.get("address"),
                    h.get("beszel_name"), h.get("pulse_name"),
                    h.get("snmp_name"), h.get("webmin_name")):
            s = str(raw or "").strip().lower()
            if s:
                keys.add(s)
        for raw in (h.get("address"), h.get("ne_url"), h.get("url")):
            hp = _host_part(raw)
            if hp:
                keys.add(hp)
        _ssh_raw = h.get("ssh")
        ssh = _ssh_raw if isinstance(_ssh_raw, dict) else {}
        for raw in (ssh.get("fqdn"), ssh.get("host")):
            s = str(raw or "").strip().lower()
            if s:
                keys.add(s)
            hp = _host_part(raw)
            if hp:
                keys.add(hp)
        for k in keys:
            idx.setdefault(k, hid)
    return idx


async def _portainer_node_stats_fallback(failed_by_node: dict, hosts_config: list) -> dict:
    """For each Swarm node with Portainer-stats failures, SSH to its Docker
    daemon (via the matched curated host's resolved SSH creds) and fetch the
    failed containers' stats directly. Returns ``{cid: parsed_stats}``.

    Opt-in (master toggle gates the caller) + best-effort: a node with no
    SSH-matched curated host, an SSH-disabled host, or an SSH failure contributes
    nothing. The per-host ``ssh.enabled`` flag is the per-node opt-in — creds
    resolve through the SAME ladder (per-host → group → global) the SSH console
    uses, via ``logic.ssh.resolve_ssh_connect_spec``."""
    if not failed_by_node:
        return {}
    from logic import docker_direct  # noqa: PLC0415
    from logic import ssh as _ssh  # noqa: PLC0415
    idx = _swarm_host_index(hosts_config)
    out: dict[str, dict] = {}
    for node_host, cids in failed_by_node.items():
        host_id = idx.get((node_host or "").strip().lower())
        if not host_id:
            continue
        spec = _ssh.resolve_ssh_connect_spec(host_id, hosts_config)
        if spec.get("disabled") or spec.get("error") or not spec.get("host"):
            continue
        if not spec.get("private_key") and not spec.get("password"):
            continue
        spec["socket_path"] = "/var/run/docker.sock"
        filled = 0
        try:
            async with docker_direct.connect_resolved(
                spec, node_id=f"swarm:{node_host}") as cli:
                for cid in cids:
                    try:
                        st, payload, _snip = await cli.get(
                            f"/containers/{cid}/stats?stream=false")
                    except docker_direct.DockerDirectError:
                        continue
                    if st == 200 and isinstance(payload, dict):
                        out[cid] = _parse_stats_payload(payload)
                        filled += 1
            if filled:
                print(f"[stats] SSH stats-fallback: {node_host} (host_id={host_id}) "
                      f"filled {filled}/{len(cids)} container(s) Portainer couldn't")
        except (asyncio.CancelledError, KeyboardInterrupt):
            raise
        except docker_direct.DockerDirectError as e:
            print(f"[stats] SSH stats-fallback {node_host} skipped: {e}")
        except Exception as e:  # noqa: BLE001
            print(f"[stats] SSH stats-fallback {node_host} failed: {type(e).__name__}: {e}")
    return out


async def _one_container_stats(
    client: httpx.AsyncClient, ep: str, cid: str, node: Optional[str] = None,
    *, fallback_nodes: Optional[list[str]] = None,
) -> Optional[dict]:
    """One-shot Docker stats for a running container. Returns None on failure.

    If ``node`` is known (Swarm task containers), first try with
    ``X-PortainerAgent-Target: <node>`` on a short timeout. Needed for
    single-replica services on worker nodes where Portainer's default
    aggregation doesn't resolve the container. On any failure, fall back
    to the untargeted call so we don't regress containers that today
    work fine without a target header.

    Both branches log the response status / error code on failure —
    when the per-service stats row reads as ``—`` for a worker-node
    container, the diagnostic line in Admin → Logs is the primary
    path for figuring out why (e.g. ``404`` means the agent doesn't
    have the cid; a connection error means the agent isn't deployed
    on that node at all and there's no API path through Portainer).
    """
    # Per-use reads of the timeout knobs so a Save in Admin → Config
    # takes effect on the next gather without a restart. Defaults are
    # 12s targeted / 10s untargeted (see TUNABLES). Pre-fix the
    # targeted timeout was hardcoded 4s — operator-reported that
    # Portainer's agent forwarding to busy worker nodes routinely
    # exceeded 4s, so the call would time out and the untargeted
    # fallback would 404 (manager doesn't have the worker's cid),
    # ultimately rendering as `—` in the UI even though the agent
    # would have responded if given more time.
    targeted_to = float(tuning.tuning_int(Tunable.STATS_TARGETED_TIMEOUT_SECONDS))
    untargeted_to = float(tuning.tuning_int(Tunable.STATS_UNTARGETED_TIMEOUT_SECONDS))
    url = f"{portainer.PORTAINER_URL}{ep}/containers/{cid}/stats?stream=false"
    targeted_status: Optional[int] = None
    targeted_err: Optional[str] = None
    if node:
        # Retry-on-500 loop for the agent-targeted call. Operator-
        # observed pattern: with 16 concurrent stats requests fanning
        # through one Portainer Swarm-agent forwarder, a small subset
        # 500s with empty body — likely transient overload of the
        # agent's per-target queue rather than the container being
        # gone (the container WAS in the per-node sweep moments
        # earlier, and `?stream=true` with one frame typically works
        # on retry). Two short retries with linear backoff catch the
        # transient case without hanging the gather on a genuinely
        # broken cid (which 500s persistently → falls through to the
        # untargeted call → 404 → diagnostic log).
        for attempt in range(3):
            try:
                r = await client.get(
                    url, headers=portainer.headers(agent_target=node),
                    timeout=targeted_to,
                )
                if r.status_code == 200:
                    return _parse_stats_payload(r.json())
                targeted_status = r.status_code
                # Only retry on 5xx — 404 means the agent doesn't have
                # the cid, which won't change with a retry.
                if r.status_code < 500 or attempt == 2:
                    break
            except (asyncio.CancelledError, KeyboardInterrupt):
                raise
            except Exception as e:  # noqa: BLE001
                targeted_err = f"{type(e).__name__}: {e}"
                if attempt == 2:
                    break
            # Linear backoff between attempts: 0.3s, 0.7s. Keeps the
            # total worst-case at targeted_to + 1s overhead so a fleet
            # of 100 stats calls doesn't blow the gather wall-clock.
            await asyncio.sleep(0.3 + 0.4 * attempt)
    untargeted_status: Optional[int] = None
    untargeted_err: Optional[str] = None
    try:
        r = await client.get(url, headers=portainer.headers(), timeout=untargeted_to)
        if r.status_code == 200:
            return _parse_stats_payload(r.json())
        untargeted_status = r.status_code
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001
        untargeted_err = f"{type(e).__name__}: {e}"

    # Brute-force fallback — try each OTHER known Swarm hostname as
    # agent_target. Catches the case where the tasks-endpoint NodeID
    # points at a node whose Portainer agent doesn't actually host
    # the cid (stale scheduler state, container moved between nodes
    # mid-gather, or per-node /containers/json gap that left the cid
    # off the resolved-node sweep). Single-attempt per fallback host
    # — no retry — so a 5-node fleet pays at most 4 extra calls per
    # failing cid. Skips the originally-tried `node` to avoid double-
    # billing the retry that already happened.
    fallback_status_map: dict[str, int] = {}
    if fallback_nodes:
        for alt in fallback_nodes:
            if alt == node or not alt:
                continue
            try:
                r = await client.get(
                    url, headers=portainer.headers(agent_target=alt),
                    timeout=targeted_to,
                )
                if r.status_code == 200:
                    payload = _parse_stats_payload(r.json())
                    print(f"[stats] {cid[:12]} fallback agent_target={alt} succeeded "
                          f"(originally resolved to {node!r})")
                    return payload
                fallback_status_map[alt] = r.status_code
            except (httpx.HTTPError, OSError, ValueError) as fb_err:
                fallback_status_map[alt] = -1
                print(f"[stats] {cid[:12]} fallback agent_target={alt} err: "
                      f"{type(fb_err).__name__}: {fb_err}")

    # All paths exhausted — log a single diagnostic line that captures
    # every attempt's status code so the operator can see exactly
    # which agent has the cid (or doesn't).
    parts = []
    if node:
        parts.append(f"agent_target={node} status={targeted_status or 'err'}"
                     + (f" ({targeted_err})" if targeted_err else ""))
    if untargeted_status is not None:
        parts.append(f"untargeted status={untargeted_status}")
    elif untargeted_err:
        parts.append(f"untargeted err: {untargeted_err}")
    if fallback_status_map:
        fb_parts = ", ".join(f"{h}={s}" for h, s in fallback_status_map.items())
        parts.append(f"fallback {{{fb_parts}}}")
    # `warning:` token routes through logic/logs.py:_severity_for
    # into the WARN bucket — a per-container stats failure where
    # EVERY agent attempt missed is a real signal the operator wants
    # to see in amber, not just INFO noise. Distinct from a probe
    # error (would be ERROR via the `error` keyword) and distinct
    # from a deliberate skip (no log line at all).
    if parts:
        print(f"[stats] warning: {cid[:12]} no stats — " + "; ".join(parts))
    else:
        print(f"[stats] warning: {cid[:12]} no stats")
    return None


_running: Optional[asyncio.Task] = None


async def gather_stats() -> None:
    """Measure every container now. A page and the sampler that ask at the same
    time share one round."""
    global _running
    if _running is None or _running.done():
        _running = asyncio.create_task(_gather_stats_impl(), name="gather-stats")
    await asyncio.shield(_running)


async def _measured_rows(interval: float) -> list:
    """Rows for the history, from numbers that are new since the last ones.

    Usage used to be measured only while somebody had a page open; the rest of
    the time the last numbers were stored again and again, and a night looked
    like one flat line. So this measures by itself when nobody else did."""
    global _last_written_ts
    if time.time() - (_stats_cache.get("ts") or 0.0) > interval / 2:
        await gather_stats()
    measured = _stats_cache.get("ts") or 0.0
    if measured <= _last_written_ts:
        return []  # couldn't be measured: a gap says so, old numbers wouldn't
    _last_written_ts = measured
    return _stats_sample_rows()


async def _gather_stats_impl() -> None:
    """Compute per-item CPU/memory/disk using the latest gather cache.

    Services aggregate stats across all their running task containers.
    Standalone containers map directly by ID.
    """
    items_cache = _gather_mod.get_cache()
    if not items_cache["items"]:
        # Diagnostic — surfaces the early-return that would explain
        # why /api/stats returns {} despite stats_samples being
        # populated. The operator log capture will pin the cause.
        print(f"[stats] gather_stats early-return: items_cache empty (size={len(items_cache.get('items') or [])})")
        return
    if not portainer.is_configured():
        # Portainer not configured — skip the Portainer stats path, but still
        # compute stats for any direct-Docker (Portainer-less) nodes that ARE
        # the sole backend so their CPU / memory bars populate.
        print("[stats] gather_stats: portainer.is_configured() == False — "
              "direct-Docker nodes only")
        try:
            out = await _docker_node_stats()
        except (asyncio.CancelledError, KeyboardInterrupt):
            raise
        except Exception as e:  # noqa: BLE001
            print(f"[docker] stats-only gather failed: {type(e).__name__}: {e}")
            out = {}
        if out:
            _stats_cache["stats"] = out
            _stats_cache["ts"] = time.time()
        return
    print(f"[stats] gather_stats start: items={len(items_cache['items'])}")
    # The AsyncClient's default timeout governs the per-node sweep
    # below — for unreachable workers, each Portainer call waits the
    # full timeout before raising ConnectTimeout. Was hardcoded 30s;
    # binding to the same TUNABLE that already governs the per-
    # container stats calls (`STATS_TARGETED_TIMEOUT_SECONDS`, default
    # 12s) means operators dialing down for faster fleet recovery get
    # 12s per-node sweep failures instead of 30s. The per-call
    # `_one_container_stats` path already used `targeted_to`; the
    # client-level default was the missing piece. Fallback to the
    # legacy 30s if the tunable read raises (corrupt DB state).
    try:
        _client_to = float(tuning.tuning_int(Tunable.STATS_TARGETED_TIMEOUT_SECONDS))
    except (KeyError, ValueError, TypeError):
        _client_to = 30.0
    async with httpx.AsyncClient(verify=bool(portainer.VERIFY_TLS), timeout=_client_to) as client:
        ep = f"/api/endpoints/{portainer.PORTAINER_ENDPOINT_ID}/docker"

        # Container LIST — per-node sweep when the Swarm has 2+ nodes. The
        # unrouted ``/containers/json`` call returns only the manager's
        # containers in modern Portainer agent-mode endpoints, which means
        # worker-node containers (e.g. a single-replica service pinned to a
        # worker) never enter ``svc_by_cid`` / ``size_root_by_cid`` /
        # ``running_cids`` — the per-item walk finds no CID matching the
        # service and ``has_stats`` / ``has_size`` stay False. The
        # ``_one_container_stats`` agent-target dance below is correct but
        # never gets invoked because the CID is missing from the LIST to
        # begin with. Solution mirrors ``logic.gather.py``'s own per-node
        # sweep at line 1142+: fan out per host, dedup by Id, derive
        # cid → host directly from which sweep returned the entry.
        # Single-node deploys keep the unrouted fast-path.
        nodes_by_id = items_cache.get("nodes") or {}
        hostnames = [h for h in nodes_by_id.values() if h]
        sweep_node_by_cid: dict[str, str] = {}
        try:
            if len(hostnames) >= 2:
                # Short-circuit any node that recently failed —
                # skipping its probe entirely instead of paying
                # the full client timeout AGAIN. Operators with
                # 1+ unreachable workers were seeing every /api/stats
                # call queue 12s behind the dead worker; this latches
                # the failure for `tuning_stats_per_node_unreachable_
                # ttl_seconds` (default 60s) and frees the executor
                # for /api/healthz + /api/me + drawer fetches.
                try:
                    _unreach_ttl = float(tuning.tuning_int(
                        Tunable.STATS_PER_NODE_UNREACHABLE_TTL_SECONDS,
                    ))
                except (KeyError, ValueError, TypeError):
                    _unreach_ttl = 60.0
                _now_ts = time.time()

                # noinspection PyShadowingNames
                async def _per_node(h: str):
                    """Per-host /containers/json fan-out; swallows per-node errors to keep the sweep alive.
                    Skips known-unreachable workers within the TTL window."""
                    last_fail = _per_node_unreachable.get(h)
                    if last_fail is not None and (_now_ts - last_fail) < _unreach_ttl:
                        # Quiet skip — first failure log fired up to
                        # `_unreach_ttl` seconds ago; spamming the
                        # same line on every poll would drown out
                        # real errors. Operators see the empty list
                        # via the gather_stats merged-size summary
                        # below.
                        return h, []
                    try:
                        result = await portainer.pg(
                            client,
                            f"{ep}/containers/json?all=1&size=1",
                            agent_target=h,
                        )
                        # Successful probe — latch off any prior
                        # unreachable mark so subsequent polls run
                        # the real probe again.
                        _per_node_unreachable.pop(h, None)
                        return h, result
                    except (httpx.HTTPError, OSError, ValueError) as node_err:
                        _per_node_unreachable[h] = _now_ts
                        # Resolve the hostname to its actual IP for
                        # the log so operators can verify WHICH
                        # address the Portainer agent attempted —
                        # a wrong DNS entry would silently route to
                        # a different host. Best-effort; fall back
                        # to "unresolved" on lookup failure.
                        try:  # in a thread: a slow DNS server would stall every request
                            _addr = await asyncio.to_thread(socket.gethostbyname, h)
                            _addr_str = f"{h}({_addr})" if _addr != h else h
                        except (OSError, socket.gaierror):
                            _addr_str = f"{h}(unresolved)"
                        # Defence-in-depth on empty exception body —
                        # ConnectTimeout sometimes stringifies blank.
                        _node_err_str = str(node_err).strip() or node_err.__class__.__name__
                        print(f"[stats] gather_stats: per-node list for {_addr_str} FAILED: "
                              f"{type(node_err).__name__}: {_node_err_str} "
                              f"(suppressing repeat logs for {int(_unreach_ttl)}s)")
                        return h, []

                per_node = await asyncio.gather(*(_per_node(h) for h in hostnames))
                seen: dict[str, dict[str, Any]] = {}
                for h, lst in per_node:
                    for c in (lst or []):
                        cid = c.get("Id")
                        if not cid:
                            continue
                        # In more than one node's list: Portainer answered for
                        # the whole cluster, so the list doesn't say whose it is.
                        sweep_node_by_cid[cid] = "" if cid in seen else h
                        seen[cid] = c
                containers: list[dict[str, Any]] = list(seen.values())
                print(f"[stats] gather_stats: per-node sweep hosts={hostnames} "
                      f"sizes={[len(lst) for _, lst in per_node]} "
                      f"merged={len(containers)}")
            else:
                containers = await portainer.pg(
                    client, f"{ep}/containers/json?all=1&size=1",
                )
                print(f"[stats] gather_stats: containers fetched={len(containers)}")
        except (asyncio.CancelledError, KeyboardInterrupt):
            raise
        except Exception as e:  # noqa: BLE001
            print(f"[stats] gather_stats: containers fetch FAILED: {type(e).__name__}: {e}")
            containers = []

        # Track two sizes per container:
        # size_root = full image size on disk (SizeRootFs). Always non-zero and
        #             the number a user thinks of when they say "disk size".
        # size_rw   = writable-layer delta. Useful to spot containers that are
        #             leaking data into their filesystem, but usually ~0.
        size_root_by_cid: dict[str, int] = {}
        size_rw_by_cid: dict[str, int] = {}
        svc_by_cid: dict[str, Optional[str]] = {}
        # cid → hostname, most certain first: what Portainer's agent notes on the
        # container, Swarm's own node label, the task it belongs to, what the
        # last refresh worked out, and last the node whose list it was in.
        # _one_container_stats falls back to the untargeted request on
        # failure, so a wrong hint only costs one extra call.
        task_node_by_id = items_cache.get("task_node_by_id") or {}
        container_node_by_id = items_cache.get("container_node_by_id") or {}
        node_by_cid: dict[str, Optional[str]] = {}
        running_cids: list[str] = []
        for c in containers:
            cid = c["Id"]
            size_root_by_cid[cid] = c.get("SizeRootFs", 0) or 0
            size_rw_by_cid[cid] = c.get("SizeRw", 0) or 0
            labels = c.get("Labels") or {}
            svc_by_cid[cid] = labels.get("com.docker.swarm.service.id")
            named = portainer.node_named_on(c)
            node = (
                (named if named in hostnames else "")
                or nodes_by_id.get(labels.get("com.docker.swarm.node.id"))
                or task_node_by_id.get(labels.get("com.docker.swarm.task.id"))
                or container_node_by_id.get(cid)
                or sweep_node_by_cid.get(cid) or None)
            node_by_cid[cid] = node
            if (c.get("State") or "").lower() == "running":
                running_cids.append(cid)

        # Tasks-driven backfill — load-bearing for Swarm setups where
        # Portainer's ``/containers/json`` (even per-node with
        # ``X-PortainerAgent-Target``) doesn't expose worker-node
        # containers at all. The Tasks API is Swarm's own state, not
        # the per-node Docker daemon's, so it's visible from the
        # manager regardless of agent topology — every running task
        # carries ``Status.ContainerStatus.ContainerID`` + ``NodeID``.
        # We use that to build (cid, node, service_id) tuples
        # AUTHORITATIVELY, then call ``_one_container_stats`` per
        # tuple. CPU + memory will work; ``size_root`` / ``size_rw``
        # remain 0 for tasks whose cid was never in the containers
        # list (no per-node ``size=1`` data to read), which is the
        # acceptable trade-off — disk size is secondary; CPU + memory
        # are what the operator reads first.
        # Track the URL explicitly so the failure log surfaces WHICH
        # Portainer endpoint timed out — the path + endpoint id alone
        # are ambiguous when the operator has multiple Portainer
        # instances in the same fleet OR when DNS is routing to the
        # wrong manager. Same `target=<url>` convention every other
        # sampler log line uses for operator-visible probe context.
        _tasks_path = f"{ep}/tasks"
        _tasks_target = f"{portainer.PORTAINER_URL.rstrip('/')}{_tasks_path}"
        try:
            tasks = await portainer.pg(client, _tasks_path)
        except (asyncio.CancelledError, KeyboardInterrupt):
            raise
        except Exception as e:  # noqa: BLE001
            # Defence-in-depth on empty exception body — ConnectTimeout
            # often stringifies blank, leaving the log line as
            # `tasks fetch FAILED: ConnectTimeout:` with nothing
            # after the colon. Fall back to the class name so the
            # log carries SOMETHING actionable. Same fix shape as
            # the host_net_sampler / telegram_listener / registry
            # auth fetch lines.
            _err_str = str(e).strip() or e.__class__.__name__
            print(f"[stats] gather_stats: tasks fetch FAILED — "
                  f"target={_tasks_target} {type(e).__name__}: {_err_str}")
            tasks = []
        tasks_added = 0
        # Cids known ONLY via the Swarm tasks endpoint (not in the
        # per-node container sweep). Used by the agent-health
        # detection at the end of this function — see comment there.
        _task_derived_cids: set[str] = set()
        for t in (tasks or []):
            status = t.get("Status") or {}
            if status.get("State") != "running":
                continue
            cstat = status.get("ContainerStatus") or {}
            tcid = cstat.get("ContainerID") or ""
            if not tcid:
                continue
            nid = t.get("NodeID")
            tnode = nodes_by_id.get(nid) if nid else None
            tsid = t.get("ServiceID") or None
            # Wire the task into the running-stats pipeline regardless
            # of whether the cid was already in the merged container
            # list. If it WAS in the list, we just refine the node
            # mapping (tasks-derived NodeID is more authoritative than
            # the per-node sweep when both disagree). If it WASN'T, we
            # add it WITHOUT a size_root_by_cid entry — leaving size
            # dicts unpopulated keeps ``has_size=False`` on the per-
            # item walk so disk renders as ``—`` (unknown) rather than
            # the misleading ``0 B``. CPU + memory go through the
            # separate stats fetch which doesn't depend on size data.
            if tcid not in svc_by_cid:
                svc_by_cid[tcid] = tsid
                running_cids.append(tcid)
                tasks_added += 1
                # Mark this cid as TASK-DERIVED (i.e. only visible
                # via the Swarm tasks API, not the per-node container
                # sweep). The agent-health detection below counts
                # ONLY these toward "worker agent unhealthy" because
                # they're the ONLY cids whose /stats call genuinely
                # requires the worker's Portainer agent to respond.
                # Manager-aggregated cids (in the per-node sweep)
                # might respond via Swarm visibility on the manager
                # even when the worker's agent is dead — counting
                # them would reset the failure tally and suppress
                # the banner.
                _task_derived_cids.add(tcid)
            elif tsid and not svc_by_cid.get(tcid):
                svc_by_cid[tcid] = tsid
            # Task-derived node beats every other source — the
            # scheduler authored the assignment.
            if tnode:
                node_by_cid[tcid] = tnode
        if tasks_added:
            print(f"[stats] gather_stats: tasks added {tasks_added} cid(s) "
                  f"not present in container list (worker-node visibility gap)")

        sem = asyncio.Semaphore(portainer.stats_concurrency())
        # Brute-force fallback list — every Swarm hostname OmniGrid
        # knows about. Passed to `_one_container_stats` as the last-
        # ditch retry pool when both the resolved-node agent_target
        # and untargeted call fail. Built once and reused across
        # every fetch so we don't pay the dict.values() cost per cid.
        all_hostnames: list[str] = list(hostnames)

        async def fetch(fetch_cid: str):
            """Semaphore-bounded wrapper around `_one_container_stats` for one container id."""
            async with sem:
                return fetch_cid, await _one_container_stats(
                    client, ep, fetch_cid, node_by_cid.get(fetch_cid),
                    fallback_nodes=all_hostnames,
                )

        results = await asyncio.gather(*(fetch(cid) for cid in running_cids))
        stats_by_cid: dict[str, dict[str, Any]] = {cid: s for cid, s in results if s}

        # Per-Swarm-node agent-health bookkeeping. After every gather,
        # tally per-host stats success vs total TASK-DERIVED cids
        # (cids that are only visible via the Swarm tasks API, NOT
        # the per-node container sweep). Counting only task-derived
        # cids is critical: a worker node typically has BOTH manager-
        # aggregated cids (visible to the manager via Swarm
        # visibility, /stats responds via the manager) AND task-only
        # cids (the worker's actual containers — /stats requires the
        # worker's agent). The manager-aggregated cids respond fine
        # even when the worker's agent is dead, so counting them
        # would reset the failure tally and suppress the banner. A
        # node is "tried this gather" if it has ≥1 task-derived cid;
        # "passing" if at least one of those task-derived cids
        # returned stats; "failing" if every task-derived cid
        # returned None. Failing nodes increment the consecutive-
        # failure counter; passing nodes reset to 0. Once the counter
        # crosses `tuning_swarm_agent_unhealthy_threshold`, the SPA
        # banner fires. Common cause: Swarm manager bounced, Portainer
        # agents on workers didn't re-register cleanly.
        per_node_total: dict[str, int] = {}
        per_node_passed: dict[str, int] = {}
        for cid in running_cids:
            if cid not in _task_derived_cids:
                continue
            n = node_by_cid.get(cid)
            if not n:
                continue
            per_node_total[n] = per_node_total.get(n, 0) + 1
            if cid in stats_by_cid:
                per_node_passed[n] = per_node_passed.get(n, 0) + 1
        now_ts = time.time()
        # Diagnostic log line — operator-requested visibility into why
        # the agent-unhealthy banner does or doesn't fire after an
        # agent recovery. Surfaces the per-host task-derived tally
        # this gather + which hosts are currently in `_agent_health`.
        # Empty per_node_total + non-empty `_agent_health` would
        # indicate a stale entry that should be popped this tick.
        if _agent_health or per_node_total:
            current_health = ",".join(
                f"{h}:{(_agent_health[h] or {}).get('fails', 0)}"
                for h in _agent_health.keys()
            ) or "<none>"
            tally = ",".join(
                f"{h}:{p}/{t}"
                for h, t in per_node_total.items()
                for p in (per_node_passed.get(h, 0),)
            ) or "<none>"
            print(f"[stats] agent_health: tally task_cids/passed={tally} current={current_health}")
        for host in list(_agent_health.keys()):
            # Stale entry — host no longer in this gather's set; let
            # it age out so a removed node doesn't pin the banner.
            if host not in per_node_total:
                popped = _agent_health.pop(host, None)
                if popped:
                    print(f"[stats] agent_health: cleared {host} (no task-derived cids this gather; "
                          f"prior fails={popped.get('fails', 0)})")
        for host, total in per_node_total.items():
            passed = per_node_passed.get(host, 0)
            if passed > 0:
                # Any single success resets the counter — agent is alive.
                popped = _agent_health.pop(host, None)
                if popped:
                    print(f"[stats] agent_health: cleared {host} (recovered, {passed}/{total} cids "
                          f"passed; prior fails={popped.get('fails', 0)})")
            else:
                cur = _agent_health.get(host) or {
                    "fails": 0, "since_ts": now_ts, "task_cids": total,
                }
                cur["fails"] = cur.get("fails", 0) + 1
                cur["task_cids"] = total
                # since_ts is set on the FIRST bad gather, kept stable
                # so the SPA can show "broken for X minutes".
                cur.setdefault("since_ts", now_ts)
                _agent_health[host] = cur

        # Direct-Docker SSH stats fallback (opt-in). When Portainer's /stats
        # failed for a worker-node container AND the operator enabled the
        # fallback, fetch those containers' stats by SSHing to the node's Docker
        # daemon (reusing the curated host's SSH creds — the per-host
        # ssh.enabled flag is the per-node opt-in). Runs AFTER the agent-health
        # tally above so the unhealthy-agent banner still fires (the Portainer
        # agent IS down even when SSH covers the data); merging into
        # stats_by_cid here means the per-item aggregation below picks it up.
        try:
            if get_setting_bool(Settings.DOCKER_STATS_FALLBACK_ENABLED):
                failed_by_node: dict[str, list[str]] = {}
                for cid in running_cids:
                    if cid in stats_by_cid:
                        continue
                    n = node_by_cid.get(cid)
                    if n:
                        failed_by_node.setdefault(n, []).append(cid)
                if failed_by_node:
                    fb = await _portainer_node_stats_fallback(
                        failed_by_node, _load_hosts_config_raw())
                    if fb:
                        stats_by_cid.update(fb)
        except (asyncio.CancelledError, KeyboardInterrupt):
            raise
        except Exception as e:  # noqa: BLE001
            print(f"[stats] SSH stats-fallback wiring failed: {type(e).__name__}: {e}")

        out: dict[str, dict] = {}
        for item in items_cache["items"]:
            cpu = 0.0
            mem_usage = 0
            mem_limit = 0
            # Image size is per-image, not per-container. For services with
            # multiple replicas, all replicas share the same image on disk, so
            # we keep ONE representative value instead of summing.
            size_root = 0
            size_rw = 0
            has_stats = False
            has_size = False
            if item.get("type") == "service":
                sid = item["raw_id"]
                for cid, owner in svc_by_cid.items():
                    if owner != sid:
                        continue
                    if cid in size_root_by_cid:
                        # Representative image size — same for every replica.
                        size_root = max(size_root, size_root_by_cid[cid])
                        size_rw += size_rw_by_cid.get(cid, 0)
                        has_size = True
                    st = stats_by_cid.get(cid)
                    if st:
                        cpu += st["cpu_percent"]
                        mem_usage += st["mem_usage"]
                        # Sum limits across replicas — 3 replicas at 1 GB each
                        # mean the service's effective limit is 3 GB. Without
                        # this, a perfectly-utilised service could exceed 100%.
                        mem_limit += st["mem_limit"]
                        has_stats = True
            else:
                cid = item["raw_id"]
                if cid in size_root_by_cid:
                    size_root = size_root_by_cid[cid]
                    size_rw = size_rw_by_cid.get(cid, 0)
                    has_size = True
                st = stats_by_cid.get(cid)
                if st:
                    cpu = st["cpu_percent"]
                    mem_usage = st["mem_usage"]
                    mem_limit = st["mem_limit"]
                    has_stats = True
            out[item["id"]] = {
                "cpu_percent": round(cpu, 1),
                "mem_usage": int(mem_usage),
                "mem_limit": int(mem_limit),
                "size_root": int(size_root),
                "size_rw": int(size_rw),
                "has_stats": has_stats,
                "has_size": has_size,
            }
        # Direct-Docker (Portainer-less) nodes — merge their per-container
        # CPU / memory / size (fetched over SSH) into the stats map. No-op when
        # no Docker node is configured.
        try:
            out.update(await _docker_node_stats())
        except (asyncio.CancelledError, KeyboardInterrupt):
            raise
        except Exception as e:  # noqa: BLE001
            print(f"[docker] stats merge failed: {type(e).__name__}: {e}")
        _stats_cache["stats"] = out
        _stats_cache["ts"] = time.time()
        with_stats = sum(1 for v in out.values() if v.get("has_stats"))
        with_size = sum(1 for v in out.values() if v.get("has_size"))
        print(f"[stats] gather_stats wrote: items={len(out)} has_stats_true={with_stats} has_size_true={with_size}")
        # SSE — hint-only event. Stats payload is small but the SPA
        # already has /api/stats wired with TTL-aware caching, so
        # fire-and-forget with item count + ts is enough; the live
        # client refreshes via the existing endpoint.
        try:
            from logic import events as _events
            _events.publish("stats:refreshed", {
                "items": len(out),
                "with_stats": with_stats,
                "with_size": with_size,
                "ts": _stats_cache["ts"],
            })
        except Exception as e:  # noqa: BLE001
            print(f"[events] gather_stats publish failed: {e}")

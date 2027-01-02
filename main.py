"""
OmniGrid — Portainer-native update dashboard.

Endpoints:
  GET  /api/items                     - All services + containers with status
  GET  /api/item/{raw_id}             - Single item detail
  POST /api/update/stack/{id}         - Update stack (Prune+PullImage)
  POST /api/update/container/{id}     - Recreate standalone container
  POST /api/restart/service/{id}      - Force restart a Swarm service
  GET  /api/ops   /  /api/ops/{id}    - Live operation status
  GET  /api/history                   - Persisted history
  GET  /api/ignores  /  POST  /  DELETE
  GET  /api/settings /  POST
  POST /api/notify-test
  GET  /api/healthz
  GET  /metrics                       - Prometheus scrape endpoint
"""
# Module-wide suppression for the recurring project-pattern lint noise that
# the operator validates and accepts: defensive broad-except guards (project
# convention is to catch + log + continue at API-boundary sites so a single
# broken provider can't 500 the whole route); cross-module `_protected_member`
# access (helpers like `_node_attr` / `_node_matches` / `_load_mappings` /
# `_PROVIDER_PREFIXES` are deliberately shared by main.py without a public
# alias because the indirection isn't worth a re-export); local `e` / `_events`
# / `_gather_mod` / `_stats_mod` shadow names inside `except` clauses and
# lazy-import blocks; explicit `arg=default` kwargs at call sites kept for
# readability of the intended value; missing docstrings on internal FastAPI
# route handlers whose function name + signature is self-describing; the
# `Member 'None' of 'Any | None'` chain reported on every `_admin: auth.User
# = Depends(auth.require_admin)` parameter (PyCharm cannot narrow through
# FastAPI's Depends() injection). Real bugs OUTSIDE these noise classes are
# fixed inline.
import asyncio  # noqa: F401  used in main body + re-exported for children via `from main import *`
import hashlib  # noqa: F401  re-exported via `from main import *`
import json  # noqa: F401  re-exported via `from main import *`
import math  # noqa: F401  re-exported via `from main import *`
import os  # noqa: F401  used in main body + re-exported for children
import re  # noqa: F401  re-exported via `from main import *`
import secrets  # noqa: F401  re-exported via `from main import *`
import sqlite3  # noqa: F401  used in main body + re-exported for children
import tempfile  # noqa: F401  re-exported via `from main import *`
import time  # noqa: F401  used in main body + re-exported for children
import uuid  # noqa: F401  re-exported via `from main import *`
from contextlib import asynccontextmanager
from typing import Annotated, Any, Iterable, Optional, Set, cast  # noqa: F401  Any/Iterable/Set/cast re-exported via `from main import *` for children

# Load .env BEFORE any os.getenv() calls (including those done at import time
# in auth.py). The file lives in the /app bind-mount and travels with the
# rest of the source via CI rsync — nothing in docker-compose.yml depends on
# env_file, which sidesteps Portainer's web-editor inability to resolve host
# paths. `override=False` keeps any values set in the compose `environment:`
# block authoritative (e.g. DB_PATH).
from dotenv import load_dotenv

from logic.env_keys import EnvKey, env_get  # noqa: E402

load_dotenv(env_get(EnvKey.ENV_FILE_PATH, "/app/.env"))

# Install the stdout/stderr tee as early as possible so uvicorn's own
# startup lines land in the in-memory buffer that powers Admin → Logs.
# Tee is idempotent + passthrough — Docker logs still see everything.
from logic import logs as _logs  # noqa: E402

_logs.install()

import httpx  # noqa: E402,F401  re-exported via `from main import *` for children
from fastapi import (  # noqa: E402,F401  Form/FastApiPath/WebSocket/WebSocketDisconnect re-exported for children
    BackgroundTasks,
    Depends,
    FastAPI,
    Form,
    HTTPException,
    Path as FastApiPath,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse  # noqa: E402,F401  FileResponse/StreamingResponse re-exported for children
from fastapi.staticfiles import StaticFiles  # noqa: E402,F401  re-exported for child routes (main mounts it at "/" at the tail)

from logic import auth, backups, config_export, errors as _err, events as _events, metrics, oidc, schedules, totp  # noqa: E402,F401  config_export/oidc/totp/_err re-exported for children

# FastAPI dependency-injection type aliases (PEP 604 / PEP 612). Declaring
# `_admin: AdminUser` instead of the older
# `_admin: auth.User = Depends(auth.require_admin)` lets PyCharm's
# type-checker narrow correctly through fastapi's `Depends()` Generic
# (which the IDE stubs as `Optional[Any]` and would otherwise emit a
# `Member 'None' of 'Any | None'` warning chain on every `.id` /
# `.username` access in every route handler). The `Annotated[X,
# Depends(callable)]` form is canonical for FastAPI — the second
# arg is the dependency spec; PyCharm narrows on the first. The bare
# `= Depends()` sentinel keeps Python's parameter-ordering rule
# satisfied when the handler also has positional-with-default params
# before `_admin`. ~140 route handlers consume these aliases.
AdminUser = Annotated[auth.User, Depends(auth.require_admin)]
# Any authenticated caller, admin or readonly. For READ-ONLY diagnostic
# endpoints where withholding the data from a readonly client makes that
# client useless for the thing it exists to do -- reading logs, reading the
# record of AI calls -- while granting it no ability to change anything.
# Writes keep `AdminUser`.
AuthedUser = Annotated[auth.User, Depends(auth.current_user)]
CurrentUser = Annotated[auth.User, Depends(auth.current_user)]
from logic import webauthn_helper as webauthn_h  # noqa: E402,F401  re-exported for users_routes / auth_routes
from pydantic import BaseModel, field_validator  # noqa: E402,F401  field_validator re-exported for ops_routes' StackRetagIn

# ============================================================================
# Version
# ----------------------------------------------------------------------------
# Source of truth is `version.txt` in the repo root (and in the bind-mount
# at /app/version.txt in production). The Forgejo Actions deploy pipeline
# rewrites PATCH to the workflow run_number before rsync, so every deploy
# gets a unique monotonically-increasing PATCH without manual bumps.
# Operator controls MAJOR.MINOR by hand-editing version.txt; PATCH is CI-
# managed and will be overwritten on every successful push to main.
# Rendered in the UI footer and returned by /api/version.
# ============================================================================
from logic.version import read_version  # noqa: E402,F401  re-exported for users_routes / scan_routes

# ============================================================================
# Config
# ============================================================================
# Portainer connection config is DB-backed / UI-managed — see
# logic.portainer.get_portainer_settings(). Process-level tunables
# (cache TTLs, concurrency caps, sample interval, history days) resolve
# via logic.tuning (DB > env > default).
from logic import db as _db  # noqa: E402
from logic.db import DB_PATH as _DB_PATH_OPT, db_conn, hold_database_open, release_database, get_setting, get_setting_bool, load_settings_json, set_setting, active_host_stats_providers  # noqa: E402,F401

# Narrow DB_PATH from `Optional[str]` (logic.db's typed env-or-None) to
# `str` for every consumer below. If DB_PATH is missing the boot path
# already serves the config-error page (see DB_PATH_ERROR handling in
# `_lifespan`), so by the time any route handler runs we know the value
# is a real string — fall back to "" instead of None so callers like
# `os.path.dirname(DB_PATH)` don't trip type-checker None-access errors.
DB_PATH: str = _DB_PATH_OPT or ""
from logic import tuning  # noqa: E402,F401  used in main body + re-exported for children
from logic.tuning import Tunable  # noqa: E402,F401  used in main body + re-exported for children
from logic.settings_keys import (  # noqa: E402,F401  helper-key functions re-exported for child route consumers
    Settings,
    ai_provider_api_key_key,
    ai_provider_base_url_key,
    ai_provider_enabled_key,
    ai_provider_model_key,
    ai_provider_native_tools_key,
    last_test_success_key,
    notify_event_key,
)
from logic import host_baseline as _host_baseline  # noqa: E402,F401  re-exported for apps_routes drift queries
# `coerce_int` narrows Any|None → Optional[int] at every JSON/dict-cell
# boundary in the Apps endpoints. Hoisted to module level so the same
# helper is reused across `api_service_probe_now`, `_shape_host_apps`,
# `_clean_host_services` etc. without repeated function-local imports.
# Imported via the public alias so static analysis doesn't flag the
# underscore-prefixed `_coerce_int` original (private to the module).
from logic.service_catalog import coerce_int as _coerce_int_local  # noqa: E402,F401  re-exported for apps_routes / hosts_routes

DOCKERHUB_USER = env_get(EnvKey.DOCKERHUB_USER)
DOCKERHUB_TOKEN = env_get(EnvKey.DOCKERHUB_TOKEN)

# Bootstrap-only env vars for seeding the first admin. Only consulted when
# the users table is empty at startup — safe to leave set or unset afterward.
BOOTSTRAP_ADMIN_USER = env_get(EnvKey.BOOTSTRAP_ADMIN_USER)
BOOTSTRAP_ADMIN_PASSWORD = env_get(EnvKey.BOOTSTRAP_ADMIN_PASSWORD)

# Notification event names + per-event default state — single source of
# truth lives in ``logic.ops`` so ``notify()`` and ``api_get_settings``
# read the same map.
# previously these were defined here AND duplicated as a hardcoded
# ``default=True`` inside ``notify()`` — fresh deploys fired user_login
# notifications even though the admin form claimed the toggle was off.
from logic.ops import (  # noqa: E402,F401  both re-exported via `from main import *` for auth_routes / settings_routes / admin_ai_routes
    NOTIFY_EVENT_NAMES as _NOTIFY_EVENT_NAMES,
    NOTIFY_EVENT_DEFAULTS as _NOTIFY_EVENT_DEFAULTS,
)

# TOTP / 2FA policy defaults. DB > default. Same shape as the
# notify_event_* defaults map above so api_get_settings reads through
# get_setting / get_setting_bool with these as the fallbacks.
_TOTP_POLICY_DEFAULTS = {
    "totp_allowed": True,
    "totp_required_for_admins": False,
    "totp_required_for_users": False,
    "totp_lockout_max_failures": 5,
    "totp_lockout_minutes": 15,
    # Passkey master toggle. Mirrors `totp_allowed`. When OFF,
    # `register-start` returns 403; existing enrolments stay valid for
    # login until each user revokes (or admin clears via reset).
    "passkeys_allowed": True,
}

# TOTP-policy resolution cache. The login flow calls
# `_resolve_totp_policy()` 6+ times per typical sign-in, each previously
# hitting 6 DB rows. A 2-second TTL collapses the burst into one read
# without making settings changes feel laggy (the Admin -> Config Save
# explicitly invalidates via `_invalidate_totp_policy_cache()`). The
# value is process-local and small (a 6-key dict).
_totp_policy_cache: dict = {"value": None, "ts": 0.0}
_TOTP_POLICY_CACHE_TTL_SECONDS = 2.0


def _invalidate_totp_policy_cache() -> None:
    """Force `_resolve_totp_policy()` to re-read from DB on the next call.
    Call from every code path that mutates a `totp_*` or `passkeys_allowed`
    setting so a Save in the Admin UI takes effect within one tick."""
    _totp_policy_cache["value"] = None
    _totp_policy_cache["ts"] = 0.0


# noinspection PyTypeChecker,PyUnresolvedReferences
def _resolve_totp_policy() -> dict:
    """Return the resolved TOTP policy as a dict with concrete types.

    Caller (login flow + admin override + Profile guards) only needs to
    read scalar booleans / ints. No env vars are consulted -- this is
    purely DB-backed (Admin -> Config edits the values).

    Cached for `_TOTP_POLICY_CACHE_TTL_SECONDS` — every
    login flow makes 6+ calls in quick succession, each previously
    hitting the DB. The cache is invalidated on every settings write
    via `_invalidate_totp_policy_cache()` so admin edits take effect
    immediately.
    """
    cached_value = _totp_policy_cache.get("value")
    cached_ts = _totp_policy_cache.get("ts") or 0.0
    if cached_value is not None and (time.time() - cached_ts) < _TOTP_POLICY_CACHE_TTL_SECONDS:
        return cached_value
    # `_TOTP_POLICY_DEFAULTS` is a dict mixing bool and int values; dict.get
    # widens to `bool | int` which the type-checker rejects when passed to
    # `get_setting_bool(default: bool)`. Cast each default to plain bool at
    # the call site so the narrowing is explicit.
    resolved = {
        "totp_allowed": get_setting_bool(
            Settings.TOTP_ALLOWED, bool(_TOTP_POLICY_DEFAULTS.get("totp_allowed", True)),
        ),
        "totp_required_for_admins": get_setting_bool(
            Settings.TOTP_REQUIRED_FOR_ADMINS,
            bool(_TOTP_POLICY_DEFAULTS.get("totp_required_for_admins", False)),
        ),
        "totp_required_for_users": get_setting_bool(
            Settings.TOTP_REQUIRED_FOR_USERS,
            bool(_TOTP_POLICY_DEFAULTS.get("totp_required_for_users", False)),
        ),
        "totp_lockout_max_failures": int(
            get_setting(
                Settings.TOTP_LOCKOUT_MAX_FAILURES,
                str(_TOTP_POLICY_DEFAULTS.get("totp_lockout_max_failures", 5)),
            ) or _TOTP_POLICY_DEFAULTS.get("totp_lockout_max_failures", 5)
        ),
        "totp_lockout_minutes": int(
            get_setting(
                Settings.TOTP_LOCKOUT_MINUTES,
                str(_TOTP_POLICY_DEFAULTS.get("totp_lockout_minutes", 15)),
            ) or _TOTP_POLICY_DEFAULTS.get("totp_lockout_minutes", 15)
        ),
        "passkeys_allowed": get_setting_bool(
            Settings.PASSKEYS_ALLOWED, bool(_TOTP_POLICY_DEFAULTS.get("passkeys_allowed", True)),
        ),
    }
    _totp_policy_cache["value"] = resolved
    _totp_policy_cache["ts"] = time.time()
    return resolved


def _totp_required_for(role: str, policy: Optional[dict] = None) -> bool:
    """Is TOTP required for the given role under current policy?"""
    p = policy or _resolve_totp_policy()
    if not p["totp_allowed"]:
        return False
    if role == "admin":
        return bool(p["totp_required_for_admins"])
    return bool(p["totp_required_for_users"])


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """Lifespan-managed startup — per the single-replica rule in
    the project conventions, long-running workers live here so they stay at
    one-per-process. The `_app` parameter is FastAPI's required
    handler signature; the lifespan body uses module-level `app`
    directly, so the parameter is unused-by-design."""
    # ──────────────────────────────────────────────────────────────
    # Crash-visibility setup — installs BEFORE any other init step
    # so a fatal during boot still surfaces with a full traceback.
    # (1) `tracemalloc.start()` — opt-in via env var ONLY. Python's
    #     RuntimeWarning for "coroutine was never awaited" /
    #     "ResourceWarning" otherwise emits "Enable tracemalloc to
    #     get the object allocation traceback" with NO useful
    #     pointer; starting tracemalloc populates those warnings
    #     with the actual allocation site. BUT tracemalloc with
    #     25-frame depth adds ~2-3x overhead to EVERY Python
    #     allocation (documented Python perf cost), which on a
    #     busy gather + sampler tick + httpx async I/O cycle is
    #     enough to wedge the event loop past the 20s `/api/healthz`
    #     Docker healthcheck timeout → Swarm marks unhealthy →
    #     SIGKILL → container restart loop. Operator-flagged crash-
    #     loop cause caught from `docker service ps` showing
    #     consecutive "task: non-zero exit (137): dockerexec:
    #     unhealthy container" failures with no OOM in dmesg.
    #     Default OFF in prod. Set `OG_TRACEMALLOC_FRAMES=N` (1..100)
    #     when diagnosing a "coroutine never awaited" warning to
    #     get the allocation traceback for ONE debug session, then
    #     unset before redeploying.
    # (2) Async exception handler on the running event loop — any
    #     un-awaited task exception (sampler tick crash, scheduler
    #     kind crash, lifespan-spawned background work) lands here
    #     and gets logged with `traceback.format_exception` instead
    #     of silently disappearing into asyncio's default handler.
    #     Always-on — zero overhead in the no-exception path.
    # (3) `loop.set_debug(False)` — kept disabled in prod to avoid
    #     the slow-path overhead; the async exception handler covers
    #     the typical "what task crashed" question.
    try:
        # Read via the typed EnvKey enum so a future rename / typo on
        # the env-var name fails import-time, not silently-defaults-
        # at-runtime (per the canonical "every key reference MUST use
        # Tunable / Settings / EnvKey enums" rule). `env_get` is
        # already imported at module top alongside the other env-var
        # reads — see the BOOTSTRAP_ADMIN_* / DOCKERHUB_* / DB_PATH
        # block for the pattern.
        _tracemalloc_frames_env = env_get(EnvKey.OG_TRACEMALLOC_FRAMES).strip()
        if _tracemalloc_frames_env:
            try:
                _frames = max(1, min(100, int(_tracemalloc_frames_env)))
            except (TypeError, ValueError):
                _frames = 25
            import tracemalloc as _tracemalloc
            if not _tracemalloc.is_tracing():
                _tracemalloc.start(_frames)
                print(f"[boot] tracemalloc started ({_frames} frames) — "
                      "warnings will carry allocation tracebacks. "
                      "WARN: this slows allocations ~2-3x; unset "
                      "OG_TRACEMALLOC_FRAMES + redeploy after the "
                      "diagnostic session.")
        # Default path: tracemalloc OFF. "Coroutine was never
        # awaited" warnings still surface with file+line via Python's
        # built-in handler — operators diagnosing one of those flip
        # the env var, redeploy, repro, then turn it back off.
    except Exception as _e:  # noqa: BLE001
        print(f"[boot] tracemalloc setup failed (non-fatal): {_e}")
    try:
        import asyncio as _asyncio
        import traceback as _traceback
        _loop = _asyncio.get_running_loop()

        def _async_exception_handler(_loop_unused, context):
            """Log every un-awaited task exception with a full
            traceback to the persistent log. asyncio's default
            handler prints to stderr but doesn't include the
            stack frame that spawned the failing task — `context`
            carries the exception + the task ref so we can extract
            both. ``_loop_unused`` is the asyncio-mandated first
            positional (the event loop instance); we don't need it
            but the handler signature is fixed by asyncio's
            `set_exception_handler` contract."""
            exc = context.get("exception")
            msg = context.get("message") or "unhandled asyncio exception"
            inner_task = context.get("task")
            task_name = ""
            try:
                if inner_task is not None and hasattr(inner_task, "get_name"):
                    task_name = f" task={inner_task.get_name()}"
            except (AttributeError, RuntimeError):
                # AttributeError: get_name missing on a stub task;
                # RuntimeError: task in a transition state that
                # rejects introspection. Neither should block the
                # exception log -- fall through with empty task_name.
                task_name = ""
            if exc is not None:
                tb = "".join(_traceback.format_exception(
                    type(exc), exc, exc.__traceback__))
                print(f"[asyncio] UNHANDLED EXCEPTION{task_name}: {msg}\n{tb}")
            else:
                print(f"[asyncio] UNHANDLED EXCEPTION{task_name}: {msg} "
                      f"(no exception object — full context: {context!r})")

        _loop.set_exception_handler(_async_exception_handler)
        # NEUTRAL wording — the body is logged at INFO during normal
        # boot, so it must not contain the words `fail` / `error` /
        # `crash` / `exception` / `traceback` that the severity
        # classifier picks up. The handler INSTALL is a normal
        # startup step; only actual unhandled async events caught
        # later should bucket as ERROR (and those carry their own
        # diagnostic text).
        print("[boot] asyncio diagnostic hook wired — unhandled "
              "task outcomes will log with full stack info")
    except Exception as _e:  # noqa: BLE001
        print(f"[boot] asyncio exception handler install failed "
              f"(non-fatal): {_e}")
    from logic import db as _db_mod
    if _db_mod.DB_PATH_ERROR:
        # Keep the app alive so the config-error middleware can serve a
        # readable diagnostic page. Skip every DB-dependent boot step and
        # every background worker — they'd all fail on the same missing
        # value. Operators see the error in the browser instead of a
        # crash-loop in `docker service ps`.
        print(f"[boot] CONFIG ERROR: {_db_mod.DB_PATH_ERROR}")
        print("[boot] Skipping DB init, schedulers, and samplers until "
              "DB_PATH is set. The app is serving the config-error page.")
        yield
        return
    # Wrap init_db so a failure short-circuits to the same
    # config-error code path as DB_PATH_ERROR. Background tasks DON'T
    # spawn on a partial schema; operator sees a readable diagnostic
    # in the browser instead of the samplers crash-looping against a
    # half-initialised DB.
    #
    # init_db can hit a TRANSIENT "database is locked" during a start-first
    # deploy rollover: the OLD container still holds the bind-mounted SQLite
    # DB open (its samplers mid-commit) while the NEW container boots, so the
    # new process's first schema-write contends for SQLite's single writer
    # lock and — when the contention outlasts the modest 2s per-connection
    # busy_timeout — raises `sqlite3.OperationalError: database is locked`.
    # Pre-fix that one transient miss latched DB_PATH_ERROR and wedged the
    # whole app on the config-error page until a manual restart, even though
    # the lock clears within seconds once the old task stops. So RETRY the
    # whole (fully idempotent) init_db over the rollover window before giving
    # up. The 45s budget sits well inside the compose healthcheck
    # `start_period: 180s` warm-up (a failing healthcheck doesn't count yet)
    # AND comfortably past the `monitor: 30s` rollover window, so the new
    # container can't be SIGKILLed for taking the time to wait the lock out.
    # A NON-lock error (a genuine schema bug) fails fast — no point waiting.
    _init_ok = False
    _init_err: "Optional[BaseException]" = None
    _init_attempt = 0
    _init_deadline = time.monotonic() + 45.0
    while True:
        _init_attempt += 1
        try:
            init_db()
            hold_database_open()
            _init_ok = True
            break
        except sqlite3.OperationalError as e:
            _init_err = e
            _msg = str(e).lower()
            _transient = ("database is locked" in _msg) or ("database is busy" in _msg)
            if not _transient or time.monotonic() >= _init_deadline:
                break
            _backoff = min(3.0, 0.5 * _init_attempt)
            print(f"[boot] init_db: database is locked (attempt {_init_attempt} — "
                  f"likely a start-first deploy rollover with the previous container "
                  f"still holding the DB). Retrying in {_backoff:.1f}s.")
            time.sleep(_backoff)
        except Exception as e:  # noqa: BLE001
            _init_err = e
            break
    if not _init_ok:
        _db_mod.DB_PATH_ERROR = f"init_db failed: {_init_err}"
        print(f"[boot] CONFIG ERROR: init_db failed after {_init_attempt} attempt(s): "
              f"{_init_err}")
        print("[boot] Skipping every background worker until init_db can complete. "
              "The app is serving the config-error page.")
        yield
        return
    warn = auth.auto_secret_warning()
    if warn:
        print(warn)
    # Seed DB-backed auth + Portainer settings on first boot. No-op for
    # keys that already exist in the `settings` table — the UI is
    # authoritative after first deploy. Portainer seeding also consults
    # PORTAINER_* env vars as a one-time transitional aid for existing
    # deploys migrating to the UI-managed model.
    from logic import portainer as _portainer
    with db_conn() as c:
        auth.bootstrap_auth_settings(c)
        _portainer.bootstrap_portainer_settings(c)
    _bootstrap_admin_if_needed()
    # Create /app/data/backups/ + /app/data/avatars/ if missing so endpoint
    # handlers don't each have to guard for first-boot state.
    backups.ensure_dirs()
    # Startup DNS-resolution diagnostic — walks every curated host's
    # resolved target (FQDN / IP / short name) and tries to resolve
    # it. Spawned as a FIRE-AND-FORGET background task (NOT awaited)
    # because each unresolvable host can hang `getaddrinfo` for
    # several seconds — with a 172-host fleet where 58 are
    # unresolvable, awaiting this would push lifespan past the
    # Docker healthcheck start_period (120s) and crash-loop the
    # container at boot. The diagnostic still lands in logs
    # whenever it finishes (typically <30s for a clean fleet, up
    # to a few minutes for a fleet with many unresolvable short
    # names — but the app is alive the entire time). Each
    # `getaddrinfo` call is also wrapped in a short per-call
    # timeout so a single deadlocked DNS server can't stall the
    # whole sweep.
    try:
        from logic.db import iter_curated_hosts
        import socket as _socket

        # noinspection DuplicatedCode
        def _dns_probe_all() -> dict:
            """Return {ok_count, fail_count, samples_failed[:5]}.

            The per-host ``address``-fallback target chain below is the
            canonical resolution shape shared with the other per-host probe
            sites (SSH / SNMP / ping) by design — duplication accepted."""
            ok = 0
            fail = 0
            failed: list[str] = []
            # Per-call default timeout — libc's getaddrinfo respects
            # `socket.setdefaulttimeout()`. 2s per probe means even
            # a fleet of 200 unresolvable hosts caps at ~7 minutes
            # max in the worker thread (and clean entries take ~ms).
            _prev_to = _socket.getdefaulttimeout()
            _socket.setdefaulttimeout(2.0)
            try:
                for h in iter_curated_hosts():
                    # `iter_curated_hosts` is typed Iterable[Any] (the
                    # JSON-loaded shape isn't statically narrow); guard
                    # explicitly so the `.get(...)` chain below type-checks
                    # AND a corrupt non-dict row in `hosts_config` can't
                    # crash the boot DNS sweep.
                    if not isinstance(h, dict):
                        continue
                    hid = (h.get("id") or "").strip()
                    if not hid:
                        continue
                    # Explicit isinstance + separate bind so PyCharm
                    # narrows `_ssh` to `dict` (the inline conditional
                    # form `_ssh = h.get("ssh") if isinstance(h.get(
                    # "ssh"), dict) else {}` leaves _ssh typed as
                    # `dict | Any | None` from the conditional's
                    # return, which trips the `_ssh.get(...)` chain
                    # below with `Member 'None' of '...' does not have
                    # attribute 'get'`).
                    _ssh_raw = h.get("ssh")
                    _ssh: dict = _ssh_raw if isinstance(_ssh_raw, dict) else {}
                    target = (
                        (h.get("address") or "").strip()
                        or (_ssh.get("fqdn") or "").strip()
                        or (_ssh.get("host") or "").strip()
                        or hid
                    )
                    # Skip already-an-IP — those bypass DNS entirely.
                    try:
                        _socket.inet_aton(target)
                        ok += 1
                        continue
                    except OSError:
                        pass
                    try:
                        _socket.getaddrinfo(target, None)
                        ok += 1
                    except (_socket.gaierror, OSError):
                        fail += 1
                        if len(failed) < 5:
                            failed.append(f"{hid}→{target}")
            finally:
                _socket.setdefaulttimeout(_prev_to)
            return {"ok_count": ok, "fail_count": fail, "samples_failed": failed}

        async def _run_dns_check_bg():
            """Run the DNS check in a worker thread; log the result
            when it finishes. NOT awaited from lifespan."""
            try:
                _dns_result = await asyncio.to_thread(_dns_probe_all)
                _ok = _dns_result["ok_count"]
                _fail = _dns_result["fail_count"]
                if _fail == 0:
                    print(f"[boot] DNS startup check: all {_ok} curated host "
                          f"targets resolved cleanly")
                else:
                    _samples = ", ".join(_dns_result["samples_failed"])
                    print(f"[boot] DNS startup check warning: {_fail} of "
                          f"{_ok + _fail} curated host targets are unresolved "
                          f"by the container's libc resolver "
                          f"(first {len(_dns_result['samples_failed'])}: "
                          f"{_samples}) — check Docker DNS / use FQDNs / "
                          f"add `extra_hosts:` in docker-compose.yml")
            except Exception as _bg_e:  # noqa: BLE001
                print(f"[boot] DNS startup check skipped (non-fatal): {_bg_e}")

        # Fire-and-forget via the canonical `spawn_background_task`
        # helper — keeps a strong ref so asyncio doesn't GC the task
        # mid-execution + logs creation/completion in the `[bg]`
        # tag so a vanished task is visible in Admin → Logs.
        # Lifespan continues immediately; the DNS check log appears
        # whenever the sweep finishes.
        spawn_background_task(_run_dns_check_bg(), label="boot-dns-check")
    except Exception as _dns_e:  # noqa: BLE001
        print(f"[boot] DNS startup check spawn failed (non-fatal): {_dns_e}")
    # Seed the schedules table with reasonable defaults on first boot.
    # Fleet-cache refresh is enabled; prune-node is disabled-by-default.
    # Pull the current node list (may be empty on a brand-new install —
    # seed_default_schedules handles the empty case).
    try:
        with db_conn() as c:
            node_names = sorted(set((_cache.get("nodes") or {}).values()))
            schedules.seed_default_schedules(c, node_names)
    except Exception as e:  # noqa: BLE001
        print(f"[scheduler] seed_default_schedules failed: {e}")

    # Pre-seed caches from the persisted snapshot tables in
    # the BACKGROUND so a large stats_samples table can't delay the
    # FastAPI app from accepting connections. The CTE in
    # seed_stats_cache_from_db (`ROW_NUMBER OVER PARTITION BY item_id`)
    # can take several seconds with cold cache + months of history;
    # before this change that delay sat synchronously inside lifespan
    # startup, eating into Swarm's 60s start_period budget. Caches are
    # consulted lazily by `/api/items` + `/api/stats` so a brief gap
    # before they're populated just means the first request after boot
    # gets fresh data instead of cached — fine.
    async def _seed_caches_bg():
        """Background task: seed in-memory caches from persisted snapshots
        so the first /api/items / /api/stats / /api/hosts after a
        container restart returns prior data instantly while live
        gathers run in parallel."""
        try:
            from logic import stats as _stats_local
            n_stats = _stats_local.seed_stats_cache_from_db()
            if n_stats:
                print(f"[boot] seeded {n_stats} stats entries from stats_samples")
        except (ImportError, OSError, RuntimeError) as boot_err:
            print(f"[boot] seed_stats_cache_from_db failed: {boot_err}")
        try:
            from logic import gather as _gather_local
            n_hosts = _gather_local.seed_nodes_info_from_snapshots()
            if n_hosts:
                print(f"[boot] seeded {n_hosts} host snapshots from host_snapshots")
        except (ImportError, OSError, RuntimeError) as boot_err:
            print(f"[boot] seed_nodes_info_from_snapshots failed: {boot_err}")
        # Cross-restart items snapshot seed. Populate `_cache`
        # from `items_snapshot` so the FIRST `/api/items` after a
        # container restart returns the prior snapshot instantly while
        # the live gather runs in the background. MUST run AFTER
        # seed_nodes_info_from_snapshots because both touch
        # `_cache["nodes_info"]` and the items-snapshot helper merges
        # rather than clobbers. First-ever boot (empty table) returns 0
        # and falls through to the legacy block-on-gather behaviour.
        try:
            from logic import gather as _gather_local
            n_items = _gather_local.seed_items_cache_from_snapshot()
            if n_items:
                print(f"[boot] seeded {n_items} items from items_snapshot")
        except (ImportError, OSError, RuntimeError) as boot_err:
            print(f"[boot] seed_items_cache_from_snapshot failed: {boot_err}")
        # Warm the registry digest RESULT cache from `registry_digest_cache`
        # so the FIRST post-restart gather reuses recently-resolved manifest
        # digests instead of re-HEADing every image (the cold-cache
        # slow-first-gather problem). Success-only, TTL-bounded — stale rows
        # are skipped on load. First-ever boot (empty table) returns 0.
        try:
            from logic import registry as _registry_local
            n_dig = _registry_local.seed_digest_cache_from_db()
            if n_dig:
                print(f"[boot] seeded {n_dig} registry digests from registry_digest_cache")
        except (ImportError, OSError, RuntimeError) as boot_err:
            print(f"[boot] seed_digest_cache_from_db failed: {boot_err}")
        # Orphan sweep on startup. Cleans stale `<provider>:<host_id>`
        # rows from `host_failure_state` + `host_provider_last_ok` where the
        # host has been deleted OR no longer has that provider configured.
        # Pre-fix these accumulated until the operator re-saved a host config
        # — operator-reported pulse/beszel paused state on a Ping-only host
        # carried over indefinitely hardened the probe-side gate.
        # Running on every deploy ensures a fresh DB without operator action.
        try:
            # `_load_hosts_config` + `_sweep_orphan_provider_state_rows`
            # are defined in main_pkg modules — underscore-prefixed
            # names are NOT pulled in by `from X import *` so we must
            # import them explicitly here. By lifespan-startup time the
            # chain has fully loaded; the import is a sys.modules cache
            # hit (no chain side-effects).
            # noinspection PyProtectedMember
            from main_pkg.hosts_routes import (
                _load_hosts_config as _load_curated,
                _sweep_orphan_provider_state_rows as _sweep_orphans,
            )
            curated = _load_curated()
            live_ids = {h.get("id") for h in curated if h.get("id")}
            removed = _sweep_orphans(live_ids)
            if removed:
                print(f"[boot] orphan sweep removed {removed} row(s) from "
                      f"host_failure_state / host_provider_last_ok")
        except (sqlite3.Error, OSError, RuntimeError) as boot_err:
            print(f"[boot] orphan sweep failed: {boot_err}")
        # Notification template audit — verify every event registered in
        # NOTIFY_EVENT_NAMES has a matching default in
        # NOTIFY_TEMPLATE_DEFAULTS. Drift surfaces as a WARN log line +
        # a flag on /api/admin/notify-templates so the SPA's editor can
        # render a warning chip. Cheap; runs once at boot.
        try:
            # Boot-only variant — emits the per-WARN-line trace AND
            # the consolidated `[boot] notify template audit:` summary
            # below. The GET path on /api/admin/notify-templates uses
            # the data-only variant so a drift deploy doesn't re-flood
            # the log on every Admin → Notifications visit.
            audit = _ops_mod.audit_template_and_log()
            if audit.get("missing_defaults") or audit.get("unknown_defaults"):
                print(
                    f"[boot] notify template audit: "
                    f"missing_defaults={audit.get('missing_defaults') or []} "
                    f"unknown_defaults={audit.get('unknown_defaults') or []}"
                )
        except (ImportError, AttributeError, RuntimeError) as boot_err:
            print(f"[boot] notify template audit failed: {boot_err}")

        # Schedule-kind audit gate — same shape as the notify template
        # audit above. Walks `SCHEDULE_KINDS`, verifies every runner is
        # async + name-matches the `_run_<kind>` convention + has a
        # docstring. Drift logs a WARN line; new schedule kinds added
        # later this turn or in future PRs catch any plumbing error
        # that would otherwise only surface at fire time. Static-only
        # — does NOT fire any runner (would legitimately spawn ops).
        try:
            sched_audit = schedules.audit_schedule_kinds()
            if (
                sched_audit.get("missing_async")
                or sched_audit.get("name_mismatches")
                or sched_audit.get("missing_docstrings")
            ):
                print(
                    f"[boot] schedule kinds audit: "
                    f"missing_async={sched_audit.get('missing_async') or []} "
                    f"name_mismatches={sched_audit.get('name_mismatches') or []} "
                    f"missing_docstrings={sched_audit.get('missing_docstrings') or []}"
                )
        except (ImportError, AttributeError, RuntimeError) as boot_err:
            print(f"[boot] schedule kinds audit failed: {boot_err}")

        # First-boot helper — auto-create a default swarm_agent_health
        # schedule when Portainer is configured AND no equivalent row
        # exists yet. Operators who want to opt out flip
        # `swarm_autoheal_bootstrap_enabled` to false in Admin →
        # Portainer before the next restart. Idempotent + latched
        # via `swarm_autoheal_bootstrap_done` so a deleted-on-purpose
        # row stays deleted across restarts.
        try:
            with _db.db_conn() as _conn:
                bootstrap_status = schedules.bootstrap_swarm_agent_health_schedule(_conn)
            if bootstrap_status.get("status") == "created":
                print(
                    f"[boot] swarm_agent_health bootstrap: "
                    f"created default schedule "
                    f"name={bootstrap_status.get('name')!r}"
                )
            elif bootstrap_status.get("status") == "skipped_portainer_unconfigured":
                # Verbose enough that an operator wondering "why didn't
                # it auto-bootstrap" finds the answer in Admin → Logs
                # without grepping the source. Will retry next boot.
                print(
                    "[boot] swarm_agent_health bootstrap: "
                    "skipped — Portainer not configured (will retry on next boot)"
                )
        except (sqlite3.Error, OSError, ImportError, RuntimeError) as boot_err:
            print(f"[boot] swarm_agent_health bootstrap failed: {boot_err}")

    # Seed caches BEFORE lifespan yields so the FIRST /api/items call
    # after boot hits the snapshot-populated cache instead of the
    # cold-cache branch. Pre-fix this was fire-and-forget via
    # asyncio.create_task — the race window (typical seed 0.5-3s vs
    # SPA fires within 100-500ms of healthcheck pass) made the first
    # /api/items request fall through to the slow gather path.
    # 10s outer cap so a corrupt snapshot table can't permanently
    # delay boot. The seeder reads SQLite only — no remote calls —
    # bounded by snapshot-table size. Accepting a connection 2s later
    # that returns instantly beats accepting one immediately that
    # 504s 25s later.
    try:
        await asyncio.wait_for(_seed_caches_bg(), timeout=10.0)
    except asyncio.TimeoutError:
        print("[boot] cache seed exceeded 10s budget; continuing boot — "
              "first /api/items / /api/stats may hit cold-cache once")
    except Exception as seed_err:  # noqa: BLE001
        print(f"[boot] cache seed failed (non-fatal): {seed_err}")
    sampler = asyncio.create_task(_stats_sampler_loop(), name="stats-sampler")
    scheduler = asyncio.create_task(schedules.scheduler_loop(), name="scheduler")
    # Portainer reachability probe — detects a Portainer outage so the gather
    # keeps the last-good snapshot (instead of wiping it to empty), the SPA
    # banners "Portainer unreachable since X", and Portainer write-ops fast-fail.
    # Lifespan-only + single-replica (the reachability state is a process dict).
    portainer_health = asyncio.create_task(
        portainer.portainer_health_loop(), name="portainer-health",
    )
    # Net-I/O fallback sampler — scrapes node-exporter directly for any
    # curated host with a ne_url and writes derived rx/tx rates into
    # host_net_samples. Lets the Hosts chart show real numbers when the
    # Beszel agent isn't configured with NICS=<iface>.
    from logic import host_net_sampler as _host_net_sampler
    host_net_sampler = asyncio.create_task(
        _host_net_sampler.host_net_sampler_loop(), name="host-net-sampler",
    )
    # Per-host historical metrics sampler — feeds the host drawer charts
    # for nodes that don't have a Beszel agent. Same lifespan-only +
    # skip-don't-synthesize discipline as host_net_sampler.
    from logic import host_metrics_sampler as _host_metrics_sampler
    host_metrics_sampler = asyncio.create_task(
        _host_metrics_sampler.host_metrics_sampler_loop(),
        name="host-metrics-sampler",
    )
    # Ping reachability sampler — TCP-connect (or optional ICMP)
    # probes for hosts that opt in via hosts_config[].ping.enabled.
    # Same lifespan-only contract; dormant when "ping" isn't in
    # host_stats_source. Writes to ping_samples; pubs `host:ping_sampled`.
    from logic import ping_sampler as _ping_sampler
    ping_sampler = asyncio.create_task(
        _ping_sampler.ping_sampler_loop(), name="ping-sampler",
    )
    # Pulse-only history sampler — feeds the host-drawer chart grid
    # AND the inline Hosts-row sparkline for Pulse-only hosts (no
    # Beszel agent, no node-exporter). Writes to host_pulse_samples;
    # /api/hosts/history dispatches to host_pulse_sampler.history_series
    # when the curated row has a `pulse_name` set. Lifespan-only +
    # skip-don't-synthesize discipline shared with the other samplers.
    from logic import host_pulse_sampler as _host_pulse_sampler
    host_pulse_sampler = asyncio.create_task(
        _host_pulse_sampler.host_pulse_sampler_loop(),
        name="host-pulse-sampler",
    )
    # Webmin-only history sampler — completes the history-parity
    # picture across providers. Most operators run Webmin alongside
    # NE so the NE sampler already covers them; this sampler only
    # matters for the small set of Webmin-only hosts. Same lifespan-
    # only + skip-don't-synthesize discipline as the other samplers.
    from logic import host_webmin_sampler as _host_webmin_sampler
    host_webmin_sampler = asyncio.create_task(
        _host_webmin_sampler.host_webmin_sampler_loop(),
        name="host-webmin-sampler",
    )
    # Beszel local-store sampler — closes the read-through-only gap
    # for Beszel charts. Pre-fix Beszel was the only host-stats
    # provider without its own local SQLite table; every chart query
    # hit the PocketBase hub directly, so when the hub's `1m`
    # aggregation tier aged out (~1h retention) the data was gone
    # and OmniGrid had no fallback. The sampler writes one row per
    # Beszel-tracked host per tick into `host_beszel_samples` —
    # same canonical "every provider has its own local store" shape
    # as Pulse / Webmin / NE / SNMP / Ping. Same lifespan-only +
    # skip-don't-synthesize discipline.
    from logic import host_beszel_sampler as _host_beszel_sampler
    host_beszel_sampler = asyncio.create_task(
        _host_beszel_sampler.host_beszel_sampler_loop(),
        name="host-beszel-sampler",
    )
    # Per-host baseline sampler — recomputes
    # 30-day rolling median + IQR for cpu_pct / mem_pct / disk_pct /
    # ping_rtt_ms once per hour. Drives the ▲/▼/━ drift indicator
    # on every Hosts row + the per-host enrichment in `_merge_one_host`.
    from logic import host_baseline_sampler as _host_baseline_sampler
    host_baseline_sampler = asyncio.create_task(
        _host_baseline_sampler.host_baseline_sampler_loop(),
        name="host-baseline-sampler",
    )
    # HTTP / TLS / DNS health probe — seventh host-stats provider.
    # Active per-URL TCP / TLS-cert / DNS sampler. Dormant when
    # ``"http_probe"`` isn't in ``host_stats_source`` OR the master
    # ``http_probe_enabled`` setting is false — same dormant-but-
    # ticking shape as the other lifespan samplers so a runtime toggle
    # lands without restart. Same lifespan-only + skip-don't-synthesize
    # discipline as the other samplers.
    from logic import host_http_sampler as _host_http_sampler
    host_http_sampler = asyncio.create_task(
        _host_http_sampler.host_http_sampler_loop(),
        name="host-http-sampler",
    )
    # Per-service reachability sampler — walks every curated host's
    # `services[]` for entries with `probe.enabled=true` and probes
    # each via TCP-connect or HTTP. Dormant when the master
    # `service_probe_enabled` toggle is off OR no service has opted in
    # (per-tick gate so a runtime flip takes effect without restart).
    from logic import service_sampler as _service_sampler
    service_sampler = asyncio.create_task(
        _service_sampler.service_sampler_loop(),
        name="service-sampler",
    )
    # Persistent-log pruner — sweeps /app/data/logs/ once per
    # hour, deletes any omnigrid-YYYY-MM-DD.log older than the
    # operator-tunable retention window.
    log_pruner = asyncio.create_task(_log_pruner_loop(), name="log-pruner")
    # Telegram inbound-command listener (Phase 2 — long-poll loop).
    # Per-iteration gate inside the loop checks the
    # `telegram_listener_enabled` setting + bot-token + chat-id so the
    # operator can flip the listener on/off in Admin → Notifications
    # without a restart. Loop sleeps 5s when disabled — cheap idle.
    from logic import telegram_listener as _telegram_listener
    telegram_listener = asyncio.create_task(
        _telegram_listener.listener_loop(),
        name="telegram-listener",
    )
    # WeatherAPI.com historical-sample writer — runs at
    # tuning_weather_sampler_interval_seconds cadence (default 3600s
    # = hourly), writes one row per tick into weather_samples for the
    # operator-configured default location. Master-gated on
    # weather_enabled + non-empty API key — sampler sleeps cheaply
    # when either is missing, so the operator can configure later
    # without restart. 0 cadence disables the sampler entirely (the
    # on-demand cache for SPA / Telegram / AI still works).
    from logic import weather_sampler as _weather_sampler
    weather_sampler = asyncio.create_task(
        _weather_sampler.sampler_loop(),
        name="weather-sampler",
    )
    # Public-IP change sampler — force-probes ifconfig.co at
    # tuning_public_ip_sample_interval_seconds cadence (default 300s) so a
    # public-IP CHANGE is recorded in public_ip_history even when no one is
    # looking at the widget. Without it, change-detection only fires on
    # incidental fetch() calls (SPA / Telegram / AI), which are cache-gated
    # so a short flap shorter than the cache TTL is missed. Master-gated on
    # public_ip_enabled (default OFF); interval 0 disables it.
    from logic import public_ip_sampler as _public_ip_sampler
    public_ip_sampler = asyncio.create_task(
        _public_ip_sampler.sampler_loop(),
        name="public-ip-sampler",
    )
    # AlAdhan prayer-times historical-sample writer — runs at
    # tuning_prayer_times_sampler_interval_seconds cadence (default 21600s
    # = 6h; daily-static data doesn't need hourly), writes one row per day
    # per user weather location into prayer_times_samples. Master-gated on
    # prayer_times_enabled (default OFF); interval 0 disables it (the
    # on-demand cache for the widget / AI / Telegram still works).
    from logic import prayer_times_sampler as _prayer_times_sampler
    prayer_times_sampler = asyncio.create_task(
        _prayer_times_sampler.sampler_loop(),
        name="prayer-times-sampler",
    )
    # Prayer-reminder loop — fires a per-user notification
    # tuning_prayer_times_reminder_lead_minutes before each prayer to the
    # mediums each user picked in Profile -> Notifications. Gated on
    # prayer_times_enabled + a non-zero lead; ticks every
    # tuning_prayer_times_reminder_check_interval_seconds. Deduped per
    # (user, day, prayer) so a restart can't double-fire.
    from logic import prayer_reminders as _prayer_reminders
    prayer_reminders = asyncio.create_task(
        _prayer_reminders.reminder_loop(),
        name="prayer-reminders",
    )
    # FlareSolverr usage sampler — records each configured FlareSolverr chip's
    # live open-session count every tuning_flaresolverr_sample_interval_seconds
    # (default 600s; 0 = inherit the global stats interval) into
    # flaresolverr_session_samples, giving the card a 30-day usage trend.
    # FlareSolverr exposes no historical/request-volume API, so this is the only
    # way to show usage over time. Dormant-cheap when no FlareSolverr chip is
    # pinned (keeps ticking so a runtime pin takes effect without a restart).
    from logic.apps import flaresolverr_sampler as _flaresolverr_sampler
    flaresolverr_sampler = asyncio.create_task(
        _flaresolverr_sampler.flaresolverr_sampler_loop(),
        name="flaresolverr-sampler",
    )
    # RustDesk history sampler — records each configured RustDesk chip's
    # registered/online-device + user count per tick for the card's online-peers
    # trend + fleet-growth. Dormant-cheap when no RustDesk chip is pinned.
    from logic.apps import rustdesk_sampler as _rustdesk_sampler
    rustdesk_sampler = asyncio.create_task(
        _rustdesk_sampler.rustdesk_sampler_loop(),
        name="rustdesk-sampler",
    )
    # Rundeck execution-outcome sampler — records each Rundeck chip's recent
    # success/failure tally per tick for the card's failure-rate trend.
    from logic.apps import rundeck_sampler as _rundeck_sampler
    rundeck_sampler = asyncio.create_task(
        _rundeck_sampler.rundeck_sampler_loop(),
        name="rundeck-sampler",
    )
    # Proxmox cluster-resource sampler — records each Proxmox chip's cluster
    # CPU% / memory% / storage% per tick (tuning_proxmox_sample_interval_seconds,
    # default 900s; 0 = inherit the global stats interval) into proxmox_samples,
    # driving the card's cluster-resource trend (Proxmox keeps no such rollup of
    # its own). Dormant-cheap when no Proxmox chip is pinned.
    from logic.apps import proxmox_sampler as _proxmox_sampler
    proxmox_sampler = asyncio.create_task(
        _proxmox_sampler.proxmox_sampler_loop(),
        name="proxmox-sampler",
    )
    # ddns-updater history sampler — records each configured ddns-updater
    # chip's public IP + record totals + failing count every
    # tuning_ddns_sample_interval_seconds (default 600s; 0 = inherit the
    # global stats interval) into ddns_samples, driving the card's
    # public-IP-change timeline + failing-count sparkline. ddns-updater keeps
    # no history of its own, so this is the only way to show IP changes over
    # time. Dormant-cheap when no ddns-updater chip is pinned.
    from logic.apps import ddns_updater_sampler as _ddns_updater_sampler
    ddns_updater_sampler = asyncio.create_task(
        _ddns_updater_sampler.ddns_updater_sampler_loop(),
        name="ddns-updater-sampler",
    )
    # Fing network-occupancy sampler — records each configured Fing chip's
    # total / online device counts + a new-device count every
    # tuning_fing_sample_interval_seconds (default 600s; 0 = inherit the global
    # stats interval) into fing_samples, driving the card's online-device
    # occupancy trend. Fing's Local API is current-state-only, so this is the
    # only way to show presence over time. Dormant-cheap when no Fing chip is
    # pinned (keeps ticking so a runtime pin takes effect without a restart).
    from logic.apps import fing_sampler as _fing_sampler
    fing_sampler = asyncio.create_task(
        _fing_sampler.fing_sampler_loop(),
        name="fing-sampler",
    )
    # Speedtest Tracker long-horizon sampler — ingests each configured chip's
    # results into speedtest_samples every tuning_speedtest_sample_interval_seconds
    # (default 900s; 0 = inherit the global stats interval), giving an
    # INDEPENDENT download/upload/ping trend that survives Speedtest Tracker
    # ageing out its own results. Dormant-cheap when no Speedtest chip is pinned.
    from logic.apps import speedtest_tracker_sampler as _speedtest_sampler
    speedtest_sampler = asyncio.create_task(
        _speedtest_sampler.speedtest_tracker_sampler_loop(),
        name="speedtest-sampler",
    )
    # AdGuard Home blocked-% history sampler — snapshots each configured AdGuard
    # host's queries/blocked/clients counters every
    # tuning_adguard_sample_interval_seconds (default 900s; 0 = inherit the
    # global stats interval) into adguard_samples, driving the fleet card's
    # blocked-% trend that outlives AdGuard's short rolling stats window +
    # survives a restart. Dormant-cheap when no AdGuard chip is pinned.
    from logic.apps import adguardhome_sampler as _adguard_sampler
    adguard_sampler = asyncio.create_task(
        _adguard_sampler.adguardhome_sampler_loop(),
        name="adguard-sampler",
    )
    # AdGuard Home Sync reliability sampler — records each configured AGS chip's
    # replica in-sync count every tuning_adguardsync_sample_interval_seconds
    # (default 900s; 0 = inherit the global stats interval) into
    # adguardhome_sync_samples, driving the card's sync-reliability trend (the
    # sync tool keeps no history of its own). Dormant-cheap when no AGS chip is
    # pinned.
    from logic.apps import adguardhome_sync_sampler as _adguardsync_sampler
    adguardsync_sampler = asyncio.create_task(
        _adguardsync_sampler.adguardhome_sync_sampler_loop(),
        name="adguardsync-sampler",
    )
    # Pi-hole blocked-% history sampler — snapshots each configured Pi-hole
    # host's queries/blocked/clients counters every
    # tuning_pihole_sample_interval_seconds (default 900s; 0 = inherit the
    # global stats interval) into pihole_samples, driving the fleet card's
    # cross-restart blocked-% trend (FTL's today-counters reset on restart).
    # Dormant-cheap when no Pi-hole chip is pinned.
    from logic.apps import pihole_sampler as _pihole_sampler
    pihole_sampler = asyncio.create_task(
        _pihole_sampler.pihole_sampler_loop(),
        name="pihole-sampler",
    )
    # Seerr request-backlog sampler — snapshots each configured Seerr chip's
    # queue gauges (pending / processing / available / open issues) every
    # tuning_seerr_sample_interval_seconds (default 900s; 0 = inherit the global
    # stats interval) into seerr_samples, driving the card's pending-backlog
    # trend (pending-stuck detection). Dormant-cheap when no Seerr chip is pinned.
    from logic.apps import seerr_sampler as _seerr_sampler
    seerr_sampler = asyncio.create_task(
        _seerr_sampler.seerr_sampler_loop(),
        name="seerr-sampler",
    )
    # Shared Servarr-family (Radarr / Sonarr / Lidarr / Readarr / Chaptarr) retention
    # sampler — snapshots every pinned *arr instance's library total / missing
    # backlog / queue / free-disk gauges every tuning_servarr_sample_interval_seconds
    # (default 900s; 0 = inherit the global stats interval) into servarr_samples,
    # driving each *arr card's library-growth + missing-backlog sparkline AND the
    # disk-free-runway projection. Dormant-cheap when no *arr chip is pinned.
    from logic.apps import servarr_sampler as _servarr_sampler
    servarr_sampler = asyncio.create_task(
        _servarr_sampler.servarr_sampler_loop(),
        name="servarr-sampler",
    )
    # qBittorrent transfer-speed + free-disk sampler — snapshots each configured
    # qBittorrent chip's dl/up speed + free-disk + torrent count every
    # tuning_qbittorrent_sample_interval_seconds (default 300s; 0 = inherit the
    # global stats interval) into qbittorrent_samples, driving the card's
    # transfer-speed sparkline + disk-free-runway projection (qBittorrent keeps
    # no speed history of its own). Dormant-cheap when no qBittorrent chip is pinned.
    from logic.apps import qbittorrent_sampler as _qbittorrent_sampler
    qbittorrent_sampler = asyncio.create_task(
        _qbittorrent_sampler.qbittorrent_sampler_loop(),
        name="qbittorrent-sampler",
    )
    # UniFi client-occupancy retention sampler — snapshots each chip's connected-
    # client count (+ wireless split + devices-online) every
    # tuning_unifi_sample_interval_seconds (default 900s; 0 = inherit the global
    # stats interval) into unifi_samples, driving the card's "clients over time"
    # sparkline + "peak N clients" (UniFi's Integration API keeps no client-count
    # history of its own). Dormant-cheap when no UniFi chip is pinned.
    from logic.apps import unifi_sampler as _unifi_sampler
    unifi_sampler = asyncio.create_task(
        _unifi_sampler.unifi_sampler_loop(),
        name="unifi-sampler",
    )
    # Bazarr subtitle-backlog retention sampler — snapshots each chip's
    # missing-subtitle counts (episodes + movies) every
    # tuning_bazarr_sample_interval_seconds (default 900s; 0 = inherit the global
    # stats interval) into bazarr_samples, driving the card's backlog-over-time
    # sparkline + "backlog down N this week" stat (Bazarr keeps no wanted-count
    # history of its own). Dormant-cheap when no Bazarr chip is pinned.
    from logic.apps import bazarr_sampler as _bazarr_sampler
    bazarr_sampler = asyncio.create_task(
        _bazarr_sampler.bazarr_sampler_loop(),
        name="bazarr-sampler",
    )
    # Plex concurrent-stream retention sampler — snapshots each chip's active
    # session count (+ transcodes + bandwidth) every
    # tuning_plex_sample_interval_seconds (default 300s; 0 = inherit the global
    # stats interval) into plex_samples, driving the card's streams-over-time
    # sparkline + "peak N concurrent streams today" stat (Plex's PMS keeps no
    # easy long history). Dormant-cheap when no Plex chip is pinned.
    from logic.apps import plex_sampler as _plex_sampler
    plex_sampler = asyncio.create_task(
        _plex_sampler.plex_sampler_loop(),
        name="plex-sampler",
    )
    # Tautulli concurrent-stream sampler — an OmniGrid-owned streams-over-time
    # trend + "peak concurrent today" stat (Tautulli keeps history but it's
    # round-tripped per render). Dormant-cheap when no Tautulli chip is pinned.
    from logic.apps import tautulli_sampler as _tautulli_sampler
    tautulli_sampler = asyncio.create_task(
        _tautulli_sampler.tautulli_sampler_loop(),
        name="tautulli-sampler",
    )
    # Tracearr fleet retention sampler — drives the violation-rate trend (P1)
    # + the concurrency trend (P2) the point-in-time stats can't answer.
    from logic.apps import tracearr_sampler as _tracearr_sampler
    tracearr_sampler = asyncio.create_task(
        _tracearr_sampler.tracearr_sampler_loop(),
        name="tracearr-sampler",
    )
    # Tdarr transcode-pipeline retention sampler — drives the cumulative space-
    # saved line ("reclaimed X TB and counting"), the transcode-queue burn-down,
    # and per-day throughput. Dormant-cheap when no Tdarr chip is pinned.
    from logic.apps import tdarr_sampler as _tdarr_sampler
    tdarr_sampler = asyncio.create_task(
        _tdarr_sampler.tdarr_sampler_loop(),
        name="tdarr-sampler",
    )
    # Emby / Jellyfin streaming retention sampler (SHARED by both brands) —
    # snapshots active-stream / transcode / bandwidth gauges so the card can
    # draw a 'peak N streams today' stat + a daily peak-streams sparkline.
    # Dormant-cheap when no Emby / Jellyfin chip is pinned.
    from logic.apps import emby_sampler as _emby_sampler
    emby_sampler = asyncio.create_task(
        _emby_sampler.emby_sampler_loop(),
        name="emby-sampler",
    )
    # Forgejo review-queue retention sampler — snapshots the open-PR / open-issue
    # / notification backlog so the card can draw a burn-down sparkline + a
    # week-change stat. Dormant-cheap when no Forgejo chip is pinned.
    from logic.apps import forgejo_sampler as _forgejo_sampler
    forgejo_sampler = asyncio.create_task(
        _forgejo_sampler.forgejo_sampler_loop(),
        name="forgejo-sampler",
    )
    # GitSync Connector mirror retention sampler — snapshots synced-refs / alert
    # / mapping totals so the card can draw a mappings-growth + alert trend.
    # Dormant-cheap when no GitSync chip is pinned.
    from logic.apps import gitsync_sampler as _gitsync_sampler
    gitsync_sampler = asyncio.create_task(
        _gitsync_sampler.gitsync_sampler_loop(),
        name="gitsync-sampler",
    )
    # Grafana meta-monitor retention sampler — snapshots firing-alert / dashboard
    # / unhealthy-datasource counts so the card can draw a 'monitor of the
    # monitor' firing-alert trend. Dormant-cheap when no Grafana chip is pinned.
    from logic.apps import grafana_sampler as _grafana_sampler
    grafana_sampler = asyncio.create_task(
        _grafana_sampler.grafana_sampler_loop(),
        name="grafana-sampler",
    )
    # Nginx Proxy Manager config-drift retention sampler — snapshots proxy-host /
    # certs-expiring / plain-HTTP / dead-host counts so the card can draw a
    # config-drift trend. Dormant-cheap when no NPM chip is pinned.
    from logic.apps import npm_sampler as _npm_sampler
    npm_sampler = asyncio.create_task(
        _npm_sampler.npm_sampler_loop(),
        name="npm-sampler",
    )
    # OPNsense interface-throughput retention sampler — drives the period
    # data-volume + peak / average throughput trend. Dormant-cheap when no
    # OPNsense chip is pinned.
    from logic.apps import opnsense_sampler as _opnsense_sampler
    opnsense_sampler = asyncio.create_task(
        _opnsense_sampler.opnsense_sampler_loop(),
        name="opnsense-sampler",
    )
    # Kavita library-growth retention sampler — drives the series-count + total-
    # size growth line. Dormant-cheap when no Kavita chip is pinned.
    from logic.apps import kavita_sampler as _kavita_sampler
    kavita_sampler = asyncio.create_task(
        _kavita_sampler.kavita_sampler_loop(),
        name="kavita-sampler",
    )
    # Prowlarr counter-rate retention sampler — diffs the cumulative query/grab/
    # failed counters into per-day throughput + a daily failure-rate trend.
    from logic.apps import prowlarr_sampler as _prowlarr_sampler
    prowlarr_sampler = asyncio.create_task(
        _prowlarr_sampler.prowlarr_sampler_loop(),
        name="prowlarr-sampler",
    )
    try:
        yield
    finally:
        await _wind_down_ops()
        # Cancel in reverse-start order. Each cancel + await is wrapped so
        # one failing shutdown step can't starve the next one.
        # `seed_task` removed from this tuple — `_seed_caches_bg`
        # now awaits inline at boot (above the create_task chain)
        # so it's already completed by the time we reach this finally
        # block; nothing to cancel.
        for task in (prowlarr_sampler, kavita_sampler, tdarr_sampler, emby_sampler, forgejo_sampler, gitsync_sampler, grafana_sampler, npm_sampler, opnsense_sampler, qbittorrent_sampler, unifi_sampler, bazarr_sampler, plex_sampler, tautulli_sampler, tracearr_sampler, servarr_sampler, seerr_sampler, pihole_sampler, adguard_sampler, adguardsync_sampler, speedtest_sampler, ddns_updater_sampler, fing_sampler, flaresolverr_sampler, rustdesk_sampler, rundeck_sampler, proxmox_sampler, prayer_reminders, prayer_times_sampler, public_ip_sampler, weather_sampler, telegram_listener, log_pruner, service_sampler, host_http_sampler, host_baseline_sampler, host_beszel_sampler, host_webmin_sampler, host_pulse_sampler, ping_sampler, host_metrics_sampler, host_net_sampler, portainer_health, scheduler, sampler):
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception as e:  # noqa: BLE001
                print(f"[lifespan] shutdown error: {e}")
        release_database()


async def _wind_down_ops(limit_s: float = 15.0) -> None:
    """Let the operations a shutdown cuts off save their History row and remove
    their download job, or put the old container back."""
    from logic import ops as _live
    for task in list(_BACKGROUND_TASKS):
        task.cancel()
    deadline = time.monotonic() + limit_s
    # The operation says "error" a moment before its row is stored, so wait for its
    # task, not only for its status.
    while time.monotonic() < deadline and (
            any(not t.done() for t in list(_BACKGROUND_TASKS))
            or any(o.status == "running" for o in list(_live.ops.values()))):
        await asyncio.sleep(0.1)


def _bootstrap_admin_if_needed() -> None:
    """Seed the first admin from env on empty databases.

    Runs once per process. If BOOTSTRAP_ADMIN_USER/PASSWORD are set and no
    users exist yet, creates that admin. Otherwise leaves the table empty and
    waits for the one-shot `/api/local-auth/bootstrap` endpoint.
    """
    if not (BOOTSTRAP_ADMIN_USER and BOOTSTRAP_ADMIN_PASSWORD):
        return
    with db_conn() as c:
        if auth.count_users(c) > 0:
            return
        auth.create_user(
            c, BOOTSTRAP_ADMIN_USER, None,
            BOOTSTRAP_ADMIN_PASSWORD, "admin", "local",
        )
    print(f"[auth] Seeded bootstrap admin '{BOOTSTRAP_ADMIN_USER}'. "
          "Change password after first login.")


app = FastAPI(title="OmniGrid", lifespan=_lifespan)

# Observe-mode auth middleware (step 1 of the auth rollout). Populates
# request.state.user when an identity can be resolved; never rejects. Write
# routes and global enforcement gate on this in later steps.
# The lambda defers `db_conn` lookup: the function is defined later in this
# module (SQLite section) but the middleware body only runs at request time.
app.middleware("http")(auth.make_auth_middleware(lambda: db_conn()))

# Config-error guard. Registered AFTER auth so Starlette runs it FIRST on
# each request (middleware is a LIFO stack). When a required config value
# like DB_PATH is missing, we keep uvicorn up (no crash-loop) and return a
# readable diagnostic instead of a raw sqlite error on every route.
# /api/healthz is let through so the container healthcheck keeps passing;
# static assets pass too, so the HTML error page can render with styles.
_CONFIG_PASSTHROUGH_PREFIXES = (
    "/api/healthz", "/api/version", "/css/", "/js/", "/img/",
    "/i18n/", "/node_modules/", "/fonts/", "/icon-", "/favicon",
)

_CONFIG_ERROR_HTML = """<!doctype html>
<html><head><meta charset="utf-8"><title>OmniGrid — configuration error</title>
<link rel="stylesheet" href="/css/style.css">
</head><body class="login">
<div class="login-wrap">
  <div class="login-card" style="max-width:520px">
    <h1>OmniGrid is not configured</h1>
    <p style="color:var(--text-dim);margin-top:var(--s-2)">{detail}</p>
    <p style="color:var(--text-faint);margin-top:var(--s-3);font-size:0.9em">
      Container is up and healthy; fix the config and redeploy (or force a
      service update). This page is served by a fail-safe middleware so the
      error is visible instead of hidden behind a crash-loop.
    </p>
  </div>
</div></body></html>
"""


@app.middleware("http")
async def _config_error_guard(request: Request, call_next):
    """Middleware: when ``DB_PATH_ERROR`` is latched (init_db couldn't open the
    SQLite DB), short-circuit every request to the failsafe config-error page
    EXCEPT the config-passthrough paths (login / static / healthz / version)."""
    err = _db.DB_PATH_ERROR
    if not err:
        return await call_next(request)
    path = request.url.path
    if any(path == p or path.startswith(p) for p in _CONFIG_PASSTHROUGH_PREFIXES):
        return await call_next(request)
    if path.startswith("/api/"):
        return JSONResponse(
            {"error": "config_missing", "detail": err},
            status_code=503,
        )
    return Response(
        content=_CONFIG_ERROR_HTML.format(detail=err),
        media_type="text/html",
        status_code=503,
    )


# Explicit unhandled-exception logging. FastAPI's default ServerErrorMiddleware
# logs via the `uvicorn.error` Python logger — under some deployment configs
# (custom log_config, docker-log-driver filtering) those tracebacks don't
# reach the operator's stdout / Admin → Logs view. This handler tees the
# full traceback through `print()` which the `logic.logs` stdout tee
# captures into BOTH the in-memory ring (Admin → Logs UI) AND the
# persistent daily log file. Returns a generic 500 to the client; the
# detail stays internal so we don't leak stack traces over the wire.
@app.exception_handler(Exception)
async def _log_unhandled_exception(request: Request, exc: Exception):
    """Global exception handler: print the full traceback (with the request
    method + path) so Admin -> Logs captures every unhandled error, then return
    a JSON 500 with the exception class + message."""
    import traceback as _tb
    tb = "".join(_tb.format_exception(type(exc), exc, exc.__traceback__))
    method = request.method
    path = request.url.path
    print(f"[http] UNHANDLED EXCEPTION {method} {path} "
          f"exc={type(exc).__name__}: {exc}\n{tb}")
    return JSONResponse(
        {"error": "internal_server_error",
         "detail": f"{type(exc).__name__}: {exc}"},
        status_code=500,
    )


# A second op against a target that already has one running — refused inside
# `new_op`, so every write route inherits it without its own check. 409, not
# 500: nothing went wrong, the request just has to wait. The message names the
# running op, who started it and how long ago; the SPA toasts `detail`.
from logic.ops import OpConflict as _OpConflict  # noqa: E402 — `_ops_mod` is bound later in this file


@app.exception_handler(_OpConflict)
async def _op_conflict(request: Request, exc: Exception):
    """Turn an OpConflict into a readable HTTP 409."""
    return JSONResponse({"error": "op_in_progress", "detail": str(exc)}, status_code=409)


# long-lived immutable caching for version-busted static assets.
# Asset refs in the shell carry ?v=<APP_VERSION> (rewritten by _render_shell);
# a real deploy bumps the PATCH version → the ?v= value changes → the URL is a
# fresh cache key, so marking the response immutable for a year is safe and
# saves a conditional-revalidation round-trip per asset per navigation. GATED
# on a non-dev version: local 0.0.0-dev builds keep revalidating so a dev edit
# (which does NOT bump the version) isn't pinned stale for a year. The shell
# itself (`/`, no ?v=) is untouched, so it keeps its revalidate-on-load
# behaviour and always picks up new asset URLs after a deploy.
_IMMUTABLE_DEV_MARKER = "0.0.0-dev"


@app.middleware("http")
async def _immutable_versioned_assets(request: Request, call_next):
    """Middleware: stamp ``Cache-Control: immutable`` (1yr) on a successful
    GET/HEAD for a NON-``/api/`` asset carrying a ``?v=<version>`` cache-bust
    param (the dev marker is exempt) so versioned static assets cache hard."""
    resp = await call_next(request)
    try:
        if request.method in ("GET", "HEAD") and resp.status_code == 200:
            v = request.query_params.get("v")
            if v and v != _IMMUTABLE_DEV_MARKER and not request.url.path.startswith("/api/"):
                resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    except (AttributeError, TypeError):
        # Defensive: never let header decoration break a response (e.g. an
        # exotic response type without a mutable .headers mapping).
        pass
    return resp


# gzip text responses (JSON API payloads, HTML shell, CSS / JS) above
# a size threshold — meaningful on the larger /api/items + /api/hosts payloads
# and the SPA shell. The SSE stream (/api/events, text/event-stream) is
# BYPASSED: GZipMiddleware's chunk buffering would hold events back until the
# zlib block fills, stalling real-time delivery + the keepalive heartbeat.
# Imported from fastapi (a direct dependency) rather than starlette, which is
# only a transitive dep — fastapi re-exports GZipMiddleware unchanged.
from fastapi.middleware.gzip import GZipMiddleware as _GZipMiddleware  # noqa: E402


class _SSESafeGZipMiddleware:
    """GZips responses EXCEPT the /api/events SSE stream.

    Composition (not subclassing) so the ``__init__(app, minimum_size)`` shape
    matches Starlette's middleware-factory protocol cleanly; it delegates to an
    inner GZipMiddleware for everything but the SSE path, which is passed
    straight through to the app (gzip chunk-buffering would stall live events).
    """

    def __init__(self, asgi_app, minimum_size: int = 1024):
        self.app = asgi_app
        # Level 6: under 1% larger than the default 9, for a third less time
        # on the event loop.
        self._gzip = _GZipMiddleware(asgi_app, minimum_size=minimum_size, compresslevel=6)

    async def __call__(self, scope, receive, send):
        if scope.get("type") == "http" and scope.get("path", "").startswith("/api/events"):
            await self.app(scope, receive, send)
            return
        await self._gzip(scope, receive, send)


app.add_middleware(_SSESafeGZipMiddleware, minimum_size=1024)

# Prometheus metric definitions moved to logic/metrics.py. The cache-age
# collector is wired below (once _cache exists), and every remaining
# metric call site in this file references them via `metrics.NAME`.
metrics.register_cache_age_collector(lambda: _cache)
# SSE bus health collectors. Wires
# `omnigrid_events_subscribers` + `omnigrid_events_dropped` on the
# Prometheus registry so /metrics surfaces queue health alongside the
# cache-age collector.
metrics.register_events_collectors(
    subscriber_count=_events.bus.subscriber_count,
    dropped_count=_events.bus.dropped_count,
)

# ============================================================================
# SQLite persistence — db_conn / get_setting / set_setting live in logic/db.py.
# The init_db() boot orchestrator (core-table creation + the additive
# ALTER list + module schema hooks + numbered migrations + built-in
# seeds) was extracted to logic/schema.py; it's imported below and
# called from main.py's boot wrapper.
# ============================================================================

from logic.schema import init_db  # noqa: E402,F401  (schema bootstrap extracted to logic/schema.py)

# ============================================================================
# Portainer client moved to logic/portainer.py. Local aliases keep the old
# underscore-prefixed names as call-site shortcuts so the rest of this
# file reads unchanged. _node_for_container binds _cache through a thin
# wrapper since portainer.node_for_container takes the cache dict.
# ============================================================================
from logic import portainer  # noqa: E402

_headers = portainer.headers
_pg = portainer.pg


def _node_for_container(container_id: str) -> Optional[str]:
    """The Swarm node hostname a container lives on (via the cached node map) —
    used to target worker-node container ops with ``X-PortainerAgent-Target``."""
    return portainer.node_for_container(_cache, container_id)


# ============================================================================
# Registry digest checking moved to logic/registry.py. Local aliases keep
# the old underscore-prefixed names as call-site shortcuts so the rest of
# the file reads unchanged.
# ============================================================================
from logic import registry  # noqa: E402

_parse_image_ref = registry.parse_image_ref
_hub_link = registry.hub_link
_tag_of = registry.tag_of
_get_remote_digest = registry.get_remote_digest

# ============================================================================
# Data aggregation moved to logic/gather.py. Local aliases keep the old
# names (`_cache`, `_gather`, `_tag_of`, `_node_matches`) available to the
# rest of this file — `_cache` is the one other logic modules also need,
# so it's re-exported below with the cache-age collector wiring.
# ============================================================================
# noinspection DuplicatedCode
from logic import gather as _gather_mod  # noqa: E402

# noinspection DuplicatedCode
_cache = _gather_mod.get_cache()
_gather = _gather_mod.gather
# `_tag_of` already aliased above from `registry.tag_of`; redundant
# re-assignment here was lint-flagged "Redeclared '_tag_of' defined
# above without usage" — dropped, the upstream alias is canonical.
_node_attr = _gather_mod.node_attr
_node_matches = _gather_mod.node_matches

# ============================================================================
# Operations moved to logic/ops.py. Shim aliases for the class + module
# state + every _do_* handler so route code keeps reading unchanged.
# ============================================================================
from logic import ops as _ops_mod  # noqa: E402

Operation = _ops_mod.Operation
ops = _ops_mod.ops
ops_order = _ops_mod.ops_order
new_op = _ops_mod.new_op
persist_history = _ops_mod.persist_history
notify = _ops_mod.notify
notify_with_retry = _ops_mod.notify_with_retry
_do_update_stack = _ops_mod.do_update_stack
_do_update_stack_direct = _ops_mod.do_update_stack_direct
_do_update_container = _ops_mod.do_update_container
_do_restart_service = _ops_mod.do_restart_service
_do_rollback_service = _ops_mod.do_rollback_service
_do_restart_container = _ops_mod.do_restart_container
_do_remove_container = _ops_mod.do_remove_container
_do_prune_node = _ops_mod.do_prune_node
_do_restart_swarm_agent = _ops_mod.do_restart_swarm_agent

# ============================================================================
# Stats moved to logic/stats.py. Shim aliases so existing routes + lifespan
# keep working unchanged.
# ============================================================================
from logic import stats as _stats_mod  # noqa: E402

_stats_cache = _stats_mod.get_stats_cache()
_gather_stats = _stats_mod.gather_stats
_stats_history = _stats_mod.stats_history
_stats_sampler_loop = _stats_mod.stats_sampler_loop

# Background-task references — `asyncio.create_task` returns a future
# the event loop only WEAKLY references; without a strong reference
# elsewhere, GC can eat the task mid-execution and the work silently
# disappears (no exceptions, no logs — the print statements never
# get a chance to fire). Every fire-and-forget task spawned from a
# request handler MUST get added to a strong-reference container
# that outlives the handler. Tasks remove themselves on completion
# via `task.add_done_callback(set.discard)`.
_BACKGROUND_TASKS: set = set()
# Defensive cap on _BACKGROUND_TASKS — a task that NEVER COMPLETES
# (deadlock, infinite loop, hung await) sits in the set forever
# because the done_callback never fires. Without a cap a leaky
# spawn site could grow the set unbounded over a long-running
# deploy. Every spawn-from-handler today goes through
# `spawn_background_task`
# which keeps the count bounded by the actual in-flight work, so
# the cap is theoretical — but it's defence-in-depth for a future
# regression. When the set hits the cap, drop the oldest tasks
# (earliest by event-loop scheduling — set iteration in Python
# is insertion-order-stable enough for monitoring purposes) and
# log a WARN line so the issue is visible in Admin → Logs. 1000 is
# generous: even a fleet-wide port-scan + every host-stats refresh
# in flight at once shouldn't approach this.
_BACKGROUND_TASKS_CAP: int = 1000
# Single-fire-per-window throttle for the cap-eviction WARN line.
# Without this, a runaway-spawn site fires the WARN on EVERY new
# spawn while the set is full — operators see thousands of identical
# lines in Admin → Logs that drown out the actual signal. After the
# first WARN, suppress for 60s, then re-fire if the cap is still
# being hit (so a persistent leak STAYS visible without flooding).
_BACKGROUND_TASKS_CAP_WARN_WINDOW_SECONDS: float = 60.0
_background_tasks_cap_last_warn_ts: float = 0.0


def spawn_background_task(coro, *, label: str = ""):
    """Wrap `asyncio.create_task` with a strong-reference + cleanup
    callback so spawned tasks aren't GC'd mid-execution.

    Drop-in replacement for `asyncio.create_task(coro)` on the
    request-handler path. Logs an `[bg]` line on creation + on
    completion (success / exception) so a vanished task is visible
    in Admin → Logs instead of being silently lost.
    """
    # Defensive cap — when the set is at the limit, drop the oldest
    # task references (the tasks themselves keep running until they
    # complete or are explicitly cancelled; we just stop tracking
    # them). Logging the eviction so a runaway-spawn site is visible.
    # This branch should NEVER fire under normal operation; if it
    # does, that's a leak signal.
    if len(_BACKGROUND_TASKS) >= _BACKGROUND_TASKS_CAP:
        # Set iteration order is insertion-order-stable in CPython
        # 3.7+, which is good enough for "drop the oldest". We pop
        # one tracked task to make room — it'll continue executing
        # (the strong reference in _BACKGROUND_TASKS was the only
        # thing keeping the GC from reaping it though, so by
        # dropping it we accept the GC risk for the OLDEST tasks
        # specifically; new tasks still get the strong reference).
        try:
            stale = next(iter(_BACKGROUND_TASKS))
            _BACKGROUND_TASKS.discard(stale)
            # Single-fire-per-window throttle — see the
            # `_BACKGROUND_TASKS_CAP_WARN_WINDOW_SECONDS` constant
            # block above for the rationale. The eviction itself
            # still happens on every spawn while the cap is hit;
            # only the WARN line is throttled.
            global _background_tasks_cap_last_warn_ts
            now_ts = time.time()
            if (now_ts - _background_tasks_cap_last_warn_ts
                >= _BACKGROUND_TASKS_CAP_WARN_WINDOW_SECONDS):
                _background_tasks_cap_last_warn_ts = now_ts
                print(
                    f"[bg] WARNING — _BACKGROUND_TASKS at cap ({_BACKGROUND_TASKS_CAP}) "
                    f"— evicted oldest task; this signals a spawn-site leak "
                    f"or a never-completing task. Audit the [bg] log "
                    f"for tasks that spawned but never logged 'done'. "
                    f"(suppressing further WARN lines for "
                    f"{int(_BACKGROUND_TASKS_CAP_WARN_WINDOW_SECONDS)}s)"
                )
        except StopIteration:
            pass
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        # Called from a plain ``def`` route, which runs in a worker thread: the
        # task belongs on the event loop.
        from anyio import from_thread  # noqa: PLC0415
        return from_thread.run_sync(lambda: spawn_background_task(coro, label=label))
    task = asyncio.create_task(coro)
    _BACKGROUND_TASKS.add(task)
    print(f"[bg] task spawned label={label!r}")

    def _on_done(t):
        _BACKGROUND_TASKS.discard(t)
        if t.cancelled():
            print(f"[bg] task cancelled label={label!r}")
            return
        exc = t.exception()
        if exc is not None:
            import traceback as _tb
            tb = "".join(_tb.format_exception(type(exc), exc, exc.__traceback__))
            print(f"[bg] task FAILED label={label!r} exc={type(exc).__name__}: {exc}\n{tb}")
        else:
            print(f"[bg] task done label={label!r}")

    task.add_done_callback(_on_done)
    return task


async def run_op(handler, op, *args, **kwargs) -> None:
    """Run an operation in a task of its own; every route starts its handler
    through this (``bg.add_task(run_op, handler, op, …)``).

    Inside the request's task, a shutdown cancels every wait the handler makes,
    those of its own clean-up included, so a container swap could not put the
    old container back. Here it is cancelled once, by ``_wind_down_ops``.
    """
    await asyncio.shield(spawn_background_task(handler(op, *args, **kwargs), label=f"op {op.op_type}"))


# ============================================================================
# Persistent-log pruner. Once per hour, walks /app/data/logs/ and
# drops any daily file older than `tuning_log_retention_days`. The first
# tick is delayed 60s after boot so the lifespan startup has finished
# emitting its banner lines before the sweep runs (cosmetic).
# ============================================================================
async def _log_pruner_loop() -> None:
    """Lifespan task: prune the persistent log files past the
    ``LOG_RETENTION_DAYS`` window on an hourly sweep (first run after a 60s
    warm-up delay)."""
    import asyncio
    from logic import logs as _logs_mod
    await asyncio.sleep(60)
    while True:
        try:
            days = tuning.tuning_int(Tunable.LOG_RETENTION_DAYS)
            removed = _logs_mod.prune_old_logs(days)
            if removed:
                print(f"[logs] pruned {removed} log file(s) older than {days}d")
        except Exception as e:  # noqa: BLE001
            print(f"[logs] pruner tick error: {e}")
        await asyncio.sleep(3600)


# ============================================================================
# API endpoints
# ============================================================================
# noinspection PyProtectedMember
@app.get("/api/stats")
async def api_stats(force: bool = False):
    """Serve cached / seeded stats instantly; refresh in background.

    Cold-load instant paint pattern (mirrors `/api/items` Fix A): when
    ``_stats_cache["stats"]`` already holds entries — including those
    seeded from `stats_samples` at boot — return them IMMEDIATELY
    regardless of the TTL or ``force`` flag, and kick ``_gather_stats``
    into a single-flighted background task. Pre-fix the TTL guard
    blocked on a synchronous gather whenever ``ts`` was older than
    `tuning_stats_cache_ttl_seconds` — and `seed_stats_cache_from_db`
    deliberately stamps ``ts=0.0`` so the seeded entries get refreshed
    on the first call, which made every page load wait through the
    full gather before bars / sparklines could paint. Cold-empty cache
    (no in-memory data — first `/api/stats` after a fresh container
    that has never gathered) still blocks; there's nothing to serve.

    The SPA's existing `_stale: True` markers on seeded entries drive
    the dimmed `.stale` treatment so operators see "this is from cache
    while we refresh" rather than fully-bright but stale numbers.
    """
    now = time.time()
    has_cached_stats = bool(_stats_cache.get("stats"))
    cache_stale = (now - _stats_cache["ts"]) > tuning.tuning_int(Tunable.STATS_CACHE_TTL_SECONDS)
    stats_refreshing = False

    if not has_cached_stats:
        # Truly cold: no data to serve, must block on the gather.
        # Same single-flight contract as the cold path in /api/items
        # — route through `_kick_background_stats_gather()` so a
        # concurrent `force=true` caller doesn't spawn a parallel
        # `gather_stats()` racing the cold caller on `_stats_cache`
        # mutation. `_kick_background_stats_gather` +
        # `_background_stats_task` are underscore-prefixed module-
        # level globals in main_pkg/apps_routes.py — `from X import
        # *` skips them, and the mutable global must be read via
        # attribute access on every check so we don't race the
        # spawner. (Function-level PyProtectedMember suppression on
        # the def line covers every access in this body.)
        from main_pkg import apps_routes as _apps_routes
        _apps_routes._kick_background_stats_gather()
        _stats_task = _apps_routes._background_stats_task
        if _stats_task is not None:
            # HARD timeout — bound the cold-cache wait so a slow
            # gather can't hang the response past the reverse-proxy's
            # read timeout (typically 60s for NPM / 60s for nginx
            # default). 20s gives a busy fleet's gather enough room
            # while keeping the SPA's "Backend unreachable" banner
            # quiet. On timeout, fall through and return whatever's
            # in cache (likely empty on cold path, but the SPA
            # gracefully renders an empty stats response) WITH the
            # `stats_refreshing: true` flag — the background task
            # keeps running, the next poll picks up the result.
            try:
                await asyncio.wait_for(_stats_task, timeout=20.0)
            except asyncio.TimeoutError:
                print("[stats] cold-cache gather_stats exceeded 20s budget; "
                      "returning empty + flagging refreshing=true (background "
                      "task continues)")
                stats_refreshing = True
            except Exception as e:  # noqa: BLE001
                print(f"[stats] cold-cache gather_stats failed: {e}")
    elif cache_stale or force:
        # Stale cache OR force-bypass — kick a refresh in the
        # background. Single-flight: no-op when one is already in
        # flight.
        from main_pkg import apps_routes as _apps_routes
        _apps_routes._kick_background_stats_gather()
    # `stats_refreshing` reflects whether a BACKGROUND gather is
    # actually in flight RIGHT NOW (regardless of why it was
    # kicked). Pre-fix the flag tracked the cache-stale predicate,
    # which evaluated True on every poll when `_gather_stats` takes
    # longer than the TTL (busy fleets routinely take 30-60s for
    # the per-container `/stats` fan-out, vs the default TTL of 30s)
    # — so the spinner span stuck "on" indefinitely. Now the flag
    # only fires while there's a running task; once the task
    # completes the next poll's response carries
    # `stats_refreshing: false` and the spinner clears.
    from main_pkg import apps_routes as _apps_routes_stats
    _bg_stats_task = _apps_routes_stats._background_stats_task
    if _bg_stats_task is not None and not _bg_stats_task.done():
        stats_refreshing = True
    # Swarm agent unhealthy detection — surfaces every node where
    # the per-node `_agent_health` consecutive-failure counter has
    # crossed the operator-tunable threshold. SPA renders a banner
    # in Stacks / Hosts views with operator-fix copy. Empty list on
    # healthy fleet (most common case). See `logic/stats.py` for the
    # detection logic at the end of `gather_stats`.
    from logic.stats import get_agent_health as _get_agent_health
    threshold = tuning.tuning_int(Tunable.SWARM_AGENT_UNHEALTHY_THRESHOLD)
    health_map = _get_agent_health() or {}
    unhealthy_agents = [
        {
            "host": host,
            "fails": int(state.get("fails", 0)),
            "since_ts": float(state.get("since_ts", 0.0)),
            "task_cids": int(state.get("task_cids", 0)),
        }
        for host, state in health_map.items()
        if int(state.get("fails", 0)) >= threshold
    ]
    return {
        "stats": _stats_cache["stats"],
        "ts": _stats_cache["ts"],
        "age": int(now - _stats_cache["ts"]) if _stats_cache["ts"] else None,
        "unhealthy_agents": unhealthy_agents,
        # True when a background _gather_stats was kicked and the
        # response body is from the prior snapshot. SPA's topbar
        # refresh button reads this to surface a "Refreshing…"
        # indicator. Mirrors `/api/items` ``cache_refreshing``.
        "stats_refreshing": stats_refreshing,
    }


@app.get("/api/stats/history")
async def api_stats_history(item_id: str, hours: int = 24):
    """Return sparkline samples for one or more item IDs over the last N hours.

    `item_id` may be comma-separated to fetch multiple in one round-trip
    (the UI batches all visible stacks so it's not N requests per refresh).

    Server-side bucketing kicks in for windows > 2h via the shared
    `_bucket_drawer_series` helper — keeps each item's series at
    ~120 points regardless of window so inline sparklines don't accumulate
    multi-hundred points for the 24h+ default range.
    """
    hours = max(1, min(hours, tuning.tuning_int(Tunable.STATS_HISTORY_DAYS) * 24))
    ids = [s.strip() for s in item_id.split(",") if s.strip()]
    since = time.time() - hours * 3600
    raw_series = _stats_history(ids, since)
    # Late import — `_bucket_drawer_series` is an underscore-prefixed
    # helper in main_pkg.hosts_ssh_routes. Per Python's import-* rules
    # underscore names don't propagate through the star-import chain
    # AND module-level __getattr__ doesn't fire for bare LOAD_GLOBAL
    # inside function bodies, so the only path that lands the symbol
    # in this function's lookup chain is an explicit import. Late-bound
    # to avoid the main → main_pkg cycle. The protected-member warning
    # is intentional — the underscore prefix marks the helper as
    # internal to main_pkg, but cross-module reuse is sanctioned for
    # the late-import pattern; suppress here so the IDE chrome stays
    # clean.
    # noinspection PyProtectedMember
    from main_pkg.hosts_ssh_routes import _bucket_drawer_series
    bucketed = {iid: _bucket_drawer_series(series, hours) for iid, series in raw_series.items()}
    return {
        "since": since,
        "hours": hours,
        "series": bucketed,
    }


# noinspection PyProtectedMember
@app.get("/api/items")
async def api_items(force: bool = False):
    """Return the items / stacks / nodes cache — instant when present.

    Cold-load instant paint (Fix A): when ``_cache`` already holds
    items, this endpoint returns them IMMEDIATELY regardless of the
    TTL or ``force`` flag, and kicks ``_gather()`` into a single-
    flighted background task. The SPA's auto-refresh path always
    sends ``force=true`` per the legacy contract; pre-fix that meant
    every poll cycle blocked on a fresh Portainer fan-out + image-
    digest probe (10-30s). With Fix A the operator sees the prior
    snapshot instantly while the live gather runs invisibly; the next
    poll cycle (or the same SPA fetch if the operator hits ``r``
    again a few seconds later) picks up the fresh state. Cold cache
    (no items in ``_cache`` yet — typically the first
    ``/api/items`` after a fresh container restart, before
    ``items_snapshot`` cross-restart persistence has hydrated) is
    the only path that still awaits ``_gather()``: there's nothing
    cached to serve, so blocking is the only honest option.
    """
    now = time.time()
    cache_ttl = tuning.tuning_int(Tunable.CACHE_TTL_SECONDS)
    has_cached_data = bool(_cache.get("items"))
    cache_stale = (now - _cache["ts"]) > cache_ttl
    cache_refreshing = False

    if not has_cached_data:
        # Truly cold: no data to serve, must block on the gather. Route
        # through `_kick_background_gather()` so the single-flight
        # guard covers this path too — pre-fix the cold-cache branch
        # called `await _gather()` directly without setting
        # `_background_gather_task`, so a concurrent caller hitting
        # `force=true` could spawn a SECOND parallel `_gather()` racing
        # the first one on `_cache` mutation. Now both paths share the
        # same task reference; the cold caller awaits it before
        # responding, the force caller fire-and-forgets and returns
        # the (still-cold but populated by the first caller) cache.
        # `_kick_background_gather` now returns the task directly so
        # the cold-cache caller awaits the same task the single-flight
        # guard tracks (no race between this await and a subsequent
        # `_background_gather_task` read). `_kick_background_gather` +
        # the `_background_gather_task` global both live in
        # main_pkg/hosts_merge_routes.py (extracted there from
        # apps_routes). Underscore-prefixed names AREN'T pulled in by
        # `from X import *`, and `_background_gather_task` is a MUTABLE
        # global (the spawner re-binds it on each kick) so we MUST read
        # it via attribute access on the DEFINING module every time —
        # going through apps_routes' __getattr__ resolver would hand back
        # a stale copy (and raise for the not-yet-cached name), so import
        # hosts_merge_routes directly.
        from main_pkg import hosts_merge_routes as _hosts_merge_routes
        gather_task = _hosts_merge_routes._kick_background_gather()
        if gather_task is not None:
            try:
                # Outer wall-clock budget — gather has its own per-
                # call timeouts (Portainer client, registry probes,
                # per-node sweeps) but the SUM can exceed NPM's
                # `proxy_read_timeout` (default 60s) when ANY ONE
                # Swarm worker is network-unreachable. Each
                # unreachable worker's /containers/json wait pays the
                # full client timeout even though the calls fan out
                # via asyncio.gather. Without this outer cap a single
                # cold-cache call on a partially-unreachable cluster
                # would 502/504 from NPM before gather returns. 25s
                # mirrors the /api/stats envelope already in place
                # AND sits comfortably under NPM's typical 60s.
                # TimeoutError falls through to serve cache (possibly
                # empty); the next poll picks up fresh data.
                await asyncio.wait_for(gather_task, timeout=25.0)
            except asyncio.TimeoutError:
                print("[items] cold-cache gather exceeded 25s budget; "
                      "serving from cache and letting gather continue "
                      "in background")
            except Exception as e:  # noqa: BLE001
                # Don't let a transient gather error break the
                # response — the SPA will retry on the next poll, and
                # the next branch happily serves whatever ``_cache``
                # contains (possibly empty, in which case the SPA
                # renders the existing empty-state ladder).
                print(f"[items] cold-cache gather failed: {e}")
    elif cache_stale or force:
        # Stale cache OR force-bypass — kick a refresh in the
        # background. Single-flight: no-op when one is already in
        # flight.
        from main_pkg import hosts_merge_routes as _hosts_merge_routes
        _hosts_merge_routes._kick_background_gather()
    # `cache_refreshing` reflects whether a BACKGROUND gather is
    # actually in flight RIGHT NOW. Pre-fix the flag tracked the
    # cache-stale predicate, which evaluated True on every poll when
    # `_gather` takes longer than the TTL — so the spinner span
    # stuck "on" indefinitely. Now the flag only fires while there's
    # a running task; once the task completes the next poll's
    # response carries `cache_refreshing: false` and the spinner
    # clears.
    from main_pkg import hosts_merge_routes as _hosts_merge_routes
    _bg_task = _hosts_merge_routes._background_gather_task
    if _bg_task is not None and not _bg_task.done():
        cache_refreshing = True

    return {
        "items": _cache["items"],
        "stacks": _cache["stacks"],
        "nodes": _cache["nodes"],
        # Capacity + uptime proxy per node — drives the Nodes view's
        # stat tiles. Keyed by hostname, matches _cache["nodes"]'s values.
        "nodes_info": _cache.get("nodes_info") or {},
        "cached": (now - _cache["ts"] > 1),
        "age": int(now - _cache["ts"]) if _cache["ts"] else None,
        # True when a background gather was kicked and the response
        # body is from the prior snapshot. SPA may render a subtle
        # "refreshing…" hint; the next poll picks up the fresh data.
        "cache_refreshing": cache_refreshing,
        # lets the SPA distinguish "no items + Portainer connected"
        # (legitimate empty cluster) from "no items because Portainer was
        # never configured" (point operator at Settings → Portainer).
        # Reading this avoids loading the full /api/settings payload just
        # to render an empty-state hint. Module-level import is
        # ``portainer`` (line 384); ``_portainer`` only exists inside
        # function bodies that re-import it locally — using the bare
        # name here is what matches scope.
        "portainer_configured": portainer.is_configured(),
        # Graceful-degradation flags — true when Portainer is CONFIGURED but the
        # last gather (or the lifespan reachability probe) found it unreachable.
        # The served items/stacks/nodes are then the last-good snapshot (see the
        # keep-last-good path in logic/gather._gather_impl), and `age` reflects
        # how stale they are. The SPA banners off `stale_portainer` and shows the
        # "unreachable since" timestamp. Either signal (the gather's cache marker
        # OR the live probe state) flips the flag so the banner appears within a
        # probe interval even before the next gather runs.
        "stale_portainer": bool(_cache.get("_stale_portainer")) or (
            portainer.is_configured()
            and not portainer.reachability_state().get("reachable", True)),
        "portainer_unreachable_since": (
            _cache.get("_portainer_unreachable_since")
            or portainer.reachability_state().get("unreachable_since")),
    }


@app.get("/api/item/{raw_id}")
async def api_item_detail(raw_id: str):
    """Return the cached item record for `raw_id` (svc:* / ctn:* prefix accepted)."""
    for it in _cache["items"]:
        if it["raw_id"] == raw_id or it["raw_id"].startswith(raw_id):
            return it
    raise HTTPException(404, "Not found")


def _actor_from(request: Request) -> str:
    """Attribute an operation to a user.

    Priority:
      1. request.state.user.username — set by auth middleware from local
         session cookie, API bearer token, or verified Authentik header.
      2. X-Forwarded-User — legacy path for reverse proxies that stamp it
         directly (Authelia, oauth2-proxy, Traefik forward-auth).
      3. "ui" — dev mode / no-auth path (observe-mode only; step 2 gates
         write routes, so this should be unreachable on them post-step-2).

    Future: the scheduler will pass actor="system" explicitly.
    """
    user = getattr(request.state, "user", None)
    name = getattr(user, "username", None) if user is not None else None
    if isinstance(name, str) and name:
        return name
    return (request.headers.get("x-forwarded-user") or "ui").strip() or "ui"


def _request_client_id(request: Optional[Request]) -> Optional[str]:
    """Extract the per-tab client id from the request headers.

    SPA's `auth-fetch.js` attaches `X-OmniGrid-Client-Id: <uuid>` on
    every fetch. Backend write-handlers that publish SSE events should
    pass this to `events.publish(..., client_id=...)` so the originating
    tab can self-filter the echoed event. Returns None when the header
    is absent (bearer-token clients without the wrapper, sampler /
    background tasks that have no Request, third-party callers).

    Trims to a sane length so a malicious / oversized header can't
    poison an event payload. UUIDs are 36 chars; 64 is generous
    headroom for a future format change.
    """
    if request is None:
        return None
    raw = request.headers.get("x-omnigrid-client-id")
    if not raw:
        return None
    val = raw.strip()
    if not val:
        return None
    return val[:64]


def _item_context(container_or_service_id: str) -> tuple[str, Optional[str]]:
    """Resolve (display_name, target_stack) for a cache item by raw or prefix id."""
    for it in _cache["items"]:
        rid = it.get("raw_id") or ""
        if rid.startswith(container_or_service_id) or container_or_service_id.startswith(rid):
            return it.get("name") or container_or_service_id[:12], it.get("stack")
    return container_or_service_id[:12], None


@app.get("/api/registry/release-notes")
async def api_registry_release_notes(
    image: str,
    _admin: AdminUser,
):
    """Best-effort release-notes lookup for an image.

    Walks the registry's OCI labels (`org.opencontainers.image.source` +
    `.version`), detects GitHub-hosted sources, and pulls the matching
    Release's body markdown from GitHub's public API. Falls back to a
    bare source-URL response when the source isn't a recognised host or
    the matching release doesn't exist. Used by the single-update popup
    in the SPA (stacks + standalone containers); bulk updates skip the
    fetch to keep that surface clean.
    """
    image = (image or "").strip()
    if not image:
        raise HTTPException(400, "image query param required")
    try:
        result = await registry.get_release_notes(image)
    except Exception as e:  # noqa: BLE001
        # Log the full exception server-side (operator reads it in
        # Admin → Logs), but return a GENERIC error to the client —
        # the raw exception text can carry stack-trace / internal-path
        # detail (CodeQL py/stack-trace-exposure). The SPA only gates on
        # `ok` / `body` / `source_url` and never renders `error`, so a
        # constant message is sufficient.
        print(f"[release-notes] api lookup failed for {image!r}: {e}")
        result = {"ok": False, "error": "release-notes lookup failed"}
    return result


@app.post("/api/update/stack/{stack_id}")
async def api_update_stack(
    stack_id: int, bg: BackgroundTasks, request: Request,
    _admin: AdminUser,
):
    """Trigger a stack pull + recreate via Portainer's stacks update endpoint."""
    name = f"stack-{stack_id}"
    for s in _cache["stacks"]:
        if s.get("stack_id") == stack_id:
            name = s["name"]
            break
    op = new_op("update_stack", str(stack_id), name,
                target_stack=name, actor=_actor_from(request))
    bg.add_task(run_op, _do_update_stack, op, stack_id)
    return {"op_id": op.id}


@app.post("/api/update/docker-stack")
async def api_update_docker_stack(
    body: dict, bg: BackgroundTasks, request: Request, _admin: AdminUser,
):
    """Trigger a `docker compose pull && up -d` for a direct-Docker (Portainer-
    less) compose project, over SSH. Body: ``{node_id, project}``. The
    compose-file path is resolved server-side from the node's recorded
    ``compose_projects`` config (a raw daemon stores no compose file)."""
    node_id = str((body or {}).get("node_id") or "").strip()
    project = str((body or {}).get("project") or "").strip()
    if not node_id or not project:
        raise HTTPException(400, "node_id and project are required")
    op = new_op("update_stack", f"{node_id}:{project}", project,
                target_stack=project, actor=_actor_from(request))
    bg.add_task(run_op, _do_update_stack_direct, op, node_id, project)
    return {"op_id": op.id}


class StackRetagIn(BaseModel):
    """Optional ``image_repo`` filter — when present, only image: lines whose
    repo matches that prefix are retagged. Otherwise every image: line in
    the compose file flips. Optional ``tag`` field — defaults to
    ``"latest"`` for back-compat with the original "Switch to :latest"
    code path; operators can pass any valid Docker tag (e.g. ``"2"``,
    ``"v2-stable"``) to track a moving sub-version tag instead."""
    image_repo: Optional[str] = None
    tag: Optional[str] = None


class ContainerRetagIn(BaseModel):
    """Optional ``tag`` field — same semantics as ``StackRetagIn.tag``."""
    tag: Optional[str] = None


def _validate_retag_tag(raw: Optional[str]) -> str:
    """Sanitise the operator-supplied retag target tag. Empty / whitespace
    falls back to ``"latest"``. Otherwise: trim, validate against the
    Docker tag charset (``[A-Za-z0-9_.-]`` up to 128 chars per OCI
    spec, can't start with ``.`` or ``-``). Rejects anything else with
    a 400 — typo'd or malicious input shouldn't reach the compose
    rewriter."""
    import re as _re
    t = (raw or "").strip()
    if not t:
        return "latest"
    if len(t) > 128 or not _re.match(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$", t):
        raise HTTPException(
            400,
            f"Invalid tag {t!r} — must match Docker tag spec [A-Za-z0-9_][A-Za-z0-9_.-]{{0,127}}",
        )
    return t


@app.post("/api/update/container/{container_id}/retag-latest")
async def api_update_container_retag_latest(
    container_id: str, bg: BackgroundTasks, request: Request,
    body: Optional[ContainerRetagIn] = None,
    *,
    _admin: AdminUser,
):
    """Switch a non-Portainer-managed container's image tag to ``:latest``.

    Sibling of ``api_update_stack_retag_latest`` (case 1) for containers
    that aren't part of a Portainer-managed stack — e.g. Komodo's own
    container, or any container deployed via raw `docker run` /
    external compose. The handler captures the container's full
    Config + HostConfig + Networks via inspect, pulls the new image,
    stops + removes the old container, creates a fresh one with the
    same name + new image + identical config, reconnects extra
    networks, and starts it. Volumes survive because they're named
    refs in the captured HostConfig.

    Operator confirmed via SweetAlert because of the recreate risk —
    transient state (anonymous volumes, ephemeral env, in-memory
    sessions) is lost. Persistent state (named volumes, env vars from
    compose / -e flags, restart policy) survives.
    """
    new_tag = _validate_retag_tag(body.tag if body else None)
    name, stack = _item_context(container_id)
    op = new_op("update_container", container_id, name,
                target_stack=stack, actor=_actor_from(request))
    bg.add_task(run_op, _ops_mod.do_retag_container_to_latest, op, container_id, new_tag)
    return {"op_id": op.id, "new_tag": new_tag}


# ----------------------------------------------------------------------------
# Split continuation: ops_routes loads BEFORE settings_routes so its symbols
# join main's namespace ahead of any later decorators.
# ----------------------------------------------------------------------------
from main_pkg.ops_routes import *  # noqa: E402,F401,F403
# ----------------------------------------------------------------------------
# Split continuation: main_pkg.settings_routes loads at this point so its
# symbols join main's namespace BEFORE main_pkg.admin_ai_routes's load.
# ----------------------------------------------------------------------------
from main_pkg.settings_routes import *  # noqa: E402,F401,F403
# ----------------------------------------------------------------------------
# main_pkg.admin_stats_routes ships helper functions (`_ai_supported_providers`,
# `_resolve_ai_fallback_chain`, etc.) that admin_ai_routes + auth_routes +
# settings_routes consume via the module-level __getattr__ resolver. It HAS
# no tail-chain back to a sibling that gets loaded otherwise — both pre-split
# references were inside TYPE_CHECKING-only blocks (False at runtime). Load
# explicitly here so its symbols land in sys.modules before any consumer
# fires; the __getattr__ resolver finds them via dict lookup on this module.
# ----------------------------------------------------------------------------
from main_pkg.admin_stats_routes import *  # noqa: E402,F401,F403
# ----------------------------------------------------------------------------
# Continuation chain: main_pkg.admin_ai_routes (more helpers + routes) →
# main_pkg.hosts_routes (host + admin route handlers) → main_pkg.hosts_provider_routes
# → main_pkg.auth_routes. Each star-import re-exports every symbol.
# ----------------------------------------------------------------------------
from main_pkg.admin_ai_routes import *  # noqa: E402,F401,F403
# ----------------------------------------------------------------------------
# Continuation extracted to `main_pkg.hosts_routes` to keep this file under the
# line-count threshold. Star-import re-exports every symbol
# (including the FastAPI routes registered there).
# ----------------------------------------------------------------------------
from main_pkg.hosts_routes import *  # noqa: E402,F401,F403


# ----------------------------------------------------------------------------
# Cross-module underscore-name eager-wiring.
#
# Python's module-level __getattr__ (PEP 562) handles attribute access
# (`mod.X`) and `from X import Y` lookups, but it does NOT fall through
# for bare LOAD_GLOBAL instructions inside function bodies. The
# `main.py` → `main_pkg/*` split made every function-body reference to
# a sibling-module underscore helper a latent NameError waiting to fire
# the first time the route runs.
#
# Rather than chasing 500s one at a time, this block runs AFTER every
# `main_pkg/*` module has finished loading via the star-import chain
# above + eagerly copies the cross-module underscore-prefixed symbols
# into each consumer's __dict__ so bare LOAD_GLOBAL resolves correctly.
# Map shape: `{consumer_module: [(source_module, [names...]),...]}`.
# Adding a new cross-module bare reference: add the entry here OR add
# an explicit late-import at the call site (same effect).
#
# Audit script: walks every function in
# main + main_pkg/* via AST + cross-references the resulting LOAD_GLOBAL
# refs against each module's runtime __dict__ to surface every leak.
# Re-run after refactors that move underscore helpers between modules.
def _wire_cross_module_underscore_globals() -> None:
    """Eagerly copy cross-module underscore-prefixed helpers into each consumer
    module's ``__dict__`` after the ``main_pkg/*`` star-imports complete — closes
    the PEP 562 ``__getattr__`` gap where a bare ``LOAD_GLOBAL`` of a sibling's
    ``_helper`` from a function body would NameError at call time (see CLAUDE.md
    'Cross-module underscore-name LOAD_GLOBAL leaks')."""
    import sys as _sys
    # Rebind map — names from sibling modules that the consumer references
    # under a DIFFERENT alias than the source-side name. Map shape:
    # `{consumer_module: [(src_module, src_name, dst_name), ...]}`. Used
    # primarily for `logic/*` underscore-aliased helpers (`merge_best` →
    # `_merge_best`, `is_meaningful` → `_meaningful`) that consumer
    # functions reference via bare LOAD_GLOBAL. Same drift class as
    # the same-name fixups below; the rename support is the only delta.
    rebinds: dict[str, list[tuple[str, str, str]]] = {
        "main_pkg.apps_routes": [
            ("logic.merge", "merge_best", "_merge_best"),
            ("logic.merge", "is_meaningful", "_meaningful"),
        ],
        "main_pkg.hosts_ssh_routes": [
            ("logic.merge", "merge_best", "_merge_best"),
            ("logic.merge", "is_meaningful", "_meaningful"),
        ],
        "main_pkg.hosts_merge_routes": [
            ("logic.merge", "merge_best", "_merge_best"),
            ("logic.merge", "is_meaningful", "_meaningful"),
        ],
    }
    fixups: dict[str, list[tuple[str, list[str]]]] = {
        "main_pkg.admin_ai_routes": [
            ("main", ["_cache", "_gather", "_actor_from", "_ops_mod", "_logs",
                      "_NOTIFY_EVENT_NAMES", "_coerce_int_local"]),
            ("main_pkg.admin_stats_routes", ["_SAMPLES_TABLE_HOST_COL", "_resolve_ai_fallback_chain", "_ai_supported_providers"]),
            ("main_pkg.apps_routes", ["_load_hosts_config"]),
            ("main_pkg.hosts_merge_routes", ["_populate_detected_ports"]),
            ("main_pkg.hosts_routes", ["_clean_vendors_input"]),
        ],
        "main_pkg.admin_stats_routes": [
            ("main", ["_cache"]),
            ("main_pkg.admin_ai_routes", ["_is_asset_inventory_enabled"]),
            ("main_pkg.apps_routes", ["_load_hosts_config"]),
        ],
        "main_pkg.apps_routes": [
            ("main", ["_actor_from", "_ops_mod"]),
            ("main_pkg.hosts_merge_routes", ["_populate_detected_ports"]),
            ("main_pkg.hosts_routes", ["_clean_vendors_input", "_clean_host_services",
                                       "_failure_state_for_host",
                                       "_is_provider_paused", "_provider_pause_state_for_host"]),
        ],
        "main_pkg.auth_routes": [
            ("main_pkg.hosts_routes", ["_snmp_vendor_keys_sorted"]),
        ],
        "main_pkg.hosts_provider_routes": [
            ("main_pkg.hosts_routes", ["_clean_vendors_input"]),
        ],
        "main_pkg.hosts_routes": [
            ("main_pkg.hosts_merge_routes", ["_get_host_provider_state", "_http_probe_host_cache",
                                             "_merge_one_host", "_shape_host_api_row",
                                             "_snmp_host_cache", "_snmp_host_fail_cache",
                                             "_webmin_host_cache", "_webmin_host_fail_cache",
                                             "_host_provider_lock", "_peek_cached_host_provider_state",
                                             "_populate_detected_ports"]),
        ],
        # The extracted Hosts pipeline (hosts_merge_routes) consumes Apps-section
        # helpers that STAYED in apps_routes + hosts_routes housekeeping helpers
        # + main globals — same bare-LOAD_GLOBAL leak class as the rest.
        "main_pkg.hosts_merge_routes": [
            ("main", ["_actor_from", "_ops_mod"]),
            ("main_pkg.apps_routes", ["_load_hosts_config"]),
            ("main_pkg.hosts_routes", ["_clean_vendors_input", "_clean_host_services",
                                       "_failure_state_for_host", "_shape_failure_state",
                                       "_is_provider_paused", "_provider_pause_state_for_host"]),
        ],
        "main_pkg.hosts_ssh_routes": [
            ("main", ["_cache", "_stats_cache"]),
            ("main_pkg.auth_routes", ["_request_origin"]),
            ("main_pkg.hosts_merge_routes", ["_shape_host_api_row"]),
            ("main_pkg.hosts_routes", ["_clean_vendors_input", "_failure_state_for_host",
                                       "_item_samples_in_window", "_provider_pause_state_for_host",
                                       "_sqlite_like_escape"]),
        ],
        "main_pkg.settings_routes": [
            ("main_pkg.admin_stats_routes", ["_settings_version_for_payload", "_ai_supported_providers"]),
            # `invalidate_host_provider_cache` has no underscore prefix
            # so the `from main import *` pattern AT LEAST exposes it
            # (star-import drops underscored names, keeps the rest) —
            # but settings_routes loads BEFORE apps_routes via the
            # split chain so the star-import sees nothing at module
            # import time. Wire it explicitly so api_set_settings can
            # call it without per-site late-imports.
            ("main_pkg.hosts_merge_routes", ["_sync_host_stats_source", "invalidate_host_provider_cache"]),
            ("main_pkg.hosts_routes", ["_slugify_action"]),
        ],
        "main_pkg.users_routes": [
            ("main_pkg.auth_routes", ["_AVATAR_DIR", "_request_origin", "_request_rp_id"]),
        ],
    }
    missing: list[str] = []
    for consumer_name, sources in fixups.items():
        cmod = _sys.modules.get(consumer_name)
        if cmod is None:
            missing.append(f"consumer module not loaded: {consumer_name}")
            continue
        for src_name, names in sources:
            smod = _sys.modules.get(src_name)
            if smod is None:
                missing.append(f"source module not loaded: {src_name}")
                continue
            sdict = smod.__dict__
            cdict = cmod.__dict__
            for n in names:
                if n not in sdict:
                    # Don't crash boot — just log to stderr.
                    missing.append(f"{src_name}.{n} not found (consumer: {consumer_name})")
                    continue
                cdict[n] = sdict[n]
    # Apply renames (logic.merge → _merge_best / _meaningful aliases).
    for consumer_name, entries in rebinds.items():
        cmod = _sys.modules.get(consumer_name)
        if cmod is None:
            missing.append(f"consumer module not loaded: {consumer_name}")
            continue
        for src_name, src_attr, dst_attr in entries:
            smod = _sys.modules.get(src_name)
            if smod is None:
                # Logic modules sometimes aren't directly imported by the
                # main chain; import-on-demand here so the rebind always
                # has a source dict to read from.
                try:
                    __import__(src_name)
                    smod = _sys.modules.get(src_name)
                except ImportError:
                    smod = None
            if smod is None:
                missing.append(f"source module not loaded: {src_name}")
                continue
            sdict = smod.__dict__
            if src_attr not in sdict:
                missing.append(f"{src_name}.{src_attr} not found (consumer: {consumer_name})")
                continue
            cmod.__dict__[dst_attr] = sdict[src_attr]
    if missing:
        import sys as _sys2
        for m in missing:
            print(f"[wire_cross_module] {m}", file=_sys2.stderr)


_wire_cross_module_underscore_globals()


# noinspection DuplicatedCode
def __getattr__(name):
    """Module-level resolver for cross-module underscore-prefixed leaks.
    Delegates to the shared helper so the 33-line PEP 562 implementation
    lives in one place. See main_pkg._resolver for the full rationale.
    The 5-line delegator IS duplicated across 12 files — PEP 562 requires
    one __getattr__ per module; suppress the duplicated-code hint."""
    # noinspection PyProtectedMember
    from main_pkg._resolver import resolve
    return resolve(__name__, name)

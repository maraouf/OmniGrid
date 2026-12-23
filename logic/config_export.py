"""Settings-as-Code export / import for OmniGrid admin configuration.

Exports every operator-tunable knob — settings KV (including hosts_config /
host_groups / notify_templates / tuning_* overrides / asset / portainer /
oidc / beszel / pulse / webmin / snmp / ping / scheduler_timezone / ai_*
/ swarm_autoheal / debug_panel_enabled / etc.), schedules table, and
ai_memory table — into a single human-readable JSON document. Operators
commit the file to a private git repo for change tracking; on import the
SAME document overwrites every covered surface in one atomic transaction
so the post-restore deploy matches the snapshot byte-for-byte.

Why JSON not YAML
─────────────────
- stdlib (no new dep — `pyyaml` would be a 200KB wheel for one feature)
- canonical (no formatter ambiguity — `json.dumps(..., indent=2,
  sort_keys=True)` round-trips deterministically across operators)
- operator can `yq -p json` it to YAML in their editor; the on-disk
  format is the round-trip surface, not the editing surface

What's NOT in the snapshot (intentional)
────────────────────────────────────────
- Users / sessions / API tokens / WebAuthn credentials — these belong to
  the SQLite backup zip flow (`logic/backups.py`), not Settings-as-Code.
  Restoring users between deploys is a fundamentally different operation
  (sessions / credentials are local to a deploy). Operators wanting
  full-state backup should use the existing zip backup.
- History / notifications / time-series samples / ai_jobs — same
  rationale: log / event data, not configuration.
- Avatars — operator-uploaded images go through the zip backup path.

Secrets
───────
Every setting whose name ends in a secret suffix (``_SECRET_SUFFIXES``) is
REDACTED to the literal string ``"__OMITTED__"`` in the export, and so is
every field with such a name INSIDE a JSON setting (an app's API key in
``hosts_config``, a registry password). On import a redacted value keeps
what the database already holds; inside a list the entry is found by its
id / host / app, not by its position. This lets operators commit the snapshot to a
private git repo without leaking credentials, AND lets a restore
re-apply non-secret config without disturbing the operator's secret
material.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import time

from logic.db import DB_PATH, db_conn

# ----- Disk layout ----------------------------------------------------------

# `DB_PATH` is typed Optional[str] (env-driven, blanks on a fresh boot
# with no env file). Coerce to a concrete str before `os.path.dirname`
# so the static type-checker stops flagging the call site — the
# downstream `ensure_dir` builds the directory unconditionally so an
# empty string falls back to the CWD, which is acceptable for the
# fresh-deploy edge case (operator hasn't run init_db yet anyway).
_DATA_DIR = os.path.dirname(DB_PATH or "")
CONFIG_BACKUP_DIR = os.path.join(_DATA_DIR, "config_backups")

# Strict canonical filename: `<prefix>_<YYYY>.<MM>.<DD>_<HH>.<MM>.<SS>.json`
# where `<prefix>` is drawn from a closed allow-list. The regex parses
# the operator-supplied URL segment into PRIMITIVES (an allowlisted prefix
# literal + six int components) and `_safe_path` rebuilds the filename
# from those primitives — `int()` conversion plus closed regex-alternation
# are the canonical CodeQL-recognised path-injection sanitizers (same
# pattern as ``_avatar_path_from_fname`` for ``py/path-injection``). The
# previous "regex allow + realpath confinement" guard was semantically
# correct but CodeQL's interprocedural taint tracker did not accept it.
_PREFIX_ALLOW = ("config", "omnigrid-config")
_NAME_RE = re.compile(
    r"^(?P<prefix>config|omnigrid-config)_"
    r"(?P<y>\d{4})\.(?P<mo>\d{2})\.(?P<d>\d{2})_"
    r"(?P<h>\d{2})\.(?P<mi>\d{2})\.(?P<s>\d{2})\.json$"
)
# Back-compat alias — internal callers grep for it as the validation hook.
_SAFE_NAME = _NAME_RE


def ensure_dir() -> None:
    """Create the config-backup directory if it doesn't already exist.
    Idempotent — safe to call on every save / restore. The directory
    sits inside `/app/data` (alongside the SQLite DB) so a bind-mount
    deploy persists snapshots across container restarts."""
    os.makedirs(CONFIG_BACKUP_DIR, exist_ok=True)


def _safe_path(name: str) -> str:
    """Validate + re-anchor a snapshot filename under
    ``CONFIG_BACKUP_DIR``.

    Parses ``name`` via ``_NAME_RE`` into PRIMITIVES (an allowlisted
    prefix literal + six int components), then rebuilds the filename
    from those primitives. The ``int()`` conversion strips taint
    interprocedurally for CodeQL's ``py/path-injection`` tracker; the
    prefix is drawn from a closed alternation set so the rebuilt
    filename is uncontroversially safe.
    """
    m = _NAME_RE.match(name or "")
    if not m:
        raise ValueError(f"invalid config snapshot name: {name!r}")
    prefix = m.group("prefix")  # already constrained by the regex
    if prefix not in _PREFIX_ALLOW:
        # Defence-in-depth — the regex alternation should make this
        # unreachable, but a hand-edited regex could drift.
        raise ValueError(f"invalid config snapshot prefix: {prefix!r}")
    y = int(m.group("y"))
    mo = int(m.group("mo"))
    d = int(m.group("d"))
    h = int(m.group("h"))
    mi = int(m.group("mi"))
    s = int(m.group("s"))
    clean_name = (
        f"{prefix}_{y:04d}.{mo:02d}.{d:02d}_{h:02d}.{mi:02d}.{s:02d}.json"
    )
    return os.path.join(CONFIG_BACKUP_DIR, clean_name)


# Public alias for cross-module use (main.py's download-snapshot endpoint
# routes the operator-typed name through the path-traversal guard).
safe_path = _safe_path

# ----- Secret redaction -----------------------------------------------------

# Suffixes mark settings rows whose value is a credential. The export
# writes the literal sentinel below in place of the value; the import
# treats the sentinel as "preserve existing DB value, don't touch".
_SECRET_SUFFIXES: tuple[str, ...] = (
    "password", "token", "api_key", "secret", "private_key", "passphrase",
    # SNMP credentials and a Docker node's client key.
    "community", "auth_key", "priv_key", "tls_key",
)
_REDACTION_SENTINEL = "__OMITTED__"


def _is_secret_key(key: str) -> bool:
    """True when a setting key holds a secret (by the ``_token`` / ``_password`` / ``_secret`` / ``_api_key`` suffix convention)."""
    if not isinstance(key, str):
        return False
    s = key.lower()
    return any(s.endswith(suffix) for suffix in _SECRET_SUFFIXES)


def _redact(value):
    """A copy of a parsed JSON value with every secret field blanked out."""
    if isinstance(value, dict):
        return {k: (_REDACTION_SENTINEL if v and _is_secret_key(k) and not isinstance(v, bool)
                    else _redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(v) for v in value]
    return value


def _parse_container(value):
    """The dict / list held in a settings string, or None for a plain value."""
    if not isinstance(value, str) or value.lstrip()[:1] not in ("[", "{"):
        return None
    try:
        parsed = json.loads(value)
    except ValueError:
        return None
    return parsed if isinstance(parsed, (dict, list)) else None


def _entry_key(entry):
    """What identifies one entry of a settings list."""
    if not isinstance(entry, dict):
        return None
    for field in ("id", "host"):
        if entry.get(field):
            return field, str(entry[field])
    return "app", str(entry.get("catalog_id") or ""), str(entry.get("name") or ""), str(entry.get("url") or "")


def _keep_secrets(new, current, missing: list):
    """Put the stored secrets back into a redacted value. Names every secret
    that has no stored counterpart in ``missing`` and leaves it empty."""
    if isinstance(new, dict):
        have = current if isinstance(current, dict) else {}
        out = {}
        for k, v in new.items():
            if v == _REDACTION_SENTINEL:
                v = have.get(k) or ""
                if not v:
                    missing.append(k)
            else:
                v = _keep_secrets(v, have.get(k), missing)
            out[k] = v
        return out
    if isinstance(new, list):
        by_key = {}
        for entry in (current if isinstance(current, list) else []):
            by_key.setdefault(_entry_key(entry), entry)
        return [_keep_secrets(v, by_key.get(_entry_key(v)), missing) for v in new]
    return new


# ----- Build snapshot -------------------------------------------------------


def build_snapshot() -> dict:
    """Read every export-eligible row from the DB and return a single
    human-readable dict keyed by table / surface.

    Shape::

        {
          "schema_version": 1,
          "exported_at":    "2026-05-10T16:32:00Z",
          "app_version":    "1.4.x",
          "settings":       {key: value, ...},      # secrets redacted
          "schedules":      [{name, kind, ...}, ...],
          "ai_memory":      [{text, source, actor, ts}, ...],
        }
    """
    snap: dict = {
        "schema_version": 1,
        "exported_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    # noinspection PyBroadException
    try:
        # Preserve the CONSTANT-naming convention (UPPER_CASE) when
        # aliasing — `APP_VERSION as _v` was flagging "Constant
        # variable imported as non-constant".
        from logic.version import APP_VERSION as _APP_VERSION
        snap["app_version"] = str(_APP_VERSION)
    except Exception:  # noqa: BLE001
        snap["app_version"] = "unknown"

    with db_conn() as c:
        # ----- settings KV (every operator-tunable knob) -----------------
        rows = c.execute("SELECT key, value FROM settings").fetchall()
        settings_out: dict = {}
        for r in rows:
            key = str(r["key"])
            val = r["value"]
            if _is_secret_key(key):
                settings_out[key] = _REDACTION_SENTINEL
            else:
                parsed = _parse_container(val)
                safe = _redact(parsed) if parsed is not None else None
                # Untouched values keep their exact stored text.
                settings_out[key] = val if safe == parsed else json.dumps(safe)
        snap["settings"] = dict(sorted(settings_out.items()))

        # ----- schedules ------------------------------------------------
        sch_rows = c.execute(
            "SELECT name, kind, params, interval_seconds, enabled, "
            "       run_at_hhmm, cadence_mode, days_of_week, day_of_month "
            "FROM schedules ORDER BY name"
        ).fetchall()
        snap["schedules"] = [dict(r) for r in sch_rows]

        # ----- ai_memory ------------------------------------------------
        try:
            mem_rows = c.execute(
                "SELECT text, source, actor, ts "
                "FROM ai_memory ORDER BY ts ASC"
            ).fetchall()
            snap["ai_memory"] = [dict(r) for r in mem_rows]
        except sqlite3.OperationalError:
            # Table may not exist on a very-fresh DB.
            snap["ai_memory"] = []

    return snap


# ----- Apply snapshot -------------------------------------------------------


class SnapshotApplyResult(dict):
    """Plain dict subclass — payload shape: ``{settings_applied: int,
    settings_skipped: int, schedules_replaced: int, ai_memory_replaced:
    int, warnings: [...]}`` for the API to surface to the operator."""


def apply_snapshot(payload: dict) -> SnapshotApplyResult:
    """Atomically apply a previously-exported snapshot to the live DB.

    Semantics:
      - ``settings``: per-key UPSERT. Redacted entries (sentinel
        ``__OMITTED__``) are SKIPPED — the existing value is preserved.
      - ``schedules``: REPLACE-ALL, when the snapshot has the key at all (a
        hand-trimmed file must not delete what it doesn't mention). Drop every row, re-insert from the
        snapshot. Schedules are operator-named and the snapshot is the
        whole truth — partial overlays would leave stale rows the
        operator would have to hunt.
      - ``ai_memory``: REPLACE-ALL — same rationale.

    Raises ``ValueError`` on malformed payload (missing top-level keys,
    wrong types). Wrapped in a single transaction so a mid-apply failure
    leaves the DB unchanged.
    """
    if not isinstance(payload, dict):
        raise ValueError("snapshot must be a JSON object")
    schema_version = payload.get("schema_version")
    if schema_version not in (1,):
        raise ValueError(
            f"unsupported snapshot schema_version: {schema_version!r} (this build expects 1)"
        )
    settings = payload.get("settings") or {}
    schedules = payload.get("schedules") or []
    ai_memory = payload.get("ai_memory") or []
    if not isinstance(settings, dict):
        raise ValueError("snapshot.settings must be a JSON object")
    if not isinstance(schedules, list):
        raise ValueError("snapshot.schedules must be a JSON array")
    if not isinstance(ai_memory, list):
        raise ValueError("snapshot.ai_memory must be a JSON array")

    result = SnapshotApplyResult(
        settings_applied=0,
        settings_skipped=0,
        schedules_replaced=0,
        ai_memory_replaced=0,
        warnings=[],
    )

    with db_conn() as c:
        # ----- settings -------------------------------------------------
        for key, value in settings.items():
            if not isinstance(key, str) or not key:
                result["warnings"].append(f"settings: skipped invalid key {key!r}")
                continue
            if value == _REDACTION_SENTINEL:
                result["settings_skipped"] += 1
                continue
            # Normalise to string (settings table is TEXT-typed).
            if value is None:
                value_str = ""
            elif isinstance(value, (dict, list)):
                value_str = json.dumps(value, separators=(",", ":"))
            else:
                value_str = str(value)
            if _REDACTION_SENTINEL in value_str:
                parsed = _parse_container(value_str)
                if parsed is not None:
                    row = c.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
                    missing: list = []
                    value_str = json.dumps(_keep_secrets(
                        parsed, _parse_container(row["value"]) if row else None, missing))
                    if missing:
                        result["warnings"].append(
                            f"settings: {key}: {len(missing)} secret(s) were not in the file or "
                            f"here and must be entered again")
            c.execute(
                "INSERT INTO settings(key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value_str),
            )
            result["settings_applied"] += 1

        # ----- schedules (replace-all) ---------------------------------
        if "schedules" in payload:
            c.execute("DELETE FROM schedules")
        now = int(time.time())
        for s in schedules:
            if not isinstance(s, dict):
                result["warnings"].append("schedules: skipped non-object row")
                continue
            name = str(s.get("name") or "").strip()
            kind = str(s.get("kind") or "").strip()
            interval = int(s.get("interval_seconds") or 0)
            if not name or not kind or interval <= 0:
                result["warnings"].append(
                    f"schedules: skipped malformed row name={name!r} kind={kind!r} interval={interval}"
                )
                continue
            try:
                c.execute(
                    "INSERT INTO schedules "
                    "(name, kind, params, interval_seconds, enabled, "
                    " run_at_hhmm, cadence_mode, days_of_week, day_of_month, "
                    " created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        name,
                        kind,
                        s.get("params") or None,
                        interval,
                        1 if s.get("enabled", 1) else 0,
                        s.get("run_at_hhmm") or None,
                        s.get("cadence_mode") or None,
                        s.get("days_of_week") or None,
                        s.get("day_of_month"),
                        now,
                        now,
                    ),
                )
                result["schedules_replaced"] += 1
            except sqlite3.IntegrityError as e:
                result["warnings"].append(
                    f"schedules: insert failed for name={name!r}: {e}"
                )

        # ----- ai_memory (replace-all) ---------------------------------
        try:
            if "ai_memory" in payload:
                c.execute("DELETE FROM ai_memory")
        except sqlite3.OperationalError:
            # Table doesn't exist yet — nothing to clear, the inserts
            # below will likely also fail (caught + reported per-row).
            pass
        for m in ai_memory:
            if not isinstance(m, dict):
                continue
            text = str(m.get("text") or "").strip()
            if not text:
                continue
            try:
                c.execute(
                    "INSERT INTO ai_memory(text, source, actor, ts) "
                    "VALUES (?, ?, ?, ?)",
                    (
                        text,
                        str(m.get("source") or "operator"),
                        str(m.get("actor") or ""),
                        float(m.get("ts") or time.time()),
                    ),
                )
                result["ai_memory_replaced"] += 1
            except sqlite3.OperationalError as e:
                result["warnings"].append(f"ai_memory: insert failed: {e}")
                break  # Table missing — no point continuing.

    from logic.cache_reset import drop_all_caches
    drop_all_caches()
    return result


# ----- Disk persistence (for the schedule kind + admin "Saved" pane) -------


def save_snapshot_to_disk(*, prefix: str = "config") -> dict:
    """Write a fresh snapshot to ``CONFIG_BACKUP_DIR/<prefix>_<ts>.json``.

    Returns ``{name, size, mtime}`` mirroring ``logic/backups.py``'s
    ``create_backup`` shape so the SPA's saved-files list can render the
    same way.
    """
    ensure_dir()
    snap = build_snapshot()
    ts = time.strftime("%Y.%m.%d_%H.%M.%S", time.localtime())
    name = f"{prefix}_{ts}.json"
    name = re.sub(r"[^A-Za-z0-9._-]", "-", name)
    out = _safe_path(name)
    blob = json.dumps(snap, indent=2, sort_keys=True)
    # Atomic write — temp + os.replace so a partial write never lands.
    tmp = out + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(blob)
    os.replace(tmp, out)
    st = os.stat(out)
    return {
        "name": os.path.basename(out),
        "size": st.st_size,
        "mtime": int(st.st_mtime),
    }


def list_snapshots() -> list[dict]:
    """Newest-first list of saved snapshot files. Empty list when the
    directory doesn't exist yet.

    Only files matching the canonical ``_NAME_RE`` pattern are returned —
    any hand-placed / legacy file the download/restore/delete endpoints
    couldn't act on (because ``_safe_path`` would reject the name) is
    omitted so the UI never shows a row the operator can't interact with.
    """
    ensure_dir()
    out: list[dict] = []
    try:
        for entry in os.scandir(CONFIG_BACKUP_DIR):
            if not entry.is_file():
                continue
            if not _NAME_RE.match(entry.name):
                continue
            try:
                st = entry.stat()
            except OSError:
                continue
            out.append({
                "name": entry.name,
                "size": int(st.st_size),
                "mtime": int(st.st_mtime),
                "version": _peek_snapshot_version(entry.path),
            })
    except FileNotFoundError:
        return []
    out.sort(key=lambda e: e["mtime"], reverse=True)
    return out


def _peek_snapshot_version(path: str):
    """Read just the `app_version` header out of a saved snapshot
    without parsing the whole file. Mirrors `logic/backups.py`'s
    `_read_metadata_version` shape so the SPA's "Produced by" column
    renders the same way for both flavours of backup. Returns None on
    any failure — the row still renders, just with a `—` placeholder."""
    # noinspection PyBroadException
    try:
        # `"r"` is the default open mode; dropped to satisfy the
        # "Argument equals to the default parameter value" inspector.
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        v = data.get("app_version")
        return str(v) if v else None
    except Exception:  # noqa: BLE001
        return None


def read_snapshot(name: str) -> dict:
    """Load one saved snapshot. Raises ``ValueError`` on bad name /
    parse failure."""
    full = _safe_path(name)
    with open(full, encoding="utf-8") as f:
        try:
            return json.load(f)
        except json.JSONDecodeError as e:
            raise ValueError(f"invalid JSON in {name}: {e}")


def delete_snapshot(name: str) -> None:
    """Delete one saved snapshot. Path-traversal-guarded via
    ``_safe_path``."""
    full = _safe_path(name)
    if os.path.exists(full):
        os.remove(full)


def prune_snapshots(keep: int) -> list[str]:
    """Keep the N newest snapshots, delete the rest. Returns the names
    of pruned files. ``keep <= 0`` is a no-op (matches the
    ``backups.prune_backups`` semantics — operator opts in to retention
    explicitly via ``tuning_config_backup_retention_count``).
    """
    if keep <= 0:
        return []
    files = list_snapshots()  # already newest-first
    pruned: list[str] = []
    for f in files[keep:]:
        try:
            delete_snapshot(f["name"])
            pruned.append(f["name"])
        except (ValueError, OSError):
            continue
    return pruned

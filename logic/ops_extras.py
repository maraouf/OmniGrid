"""Continuation of `logic.ops` — extracted to keep that
module under the line-count "uncomfortable to navigate" threshold.
Imported back via `from logic.ops_extras import *` at the bottom
of `logic/ops.py` so every existing `from logic.ops
import X` consumer keeps resolving without changes.
"""
"""User-triggered write operations and the in-memory op log.

Five ``_do_*`` handlers (update stack, update container, restart service,
restart container, remove container) wrap Portainer calls with:

  - structured event logging via :class:`Operation.log`
  - persistent history row on completion (``persist_history``)
  - notification fan-out via :func:`notify` (Apprise + in-app store)
  - gather-cache invalidation so the UI re-polls after the mutation

The ``ops`` dict + ``ops_order`` list hold the last 50 operations in
memory for the ``/api/ops`` live-status polling loop — they're NOT the
source of truth for history (the ``history`` SQLite table is). If ops
ever need to outlive a process restart, wire a persistence hook in
:func:`new_op`, but the single-replica invariant (the project conventions) makes
in-memory fine for now.

Notification dispatcher
-----------------------
:func:`notify` is the single entry point used by every _do_* handler
plus the host_metrics_sampler / login paths. It resolves the per-event
toggle (``notify_event_<name>``), then fans out to every enabled
medium in :data:`NOTIFY_MEDIUMS`. Mediums today: ``app`` (in-app
store backed by the ``notifications`` table) and ``apprise`` (HTTP
POST to the operator's Apprise instance). Each medium honours its own
admin-side enable flag (``notify_medium_<name>``) — the per-event
toggle gates the WHOLE notification, the per-medium toggle gates ONE
delivery channel without disabling the event entirely.

Adding a medium: see the project conventions "Canonical extension pattern: add a
notification medium" — six steps (module + dispatcher + toggle + UI
+ i18n + CHANGELOG).

Notification templates
----------------------
Each event has a hard-coded default title + body baked into the
``NOTIFY_TEMPLATE_DEFAULTS`` map below; admins can override either via
the DB-backed ``notify_template_<event>_title`` /
``notify_template_<event>_body`` settings. :func:`render_template`
runs ``str.format_map`` against a :class:`SafeDict` so unknown
``{placeholder}`` tokens render verbatim instead of crashing the
notification dispatch. The set of placeholders supplied per call lives
in :data:`NOTIFY_PLACEHOLDERS` (curated whitelist) — see
``main.api_admin_notify_templates`` for the full surface.
"""
import asyncio
import json
import time
from datetime import datetime
from urllib.parse import quote
from typing import Any, Awaitable, Callable, Optional

import httpx

from logic import gather, image_pull, portainer
from logic.tuning import tuning_int as _tuning_int, Tunable as _Tunable
from logic.writes import run_write

# Cyclic-import note: `logic.ops` loads this module from its tail via
# `from logic.ops_extras import *`. By that point `logic.ops`'s body
# has finished defining every symbol below, so these explicit imports
# resolve via the partially-loaded parent module. Underscore-prefixed
# names (`_portainer_op_timeout` / `_truncate_for_log` / `_human_bytes`)
# DON'T propagate via the star-import re-export, so they're imported
# here directly. Non-underscore names (`notify`, `Operation`,
# `persist_history`) WOULD round-trip but explicit imports keep the
# IDE happy + the dependency obvious at a glance.
from logic.datetime_fmt import format_duration  # noqa: E402
from logic.ops import (  # noqa: E402
    Operation,
    _human_bytes,
    _portainer_op_timeout,
    _truncate_for_log,
    notify,
    persist_history,
)


async def notify_with_retry(
    title: str, body: str, status: str = "info", *,
    event: Optional[str] = None,
    actor_username: Optional[str] = None,
    target_kind: Optional[str] = None,
    target_id: Optional[str] = None,
    metadata: Optional[dict] = None,
    retries: int = 1,
    retry_after: float = 60.0,
    label: str = "notify",
) -> None:
    """Fire-and-forget `notify` with bounded retry on dispatch failure.

    extracted from `host_metrics_sampler._record_failure`'s
    inner closure so other callers (login event, future schedule kinds,
    anomaly watchers) get the same retry semantics without copy-pasting.
    `label` is a short tag prepended to error logs so the operator can
    tell two parallel notify chains apart in Admin → Logs.

    Retries on ANY exception from `notify()` after `retry_after` seconds;
    capped at `retries` extra attempts (default 1 = at most two total
    dispatches). Caller is expected to spawn this via
    `asyncio.create_task(...)` — running inline would block the
    triggering path on the retry sleep.
    """
    for attempt in range(retries + 1):
        try:
            await notify(
                title, body, status,
                event=event, actor_username=actor_username,
                target_kind=target_kind, target_id=target_id,
                metadata=metadata,
            )
            if attempt > 0:
                print(f"[{label}] retry succeeded on attempt {attempt + 1}")
            return
        except (asyncio.CancelledError, KeyboardInterrupt):
            raise
        except Exception as e:  # noqa: BLE001
            if attempt >= retries:
                # `dropped` keeps the persistent-log severity classifier
                # off the ERROR bucket — caller already sees a
                # per-medium ERROR line on the actual delivery failure.
                print(f"[{label}] notify dropped (giving up after "
                      f"{attempt + 1} attempts): {e}")
                return
            print(f"[{label}] notify primary deferred: {e} — "
                  f"retrying in {retry_after:.0f}s")
            try:
                await asyncio.sleep(retry_after)
            except asyncio.CancelledError:
                raise
            except (RuntimeError, OSError):
                return


# ---------------------------------------------------------------------
# Write ops. Each follows the same pattern: try/except/finally with
# persist_history + cache invalidation in finally.
# ---------------------------------------------------------------------
def _resolve_compose_var(image_expr: str, env_map: dict[str, str]) -> Optional[str]:
    """Resolve a single compose image expression that may carry one or
    more ``${VAR}`` references against an env-map.

    Supports the canonical Compose variable shapes:
      - ``$VAR`` — bare reference
      - ``${VAR}`` — braced reference
      - ``${VAR:-default}`` / ``${VAR-default}`` — fallback to default
        when VAR is unset / empty
      - ``${VAR:?error}`` / ``${VAR?error}`` — required (error if
        missing); we resolve to '' (fail-safe) on missing rather than
        raising so the retag matcher just doesn't match this line.

    Returns the fully-resolved literal (e.g. ``ghcr.io/goauthentik/
    server:2026.2.2``) or ``None`` when ANY referenced variable is
    missing from `env_map`. Pure string substitution — does NOT do
    nested resolution (compose itself doesn't either).
    """
    import re as _re
    if "$" not in image_expr:
        return image_expr
    pattern = _re.compile(
        r"\$(?:\{(?P<braced>[A-Za-z_][A-Za-z0-9_]*)"
        r"(?::?[-?](?P<default>[^}]*))?}"
        r"|(?P<bare>[A-Za-z_][A-Za-z0-9_]*))"
    )
    missing = False

    def _sub(m: "_re.Match[str]") -> str:
        nonlocal missing
        name = m.group("braced") or m.group("bare")
        default = m.group("default")
        if name in env_map and env_map[name] != "":
            return env_map[name]
        if default is not None:
            return default
        # `${VAR:?error}` and bare unset → caller treats this image as
        # unresolvable.
        missing = True
        return ""

    resolved = pattern.sub(_sub, image_expr)
    if missing:
        return None
    return resolved


def _retag_compose_to_latest(
    content: str,
    target_image_repo: Optional[str] = None,
    new_tag: str = "latest",
    env_map: Optional[dict[str, str]] = None,
) -> tuple[str, list[tuple[str, str]], list[str], dict[str, str], list[str]]:
    """Rewrite every ``image: <repo>:<tag>`` line in a compose file to
    ``image: <repo>:<new_tag>``. Returns
    ``(new_content, replacements, repos_found)`` where ``replacements``
    is a list of ``(old_image, new_image)`` pairs in the order they
    appeared, and ``repos_found`` is the list of every repo string the
    matcher saw — useful for diagnosing "no match" errors (caller can
    log it so operators see what repos were actually in the file).

    When ``target_image_repo`` is supplied (e.g. ``"ghcr.io/foo/bar"``),
    matching is tolerant in this order:
      1. Exact equality with the compose's repo.
      2. Suffix match — `target_image_repo` ends the compose repo (so
         `goauthentik/server` matches `ghcr.io/goauthentik/server`).
      3. Suffix match the other way — the compose repo ends with the
         target (registry-less compose entries match registry-prefixed
         targets).
    Match requires a ``/`` boundary so ``foo/server`` doesn't
    accidentally match ``foo/server-extra``.

    ``new_tag`` defaults to ``"latest"`` for back-compat with the
    original "Switch to :latest" code paths; operators can pass any
    valid Docker tag (e.g. ``"2"``, ``"v2-stable"``) when they want to
    track a moving sub-version tag instead of ``:latest``.

    The matcher tolerates: optional surrounding quotes, leading
    whitespace, and the ``@sha256:...`` digest suffix (digest is
    dropped on retag — a moving tag with a pinned digest defeats the
    point). Lines already at ``:<new_tag>`` AND with no digest are
    left alone (idempotent — the helper can re-run without churn).
    """
    import re as _re
    nt = (new_tag or "latest").strip() or "latest"
    env_map_local = dict(env_map or {})
    # Two-pattern strategy: the legacy literal-image regex covers
    # `image: <repo>:<tag>` lines; a SECOND pattern catches lines
    # whose image expression contains compose-variable references
    # (`image: ${VAR}` / `image: ${VAR}:tag` / `image: ${VAR:-default}`).
    # Both fire — literal lines stay handled by the rewrite path; the
    # var-bearing lines route to `env_updates` instead so the caller
    # can patch the stack's Env array (compose body stays unchanged
    # because `${VAR}` still resolves correctly post-update).
    literal_pattern = _re.compile(
        r"""(?P<indent>^\s*)image\s*:\s*(?P<quote>['"]?)(?P<repo>[^:'"@\s${}]+(?::[0-9]+)?(?:/[^:'"@\s${}]+)*)(?::(?P<tag>[^@'"\s]+))?(?:@sha256:[0-9a-f]+)?(?P=quote)\s*$""",
        _re.MULTILINE,
    )
    var_pattern = _re.compile(
        r"""(?P<indent>^\s*)image\s*:\s*(?P<quote>['"]?)(?P<expr>(?:\$\{[^}]+}|\$[A-Za-z_][A-Za-z0-9_]*|[^'"@\s]+)+)(?P=quote)\s*$""",
        _re.MULTILINE,
    )
    replacements: list[tuple[str, str]] = []
    repos_found: list[str] = []
    env_updates: dict[str, str] = {}
    # Lines whose repo MATCHES the filter but whose tag is already
    # the target — short-circuit as no-op (no replacement appended)
    # but track separately so the caller can distinguish "no match"
    # (real failure) from "already at target" (idempotent success).
    already_at_target: list[str] = []

    def _repo_matches(compose_repo: str, target: str) -> bool:
        """Tolerance ladder — exact, then either-side suffix match
        with `/` boundary so `foo/server` matches `ghcr.io/foo/server`
        AND `goauthentik/server` matches `ghcr.io/goauthentik/server`,
        but `foo/server` doesn't accidentally match `foo/server-extra`.

        Normalises both sides (strip whitespace, casefold) before
        comparison — Docker registries are case-insensitive per the
        OCI spec, and trailing-whitespace drift from YAML quoting /
        SPA-side string handling has historically caused false
        no-match outcomes."""
        a = (compose_repo or "").strip().casefold()
        b = (target or "").strip().casefold()
        if not a or not b:
            return False
        if a == b:
            return True
        if a.endswith("/" + b):
            return True
        if b.endswith("/" + a):
            return True
        return False

    def _split_repo_tag(expr: str) -> tuple[str, str]:
        """Split a literal `repo[:tag][@digest]` into (repo, tag).
        Strips any `@sha256:...` suffix. Returns ('', '') on parse
        failure so the caller can skip cleanly."""
        # Strip digest first
        if "@" in expr:
            expr = expr.split("@", 1)[0]
        # The tag is everything after the LAST `:` unless that colon
        # is inside a registry-port spec (heuristic: numeric port
        # immediately after the last colon AND another `/` follows
        # before the tag).
        last_colon = expr.rfind(":")
        last_slash = expr.rfind("/")
        if last_colon > last_slash:
            return expr[:last_colon], expr[last_colon + 1:]
        return expr, ""

    # Diagnostic capture — every _repo_matches call's input + outcome,
    # so the caller can log a per-comparison decision trail when the
    # outer replacement check finds nothing. Cleared every invocation
    # because the function captures these in its closure.
    match_trace: list[dict] = []

    def _literal_repl(m: "_re.Match[str]") -> str:
        indent = m.group("indent")
        quote = m.group("quote") or ""
        repo = m.group("repo")
        old_tag = m.group("tag") or ""
        full_match = m.group()
        repos_found.append(repo)
        if target_image_repo:
            matched = _repo_matches(repo, target_image_repo)
            match_trace.append({
                "src": "literal",
                "repo": repo,
                "repo_bytes": repo.encode().hex() if repo else "",
                "target": target_image_repo,
                "target_bytes": target_image_repo.encode().hex(),
                "matched": matched,
                "old_tag": old_tag,
            })
            if not matched:
                return full_match
        if old_tag == nt and "@sha256:" not in full_match:
            # Idempotent no-op — the line already carries the target
            # tag (caller short-circuits as "already at target" rather
            # than raising "no match"). Track separately so the empty-
            # replacements check at the caller can distinguish real
            # failures from idempotent re-runs.
            already_at_target.append(f"{repo}:{old_tag}")
            return full_match
        old_image = repo + (f":{old_tag}" if old_tag else "")
        new_image = f"{repo}:{nt}"
        replacements.append((old_image, new_image))
        return f"{indent}image: {quote}{new_image}{quote}"

    def _var_repl(m: "_re.Match[str]") -> str:
        """Handle image lines with ${VAR} references. We DON'T rewrite
        the compose line itself — `${VAR}` references continue to
        work post-update because we update the Env value instead.
        Tracks every (var_name, new_value) pair in env_updates."""
        full_match = m.group()
        expr = m.group("expr")
        if "$" not in expr:
            # Falls into literal regex's domain — skip.
            return full_match
        # Find every `${VAR}` / `$VAR` token in the expression and
        # try to resolve. The compose-var resolver handles defaults
        # (`${VAR:-x}`) and required (`${VAR:?err}`) shapes.
        resolved = _resolve_compose_var(expr, env_map_local)
        if resolved is None or not resolved:
            repos_found.append(expr)
            return full_match
        # Split resolved image into repo + old_tag
        repo, old_tag = _split_repo_tag(resolved)
        if not repo:
            repos_found.append(expr)
            return full_match
        repos_found.append(repo)
        if target_image_repo and not _repo_matches(repo, target_image_repo):
            return full_match
        if old_tag == nt and "@sha256:" not in resolved:
            # Idempotent no-op — see _literal_repl's same branch.
            already_at_target.append(f"{repo}:{old_tag}")
            return full_match
        # Strategy 1: when the entire image value comes from ONE env
        # var (most common — `image: ${AUTHENTIK_IMAGE}`), update that
        # var's value end-to-end.
        # Strategy 2: when the env var carries just the repo and the
        # tag is literal in the compose (`image: ${REPO}:2026.2.2`),
        # rewrite the compose line's tag and leave the env var alone.
        # Strategy 3: when tag itself is also var-driven
        # (`image: ${REPO}:${TAG}`), update the TAG var's value.
        bare_var_re = _re.compile(
            r"^\$\{(?P<braced>[A-Za-z_][A-Za-z0-9_]*)(?::?[-?][^}]*)?}$"
            r"|^\$(?P<bare>[A-Za-z_][A-Za-z0-9_]*)$"
        )
        whole_match = bare_var_re.match(expr)
        if whole_match:
            # Strategy 1 — the WHOLE expression is a single var ref.
            var_name = whole_match.group("braced") or whole_match.group("bare")
            new_value = f"{repo}:{nt}"
            env_updates[var_name] = new_value
            replacements.append((resolved, new_value))
            return full_match
        # Look for `${REPO_VAR}:${TAG_VAR}` shape.
        repo_tag_var_re = _re.compile(
            r"^\$\{(?P<repo_var>[A-Za-z_][A-Za-z0-9_]*)}:\$\{(?P<tag_var>[A-Za-z_][A-Za-z0-9_]*)}$"
        )
        rt_match = repo_tag_var_re.match(expr)
        if rt_match:
            tag_var = rt_match.group("tag_var")
            env_updates[tag_var] = nt
            replacements.append((resolved, f"{repo}:{nt}"))
            return full_match
        # Strategy 2 — `${REPO_VAR}:literal_tag` shape: rewrite the
        # compose line's tag literal.
        repo_var_literal_tag_re = _re.compile(
            r"^(?P<var_part>\$\{[A-Za-z_][A-Za-z0-9_]*}|\$[A-Za-z_][A-Za-z0-9_]*):(?P<lit_tag>[^@'\"\s]+)$"
        )
        rvlt_match = repo_var_literal_tag_re.match(expr)
        if rvlt_match:
            var_part = rvlt_match.group("var_part")
            new_expr = f"{var_part}:{nt}"
            quote = m.group("quote") or ""
            indent = m.group("indent")
            replacements.append((resolved, f"{repo}:{nt}"))
            return f"{indent}image: {quote}{new_expr}{quote}"
        # Fallback — un-handled compose-var shape (e.g. multiple
        # vars interleaved with literals beyond the patterns above).
        # Leave alone but log the resolved value into repos_found so
        # the operator sees a diagnostic.
        return full_match

    # Apply literal pattern first — its restrictive repo class
    # (excludes `$`, `{`, `}`) prevents it from accidentally chewing
    # var-bearing lines. The var pattern then picks up what was left.
    new_content = literal_pattern.sub(_literal_repl, content)
    new_content = var_pattern.sub(_var_repl, new_content)
    # Stash match_trace onto a function attribute so the caller can
    # read it for diagnostic logging without changing the public
    # return-tuple shape (callers in tests pin on the 5-tuple).
    _retag_compose_to_latest._last_match_trace = match_trace  # type: ignore[attr-defined]
    return new_content, replacements, repos_found, env_updates, already_at_target


def _rollout_wait_window() -> tuple[float, float]:
    """``(timeout, poll)`` for waiting on a Swarm rollout to settle.

    One window for every "did the swap actually come up?" wait — the stack
    update and the rollback to a local image ask the same question of the
    same Portainer, so one pair of knobs governs both. The fallback is the
    pair's defaults, for a corrupt setting.
    """
    try:
        return (float(_tuning_int(_Tunable.STACK_UPDATE_OBSERVE_TIMEOUT_SECONDS)),
                float(_tuning_int(_Tunable.STACK_UPDATE_OBSERVE_POLL_SECONDS)))
    except (KeyError, ValueError, TypeError):
        return 300.0, 15.0


async def _rollout_task_state(client: httpx.AsyncClient,
                              service_id: str) -> tuple[int, str]:
    """``(running, unplaceable)`` for one service mid-rollout.

    ``running`` counts tasks actually running — the replicas still serving,
    usually on the previous version. ``unplaceable`` is Swarm's reason when a
    task it wants to run is stuck in ``pending`` with nowhere to go ("no
    suitable node (…)"), else ''. That reason sits on the TASK, never on the
    service's UpdateStatus, which just says "update in progress" — so without
    this the wait sat out its whole timeout and then guessed. Best-effort:
    a failed read answers (-1, '') and the wait carries on as before.
    """
    filters = quote(json.dumps({"service": [service_id], "desired-state": ["running"]}))
    url = (f"{portainer.PORTAINER_URL}/api/endpoints/{portainer.PORTAINER_ENDPOINT_ID}"
           f"/docker/tasks?filters={filters}")
    try:
        r = await client.get(url, headers=portainer.headers())
        tasks = r.json() if r.status_code < 400 else None
    except (httpx.HTTPError, OSError, ValueError):
        tasks = None
    if not isinstance(tasks, list):
        return -1, ""
    running, unplaceable = 0, ""
    for t in tasks:
        status = (t or {}).get("Status") or {}
        state = str(status.get("State") or "").lower()
        err = str(status.get("Err") or "")
        if state == "running":
            running += 1
        elif state == "pending" and "no suitable node" in err.lower():
            unplaceable = err
    return running, unplaceable


def _unplaceable_message(service: str, err: str, running: int) -> str:
    """Say why Swarm can't place the new task, and what to change."""
    serving = (f" The {running} running replica(s) keep serving the previous version."
               if running > 0 else "")
    if "max replicas per node" in err.lower():
        return (f"Swarm can't place the new task for {service}: {err}. The service allows "
                f"one replica per node and updates start-first — the new task has to start "
                f"on a node BEFORE the old one there stops, which that limit forbids, so the "
                f"update can never proceed. Set `update_config.order: stop-first` (and "
                f"`rollback_config.order: stop-first`) in the stack, or drop "
                f"`max_replicas_per_node`, then redeploy.{serving}")
    return (f"Swarm can't place the new task for {service}: {err}. Check the service's "
            f"placement constraints and resource reservations against the nodes.{serving}")


# How Swarm says it stopped a rollout, and what to tell the operator.
_HALTED_ROLLOUT = {
    "paused": "Swarm paused the update after a task failed",
    "rollback_completed": "The new version failed and Swarm rolled back to the previous one",
    "rollback_paused": "The new version failed and Swarm could not finish rolling back",
}


def _docker_ts(value) -> float:
    """Epoch seconds of a Docker timestamp; 0.0 when absent or unreadable."""
    try:
        return datetime.fromisoformat(str(value)[:19] + "+00:00").timestamp()
    except ValueError:
        return 0.0


async def _await_stack_convergence(
    client: httpx.AsyncClient, stack: dict, op: "Operation",
) -> Optional[str]:
    """Block until every Swarm service in this stack's namespace has
    finished rolling out the new image, OR until the timeout fires.

    Why: Portainer's ``PUT /api/stacks/{id}?Prune+PullImage`` accepts
    the request in ~5s and returns 200, but the actual pull + recreate
    runs asynchronously on the docker daemon (often 30-60s+ for real
    image changes). Pre-fix ``do_update_stack`` called ``op.done()``
    immediately after the PUT — the SPA's busy-state cleared while the
    daemon was still rolling, operator's button reverted to "Update"
    before the work was actually done.

    Convergence signal: for every service whose
    ``com.docker.stack.namespace`` label matches this stack's name,
    check ``UpdateStatus.State``. While ANY shows ``"updating"`` (or a
    rollback under way), keep polling; one that Swarm paused or rolled back
    during this op is a failure at once. Two consecutive clean polls debounce against the brief gap
    between services in a multi-service stack rolling one at a time.

    Polling cadence + timeout are operator-tunable via
    ``tuning_stack_update_observe_poll_seconds`` (default 15s, range
    5..120) and ``tuning_stack_update_observe_timeout_seconds``
    (default 300s, range 30..1800).

    Returns None when the stack settled (or has no Swarm services to wait
    on), and otherwise a message naming what never finished — the caller
    turns that into a FAILED op. It used to warn and let the op succeed,
    which is how a service stayed down behind a green "updated": Portainer
    accepting the request says nothing about whether the new tasks started.
    """
    stack_name = (stack or {}).get("Name") or ""
    if not stack_name:
        op.log("Convergence wait: stack name missing — skipping poll", "warning")
        return None
    timeout_s, poll_s = _rollout_wait_window()
    eid = portainer.PORTAINER_ENDPOINT_ID
    services_url = f"{portainer.PORTAINER_URL}/api/endpoints/{eid}/docker/services"
    deadline = time.time() + timeout_s
    clean_polls = 0
    # What the most recent successful poll saw still rolling out. Stays
    # None if no poll ever got through, so the failure message can say
    # "couldn't tell" rather than blame a service it never saw.
    last_stuck: Optional[list[tuple[str, str]]] = None
    # Per stuck service: how many replicas were running at the last look, and
    # the unplaceable reason seen on the previous poll. The same reason on two
    # polls in a row fails the wait at once — one poll alone can be the
    # scheduler's brief gap while an old task releases its slot.
    running_by_svc: dict[str, int] = {}
    unplaceable_prev: dict[str, str] = {}
    seen_updating: set[str] = set()
    op.log(f"Waiting for stack convergence (timeout={timeout_s:g}s, poll={poll_s:g}s)…")
    op.set_phase("waiting", stack_name)
    while time.time() < deadline:
        try:
            r = await client.get(services_url, headers=portainer.headers())
            if r.status_code >= 400:
                op.log(
                    f"Convergence poll: HTTP {r.status_code} listing services — "
                    f"falling back to time-only wait", "warning",
                )
                await asyncio.sleep(poll_s)
                continue
            services = r.json() or []
        except (httpx.HTTPError, OSError, ValueError) as e:
            op.log(f"Convergence poll: {type(e).__name__}: {e}", "warning")
            await asyncio.sleep(poll_s)
            continue
        any_updating = False
        in_stack_count = 0
        # Collect stuck-updating services for the WARN log line so
        # operators can see WHICH service is still mid-rollout +
        # Swarm's own status message (e.g. "task xxx failed to
        # start", "image pull from registry failed"). Pre-fix the
        # log only said "Waiting for stack convergence" with no
        # service-level detail; reading Admin → Logs was guesswork.
        stuck_services: list[tuple[str, str]] = []
        for svc in services:
            if not isinstance(svc, dict):
                continue
            spec = svc.get("Spec") or {}
            labels = spec.get("Labels") or {}
            ns = labels.get("com.docker.stack.namespace") or ""
            if ns != stack_name:
                continue
            in_stack_count += 1
            us = svc.get("UpdateStatus") or {}
            state = (us.get("State") or "").strip().lower()
            svc_name = (spec.get("Name") or "").strip()
            svc_msg = (us.get("Message") or "").strip()
            if state in _HALTED_ROLLOUT and (
                svc_name in seen_updating or _docker_ts(us.get("StartedAt")) >= op.started - 30
            ):
                # Swarm gave up on THIS update. An older "paused" that the
                # redeploy didn't touch is not this op's failure.
                running, _ = await _rollout_task_state(client, str(svc.get("ID") or ""))
                counts = {svc_name: running} if running >= 0 else {}
                return (f"{_HALTED_ROLLOUT[state]}: {svc_name}" + (f" ({svc_msg[:200]})" if svc_msg else "")
                        + (f". {_serving_note([(svc_name, svc_msg)], counts)}" if state == "paused" else "."))
            if state in ("updating", "rollback_started"):
                any_updating = True
                seen_updating.add(svc_name)
                if svc_name:
                    stuck_services.append((svc_name, svc_msg))
                    if svc.get("ID"):
                        running, unplaceable = await _rollout_task_state(client, str(svc["ID"]))
                        if running >= 0:
                            running_by_svc[svc_name] = running
                        if unplaceable and unplaceable_prev.get(svc_name) == unplaceable:
                            return _unplaceable_message(svc_name, unplaceable, running)
                        unplaceable_prev[svc_name] = unplaceable
        if in_stack_count == 0:
            # Stack has no Swarm services (compose-only stack, or
            # external/stopped stack). Nothing to wait for —
            # Portainer's PUT-side work is the entire op.
            op.log("Convergence: no Swarm services in stack namespace — done")
            return None
        last_stuck = stuck_services
        if any_updating:
            clean_polls = 0
            # Surface the stuck services + Swarm's per-service status
            # message so operators reading Admin → Logs see WHICH
            # service is still rolling and WHY (when Swarm bothers to
            # populate the Message field). Capped at first 3 to
            # avoid log-line bloat on big stacks; the count is
            # included so operators know there are more.
            preview = stuck_services[:3]
            extra = len(stuck_services) - len(preview)
            preview_str = "; ".join(
                f"{name}" + (f" ({msg[:80]})" if msg else "")
                for name, msg in preview
            )
            tail = f" (+{extra} more)" if extra > 0 else ""
            op.log(
                f"Convergence poll: {len(stuck_services)} service(s) "
                f"still updating: {preview_str}{tail}",
                "warning",
            )
            await asyncio.sleep(poll_s)
            continue
        clean_polls += 1
        if clean_polls >= 2:
            op.log(f"Stack converged ({in_stack_count} service(s) idle)", "success")
            return None
        await asyncio.sleep(poll_s)
    if last_stuck is None:
        return (f"Couldn't confirm the rollout finished — Portainer's service list "
                f"never answered within {timeout_s:g}s. Check the stack before "
                f"relying on it.")
    if not last_stuck:
        # Timed out between two clean polls — nothing was seen stuck.
        return None
    names = "; ".join(f"{n}" + (f" ({m[:120]})" if m else "") for n, m in last_stuck[:3])
    more = f" (+{len(last_stuck) - 3} more)" if len(last_stuck) > 3 else ""
    return (f"Rollout didn't finish within {timeout_s:g}s — still updating: {names}{more}. "
            f"{_serving_note(last_stuck, running_by_svc)} Check it with "
            f"`docker service ps <name>`.")


def _serving_note(stuck: list[tuple[str, str]], running_by_svc: dict[str, int]) -> str:
    """Whether the stuck services are still up — from what was SEEN, not
    guessed. Saying "may be down" while every old replica is serving sent
    the operator looking for an outage that wasn't there."""
    counts = [running_by_svc.get(n) for n, _ in stuck]
    if counts and all(c is not None and c > 0 for c in counts):
        return "Its running replicas are still serving the previous version."
    if counts and all(c == 0 for c in counts):
        return "No replica is running — the service is down."
    return "The new task never started, so the service may be down."


# noinspection DuplicatedCode
async def do_update_stack(
    op: Operation,
    stack_id: int,
    *,
    retag_to_latest: bool = False,
    target_image_repo: Optional[str] = None,
    new_tag: str = "latest",
) -> None:
    """Pull-and-recreate the named Swarm stack via Portainer's
    ``Prune + PullImage`` stack-update endpoint. Optionally retags
    every (or one specific) ``image:`` line in the compose file to
    ``new_tag`` first — used by the operator-flow "switch this stack
    to :latest" button. Logs progress to the in-memory Operation;
    fires a notification on completion + the cache invalidation
    after persist_history."""
    try:
        portainer.ensure_reachable()
        op.log(f"Starting stack update (id={stack_id}, retag={retag_to_latest}"
               + (f", new_tag={new_tag!r}" if retag_to_latest else "")
               + ")")
        async with portainer.write_client(timeout=_portainer_op_timeout("long")) as client:
            stack = await portainer.pg(client, f"/api/stacks/{stack_id}")
            op.log(f"Resolved stack: {stack['Name']}")
            try:
                file_data = await portainer.pg(client, f"/api/stacks/{stack_id}/file")
            except httpx.HTTPError as e:
                raise RuntimeError(f"Can't fetch compose file (external stack?): {e}")
            op.log("Fetched compose file from Portainer")
            content = file_data["StackFileContent"]
            # Build env_map from stack.Env so the retag matcher can
            # resolve `${VAR}` references in image lines (Authentik's
            # canonical compose uses `image: ${AUTHENTIK_IMAGE}`).
            stack_env: list = stack.get("Env") or []
            env_map: dict[str, str] = {}
            for ev in stack_env:
                if isinstance(ev, dict):
                    name = (ev.get("name") or "").strip()
                    val = ev.get("value") or ""
                    if name:
                        env_map[name] = str(val)
            if retag_to_latest:
                content, replacements, repos_found, env_updates, already_at_target = _retag_compose_to_latest(
                    content, target_image_repo, new_tag=new_tag, env_map=env_map,
                )
                if not replacements:
                    # Diagnostic: log the EXACT bytes of target +
                    # every captured repo so any invisible-mismatch
                    # cases (trailing whitespace, case drift, unicode
                    # lookalike) surface in the History op log rather
                    # than being silently rejected by _repo_matches.
                    op.log(
                        f"Retag matcher diagnostic — target_image_repo={target_image_repo!r}, "
                        f"target_bytes={(target_image_repo or '').encode().hex()}, "
                        f"repos_found={[repr(r) for r in repos_found]}, "
                        f"already_at_target={already_at_target}, "
                        f"env_updates={env_updates}",
                        "warning",
                    )
                    # Per-call decision trail — shows the actual
                    # _repo_matches outcome for every line the regex
                    # captured, with both sides as utf-8 hex so any
                    # invisible-byte drift (NBSP, ZWSP, BOM, unicode
                    # lookalikes) jumps out at the operator.
                    trace = getattr(_retag_compose_to_latest, "_last_match_trace", [])
                    for i, t in enumerate(trace):
                        op.log(
                            f"Retag trace[{i}] src={t.get('src')} matched={t.get('matched')} "
                            f"repo={t.get('repo')!r} repo_bytes={t.get('repo_bytes')} "
                            f"target_bytes={t.get('target_bytes')} old_tag={t.get('old_tag')!r}",
                            "warning",
                        )
                    # Idempotent success path — the compose ALREADY
                    # tags the target image at the requested version.
                    # Log + skip the Portainer PUT (which would still
                    # be a Prune+PullImage cycle the operator didn't
                    # ask for). The op stamps `success` outside this
                    # block so the SPA shows a green tick + the History
                    # row carries the "already at :<tag>" note.
                    if already_at_target:
                        for ai in already_at_target:
                            op.log(f"Already at target: {ai} — no change needed")
                        op.log(
                            f"Retag to :{new_tag} skipped — every matching "
                            f"image already at this tag ({len(already_at_target)} line(s))"
                        )
                        op.done("success")
                        await notify(
                            f"Stack '{stack['Name']}' already at :{new_tag}",
                            "",
                            event="stack_update_success",
                            actor_username=op.actor,
                            target_kind="stack", target_id=str(stack_id),
                        )
                        return
                    # Surface the actual repos we DID find so the
                    # operator can spot a registry-path mismatch
                    # (e.g. compose uses `authentik/server` while the
                    # target filter expects `ghcr.io/goauthentik/server`).
                    # The matcher is suffix-tolerant — when this error
                    # still fires, the compose's repo path doesn't
                    # share even a tail-segment with the target.
                    found_msg = (
                        f"; compose contains image lines for: {', '.join(repos_found) or '(none)'}"
                        if repos_found else "; compose has no image: lines at all"
                    )
                    raise RuntimeError(
                        f"Retag to :{new_tag} requested but no image: lines matched"
                        + (f" (repo filter: {target_image_repo}" if target_image_repo else "")
                        + (")" if target_image_repo else "")
                        + found_msg
                    )
                for old, new in replacements:
                    op.log(f"Retagged {old} → {new}")
                # Apply env-var updates returned by the matcher in
                # place on the stack's Env array. The compose body's
                # `${VAR}` reference stays as-is — the value the
                # variable resolves to is what we're changing.
                if env_updates:
                    for ev in stack_env:
                        if not isinstance(ev, dict):
                            continue
                        name = (ev.get("name") or "").strip()
                        if name in env_updates:
                            old_val = ev.get("value") or ""
                            ev["value"] = env_updates[name]
                            op.log(f"Updated stack env {name}: {old_val} → {ev['value']}")
            # Fetch every image onto the node(s) its tasks run on BEFORE the
            # redeploy. Swarm stops the old task first and pulls afterwards,
            # so without this the whole download is an outage — a slow pull
            # once kept a working service down for 25+ minutes. By the time
            # Portainer's own pull runs below, the image is already local and
            # the swap is an ordinary restart. A timeout or failure raises
            # here, before anything is stopped.
            _image_map = ({old: new for old, new in replacements}
                          if retag_to_latest else {})
            _targets = await image_pull.stack_targets(client, op, stack["Name"], _image_map)
            await image_pull.ensure_images_on_nodes(client, op, _targets, strict=False)
            body = {
                "StackFileContent": content,
                "Env": stack_env,
                "Prune": True,
                "PullImage": True,
            }
            op.log("Calling Portainer: Prune=true, PullImage=true")
            op.set_phase("swapping", stack["Name"])
            r = await client.put(
                f"{portainer.PORTAINER_URL}/api/stacks/{stack_id}"
                f"?endpointId={portainer.PORTAINER_ENDPOINT_ID}",
                json=body, headers=portainer.headers(),
            )
            if r.status_code >= 400:
                raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
            op.log(f"Portainer accepted update (HTTP {r.status_code})", "success")
            # Portainer's PUT returns "accepted" in ~5s but the actual
            # `Prune + PullImage` runs ASYNC on the docker daemon (often
            # 30-60s+). Without the poll below the op marks "done" while
            # the daemon is still rolling — operator's SPA button reverts
            # to "Update" while the stack is still mid-rollout. Wait for
            # convergence by polling Swarm-service UpdateStatus on every
            # service in this stack's namespace.
            stalled = await _await_stack_convergence(client, stack, op)
            if stalled:
                # Portainer accepted the redeploy, but the rollout didn't
                # finish. Reporting that as success is how a service stayed
                # down unnoticed: the op said "updated", no failure alert
                # fired, and the operator found out from the app going quiet.
                raise RuntimeError(stalled)
        op.done("success")
        await notify(
            f"✅ Stack updated: {op.target_name}",
            f"Duration: {format_duration(op.to_dict()['duration'])}", "success",
            event="stack_update_success", actor_username=op.actor,
            target_kind="stack", target_id=str(op.target_id),
        )
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001
        op.log(str(e), "error")
        op.done("error", str(e))
        await notify(f"❌ Stack update failed: {op.target_name}", str(e)[:500], "error",
                     event="stack_update_failure", actor_username=op.actor,
                     target_kind="stack", target_id=str(op.target_id))
    finally:
        await run_write(persist_history, op)
        gather.invalidate_cache()


async def do_host_update(
    op: Operation,
    host_id: str,
    hosts_config: list,
    *,
    firmware: bool = False,
    reboot: bool = False,
) -> None:
    """Run the OS package-update script on ``host_id`` over SSH as a background
    Operation, then optionally reboot. Long-running (minutes) — spawned via
    ``bg.add_task`` (web) or ``_spawn_background_task`` (Telegram) so nothing
    blocks a request. Logs the update transcript tail to the Operation and
    fires a ``host_update_success`` / ``host_update_failure`` notification on
    completion so the operator learns the outcome without watching. The
    Operation IS the audit (persist_history writes the ``host_update`` row) —
    there is no separate audit helper."""
    from logic import ssh as _ssh  # noqa: PLC0415
    from logic.tuning import tuning_int, Tunable  # noqa: PLC0415
    label = op.target_name or host_id
    try:
        op.log(f"Starting OS update on {label}"
               + (" (+firmware)" if firmware else "")
               + (" (+reboot)" if reboot else ""))
        timeout = float(tuning_int(Tunable.SSH_UPDATE_TIMEOUT_SECONDS))
        result = await _ssh.update_host(
            host_id, hosts_config, firmware=firmware, reboot=reboot, timeout=timeout,
        )
        # Transcript tail — last 40 lines is plenty to see what happened without
        # bloating the op-event log with a full apt run.
        out = str(result.get("output") or "").strip()
        if out:
            for line in out.splitlines()[-40:]:
                op.log(line)
        if result.get("ok"):
            detail = f"Duration: {format_duration(op.to_dict()['duration'])}"
            if reboot:
                detail += ("; reboot dispatched" if result.get("rebooted")
                           else f"; reboot FAILED: {result.get('reboot_error') or 'unknown'}")
            op.log("Host update complete", "success")
            op.done("success")
            await notify(
                f"✅ Host update complete: {label}", detail, "success",
                event="host_update_success", actor_username=op.actor,
                target_kind="host", target_id=str(host_id),
            )
        else:
            err = result.get("error") or "update did not complete"
            op.log(err, "error")
            op.done("error", err)
            await notify(
                f"❌ Host update failed: {label}", str(err)[:500], "error",
                event="host_update_failure", actor_username=op.actor,
                target_kind="host", target_id=str(host_id),
            )
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001
        op.log(str(e), "error")
        op.done("error", str(e))
        await notify(
            f"❌ Host update failed: {label}", str(e)[:500], "error",
            event="host_update_failure", actor_username=op.actor,
            target_kind="host", target_id=str(host_id),
        )
    finally:
        await run_write(persist_history, op)


# noinspection DuplicatedCode
async def do_reboot_host(
    op: Operation,
    host_id: str,
    hosts_config: list,
    *,
    timeout: float = 15.0,
) -> None:
    """Reboot a host over SSH as a background Operation.

    Backgrounded for the same reason as :func:`do_interface_bounce`: the SSH
    exchange with network gear runs to a ~25s budget (shell mode waits for the
    device to answer its confirmation prompts and drop the session), and a
    request blocked that long behind a reverse proxy comes back to the browser
    as an HTTP 502 even when the reboot itself was fine.

    The device transcript is logged INTO the Operation rather than returned in
    the response, so "what the switch actually said" stays visible — live in
    the running-ops panel, and afterwards on the history row. The Operation IS
    the audit here, so this deliberately does NOT also call
    :func:`logic.ssh.write_reboot_audit` (that stays for the Telegram path,
    which has no Operation): one reboot must not land two history rows.
    """
    from logic import ssh as _ssh  # noqa: PLC0415
    label = op.target_name or host_id
    try:
        result = await _ssh.reboot_host(host_id, hosts_config, timeout=timeout)
        cmd = result.get("command") or ""
        if cmd:
            op.log(f"Reboot command: {cmd}")
        tail = str(result.get("transcript") or result.get("stdout") or "").strip()
        if tail:
            for ln in tail.splitlines()[-25:]:
                op.log(ln)
        if result.get("ok"):
            op.log(f"Reboot command accepted by {label}", "success")
            op.done("success")
            await notify(
                f"\U0001F501 Reboot sent: {label}",
                f"The reboot command was accepted by {label}.", "success",
                event="host_reboot_success", actor_username=op.actor,
                target_kind="host", target_id=str(host_id),
            )
        else:
            err = result.get("error") or "reboot command did not fire"
            op.log(err, "error")
            op.done("error", err)
            await notify(
                f"❌ Reboot failed: {label}", str(err)[:500], "error",
                event="host_reboot_failure", actor_username=op.actor,
                target_kind="host", target_id=str(host_id),
            )
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001
        err = f"{type(e).__name__}: {e}"
        op.log(err, "error")
        op.done("error", err)
        await notify(
            f"❌ Reboot failed: {label}", err[:500], "error",
            event="host_reboot_failure", actor_username=op.actor,
            target_kind="host", target_id=str(host_id),
        )


# noinspection DuplicatedCode
async def do_interface_bounce(
    op: Operation,
    host_id: str,
    interface: str,
    hosts_config: list,
    *,
    down_seconds: float = 30.0,
) -> None:
    """Bounce a switch port (shut → hold → no shut) as a background Operation.

    Backgrounded because the port is deliberately held down for the configured
    window — a caller that waited would just be blocked on a sleep. The outcome
    arrives as a notification + a ``interface_bounce`` history row. The
    Operation IS the audit; there is no separate audit helper."""
    from logic import ssh as _ssh  # noqa: PLC0415
    label = op.target_name or host_id
    try:
        op.log(f"Bouncing {interface} on {label} — down {down_seconds:.0f}s")
        result = await _ssh.bounce_interface(
            host_id, interface, hosts_config, down_seconds=down_seconds,
        )
        fs = result.get("failsafe") or {}
        if fs.get("enabled"):
            op.log(f"Failsafe: armed={fs.get('armed')} cancelled={fs.get('cancelled')} "
                   f"({fs.get('minutes')} min)")
        tail = str(result.get("transcript") or "").strip()
        if tail:
            for ln in tail.splitlines()[-25:]:
                op.log(ln)
        if result.get("ok"):
            detail = (f"{result.get('interface')} on {label} was held down "
                      f"{down_seconds:.0f}s and is back up.")
            op.log("Interface bounce complete", "success")
            op.done("success")
            await notify(
                f"🔌 Interface bounced: {label}", detail, "success",
                event="interface_bounce_success", actor_username=op.actor,
                target_kind="host", target_id=str(host_id),
            )
        else:
            err = result.get("error") or "bounce did not complete"
            op.log(err, "error")
            op.done("error", err)
            await notify(
                f"❌ Interface bounce failed: {label}", str(err)[:500], "error",
                event="interface_bounce_failure", actor_username=op.actor,
                target_kind="host", target_id=str(host_id),
            )
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001
        op.log(str(e), "error")
        op.done("error", str(e))
        await notify(
            f"❌ Interface bounce failed: {label}", str(e)[:500], "error",
            event="interface_bounce_failure", actor_username=op.actor,
            target_kind="host", target_id=str(host_id),
        )
    finally:
        await run_write(persist_history, op)


async def do_update_stack_direct(op: Operation, node_id: str, project: str) -> None:
    """Pull + recreate a ``docker compose`` project on a direct-Docker
    (Portainer-less) node over SSH — runs ``docker compose -p <project> -f
    <path> pull && … up -d --remove-orphans`` on the node. The compose-file path
    comes from the node's recorded ``compose_projects`` config (a raw daemon
    stores no compose file, so OmniGrid can't synthesize it — the operator
    records which file backs which project). Fires the same
    stack_update_success / _failure notifications as the Portainer path."""
    try:
        node = _docker_node_by_id(node_id)
        if node is None:
            raise RuntimeError(f"unknown Docker node {node_id!r}")
        from logic import docker_direct as _dd  # noqa: PLC0415
        if _dd.node_transport(node) == "tls":
            raise RuntimeError(
                "compose-level update needs SSH transport (it runs `docker "
                "compose` on the node); this node uses TCP+TLS, which has no "
                "shell channel — update each container individually instead")
        path = (gather.docker_node_compose_paths(node) or {}).get(project or "")
        if not path:
            raise RuntimeError(
                f"no compose-file path recorded for project {project!r} on this "
                f"node — set it in Admin → Docker Nodes")
        import shlex  # noqa: PLC0415
        proj_q, path_q = shlex.quote(project), shlex.quote(path)
        cmd = (f"docker compose -p {proj_q} -f {path_q} pull && "
               f"docker compose -p {proj_q} -f {path_q} up -d --remove-orphans")
        label = node.get("label") or node.get("id")
        op.log(f"[direct] Updating compose project {project!r} on '{label}' over SSH: "
               f"docker compose -f {path} pull && up -d")
        from logic import docker_direct  # noqa: PLC0415
        async with docker_direct.connect(node, timeout=_portainer_op_timeout("long")) as cli:
            code, out, err = await cli.exec_command(cmd)
        # Keep the tail of the compose output in the op log (operator-visible
        # progress); cap so a huge pull log doesn't bloat the history row.
        tail = (out or "").strip()[-1500:]
        if err and err.strip():
            tail = (tail + "\n[stderr] " + err.strip()[-1500:]).strip()
        op.log(tail or "(no output)")
        if code != 0:
            raise RuntimeError(
                f"docker compose exited {code}: {(err or out or '').strip()[-300:]}")
        op.log("Compose project updated", "success")
        op.done("success")
        await notify(
            f"✅ Stack updated: {op.target_name}",
            f"Duration: {format_duration(op.to_dict()['duration'])}", "success",
            event="stack_update_success", actor_username=op.actor,
            target_kind="stack", target_id=str(op.target_id),
        )
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001
        op.log(str(e), "error")
        op.done("error", str(e))
        await notify(f"❌ Stack update failed: {op.target_name}", str(e)[:500], "error",
                     event="stack_update_failure", actor_username=op.actor,
                     target_kind="stack", target_id=str(op.target_id))
    finally:
        await run_write(persist_history, op)
        gather.invalidate_cache()


def _is_portainer_self_container(image_ref: str, target_name: str) -> bool:
    """True when the container being updated IS the Portainer instance OmniGrid
    manages the fleet THROUGH — matched by its image repo
    (``portainer/portainer-ce`` / ``-ee`` / bare ``portainer/portainer``; NOT
    ``portainer/agent``, which is a worker sidecar, not the API host). Falls
    back to the container NAME only when the image ref is unknown. Recreating
    THIS container via Portainer's own API tears down that API mid-operation
    (the reverse proxy then returns 502), so the update op needs the
    self-restart success heuristic instead of a hard red failure."""
    ref = (image_ref or "").lower()
    if "portainer/portainer" in ref:
        return True
    if ref:
        # Known image that isn't the Portainer server (incl. portainer/agent).
        return False
    name = (target_name or "").strip().lower()
    return name == "portainer"


def _looks_like_gateway_drop(err: str) -> bool:
    """True when a Portainer-op error reads as 'the API went away mid-call' — a
    502 / 503 / 504 gateway response (the reverse proxy had no backend to reach)
    OR a connection-level drop (Portainer restarted under us). Used to recognise
    the EXPECTED fallout of Portainer recreating itself, distinct from a real
    update failure."""
    e = (err or "").lower()
    if any(s in e for s in ("http 502", "http 503", "http 504", "bad gateway",
                            "gateway time", "service unavailable")):
        return True
    return any(s in e for s in (
        "connecterror", "connecttimeout", "readerror", "readtimeout",
        "remoteprotocolerror", "connectionerror", "connection reset",
        "connection closed", "server disconnected", "connection aborted"))


async def do_update_container(op: Operation, container_id: str) -> None:
    """Recreate one standalone container via Portainer's
    ``/containers/{id}/recreate?PullImage=true`` endpoint. Resolves
    the target's Swarm node from the gather cache and threads
    `X-PortainerAgent-Target` so worker-node containers route
    correctly. Logs to the Operation, notifies on completion,
    invalidates the gather cache in the finally block.

    Fallback path — when Portainer's `/recreate` endpoint refuses the
    request (any 4xx/5xx response or network error), automatically
    falls through to the manual inspect → pull → stop → remove →
    create → start flow via :func:`_recreate_container_in_place`.
    Portainer's recreate endpoint is unreliable for containers it
    didn't itself deploy (Komodo-managed, raw `docker run`, external
    compose stacks): operator reported the SPA's bulk-update + the
    Telegram `/update all` both silently fail for those containers
    even though their image manifests have updates available. The
    fallback is the same recreate primitive the operator-confirmed
    `do_retag_container_to_latest` uses, just without the retag
    step — so volumes / networks / env / config survive the same way
    Portainer's own recreate would have preserved them.
    """
    try:
        _dnode = _docker_node_for(container_id)
        if _dnode is not None:
            # Direct-Docker (Portainer-less) container — recreate over SSH with
            # the manual inspect → pull → stop → remove → create → start
            # sequence (there is no Portainer /recreate endpoint here).
            await _recreate_container_direct(op, container_id, _dnode)
            op.log("Container recreated (direct)", "success")
            op.done("success")
            await notify(f"✅ Container updated: {op.target_name}", "", "success",
                         event="container_update_success", actor_username=op.actor,
                         target_kind="container", target_id=str(op.target_id))
            return
        # Portainer-backed container — fast-fail if Portainer is unreachable
        # (a direct-Docker container returned above and is unaffected).
        portainer.ensure_reachable()
        node = portainer.node_for_container(gather.get_cache(), container_id)
        op.log("Recreating container with PullImage=true"
               + (f" on node '{node}'" if node else ""))
        # Capture the pre-recreate image digest so we can detect the
        # "Portainer /recreate returned 200 but did NOTHING" failure
        # mode — operator-flagged for external (Komodo / raw-`docker run`)
        # containers where Portainer's /recreate endpoint accepts the
        # request, returns 200, but no actual pull+recreate happens.
        # Pre-fix the op landed as `success` with no indication the
        # container was unchanged. Post-fix: if the local digest is
        # identical after the /recreate call, fall through to the
        # manual recreate path the same way a 4xx/5xx response does.
        pre_digest: Optional[str] = None
        # Image REF (e.g. "portainer/portainer-ce:lts") — distinct from the
        # Image ID digest above. Used to detect a Portainer self-update so the
        # expected API-drop 502 doesn't read as a failure.
        container_image_ref: str = ""
        async with portainer.write_client(timeout=_portainer_op_timeout("short")) as _digest_client:
            try:
                _r = await _digest_client.get(
                    f"{portainer.PORTAINER_URL}/api/endpoints/"
                    f"{portainer.PORTAINER_ENDPOINT_ID}"
                    f"/docker/containers/{container_id}/json",
                    headers=portainer.headers(agent_target=node),
                )
                if _r.status_code == 200:
                    _j = _r.json() or {}
                    pre_digest = (_j.get("Image") or "").strip() or None
                    container_image_ref = ((_j.get("Config") or {}).get("Image") or "").strip()
                    op.log(f"Pre-recreate container image-id: {pre_digest[:19] + '…' if pre_digest else '(unknown)'}")
                else:
                    op.log(f"Pre-recreate inspect returned HTTP {_r.status_code} — digest comparison disabled", "warning")
            except (httpx.HTTPError, OSError) as _e:
                op.log(f"Pre-recreate inspect failed ({type(_e).__name__}: {_e}) — digest comparison disabled", "warning")
        # Portainer self-update guard: this container hosts the API OmniGrid
        # manages the fleet THROUGH, so recreating it tears down the connection
        # (the reverse proxy then returns 502). Flag it so that expected drop is
        # read as "Portainer is restarting" success rather than a hard failure.
        is_portainer_self = _is_portainer_self_container(container_image_ref, op.target_name)
        if is_portainer_self:
            op.log(
                "Heads up: this is the Portainer container OmniGrid manages the "
                "fleet through. Recreating it restarts the API mid-operation, so a "
                "502 / dropped connection here is EXPECTED — not a failure.",
                "warning",
            )
        # Fetch the image onto the container's node before Portainer's
        # /recreate stops anything. Whether /recreate itself pulls before or
        # after stopping is Portainer's internal business; doing it here makes
        # the order ours. Non-strict: /recreate may carry registry credentials
        # this step lacks, so an auth refusal warns and carries on.
        if container_image_ref:
            async with portainer.write_client(timeout=_portainer_op_timeout("long")) as _pull_client:
                await image_pull.ensure_images_on_nodes(
                    _pull_client, op, [(node or "", container_image_ref)], strict=False)
        else:
            op.log("Image ref unknown (inspect failed) — can't fetch it ahead of time; "
                   "Portainer's recreate will pull it itself", "warning")
        recreate_endpoint_error: Optional[str] = None
        recreate_response_full: str = ""
        # The container ID the FALLBACK should inspect. Defaults to the
        # original `container_id`; reassigned to the new ID once we parse
        # the /recreate response body. When Portainer's /recreate spawns
        # a fresh container, the OLD `container_id` is reaped — the
        # manual-fallback inspect MUST point at the live new container
        # OR it will 404 and abort before pulling the fresh image.
        new_container_id: str = container_id
        op.set_phase("swapping", op.target_name)
        async with portainer.write_client(timeout=_portainer_op_timeout("long")) as client:
            try:
                # `json={}` is REQUIRED — Portainer's recreate endpoint
                # rejects an empty request body with
                # `HTTP 400 {"message":"Invalid request payload","details":"EOF"}`
                # on newer versions. The body is otherwise unused (the
                # `?PullImage=true` query param drives the actual recreate
                # behaviour); it just needs to be valid JSON so the
                # backend's body-parser doesn't EOF before reading
                # anything. Operator-flagged 2026-05-10 against Portainer
                # CE recent.
                r = await client.post(
                    f"{portainer.PORTAINER_URL}/api/docker/{portainer.PORTAINER_ENDPOINT_ID}"
                    f"/containers/{container_id}/recreate?PullImage=true",
                    headers=portainer.headers(agent_target=node),
                    json={},
                )
                # Keep the FULL response text for downstream JSON parsing
                # (the new container ID lives in `Id` — Docker inspect JSON
                # is typically multi-KB, so a pre-parse truncation would
                # chop the body mid-string and json.loads would raise). The
                # 500-char copy is only for the operator-facing log lines.
                recreate_response_full = r.text or ""
                # Three log-line audiences: the in-handler clip (500
                # chars — generous so the body survives a follow-up
                # error-branch re-clip), the HTTP-error detail
                # (300 chars), the success-log preview (200 chars).
                # Centralised via `_truncate_for_log` so the convention
                # stays consistent + new log lines pick up the same
                # ellipsis-on-truncation marker.
                recreate_response_body = _truncate_for_log(recreate_response_full, 500)
                if r.status_code >= 400:
                    recreate_endpoint_error = (
                        f"HTTP {r.status_code}: "
                        f"{_truncate_for_log(recreate_response_body, 300)}"
                    )
                else:
                    op.log(
                        f"Portainer /recreate accepted (HTTP {r.status_code}); "
                        f"response body: "
                        f"{_truncate_for_log(recreate_response_body) or '(empty)'}",
                        "success",
                    )
            except (httpx.HTTPError, OSError) as e:
                # Network-level failure talking to Portainer — also a
                # fallback trigger. The manual path opens its own
                # client so a flaky Portainer connection might recover
                # for the inspect+pull+create dance even if the
                # `/recreate` call itself dropped.
                recreate_endpoint_error = f"{type(e).__name__}: {e}"
        # Silent-recreate detection: Portainer /recreate has TWO failure
        # modes the operator hit in succession on external containers:
        #   (a) returns 200, container is unchanged (no new container ID).
        #   (b) returns 200, NEW container is created BUT the image was
        #       NOT pulled — `?PullImage=true` was silently ignored, so
        #       the new container runs the SAME image as the old one.
        # Both need to fall through to `_recreate_container_in_place`.
        # Detection: parse the NEW container ID from the /recreate
        # response body (when present), inspect IT instead of the old
        # ID (which Docker has already reaped), compare its `Image`
        # field to the pre-recreate digest. If unchanged → no-op.
        if recreate_endpoint_error is None and pre_digest:
            # Extract the new container ID from the response body. The
            # /recreate endpoint returns the full inspect JSON of the
            # new container; `Id` is the canonical sha256 of the new
            # container, which we need to inspect since the old `container_id`
            # is now 404. `new_container_id` is hoisted above so the
            # fallback path can also reach it.
            try:
                import json as _json_post
                # Parse the FULL body, not the 500-char log preview —
                # Docker inspect JSON is multi-KB and truncating before
                # parsing made json.loads raise on every successful
                # recreate, leaving `new_container_id` pointing at the
                # already-reaped old container so the inspect below 404'd.
                _resp_json = _json_post.loads(recreate_response_full) if recreate_response_full else None
                if isinstance(_resp_json, dict):
                    # Defensive: ``Id`` is spec'd as a string but guard
                    # against a future Portainer version returning a
                    # non-string (the outer except catches ValueError /
                    # TypeError, not AttributeError, so an unguarded
                    # ``.strip()`` would propagate past the handler).
                    _raw_id = _resp_json.get("Id")
                    if isinstance(_raw_id, str) and _raw_id.strip():
                        new_container_id = _raw_id.strip()
                    else:
                        new_container_id = container_id
            except (ValueError, TypeError) as _parse_err:
                op.log(
                    f"Failed to parse /recreate response body as JSON "
                    f"({type(_parse_err).__name__}); will inspect old container_id "
                    f"as a fallback and likely get 404",
                    "warning",
                )
            if new_container_id != container_id:
                op.log(f"Portainer /recreate spawned new container {new_container_id[:12]} (was {container_id[:12]})")
            async with portainer.write_client(timeout=_portainer_op_timeout("short")) as _post_client:
                try:
                    _r2 = await _post_client.get(
                        f"{portainer.PORTAINER_URL}/api/endpoints/"
                        f"{portainer.PORTAINER_ENDPOINT_ID}"
                        f"/docker/containers/{new_container_id}/json",
                        headers=portainer.headers(agent_target=node),
                    )
                    if _r2.status_code == 200:
                        post_digest = ((_r2.json() or {}).get("Image") or "").strip()
                        op.log(f"Post-recreate container image-id: {post_digest[:19] + '…' if post_digest else '(unknown)'}")
                        if post_digest and post_digest == pre_digest:
                            recreate_endpoint_error = (
                                f"Portainer /recreate spawned a new container ({new_container_id[:12]}) "
                                f"BUT the image-id is unchanged ({pre_digest[:19]}…) — `?PullImage=true` "
                                f"was silently ignored. Common for external / non-Portainer-deployed containers; "
                                f"the manual fallback path will force the pull"
                            )
                    elif _r2.status_code == 404:
                        # Both old AND new IDs 404 — recreate landed but the
                        # new container immediately exited / was removed.
                        # Can't verify the digest. Log it so the operator
                        # sees the path that ran; don't auto-fallback (the
                        # manual recreate would also fail to find a target).
                        op.log(
                            f"Post-recreate inspect 404 on new container {new_container_id[:12]} — "
                            f"can't verify image-id; the new container may have exited immediately. "
                            f"Check `docker ps -a` on the node",
                            "warning",
                        )
                    else:
                        op.log(f"Post-recreate inspect HTTP {_r2.status_code} — assuming success", "warning")
                except (httpx.HTTPError, OSError) as _e:
                    op.log(f"Post-recreate inspect failed ({type(_e).__name__}: {_e}) — assuming success", "warning")
        # Portainer self-update: the recreate dropped the API connection
        # (502 / connection reset). That's the EXPECTED fallout of Portainer
        # restarting itself to apply its own update — the update was almost
        # certainly applied; we just can't read the result through the API we no
        # longer have. Report success with a clear "verify it's back" message
        # instead of running the manual fallback (which would only hit another
        # 502 and surface a scary "inspect HTTP 502" failure).
        if recreate_endpoint_error and is_portainer_self and _looks_like_gateway_drop(recreate_endpoint_error):
            op.log(
                f"Portainer recreate dropped the connection ({recreate_endpoint_error}) — "
                "this is Portainer restarting itself to apply its own update, which is "
                "expected (OmniGrid manages the fleet THROUGH Portainer's API). The update "
                "was almost certainly applied; refresh OmniGrid in ~30s to confirm Portainer "
                "is back on the new image. To update Portainer WITHOUT this blip, manage its "
                "host as a direct-Docker node (Admin → Docker Nodes) or update it outside "
                "OmniGrid.",
                "success",
            )
            op.done("success")
            await notify(
                f"♻️ Portainer is restarting to apply its update — the API connection "
                f"dropped as expected; verify it comes back on the new version: {op.target_name}",
                "", "success",
                event="container_update_success", actor_username=op.actor,
                target_kind="container", target_id=str(op.target_id),
            )
            return
        if recreate_endpoint_error:
            # If Portainer's /recreate already spawned a fresh container
            # (no-op'd the pull but DID swap the container), the OLD
            # `container_id` is reaped — the fallback's inspect would
            # 404. Point it at the live new container so the manual
            # pull + recreate operates on the right target. When no new
            # ID was produced (Portainer returned an error before
            # spawning anything), `new_container_id` is still equal to
            # `container_id` and the fallback behaves as before.
            fallback_target = new_container_id if new_container_id != container_id else container_id
            op.log(
                f"Portainer /recreate refused or no-op'd ({recreate_endpoint_error}); "
                f"falling back to manual inspect + pull + stop + remove + "
                f"create + start"
                + (f" (against new container {fallback_target[:12]})"
                   if fallback_target != container_id else ""),
                "warning",
            )
            await _recreate_container_in_place(op, fallback_target)
            op.log("Container recreated (manual fallback)", "success")
        op.done("success")
        await notify(f"✅ Container updated: {op.target_name}", "", "success",
                     event="container_update_success", actor_username=op.actor,
                     target_kind="container", target_id=str(op.target_id))
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001
        await _notify_container_op_failure(op, e, kind_label="update")
    finally:
        await run_write(persist_history, op)
        gather.invalidate_cache()


# ----------------------------------------------------------------------------
# Shared container-write primitives — extracted to dedupe the inspect /
# capture-config / stop-remove-create-connect-start blocks that
# `_recreate_container_in_place` and `do_retag_container_to_latest` would
# otherwise duplicate. Each helper accepts an already-open
# `portainer.write_client(...)` so the outer Operation lifecycle (logging,
# `op.done`, `persist_history`, `notify`) stays with the caller. The
# `log_prefix` knob lets the manual-fallback path retain its `[fallback]`
# prefix on every log line — that's the only operator-visible difference
# between the two consumers' inline copies.
# ----------------------------------------------------------------------------
async def _inspect_container_or_raise(
    client: httpx.AsyncClient, node: Optional[str], container_id: str,
) -> dict:
    """GET the container inspect payload via Portainer. Returns the
    parsed JSON dict. Raises ``RuntimeError`` with a clipped body on
    any non-2xx. Extracted because both retag + recreate need an
    identical inspect step (URL + headers + status-check + parse)."""
    inspect_url = (
        f"{portainer.PORTAINER_URL}/api/endpoints/"
        f"{portainer.PORTAINER_ENDPOINT_ID}"
        f"/docker/containers/{container_id}/json"
    )
    r = await client.get(inspect_url, headers=portainer.headers(agent_target=node))
    if r.status_code >= 400:
        raise RuntimeError(f"inspect HTTP {r.status_code}: {r.text[:300]}")
    return r.json()


def _extract_container_create_inputs(
    inspect: dict, new_image_ref: str,
) -> tuple[dict, dict, dict, Optional[str], list, dict]:
    """Pull every field a `POST /containers/create` payload needs out
    of a Portainer inspect dict + the chosen new image ref. Returns
    ``(cfg, host_cfg, networks, first_network_name, extra_networks,
    networking_config)`` where:

    * ``cfg`` is a copy of the container's `Config` block with `Image`
      overridden to ``new_image_ref``.
    * ``host_cfg`` is a copy of `HostConfig` (verbatim).
    * ``networks`` is the full ``NetworkSettings.Networks`` dict.
    * ``first_network_name`` is the first network attached at create
      time (Docker only allows ONE on the create call; remaining
      networks are reconnected post-create via ``/networks/<id>/connect``).
    * ``extra_networks`` is the list of `(name, endpoint)` tuples that
      ``_stop_remove_create_connect_start`` will reconnect.
    * ``networking_config`` is the ready-to-POST `NetworkingConfig`
      block carrying just the first network's endpoint."""
    cfg = dict(inspect.get("Config") or {})
    host_cfg = dict(inspect.get("HostConfig") or {})
    net_settings = inspect.get("NetworkSettings") or {}
    networks = dict((net_settings.get("Networks") or {}))
    cfg["Image"] = new_image_ref

    first_network_name = next(iter(networks), None)
    extra_networks = list(networks.items())[1:] if first_network_name else []
    networking_config: dict = {}
    if first_network_name:
        first_endpoint = networks[first_network_name] or {}
        networking_config = {
            "EndpointsConfig": {
                first_network_name: first_endpoint,
            }
        }
    return cfg, host_cfg, networks, first_network_name, extra_networks, networking_config


async def _swap_container(
    call: Callable[..., Awaitable[tuple[int, Any, str]]], op: "Operation", *,
    container_id: str, old_name: str,
    cfg: dict, host_cfg: dict, networking_config: dict, extra_networks: list,
    log_prefix: str = "",
) -> str:
    """Replace a container with one built from ``cfg`` / ``host_cfg`` and
    return the new container's id.

    The old container is renamed and stopped, and removed only once the new
    one is running. If anything fails before that, the half-made one is
    deleted and the old one gets its name back and is started again, so a
    refused create no longer leaves nothing running.

    ``call(method, path, body)`` performs one Docker API request and returns
    ``(status, json, body snippet)``; it hides whether Portainer or a direct
    connection carries it. ``Hostname`` is left out of the create request
    because the old one is the old container's id.
    """
    pfx = log_prefix
    aside = f"{old_name}-old-{container_id[:12]}"
    op.set_phase("swapping", old_name)
    st, _j, snip = await call("POST", f"/containers/{container_id}/rename?name={quote(aside, safe='')}")
    # 404: already gone, so there is nothing to keep or put back.
    gone = st == 404
    if st >= 400 and not gone:
        raise RuntimeError(f"rename HTTP {st}: {snip[:300]}")
    new_id = ""
    try:
        if not gone:
            op.log(f"{pfx}Stopping old container…")
            st, _j, snip = await call("POST", f"/containers/{container_id}/stop?t=10")
            # 304 = already stopped.
            if st >= 400 and st != 404:
                raise RuntimeError(f"stop HTTP {st}: {snip[:300]}")
        op.log(f"{pfx}Creating new container '{old_name}'…")
        st, created, snip = await call(
            "POST", f"/containers/create?name={quote(old_name, safe='')}",
            {**{k: v for k, v in cfg.items() if k != "Hostname"},
             "HostConfig": host_cfg, "NetworkingConfig": networking_config})
        if st >= 400:
            raise RuntimeError(f"create HTTP {st}: {snip[:300]}")
        new_id = (created.get("Id") or "") if isinstance(created, dict) else ""
        if not new_id:
            raise RuntimeError("create returned no container Id")
        op.log(f"{pfx}Created {new_id[:12]}")
        for net_name, endpoint in extra_networks:
            st, _j, snip = await call(
                "POST", f"/networks/{quote(str(net_name), safe='')}/connect",
                {"Container": new_id, "EndpointConfig": endpoint or {}})
            if st >= 400:
                op.log(f"{pfx}warn: network connect '{net_name}' HTTP {st}: {snip[:200]}", "warning")
        op.log(f"{pfx}Starting new container…")
        st, _j, snip = await call("POST", f"/containers/{new_id}/start")
        if st >= 400:
            raise RuntimeError(f"start HTTP {st}: {snip[:300]}")
    except (Exception, asyncio.CancelledError):
        if not gone:
            await _put_container_back(call, op, container_id=container_id,
                                      old_name=old_name, new_id=new_id, log_prefix=pfx)
        raise
    if not gone:
        op.log(f"{pfx}Removing old container…")
        try:
            st, _j, snip = await call("DELETE", f"/containers/{container_id}?force=true&v=false")
        except Exception as e:  # noqa: BLE001 — the new container is already serving
            st, snip = 599, str(e)
        if st >= 400 and st != 404:
            op.log(f"{pfx}warn: the old container is still there as '{aside}' "
                   f"(HTTP {st}: {snip[:200]}); remove it by hand", "warning")
    return new_id


async def _put_container_back(
    call: Callable[..., Awaitable[tuple[int, Any, str]]], op: "Operation", *,
    container_id: str, old_name: str, new_id: str, log_prefix: str,
) -> None:
    """Undo a failed swap: drop the new container, restore and start the old.

    Never raises; the failure that led here is the one to report.
    """
    try:
        if not new_id:
            # A create whose answer never arrived may still have worked, and
            # what it made holds the name. It was never started, which tells
            # it apart from anything else that could be called this.
            st, found, _s = await call("GET", f"/containers/{quote(old_name, safe='')}/json")
            if st < 400 and isinstance(found, dict) and not (found.get("State") or {}).get("Running"):
                new_id = str(found.get("Id") or "")
        if new_id and new_id != container_id:
            await call("DELETE", f"/containers/{new_id}?force=true&v=false")
        named, _j, _s = await call("POST", f"/containers/{container_id}/rename?name={quote(old_name, safe='')}")
        st, _j, snip = await call("POST", f"/containers/{container_id}/start")
    except Exception as e:  # noqa: BLE001
        named, st, snip = 0, 599, str(e)
    if st >= 400:
        op.log(f"{log_prefix}The old container could not be started again "
               f"(HTTP {st}: {snip[:200]}). Start {container_id[:12]} by hand.", "error")
    elif named >= 400:
        op.log(f"{log_prefix}The old container is running again, but could not get its name back "
               f"(HTTP {named}). Rename {container_id[:12]} to '{old_name}' by hand.", "error")
    else:
        op.log(f"{log_prefix}The old container is running again under its own name", "warning")


async def _stop_remove_create_connect_start(
    client: httpx.AsyncClient, op: "Operation", *,
    node: Optional[str], container_id: str, old_name: str,
    cfg: dict, host_cfg: dict, networking_config: dict, extra_networks: list,
    log_prefix: str = "",
) -> str:
    """``_swap_container`` through Portainer, aimed at the container's node."""
    async def call(method: str, path: str, body: Optional[dict] = None) -> tuple[int, Any, str]:
        r = await client.request(
            method,
            f"{portainer.PORTAINER_URL}/api/endpoints/"
            f"{portainer.PORTAINER_ENDPOINT_ID}/docker{path}",
            headers=portainer.headers(agent_target=node), json=body)
        try:
            data = r.json()
        except ValueError:
            data = None
        return r.status_code, data, r.text[:300]

    return await _swap_container(
        call, op, container_id=container_id, old_name=old_name, cfg=cfg,
        host_cfg=host_cfg, networking_config=networking_config,
        extra_networks=extra_networks, log_prefix=log_prefix)


def _bump_force_update(svc: dict, op: "Operation") -> tuple[dict, int]:
    """Increment ``Spec.TaskTemplate.ForceUpdate`` on a Swarm service
    spec in place. Returns ``(spec, version)`` ready to POST to
    ``/services/{id}/update?version=<version>``. Used by both
    `do_restart_service` (one-service restart) and
    `do_restart_swarm_agent` (Portainer-agent global service)."""
    version = svc["Version"]["Index"]
    spec = svc["Spec"]
    tt = spec.setdefault("TaskTemplate", {})
    tt["ForceUpdate"] = int(tt.get("ForceUpdate", 0)) + 1
    op.log(f"Bumping ForceUpdate to {tt['ForceUpdate']}")
    return spec, version


async def _notify_container_op_failure(op: "Operation", e: Exception, *, kind_label: str) -> None:
    """Container write-op error handler: log + done + notify. ``kind_label``
    fills the user-visible "Container <kind_label> failed" verb (e.g.
    `"update"` / `"retag"`). Both consumers use the same
    ``container_update_failure`` event name so a single Apprise
    template covers them."""
    op.log(str(e), "error")
    op.done("error", str(e))
    await notify(
        f"❌ Container {kind_label} failed: {op.target_name}",
        str(e)[:500], "error",
        event="container_update_failure", actor_username=op.actor,
        target_kind="container", target_id=str(op.target_id),
    )


async def _recreate_container_in_place(op: Operation, container_id: str) -> None:
    """Manual recreate primitive: pull-fresh-manifest + stop + remove +
    create + start, preserving the container's current image REF.

    Mirrors the recreate flow inside :func:`do_retag_container_to_latest`
    but skips the retag step — the new container uses the same image
    ref the old one had, so this is the "Portainer's /recreate endpoint
    refused, but we can still pull a fresh digest under the same tag and
    recreate" path. Used as a fallback by :func:`do_update_container`.

    Does NOT call ``op.done`` / ``persist_history`` / ``notify`` —
    those belong to the caller's outer Operation lifecycle. Raises
    ``RuntimeError`` on any failure with a diagnostic message.

    Volumes / networks / env / restart policy survive because we copy
    Config + HostConfig + NetworkSettings.Networks from the inspect.
    Anonymous volumes are lost on remove — same as Portainer's own
    `/recreate` endpoint, no new risk.

    Intentional: write-ops do NOT consult ``host_failure_state`` /
    ``host_provider_last_ok``. The per-(provider, host) auto-pause
    machinery is designed for sampler load-shedding (skip probing a
    host whose providers are flapping), NOT for gating user-initiated
    write actions. An operator who explicitly clicks Update on a
    paused host is making an informed choice — likely TRYING to fix
    the host's outage by recreating its container. Adding a
    write-op gate here would block exactly the workflow the pause
    indicator is meant to suggest. The Portainer write path is its
    own load-balancing surface; we don't double-gate.
    """
    node = portainer.node_for_container(gather.get_cache(), container_id)
    op.log("[fallback] Inspecting container"
           + (f" on node '{node}'" if node else ""))
    async with portainer.write_client(timeout=_portainer_op_timeout("long")) as client:
        # ---- 1. Inspect ------------------------------------------------
        inspect = await _inspect_container_or_raise(client, node, container_id)
        old_name = (inspect.get("Name") or "").lstrip("/")
        old_image_ref = (inspect.get("Config") or {}).get("Image") or ""
        if not old_image_ref:
            raise RuntimeError("inspect returned no Config.Image — cannot recreate")
        # Strip any `@sha256:…` digest so the pull resolves the current
        # manifest tag (the whole point of an update is to land on the
        # latest digest for the same tag). A digest-pinned ref would
        # silently re-pull the SAME bits and recreate with no actual
        # update.
        target_image_ref = old_image_ref.split("@", 1)[0]
        op.log(f"[fallback] Image ref {old_image_ref!r} "
               + (f"→ {target_image_ref!r} (digest stripped)"
                  if target_image_ref != old_image_ref else "(unchanged)"))

        # ---- 2. Pull a fresh manifest under the same tag ---------------
        # Strict: OmniGrid does this pull itself, so a failure must stop the
        # recreate here — before step 4 stops and removes the container.
        # Checking only the HTTP status (as this did) misses Docker's
        # in-stream failure and recreated on whatever happened to be local.
        op.log(f"[fallback] Pulling fresh image manifest for {target_image_ref!r}…")
        await image_pull.ensure_images_on_nodes(
            client, op, [(node or "", target_image_ref)], strict=True)

        # ---- 3. Capture config (same shape as do_retag uses) -----------
        cfg, host_cfg, _networks, _first_net, extra_networks, networking_config = (
            _extract_container_create_inputs(inspect, target_image_ref)
        )

        # ---- 4-6. Stop + remove old / create new / reconnect / start ---
        await _stop_remove_create_connect_start(
            client, op,
            node=node, container_id=container_id, old_name=old_name,
            cfg=cfg, host_cfg=host_cfg,
            networking_config=networking_config, extra_networks=extra_networks,
            log_prefix="[fallback] ",
        )


# ---------------------------------------------------------------------------
# Direct-Docker (Portainer-less) container ops — same actions over the SSH
# tunnel (logic/docker_direct.py) instead of through Portainer. Routed when the
# target item carries a ``backend="docker:<id>"`` tag (set in logic/gather.py).
# The op lifecycle (op.done / notify / persist / cache-invalidate) stays in the
# shared handlers; these helpers only do the per-op step + raise on failure.
# ---------------------------------------------------------------------------
def _docker_node_for(container_id: str) -> Optional[dict]:
    """If ``container_id`` belongs to a direct-Docker backend, return that
    node's ``docker_nodes`` config dict; else ``None`` (the Portainer path).
    Delegates to the canonical backend resolver."""
    from logic import docker_backend  # noqa: PLC0415
    return docker_backend.resolve_node_for(container_id)


def _docker_node_by_id(node_id: str) -> Optional[dict]:
    """Return the ``docker_nodes`` config dict for ``node_id`` (or ``None``).
    Delegates to the canonical backend resolver."""
    from logic import docker_backend  # noqa: PLC0415
    return docker_backend.node_by_id(node_id)


def _docker_node_for_service(service_id: str) -> Optional[dict]:
    """If ``service_id`` is a direct-Docker (Swarm-manager) service item, return
    that node's ``docker_nodes`` config dict; else ``None`` (the Portainer path).
    Delegates to the canonical backend resolver (containers + services share it)."""
    from logic import docker_backend  # noqa: PLC0415
    return docker_backend.resolve_node_for(service_id)


async def _direct_restart_service(op: Operation, service_id: str, node: dict) -> None:
    """Restart a direct-Docker (Swarm-manager) service over SSH / TLS — GET the
    service spec, bump ``TaskTemplate.ForceUpdate``, POST the update at the
    current ``Version.Index`` (same primitive as the Portainer path). Raises
    ``RuntimeError`` on a non-2xx; the caller owns op.done."""
    from logic import docker_direct  # noqa: PLC0415
    label = node.get("label") or node.get("id")
    op.log(f"Restarting service on Docker node '{label}' (direct)")
    async with docker_direct.connect(node, timeout=_portainer_op_timeout("medium")) as cli:
        st, svc, snip = await cli.get(f"/services/{service_id}")
        if st != 200 or not isinstance(svc, dict):
            raise RuntimeError(f"GET /services/{service_id[:12]} HTTP {st}: {snip[:200]}")
        spec, version = _bump_force_update(svc, op)
        ust, _b, usnip = await cli.post(
            f"/services/{service_id}/update?version={version}", spec)
        if ust >= 400:
            raise RuntimeError(f"HTTP {ust}: {usnip[:300]}")
    op.log("Service restart triggered", "success")


async def _direct_restart(op: Operation, container_id: str, node: dict) -> None:
    """Restart a direct-Docker container over SSH (``POST /containers/{id}/
    restart``). Raises ``RuntimeError`` on a non-2xx; the caller owns op.done."""
    from logic import docker_direct  # noqa: PLC0415
    label = node.get("label") or node.get("id")
    op.log(f"Restarting container on Docker node '{label}' (direct, over SSH)")
    async with docker_direct.connect(node, timeout=_portainer_op_timeout("short")) as cli:
        st, _b, snip = await cli.post(f"/containers/{container_id}/restart")
        if st >= 400:
            raise RuntimeError(f"HTTP {st}: {snip[:300]}")
    op.log("Container restarted", "success")


async def _direct_remove(op: Operation, container_id: str, node: dict) -> None:
    """Force-remove a direct-Docker container over SSH (``DELETE
    /containers/{id}?force=true&v=true``). 404 is the same end-state as a fresh
    delete → success (idempotent). Raises on other 4xx/5xx."""
    from logic import docker_direct  # noqa: PLC0415
    label = node.get("label") or node.get("id")
    op.log(f"Removing container on Docker node '{label}' (direct, force=true, v=true)")
    async with docker_direct.connect(node, timeout=_portainer_op_timeout("short")) as cli:
        st, _b, snip = await cli.delete(f"/containers/{container_id}?force=true&v=true")
    if st == 404:
        op.log("Container already gone — no-op (idempotent)", "success")
    elif st >= 400:
        raise RuntimeError(f"HTTP {st}: {snip[:300]}")
    else:
        op.log("Container removed", "success")


# noinspection DuplicatedCode
async def _recreate_container_direct(op: Operation, container_id: str, node: dict) -> None:
    """Recreate a direct-Docker container in place over SSH — inspect → pull a
    fresh manifest under the same tag → stop → remove → create → reconnect
    extra networks → start. Reuses ``_extract_container_create_inputs`` (a pure
    transform). Volumes / networks / env / restart-policy survive via Config +
    HostConfig + NetworkSettings.Networks. Raises ``RuntimeError`` on failure;
    the caller owns op.done / notify."""
    from logic import docker_direct  # noqa: PLC0415
    from urllib.parse import quote  # noqa: PLC0415
    label = node.get("label") or node.get("id")
    op.log(f"[direct] Inspecting container on Docker node '{label}'…")
    async with docker_direct.connect(node, timeout=_portainer_op_timeout("long")) as cli:
        st, inspect, snip = await cli.get(f"/containers/{container_id}/json")
        if st != 200 or not isinstance(inspect, dict):
            raise RuntimeError(f"inspect HTTP {st}: {snip[:200]}")
        old_name = (inspect.get("Name") or "").lstrip("/")
        old_image_ref = (inspect.get("Config") or {}).get("Image") or ""
        if not old_image_ref:
            raise RuntimeError("inspect returned no Config.Image — cannot recreate")
        target_image_ref = old_image_ref.split("@", 1)[0]
        op.log(f"[direct] Image ref {old_image_ref!r}"
               + (f" → {target_image_ref!r} (digest stripped)"
                  if target_image_ref != old_image_ref else " (unchanged)"))
        # Strict and stream-checked: a failed pull stops here, before the
        # stop / remove below. The client's snippet is only the first 300
        # bytes, where a pull failure never appears — see ensure_image_direct.
        await image_pull.ensure_image_direct(cli, op, target_image_ref)
        cfg, host_cfg, _n, _f, extra_networks, networking_config = (
            _extract_container_create_inputs(inspect, target_image_ref))
        await _swap_container(
            cli.request, op, container_id=container_id, old_name=old_name,
            cfg=cfg, host_cfg=host_cfg, networking_config=networking_config,
            extra_networks=extra_networks, log_prefix="[direct] ")


def _retag_image_string(
    image: str,
    target_repo: Optional[str] = None,
    new_tag: str = "latest",
) -> Optional[str]:
    """Strip tag + digest from `image`, append ``:<new_tag>``. Returns
    None if the image already tracks ``:<new_tag>`` (no work to do) or
    the parse fails. ``target_repo`` (when supplied) gates the retag to
    a single repo so multi-image stacks aren't surprised — Komodo-style
    single-container case ignores it.

    ``new_tag`` defaults to ``"latest"`` for back-compat with the
    original "Switch to :latest" code paths; operators can pass any
    valid Docker tag (e.g. ``"2"``, ``"2.4"``, ``"v2-stable"``) when
    they want to track a moving sub-version tag instead of the
    moving-and-could-be-anything ``:latest``. The Komodo case shipped
    2026-05-10 was specifically: ``komodo-core:2.0.0-dev`` → ``:2`` so
    the operator gets v2 patch updates without bumping to the
    bleeding-edge dev tag.
    """
    if not image:
        return None
    nt = (new_tag or "latest").strip() or "latest"
    no_digest = image.split("@", 1)[0]
    last_slash = no_digest.rfind("/")
    last_colon = no_digest.rfind(":")
    if last_colon > last_slash:
        repo = no_digest[:last_colon]
        tag = no_digest[last_colon + 1:]
    else:
        repo = no_digest
        tag = ""
    if target_repo and repo != target_repo:
        return None
    if tag == nt and "@" not in image:
        return None
    return f"{repo}:{nt}"


# noinspection DuplicatedCode
async def do_retag_container_to_latest(
    op: Operation, container_id: str, new_tag: str = "latest",
) -> None:
    """Switch a non-Portainer-managed container's image tag to
    ``:<new_tag>`` (defaults to ``:latest`` for back-compat with the
    original "Switch to :latest" code path).

    Workflow (preserves volumes, networks, env, command, restart policy):

      1. Inspect the running container — capture name + Config +
         HostConfig + NetworkSettings.Networks.
      2. Compute the new image ref by stripping the current tag and
         appending ``:<new_tag>``.
      3. Pull the new image via ``POST /images/create?fromImage=...``.
      4. Stop + remove the old container.
      5. Create a fresh container with the SAME name + the captured
         Config / HostConfig but with ``Image`` overridden to the new
         ref. Networks beyond the first are reconnected via
         ``POST /networks/{id}/connect`` since Docker's create endpoint
         only attaches the first network from EndpointsConfig.
      6. Start the new container.

    Failure handling: any step before the remove succeeds raises and
    leaves the original container intact. After the remove, a failure
    leaves the operator with no running container — the operator
    confirm flagged that risk before dispatch. Volumes survive because
    they're named (not anonymous) on every well-formed container; if
    the operator runs anonymous volumes those are lost on recreate
    regardless of which path triggered it (this matches Portainer's
    own "Recreate container" behaviour).
    """
    try:
        node = portainer.node_for_container(gather.get_cache(), container_id)
        op.log("Inspecting container" + (f" on node '{node}'" if node else ""))
        async with portainer.write_client(timeout=_portainer_op_timeout("long")) as client:
            inspect = await _inspect_container_or_raise(client, node, container_id)
            old_name = (inspect.get("Name") or "").lstrip("/")
            old_image_ref = (inspect.get("Config") or {}).get("Image") or ""
            new_image_ref = _retag_image_string(old_image_ref, new_tag=new_tag)
            if not new_image_ref:
                raise RuntimeError(
                    f"Image already tracks :{new_tag} or unparseable ({old_image_ref!r})"
                )
            op.log(f"Retag {old_image_ref} → {new_image_ref}")

            # ---- 2. Pull the new image -------------------------------------
            # Strict: the retag stops and REMOVES the old container before it
            # creates the new one, and a new tag isn't on the node yet — so a
            # pull that failed inside Docker's HTTP-200 stream (which checking
            # only the status let through) left no container at all. Any
            # failure now stops the retag here, before anything is touched.
            op.log("Pulling new image…")
            await image_pull.ensure_images_on_nodes(
                client, op, [(node or "", new_image_ref)], strict=True)

            # ---- 2b. Inspect old + new image configs ----------------------
            # Captured Config from the running container conflates two
            # things: the image's Dockerfile defaults (ENTRYPOINT, CMD,
            # WORKDIR, etc.) AND any operator-level overrides (compose
            # `command:`, `docker run --entrypoint=...`, etc.). When we
            # recreate with a NEW image whose filesystem layout differs
            # (e.g. Komodo moved `entrypoint.sh` between :2.0.0-dev and
            # :latest), copying the OLD image's defaults forces them on
            # the new image and the container fails to start.
            #
            # Fix: for each ambiguous field (Entrypoint, Cmd, WorkingDir,
            # User), if the captured value matches the OLD image's
            # default (operator wasn't overriding) → drop it from the
            # create payload so the NEW image's default applies. If it
            # differs → keep it (genuine operator override). Env is
            # handled the same way at the per-key level so image-defined
            # env vars don't leak into the new container while operator-
            # set env vars survive.
            from urllib.parse import quote as _qt

            async def _image_config(ref: str, label: str) -> dict:
                # Image refs contain `:` and `/` (e.g. `ghcr.io/foo/bar:latest`).
                # `quote(safe='/:')` keeps both literal so Docker's route
                # handler `/images/{name:.+}/json` matches cleanly. httpx
                # generally preserves these characters anyway, but doing
                # it explicitly removes any ambiguity across versions.
                encoded = _qt(ref, safe='/:')
                u = (f"{portainer.PORTAINER_URL}/api/endpoints/"
                     f"{portainer.PORTAINER_ENDPOINT_ID}"
                     f"/docker/images/{encoded}/json")
                try:
                    resp = await client.get(u, headers=portainer.headers(agent_target=node))
                except (httpx.HTTPError, OSError) as inspect_err:
                    op.log(f"image inspect ({label}) failed: {inspect_err}", "warning")
                    return {}
                if resp.status_code >= 400:
                    op.log(
                        f"image inspect ({label}) HTTP {resp.status_code}: "
                        f"{resp.text[:200]}", "warning",
                    )
                    return {}
                return (resp.json() or {}).get("Config") or {}

            old_image_cfg = await _image_config(old_image_ref, "old")
            new_image_cfg = await _image_config(new_image_ref, "new")
            # Diagnostic — surface what each image declared so the
            # operator can correlate the drop-decisions below with the
            # actual Dockerfile defaults. Without these lines a "still
            # crashes on entrypoint" failure mode looks identical to
            # an "inspect call returned empty" failure mode.
            op.log(
                f"old image defaults: Entrypoint={old_image_cfg.get('Entrypoint')!r} "
                f"Cmd={old_image_cfg.get('Cmd')!r} "
                f"WorkingDir={old_image_cfg.get('WorkingDir')!r}"
            )
            op.log(
                f"new image defaults: Entrypoint={new_image_cfg.get('Entrypoint')!r} "
                f"Cmd={new_image_cfg.get('Cmd')!r} "
                f"WorkingDir={new_image_cfg.get('WorkingDir')!r}"
            )
            op.log(
                f"captured from running: Entrypoint={(inspect.get('Config') or {}).get('Entrypoint')!r} "
                f"Cmd={(inspect.get('Config') or {}).get('Cmd')!r} "
                f"WorkingDir={(inspect.get('Config') or {}).get('WorkingDir')!r}"
            )

            # ---- 3. Capture config -----------------------------------------
            cfg, host_cfg, _networks, _first_net, extra_networks, networking_config = (
                _extract_container_create_inputs(inspect, new_image_ref)
            )

            # Drop image-default fields that the operator didn't
            # explicitly override. Compare captured (Config from running
            # container) to OLD image's default — when equal, the
            # operator never set them, so let the NEW image's defaults
            # apply by removing the field from the create payload.
            for field in ("Entrypoint", "Cmd", "WorkingDir", "User"):
                captured = cfg.get(field)
                old_default = old_image_cfg.get(field)
                if captured is not None and captured == old_default:
                    cfg.pop(field, None)
                    op.log(f"Inheriting {field} from new image (was image-default)")
            # Env: filter out vars that came from the OLD image's ENV
            # block; keep operator-set vars (which include compose env
            # entries + `docker run -e ...`). The new image's ENV will
            # apply automatically because Docker layers image ENV under
            # the create-time ENV.
            captured_env = list(cfg.get("Env") or [])
            old_env_set = set(old_image_cfg.get("Env") or [])
            if captured_env and old_env_set:
                operator_env = [v for v in captured_env if v not in old_env_set]
                if len(operator_env) != len(captured_env):
                    op.log(
                        f"Stripped {len(captured_env) - len(operator_env)} image-default env "
                        f"var(s); kept {len(operator_env)} operator override(s)"
                    )
                cfg["Env"] = operator_env

            # ---- 4-6. Stop + remove old / create new / reconnect / start ---
            await _stop_remove_create_connect_start(
                client, op,
                node=node, container_id=container_id, old_name=old_name,
                cfg=cfg, host_cfg=host_cfg,
                networking_config=networking_config, extra_networks=extra_networks,
            )
            op.log("Container retagged + started", "success")
        op.done("success")
        await notify(
            f"✅ Container retagged: {op.target_name}",
            f"Switched to :latest — duration: {format_duration(op.to_dict()['duration'])}",
            "success",
            event="container_update_success", actor_username=op.actor,
            target_kind="container", target_id=str(op.target_id),
        )
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001
        await _notify_container_op_failure(op, e, kind_label="retag")
    finally:
        await run_write(persist_history, op)
        gather.invalidate_cache()


# noinspection DuplicatedCode
async def do_restart_container(op: Operation, container_id: str) -> None:
    """Restart one standalone container via Portainer's
    ``/containers/{id}/restart`` endpoint. Threads
    `X-PortainerAgent-Target` for worker-node containers; logs
    progress + fires the matching restart_success / restart_failure
    notification."""
    try:
        _dnode = _docker_node_for(container_id)
        if _dnode is not None:
            await _direct_restart(op, container_id, _dnode)
        else:
            portainer.ensure_reachable()
            node = portainer.node_for_container(gather.get_cache(), container_id)
            op.log("Restarting container" + (f" on node '{node}'" if node else ""))
            async with portainer.write_client(timeout=_portainer_op_timeout("short")) as client:
                r = await client.post(
                    f"{portainer.PORTAINER_URL}/api/endpoints/{portainer.PORTAINER_ENDPOINT_ID}"
                    f"/docker/containers/{container_id}/restart",
                    headers=portainer.headers(agent_target=node),
                )
                if r.status_code >= 400:
                    raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
                op.log("Container restarted", "success")
        op.done("success")
        await notify(f"🔄 Container restarted: {op.target_name}", "", "success",
                     event="container_restart_success", actor_username=op.actor,
                     target_kind="container", target_id=str(op.target_id))
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001
        op.log(str(e), "error")
        op.done("error", str(e))
        await notify(f"❌ Container restart failed: {op.target_name}", str(e)[:500], "error",
                     event="container_restart_failure", actor_username=op.actor,
                     target_kind="container", target_id=str(op.target_id))
    finally:
        await run_write(persist_history, op)
        gather.invalidate_cache()


# noinspection DuplicatedCode
async def do_remove_container(op: Operation, container_id: str) -> None:
    """Force-remove one container + its anonymous volumes via Portainer's
    ``DELETE /containers/{id}?force=true&v=true`` endpoint. Idempotent
    on HTTP 404 (the same end-state as a fresh delete — surface as
    success). Threads `X-PortainerAgent-Target` for worker-node
    containers; logs to the Operation, fires
    container_remove_success / _failure, invalidates the gather
    cache in the finally block."""
    try:
        _dnode = _docker_node_for(container_id)
        if _dnode is not None:
            await _direct_remove(op, container_id, _dnode)
        else:
            portainer.ensure_reachable()
            node = portainer.node_for_container(gather.get_cache(), container_id)
            if node:
                op.log(f"Removing container on node '{node}' (force=true, v=true)")
            else:
                op.log("Removing container (force=true, v=true)")
            async with portainer.write_client(timeout=_portainer_op_timeout("short")) as client:
                r = await client.delete(
                    f"{portainer.PORTAINER_URL}/api/endpoints/{portainer.PORTAINER_ENDPOINT_ID}"
                    f"/docker/containers/{container_id}?force=true&v=true",
                    headers=portainer.headers(agent_target=node),
                )
                # Idempotent removal: if the container is already gone (Swarm
                # cleanup, another operator, a previous click that succeeded
                # after a cache snapshot), 404 is the SAME end-state as a fresh
                # delete. Treat it as success so the operator doesn't see a
                # scary red toast for a no-op. The cache is invalidated in the
                # finally-block regardless, so the row will disappear on the
                # next refresh.
                if r.status_code == 404:
                    # Message body avoids the literal word "success" so
                    # the persistent-log classifier doesn't promote the
                    # intra-op step line into the SUCCESS bucket. Reads
                    # the same to operators ("no-op" = "nothing to do
                    # because it was already gone"); the op's overall
                    # outcome still records success via `op.done`.
                    op.log("Container already gone — no-op (idempotent)", "success")
                elif r.status_code >= 400:
                    raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
                else:
                    op.log("Container removed", "success")
        op.done("success")
        await notify(f"🗑 Container removed: {op.target_name}", "", "success",
                     event="container_remove_success", actor_username=op.actor,
                     target_kind="container", target_id=str(op.target_id))
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001
        op.log(str(e), "error")
        op.done("error", str(e))
        await notify(f"❌ Container remove failed: {op.target_name}", str(e)[:500], "error",
                     event="container_remove_failure", actor_username=op.actor,
                     target_kind="container", target_id=str(op.target_id))
    finally:
        await run_write(persist_history, op)
        gather.invalidate_cache()


# noinspection DuplicatedCode
async def do_restart_service(op: Operation, service_id: str) -> None:
    """Restart one Swarm service by bumping its `TaskTemplate.ForceUpdate`
    counter — Docker treats the increment as a "re-deploy without
    image change" trigger, so the tasks respawn without a fresh
    pull. Fires service_restart_success / _failure; invalidates the
    gather cache in the finally block."""
    try:
        _dnode = _docker_node_for_service(service_id)
        if _dnode is not None:
            await _direct_restart_service(op, service_id, _dnode)
        else:
            portainer.ensure_reachable()
            op.log("Fetching current service spec")
            async with portainer.write_client(timeout=_portainer_op_timeout("medium")) as client:
                svc = await portainer.pg(
                    client,
                    f"/api/endpoints/{portainer.PORTAINER_ENDPOINT_ID}/docker/services/{service_id}",
                )
                spec, version = _bump_force_update(svc, op)
                r = await client.post(
                    f"{portainer.PORTAINER_URL}/api/endpoints/{portainer.PORTAINER_ENDPOINT_ID}"
                    f"/docker/services/{service_id}/update?version={version}",
                    json=spec, headers=portainer.headers(),
                )
                if r.status_code >= 400:
                    raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
                op.log("Service restart triggered", "success")
        op.done("success")
        await notify(f"🔄 Service restarted: {op.target_name}", "", "success",
                     event="service_restart_success", actor_username=op.actor,
                     target_kind="service", target_id=str(op.target_id))
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001
        op.log(str(e), "error")
        op.done("error", str(e))
        await notify(f"❌ Service restart failed: {op.target_name}", str(e)[:500], "error",
                     event="service_restart_failure", actor_username=op.actor,
                     target_kind="service", target_id=str(op.target_id))
    finally:
        await run_write(persist_history, op)
        gather.invalidate_cache()


async def do_rollback_service(op: Operation, service_id: str) -> None:
    """Put a Swarm service back on the spec it was running before the last
    update.

    Swarm keeps the previous spec itself (`PreviousSpec`) and exposes
    `?rollback=previous` on the service-update call, so this is Docker's
    own rollback rather than a re-deploy of a tag we guessed at — which
    matters, because the thing that broke may have been an environment or
    mount change rather than the image.

    The `PreviousSpec` check is not decoration: a service that has never
    been updated has none, and Docker answers a rollback of one with a
    500 whose body does not say why. Refusing up front is the difference
    between a clear message and a confusing one.
    """
    try:
        portainer.ensure_reachable()
        op.log("Fetching current service spec")
        async with portainer.write_client(timeout=_portainer_op_timeout("medium")) as client:
            ep = f"/api/endpoints/{portainer.PORTAINER_ENDPOINT_ID}/docker/services/{service_id}"
            svc = await portainer.pg(client, ep)
            if not (svc or {}).get("PreviousSpec"):
                raise RuntimeError(
                    "this service has no previous spec to roll back to — "
                    "Swarm only keeps one, and it is recorded on update")
            version = ((svc.get("Version") or {}).get("Index"))
            if version is None:
                raise RuntimeError("service spec carries no version index")
            spec = svc.get("Spec") or {}
            prev_image = (((svc.get("PreviousSpec") or {}).get("TaskTemplate") or {})
                          .get("ContainerSpec") or {}).get("Image") or ""
            if prev_image:
                op.log(f"Rolling back to {prev_image}")
                # The image being rolled back TO may have been cleaned off the
                # node since; Swarm would then stop the current task and pull
                # it during the outage. Fetch it first. By digest where the
                # old spec pinned one, so the rollback lands on exactly the
                # bytes it ran before rather than whatever the tag names now.
                _nodes = await image_pull.swarm_task_nodes(client, service_id)
                if _nodes:
                    await image_pull.ensure_images_on_nodes(
                        client, op, [(n, prev_image) for n in _nodes],
                        strict=False, keep_digest=True)
            op.set_phase("swapping", op.target_name)
            r = await client.post(
                f"{portainer.PORTAINER_URL}{ep}/update?version={version}&rollback=previous",
                json=spec, headers=portainer.headers(),
            )
            if r.status_code >= 400:
                raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
            op.log("Rollback accepted by Swarm; tasks are respawning", "step")
        op.done("success")
        await notify(f"↩️ Service rolled back: {op.target_name}", "", "success",
                     event="service_rollback_success", actor_username=op.actor,
                     target_kind="service", target_id=str(op.target_id))
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001
        await _rollback_failed(op, e)
    finally:
        await run_write(persist_history, op)
        gather.invalidate_cache()


async def _rollback_failed(op: Operation, e: BaseException) -> None:
    """End a rollback op as failed and send its failure notification — one
    path for both kinds of rollback, so they report the same way."""
    op.log(str(e), "error")
    op.done("error", str(e))
    await notify(f"❌ Service rollback failed: {op.target_name}", str(e)[:500], "error",
                 event="service_rollback_failure", actor_username=op.actor,
                 target_kind="service", target_id=str(op.target_id))


# ---------------------------------------------------------------------------
# Roll back to an image ALREADY ON THE NODE.
#
# `do_rollback_service` uses Swarm's `?rollback=previous`, and Swarm keeps only
# ONE previous spec. After an update and then a restart, "previous" is the spec
# the restart replaced — which already points at the NEW image. That is exactly
# the case this exists for: a Tracearr update whose new ~400 MB image sat
# downloading for hours, a restart that didn't help, and a "roll back" that
# would only have pointed the service at the image it was already waiting for.
# The images it ran before were still on the node; this runs one of them by
# digest — nothing to download, so the swap takes seconds — and can keep the
# new version downloading in the background so it does eventually arrive.
# ---------------------------------------------------------------------------

def _digest_of(ref: str) -> str:
    """The ``sha256:…`` part of a pinned image ref, or ''."""
    _, _, digest = (ref or "").partition("@")
    return digest if digest.startswith("sha256:") else ""


async def service_image_candidates(client: httpx.AsyncClient, service_id: str) -> dict:
    """The images for a service that are already on its node(s).

    Returns ``{service, repository, tag, current_digest, nodes, candidates}``,
    each candidate ``{digest, tags, created, size, current, last_ran,
    on_all_nodes}``. ``last_ran`` comes from the service's own task history,
    which is what tells "the version it ran yesterday" from "some old tag
    still lying around". Only images on EVERY node the service runs on can be
    rolled back to without a download, so the others are marked, not offered
    as instant.
    """
    ep = f"/api/endpoints/{portainer.PORTAINER_ENDPOINT_ID}/docker"
    svc = await portainer.pg(client, f"{ep}/services/{service_id}")
    spec = (svc or {}).get("Spec") or {}
    image = (((spec.get("TaskTemplate") or {}).get("ContainerSpec") or {}).get("Image") or "")
    repo, tag = image_pull.split_ref(image)
    current = _digest_of(image)
    filters = quote(json.dumps({"service": [service_id]}))
    tasks = [t for t in (await portainer.pg(client, f"{ep}/tasks?filters={filters}") or [])
             if isinstance(t, dict)]
    nodes = await image_pull.swarm_task_nodes(client, service_id)
    # When each digest last ran, from the task history.
    last_ran: dict[str, str] = {}
    for t in tasks:
        d = _digest_of(((t.get("Spec") or {}).get("ContainerSpec") or {}).get("Image") or "")
        ts = str((t.get("Status") or {}).get("Timestamp") or t.get("UpdatedAt") or "")
        if d and ts > last_ran.get(d, ""):
            last_ran[d] = ts
    by_digest: dict[str, dict] = {}
    for node in nodes:
        for img in await image_pull.local_images(client, node, repo):
            entry = by_digest.setdefault(img["digest"], {**img, "on_nodes": []})
            entry["on_nodes"].append(node)
    candidates = []
    for d, entry in by_digest.items():
        candidates.append({
            "digest": d, "tags": entry["tags"], "created": entry["created"],
            "size": entry["size"], "current": d == current,
            "last_ran": last_ran.get(d, ""),
            "on_all_nodes": set(entry["on_nodes"]) >= set(nodes),
        })
    candidates.sort(key=lambda c: (c["created"], c["last_ran"]), reverse=True)
    return {"service": spec.get("Name") or service_id, "repository": repo, "tag": tag,
            "current_digest": current, "nodes": nodes, "candidates": candidates}


async def _await_service_on_digest(client: httpx.AsyncClient, op: Operation,
                                   service_id: str, digest: str) -> Optional[str]:
    """Wait until a task of the service RUNS ``digest``. None, or why not.

    Same window and cadence as the stack-update wait, and the same rule: a
    swap that never came up is a failure, not a success.
    """
    timeout_s, poll_s = _rollout_wait_window()
    ep = f"/api/endpoints/{portainer.PORTAINER_ENDPOINT_ID}/docker"
    filters = quote(json.dumps({"service": [service_id], "desired-state": ["running"]}))
    op.set_phase("waiting", op.target_name)
    deadline = time.time() + timeout_s
    last = ""
    while time.time() < deadline:
        try:
            tasks = await portainer.pg(client, f"{ep}/tasks?filters={filters}") or []
        except (httpx.HTTPError, ValueError) as e:
            last = f"{type(e).__name__}: {e}"
            await asyncio.sleep(poll_s)
            continue
        for t in tasks:
            if not isinstance(t, dict):
                continue
            state = str((t.get("Status") or {}).get("State") or "")
            img = ((t.get("Spec") or {}).get("ContainerSpec") or {}).get("Image") or ""
            if state == "running" and _digest_of(img) == digest:
                return None
            if _digest_of(img) == digest:
                last = f"{state}: {(t.get('Status') or {}).get('Err') or ''}".strip(": ")
        await asyncio.sleep(poll_s)
    return (f"The service didn't come up on the earlier image within {timeout_s:g}s"
            + (f" (last seen: {last[:200]})" if last else "")
            + ". Check it with `docker service ps <name>`.")


# The shared op tail (success notify, CancelledError re-raise, failure helper,
# persist + invalidate in finally) is the same skeleton every do_* op in this
# file uses — the same exemption as its siblings, not a copy to extract.
# noinspection DuplicatedCode
async def do_rollback_to_image(op: Operation, service_id: str, digest: str, *,
                               background_fetch: bool = True) -> None:
    """Run a Swarm service on an image that is already on its node(s).

    The image must be present on EVERY node the service runs on — checked
    here, not assumed — because the point is a swap with no download. Then
    the service spec is repointed at ``<repo>:<tag>@<digest>`` (the tag kept,
    so the next stack update re-resolves it as normal) and the op waits until
    a task actually runs it.

    With ``background_fetch`` the new version keeps downloading afterwards,
    as its own `prefetch_image` op: repointing the service cancels the task
    that was fetching it, so without this it would never arrive.
    """
    try:
        portainer.ensure_reachable()
        async with portainer.write_client(timeout=_portainer_op_timeout("medium")) as client:
            info = await service_image_candidates(client, service_id)
            repo, tag, nodes = info["repository"], info["tag"], info["nodes"]
            if not nodes:
                raise RuntimeError(
                    "this service has no node to run on right now, so there is no local "
                    "image to use — nothing was changed")
            match = next((c for c in info["candidates"] if c["digest"] == digest), None)
            if match is None or not match["on_all_nodes"]:
                where = ", ".join(nodes)
                raise RuntimeError(
                    f"{repo}@{digest[:19]}… isn't on {where} any more, so rolling back to it "
                    f"would mean downloading it first — nothing was changed")
            if match["current"]:
                raise RuntimeError("the service is already set to that image — nothing to do")
            target = f"{repo}:{tag}@{digest}"
            op.log(f"Rolling back to {target} — already on {', '.join(nodes)}, no download needed")
            ep = f"/api/endpoints/{portainer.PORTAINER_ENDPOINT_ID}/docker/services/{service_id}"
            svc = await portainer.pg(client, ep)
            version = ((svc.get("Version") or {}).get("Index"))
            spec = svc.get("Spec") or {}
            cs = (spec.setdefault("TaskTemplate", {})).setdefault("ContainerSpec", {})
            cs["Image"] = target
            op.set_phase("swapping", op.target_name)
            r = await client.post(f"{portainer.PORTAINER_URL}{ep}/update?version={version}",
                                  json=spec, headers=portainer.headers())
            if r.status_code >= 400:
                raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
            op.log("Swarm accepted the change; waiting for it to run", "step")
            stalled = await _await_service_on_digest(client, op, service_id, digest)
            if stalled:
                raise RuntimeError(stalled)
            op.log(f"Running {target}", "success")
        op.done("success")
        await notify(f"↩️ Service rolled back: {op.target_name}",
                     f"Now running {repo}@{digest[:19]}…, which was already on the node.",
                     "success", event="service_rollback_success", actor_username=op.actor,
                     target_kind="service", target_id=str(op.target_id))
        if background_fetch:
            _start_background_fetch(op, service_id, f"{repo}:{tag}", nodes)
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001
        await _rollback_failed(op, e)
    finally:
        await run_write(persist_history, op)
        gather.invalidate_cache()


def _start_background_fetch(parent: Operation, service_id: str, image_ref: str,
                            nodes: list[str]) -> None:
    """Spawn the `prefetch_image` op for the new version, without waiting.

    Its own op so it is visible on the row ("Downloading new version") and in
    History, and so a second one for the same service is refused. A refusal
    here is logged, not raised — the rollback itself already succeeded.
    """
    from logic.ops import OpConflict, new_op  # noqa: PLC0415
    try:
        child = new_op("prefetch_image", service_id, parent.target_name,
                       target_stack=parent.target_stack, actor=parent.actor)
    except OpConflict as e:
        print(f"[op {parent.id}] background download not started: {e}")
        return
    import main as _main  # noqa: PLC0415 — the lifespan-owned task registry
    _main.spawn_background_task(do_prefetch_image(child, service_id, image_ref, nodes),
                                label=f"prefetch-{service_id[:12]}")


async def do_prefetch_image(op: Operation, service_id: str, image_ref: str,
                            nodes: list[str]) -> None:
    """Download ``image_ref`` onto ``nodes`` in the background. Stops nothing.

    Uses the background download limit, not the pre-pull limit: nobody is
    waiting on it and no service is down because of it. On success the next
    Update of this service is a plain swap with nothing left to download.
    """
    try:
        from logic.tuning import Tunable, tuning_int  # noqa: PLC0415
        budget = float(tuning_int(Tunable.BACKGROUND_PREFETCH_TIMEOUT_SECONDS))
        op.log(f"Downloading {image_ref} onto {', '.join(nodes)} in the background — "
               f"the service keeps running meanwhile")
        async with portainer.write_client(timeout=_portainer_op_timeout("long")) as client:
            await image_pull.ensure_images_on_nodes(
                client, op, [(n, image_ref) for n in nodes], strict=True, budget_s=budget)
        op.done("success")
        await notify(f"⬇️ New version ready: {op.target_name}",
                     "The image finished downloading in the background — Update now "
                     "switches over in seconds.", "success",
                     event="image_prefetch_success", actor_username=op.actor,
                     target_kind="service", target_id=str(op.target_id))
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001
        op.log(str(e), "error")
        op.done("error", str(e))
        await notify(f"❌ Background download failed: {op.target_name}", str(e)[:500], "error",
                     event="image_prefetch_failure", actor_username=op.actor,
                     target_kind="service", target_id=str(op.target_id))
    finally:
        await run_write(persist_history, op)


async def discover_swarm_agent_service(client: httpx.AsyncClient) -> tuple[Optional[str], Optional[str], list[dict]]:
    """Walk every Swarm service, identify the Portainer agent service.

    Returns ``(service_id, service_name, matches)`` —
      - On exactly one match: ``(id, name, [match_summary])``.
      - On zero matches: ``(None, None, [])``.
      - On multiple matches: ``(None, None, [{id, name, image}, ...])``
        so the caller can render a clear error listing every candidate
        and let the operator pick — auto-restarting the wrong service
        is not safe.

    Match heuristic:
      1. Image starts with one of the canonical Portainer agent
         repositories (``portainer/agent``, ``portainer/agent-ce``,
         ``portainer-ee/agent``). The image is the strongest signal —
         operator-renamed services keep their image label.
      2. Fallback: service name CONTAINS ``portainer`` AND ``agent``
         (case-insensitive). Catches operator-renamed services that
         use a non-canonical image (e.g. a pinned digest with no tag).
    """
    ep = f"/api/endpoints/{portainer.PORTAINER_ENDPOINT_ID}/docker"
    services = await portainer.pg(client, f"{ep}/services")
    canonical_image_prefixes = (
        "portainer/agent", "portainer/agent-ce",
        "portainer-ee/agent", "portainer-ce/agent",
    )
    matches: list[dict] = []
    for svc in services or []:
        spec = svc.get("Spec") or {}
        name = spec.get("Name") or ""
        cs = ((spec.get("TaskTemplate") or {}).get("ContainerSpec") or {})
        image = cs.get("Image") or ""
        # Image-prefix match — strip any tag / digest suffix first.
        image_repo = image.split("@", 1)[0].split(":", 1)[0].lower()
        is_canonical = any(image_repo.startswith(p) for p in canonical_image_prefixes)
        # Name fallback — case-insensitive substring match on both
        # `portainer` and `agent`. Avoids false-positives on services
        # named just `agent` or just `portainer` (the latter is
        # typically Portainer SERVER, not the per-node agent).
        nm = name.lower()
        is_name_match = ("portainer" in nm) and ("agent" in nm)
        if is_canonical or is_name_match:
            matches.append({"id": svc.get("ID"), "name": name, "image": image})
    if not matches:
        return None, None, []
    if len(matches) > 1:
        return None, None, matches
    return matches[0]["id"], matches[0]["name"], matches


# noinspection DuplicatedCode
async def do_restart_swarm_agent(op: Operation) -> None:
    """Force-update the Portainer agent global service so every node
    restart-spawns its agent task and re-registers with the manager.

    Wraps the same `service update` mechanic as `do_restart_service`
    but discovers the target service automatically. On ambiguous
    discovery (multiple Portainer-agent services), records the
    candidates in the op log + errors out so the operator can pick
    rather than risk restarting the wrong service.
    """
    try:
        async with portainer.write_client(timeout=_portainer_op_timeout("medium")) as client:
            op.log("Discovering Portainer agent service")
            sid, service_name, matches = await discover_swarm_agent_service(client)
            if not matches:
                raise RuntimeError(
                    "No Portainer agent service found — looked for image "
                    "prefix portainer/agent OR service name containing both "
                    "'portainer' and 'agent'. If you renamed the service or "
                    "use a non-canonical image, restart it manually via "
                    "`docker service update --force <service-name>` on the manager.")
            if len(matches) > 1:
                listing = "; ".join(f"{m['name']} ({m['image']})" for m in matches)
                raise RuntimeError(
                    f"Multiple Portainer agent candidates found — refusing "
                    f"to auto-pick. Candidates: {listing}. Restart manually "
                    f"via `docker service update --force <name>`.")
            # Single match — proceed.
            op.target_id = str(sid)
            op.target_name = service_name or "<portainer-agent>"
            op.log(f"Match: {service_name} (id {sid})")
            ep = f"/api/endpoints/{portainer.PORTAINER_ENDPOINT_ID}/docker"
            svc = await portainer.pg(client, f"{ep}/services/{sid}")
            spec, version = _bump_force_update(svc, op)
            r = await client.post(
                f"{portainer.PORTAINER_URL}{ep}/services/{sid}/update?version={version}",
                json=spec, headers=portainer.headers(),
            )
            if r.status_code >= 400:
                raise RuntimeError(f"HTTP {r.status_code}: {r.text[:300]}")
            op.log("Agent service restart triggered — re-registration "
                   "happens as each node's task respawns", "success")
        op.done("success")
        await notify(
            f"🔄 Portainer agent restarted: {op.target_name}",
            "Force-update applied; agents on every node will respawn "
            "and re-register with the manager.",
            "success",
            event="swarm_agent_restart_success", actor_username=op.actor,
            target_kind="service", target_id=str(op.target_id),
        )
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001
        op.log(str(e), "error")
        op.done("error", str(e))
        await notify(
            f"❌ Portainer agent restart failed: {op.target_name or '<discovery>'}",
            str(e)[:500], "error",
            event="swarm_agent_restart_failure", actor_username=op.actor,
            target_kind="service", target_id=str(op.target_id or ""),
        )
    finally:
        await run_write(persist_history, op)
        gather.invalidate_cache()


# noinspection DuplicatedCode
def _direct_node_named(hostname: str) -> Optional[dict]:
    """The ``docker_nodes`` config of a node OmniGrid reaches directly, by the
    name it has in ``nodes_info``; ``None`` for a node behind Portainer."""
    from logic import docker_backend  # noqa: PLC0415
    info = (gather.get_cache().get("nodes_info") or {}).get(hostname) or {}
    if not docker_backend.is_direct(info):
        return None
    node = docker_backend.node_by_id(docker_backend.node_id_of(docker_backend.item_backend(info)) or "")
    if node is None:
        raise RuntimeError(f"Docker node '{hostname}' is no longer configured")
    return node


async def do_prune_node(op: Operation, hostname: str) -> dict:
    """Run a ``docker system prune``-equivalent on a single Docker node.

    Matches ``docker system prune -f --volumes``: stopped containers,
    dangling images (not ``-a``), unused networks, unused local volumes,
    build cache. A Swarm node is targeted via ``X-PortainerAgent-Target`` so
    calls land on the right worker's daemon; a node OmniGrid reaches directly
    has no Portainer agent, so it gets the same calls on its own connection.

    Returns the aggregated totals dict so the caller can surface it
    (response payload, toast, Apprise message).
    """
    totals = {
        "containers": 0, "images": 0, "networks": 0, "volumes": 0,
        "space_reclaimed": 0,  # bytes
    }
    steps: list[str] = []
    failed: list[str] = []
    try:
        op.log(f"Starting docker prune on node '{hostname}' "
               "(stopped containers, dangling images, unused networks + volumes, build cache)")
        from logic import docker_direct  # noqa: PLC0415
        node = _direct_node_named(hostname)

        async def _prune_all(post) -> None:
            """Run every step; ``post(path)`` returns (status, JSON, text)."""
            async def _prune(path: str, label: str, counter_key):
                """POST one of Docker's /prune endpoints. Log per step;
                one failing sub-call (e.g. volumes/prune with nothing
                eligible) shouldn't abort the rest of the pass.
                """
                steps.append(label)
                try:
                    status, j, text = await post(path)
                    if status >= 400:
                        failed.append(f"{label} (HTTP {status})")
                        op.log(f"{label}: HTTP {status} — {text[:200]}", "error")
                        return
                    j = j if isinstance(j, dict) else {}
                    deleted_list = (
                        j.get("ContainersDeleted")
                        or j.get("ImagesDeleted")
                        or j.get("NetworksDeleted")
                        or j.get("VolumesDeleted")
                        or []
                    )
                    deleted = len(deleted_list) if isinstance(deleted_list, list) else 0
                    reclaimed = int(j.get("SpaceReclaimed") or 0)
                    if counter_key:
                        totals[counter_key] += deleted
                    totals["space_reclaimed"] += reclaimed
                    op.log(f"{label}: removed {deleted}, reclaimed {reclaimed:,} B")
                except (httpx.HTTPError, docker_direct.DockerDirectError,
                        OSError, ValueError, KeyError) as prune_err:
                    failed.append(f"{label} ({type(prune_err).__name__})")
                    op.log(f"{label}: {prune_err}", "error")

            # Order matches `docker system prune`: containers first (frees
            # their images), then images, networks, volumes, build cache.
            await _prune("/containers/prune", "containers/prune", "containers")
            # Dangling-only mirrors `docker system prune` (no `-a`): the
            # filter is {"dangling":["true"]}, encoded because the direct
            # connection puts the path on the wire as it is.
            await _prune(
                "/images/prune?filters=%7B%22dangling%22%3A%5B%22true%22%5D%7D",
                "images/prune (dangling)", "images",
            )
            await _prune("/networks/prune", "networks/prune", "networks")
            await _prune("/volumes/prune", "volumes/prune (unused)", "volumes")
            await _prune("/build/prune", "builder/prune", None)

        if node is not None:
            async with docker_direct.connect(node, timeout=_portainer_op_timeout("medium")) as cli:
                await _prune_all(cli.post)
        else:
            base = f"{portainer.PORTAINER_URL}/api/endpoints/{portainer.PORTAINER_ENDPOINT_ID}/docker"
            h = portainer.headers(agent_target=hostname)
            async with portainer.write_client(timeout=_portainer_op_timeout("medium")) as client:
                async def _post(path: str):
                    r = await client.post(base + path, headers=h)
                    return r.status_code, r.json() if r.content and r.status_code < 400 else {}, r.text

                await _prune_all(_post)

        if len(failed) == len(steps):
            raise RuntimeError("Nothing was pruned, every step failed: " + ", ".join(failed))
        op.done("success")
        await notify(
            f"🧹 Prune complete on {hostname}",
            f"Reclaimed {_human_bytes(totals['space_reclaimed'])} across "
            f"{totals['containers']} containers / "
            f"{totals['images']} images / "
            f"{totals['networks']} networks / "
            f"{totals['volumes']} volumes"
            + (f". These steps failed: {', '.join(failed)}" if failed else ""),
            "warning" if failed else "success",
            event="prune_success", actor_username=op.actor,
            target_kind="host", target_id=hostname,
            metadata={"reclaimed_bytes": totals["space_reclaimed"], **totals},
        )
        return totals
    except (asyncio.CancelledError, KeyboardInterrupt):
        raise
    except Exception as e:  # noqa: BLE001
        op.log(str(e), "error")
        op.done("error", str(e))
        await notify(f"❌ Prune failed on {hostname}", str(e)[:500], "error",
                     event="prune_failure", actor_username=op.actor,
                     target_kind="host", target_id=hostname)
        return totals
    finally:
        await run_write(persist_history, op)
        gather.invalidate_cache()

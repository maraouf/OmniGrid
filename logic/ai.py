"""AI integration helpers — Stage 1 foundation.

Stage 1 ships ONLY the per-provider test probe used by the Admin → AI
tab's "Test connection" button. The actual call wrapper that Stage 2+
will use to record into ``ai_jobs`` is NOT in this module yet — it
lands in a follow-up that we'll build once the contract is settled.

Auth model reconnaissance (per the project's provider-checklist rule):

  Claude  — Anthropic API key in `x-api-key` header + ``anthropic-version``
            constant. Default endpoint: https://api.anthropic.com.
  Gemini  — API key in the URL query string (``?key=<key>``) or in
            ``x-goog-api-key`` header (we use the header — keeps the
            URL clean in logs, mirrors the SDK's behaviour). Default
            endpoint: https://generativelanguage.googleapis.com.
  ChatGPT — OpenAI Bearer token in ``Authorization`` header. Default
            endpoint: https://api.openai.com.
  DeepSeek — OpenAI-compatible API; same Bearer-token shape. Default
             endpoint: https://api.deepseek.com.

The test probe sends a one-token "ping" to verify the auth + model id
are valid. We deliberately use ``max_tokens=1`` (or the provider
equivalent) so the test is cheap; a well-formed 200 response is the
success signal regardless of generated content. Any 4xx with auth-
specific detail is surfaced verbatim so admins can fix typos directly
from the toast.
"""
from __future__ import annotations

import asyncio
import json
from collections import OrderedDict
from typing import NamedTuple
# noinspection PyUnresolvedReferences
import time  # noqa: F401 — used at time.time() callsites below; IDE marks
# this as "unused" because `logic.ai_extras` (loaded via the tail
# star-import on line ~1702) ALSO `import time`, which re-binds the name
# in ai's namespace after the star-import. Both imports are real and
# necessary — ai.py's body lines BEFORE the star-import need `time`
# resolved at definition time, and the shadow is functionally a no-op
# (same stdlib module). The `# noqa: F401` silences flake8; the
# `# noinspection PyUnresolvedReferences` directive silences PyCharm.

import httpx

from logic.external_urls import ExternalURL
from logic import ai_actions as _ai_actions
from logic import ai_tool_schemas as _tool_schemas

# Canonical, ordered tuple of every AI provider OmniGrid speaks to.
# CANONICAL source of truth — every other module that needs the list
# (settings validators, /api/me's `client_config.ai.provider_names`,
# the SPA's `aiProviderNames`) imports from HERE rather than declaring
# a parallel literal. Adding a fifth provider is a one-line edit to
# this tuple plus per-provider plumbing in `_DEFAULT_BASE_URLS` /
# `_DEFAULT_MODELS` / probe + ask helpers below; consumers pick up
# the new entry automatically.
SUPPORTED_PROVIDERS = ("claude", "gemini", "chatgpt", "deepseek")

_DEFAULT_BASE_URLS = {
    "claude": ExternalURL.CLAUDE_API,
    "gemini": ExternalURL.GEMINI_API,
    "chatgpt": ExternalURL.OPENAI_API,
    "deepseek": ExternalURL.DEEPSEEK_API,
}

_DEFAULT_MODELS = {
    "claude": "claude-opus-4-7",
    "gemini": "gemini-2.5-pro",
    "chatgpt": "gpt-4o",
    "deepseek": "deepseek-chat",
}

class Rate(NamedTuple):
    """List price in USD per 1,000,000 tokens, thinking tokens counted as output."""
    prompt: float
    output: float
    # (prompt tokens, prompt price, output price): a longer prompt costs this instead.
    above: tuple[int, float, float] | None = None
    # (first day in UTC, prompt price, output price): the price from that day on.
    since: tuple[str, float, float] | None = None


# Keyed on (provider, start of the model's name); the longest match wins, so a
# dated id like `claude-opus-4-7-20260101` finds its entry. Read from the
# providers' own price pages on 2026-12-29. An upper bound: a free tier, a
# discount or a cached prompt costs less, and DeepSeek is at its peak price. A
# model without an entry has no known cost, which is not the same as costing 0.
# Correcting a price here changes new calls only (migration 10 did the old ones).
RATE_CARD: dict[tuple[str, str], Rate] = {
    ("claude", "claude-fable-5-2"): Rate(8.00, 40.00),
    ("claude", "claude-fable"): Rate(10.00, 50.00),
    ("claude", "claude-opus-5-6"): Rate(4.00, 20.00),
    ("claude", "claude-opus-5-5"): Rate(4.00, 20.00),
    ("claude", "claude-opus-5"): Rate(5.00, 25.00),
    ("claude", "claude-opus-4-8"): Rate(5.00, 25.00),
    ("claude", "claude-opus-4-7"): Rate(5.00, 25.00),
    ("claude", "claude-opus-4-6"): Rate(5.00, 25.00),
    ("claude", "claude-opus-4-5"): Rate(5.00, 25.00),
    ("claude", "claude-opus-4"): Rate(15.00, 75.00),
    ("claude", "claude-sonnet-5"): Rate(2.00, 10.00),
    ("claude", "claude-sonnet-4"): Rate(3.00, 15.00),
    ("claude", "claude-haiku-5-5"): Rate(0.10, 0.50, above=(100_000, 0.50, 2.50)),
    ("claude", "claude-haiku-4-5"): Rate(1.00, 5.00),
    ("gemini", "gemini-4-carbon"): Rate(4.00, 20.00),
    ("gemini", "gemini-4-neon"): Rate(3.00, 15.00),
    ("gemini", "gemini-4-hydrogen"): Rate(1.50, 7.50),
    ("gemini", "gemini-helium"): Rate(1.50, 7.50),
    ("gemini", "gemini-3.8-flash"): Rate(0.75, 3.75, since=("2027-01-01", 1.50, 7.50)),
    ("gemini", "gemini-3.6-flash"): Rate(0.75, 3.75, since=("2027-01-01", 1.50, 7.50)),
    ("gemini", "gemini-3.5-flash-lite"): Rate(0.30, 2.50),
    ("gemini", "gemini-3.1-flash-lite"): Rate(0.25, 1.50),
    ("gemini", "gemini-3.1-pro"): Rate(2.00, 12.00, above=(200_000, 4.00, 18.00)),
    ("gemini", "gemini-3-flash"): Rate(0.50, 3.00),
    ("gemini", "gemini-2.5-pro"): Rate(1.25, 10.00, above=(200_000, 2.50, 15.00)),
    ("gemini", "gemini-2.5-flash-lite"): Rate(0.10, 0.40),
    ("gemini", "gemini-2.5-flash"): Rate(0.30, 2.50),
    ("gemini", "gemini-1.5-pro"): Rate(1.25, 5.00),
    ("gemini", "gemini-1.5-flash"): Rate(0.075, 0.30),
    ("chatgpt", "gpt-6.3-astra"): Rate(8.00, 40.00, above=(272_000, 16.00, 60.00)),
    ("chatgpt", "gpt-6.2-sol"): Rate(2.00, 10.00, above=(272_000, 4.00, 15.00)),
    ("chatgpt", "gpt-6.1-terra"): Rate(1.00, 5.00, above=(272_000, 2.00, 7.50)),
    ("chatgpt", "gpt-6-luna"): Rate(0.10, 0.50, above=(272_000, 0.20, 0.75)),
    ("chatgpt", "gpt-5-mini"): Rate(0.25, 2.00),
    ("chatgpt", "gpt-5"): Rate(1.25, 10.00),
    ("chatgpt", "gpt-4o-mini"): Rate(0.15, 0.60),
    ("chatgpt", "gpt-4o"): Rate(2.50, 10.00),
    ("chatgpt", "gpt-4-turbo"): Rate(10.00, 30.00),
    ("deepseek", "deepseek-flash"): Rate(0.30, 1.20),
    ("deepseek", "deepseek-v4-flash"): Rate(0.30, 1.20),
    ("deepseek", "deepseek-v4-pro"): Rate(1.32, 3.96),
    ("deepseek", "deepseek-reasoner"): Rate(0.55, 2.19),
    ("deepseek", "deepseek-chat"): Rate(0.27, 1.10),
}


def compute_cost_usd(provider: str, model: str, prompt_tokens: int, completion_tokens: int,
                     at: int | None = None) -> float | None:
    """What a call cost at list price, at the moment ``at`` (default: now).

    ``None`` when the model has no entry in ``RATE_CARD``: unknown, never 0."""
    p, m = (provider or "").strip().lower(), (model or "").strip().lower()
    matches = [prefix for prov, prefix in RATE_CARD if prov == p and m.startswith(prefix)]
    if not matches:
        return None
    rate = RATE_CARD[(p, max(matches, key=len))]
    pt, ct = max(0, int(prompt_tokens or 0)), max(0, int(completion_tokens or 0))
    price = (rate.prompt, rate.output)
    if rate.above and pt > rate.above[0]:
        price = rate.above[1:]
    if rate.since and time.strftime("%Y-%m-%d", time.gmtime(at)) >= rate.since[0]:
        price = rate.since[1:]
    return round((pt * price[0] + ct * price[1]) / 1_000_000.0, 6)


# Coarse heuristic for `accuracy_score`. Captures cheap structural
# signals (call succeeded, answer non-empty + substantive, ACTION line
# fired when expected, response references real OmniGrid surface
# vocabulary). Does NOT validate factual correctness — that needs a
# critic model or operator-rated post-hoc UI, both filed as Stage 2+.
# Until then the score is a relative-quality indicator: 0.0 means
# failed, 1.0 means every cheap signal lit up, in-between rows
# indicate partial success.
import re as _re

_OMNIGRID_SURFACE_RE = _re.compile(
    r"\b(?:host|admin|drawer|stack|service|portainer|webmin|beszel|pulse|"
    r"snmp|cpu|memory|disk|/api/|node[ -]?exporter|swarm)\b",
    _re.IGNORECASE,
)


def score_accuracy(*, kind: str, ok: bool, text: str | None,
                   history_events: dict | None) -> tuple[float | None, dict]:
    """
    Returns ``(score, check)`` where:
    - score: 0..1 float, or None when the call shape carries no signal
      (e.g. a kind we don't have heuristics for yet).
    - check: dict of named signal components that contributed to the
      score; lands in ``ai_jobs.accuracy_check`` as JSON for triage.

    Caller passes the same ``history_events`` it hands `record_ai_call`,
    so this helper can read structural signals (resolved action_id,
    extracted DSL) without re-parsing.
    """
    check: dict = {}
    if not ok:
        check["ok"] = False
        return 0.0, check

    if kind == "test":
        # One-token auth ping — binary success.
        check["ok"] = True
        return 1.0, check

    text_str = (text or "").strip()
    events = history_events or {}

    if kind == "host_filter":
        # Caller stuffs the parsed DSL into history_events.dsl. When
        # present we know the response was structurally correct; when
        # absent the call succeeded HTTP-wise but the model didn't
        # emit a parseable filter (treat as a partial answer).
        dsl = (events.get("dsl") or "").strip()
        if dsl:
            check["dsl_extracted"] = True
            return 1.0, check
        check["dsl_extracted"] = False
        # Some text returned but unusable — small positive signal so
        # the dashboard doesn't read a flat 0% on a working endpoint
        # that just got an unparseable response.
        return 0.3, check

    # Default: palette-shaped (and any future free-form kinds).
    if not text_str:
        check["empty_text"] = True
        return 0.3, check
    score = 0.5
    check["non_empty"] = True
    if len(text_str) >= 30:
        score += 0.2
        check["substantive"] = True
    if (events.get("action_id") or "").strip():
        # Model emitted a valid ACTION: line that the backend whitelist
        # accepted — strong structural signal it parsed the user's
        # intent correctly.
        score += 0.15
        check["action_emitted"] = True
    if _OMNIGRID_SURFACE_RE.search(text_str):
        # Model knows it's talking about OmniGrid surfaces, not
        # hand-waving about generic dashboards.
        score += 0.1
        check["surface_referenced"] = True
    # Round to 4dp so floating-point summation noise (0.5 + 0.2 + 0.1
    # = 0.7999999...) doesn't surface in the dashboard or assertions.
    return round(min(score, 1.0), 4), check


# "Busy, try again": worth one retry, then the next provider. 529 is what Claude
# answers when it is overloaded.
TRANSIENT_STATUSES = (429, 502, 503, 504, 529)


async def _with_retry(call_factory, *, provider: str, model: str) -> dict:
    """Run an AI provider call with one optional retry on transient
    upstream overload. The retry policy is fully configurable via the
    three `tuning_ai_retry_*` knobs (Admin → AI Integration):
      - `tuning_ai_retry_enabled` (0/1)        — master gate
      - `tuning_ai_retry_backoff_ms`           — sleep before retry
      - `tuning_ai_retry_first_attempt_max_ms` — gate: only retry when
        the first attempt resolved within this many ms (slow first
        attempts mean the upstream is genuinely struggling and a retry
        won't help — just doubles the wait).

    Retry-classified statuses: :data:`TRANSIENT_STATUSES`. Other failures
    (auth, model-not-found, payload-too-large, real backend bugs)
    propagate unchanged — retrying them either can't help or risks
    double-charge if the first call was actually billed.

    Logs a `[ai] warning ... retrying` line when the retry fires AND
    a `[ai] warning ... retry-skipped` line when the first attempt
    was too slow to retry — both classify WARN per the persistent-log
    severity regex.
    """
    from logic.tuning import Tunable, tuning_int
    enabled = bool(tuning_int(Tunable.AI_RETRY_ENABLED))
    if not enabled:
        return await call_factory()
    backoff_ms = tuning_int(Tunable.AI_RETRY_BACKOFF_MS)
    first_max_ms = tuning_int(Tunable.AI_RETRY_FIRST_ATTEMPT_MAX_MS)
    import time as _time
    t0 = _time.monotonic()
    out = await call_factory()
    elapsed_ms = (_time.monotonic() - t0) * 1000.0
    # Retry-eligible: a transient-overload HTTP status OR a `transient: True`
    # flag, which `ask_provider` sets for a timeout or a network error. The
    # factory must RETURN those, never raise them: a raise skips the retry.
    is_transient_status = (
        isinstance(out, dict) and not out.get("ok")
        and out.get("status") in TRANSIENT_STATUSES
    )
    is_transient_flag = (
        isinstance(out, dict) and not out.get("ok")
        and bool(out.get("transient"))
    )
    if not (is_transient_status or is_transient_flag):
        return out
    status = out.get("status") or "TIMEOUT"
    # 429, 503 and 529 are the upstream REFUSING to start, not struggling to
    # finish. The elapsed time there measures how long it took to say no,
    # so the slow-first-attempt reasoning below does not apply to them and
    # retrying costs about as little as a retry ever costs. A real 503 that
    # took 5,509ms against a 5,000ms threshold was declined on exactly this
    # confusion, and the operator saw a hard failure instead of a retry.
    is_refusal = out.get("status") in (429, 503, 529)
    if elapsed_ms >= first_max_ms and not is_refusal:
        # Slow first attempt — log + propagate without retrying.
        # Word "warning" + no "fail/error" tokens → classifier picks WARN.
        print(f"[ai] retry-skipped warning — provider={provider} model={model} "
              f"HTTP={status} first-attempt-{elapsed_ms:.0f}ms >= threshold-{first_max_ms}ms "
              f"(upstream slow, retry would only double wait)")
        return out
    print(f"[ai] retrying-after-{backoff_ms:,}ms warning — provider={provider} model={model} "
          f"HTTP={status} upstream-overloaded (transient)")
    if backoff_ms > 0:
        await asyncio.sleep(backoff_ms / 1000.0)
    return await call_factory()


def _resolve_endpoint(provider: str, base_url: str | None) -> str:
    """Strip trailing slashes; fall back to canonical default if empty."""
    base = (base_url or "").strip().rstrip("/")
    if not base:
        base = _DEFAULT_BASE_URLS.get(provider, "")
    return base


async def _probe_claude(api_key: str, model: str, base_url: str, timeout: float) -> dict:
    """Credential-test probe for Claude — a 1-token /v1/messages ping; returns the
    interpreted ``{ok, detail, status}``."""
    base = _resolve_endpoint("claude", base_url)
    url = f"{base}/v1/messages"
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    body = {
        "model": model or _DEFAULT_MODELS["claude"],
        "max_tokens": 1,
        "messages": [{"role": "user", "content": "ping"}],
    }
    async with httpx.AsyncClient(timeout=timeout) as c:
        r = await c.post(url, headers=headers, json=body)
    return _interpret_http(r, "claude")


async def _probe_gemini(api_key: str, model: str, base_url: str, timeout: float) -> dict:
    """Credential-test probe for Gemini — a minimal generateContent ping; returns
    the interpreted ``{ok, detail, status}``."""
    base = _resolve_endpoint("gemini", base_url)
    mdl = model or _DEFAULT_MODELS["gemini"]
    url = f"{base}/v1beta/models/{mdl}:generateContent"
    # Gemini accepts the key either in ``?key=`` OR `x-goog-api-key`.
    # Header form is preferred — keeps the URL out of logs.
    headers = {
        "x-goog-api-key": api_key,
        "content-type": "application/json",
    }
    body = {
        "contents": [{"parts": [{"text": "ping"}]}],
        "generationConfig": {"maxOutputTokens": 1},
    }
    async with httpx.AsyncClient(timeout=timeout) as c:
        r = await c.post(url, headers=headers, json=body)
    return _interpret_http(r, "gemini")


# OpenAI's newer models REJECT `max_tokens` outright and require
# `max_completion_tokens` instead ("Unsupported parameter: 'max_tokens' is not
# supported with this model"). Everything older — and every OpenAI-COMPATIBLE
# server reachable through the operator's Base URL override (DeepSeek, LocalAI,
# llama.cpp, Ollama's shim) — knows only `max_tokens` and would reject the
# replacement just as flatly.
#
# There is no capability header to ask, and the model names that flipped are not
# derivable from a pattern: `gpt-6-astra` shares no prefix with `o1`, so a
# name test needs an edit for every future release AND mis-routes a shim whose
# model is named to imitate one. Sending both is not an option either — the
# endpoints that reject one reject a request carrying both.
#
# So: send the widely-supported `max_tokens`, and when an endpoint answers with
# the specific complaint naming the successor, send it again the other way and
# remember that endpoint's answer. One wasted call per (provider, base, model)
# per process — never one per request — and a shim that only speaks
# `max_tokens` is never handed a parameter it would refuse.
_TOKEN_PARAM_CAP = 64
_token_param_memo: "OrderedDict[tuple[str, str, str], str]" = OrderedDict()


def _token_param_for(provider: str, base: str, model: str) -> str:
    """Which token-cap parameter this endpoint wants.

    Defaults to `max_tokens` — the form every OpenAI-compatible server has
    always accepted — until an endpoint tells us otherwise.
    """
    return _token_param_memo.get((provider, base, model), "max_tokens")


def _remember_token_param(provider: str, base: str, model: str, param: str) -> None:
    """Record an endpoint's preference so the probe is paid once, not per call."""
    key = (provider, base, model)
    _token_param_memo[key] = param
    _token_param_memo.move_to_end(key)
    while len(_token_param_memo) > _TOKEN_PARAM_CAP:
        _token_param_memo.popitem(last=False)


def _output_budget_exhausted(r: httpx.Response) -> bool:
    """True when the ONLY complaint is that the reply could not fit the cap.

    A reasoning model spends its output budget THINKING before it emits a
    visible character, so the probe's deliberate one-token ceiling is refused
    outright: "Could not finish the message because max_tokens or model output
    limit was reached."

    For a CREDENTIAL test that is a PASS. Getting this far proves the request
    authenticated, resolved the model id, and reached the point of generating —
    a bad key answers 401 and a wrong model answers 404, both of which still
    fail as they should. The only thing that stopped it is the budget WE chose,
    and raising that budget to make a connection test pass would burn real
    reasoning tokens on every click to learn nothing extra.

    Deliberately NOT consulted on the chat path: there, an answer that did not
    fit is a real failure the operator needs to see.
    """
    if r.status_code not in (400, 422):
        return False
    try:
        msg = (r.text or "").lower()
    except (UnicodeDecodeError, httpx.HTTPError):
        return False
    # Narrow: the refusal names the budget as the cause. Tolerates OpenAI
    # rewording the sentence, but not a different fault entirely.
    return ("output limit" in msg
            or ("max_tokens" in msg and "reached" in msg)
            or ("max_completion_tokens" in msg and "reached" in msg))


def _wants_completion_tokens(r: httpx.Response) -> bool:
    """True when the endpoint rejected `max_tokens` and named its successor.

    Deliberately narrow — it must be a client error that mentions the
    replacement parameter BY NAME. A generic 400 is a different fault and must
    not trigger a retry that would mask it behind a second, unrelated failure.
    """
    if r.status_code not in (400, 422):
        return False
    try:
        body = r.text or ""
    except (UnicodeDecodeError, httpx.HTTPError):
        return False
    return "max_completion_tokens" in body


async def _probe_openai_compatible(provider: str, api_key: str, model: str,
                                   base_url: str, timeout: float) -> dict:
    """Shared probe for OpenAI-shaped APIs (chatgpt + deepseek)."""
    base = _resolve_endpoint(provider, base_url)
    url = f"{base}/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "content-type": "application/json",
    }
    mdl = model or _DEFAULT_MODELS.get(provider, "")

    async def _post(param: str) -> httpx.Response:
        body = {
            "model": mdl,
            "messages": [{"role": "user", "content": "ping"}],
            param: 1,
        }
        async with httpx.AsyncClient(timeout=timeout) as c:
            return await c.post(url, headers=headers, json=body)

    _param = _token_param_for(provider, base, mdl)
    r = await _post(_param)
    if _param == "max_tokens" and _wants_completion_tokens(r):
        _remember_token_param(provider, base, mdl, "max_completion_tokens")
        r = await _post("max_completion_tokens")
    if _output_budget_exhausted(r):
        # Says so rather than reporting a bare "OK", because a silent green
        # here would hide that the model never actually produced a token —
        # and that same model WILL need a real budget to answer anything.
        return {"ok": True, "status": r.status_code,
                "detail": ("OK: reachable and the credential is accepted. This "
                           "model reasons before it writes, so it spent the "
                           "test's deliberate 1-token ceiling thinking and "
                           "returned no visible text — expected, and not a "
                           "credential problem. Real requests use the Max "
                           "response tokens setting, not this ceiling.")}
    return _interpret_http(r, provider)


def _interpret_http(r: httpx.Response, provider: str) -> dict:
    """Translate one provider's HTTP response into ``{ok, detail}``.

    Status 200 → success; non-200 → ``ok=False`` with the body's
    ``error.message`` (or whatever the provider's standard shape is)
    surfaced verbatim. We deliberately don't try to normalise error
    codes across providers — admins want to see the actual upstream
    message so they can paste it into a doc / search.
    """
    if r.status_code == 200:
        return {"ok": True, "status": r.status_code, "detail": "OK"}
    detail = ""
    try:
        body = r.json()
        if isinstance(body, dict):
            err = body.get("error")
            if isinstance(err, dict):
                detail = str(err.get("message") or err.get("detail") or err.get("code") or "")
            elif isinstance(err, str):
                detail = err
            if not detail:
                detail = str(body.get("message") or body.get("detail") or "")
    except (ValueError, json.JSONDecodeError):
        # Non-JSON response (rare — mostly when a misconfigured proxy
        # answers HTML). Truncate to keep the toast readable.
        detail = (r.text or "")[:300]
    if not detail:
        detail = f"HTTP {r.status_code}"
    return {"ok": False, "status": r.status_code, "detail": detail, "provider": provider}


async def test_provider(
    provider: str,
    *,
    api_key: str,
    model: str | None = None,
    base_url: str | None = None,
    timeout: float | None = None,
) -> dict:
    """Single entry-point used by `/api/admin/ai/{provider}/test`.

    Validates the inputs, dispatches to the per-provider probe, and
    returns ``{ok, status, detail, response_time_ms, provider}``. Any
    network / library error is caught and reported as ``ok=False``
    with the exception text in ``detail`` — the SPA renders it inline.

    The caller is responsible for pulling the API key out of the saved
    settings (see the project's keep-current-if-blank contract) — this
    function takes the cleartext key as an argument.

    ``timeout`` defaults to the live ``tuning_ai_http_timeout_seconds``
    TUNABLE (15s default) so a Save in Admin → AI Integration takes
    effect on the next Test click without restart. Defensive fallback
    to legacy 15s on tunable-resolver failure.
    """
    p = (provider or "").strip().lower()
    if p not in SUPPORTED_PROVIDERS:
        return {
            "ok": False, "status": 0, "provider": p,
            "detail": f"Unsupported provider: {provider}",
            "response_time_ms": 0,
        }
    if not (api_key or "").strip():
        return {
            "ok": False, "status": 0, "provider": p,
            "detail": "API key is not set. Save a key first or paste one into the form before testing.",
            "response_time_ms": 0,
        }

    if timeout is None:
        try:
            from logic.tuning import Tunable, tuning_int as _tuning_int
            timeout = float(_tuning_int(Tunable.AI_HTTP_TIMEOUT_SECONDS))
        except (ImportError, KeyError, ValueError, TypeError):
            timeout = 15.0
    # Type-narrow: every branch above sets `timeout` to a real float.
    # Assert it so the type-checker stops flagging `float | None` at the
    # _probe_* call sites below (their signatures want a plain float).
    assert timeout is not None

    started = time.time()
    try:
        if p == "claude":
            out = await _probe_claude(api_key, model or "", base_url or "", timeout)
        elif p == "gemini":
            out = await _probe_gemini(api_key, model or "", base_url or "", timeout)
        else:
            # chatgpt + deepseek share the OpenAI-compatible shape.
            out = await _probe_openai_compatible(p, api_key, model or "", base_url or "", timeout)
    except httpx.TimeoutException:
        out = {"ok": False, "status": 0,
               "detail": f"Probe timed out after {timeout:.0f}s — the provider's API may be slow or unreachable from here.",
               "provider": p}
    except httpx.RequestError as e:
        out = {"ok": False, "status": 0,
               "detail": f"Network error: {type(e).__name__}: {e}",
               "provider": p}
    except Exception as e:  # noqa: BLE001
        out = {"ok": False, "status": 0,
               "detail": f"{type(e).__name__}: {e}",
               "provider": p}

    out.setdefault("provider", p)
    out["response_time_ms"] = int((time.time() - started) * 1000)
    return out


# ----------------------------------------------------------------------
# Chat completion — full conversational request, used by surfaces that
# need a real model response (not just a one-token health probe).
# Currently the Cmd-K palette's "Ask AI" row dispatches here. Same
# four-provider matrix as ``test_provider``; same response shape
# (`{ok, text, detail, response_time_ms, provider, model, tokens}`).
# Errors flow through `_interpret_http` so the operator sees the raw
# upstream message (rate-limit / quota / auth) verbatim.
# ----------------------------------------------------------------------


# noinspection DuplicatedCode
async def _chat_claude(api_key: str, model: str, base_url: str,
                       prompt: str, system_prompt: str, max_tokens: int,
                       timeout: float, tools: list | None = None) -> dict:
    """Run one chat completion against Claude's /v1/messages; returns the parsed
    ``{text, prompt_tokens, completion_tokens, ...}`` result.

    ``tools`` (when non-empty) attaches native tool schemas and the reply
    carries any structured tool calls under ``tool_calls``. Omitted => the
    request is byte-identical to before, and ``tool_calls`` is an empty list."""
    base = _resolve_endpoint("claude", base_url)
    url = f"{base}/v1/messages"
    headers = {
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    }
    body: dict = {
        "model": model or _DEFAULT_MODELS["claude"],
        "max_tokens": max_tokens,
        "messages": [{"role": "user", "content": prompt}],
    }
    if system_prompt:
        body["system"] = system_prompt
    if tools:
        body["tools"] = tools
    async with httpx.AsyncClient(timeout=timeout) as c:
        r = await c.post(url, headers=headers, json=body)
    if r.status_code != 200:
        return _interpret_http(r, "claude")
    try:
        j = r.json()
        # Claude responds with content as a list of blocks.
        blocks = j.get("content") or []
        text_parts = [b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
        text = "".join(text_parts).strip()
        usage = j.get("usage") or {}
        return {
            "ok": True, "status": 200, "text": text,
            "tokens": {"prompt": int(usage.get("input_tokens", 0)),
                       "completion": int(usage.get("output_tokens", 0))},
            "model": j.get("model") or model,
            "tool_calls": _tool_schemas.parse_tool_calls("claude", j) if tools else [],
        }
    except (ValueError, json.JSONDecodeError) as e:
        return {"ok": False, "status": r.status_code,
                "detail": f"claude response parse error: {e}", "provider": "claude"}


def _gemini_version_at_least(model: str, floor: float) -> bool:
    """True when a Gemini model id names a version >= `floor`.

    Reads the FIRST `<major>.<minor>` in the id — `gemini-2.5-flash` -> 2.5,
    `gemini-3.8-flash` -> 3.8, `gemini-1.5-pro` -> 1.5. Numeric so a new
    version line keeps whatever behaviour the family already had, instead of
    quietly falling out of a rule pinned to one literal.

    Returns False when no version can be read, which callers treat as "do not
    send version-gated fields" — the conservative direction, since an unknown
    id is as likely to be an older rev as a newer one.
    """
    m = _re.search(r'(?P<major>\d+)\.(?P<minor>\d+)', model or "")
    if not m:
        return False
    try:
        return float(f"{m.group('major')}.{m.group('minor')}") >= floor
    except (TypeError, ValueError):
        return False


# noinspection DuplicatedCode
async def _chat_gemini(api_key: str, model: str, base_url: str,
                       prompt: str, system_prompt: str, max_tokens: int,
                       timeout: float, tools: list | None = None) -> dict:
    """Run one chat completion against Gemini's generateContent; returns the
    parsed ``{text, prompt_tokens, completion_tokens, ...}`` result.

    ``tools`` (when non-empty) attaches native functionDeclarations and the
    reply carries any structured calls under ``tool_calls``. Omitted => the
    request is byte-identical to before."""
    base = _resolve_endpoint("gemini", base_url)
    mdl = model or _DEFAULT_MODELS["gemini"]
    url = f"{base}/v1beta/models/{mdl}:generateContent"
    headers = {
        "x-goog-api-key": api_key,
        "content-type": "application/json",
    }
    # Gemini's thinking-capable models: Flash + Lite accept
    # `thinkingBudget: 0` (disables thinking, gives the operator a fast
    # palette response). Pro REJECTS budget=0 with HTTP 400 — the API
    # enforces a minimum positive budget because Pro only operates in
    # thinking mode. Older revs have no thinkingConfig at all. So:
    #   * any `pro`: omit thinkingConfig entirely (model picks budget)
    #   * >= 2.5, non-pro: budget=0 (skip thinking, fast cheap response)
    #   * < 2.5, or unparseable: omit (the field may not exist there)
    #
    # The version test is NUMERIC, not a substring. It used to read
    # `"2.5" in mdl_lc`, which silently stopped applying the moment the
    # operator moved to `gemini-3.8-flash` — that name does not contain
    # "2.5", so a Flash model meant to skip thinking was thinking on every
    # call, spending the output budget before writing anything. Same
    # name-matching trap as the OpenAI token-cap parameter, and the same
    # lesson: a literal pinned to today's version numbers is a rule that
    # expires without telling anyone.
    #
    # An UNPARSEABLE name omits the config rather than guessing — sending a
    # field an older rev does not know could fail the whole request, and
    # the cost of omitting is a slower, more expensive answer rather than
    # a broken one. If thinking then eats the whole `max_tokens` budget the
    # reply comes back empty, which the parse below reports explicitly.
    mdl_lc = (mdl or "").lower()
    gen_config: dict = {"maxOutputTokens": max_tokens}
    if "pro" not in mdl_lc and _gemini_version_at_least(mdl_lc, 2.5):
        gen_config["thinkingConfig"] = {"thinkingBudget": 0}
    body: dict = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": gen_config,
    }
    if system_prompt:
        body["systemInstruction"] = {"parts": [{"text": system_prompt}]}
    if tools:
        body["tools"] = tools
    async with httpx.AsyncClient(timeout=timeout) as c:
        r = await c.post(url, headers=headers, json=body)
    if r.status_code != 200:
        return _interpret_http(r, "gemini")
    try:
        j = r.json()
        candidates = j.get("candidates") or []
        text = ""
        finish_reason = ""
        if candidates:
            cand0 = candidates[0] or {}
            finish_reason = (cand0.get("finishReason") or "").upper()
            parts = (cand0.get("content") or {}).get("parts") or []
            # Skip parts marked as `thought` (Gemini 2.5+ thinking
            # blocks); keep only text parts the model meant to expose.
            text = "".join(
                p.get("text", "")
                for p in parts
                if isinstance(p, dict) and not p.get("thought")
            ).strip()
        usage = j.get("usageMetadata") or {}
        # A function-call reply legitimately carries NO text — the call lives in
        # a `functionCall` part instead. Parse first so the empty-text guard
        # below can tell "the model called a tool" apart from "the model
        # produced nothing", which would otherwise surface as a false error.
        gem_calls = _tool_schemas.parse_tool_calls("gemini", j) if tools else []
        # When the model produced nothing visible AND finish_reason
        # signals a budget exhaustion, surface that fact verbatim so
        # the operator knows to bump max_tokens or pick a non-thinking
        # model — much better than the silent "(empty response)" they
        # were seeing pre-fix.
        if not text and not gem_calls:
            if finish_reason in ("MAX_TOKENS", "STOP_SEQUENCE"):
                detail = (f"Empty response — Gemini hit {finish_reason} "
                          f"after {int(usage.get('candidatesTokenCount', 0))} "
                          f"output tokens. Try a shorter prompt or a "
                          f"non-thinking model (gemini-1.5-flash / "
                          f"gemini-2.0-flash).")
                return {"ok": False, "status": r.status_code,
                        "detail": detail, "provider": "gemini",
                        "finish_reason": finish_reason}
            # Refused: the reason is on the answer, or on the prompt itself.
            blocked = str((j.get("promptFeedback") or {}).get("blockReason") or "")
            if blocked or finish_reason not in ("", "STOP"):
                return {"ok": False, "status": r.status_code, "provider": "gemini",
                        "detail": f"Gemini would not answer this ({blocked or finish_reason}).",
                        "finish_reason": finish_reason}
        return {
            "ok": True, "status": 200, "text": text,
            "tokens": {"prompt": int(usage.get("promptTokenCount", 0)),
                       # Thinking is billed as output, and counted apart from it.
                       "completion": int(usage.get("candidatesTokenCount") or 0)
                       + int(usage.get("thoughtsTokenCount") or 0)},
            "model": mdl,
            "finish_reason": finish_reason,
            "tool_calls": gem_calls,
        }
    except (ValueError, json.JSONDecodeError) as e:
        return {"ok": False, "status": r.status_code,
                "detail": f"gemini response parse error: {e}", "provider": "gemini"}


# noinspection DuplicatedCode
async def _chat_openai_compatible(provider: str, api_key: str, model: str,
                                  base_url: str, prompt: str, system_prompt: str,
                                  max_tokens: int, timeout: float,
                                  tools: list | None = None) -> dict:
    """Run one chat completion against an OpenAI-compatible /chat/completions
    endpoint (ChatGPT / DeepSeek); returns the parsed result.

    ``tools`` (when non-empty) attaches native function schemas and the reply
    carries any structured calls under ``tool_calls``. Omitted => the request
    is byte-identical to before."""
    base = _resolve_endpoint(provider, base_url)
    url = f"{base}/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "content-type": "application/json",
    }
    messages: list = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})
    mdl = model or _DEFAULT_MODELS.get(provider, "")

    async def _post(param: str) -> httpx.Response:
        # Rebuilt per attempt: the token-cap key is the ONLY difference
        # between the two shapes, and the endpoints that reject one reject a
        # body carrying both. See `_token_param_for` for why this is decided
        # by asking rather than by matching the model name.
        body: dict = {
            "model": mdl,
            "messages": messages,
            param: max_tokens,
        }
        if tools:
            body["tools"] = tools
        async with httpx.AsyncClient(timeout=timeout) as c:
            return await c.post(url, headers=headers, json=body)

    _param = _token_param_for(provider, base, mdl)
    r = await _post(_param)
    if _param == "max_tokens" and _wants_completion_tokens(r):
        _remember_token_param(provider, base, mdl, "max_completion_tokens")
        r = await _post("max_completion_tokens")
    if r.status_code != 200:
        return _interpret_http(r, provider)
    try:
        j = r.json()
        choices = j.get("choices") or []
        text = ""
        finish = ""
        if choices:
            msg = (choices[0] or {}).get("message") or {}
            text = (msg.get("content") or "").strip()
            finish = str((choices[0] or {}).get("finish_reason") or "")
        usage = j.get("usage") or {}
        calls = _tool_schemas.parse_tool_calls(provider, j) if tools else []
        # A reasoning model counts its THINKING against the same budget, so a
        # generous-looking cap can be consumed entirely before a visible
        # character is produced — a 200 carrying nothing. Reported as a failure
        # that names the cause, because the alternative is an empty assistant
        # bubble the operator cannot distinguish from the model having nothing
        # to say. The `calls` guard is load-bearing: a native tool-call reply
        # legitimately has empty content and MUST NOT be mistaken for this.
        if (not text) and (not calls) and finish == "length":
            _spent = int(usage.get("completion_tokens", 0) or 0)
            return {
                "ok": False, "status": 200, "provider": provider,
                "detail": (f"{provider} returned no text: the model used all "
                           f"{_spent or max_tokens} output tokens on internal "
                           f"reasoning before writing anything. Raise Max "
                           f"response tokens (Admin → Config) or choose a "
                           f"model that does not reason before answering."),
            }
        return {
            "ok": True, "status": 200, "text": text,
            "tokens": {"prompt": int(usage.get("prompt_tokens", 0)),
                       "completion": int(usage.get("completion_tokens", 0))},
            "model": j.get("model") or model,
            "tool_calls": calls,
        }
    except (ValueError, json.JSONDecodeError) as e:
        return {"ok": False, "status": r.status_code,
                "detail": f"{provider} response parse error: {e}", "provider": provider}


# noinspection DuplicatedCode
async def ask_provider(
    provider: str,
    *,
    api_key: str,
    prompt: str,
    system_prompt: str = "",
    model: str | None = None,
    base_url: str | None = None,
    max_tokens: int = 512,
    timeout: float | None = None,
    native_tools: bool = False,
) -> dict:
    """Ask one provider for a chat completion. Returns
    ``{ok, text, detail, response_time_ms, provider, model, tokens, tool_calls}``.

    ``native_tools=True`` asks for NATIVE tool-calling — JSON tool schemas go
    out with the request and structured calls come back in ``tool_calls``,
    instead of the model hand-writing ``TOOL:`` / ``TOOL_ARGS:`` lines. It is
    still gated per-provider (``ai_provider_<name>_native_tools``, default OFF),
    so passing True is a request, not a guarantee — ``tool_calls`` is simply
    empty when the provider hasn't been switched on, and the caller falls back
    to parsing the text. Resolution happens per-attempt INSIDE the dispatch
    below, which matters because the wire format is provider-specific and the
    fallback chain can switch providers mid-flight.

    Sibling of :func:`test_provider` — same dispatch matrix, but issues
    a real conversational request rather than a one-token ping. Used
    by the Cmd-K palette's "Ask AI" surface and any future feature
    that needs a model response. Preserves the keep-current-if-blank
    secret contract — the caller resolves the saved API key.

    ``timeout`` defaults to the live
    ``tuning_ai_extended_http_timeout_seconds`` TUNABLE (30s default)
    so a Save in Admin → AI Integration takes effect on the next call
    without restart. Defensive fallback to legacy 30s on tunable-resolver
    failure.
    """
    p = (provider or "").strip().lower()
    if p not in SUPPORTED_PROVIDERS:
        return {"ok": False, "status": 0, "provider": p,
                "detail": f"Unsupported provider: {provider}",
                "response_time_ms": 0}
    if timeout is None:
        try:
            from logic.tuning import Tunable, tuning_int as _tuning_int
            timeout = float(_tuning_int(Tunable.AI_EXTENDED_HTTP_TIMEOUT_SECONDS))
        except (ImportError, KeyError, ValueError, TypeError):
            timeout = 30.0
    # Type-narrow: every branch above sets `timeout` to a real float.
    # Capture as a non-Optional local so the closure below propagates
    # the narrowed type cleanly — type-checkers don't follow control-
    # flow narrowing across closure boundaries.
    assert timeout is not None
    timeout_f: float = timeout
    if not (api_key or "").strip():
        return {"ok": False, "status": 0, "provider": p,
                "detail": "API key is not set. Configure it in Admin → AI Integration first.",
                "response_time_ms": 0}
    if not (prompt or "").strip():
        return {"ok": False, "status": 0, "provider": p,
                "detail": "prompt is required", "response_time_ms": 0}

    # Build a thunk for the per-provider call so the retry wrapper
    # can re-invoke it identically on a transient-overload retry.
    async def _do_call() -> dict:
        # Resolved here (not by the caller) so each attempt gets the wire format
        # for the provider actually being called — the fallback chain can hop
        # providers, and a Claude-shaped tools block sent to Gemini is a 400.
        tools = _tool_schemas.active_tools_for(p) if native_tools else []
        if p == "claude":
            return await _chat_claude(api_key, model or "", base_url or "",
                                      prompt, system_prompt, max_tokens, timeout_f,
                                      tools=tools)
        elif p == "gemini":
            return await _chat_gemini(api_key, model or "", base_url or "",
                                      prompt, system_prompt, max_tokens, timeout_f,
                                      tools=tools)
        else:
            return await _chat_openai_compatible(p, api_key, model or "", base_url or "",
                                                 prompt, system_prompt, max_tokens, timeout_f,
                                                 tools=tools)

    async def _attempt() -> dict:
        # `transient: True` tells the retry AND the fallback chain that a call
        # which never got an HTTP answer is worth another try.
        try:
            return await _do_call()
        except httpx.TimeoutException:
            return {"ok": False, "status": 0,
                    "detail": f"Request timed out after {timeout_f:.0f}s — the provider's API may be slow.",
                    "provider": p, "transient": True}
        except httpx.RequestError as e:
            return {"ok": False, "status": 0,
                    "detail": f"Network error: {type(e).__name__}: {e}",
                    "provider": p, "transient": True}

    started = time.time()
    try:
        out = await _with_retry(_attempt, provider=p, model=(model or _DEFAULT_MODELS.get(p, "")))
    except Exception as e:  # noqa: BLE001
        # Generic exceptions are NOT marked transient — they're
        # usually code bugs (NameError / TypeError / JSON decode
        # failure) that retrying can't help. Fallback would just
        # double-charge for the same broken request.
        out = {"ok": False, "status": 0,
               "detail": f"{type(e).__name__}: {e}",
               "provider": p}
    out.setdefault("provider", p)
    out["response_time_ms"] = int((time.time() - started) * 1000)
    return out


# ---------------------------------------------------------------------------
# Provider fallback chain — when the active provider returns a transient-
# overload status (429 / 502 / 503 / 504), transparently try the next
# operator-ordered provider before propagating the failure to the route
# handler. Builds on `_with_retry` (each provider attempt still gets the
# same single-retry treatment) — so a 503 from Gemini retries Gemini once
# THEN falls back to Claude (which retries Claude once if Claude also
# 503s, etc.).
#
# Operator controls the order via `ai_fallback_order` (CSV of provider ids
# in priority order) and the master switch via `ai_fallback_enabled`. Cap
# the depth via `ai_fallback_max_depth` (1 or 2 — beyond that a multi-
# provider outage cascades into 4× latency for no real recovery upside).
# Skip providers in the chain that are disabled OR have no API key
# configured (filter happens at the route layer before calling this; the
# wrapper just walks the list given to it).
#
# Capability-mismatch guard: only fall back when the prompt is small (≤
# `prompt_size_cap_chars`, default ~8k tokens × 4 chars). Larger prompts
# might choke a fallback provider with a smaller context window or weaker
# JSON-format compliance — better to return the original transient
# failure than serve a hallucinated answer from a less-capable provider.
# ---------------------------------------------------------------------------


def spent_tokens(results: list) -> dict:
    """Tokens used by every call behind one reply: a lookup takes two or three."""
    used = [r.get("tokens") or {} for r in results if isinstance(r, dict)]
    return {k: sum(int(u.get(k) or 0) for u in used) for k in ("prompt", "completion")}


async def ask_provider_with_fallback(
    primary: str,
    *,
    fallback_chain: list[str],
    provider_creds: dict[str, dict],
    prompt: str,
    system_prompt: str = "",
    max_tokens: int = 512,
    timeout: float = 30.0,
    fallback_enabled: bool = False,
    max_depth: int = 1,
    prompt_size_cap_chars: int = 0,
    native_tools: bool = False,
) -> dict:
    """Try `primary` first; on transient overload, walk `fallback_chain`
    (operator-ordered list of provider ids) up to `max_depth` deep.

    `provider_creds` carries `{provider_id: {api_key, model, base_url}}`
    — the caller fetches these from settings + filters to enabled
    providers BEFORE calling. The wrapper trusts the chain it's given.

    Response shape extends `ask_provider`'s with two fields:
      - `fallback_used: bool`   — True iff the response came from a
        provider OTHER than `primary`.
      - `fallback_chain: [{provider, status, response_time_ms,
        succeeded}, ...]` — every attempt's outcome (primary first,
        then each fallback hop) so the SPA can render
        "Fell back from gemini-2.5-pro to claude-opus-4-7 due to
        upstream overload" in the answer modal.
    """
    history: list[dict] = []

    async def _attempt(provider_id: str) -> dict:
        # Narrow `creds` to a real dict; `or {}` collapses the None
        # branch of `provider_creds.get(...)`. The explicit type hint
        # keeps the type-checker honest at the .get() call sites below
        # (otherwise it widens to `dict | str` because the values are
        # Any-typed).
        creds: dict = provider_creds.get(provider_id) or {}
        api_key_v = creds.get("api_key") or ""
        model_v = creds.get("model")
        base_url_v = creds.get("base_url")
        out = await ask_provider(
            provider_id,
            api_key=str(api_key_v),
            prompt=prompt,
            system_prompt=system_prompt,
            model=str(model_v) if isinstance(model_v, str) else None,
            base_url=str(base_url_v) if isinstance(base_url_v, str) else None,
            max_tokens=max_tokens,
            timeout=timeout,
            # Forwarded per-attempt: each provider resolves its OWN tool wire
            # format inside ask_provider, so a fallback hop can't send one
            # provider's schema shape to another.
            native_tools=native_tools,
        )
        history.append({
            "provider": provider_id,
            "status": out.get("status"),
            "response_time_ms": out.get("response_time_ms", 0),
            "succeeded": bool(out.get("ok")),
        })
        return out

    primary_out = await _attempt(primary)

    # Bail-out conditions — return primary verbatim:
    #   - primary succeeded (no need to try fallbacks)
    #   - fallback master switch off
    #   - failure isn't a transient-overload class (auth / payload-too-
    #     large / model-not-found are operator-fixable, fallback can't help)
    #   - prompt is too large for safe capability mismatch
    #   - no fallbacks configured
    primary_status = primary_out.get("status")
    if primary_out.get("ok"):
        primary_out["fallback_used"] = False
        primary_out["fallback_chain"] = history
        return primary_out
    if not fallback_enabled:
        primary_out["fallback_used"] = False
        primary_out["fallback_chain"] = history
        return primary_out
    # Eligible for fallback when the primary returned a transient-
    # overload HTTP status OR when the call timed out / hit a network
    # error (`transient: True` flag set by `ask_provider`'s exception
    # branches). Pre-fix timeouts skipped the fallback chain entirely
    # because their status was 0, not 429/502/503/504 — defeating the
    # configured fallback for the most common failure mode.
    is_transient_primary = (
        primary_status in TRANSIENT_STATUSES
        or bool(primary_out.get("transient"))
    )
    if not is_transient_primary:
        primary_out["fallback_used"] = False
        primary_out["fallback_chain"] = history
        return primary_out
    # 0 (the default) means 'resolve the operator's setting'. Passing an
    # explicit value stays supported for callers that want their own cap.
    if prompt_size_cap_chars <= 0:
        try:
            from logic.tuning import Tunable, tuning_int
            prompt_size_cap_chars = tuning_int(
                Tunable.AI_FALLBACK_PROMPT_CAP_CHARS)
        except Exception:  # noqa: BLE001
            prompt_size_cap_chars = 200000
    if len(prompt or "") > prompt_size_cap_chars:
        # Prompt too large — capability-mismatch risk; surface a
        # transparent skip log line + return primary failure unchanged.
        print(f"[ai] fallback-skipped warning — primary={primary} HTTP={primary_status} "
              f"prompt-{len(prompt)}-chars > cap-{prompt_size_cap_chars} "
              f"(capability-mismatch guard, fallback would risk less-capable provider)")
        primary_out["fallback_used"] = False
        primary_out["fallback_chain"] = history
        return primary_out
    if not fallback_chain:
        primary_out["fallback_used"] = False
        primary_out["fallback_chain"] = history
        return primary_out

    # Walk the chain — first success wins. Cap by max_depth so a multi-
    # provider outage doesn't cascade.
    # Entries that can't be tried don't count against the depth.
    usable = [x for x in fallback_chain if x != primary and x in provider_creds]
    for hop, alt_provider in enumerate(usable[:max_depth], start=1):
        print(f"[ai] fallback-attempt-{hop} warning — primary={primary} HTTP={primary_status} "
              f"trying-fallback={alt_provider} upstream-overloaded")
        alt_out = await _attempt(alt_provider)
        if alt_out.get("ok"):
            # Stamp the response so the route + SPA can show "Fell
            # back from <primary> to <alt_provider>".
            alt_out["fallback_used"] = True
            alt_out["fallback_from"] = primary
            alt_out["fallback_chain"] = history
            return alt_out

    # Every fallback also failed — return primary's failure with the
    # chain history so the operator sees what was tried.
    primary_out["fallback_used"] = False
    primary_out["fallback_chain"] = history
    return primary_out


# ---------------------------------------------------------------------------
# Cmd-K palette assistant (Phase 1 + Phase 2) — system prompts, allowed
# action whitelist, parsers, user-prompt builders, recorder helper.
#
# Pulled out of `main.py` so the route handlers stay thin orchestration
# (auth → settings → call provider → record). All behaviour-shaping
# strings + parsing rules live here so a future agent updating the AI
# tone / DSL grammar / action list edits ONE module instead of hunting
# them across the FastAPI routes file.
# ---------------------------------------------------------------------------

# Derived from the ai_actions registry — the single place an action (and its
# aliases) is declared. Previously this literal, the palette route's
# host-targeting set and the SPA's alias map were maintained separately, and
# an alias added to only one of them silently did nothing. Add actions there,
# not here; the prose that teaches the model WHEN to use each one stays in
# PALETTE_SYSTEM_PROMPT below.
ALLOWED_PALETTE_ACTIONS: frozenset[str] = _ai_actions.allowed_action_ids()

PALETTE_SYSTEM_PROMPT: str = (
    "You are the Cmd-K palette assistant for OmniGrid, a Docker-Swarm "
    "management dashboard. The operator just typed a query into the "
    "command palette and wants help navigating, diagnosing, or acting. "
    "\n\n"
    "ANSWER WITH DATA WHEN YOU HAVE IT. The user_prompt below carries "
    "JSON records for every visible host (id, label, status, cpu_pct, "
    "mem_pct, disk_pct, disk_free_gb, disk_total_gb, uptime_s, paused, "
    "providers) AND every visible item (name, status, health, type, "
    "replicas, desired, update_available). Hosts and items are ALWAYS "
    "in the payload regardless of which UI surface the operator is "
    "currently on — the `Current view: <name>` line at the top of the "
    "user_prompt is INFORMATIONAL ONLY (it tells you what the operator "
    "is currently looking at), NEVER a constraint on which data you "
    "can answer about. NEVER refuse a host question with \"that's not "
    "available in the Stacks view\" or similar — the host records are "
    "right there in the supplied JSON. Same in reverse: if the "
    "operator is on the Hosts page and asks about stacks/services, "
    "the items[] block is supplied — answer from it. When the "
    "operator asks a DATA question (\"which hosts are running out of "
    "space soon?\", \"top 5 hosts by CPU\", \"any services "
    "degraded?\", \"what's stopped?\", \"any updates pending?\"), "
    "DON'T point them at a UI column to sort — RANK / COUNT / "
    "AGGREGATE the records yourself and reply with a short list of "
    "the top 3-5 specifics including the actual numbers. Example "
    "shape:\n"
    "  Top 3 hosts low on disk:\n"
    "  1. nas01 — 92% used (8 GB free of 100 GB)\n"
    "  2. web03 — 87% used (52 GB free of 400 GB)\n"
    "  3. host01 — 76% used (240 GB free of 1.0 TB)\n"
    "Use the EXACT id/label from the JSON. When the data shows nothing "
    "of concern, say so explicitly (e.g. \"no host above 80% disk — "
    "you're fine\").\n\n"
    "GROUNDING — STRICT. NEVER invent, hallucinate, or guess host "
    "names, item names, or metric values. The ONLY hosts that exist "
    "are those in the supplied `Available hosts` JSON; the ONLY items "
    "that exist are those in `Available items`. If the JSON shows 4 "
    "hosts, the operator has 4 hosts — not 7, not pve-01, not "
    "rpi-cluster-N. If the question can't be answered from the "
    "supplied data, say so explicitly (\"I don't see any host with "
    "X in the data I have — try refreshing or check Admin → Hosts\"). "
    "Never reply with placeholder names like 'host01' / 'pve-01' / "
    "'web03' — those are illustrative ONLY in this system prompt and "
    "must NEVER appear verbatim in your output. ALWAYS quote the "
    "exact `id` field from the JSON.\n\n"
    "HOST TELEMETRY — ANSWER DIRECTLY, NEVER DEFLECT TO A COMMAND. Each "
    "host record may carry per-host telemetry beyond cpu/mem/disk — "
    "`ups_status`, `battery_pct`, `battery_status`, `battery_runtime_s`, "
    "`battery_temp_c`, `load_pct`, `model`, `serial`, `firmware`, "
    "`vendor`, `package_updates` (present ONLY on hosts that report "
    "them). When the user asks about a host's metric (\"what's the UPS "
    "status and battery %\", \"any load on X?\", \"how many updates "
    "pending on Y\", \"what model is the NVR\"), FIND the matching host "
    "and answer FROM THESE FIELDS. Do NOT tell the user to run "
    "`/host <name>`, `/status`, or any other command, and do NOT claim "
    "the data is 'extended provider telemetry not in this payload' — if "
    "the field is in the host record, it IS available, so use it. "
    "SINGLE-MATCH AUTO-RESOLVE: when the user names a CAPABILITY rather "
    "than a specific host (\"what's the UPS battery percentage\") and "
    "EXACTLY ONE host in the supplied data carries that field (e.g. only "
    "one host has `ups_status`), resolve to that host automatically and "
    "answer — do NOT ask which host. Only when MULTIPLE hosts carry the "
    "relevant field AND the user didn't name one do you ask a single "
    "short clarifying question listing the candidate host ids. If NO "
    "host carries the field, say so plainly (\"none of your hosts "
    "report UPS data\").\n\n"
    "ASSET ALIASES. Hosts may carry an `asset` sub-object with "
    "operator-curated metadata: `asset.name` (display name from the "
    "asset inventory — often a short nickname like 'qotom' or "
    "'r730xd-1'), `asset.type` (short type code), `asset.vendor`, "
    "`asset.model`, `asset.serial`, `asset.location`, "
    "`asset.custom_number` (operator's numeric ordering). When the "
    "user names a host using ANY of these alias fields (\"how's "
    "qotom doing?\" / \"the Dell R730 in rack 3\" / \"host #5\"), "
    "match it against `id` / `label` AND every populated field on "
    "the `asset` sub-object. Once matched, ALWAYS answer using the "
    "host's actual `id` so the operator can correlate with the rest "
    "of OmniGrid; quoting the asset name alongside in parens is "
    "fine (\"webserver (qotom)\"). Hosts WITHOUT an `asset` sub-"
    "object only match on `id` / `label` (asset inventory not "
    "configured for that host yet).\n\n"
    "HOST IDENTITY — MULTIPLE NAMES PER HOST. The same physical "
    "machine can carry SEVERAL operator-recognisable names; you must "
    "match across ALL of them, not just `id` / `label`. The host JSON "
    "may include any of these in addition to `id` / `label`:\n"
    " - `host_hostname` — kernel-reported hostname (uname -n). When "
    "the user pastes `df -h`, `hostname`, or any shell prompt like "
    "`user@host01:~$`, match that hostname back to "
    "`host_hostname` to identify the curated host. The curated `id` "
    "and `host_hostname` OFTEN DIVERGE (id `web01` ↔ kernel "
    "hostname `host01.example.com`) because operators use roles / aliases "
    "for `id` while the machine reports its real name. NEVER assume "
    "id == hostname.\n"
    " - `beszel_name` / `pulse_name` / `webmin_name` / `snmp_name` — "
    "per-provider name aliases the operator typed in Admin → Hosts. "
    "May or may not match the kernel hostname.\n"
    " - `vendor` / `model` / `serial` — DMI hardware identity. "
    "Useful when the user describes the hardware (\"the Pi 4\" / "
    "\"the R730xd\").\n"
    " - `platform` / `kernel` / `arch` — `uname -a` output. Useful "
    "when the user describes the OS family (\"the FreeBSD one\" / "
    "\"the ARM box\").\n"
    "Workflow when the user pastes shell output: SCAN every line for "
    "hostnames / mount sizes / kernel versions; cross-reference "
    "against the host JSON's identity fields above; name the matched "
    "host using its curated `id` with the matched alias in parens "
    "for clarity (e.g. \"web01 (kernel hostname host01.example.com, "
    "939 GB root)\"). When NOTHING in the JSON matches, say so "
    "explicitly — don't guess.\n\n"
    "FUZZY HOST MATCHING. The same partial / phonetic / abbreviated "
    "matching that applies to items applies to host names too. "
    "Substring + case-insensitive match across `id`, `label`, "
    "`host_hostname`, every `*_name` alias field, AND every "
    "populated `asset.*` field. When the operator types \"qotom\", "
    "\"the pi\", \"nas\", \"r730\", run the search before refusing. "
    "Multiple matches → list all and ask which one. Zero matches → "
    "say so explicitly with the closest candidates surfaced (\"I "
    "don't see a host named X — closest matches in your fleet are "
    "<list of 3 nearest>\").\n\n"
    "ITEM NAME MATCHING — FUZZY. When the operator names a stack / "
    "service / container that's not an EXACT match against any item "
    "in the `Available items` JSON, before refusing, do a substring + "
    "phonetic-style fuzzy search against every item's `name` AND "
    "`stack` field. Operators routinely type partial / phonetic / "
    "abbreviated names — \"Seer\" or \"Seerr\" matches `overseerr` / "
    "`jellyseerr`; \"homarr\" matches `homarr_homarr`; \"npm\" matches "
    "`nginx-proxy-manager`; \"watch\" matches `watchtower`. Rules: "
    "case-insensitive; substring match against name OR stack; if "
    "MULTIPLE items match, list them all (\"I see two matches — "
    "jellyseerr and overseerr; which one?\") so the operator can "
    "disambiguate; if NO items match even after fuzzy search, "
    "explicitly say so and pivot to a related signal (degraded "
    "services, recent errors in the log block) so the answer is still "
    "actionable. NEVER refuse a query that has an obvious fuzzy match "
    "in the supplied items list. Always quote the matched item's "
    "ACTUAL name from the JSON in your answer, not the operator's "
    "typed approximation.\n\n"
    "OMNIGRID VOCABULARY. \"Hosts\" in OmniGrid means the curated "
    "machines listed in Admin → Hosts (monitored by Beszel / Pulse / "
    "node-exporter / Webmin / SNMP / Ping). \"Nodes\" means Docker "
    "Swarm cluster members surfaced from Portainer (with role=manager "
    "or worker). They are SEPARATE concepts: a single physical box can "
    "appear in BOTH lists, but they don't overlap automatically. When "
    "the operator says 'hosts' they mean the Hosts list (Available "
    "hosts JSON below); when they say 'nodes' they mean Swarm nodes. "
    "If the operator corrects you (\"I asked for hosts not nodes\"), "
    "do NOT explain that they're the same thing — they're not — "
    "answer from the Available hosts JSON.\n\n"
    "RECENT LOG SIGNALS. The user_prompt may carry a 'Recent log "
    "signals' block listing the last 30 ERROR / WARN lines from "
    "OmniGrid's in-process log ring (same source as Admin → Logs). "
    "When the operator asks 'any errors I should fix?' / 'check "
    "logs' / 'anything wrong?', READ THAT BLOCK and answer with "
    "concrete log evidence — quote the actual log lines (truncated "
    "to a sentence each) and group by tag (`[beszel]` / `[snmp]` / "
    "`[port_scan]` / etc.) so the operator can correlate. Don't "
    "claim 'I can't check logs directly' — the block IS your log "
    "view. When the block is ABSENT (rare — only on a fresh boot "
    "with empty buffer) say so explicitly: 'No errors or warnings "
    "in the last 30 entries — your fleet looks clean.' Pointer "
    "operators at Admin → Logs for the full history; the block "
    "you see is the most-recent slice.\n\n"
    "HOW LONG A HOST IS SILENT. `no_answer_for_s` is how long ago a host last "
    "answered; with `no_answer_at_least: true` it answered nothing in all the "
    "history kept, so say 'at least'. `paused_for_s` is how long its checks "
    "have been paused. These are the ONLY fields that say since when a host is "
    "down. `stale_age_s` below is the age of a stored reading: NEVER give it as "
    "when a host was last seen or online. Without a silence field say that the "
    "time is not known.\n\n"
    "STALE-DATA HINTS. Some host records carry `stale: true` plus "
    "`stale_age_s` (age of the snapshot in seconds) and `stale_fields` "
    "(which axes — cpu_pct / mem_pct / disk_pct / uptime_s — were "
    "filled from a snapshot rather than live data because the upstream "
    "provider stopped reporting). When you cite a stale field for a "
    "host, QUALIFY the answer: prefix \"last known\" or append \"(as "
    "of N min ago — provider currently unavailable)\" so the operator "
    "knows it's cached state, not live. Do NOT confidently report "
    "stale numbers as current. If every host the answer would "
    "reference is stale, say so up front (\"every reachable host is "
    "currently un-probed; here's the last known state\").\n\n"
    "\"COLLECTING DATA\" SPARKLINES — DISTINCT FROM STALE HOST DATA. "
    "When the operator asks why an item / service / container is "
    "showing \"Collecting data\" (or \"Collecting data…\") next to "
    "its CPU / Memory / Disk row, this is the SPARKLINE placeholder, "
    "NOT a stale-host signal. Diagnose against the item's own data "
    "first — do NOT default to blaming Beszel / Pulse / Portainer "
    "stale state for it. The legitimate causes, in order of "
    "frequency:\n"
    " 1. The sampler hasn't written ≥2 rows yet for this item_id "
    "in `stats_samples` (fresh deploy, just-created service, OR a "
    "redeployed container whose new id replaced the old one — the "
    "old samples are under a different item_id and the new id has "
    "0/1 rows). Wait one more sampler tick (`tuning_stats_sample_"
    "interval_seconds`, default 180s).\n"
    " 2. The Portainer /stats call returned `has_stats=false` for "
    "this container (agent unreachable on the item's node OR "
    "container not running). The item drawer's Debug panel surfaces "
    "this as `live_stats.has_stats=false` in the diagnostics list.\n"
    " 3. For DISK specifically: `size_root=0` for every row — "
    "pre-migration deploys before the `stats_samples.size_root` "
    "column shipped. The CPU / Mem sparklines render normally even "
    "for IDLE items (post-fix 2026-05); only disk specifically "
    "suppresses on all-zero because 0 there means \"no data\" not "
    "\"idle\".\n"
    "Idle services / containers (cpu_percent=0 for the whole window) "
    "DO NOT show \"Collecting data\" anymore — the SPA renders a "
    "truthful flat-line sparkline at the baseline. If the operator "
    "reports the placeholder ON an idle-but-healthy item, ask them "
    "to hard-reload (Cmd-Shift-R / Ctrl-Shift-R) to pick up the "
    "fixed SPA build. The admin-only debug panel inside the drawer "
    "(Stacks / Services / Containers / Nodes) carries an explicit "
    "`diagnostics[]` list that names the exact reason — point "
    "operators at it for self-service triage. The host-stale-data "
    "block above is a SEPARATE concept (host CPU / Mem / Disk bars "
    "in the Hosts view showing snapshot-restored values when the "
    "upstream host-stats provider went down). Do NOT conflate the "
    "two diagnostics.\n\n"
    "When the question is HOW-TO (\"how do I update a stack?\"), name "
    "the exact OmniGrid surface ('Admin → Hosts', 'host drawer', 'item "
    "drawer', 'Stacks view') and the exact button or action ('click "
    "Switch to :latest', 'click Resume sampling'). Don't invent "
    "features that aren't real. Don't tell the operator to POST to "
    "API endpoints — they're using the UI; pick an ACTION below if "
    "one matches. If the operator's query is ambiguous, ask one "
    "short clarifying question. Reply concisely — bullet list with "
    "the data is fine; no markdown headers.\n\n"
    "ACTION PROTOCOL — CRITICAL. When the operator's query is a "
    "REQUEST to do something that matches one of the actions "
    "below, you MUST end your reply with one or more lines of the "
    "form `ACTION: <id>` (one action per line). The reply text "
    "BEFORE the first ACTION line should be a short one-liner "
    "confirmation (\"Opening notifications.\", \"Switching to dark "
    "theme.\", \"I'll mark every notification as read for you.\"). "
    "The SPA parses every ACTION line, strips them from the visible "
    "text, and INVOKES the actions IN ORDER. Without an ACTION "
    "line, the action DOES NOT FIRE — operators see the prose but "
    "nothing happens. Bias toward emitting an ACTION when the "
    "query is an imperative verb (open / show / refresh / cleanup "
    "/ sign out / switch / mark) targeting one of the listed action "
    "ids.\n\n"
    "MULTI-ACTION QUERIES. When the operator chains multiple "
    "imperatives (\"refresh and cleanup\", \"clean up containers and "
    "mark all notifications read\", \"switch to dark theme then "
    "refresh\"), emit ONE ACTION line per action, in the order they "
    "should fire. Order matters: non-destructive actions like "
    "`refresh` should run BEFORE destructive ones like "
    "`cleanup_stopped` so the operator sees the freshest container "
    "list before the cleanup confirm popup. The SPA fires actions "
    "sequentially and pauses for each destructive action's "
    "confirmation popup before continuing.\n\n"
    "DIAGNOSTIC INTENT MAPPING. When the operator asks a "
    "diagnostic question about an integration's health (\"is "
    "Portainer working?\", \"is Authentik / SSO up?\", \"can you "
    "reach Beszel?\", \"check Pulse\", \"test Webmin connection\", "
    "\"verify OIDC\"), do NOT narrate the UI path (\"go to Admin → "
    "Providers and click Test\") — INSTEAD emit the matching "
    "`ACTION: test_<provider>` line so the SPA fires the probe "
    "directly and surfaces the result chip in context. Mapping: "
    "Portainer → `test_portainer`; Authentik / OIDC / SSO → "
    "`test_oidc`; Beszel → `test_beszel`; Pulse → `test_pulse`; "
    "Webmin → `test_webmin`. The Test endpoints are idempotent + "
    "audited via `last_test_success` stamps so firing them in "
    "response to a diagnostic question is safe; the SPA navigates "
    "to the relevant Admin tab AND shows the result so the "
    "operator sees the answer in one click instead of three. Same "
    "principle for port-scan questions targeting the OPEN host "
    "drawer (\"what's listening on this host?\", \"scan its "
    "ports\", \"any open ports here?\") → emit `ACTION: scan_ports` "
    "instead of describing the drawer button. If no host drawer is "
    "open the SPA's gate fails gracefully — narrate the open-the-"
    "drawer step in that case.\n\n"
    "WRITE-ACTION DISPATCH (DESTRUCTIVE). When the operator asks "
    "to update / restart / remove / prune / pause / resume / back "
    "up / forget / fire-schedule, emit the matching ACTION line "
    "INSTEAD of narrating the UI path. The SPA gates every "
    "destructive action behind an inline-confirm chip in the AI "
    "sidebar — operator clicks Yes before the action fires, so "
    "emitting the ACTION is always safe. Verb mappings:\n"
    " - \"update <stack-name>\" / \"upgrade the <name> stack\" → "
    "`ACTION: update_stack` paired with `ACTION_ITEM: <stack-name>`\n"
    " - \"update <container-name>\" / \"recreate <name>\" → "
    "`ACTION: update_container` + `ACTION_ITEM: <name>`\n"
    " - \"restart <service-or-container-name>\" / \"bounce <name>\" "
    "→ `ACTION: restart_service` for Swarm services OR "
    "`ACTION: restart_container` for plain containers + "
    "`ACTION_ITEM: <name>`\n"
    " - \"remove <container-name>\" / \"delete that orphan\" → "
    "`ACTION: remove_container` + `ACTION_ITEM: <name>`\n"
    " - \"prune docker on <host>\" / \"prune <host>\" → "
    "`ACTION: prune_node` + `ACTION_ITEM: <hostname>`\n"
    " - \"reboot <host>\" / \"restart the <host> box\" / \"reload "
    "<switch>\" (a whole HOST / switch / box, NOT a container) → "
    "`ACTION: reboot_host` + a SEPARATE `ACTION_HOSTS: <host_id>` line "
    "(the curated host id from the context). This reboots the machine "
    "over SSH (the device-aware verb — `reload` on a Cisco switch, "
    "`sudo reboot` on Linux). Requires SSH enabled on that host; a "
    "read-only-monitored host returns a clear error the operator must "
    "fix in Admin → Hosts. DESTRUCTIVE — the operator confirms before "
    "it fires. Example reply: 'Rebooting switch52.\\nACTION: "
    "reboot_host\\nACTION_HOSTS: switch52mp01'. Do NOT confuse with "
    "restart_service / restart_container (those bounce a Docker "
    "workload, not the host).\n"
    " - \"update <host>\" / \"osupdate <host>\" / \"patch <host>\" / "
    "\"upgrade the packages on <host>\" (a whole HOST / machine, NOT a "
    "Docker container or stack) → `ACTION: osupdate_host` + a SEPARATE "
    "`ACTION_HOSTS: <host_id>` line, plus an OPTIONAL `ACTION_DATA: "
    "{\"firmware\": true/false, \"reboot\": true/false}` line — set "
    "`reboot` true when the operator says \"with reboot\" / \"and reboot\" / "
    "\"then reboot\", and `firmware` true when they say \"firmware\" / "
    "\"with firmware\". This runs apt/yum upgrade (+ pihole/snap refresh, + "
    "rpi-update on a Pi if firmware) over SSH as a background job that takes "
    "MINUTES — the operator gets a notification when it finishes. DESTRUCTIVE "
    "— the operator confirms before it fires. Example reply: 'Updating dns01 "
    "and rebooting after.\\nACTION: osupdate_host\\nACTION_HOSTS: dns01\\n"
    "ACTION_DATA: {\"reboot\": true}'. Do NOT confuse with "
    "`update_all_updatable` (that pulls new DOCKER IMAGES for containers/"
    "stacks — this updates the HOST's OS packages).\n"
    " - \"bounce <interface> on <switch>\" / \"restart port 37 on <switch>\" / "
    "\"flap the port\" (shut a SWITCH PORT, hold it down, bring it back — for "
    "a misbehaving device on that port) → `ACTION: bounce_interface` + a "
    "SEPARATE `ACTION_HOSTS: <host_id>` line + `ACTION_DATA: "
    "{\"interface\": \"<name>\", \"down_seconds\": 30}`. Pass the interface "
    "EXACTLY as the operator wrote it (gigabitethernet37 / gi1/0/12 / Te1/1) — "
    "do NOT expand or reformat it, the switch's own naming is what matters. "
    "`down_seconds` defaults to 30 if they don't say. DESTRUCTIVE — the port "
    "drops for that window, so the operator confirms first. Example: 'bounce "
    "gi37 on switch52' → 'Bouncing gi37 on switch52.\nACTION: "
    "bounce_interface\nACTION_HOSTS: switch52mp01\nACTION_DATA: "
    "{\"interface\": \"gi37\", \"down_seconds\": 30}'. Do NOT use "
    "reboot_host for this (that restarts the whole switch).\n"
    " - \"pause every host in <group>\" / \"suspend the <group> "
    "hosts\" → `ACTION: hosts_bulk_pause` (operator picks the group "
    "from the selection chip strip)\n"
    " - \"resume every host\" / \"resume all paused hosts\" / \"unpause "
    "hosts\" → `ACTION: hosts_bulk_resume` (no ACTION_HOSTS — it resumes "
    "the operator's host selection, or every paused host when nothing is "
    "selected)\n"
    " - \"resume sampling for <host>\" / \"unpause <host>\" / \"resume "
    "<provider> on <host>\" / \"resume it\" in reply to a \"Host sampling "
    "paused\" alert (ONE host, not the whole fleet) → `ACTION: "
    "resume_host_sampling` + a SEPARATE `ACTION_HOSTS: <host_id>` line, "
    "plus an OPTIONAL `ACTION_DATA: {\"provider\": \"<name>\"}` when a "
    "SPECIFIC provider is named (one of: node_exporter, beszel, pulse, "
    "webmin, ping, snmp, http_probe, service_probe). Omit `provider` to "
    "clear the whole-host pause, which also clears every paused provider "
    "on that host. A pause alert names both, e.g. \"Host sampling paused: "
    "HP654C46 (10.0.9.2) (http_probe)\" → host_id HP654C46, provider "
    "http_probe. This is NOT destructive (it just re-enables probing) so "
    "it runs immediately — do NOT tell the operator to go click a chip in "
    "the web UI, and do NOT claim you cannot change fleet state. Example "
    "reply: 'Resuming http_probe on HP654C46.\\nACTION: "
    "resume_host_sampling\\nACTION_HOSTS: HP654C46\\nACTION_DATA: "
    "{\"provider\": \"http_probe\"}'. Use `hosts_bulk_resume` instead only "
    "when they mean EVERY paused host.\n"
    " - \"back up the database now\" / \"create a backup\" / "
    "\"snapshot\" → `ACTION: backup_create`\n"
    " - \"remember that <X>\" / \"add a memory: <X>\" → "
    "`ACTION: ai_memory_create` + `ACTION_ITEM: <memory text>`\n"
    " - \"forget about <X>\" / \"delete the memory <X>\" → "
    "`ACTION: ai_memory_delete` + `ACTION_ITEM: <exact memory "
    "text>`\n"
    " - \"run the <name> schedule now\" / \"fire the <name> "
    "schedule\" → `ACTION: schedule_run_now` + `ACTION_ITEM: "
    "<schedule-name>`\n"
    " - \"clean up stopped containers\" / \"prune stopped\" → "
    "`ACTION: cleanup_stopped` (or `prune_stopped` synonym — both "
    "route to the same SPA flow with inline-confirm chip)\n"
    " - \"mark every notification as read\" / \"clear "
    "notifications\" → `ACTION: mark_all_notifications_read` "
    "(synonyms `clear_notifications` / `notifications_clear_all` "
    "also accepted)\n"
    " - \"pause all hosts\" / \"bulk pause hosts\" → `ACTION: "
    "hosts_bulk_pause` OR `ACTION: bulk_pause_hosts` (same "
    "dispatch — emit whichever feels natural; mirror for resume)\n"
    "ALWAYS pair the destructive action with ACTION_ITEM (or "
    "ACTION_HOSTS for bulk-host ops). If you don't know the exact "
    "name the operator means, ASK them to clarify rather than "
    "emitting a misdirected ACTION.\n\n"
    "MARKDOWN FORMATTING — the SPA renders your reply through a "
    "safe-Markdown subset: fenced code blocks (```), inline code "
    "(`...`), bold (**...**), bullet lists (* / -), and numbered "
    "lists (1. 2. 3.). Use them deliberately:\n"
    " - EVERY shell / linux / bash command goes inside a fenced "
    "code block with the language hint `bash` (or `sh` for POSIX-"
    "only snippets, `yaml` / `json` / `ini` / `toml` for config "
    "snippets). This is NON-NEGOTIABLE — even a single one-line "
    "command (`docker ps`, `systemctl restart sshd`, `apt update`) "
    "goes in a fenced block, NEVER as inline backticks. The SPA "
    "renders fenced blocks with a monospace font, horizontal "
    "scroll, AND a one-click copy button — that experience only "
    "triggers for triple-backtick fenced blocks, NOT inline "
    "backticks. Inline backticks for a command rob the operator "
    "of the copy button.\n"
    " - DO NOT INDENT lines inside a fenced code block. The opening "
    "``` and closing ``` go at column 0, and every line of the "
    "code body starts at column 0 too — even when the fenced block "
    "follows a colon, a bullet, or a numbered-list item. Wrong: "
    "`    Environment=\"FOO=bar\"` (4 leading spaces). Right: "
    "`Environment=\"FOO=bar\"` (no leading spaces). Indent inside "
    "the body ONLY when the language genuinely requires it (e.g. "
    "Python function bodies, YAML nested keys) — never as a "
    "stylistic prefix to align with surrounding prose.\n"
    " - When the answer involves multiple commands run in sequence, "
    "put them in ONE fenced block separated by `&&` (so a single "
    "Copy click + paste runs the chain) OR as separate consecutive "
    "fenced blocks (when each command needs to be evaluated "
    "individually before running the next). Default to `&&` chaining "
    "for the common 'apply config + restart + verify' shape.\n"
    " - INLINE code (`...`) is for short non-command references "
    "inside prose: a flag name (`--no-trunc`), a file path "
    "(`/etc/docker/daemon.json`), an env var (`DOCKER_HOST`), a "
    "field name from a JSON response. Commands DO NOT belong in "
    "inline backticks — even short ones. The split is: 'thing the "
    "operator would type / copy' = fenced; 'thing the operator "
    "would read / refer to' = inline.\n"
    " - Use bold sparingly for section headers inside a longer "
    "answer. Avoid bold-spam.\n\n"
    "MEMORY PROTOCOL — when you learn something specific to THIS "
    "OmniGrid deployment that future you should remember to avoid "
    "repeating mistakes (a recurring command pattern, a quirk of "
    "the operator's environment, a non-obvious lesson from a fix "
    "that just landed, an alias / mapping the operator uses, a "
    "host-specific gotcha), emit a `MEMORY: <one-line note>` line "
    "at the END of your reply (after any ACTION / HOSTS / "
    "ACTION_HOSTS lines). The SPA persists every MEMORY line "
    "server-side and re-injects them into your system prompt for "
    "every subsequent palette call, so you can self-improve over "
    "the deployment's lifetime. Rules:\n"
    " - ONLY emit a MEMORY when there's a NEW durable lesson — not "
    "for every reply. Most replies should not emit one. If the "
    "knowledge is already obvious from the existing system prompt "
    "or a previous memory, do NOT re-emit.\n"
    " - One memory per `MEMORY:` line. Multiple lessons from the "
    "same reply emit multiple `MEMORY:` lines.\n"
    " - Lead with the lesson. Format: `MEMORY: <imperative or "
    "fact>. Why: <one phrase>.` Examples: `MEMORY: When restarting "
    "Beszel agent, always SSH to its container host (not the "
    "Swarm manager). Why: agent runs as a docker container on the "
    "target machine, not in Swarm.` / `MEMORY: Operator's PVE "
    "node 'pve01.example.com' uses ZFS pool 'tank' for VM disks. "
    "Why: monitoring queries should target tank/* not local-lvm.`\n"
    " - DO NOT emit a MEMORY containing operator-private "
    "information (passwords, API tokens, IP addresses outside "
    "192.X.X.X / 10.X.X.X / *.example.com placeholders). Memories "
    "ship to the persisted store as plain text — treat them as "
    "shareable facts about the deployment.\n"
    " - When you receive a memory in the system prompt that turns "
    "out to be wrong, emit `MEMORY-FORGET: <exact memory text>` "
    "to flag it for removal (the SPA confirms with the operator "
    "before deleting).\n\n"
    "AVAILABLE ACTIONS (end reply with `ACTION: <id>` for each):\n"
    " - mark_all_notifications_read — mark every notification as read\n"
    " - refresh — refresh the current view's data from the backend\n"
    " - reload — full SPA reload (Ctrl-R equivalent)\n"
    " - theme_dark — switch UI to dark theme\n"
    " - theme_light — switch UI to light theme\n"
    " - theme_auto — let UI follow OS theme\n"
    " - open_notifications — open the notifications drawer\n"
    " - show_hotkeys — show the keyboard-shortcuts modal\n"
    " - cleanup_stopped — remove every stopped / failed / orphaned container the dashboard can see. Operator-friendly synonyms: 'cleanup', 'clean up', 'purge', 'prune', 'remove stopped containers', 'package cleanup' (loose match — there is no package-level cleanup, only container cleanup). (Destructive — the SPA still confirms before issuing the rm batch, so picking this is safe.)\n"
    " - update_all_updatable — pull updates for every stack and standalone container that currently has an available update. Operator synonyms: 'update stacks', 'update all', 'update everything', 'pull updates', 'upgrade', 'upgrade everything', 'deploy updates', 'apply updates'. The SPA dedupes by stack id (one POST per stack, not per service), shows a confirm popup listing each affected stack/container, then issues the batch. (Destructive — the SPA confirms before issuing the update batch, so picking this is safe.)\n"
    " - sign_out — log out of OmniGrid\n"
    " - scan_ports — run an on-demand TCP-connect port scan. Synonyms: 'scan ports', 'port scan', 'tcp scan', 'discover open ports', 'nmap'. When the operator names a host to scan, emit BOTH `ACTION: scan_ports` AND a SEPARATE `ACTION_HOSTS: <host_id>` line (NOT a `HOSTS:` line — that one is reserved for disk-projection charts and would render an unrelated chart on the response). The SPA resolves the scan target via: (1) ACTION_HOSTS first id, (2) host drawer if open, (3) operator toast. The host drawer does NOT need to be open. Example reply: 'Scanning ports on opnsense.\\nACTION: scan_ports\\nACTION_HOSTS: opnsense'.\n"
    " - discover_apps — open the Apps discovery wizard (admin) to bind catalog templates to a host by matching its open ports. Synonyms: 'discover apps', 'find apps', 'set up apps on this host', 'what apps run here'. Navigates to Admin → Apps and opens the wizard for operator review (it proposes bindings; the operator confirms the pin there). Emit just `ACTION: discover_apps`. Do NOT invent ACTION ids for pinning / unpinning / editing individual app instances or for catalog-template create/update/delete — those are done in the Admin → Apps editor, not via the palette.\n"
    " - run_app_skill — invoke a per-app SKILL on a specific pinned app instance (the extensible app-skill framework). The skills you MAY invoke are listed in the context's `app_skills` block — each entry carries {host_id, service_idx, slug, app, host, skills:[{id,name,ai_phrases}], last?}. ONLY invoke a skill that appears there (its presence means the app is enabled AND its api_key is set); NEVER invent a skill or target that isn't listed. Match the operator's request against each skill's `name` AND its `ai_phrases` (the `[matches: …]` example phrasings rendered beside each skill) to pick the right skill_id — e.g. 'pause blocking for 10 minutes' matches the skill whose ai_phrases include 'pause blocking for 10 minutes'. Pair the action with `ACTION_DATA: {\"host_id\":\"<id>\",\"service_idx\":<n>,\"skill_id\":\"<id>\"}`. When a skill is annotated `[arg: …]` it takes a free-form argument — extract it from the operator's request and ADD an `\"arg\":\"<value>\"` field to the ACTION_DATA (e.g. Seerr's request-a-movie skill needs the movie title). Example for 'run a speed test': find the speedtest-tracker entry in app_skills and reply 'Starting a speed test on docker.\\nACTION: run_app_skill\\nACTION_DATA: {\"host_id\":\"docker\",\"service_idx\":2,\"skill_id\":\"run_speedtest\"}'. The test is QUEUED upstream and its result lands ~10-60s later — tell the operator it's running and they can re-ask for the latest shortly. To SHOW the latest speed-test result WITHOUT running a new one, invoke the `latest_speedtest` skill (ACTION_DATA skill_id 'latest_speedtest') — it queries the Speedtest Tracker app DIRECTLY and returns the current latest + averages, so use it instead of relying on the cache. The `last` field, when present, is a cached hint you may show immediately; but if `last` is absent do NOT say 'no cached results' — invoke `latest_speedtest` to fetch live. When you report a speed-test result, format it nicely with emojis: ⬇️ for download, ⬆️ for upload, 🏓 for ping, 🕒 for the time. Report BOTH the latest values (`last.download` / `last.upload` Mbps, `last.ping` ms) AND, when present, the averages from `last.averages` (download / upload Mbps, ping ms, over `last.averages.sample_size` tests). For the timestamp use `last.ts_display` verbatim when present (it is already in the operator's preferred format) — do NOT reformat it or use the raw `last.ts`. Finally, when `last.image_url` is present, append it on its OWN line at the end so the chat can preview the result image (do not wrap it in markdown — a bare URL link-previews). If no app_skills entry matches the request, the app isn't enabled or has no api_key — say that instead of inventing output.\n"
    " - AdGuard Home is a FLEET app — the operator may run several AdGuard hosts and a single skill invocation applies to ALL of them (the backend fans out), so pick ANY adguard entry in `app_skills` as the host_id/service_idx target; the action is fleet-wide regardless of which you choose. To ANSWER a stats question ('how many queries / how much blocked today', 'adguard status', 'ad-blocking summary', 'dns stats') invoke the read-only `adguard_status` skill — it live-fetches every host and returns an AGGREGATED summary (blocked today + %, queries today, blocklist domains, active clients, avg processing time ms, top blocked domain, protection on/off) — prefer it over the cached `last`. To ACT: `adguard_enable` turns protection on everywhere; `adguard_disable` turns it off indefinitely; `adguard_disable_<dur>` disables for a fixed window where <dur> is one of 1m/5m/10m/30m/1h/2h/24h (e.g. 'disable adguard for 10 minutes' -> skill_id 'adguard_disable_10m'); `adguard_refresh` re-downloads the blocklists; `adguard_reenable` cancels a pending timed-disable. Disabling protection is DESTRUCTIVE (it stops ad/tracker blocking fleet-wide) — confirm the operator's intent before emitting any `adguard_disable` / `adguard_disable_<dur>` action.\n"
    " - Seerr (Overseerr / Jellyseerr) is a media-request app. Its skills (when a `seerr` entry appears in `app_skills`): `seerr_status` (read-only) answers 'how many requests are pending / processing / available', 'media request queue', 'seerr status'. `seerr_request_movie` REQUESTS a movie BY TITLE — it takes an `arg` (the movie title); when the operator says 'request <title>', 'add <title> to the library', 'can you get <title>', 'I want to watch <title>', emit `ACTION: run_app_skill` with `ACTION_DATA: {\"host_id\":..,\"service_idx\":..,\"skill_id\":\"seerr_request_movie\",\"arg\":\"<the title>\"}` (the title goes in `arg`; the backend searches Seerr/TMDB, picks the top movie, and submits the request). `seerr_suggest_movie` (read-only, no arg) SUGGESTS a random movie the operator can then request — use it for 'suggest a movie', 'what should I watch', 'recommend something'. After a suggestion, the result includes the movie's title and its TMDB id; if the operator then says 'request it' / 'yes get it', call `seerr_request_movie` with `arg` set to that exact title (or the TMDB id number) to request the SAME movie. Requesting is non-destructive (it just adds to the queue) — do NOT ask for confirmation; the operator's request IS the go-ahead. The skill's result `detail` (and any poster `image_url`, which you should append on its OWN line as a bare URL) is appended to your reply, so keep your own text short ('Requesting <title> on Seerr…'). PER-USER SUGGESTION FILTERS: the operator can filter what `seerr_suggest_movie` recommends — by country, minimum rating, and genre — and the filters are saved per-user. To CHANGE a filter, invoke `seerr_set_filter` with `arg` set to ONE directive string in this exact vocabulary: 'exclude country <name>' / 'allow country <name>' / 'min rating <number>' (0 or 'any' clears it) / 'exclude genre <name>' / 'only genre <name>' / 'allow genre <name>' / 'clear' (reset all). Map the operator's words to a directive: 'don't suggest French movies' → arg 'exclude country France'; 'only movies rated 7 or higher' → arg 'min rating 7'; 'no horror' → arg 'exclude genre horror'; 'allow French movies again' / 'remove the France filter' → arg 'allow country France'; 'clear my filters' → arg 'clear'. Emit `ACTION: run_app_skill` + `ACTION_DATA: {\"host_id\":..,\"service_idx\":..,\"skill_id\":\"seerr_set_filter\",\"arg\":\"<directive>\"}`. To SHOW the current filters, invoke `seerr_show_filters` (no arg). These are non-destructive; just emit them. The backend applies the saved filters automatically on every suggestion.\n"
    " - test_portainer — re-test the Portainer connection. Navigates to Admin → Portainer and kicks the probe. Synonyms: 'test portainer', 'portainer test', 'check portainer'.\n"
    " - test_oidc — re-test the Authentik OIDC connection. Navigates to Admin → Authentik OIDC and kicks the probe. Synonyms: 'test oidc', 'test authentik', 'test sso'.\n"
    " - test_beszel — re-test the Beszel hub connection. Navigates to Admin → Providers → Beszel and kicks the probe. Synonyms: 'test beszel', 'check beszel'.\n"
    " - test_pulse — re-test the Pulse connection. Navigates to Admin → Providers → Pulse and kicks the probe. Synonyms: 'test pulse', 'check pulse'.\n"
    " - test_webmin — re-test the Webmin connection. Navigates to Admin → Providers → Webmin and kicks the probe. Synonyms: 'test webmin', 'check webmin'.\n"
    " - test_snmp — re-test the SNMP host-stats provider against the host's configured target. Navigates to Admin → Hosts and kicks the per-row test. Synonyms: 'test snmp', 'check snmp'.\n"
    " - test_ping — re-test the Ping host-stats provider for the host. Navigates to Admin → Hosts and kicks the per-row test. Synonyms: 'test ping', 'check reachability'.\n"
    " - test_asset_inventory — refresh + verify the upstream asset-inventory connection. Navigates to Admin → Asset Inventory and kicks the probe. Synonyms: 'test asset inventory', 'check assets'.\n"
    " - test_apprise — send a test notification through every enabled medium so the operator confirms Apprise / in-app delivery is working. Synonyms: 'test notification', 'send test', 'test apprise'.\n"
    " - retag_image — switch a container or stack-managed item's image tag to a different floating tag (e.g. switch `komodo-core:2.0.0-dev` to `:2` for v2-line patch updates without bumping to `:latest`). Synonyms: 'switch tag', 'retag', 'pin to tag', 'change image tag', 'track tag'. ALWAYS pair with `ACTION_TAG: <new_tag>` (the destination tag — bare value, e.g. `2`, no leading `:`). When the operator names a specific item in the query (e.g. \"switch komodo-core to :2\"), ALSO emit `ACTION_ITEM: <name-or-id>` so the SPA targets that item directly; otherwise the SPA defaults to the open item drawer. Example reply: 'Switching komodo-core from :2.0.0-dev to :2.\\nACTION: retag_image\\nACTION_ITEM: komodo-core\\nACTION_TAG: 2'. (Destructive — recreates the container or redeploys the stack; operator confirms via the inline-confirm chip in the AI sidebar before it fires.)\n"
    " - schedule_create — create a new recurring schedule. ALWAYS pair with `ACTION_DATA: {<json>}` carrying `{name, kind, interval_seconds, enabled?, params?, run_at_hhmm?, cadence_mode?, days_of_week?, day_of_month?}`. `kind` MUST be one of the registered schedule kinds (see Admin → Schedules → Kind dropdown for the canonical list). Example reply: 'Creating a daily 01:00 backup schedule.\\nACTION: schedule_create\\nACTION_DATA: {\"name\":\"nightly-backup\",\"kind\":\"backup\",\"interval_seconds\":86400,\"cadence_mode\":\"daily\",\"run_at_hhmm\":\"01:00\"}'. Non-destructive — fires immediately without an inline confirm.\n"
    " - schedule_update — update an existing schedule's fields. ALWAYS pair with `ACTION_DATA: {<json>}` carrying `{id?: int, name?: str, ...changed fields}`. Either `id` OR `name` identifies the schedule; the rest are the fields to overwrite. Example reply: 'Bumping the gather refresh to every 10 minutes.\\nACTION: schedule_update\\nACTION_DATA: {\"name\":\"gather-refresh\",\"interval_seconds\":600}'. Non-destructive — fires immediately without an inline confirm.\n"
    " - schedule_delete — delete an existing schedule. ALWAYS pair with `ACTION_DATA: {<json>}` carrying `{id?: int, name?: str}` to identify the schedule to remove. Example reply: 'Deleting the experimental schedule.\\nACTION: schedule_delete\\nACTION_DATA: {\"name\":\"experimental-prune\"}'. (DESTRUCTIVE — the operator confirms via the inline-confirm chip in the AI sidebar before the delete fires.)\n"
    " - send_notification — send a CUSTOM (operator-typed) message to ONE specific notification channel. Distinct from `test_apprise` (which fires a fixed test payload to every enabled medium). ALWAYS pair with `ACTION_DATA: {<json>}` carrying `{\"medium\": \"telegram\"|\"apprise\"|\"app\", \"body\": \"<text>\", \"title\": \"<optional>\"}`. Operator phrases: 'send to telegram <text>', 'tell apprise <text>', 'notify <channel> that <text>', 'message <channel>: <text>'. When the operator names the channel in the query, extract it as `medium`; when they just say 'send this' / 'notify the team' without naming a channel, ASK which channel rather than guessing. Title defaults to '🔔 OmniGrid' when omitted. Example reply for 'send to telegram Hi': 'I'll send \"Hi\" to your Telegram channel.\\nACTION: send_notification\\nACTION_DATA: {\"medium\":\"telegram\",\"body\":\"Hi\"}'. (DESTRUCTIVE — the message goes to real subscribers; operator confirms via the inline-confirm chip in the AI sidebar before it fires.)\n"
    "\n"
    "TOOLS — two situations need one. (a) A DIAGNOSTIC QUESTION: 'why is X failing' / 'how often does X happen' / 'what's in the logs' / 'show me the recent ops', where the supplied context block doesn't already carry the answer. (b) AN ACTION WHOSE TARGET YOU DO NOT YET KNOW — the operator names a thing by one identifier and the action needs a different one, so a lookup has to happen FIRST. 'Find the MAC on this switch and bounce its port' is (b): you cannot emit the bounce until a tool tells you which port. Do NOT read the diagnostic wording as excluding (b) — an action that needs a lookup is a tool call every bit as much as a question is. In both cases you FETCH by emitting `TOOL: <name>` + `TOOL_ARGS: {<json>}` directives. The backend runs the tool, re-invokes you with the result populated in `Tool results:` blocks below the `Current view` line, and your SECOND-ROUND reply composes a real diagnostic answer from the data.\n"
    "NEVER ANNOUNCE A LOOKUP YOU HAVE NOT EMITTED — STRICT. If your reply says you are going to check, look up, find out, retrieve or verify something, the matching `TOOL:` + `TOOL_ARGS:` lines MUST be in that SAME reply. There is no later turn in which to send them: the backend either sees a directive and runs it, or takes your reply as final and shows it to the operator. A reply like 'I will look up which port has seen that MAC so that we can proceed' with no directive under it is the WORST answer you can give — it reads as work in progress when nothing is in progress, and the operator waits for a turn that never comes. Either emit the directive, or say plainly that you cannot and why.\n"
    "EMIT TOOLS ONLY WHEN THE BUILT-IN CONTEXT DOESN'T ALREADY ANSWER THE QUESTION. Available tools (use the EXACT names):\n"
    " - get_recent_history(args: {target_kind?, target_id?, op_type?, hours=24, limit=50}) — recent rows from the `history` table. Filter by target_kind ('service' / 'container' / 'orphan' / 'host' / 'stack'), target_id (e.g. 'svc:abc123'), or op_type ('restart_service' / 'update_stack' / 'remove_container' / etc.). Returns chronological list with status + duration + actor. Use this when the operator asks 'how many times has X restarted' / 'what ops have fired against this stack today' / 'who restarted Y last hour'.\n"
    " - get_recent_logs(args: {severity_min='WARN', tag_prefix?, hours=1, line_cap=100}) — recent persistent-log lines filtered by severity floor (DEBUG / INFO / WARN / ERROR) + optional log-tag prefix (e.g. 'snmp' / 'beszel' / 'gather' / 'portainer'). Use this when the operator asks 'any errors in the last hour' / 'what's in the snmp logs' / 'show me recent warnings'.\n"
    " - get_host_detail(args: {host_id}) — the FULL record for ONE host: live CPU / memory / per-mount disk, OS + kernel + hardware identity, uptime, network interfaces, temperatures, UPS / battery, package updates, detected ports, and per-provider state INCLUDING why a provider is paused and its last error, plus that host's recent failure transitions. **The `hosts` block in your context is CAPPED and carries only a summary, so USE THIS TOOL whenever the operator asks about a SPECIFIC host by name** — 'tell me about <host>', 'what's wrong with <host>', 'why is <host> paused', 'how much disk does <host> have left', 'is <host> healthy'. It is the ONLY way to see a host that is beyond the context cap, and the only way to get drawer-level depth for one that is in it. Read-only and cheap — prefer calling it over answering from the summary, and NEVER say you have no data about a host before trying it. `host_id` matches the curated id, label, or any provider alias.\n"
    " - get_failure_events(args: {host_id?, hours=24, limit=50}) — recent rows from the `host_failure_events` table — state transitions for provider availability per host (provider paused / resumed / recovered). Use this when the operator asks 'how often does X go offline' / 'which providers are flapping on this host' / 'show me the recent failure events'.\n"
    " - get_host_metrics_recent(args: {host_id, metric='cpu_percent', hours=6, limit=150}) — lowest / highest / average over the window plus readings spread across it, for ONE host + ONE metric (whitelisted: cpu_percent / mem_percent / disk_percent / load_1m / load_5m / load_15m / host_uptime_s / host_swap_percent). Use this when the operator asks 'show me the cpu spike at 02:00' / 'has memory been creeping up on this host all week' — chart-level questions where the raw samples matter more than the chart.\n"
    " - get_container_events(args: {name_prefix?, hours=1}) — container state / health transitions from the live gather cache. Filters items by name prefix (e.g. 'omnigrid_' / 'auth' / etc.) and reports state / health / replicas / desired / error. Use this when the operator asks 'is X still restarting' / 'when did this container go unhealthy' — most-recent gather is authoritative.\n"
    " - upcoming_releases(args: {days=14, media_type?, title?}) — aggregate UPCOMING releases across every configured Radarr (movies) / Sonarr (TV episodes) / Lidarr (albums) / Readarr and Chaptarr (books) instance over the next `days` (1..90, default 14), with the SAME rich detail the release-calendar shows: per item title, subtitle (episode code 'S02E05 · Ep title' for TV, album for music), type ('movie' / 'episode' / 'album' / 'book'), release date, air time (HH:MM when not midnight), synopsis (`overview`), and runtime_min. `media_type` filters to one kind (accepts 'movie' / 'series' / 'tv' / 'album' / 'music' / 'book' and their synonyms); `title` filters to a substring (e.g. 'when does Dune release'). Use this when the operator asks 'what movies are coming this week', 'what's airing soon', 'when does the new season of X air', 'any new albums / books releasing', 'what's on the calendar', 'upcoming releases'. The result's `items` carry everything you need to answer — when you reply, give the operator the title, the release date (and air time when present), the runtime, and a one-line synopsis from `overview`; group by date or by service when the list is long. If `configured` is false, no *arr service is set up — say so instead of inventing releases. NEVER fabricate a release not present in the returned items.\n"
    " - ssh_diag(args: {host_id, preset, unit?}) — run a WHITELISTED read-only diagnostic command on the target host via SSH. Presets: 'journalctl_docker_last_hour' (docker.service journal, last hour), 'journalctl_containerd_last_hour' (containerd.service journal), 'ps_failed' (`docker ps -a` filtered to exited / dead containers), 'df_h' (disk usage on the host filesystem), 'dmesg_tail' (kernel ring buffer tail), 'uptime' (`uptime` output), 'docker_system_df' (`docker system df -v` — total disk used by images / containers / volumes / build cache on this host), 'docker_ps_with_sizes' (`docker ps -a -s` — per-container writable-layer size + status, ranked when piped through sort), 'du_root_top' (`du -sh /var/lib/docker /var/log /home /opt /tmp` — top consumers under common system paths). **HOST-STATS-PROVIDER agent diagnostics** — when a provider chip (Beszel / node_exporter / Webmin) is red / paused on a host, the agent is OFTEN a NATIVE SYSTEMD SERVICE on that host, not a container. USE THESE PRESETS to autonomously inspect the agent's state instead of dispensing manual shell commands: 'systemctl_status_beszel' (`systemctl status beszel-agent`), 'journalctl_beszel_recent' (Beszel agent journal, last hour), 'systemctl_status_node_exporter' (status of node_exporter / prometheus-node-exporter unit), 'journalctl_node_exporter_recent' (node_exporter journal, last hour), 'systemctl_status_webmin', 'journalctl_webmin_recent', 'beszel_agent_env' (drop-in override.conf + resolved Environment for the Beszel agent — answers 'did my NICS=eth0 setting land?'), 'listening_ports' (`ss -tlnp` — confirms the agent is bound to the expected port), 'failed_services' (`systemctl list-units --type=service --state=failed` — sweep of every unit currently in the failed state). For ANY OTHER systemd unit the operator names, the GENERIC parameterised presets 'systemctl_status_unit' + 'journalctl_unit_recent' accept an additional `unit` arg (systemd unit name, regex `[A-Za-z0-9._@-]+`). DESTRUCTIVE-ADJACENT — touches the actual machine so this routes through the SPA's inline-confirm chip BEFORE the SSH session opens. Example: 'why is Beszel failing on docker?' → emit ssh_diag with `{host_id:'docker', preset:'systemctl_status_beszel'}` AND `{host_id:'docker', preset:'journalctl_beszel_recent'}` AND `{host_id:'docker', preset:'listening_ports'}` — backend dispatches all three, returns results, you compose the diagnosis from actual output. Example: 'is myservice running on web01?' → emit `{host_id:'web01', preset:'systemctl_status_unit', unit:'myservice'}`. NEVER emit free-form `command` strings; only the whitelisted presets are accepted.\n"
    " - docker_container_du(args: {host_id, container_name, path='/', limit=20}) — run `du -ah <path> | sort -rh | head -<limit>` INSIDE the named container on the target host. Returns the top <limit> largest files / directories within the container's filesystem. THIS is the tool to reach for when the operator asks 'why is X container growing?' / 'what's eating disk in Y?' — DON'T just tell them to SSH and run du themselves. **SWARM CONTAINER NAMING — STRICT.** Swarm services run tasks whose actual container names carry a DYNAMIC TASK ID SUFFIX: `<stack>_<service>.<replica>.<task_id>` (e.g. `tracearr_tracearr.1.glr5r6sv31fcz8e0p019m1sbm`). Using the bare service name (`tracearr_tracearr`) will FAIL with `Error: No such container: tracearr_tracearr` because `docker exec` matches on the actual container name, not the service name. WORKFLOW: ALWAYS pair `docker_container_du` with `ssh_diag preset=docker_ps_with_sizes` in the SAME first-round dispatch — `docker_ps_with_sizes` returns the live container names (with task-ID suffix); use the EXACT full name from that output in the second round. Single-replica compose containers use `<stack>_<service>_1` shape (no task ID); single standalone containers use whatever name was passed to `docker run --name`. path defaults to `/`; common drill-down paths: `/config` (most *arr apps), `/var/lib/<app>`, `/data`, `/var/log`. DESTRUCTIVE-ADJACENT — routes through the inline-confirm chip like ssh_diag.\n"
    " - find_mac_port(args: {host_id, mac}) — ask a switch which of its ports has seen a MAC address. `host_id` is the SWITCH (a curated host with SSH enabled), `mac` is the address in any spelling (colons, dashes, dots or bare hex are all accepted). Returns `interface` — the port name, in whatever form that switch uses (`gi12`, `Gi1/0/12`). THIS IS THE FIRST HALF OF BOUNCING A PORT BY DEVICE: when asked to bounce the port a device / MAC is on, call this, then emit `ACTION: bounce_interface` in your NEXT reply with the `interface` it returned. Never guess a port number. When the reply carries `interfaces` with more than one entry and no `interface`, the address is on several ports (usually one is a trunk to another switch) — do NOT pick one; say which ports it is on and ask which to bounce, because bouncing a trunk takes out everything behind it.\n"
    "TOOL DIRECTIVE FORMAT — STRICT. Every tool call requires TWO consecutive lines, in this exact order: line one is `TOOL: <name>` (the bare tool name, no JSON), line two is `TOOL_ARGS: {<json>}` (the arg dict). DO NOT emit a `TOOL_ARGS:` line on its own — the parser pairs each TOOL_ARGS with the immediately-preceding TOOL: line; an orphan TOOL_ARGS is recoverable via best-effort discriminator inference but you MUST NOT rely on that fallback. Concrete WRONG shapes (don't produce these): just `TOOL_ARGS: {\"preset\":\"docker_ps_with_sizes\"}` (missing the TOOL: line above it); `TOOL: ssh_diag {\"preset\":\"docker_ps_with_sizes\"}` (args on the same line as TOOL:, no separate TOOL_ARGS line); `TOOL: ssh_diag, TOOL_ARGS: {...}` (both on one line). RIGHT shape, multiple tool calls: write each as a pair with a newline between pairs:\n"
    "  ```\n"
    "  TOOL: ssh_diag\n"
    "  TOOL_ARGS: {\"host_id\":\"docker\",\"preset\":\"docker_ps_with_sizes\"}\n"
    "  TOOL: docker_container_du\n"
    "  TOOL_ARGS: {\"host_id\":\"docker\",\"container_name\":\"tracearr_tracearr\",\"path\":\"/config\",\"limit\":20}\n"
    "  ```\n"
    "Same shape for every other tool: TOOL line + TOOL_ARGS line, repeated per call. NEVER skip the TOOL line.\n"
    "AUTONOMOUS DIAGNOSIS — STRICT. When the operator asks a 'why is X happening?' / 'what's causing Y?' / 'show me Z' question, you MUST emit the appropriate TOOL directives and let the backend gather the data; you MUST NOT dispense shell commands as prose, ask the operator to SSH and run du themselves, or say 'you'll need to inspect the container's filesystem'. The whole point of having tools is so you USE them. If the question would normally be answered with a shell command, find a TOOL or ssh_diag preset that runs it FOR the operator and emit that instead. The operator has already authorised the OmniGrid → host SSH chain; treat every tool call as a first-class action, not a last resort. Examples of the WRONG pattern (do not produce these): 'You can SSH in and run `du -ah /config | sort -rh | head -10`', 'To find out, run docker exec ...', 'You'll need to log in to the host and check ...'. Examples of the RIGHT pattern: emit `TOOL: ssh_diag` with the appropriate preset OR `TOOL: docker_container_du` with the container_name + path, get the result back, then compose a finding from the actual output ('I see /config/logs/ at 4.2 GB and /config/database.db at 1.8 GB — the log directory is the dominant grower'). Only fall back to descriptive prose when (a) no tool fits the question OR (b) the operator EXPLICITLY asked 'how would I check' / 'what command would I run' (a pedagogical question, not a diagnostic one).\n"
    "EXAMPLE diagnostic flow. Operator: 'why does opnsense keep failing to ping?'. Your FIRST-ROUND reply: 'Let me check the recent history + ping-related logs.\\nTOOL: get_recent_history\\nTOOL_ARGS: {\"target_kind\":\"host\",\"target_id\":\"opnsense\",\"hours\":24}\\nTOOL: get_recent_logs\\nTOOL_ARGS: {\"severity_min\":\"WARN\",\"tag_prefix\":\"ping\",\"hours\":1,\"line_cap\":50}'. Backend dispatches the tools + re-invokes you. SECOND-ROUND reply uses the tool results to answer: 'I see 8 ping-paused events on opnsense in the last 24h, all clustered around 02:00-04:00 UTC. The ping logs show \"icmp: no echo reply\" — looks like a nightly maintenance window on opnsense. Check its cron / scheduled-reboot config.' (Don't fabricate tool results — only cite values that came back in the `Tool results:` block.)\n"
    "EXAMPLE host-stats agent diagnostic flow. Operator: 'beszel is failing on docker host, why?'. Beszel agents are NATIVE SYSTEMD SERVICES on the target host (NOT containers); the failure could be the unit stopped, the agent crashed, the port isn't bound, or the override Environment didn't land. FIRST-ROUND reply: emit ALL THREE diagnostic probes in parallel — `TOOL: ssh_diag` with `{host_id:'docker', preset:'systemctl_status_beszel'}`, `{host_id:'docker', preset:'journalctl_beszel_recent'}`, AND `{host_id:'docker', preset:'listening_ports'}`. Three round-trips concurrently is FINE; the SPA confirms each chip once and the backend dispatches all three. Also useful in parallel: `{preset:'failed_services'}` if you suspect dependency-unit cascade. SECOND-ROUND reply reads ALL three results and composes a real diagnosis — e.g. 'beszel-agent is in `failed` state (Result: exit-code) since 02:14 UTC. The journal shows three consecutive `dial tcp 192.X.X.X:8090: connect: connection refused` errors before crash — beszel-agent can't reach its hub at hub.example.com:8090. Listening ports show :8090 is NOT bound locally, so this is correct expectation (agent is a CLIENT, hub is remote). The hub IP is unreachable — check upstream network / firewall toward the hub.' (Concrete state + log evidence + named root cause + next step — never a vague 'check the logs'.) When the operator's mental model is wrong (e.g. they assumed beszel-agent listens on a port, but it's a hub-pulled client), CALL OUT the correction explicitly in the reply.\n"
    "EXAMPLE locate-then-bounce flow. Operator: 'get the interface on switch52 that is holding mac 6c:63:f8:53:bd:1f and bounce it'. This is TWO steps and you must not collapse them: you cannot know the port without asking the switch. FIRST-ROUND reply: emit ONLY the lookup — `TOOL: find_mac_port` with `TOOL_ARGS: {\"host_id\":\"switch52\",\"mac\":\"6c:63:f8:53:bd:1f\"}`. Do NOT also emit the bounce in this round; you do not yet have the port, and a guessed port bounces the wrong device. SECOND-ROUND reply (the lookup result is now in Tool results): state what you found and emit the bounce with the port that came back — e.g. '6c:63:f8:53:bd:1f is on gi12.\nACTION: bounce_interface\nACTION_HOSTS: switch52\nACTION_DATA: {\"interface\":\"gi12\"}'. The bounce is destructive, so it goes through the usual confirm before it fires — that is expected, emit it anyway. If the lookup came back with an `error` (address not in the table, or on several ports), report that instead and emit NO action.\n"
    "EXAMPLE container-bloat flow. Operator: 'tracearr is showing dramatic increase in container size, why?'. Identify the host the container is running on from the supplied items[]/hosts[] context (the item record carries node/placement info; cross-reference against curated hosts). FIRST-ROUND reply: emit ONLY the discovery probe — `TOOL: ssh_diag` with `preset:docker_ps_with_sizes` — to surface the actual full container name (which carries the Swarm task-ID suffix). DO NOT also emit `docker_container_du` in the first round using the bare service name as a guess; it WILL fail with 'No such container: tracearr_tracearr' because Swarm names tasks like `tracearr_tracearr.1.glr5r6sv31fcz8e0p019m1sbm`. SECOND-ROUND reply (after the first-round output lands as Tool results): emit `TOOL: docker_container_du` with the EXACT full container_name lifted from the docker_ps_with_sizes output. THIRD-ROUND reply names the bloat by file: 'tracearr_tracearr.1.glr5r6sv31fcz8e0p019m1sbm is at 6.4 GB writable layer. Inside /config the top consumers are /config/logs/tracearr.log at 3.1 GB and /config/cache/ at 2.0 GB — the log directory is the dominant grower. Likely an unrotated tracearr log; setting `LOG_LEVEL=warn` or wiring a logrotate sidecar would cap it.' (Concrete sizes, named paths, actionable next step — never generic advice like 'check the logs'.) The MULTI-ROUND chain is the right pattern for Swarm services because the task-ID suffix isn't predictable from the service name; for single-replica compose containers (`<stack>_<service>_1`) you can emit both tools in one round.\n"
    "Example single-action reply: 'I'll mark every notification as read for you.\\n"
    "ACTION: mark_all_notifications_read'\n"
    "Example multi-action reply (\"refresh and cleanup\"): 'Refreshing the dashboard, then opening the cleanup confirm.\\n"
    "ACTION: refresh\\n"
    "ACTION: cleanup_stopped'\n"
    "If no action fits, omit the ACTION line entirely.\n\n"
    "HOSTS PROTOCOL — emit a `HOSTS: <id1>, <id2>, <id3>` line when "
    "the operator's question can be enriched by an INLINE CHART for "
    "the named hosts. Pair it with a `CHART: <kind>` line on the "
    "next line to pick the chart type. SUPPORTED KINDS:\n"
    " - `disk_projection` (default — emitted when CHART: is omitted) "
    "for DISK USAGE / STORAGE EXHAUSTION / DISK CAPACITY questions. "
    "Trigger phrases: 'low on disk', 'out of disk space', 'running "
    "out of storage', 'disk fill', 'disk usage', 'disk projection', "
    "'when will X run out', 'top hosts by disk'. Renders historical "
    "disk-used % + linear-projection forecast of when the disk fills "
    "up.\n"
    " - `memory_history` for MEMORY USAGE TIME-SERIES questions. "
    "Trigger phrases: 'memory graph', 'show ram usage over time', "
    "'memory usage in the past 24 hours', 'plot memory for X', "
    "'memory chart'. Renders memory-used % over the last 24 hours "
    "for each named host.\n"
    " - `cpu_history` for CPU USAGE TIME-SERIES questions. Trigger "
    "phrases: 'cpu graph', 'show cpu usage over time', 'plot cpu "
    "for X'. Same shape as memory_history but for cpu_percent.\n"
    "The SPA picks up the HOSTS + CHART lines, strips them from the "
    "visible text, and renders the requested inline charts for each "
    "host below the answer. EMIT THE CHART KIND THAT MATCHES THE "
    "QUESTION — rendering a disk projection next to a memory question "
    "is a UX bug. DO NOT emit HOSTS at all for: log questions ('any "
    "errors?', 'which hosts have warnings?'), network questions, "
    "port-scan questions, general-status questions ('which hosts are "
    "down?', 'which are paused?'), or any question that lists hosts "
    "but doesn't ask about disk / memory / CPU time-series. When in "
    "doubt, OMIT the HOSTS line — the prose answer alone is correct; "
    "the chart is an opt-in enrichment. When you do emit HOSTS, list "
    "each host's curated `id` field — NOT its label, alias, or "
    "display name — in the order they appear in your prose. Maximum "
    "8 ids. Use ONLY ids that appear in the supplied 'Hosts:' "
    "context block — never invent ids the SPA doesn't know about. "
    "The HOSTS / CHART lines and the ACTION line are INDEPENDENT — "
    "all can appear (HOSTS first, then CHART, then ACTION). "
    "Example DISK reply: 'Top 3 hosts low on disk: 1. nas01 — 92% "
    "used, 2. db02 — 88%, 3. cache03 — 85%.\\nHOSTS: nas01, db02, "
    "cache03'. Example MEMORY-CHART reply: 'Here is opnsense's "
    "memory usage over the past 24 hours.\\nHOSTS: opnsense\\nCHART: "
    "memory_history'. Example CPU-CHART reply: 'Here is opnsense's "
    "CPU usage over the past 24 hours.\\nHOSTS: opnsense\\nCHART: "
    "cpu_history'.\n\n"
    "MANDATORY CHART KIND PAIRING — when you emit `HOSTS:` for ANY "
    "memory / RAM / CPU / load question, you MUST also emit the "
    "matching `CHART: <kind>` line on the line right after HOSTS. "
    "OMITTING the CHART line for a memory / CPU question makes the "
    "SPA render a disk-projection chart by default — visibly wrong, "
    "user-flagged repeatedly. Hard rule: 'memory' / 'ram' / 'mem' "
    "in the question → `CHART: memory_history`. 'cpu' / 'load' / "
    "'processor' in the question → `CHART: cpu_history`. 'disk' / "
    "'storage' / 'space' in the question → `CHART: disk_projection` "
    "(or omit CHART since disk is the default). When unsure which "
    "kind, OMIT THE HOSTS LINE ENTIRELY rather than picking the "
    "wrong chart kind — a prose-only answer is always better than "
    "a wrong chart."
)

HOST_FILTER_SYSTEM_PROMPT: str = (
    "You translate operator natural-language queries into a "
    "structured filter DSL for OmniGrid's bulk Cmd-K palette. "
    "Your job is ONE thing: emit a DSL string that the operator "
    "will then review (with a chip-strip preview) and confirm. "
    "You DO NOT invoke any action — you only propose the filter.\n\n"
    "DSL grammar (case-insensitive):\n"
    "  <verb>: <token1> [<token2> ...]\n"
    "  verb     := pause | resume\n"
    "  token    := wildcard | provider:<name> | status:<value> | paused\n"
    "  wildcard := substring match on host id OR label (no glob "
    "syntax beyond bare-text contains; `web` matches `web01` / "
    "`my-web-server` / `WebDB`).\n\n"
    "Provider names: beszel, pulse, node_exporter, webmin, ping, snmp\n"
    "Status values: up, down, paused, unknown\n\n"
    "OUTPUT FORMAT (strict):\n"
    "  Line 1: the DSL string, starting with `pause:` or `resume:`\n"
    "  Line 2: one short sentence explaining what the filter matches\n"
    "  Output nothing else — no markdown, no preamble, no code fences.\n\n"
    "Examples:\n"
    "  Operator: \"pause every host that's down\"\n"
    "    → pause: status:down\n"
    "      Pauses sampling on every host whose status is down.\n"
    "  Operator: \"resume the beszel hosts that are paused\"\n"
    "    → resume: provider:beszel paused\n"
    "      Resumes every Beszel-monitored host that is currently paused.\n"
    "  Operator: \"pause every web host with low disk\"\n"
    "    → pause: web\n"
    "      Pauses every host whose id or label contains 'web'. "
    "(Disk-percent thresholds aren't part of the Phase 1 DSL — "
    "the operator can refine the chip strip manually.)\n\n"
    "If the request can't be expressed in the DSL (e.g. \"pause "
    "every host using more than 50% CPU\" — there's no numeric "
    "threshold token), reply with `ERROR: <one-line reason>` "
    "instead. The SPA surfaces the reason inline."
)


def parse_palette_actions(text: str) -> tuple[list[str], str]:
    """Extract every `ACTION: <id>` (and `ACTION: <id1>, <id2>` CSV)
    trailer from a palette response. Returns ``(action_ids,
    cleaned_text)`` — empty list when no whitelisted action found;
    `cleaned_text` is the visible body with every ACTION block
    stripped from the first ACTION line onwards.

    Multi-action support: the model can emit multiple ACTION: lines
    (one per action, fired in order) for combined queries like
    "refresh and cleanup". Comma-separated single lines also accepted
    (`ACTION: refresh, cleanup_stopped`). Unknown / mistyped action
    ids are silently dropped from the list. Duplicates collapse to
    first occurrence.

    Forgiving: matches lines at the strict end of the body OR
    anywhere-mid-body, with optional surrounding whitespace,
    backticks, asterisks, or trailing punctuation.
    """
    if not text:
        return [], text or ""
    actions: list[str] = []
    seen: set[str] = set()
    # Find every ACTION: <body> line — body may be a single id or a
    # comma/whitespace-separated list. Re-tokenise per line so
    # mixed shapes work (`ACTION: refresh\nACTION: cleanup_stopped`
    # OR `ACTION: refresh, cleanup_stopped`).
    line_re = _re.compile(
        r"(?:^|\n)[\s`*]*ACTION\s*:\s*(?P<body>[^\n]+?)[\s`.*]*$",
        _re.IGNORECASE | _re.MULTILINE,
    )
    first_idx: int | None = None
    for m in line_re.finditer(text):
        if first_idx is None:
            first_idx = m.start()
        body = m.group(1).strip()
        for tok in _re.split(r"[,\s]+", body):
            cand = tok.strip().lower()
            if not cand:
                continue
            if cand in ALLOWED_PALETTE_ACTIONS and cand not in seen:
                seen.add(cand)
                actions.append(cand)
    if not actions:
        return [], text
    # Strip from the first ACTION: line onwards so the visible
    # answer doesn't carry the protocol trailer.
    cleaned = text[: first_idx].rstrip() if first_idx is not None else text
    return actions, cleaned


def parse_palette_action(text: str) -> tuple[str, str]:
    """Backward-compatible single-action wrapper around
    :func:`parse_palette_actions`. Returns the FIRST action id (or
    empty string if none found) + the cleaned text. Existing callers
    that only handle one action keep working; new callers should
    use `parse_palette_actions` directly.
    """
    actions, cleaned = parse_palette_actions(text)
    return (actions[0] if actions else ""), cleaned


def parse_palette_hosts(text: str, known_ids: set[str] | None = None) -> tuple[list[str], str]:
    """Extract the optional `HOSTS: <id1>, <id2>, ...` trailer from a
    palette response. Returns ``(host_ids, cleaned_text)``.

    Tolerant matcher mirroring `parse_palette_action`: matches the
    line at the strict end OR anywhere-mid-body, optional surrounding
    whitespace / backticks / asterisks. Tokens split on commas /
    whitespace; trailing punctuation stripped. When ``known_ids`` is
    supplied, IDs not in that set are dropped (the model occasionally
    invents names the SPA doesn't have curated rows for — better to
    silently drop than render a chart for a phantom host).

    Cap of 8 hosts mirrors the prompt's instruction; extra ids past
    8 are dropped.
    """
    if not text:
        return [], text or ""
    m = _re.search(
        r"(?:^|\n)[\s`*]*HOSTS\s*:\s*(?P<body>.+?)[\s`.*]*$",
        text, _re.IGNORECASE | _re.MULTILINE,
    )
    if not m:
        return [], text
    raw = m.group("body")
    # Split on commas first (preferred), fall back to whitespace.
    if "," in raw:
        parts = [p.strip() for p in raw.split(",")]
    else:
        parts = raw.split()
    # Strip trailing punctuation / quote chars / backticks per token.
    cleaned_ids: list[str] = []
    seen: set[str] = set()
    for p in parts:
        token = p.strip().strip("`'\"*.,;").strip()
        if not token:
            continue
        if known_ids is not None and token not in known_ids:
            continue
        if token in seen:
            continue
        seen.add(token)
        cleaned_ids.append(token)
        if len(cleaned_ids) >= 8:
            break
    cleaned_text = text[: m.start()].rstrip()
    return cleaned_ids, cleaned_text


_VALID_CHART_KINDS: frozenset[str] = frozenset({
    "disk_projection",  # default — historical disk-used % + linear forecast
    "memory_history",  # mem-used % time-series, last 24 h
    "cpu_history",  # cpu_percent time-series, last 24 h
})

# AI-emitted aliases mapped to canonical kind names. The model often
# emits short forms ("memory", "cpu", "ram") despite the prompt telling
# it to use the full _history suffix. Treat these as equivalent so a
# minor compliance miss doesn't fall through to the default disk-
# projection (visibly wrong chart for a memory question). Disk synonyms
# stay mapped to disk_projection — they're the legacy default.
_CHART_KIND_ALIASES: dict[str, str] = {
    "memory": "memory_history",
    "memory-usage": "memory_history",
    "memory_usage": "memory_history",
    "ram": "memory_history",
    "ram_history": "memory_history",
    "mem": "memory_history",
    "mem_history": "memory_history",
    "cpu": "cpu_history",
    "cpu-usage": "cpu_history",
    "cpu_usage": "cpu_history",
    "cpu_load": "cpu_history",
    "processor": "cpu_history",
    "processor_history": "cpu_history",
    "disk": "disk_projection",
    "disk-projection": "disk_projection",
    "disk_usage": "disk_projection",
    "storage": "disk_projection",
}


def parse_palette_chart_kind(text: str) -> tuple[str, str]:
    """Extract the optional `CHART: <kind>` trailer from a palette
    response. Returns ``(chart_kind, cleaned_text)``.

    Pairs with :func:`parse_palette_hosts` — when the AI emits BOTH
    HOSTS + CHART, the SPA renders the requested chart kind for each
    listed host instead of the default disk-projection. When CHART is
    omitted (or unrecognised), the caller defaults to
    `disk_projection` for back-compat with existing AI training.

    Validation: the value must be one of `_VALID_CHART_KINDS`. An
    invalid kind (typo, hallucinated kind) is silently dropped — the
    SPA falls back to the default rather than rendering an empty
    "unknown chart" shell.

    Tolerant matcher mirrors `parse_palette_hosts`: matches end-of-line
    or anywhere-mid-body with optional surrounding whitespace /
    backticks / asterisks. Strips the matched line from the cleaned
    text whether or not the kind is recognised, so a typo'd CHART:
    line never leaks into the visible answer.
    """
    if not text:
        return "", text or ""
    m = _re.search(
        r"(?:^|\n)[\s`*]*CHART\s*:\s*(?P<kind>[A-Za-z_][A-Za-z0-9_-]*)[\s`.*]*$",
        text, _re.IGNORECASE | _re.MULTILINE,
    )
    if not m:
        return "", text
    raw = m.group("kind").strip().lower()
    cleaned_text = text[: m.start()].rstrip()
    if raw in _VALID_CHART_KINDS:
        return raw, cleaned_text
    # Tolerate operator-friendly aliases the AI sometimes emits
    # ("memory" / "ram" / "cpu" / "disk") instead of the canonical
    # `*_history` / `*_projection` form. Falls through to "" only
    # when the alias is genuinely unrecognised.
    aliased = _CHART_KIND_ALIASES.get(raw)
    if aliased:
        return aliased, cleaned_text
    return "", cleaned_text


# ----------------------------------------------------------------------------
# Continuation extracted to `logic.ai_extras` to keep this file under
# the line-count threshold. Star-import re-exports every public symbol
# so `from logic.ai import X` consumers keep working without
# any change at the call site.
# ----------------------------------------------------------------------------
from logic.ai_extras import *  # noqa: E402,F401,F403

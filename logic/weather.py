"""Weather provider — dispatches between Open-Meteo and WeatherAPI.com.

Two providers in one module, selected via the operator-configured
``weather_provider`` setting:

  - ``open-meteo`` (default) — free, no API key required, NO moon data.
    Calls https://api.open-meteo.com/v1/forecast?... and returns the
    normalised schema with ``supports_moon: False`` so downstream
    consumers (Apps moon widget, AI palette moon-question handling,
    Telegram /moon command) auto-disable cleanly.

  - ``weatherapi`` — requires a free API key (1M calls/month from
    weatherapi.com), returns ``supports_moon: True`` AND populates
    each forecast day's ``moon_phase`` / ``moon_illumination`` /
    ``moonrise`` / ``moonset`` fields.

Persistence: hourly samples are written to ``weather_samples`` by
``logic.weather_sampler``. The same table holds rows from EITHER
provider — the ``moon_phase`` / ``moon_illumination`` columns are
NULL on Open-Meteo rows.

This module owns the master gate (``is_enabled()``), the per-coord
in-process cache (so an operator switching providers mid-deploy hits
the new endpoint immediately), and the response-shape normaliser
(both providers return the same shape so the SPA / AI / Telegram
don't branch on provider name).
"""
from __future__ import annotations

import time
import unicodedata
from typing import Callable, Optional

import httpx

from logic.coerce import as_dict, safe_int
from logic.db import get_setting, get_setting_bool, read_location_setting
from logic.env_keys import EnvKey, env_get
from logic.external_urls import ExternalURL
from logic.settings_keys import Settings
from logic.tuning import Tunable, tuning_int

# Per-provider endpoint URLs come from ops config (env vars or the
# admin form), NOT from baked-in Python constants. Operator sets the
# URL in their `.env` file (``WEATHER_OPEN_METEO_ENDPOINT`` /
# ``WEATHER_WEATHERAPI_ENDPOINT``) OR pastes one in Admin → Weather
# → Base URL (per-deployment override). The dispatcher resolves the
# effective URL via the ``base_url()`` helper in priority order:
# DB setting → env var → empty (caller surfaces a "configure URL"
# error). Trailing slash stripped so the per-endpoint formatter
# (``base + "/forecast.json"``) composes cleanly.

# In-process cache keyed by (provider, lat, lon) at 2-decimal
# quantisation so minor coord variants for the same city share a
# cache entry. A provider switch invalidates the cache via
# ``invalidate_cache()`` so the next call fires the new endpoint
# immediately. Value is ``(fetched_ts: float, body: dict)``.
_cache: dict[tuple[str, float, float], tuple[float, dict[str, object]]] = {}

# Where a named place is: (provider, name) -> (looked up at, (lat, lon, what to
# call it), or None when the service knows no such place). A city doesn't move, so
# a hit is kept.
_places: dict[tuple[str, str], tuple[float, Optional[tuple[float, float, str]]]] = {}
_PLACES_MAX = 200

# WMO weather code → (description, local sprite key) for Open-Meteo's
# response. WeatherAPI.com uses its own numeric codes; the
# ``_local_icon_for_weatherapi`` helper handles that separately.
_WMO_CODES = {
    0: ("Clear sky", "theme-sun"),
    1: ("Mainly clear", "theme-sun"),
    2: ("Partly cloudy", "weather-partly-cloudy"),
    3: ("Overcast", "weather-cloud"),
    45: ("Foggy", "weather-fog"),
    48: ("Depositing rime fog", "weather-fog"),
    51: ("Light drizzle", "weather-rain"),
    53: ("Moderate drizzle", "weather-rain"),
    55: ("Dense drizzle", "weather-rain"),
    56: ("Light freezing drizzle", "weather-rain"),
    57: ("Dense freezing drizzle", "weather-rain"),
    61: ("Light rain", "weather-rain"),
    63: ("Moderate rain", "weather-rain"),
    65: ("Heavy rain", "weather-rain"),
    66: ("Light freezing rain", "weather-rain"),
    67: ("Heavy freezing rain", "weather-rain"),
    71: ("Light snow", "weather-snow"),
    73: ("Moderate snow", "weather-snow"),
    75: ("Heavy snow", "weather-snow"),
    77: ("Snow grains", "weather-snow"),
    80: ("Light rain showers", "weather-rain"),
    81: ("Moderate rain showers", "weather-rain"),
    82: ("Violent rain showers", "weather-rain"),
    85: ("Light snow showers", "weather-snow"),
    86: ("Heavy snow showers", "weather-snow"),
    95: ("Thunderstorm", "weather-thunder"),
    96: ("Thunderstorm with light hail", "weather-thunder"),
    99: ("Thunderstorm with heavy hail", "weather-thunder"),
}


def provider() -> str:
    """Active provider name. Falls back to ``open-meteo`` so a fresh
    deploy without operator action still gets a usable weather widget
    (the public Open-Meteo endpoint requires no key)."""
    raw = (get_setting(Settings.WEATHER_PROVIDER) or "").strip().lower()
    if raw in ("weatherapi", "weather-api", "weather_api"):
        return "weatherapi"
    return "open-meteo"


def is_enabled() -> bool:
    """Master gate. WeatherAPI requires a non-empty API key OR the
    call is guaranteed to 401; Open-Meteo just needs the master toggle
    on (no key needed)."""
    if not get_setting_bool(Settings.WEATHER_ENABLED):
        return False
    if provider() == "weatherapi":
        return bool((get_setting(Settings.WEATHER_API_KEY) or "").strip())
    return True


def supports_moon() -> bool:
    """True when the active provider returns moon-phase / illumination
    data. Drives the Apps moon-widget gate, the Telegram /moon
    command's "feature unavailable" message, and the AI palette
    context-block — when False, the moon block is omitted from the
    AI prompt so the model doesn't hallucinate phases it can't see."""
    return provider() == "weatherapi"


def base_url() -> str:
    """Per-provider base URL — resolved from ops config.

    Priority order:
      1. DB setting (``weather_api_base_url``) — operator's per-deploy
         override pasted in Admin → Weather.
      2. Env var (``WEATHER_WEATHERAPI_ENDPOINT`` or
         ``WEATHER_OPEN_METEO_ENDPOINT`` depending on active provider)
         — operator's `.env`-level default.
      3. Empty string — caller surfaces a "Configure the base URL in
         Admin → Weather (or set the env var)" error.

    Trailing slash stripped so ``base + "/forecast.json"`` composes
    cleanly regardless of how the operator typed it.
    """
    raw = (get_setting(Settings.WEATHER_API_BASE_URL) or "").strip().rstrip("/")
    if raw:
        return raw
    env_key = (EnvKey.WEATHER_WEATHERAPI_ENDPOINT
               if provider() == "weatherapi"
               else EnvKey.WEATHER_OPEN_METEO_ENDPOINT)
    return env_get(env_key).strip().rstrip("/")


def default_location() -> Optional[dict]:
    """Legacy operator-configured fallback location.

    Kept for back-compat — the admin Weather tab no longer surfaces
    these fields, but the seed values still round-trip on the wire
    and a deploy that hasn't been re-saved keeps using its old
    default. The active sampler + AI palette code path is now
    ``user_locations()`` — this default is consulted only when the
    user-location iterator returns NO locations (no users have
    configured a weather location in Settings → Profile yet).
    """
    return read_location_setting(
        Settings.WEATHER_DEFAULT_LAT,
        Settings.WEATHER_DEFAULT_LON,
        Settings.WEATHER_DEFAULT_LABEL,
    )


def user_locations() -> list[dict]:
    """Every distinct user-configured weather location across the
    `users.ui_prefs.weather_*` blocks. Deduplicated by quantised
    (lat, lon) so two users in the same city contribute one sample
    per tick instead of two. Returns a list of
    ``{lat, lon, label}`` dicts; empty when no user has configured
    a location yet.

    The lifespan sampler iterates this list per tick — one row per
    location per tick — so the AI palette + Telegram + per-user
    UI surfaces all have historical samples to draw from.
    """
    import json
    from logic.db import db_conn
    seen: set[tuple[float, float]] = set()
    locations: list[dict] = []
    try:
        with db_conn() as c:
            cur = c.execute(
                "SELECT ui_prefs FROM users WHERE disabled IS NULL OR disabled = 0"
            )
            for (raw,) in cur.fetchall():
                if not raw:
                    continue
                try:
                    prefs = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                if not isinstance(prefs, dict):
                    continue
                # The SPA writes the user's location under the shared
                # `userLat` / `userLon` / `userLabel` keys (see
                # `static/js/app-admin.js` save-prefs payload). The same
                # location feeds Weather, Prayer Times, and Prayer
                # reminders — it's no longer weather-specific. Legacy
                # `headerWeather*` / `weather_*` keys are migrated to these
                # at boot by migration 007, so only the canonical keys are
                # read here. Coerce via str() so Pyright narrows from
                # `Any | None` cleanly — empty / None values are caught by
                # the subsequent try/except. Skip the row when either coord
                # can't parse as a float (user typed garbage, blank, or
                # never configured a location).
                lat_raw = prefs.get("userLat")
                lon_raw = prefs.get("userLon")
                if lat_raw in (None, "") or lon_raw in (None, ""):
                    continue
                try:
                    lat = float(str(lat_raw))
                    lon = float(str(lon_raw))
                except (TypeError, ValueError):
                    continue
                key = (round(lat, 2), round(lon, 2))
                if key in seen:
                    continue
                seen.add(key)
                label_raw = prefs.get("userLabel") or ""
                locations.append({
                    "lat": lat,
                    "lon": lon,
                    "label": str(label_raw).strip(),
                })
    except Exception as e:  # noqa: BLE001
        print(f"[weather] user_locations read failed: {e}")
    return locations


def resolve_sampler_locations(
    default_fn: Optional[Callable[[], Optional[dict]]],
) -> list[dict]:
    """Distinct user weather locations for a per-tick location-driven
    sampler, falling back to the provider's own default location
    (``default_fn()``) ONLY when no user has configured a weather
    location yet (first-deploy / pre-bootstrap state).

    Returns a list of ``{lat, lon, label}`` dicts, or ``[]`` when neither
    a user location nor a provider default is available — the caller then
    logs its provider-specific "skipped — no locations" line and sleeps
    the tick. Shared by every location-driven sampler (weather,
    prayer-times) so the resolve-or-fall-back block isn't duplicated per
    sampler module — only the skip-log text differs, which stays at the
    call site.
    """
    locations = user_locations()
    if locations:
        return locations
    fallback = default_fn() if callable(default_fn) else None
    return [fallback] if isinstance(fallback, dict) and fallback else []


def _quantise_key(lat: float, lon: float) -> tuple[float, float]:
    """Round a lat/lon to 2 decimals so nearby coordinates share one cache entry."""
    return round(float(lat), 2), round(float(lon), 2)


def _cache_ttl() -> float:
    """Weather response cache TTL in seconds (tunable, default 600)."""
    try:
        return float(tuning_int(Tunable.WEATHER_CACHE_TTL_SECONDS))
    except (KeyError, ValueError, TypeError):
        return 600.0


def _fetch_timeout() -> float:
    """Per-request weather HTTP timeout in seconds (tunable)."""
    try:
        return float(tuning_int(Tunable.WEATHER_FETCH_TIMEOUT_SECONDS))
    except (KeyError, ValueError, TypeError):
        return 8.0


def invalidate_cache() -> None:
    """Drop every cached entry. Called from the Admin → Weather Save
    handler so a re-configured provider OR a switched provider takes
    effect immediately."""
    _cache.clear()
    _places.clear()


# Per-(provider, coord, error-signature) throttle for the fetch-error log
# line below. Errors are NOT cached (see fetch()), so a multi-tab refresh
# storm during an upstream outage re-probes on every render — without a
# throttle the [weather] error line would flood the log. ~60s window means
# a real outage logs promptly (first hit) then stays quiet until it changes
# or recurs after the window. Cap the dict so a long uptime cycling through
# many coords / messages can't grow it unbounded.
_error_log_throttle: dict = {}
_ERROR_LOG_THROTTLE_SECONDS = 60.0


def _log_fetch_error(provider_name: str, qkey, label: str, err, upstream: str) -> None:
    """Print a weather-fetch failure to stdout — which the persistent-log
    capture routes to the daily log file + Admin → Logs (the ``[weather]``
    tag). Makes an upstream key / quota / location / HTTP failure
    DIAGNOSABLE instead of silently producing empty widgets + null history
    rows. Throttled per (provider, coord, error-signature). The word
    "error" in the message intentionally lands it in the ERROR severity
    bucket — a failed weather fetch IS a real failure the operator should
    see."""
    try:
        sig = (provider_name, qkey[0], qkey[1], str(err)[:120])
        now = time.time()
        if (now - _error_log_throttle.get(sig, 0.0)) < _ERROR_LOG_THROTTLE_SECONDS:
            return
        if len(_error_log_throttle) > 200:
            _error_log_throttle.clear()
        _error_log_throttle[sig] = now
        loc = label or f"{qkey[0]},{qkey[1]}"
        print(
            f"[weather] {provider_name} fetch error for {loc}: {err}"
            + (f" (upstream={upstream})" if upstream else ""),
            flush=True,
        )
    except (OSError, ValueError, TypeError):
        # Logging must never break the fetch — swallow the realistic
        # print/format failures (broken stdout pipe, encoding, bad format).
        pass


async def fetch(lat: float, lon: float, *, label: str = "", force: bool = False) -> dict:
    """Fetch current + forecast (+ astronomy when WeatherAPI) for
    one lat/lon pair. Dispatches by ``provider()``.

    ``force=True`` bypasses the per-coord TTL cache and fetches a fresh
    response from the upstream — used by the explicit per-widget Refresh
    button so the operator gets current data on demand (the result is
    still written back to the cache for subsequent reads)."""
    if not is_enabled():
        return {"configured": False, "supports_moon": supports_moon(),
                "provider": provider()}
    active = provider()
    qkey = _quantise_key(lat, lon)
    key = (active, qkey[0], qkey[1])
    now = time.time()
    cached = _cache.get(key)
    if not force and cached and (now - cached[0]) < _cache_ttl():
        body = dict(cached[1])
        body["label"] = label or body.get("label") or ""
        body["cached"] = True
        return body
    if active == "weatherapi":
        body = await _fetch_weatherapi(
            qkey[0], qkey[1], label=label, fetched_at=int(now),
        )
    else:
        body = await _fetch_open_meteo(
            qkey[0], qkey[1], label=label, fetched_at=int(now),
        )
    if not body.get("error"):
        _cache[key] = (now, dict(body))
    else:
        # Surface the failure to stdout / log file / Admin → Logs (throttled)
        # — without this the request-path fetch returns the error silently
        # and the operator sees empty widgets with nothing in the logs.
        _log_fetch_error(active, qkey, label, body.get("error"), body.get("upstream") or "")
    body["cached"] = False
    return body


async def fetch_named(name: str, *, force: bool = False) -> dict:
    """The weather of a place given by name, such as "Cairo, Egypt".

    Same answer as ``fetch``, with the place that was found as its ``label``;
    ``place_not_found`` is set when the service knows no place of that name."""
    if not is_enabled():
        return await fetch(0.0, 0.0)
    out = {"configured": True, "supports_moon": supports_moon(), "provider": provider(), "label": name}
    try:
        at = await _find_place(name)
    except ValueError as e:
        _log_fetch_error(provider(), (name, ""), name, e, "")
        return {**out, "error": str(e)}
    if at is None:
        return {**out, "error": f"no place called {name!r}", "place_not_found": True}
    return await fetch(at[0], at[1], label=at[2], force=force)


def _place_label(asked: str, name: str, region: str, country: str) -> str:
    """What to call the place that was found: as it was asked for when that names it
    in full, else the place itself. A service guesses at a name it doesn't know, and
    "Cairoo, Egypt" is the town Egypt in Arkansas to one of them."""
    def plain(text: str) -> str:
        """Without case and accents, for comparing."""
        return "".join(c for c in unicodedata.normalize("NFKD", text.strip().casefold()) if not unicodedata.combining(c))

    city, *rest = (plain(part) for part in asked.split(","))
    if rest and city == plain(name) and all(part in (plain(region), plain(country)) for part in rest):
        return asked
    # In the United States a town is told apart by its state.
    where = region if region and country.startswith("United States") else country
    return f"{name}, {where}" if name and where else name or asked


async def _find_place(name: str) -> Optional[tuple[float, float, str]]:
    """A named place's coordinates and name from the active provider, or None when
    it knows none. Raises ValueError when the provider didn't answer."""
    active = provider()
    key = (active, name.casefold())
    known = _places.get(key)
    if known and (known[1] or time.time() - known[0] < _cache_ttl()):
        return known[1]
    if active == "weatherapi":
        params = {"key": (get_setting(Settings.WEATHER_API_KEY) or "").strip(), "q": name}
        try:
            place = as_dict((await _get_json(base_url() + "/current.json", params)).get("location"))
        except ValueError as e:
            if "no matching location" not in str(e).lower():
                raise
            place = {}
        lat, lon, region = _to_float(place.get("lat")), _to_float(place.get("lon")), place.get("region")
    else:
        answer = await _get_json(ExternalURL.OPEN_METEO_PLACES, {"name": name, "count": "1", "language": "en"})
        hits = answer.get("results")
        place = as_dict(hits[0]) if isinstance(hits, list) and hits else {}
        lat, lon, region = _to_float(place.get("latitude")), _to_float(place.get("longitude")), place.get("admin1")
    label = _place_label(name, *(str(x or "").strip() for x in (place.get("name"), region, place.get("country"))))
    found = None if lat is None or lon is None else (lat, lon, label)
    if len(_places) >= _PLACES_MAX:
        _places.clear()
    _places[key] = (time.time(), found)
    return found


# --------------------------------------------------------------------
# Open-Meteo (default — no API key required, NO moon data)
# --------------------------------------------------------------------
async def _get_json(url: str, params: dict) -> dict:
    """GET one weather answer. Raises ValueError with a reason fit to show.

    httpx's own text holds the full address, and for WeatherAPI.com the API key
    is part of it; that text went to the log, the page and Telegram."""
    try:
        async with httpx.AsyncClient(timeout=_fetch_timeout()) as client:
            r = await client.get(url, params=params)
            answer = as_dict(r.json()) if r.content else {}
    except httpx.TimeoutException:
        raise ValueError(f"no answer within {_fetch_timeout():.0f} s") from None
    except httpx.HTTPError as e:
        raise ValueError(f"could not reach the service ({type(e).__name__})") from None
    except ValueError:
        raise ValueError("the service sent something that isn't weather data; check its address") from None
    if r.status_code >= 400:
        err = answer.get("error")
        said = (err.get("message") if isinstance(err, dict) else answer.get("reason")) or ""
        raise ValueError(f"the service answered HTTP {r.status_code}" + (f": {said}" if said else ""))
    return answer


async def _fetch_open_meteo(
    lat: float, lon: float, *, label: str, fetched_at: int,
) -> dict:
    """Fetch + normalise current weather + forecast from the Open-Meteo provider
    into the compact ``{temp_c, humidity, wind_kmh, code, condition, forecast,
    ...}`` shape. Returns ``{configured: False, ...}`` when the base URL is unset."""
    upstream = base_url()
    if not upstream:
        return {"configured": False, "supports_moon": False, "provider": "open-meteo",
                "error": "Configure the Open-Meteo base URL in Admin → Weather "
                         "(or set the WEATHER_OPEN_METEO_ENDPOINT env var)"}
    params = {
        "latitude": str(lat),
        "longitude": str(lon),
        "current": "temperature_2m,weather_code,relative_humidity_2m,wind_speed_10m",
        "daily": (
            "temperature_2m_max,temperature_2m_min,weather_code,"
            "precipitation_sum,sunrise,sunset"
        ),
        "forecast_days": "7",
        "timezone": "auto",
    }
    try:
        j = await _get_json(upstream, params)
    except ValueError as e:
        return {"configured": True, "supports_moon": False, "provider": "open-meteo",
                "error": str(e), "label": label, "upstream": upstream}
    cur = as_dict(j.get("current"))
    code = safe_int(cur.get("weather_code"))
    desc, icon = _WMO_CODES.get(code, ("Unknown", "weather-cloud"))
    forecast = []
    _raw_daily = j.get("daily")
    daily = _raw_daily if isinstance(_raw_daily, dict) else {}
    times = daily.get("time") or []
    tmaxes = daily.get("temperature_2m_max") or []
    tmines = daily.get("temperature_2m_min") or []
    dcodes = daily.get("weather_code") or []
    precips = daily.get("precipitation_sum") or []
    sunrises = daily.get("sunrise") or []
    sunsets = daily.get("sunset") or []
    for i in range(min(len(times), 7)):
        try:
            d_code = int(dcodes[i]) if i < len(dcodes) else 0
        except (TypeError, ValueError):
            d_code = 0
        d_desc, _d_icon = _WMO_CODES.get(d_code, ("Unknown", "weather-cloud"))
        forecast.append({
            "date": times[i],
            "temp_max_c": tmaxes[i] if i < len(tmaxes) else None,
            "temp_min_c": tmines[i] if i < len(tmines) else None,
            "code": d_code,
            "condition": d_desc,
            "precip_mm": precips[i] if i < len(precips) else None,
            "sunrise": sunrises[i] if i < len(sunrises) else None,
            "sunset": sunsets[i] if i < len(sunsets) else None,
            # NO moon data on Open-Meteo — surface as None so downstream
            # consumers gate cleanly via `supports_moon`.
            "moonrise": None,
            "moonset": None,
            "moon_phase": None,
            "moon_illumination": None,
        })
    return {
        "configured": True,
        "supports_moon": False,
        "provider": "open-meteo",
        "label": label,
        "temp_c": cur.get("temperature_2m"),
        "humidity": cur.get("relative_humidity_2m"),
        "wind_kmh": cur.get("wind_speed_10m"),
        "code": code,
        "condition": desc,
        "icon": icon,
        "forecast": forecast,
        "upstream": upstream,
        "fetched_at": fetched_at,
        "timezone": j.get("timezone") or "",
        "timezone_abbrev": j.get("timezone_abbreviation") or "",
        "utc_offset_seconds": j.get("utc_offset_seconds") or 0,
    }


# --------------------------------------------------------------------
# WeatherAPI.com — requires API key, returns full astronomy block
# --------------------------------------------------------------------
# noinspection DuplicatedCode
async def _fetch_weatherapi(
    lat: float, lon: float, *, label: str, fetched_at: int,
) -> dict:
    """Fetch + normalise current weather + forecast (incl. moon data) from the
    WeatherAPI provider into the compact weather shape. Returns
    ``{configured: False, ...}`` when the API key is unset."""
    api_key = (get_setting(Settings.WEATHER_API_KEY) or "").strip()
    if not api_key:
        return {"configured": False, "supports_moon": True, "provider": "weatherapi"}
    base = base_url()
    if not base:
        return {"configured": False, "supports_moon": True, "provider": "weatherapi",
                "error": "Configure the WeatherAPI base URL in Admin → Weather "
                         "(or set the WEATHER_WEATHERAPI_ENDPOINT env var)"}
    upstream = base + "/forecast.json"
    params = {
        "key": api_key,
        "q": f"{lat},{lon}",
        "days": "7",
        "aqi": "no",
        "alerts": "no",
    }
    try:
        j = await _get_json(upstream, params)
    except ValueError as e:
        return {"configured": True, "supports_moon": True, "provider": "weatherapi",
                "error": str(e), "label": label, "upstream": upstream}
    # WeatherAPI signals key / quota / location failures via an in-body
    # ``{"error": {"code", "message"}}`` object — frequently with HTTP 200
    # (so raise_for_status above does NOT catch it). Without this check the
    # missing ``current`` block parses as temp_c=None and we'd report a
    # FALSE success: the sampler would write a useless null ("—") history
    # row and the widget would render an empty body with no explanation.
    # Surface it as a real error so callers skip it + the reason (e.g.
    # "API key has exceeded calls per month") reaches the logs + the
    # widget's empty-state. Common codes: 1002/2006/2008 (key invalid /
    # disabled), 2007 (monthly quota), 2009 (key has no access).
    if isinstance(j.get("error"), dict):
        err = j["error"]
        emsg = (str(err.get("message") or "").strip()) or "WeatherAPI returned an error"
        ecode = err.get("code")
        return {"configured": True, "supports_moon": True, "provider": "weatherapi",
                "error": (f"WeatherAPI error {ecode}: {emsg}" if ecode else emsg),
                "label": label, "upstream": upstream}
    current = (j.get("current") or {}) if isinstance(j.get("current"), dict) else {}
    cond_obj = (current.get("condition") or {}) if isinstance(current.get("condition"), dict) else {}
    code = safe_int(cond_obj.get("code"))
    desc = (cond_obj.get("text") or "Unknown").strip()
    location = (j.get("location") or {}) if isinstance(j.get("location"), dict) else {}
    forecast_obj = (j.get("forecast") or {}) if isinstance(j.get("forecast"), dict) else {}
    days_raw = forecast_obj.get("forecastday") or []
    forecast = []
    if isinstance(days_raw, list):
        for d in days_raw[:7]:
            if not isinstance(d, dict):
                continue
            day_block = as_dict(d.get("day"))
            astro = as_dict(d.get("astro"))
            day_cond = as_dict(day_block.get("condition"))
            forecast.append({
                "date": d.get("date") or "",
                "temp_max_c": day_block.get("maxtemp_c"),
                "temp_min_c": day_block.get("mintemp_c"),
                "code": safe_int(day_cond.get("code")),
                "condition": (day_cond.get("text") or "").strip(),
                "precip_mm": day_block.get("totalprecip_mm"),
                "humidity": day_block.get("avghumidity"),
                "uv_index": day_block.get("uv"),
                "sunrise": astro.get("sunrise") or "",
                "sunset": astro.get("sunset") or "",
                "moonrise": astro.get("moonrise") or "",
                "moonset": astro.get("moonset") or "",
                "moon_phase": astro.get("moon_phase") or "",
                "moon_illumination": _to_float(astro.get("moon_illumination")),
            })
    return {
        "configured": True,
        "supports_moon": True,
        "provider": "weatherapi",
        "label": label or (location.get("name") or "").strip(),
        "place": _place_label("", *(str(location.get(k) or "").strip() for k in ("name", "region", "country"))),
        "temp_c": current.get("temp_c"),
        "humidity": current.get("humidity"),
        "wind_kmh": current.get("wind_kph"),
        "code": code,
        "condition": desc,
        "icon": _local_icon_for_weatherapi(code, cond_obj.get("text") or ""),
        "forecast": forecast,
        "upstream": upstream,
        "fetched_at": fetched_at,
        "location": {
            "name": location.get("name") or "",
            "region": location.get("region") or "",
            "country": location.get("country") or "",
            "tz_id": location.get("tz_id") or "",
        },
    }


def _to_float(v):
    """Coerce a value to float; ``None`` when it's missing / unparseable."""
    if v is None:
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _local_icon_for_weatherapi(code: int, condition_text: str) -> str:
    """Map WeatherAPI condition code → local sprite key. Reference:
    https://www.weatherapi.com/docs/weather_conditions.json"""
    c = int(code or 0)
    text = (condition_text or "").lower()
    if c == 1000:
        return "theme-sun"
    if c == 1003:
        return "weather-partly-cloudy"
    if c in (1006, 1009):
        return "weather-cloud"
    if c in (1030, 1135, 1147):
        return "weather-fog"
    if c in (1063, 1150, 1153, 1168, 1171, 1180, 1183, 1186, 1189,
             1192, 1195, 1198, 1201, 1240, 1243, 1246):
        return "weather-rain"
    if c in (1066, 1069, 1072, 1114, 1117, 1204, 1207, 1210, 1213,
             1216, 1219, 1222, 1225, 1237, 1249, 1252, 1255, 1258,
             1261, 1264):
        return "weather-snow"
    if c in (1087, 1273, 1276, 1279, 1282):
        return "weather-thunder"
    if "sun" in text or "clear" in text:
        return "theme-sun"
    if "thunder" in text:
        return "weather-thunder"
    if "snow" in text or "blizzard" in text or "ice" in text:
        return "weather-snow"
    if "rain" in text or "drizzle" in text or "shower" in text:
        return "weather-rain"
    if "fog" in text or "mist" in text or "haze" in text:
        return "weather-fog"
    return "weather-cloud"

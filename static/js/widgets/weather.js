// noinspection NestedFunctionJS,FunctionContainsLoopsJS,FunctionWithMultipleLoopsJS,OverlyComplexFunctionJS,OverlyLongFunctionJS,OverlyLargeFunctionJS,ConstantOnRightSideOfComparisonJS,NestedFunctionCallJS,AnonymousFunctionJS
// noinspection DuplicatedCodeFragmentJS,DuplicatedCode,ChainedFunctionCallJS,ChainedMethodCallJS,ConditionalExpressionJS,NestedConditionalExpressionJS
// noinspection RedundantConditionalExpressionJS,MagicNumberJS,JSMagicNumber,FunctionWithMultipleReturnPointsJS,IfStatementWithTooManyBranchesJS,JSForIIterationOverNonNumericKeyJS
// noinspection NestedTemplateLiteralJS,JSUnusedLocalSymbols,JSUnusedGlobalSymbols,ElementNotExported,EmptyCatchBlockJS,UnusedCatchParameterJS
// noinspection JSVariableNamingConventionJS,LocalVariableNamingConventionJS,FunctionNamingConventionJS,BadName,BadVariableName,FunctionWithMoreThanThreeNegationsJS
// noinspection NegatedIfStatementJS,OverlyComplexBooleanExpressionJS,ContinueStatementJS,BreakStatementJS,ExceptionCaughtLocallyJS,PointlessBitwiseExpressionJS
// noinspection JSUnresolvedReference,JSUnresolvedFunction,JSUnresolvedVariable,XHTMLIncompatabilitiesJS,JSAccessInconsistentInXHTML,JSAsyncFunctionMissingAwait
// noinspection JSMissingAwait,JSUnfilteredForInLoop,IfStatementWithoutBlockJS,NegatedConditionalExpressionJS,JSNegatedConditionalExpression
// noinspection OverlyLongMethodJS,OverlyLargeMethodJS,OverlyComplexMethodJS,OverlyLongLambdaJS,OverlyLongAnonymousFunctionJS,JSCheckFunctionSignatures
// noinspection JSValidateTypes,JSPotentiallyInvalidUsageOfThis,JSIgnoredPromiseFromCall
/* global Alpine, Swal, I18N, t, AbortController, setTimeout, clearTimeout */
/* jshint esversion: 11, browser: true, devel: true, strict: implied, curly: false, bitwise: false, laxbreak: true, eqeqeq: false, forin: false, module: true, -W069 */

// Custom-dashboard WEATHER widget module.
//
// Per-widget render helpers (hero temp + forecast strip + per-card
// location/unit overrides). The shared weather STATE (`this.weather`) +
// fetch (`loadHeaderWeather`) live in app-topbar.js (topbar chip shares
// them); `appsWeatherIconId` stays in app-apps.js (the generic tile
// decoration icon + topbar read it). This module references those via
// `this.` — everything merges into one Alpine component.
//
// See clock.js for the per-widget module contract.

// Cards with a place of their own, by `_cardWeatherPlace` key. Kept outside the component on
// purpose: each card's effect writes here, and a reactive map would make two
// cards set each other off for ever.
const _cardPlaces = new Map();
let _cardTimer = null;

export const helpers = {
  // The place a card has of its own, as {key, query}, or null when it shows
  // the user's place. Coordinates win; a name alone is looked up by the
  // server. A card with a name never falls back to the user's weather: that
  // put one city's weather under another city's name.
  _cardWeatherPlace(item) {
    const opts = this.effectiveWeatherOpts(item);
    if (opts.follow) {
      return null;
    }
    const label = opts.label.trim();
    if (opts.lat !== null && opts.lng !== null) {
      return {
        key: opts.lat.toFixed(4) + ':' + opts.lng.toFixed(4),
        query: 'lat=' + opts.lat + '&lon=' + opts.lng + (label ? ('&label=' + encodeURIComponent(label)) : ''),
      };
    }
    return label ? {key: 'name:' + label.toLowerCase(), query: 'place=' + encodeURIComponent(label)} : null;
  },
  // Per-card weather payload — for a card with a place of its own, returns
  // that place's fetch from `_perCardWeatherCache`; else returns the global
  // `this.weather`.
  // The fetch helper `_ensurePerCardWeather(item)` triggers a one-shot
  // GET on first read; subsequent reads serve from cache until the
  // TTL expires (matching the existing 10-min topbar cache window).
  // Module-scope cache keyed on the place so multiple cards at the
  // SAME location share one fetch.
  effectiveWeather(item) {
    const place = this._cardWeatherPlace(item);
    if (!place) {
      return this.weather || null;
    }
    if (!this._perCardWeatherCache) {
      this._perCardWeatherCache = {};
    }
    const entry = this._perCardWeatherCache[place.key];
    return (entry && entry.data) || null;
  },
  _ensurePerCardWeather(item) {
    const place = this._cardWeatherPlace(item);
    if (!place) {
      return;
    }
    if (!this._perCardWeatherCache) {
      this._perCardWeatherCache = {};
    }
    const key = place.key;
    _cardPlaces.set(key, item);
    if (!_cardTimer) {
      _cardTimer = setInterval(() => this._refreshPerCardWeather(), 10 * 60 * 1000);
    }
    const now = Date.now();
    const entry = this._perCardWeatherCache[key];
    if (entry && (now - entry.ts) < 10 * 60 * 1000) {
      return;
    }
    // Mark in-flight so a rapid re-render doesn't fan out N fetches
    // for the same key during the first paint.
    if (entry && entry.pending) {
      return;
    }
    this._perCardWeatherCache[key] = {
      ts: now, data: (entry && entry.data) || null, pending: true,
    };
    try {
      fetch('/api/weather?' + place.query)
        .then(r => r.ok ? r.json() : null)
        .then(j => {
          // A null body (HTTP error) or a configured+error / null-temp
          // body (e.g. WeatherAPI quota) is NOT a usable reading — keep
          // the last-known-good (stale) so an override-mode card shows the
          // last real values instead of going blank. Mark stale + preserve
          // the prior `ts` so the freshness label keeps aging from the last
          // good fetch. Only overwrite when the prior value wasn't good
          // either (so a genuine first-load empty still surfaces).
          const jOk = j && typeof j === 'object' && j.temp_c != null;
          const priorEntry = this._perCardWeatherCache[key] || {};
          const priorData = priorEntry.data;
          if (!jOk && priorData && priorData.temp_c != null) {
            priorData._stale = true;
            if (j && j.error) {
              priorData._stale_error = j.error;
            }
            this._perCardWeatherCache[key] = {
              ts: priorEntry.ts || now, data: priorData, pending: false,
            };
          } else {
            this._perCardWeatherCache[key] = {
              ts: Date.now(), data: j || null, pending: false,
            };
          }
        })
        .catch(() => {
          // Leave the stale data + clear pending so a future re-render
          // can retry the fetch on the next cache window.
          this._perCardWeatherCache[key] = {
            ts: now, data: (entry && entry.data) || null, pending: false,
          };
        });
    } catch (_) {
      this._perCardWeatherCache[key] = {
        ts: now, data: null, pending: false,
      };
    }
  },
  // Where this device is by the weather service's name for it ("Brooklyn, New
  // York"), or '' while the weather is for another place or the service gave none.
  _herePlace() {
    return (this.weather && this.weather.here && this.weather.place) || '';
  },
  // The place a card names: the card's own text for its coordinates, but the
  // place that was really found for a name that was looked up.
  appsWidgetWeatherPlace(item) {
    const own = this.effectiveWeatherOpts(item);
    const w = this.effectiveWeather(item) || {};
    const read = (w.here && w.place) || w.label || '';
    return own.lat === null || own.lng === null ? read || own.label : own.label || read;
  },
  // Whether the first reading for a card is still on its way.
  appsWidgetWeatherLoading(item) {
    const own = this._cardWeatherPlace(item);
    return own ? !!((this._perCardWeatherCache || {})[own.key] || {}).pending : this._weatherLoading;
  },
  // Why a weather card is empty.
  appsWidgetWeatherEmpty(item) {
    if (this.weather && this.weather.configured === false) {
      return this.t('apps.custom.widget_weather_admin_disabled');
    }
    const own = this._cardWeatherPlace(item);
    if (this.appsWidgetWeatherLoading(item)) {
      return this.t(this._waitingFor(!own && this.weatherFollowDevice, 'apps.custom.widget_weather_loading'));
    }
    if (own && (this.effectiveWeather(item) || {}).place_not_found) {
      return this.t('apps.custom.widget_weather_place_unknown', {name: this.effectiveWeatherOpts(item).label});
    }
    return this.t(own || this.weatherPlaceKnown()
      ? 'apps.custom.widget_weather_no_data' : 'apps.custom.widget_weather_no_location');
  },
  // Format a temperature value (the backend stores Celsius) honouring
  // the per-card units override (Fahrenheit when units=imperial). Used
  // by the hero temp + the forecast strip so every °-display reflects
  // the operator's choice.
  // Cards with a place of their own fetch again on the header's rhythm, and
  // when the card's refresh button is pressed.
  _refreshPerCardWeather() {
    for (const [key, item] of _cardPlaces) {
      const entry = (this._perCardWeatherCache || {})[key];
      if (entry && !entry.pending) {
        entry.ts = 0;
        this._ensurePerCardWeather(item);
      }
    }
  },
  // The card's own unit, or the one picked in the profile.
  appsWidgetWeatherIsF(item) {
    const opts = this.effectiveWeatherOpts(item);
    return (!opts.follow && opts.units)
      ? opts.units === 'imperial' : this.headerWeatherUnit === 'f';
  },
  appsWidgetWeatherTemp(item, tempC) {
    if (tempC === null || tempC === undefined || isNaN(tempC)) {
      return '';
    }
    if (this.appsWidgetWeatherIsF(item)) {
      const f = (tempC * 9 / 5) + 32;
      return Math.round(f) + '°F';
    }
    return Math.round(tempC) + '°C';
  },
  // Wind value + unit — mirrors appsWidgetWeatherTemp's per-card units
  // handling so an imperial-units card shows mph (not km/h), and routes
  // the unit through t() (the binding previously hard-appended a raw
  // English/metric ' km/h' with no i18n + ignored the units toggle).
  appsWidgetWindLabel(item, kmh) {
    if (kmh === null || kmh === undefined || isNaN(kmh)) {
      return '';
    }
    const opts = this.effectiveWeatherOpts(item);
    if (!opts.follow && opts.units === 'imperial') {
      const mph = Math.round(kmh * 0.621371);
      return this.t('apps.custom.widget_weather_wind_mph', {n: mph}) || (mph + ' mph');
    }
    const k = Math.round(kmh);
    return this.t('apps.custom.widget_weather_wind_kmh', {n: k}) || (k + ' km/h');
  },
  // N-day rollup for the weather widget's forecast strip. Cap N from
  // the per-card override (`weather_forecast_days`, default 4, range
  // 0-7). N=0 → empty array → markup hides the forecast strip
  // entirely. The forecast source is `effectiveWeather(item).forecast`
  // so override-mode cards see THEIR location's forecast.
  appsWidgetWeatherForecast(item) {
    const w = this.effectiveWeather(item) || {};
    const f = Array.isArray(w.forecast) ? w.forecast : [];
    if (!f.length) {
      return [];
    }
    const opts = item ? this.effectiveWeatherOpts(item) : null;
    const cap = opts ? opts.forecast_days : 4;
    if (cap <= 0) {
      return [];
    }
    // Skip today (forecast[0]) when there are MORE than `cap` future
    // days available — today's hero already shows today. When the
    // forecast is short (only today + a few), include today in the
    // strip so the card isn't empty.
    const start = f.length > cap ? 1 : 0;
    const out = [];
    for (let i = start; i < start + cap && i < f.length; i++) {
      const day = f[i] || {};
      let name = '';
      try {
        if (day.date) {
          name = new Date(day.date + 'T12:00:00').toLocaleDateString([], {weekday: 'short'});
        }
      } catch (_) {
        name = '';
      }
      // Pre-format hi/lo using the per-card units helper so the markup
      // can bind `x-text="d.hi_label"` regardless of source.
      const hi = day.temp_max_c != null ? day.temp_max_c : null;
      const lo = day.temp_min_c != null ? day.temp_min_c : null;
      out.push({
        name: name || ('+' + (i - start + 1) + 'd'),
        hi: hi != null ? Math.round(hi) : null,
        lo: lo != null ? Math.round(lo) : null,
        hi_label: this.appsWidgetWeatherTemp(item, hi),
        lo_label: this.appsWidgetWeatherTemp(item, lo),
        icon: this.appsWeatherIconId(day.condition || w.condition || ''),
      });
    }
    return out;
  },
  // True when the weather widget should render the condition row
  // (rain / cloudy / wind chips). Per-card opt; default true.
  appsWidgetWeatherShowConditions(item) {
    if (!item) {
      return true;
    }
    return this.effectiveWeatherOpts(item).show_conditions;
  },
  // Effective Weather-widget options — same shape as clock. Falls back
  // to the global weather settings (this.weather + scheduler defaults)
  // when follow_user=true OR the override field is unset.
  effectiveWeatherOpts(item) {
    const opts = (item && item.opts) || {};
    const follow = (opts.follow_user !== false);
    const units = (!follow && opts.weather_units) || '';  // '' = follow user prefs
    const lat = (!follow && typeof opts.weather_lat === 'number') ? opts.weather_lat : null;
    const lng = (!follow && typeof opts.weather_lng === 'number') ? opts.weather_lng : null;
    const label = (!follow && opts.weather_label) || '';
    const fcdRaw = (typeof opts.weather_forecast_days === 'number')
      ? opts.weather_forecast_days : 4;  // default = 4 days
    const showCond = (opts.weather_show_conditions !== false);  // default = show
    return {
      follow,
      units: (units === 'imperial' ? 'imperial' : (units === 'metric' ? 'metric' : '')),
      lat,
      lng,
      label,
      forecast_days: Math.max(0, Math.min(7, fcdRaw)),
      show_conditions: showCond,
    };
  },
};

export const widget = {
  kind: 'weather',
  supportsRefresh: true,
  // Dynamic decoration: the current condition's weather glyph.
  decorationIcon(c) {
    const condition = (c.weather && c.weather.condition) || '';
    const slug = (typeof c.appsWeatherIconId === 'function')
      ? c.appsWeatherIconId(condition)
      : 'icon-weather-cloud';
    return slug.startsWith('icon-') ? slug : ('icon-' + slug);
  },
  freshnessObj(c) {
    return c.weather;
  },
  hasData(c) {
    if (c.weather && c.weather.configured === false) {
      return false;
    }
    return !!(c.weather && c.weather.temp_c != null);
  },
  refresh(c) {
    c._refreshPerCardWeather();
    return c.loadHeaderWeather(true);
  },
};

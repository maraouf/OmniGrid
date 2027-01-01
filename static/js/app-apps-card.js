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
/* jshint esversion: 11, browser: true, devel: true, strict: implied, curly: false, bitwise: false, laxbreak: true, eqeqeq: false, forin: false, -W069 */
// Per-app-card helpers (status pill class + reason text + latency
// labels + per-instance sparkline + chip aria/title + per-port pill
// state + clickable port URLs + Show-all toggle + per-card extras
// gate + card-span + per-host apps-pill rollup). Plus the bulk
// per-card probe-all + open-all pill handlers. Split from
// app-apps.js (the orchestration file) when it crossed the
// 3000-line split-candidate threshold.
//
// Module-scope state (per-flush memos + sparkline cache) lives in the
// shared `app-apps-state.js` module so every sibling app-apps* file
// observes the same cache identity (a WeakMap declared per-file would
// see different keys even though the source app object is the same).
// `_set*` helpers are used to mutate `let`-bindings exported across
// the module boundary — ESM `export let` re-exports a LIVE binding
// but importers can't assign through it, so the setters wrap the
// re-assignment.
import {
  _anyAppExtrasMatchCache,
  _hostAppsHealthFlushCache,
  _setHostAppsHealthFlushCache,
  _hostAppsHealthFlushScheduled,
  _setHostAppsHealthFlushScheduled,
  _clearHostAppsHealthFlushCache,
} from './app-apps-state.js?v=__APP_VERSION__';

export default {
  // Per-card chip class for the status pill.
  appStatusPillClass(status) {
    if (status === 'up') {
      return 'pill-ok';
    }
    if (status === 'down') {
      return 'pill-error';
    }
    if (status === 'degraded') {
      return 'pill-warning';
    }
    return 'pill-muted';
  },

  // The word for the status of an app, one instance, a host's group of apps or
  // a host's app chip. One without a result because every check is switched off
  // reads "not checked", not "unknown".
  appStatusLabel(x) {
    const status = (x && x.status) || 'unknown';
    if (status === 'unknown') {
      const checks = (x && (x.instances || x.apps)) || [x];
      // A host's chip carries its check settings, the others only the flag.
      const off = i => !!i && (i.probe ? !i.probe.enabled : i.probe_enabled === false);
      if (checks.length && checks.every(off)) {
        return this.t('apps.status_not_checked');
      }
    }
    return this.t('apps.status_' + status) || status;
  },

  // Diagnosis reason for a non-up Apps instance — answers "why is this
  // degraded / down?" at a glance. Prefers a specific failing port's
  // error (multi-port chips), then the chip-level rollup error, then a
  // generic fallback. Probe error strings come straight from the
  // sampler (timeout / ConnectionRefusedError / unexpected status 404 /
  // …) and stay un-translated — they're diagnostic, not UI chrome.
  // Returns '' for up instances so the template can gate on it.
  appsInstanceReason(inst) {
    if (!inst || inst.status === 'up') {
      return '';
    }
    if (inst.status === 'unknown' && inst.probe_enabled === false) {
      return this.t('apps.reason_probe_off');
    }
    if (inst.status === 'unknown') {
      return this.t('apps.reason_no_probe') || 'No probe result yet';
    }
    const pr = (inst.port_results || []).find((p) => p && !p.alive && p.error);
    if (pr) {
      return this.t('apps.reason_port', {port: pr.port, error: pr.error})
        || ('Port ' + pr.port + ': ' + pr.error);
    }
    const lp = inst.last_probe;
    if (lp && lp.error) {
      return lp.error;
    }
    return this.t('apps.reason_unreachable') || 'Probe failed (no detail)';
  },

  // Latency unit — single i18n point for the "Nms" suffix used across every
  // Apps surface (bare form). Parenthesised form via appsLatencyParen().
  // Keeps the unit out of template-literal concatenation so RTL / non-Latin
  // locales can place / translate it (ms vs мс vs ミリ秒).
  appsLatencyMs(n) {
    // Group thousands per the browser locale ("1,234" / "1.234") and let
    // the i18n format own the space + unit ("{n} ms").
    const num = (typeof n === 'number') ? n.toLocaleString() : n;
    return this.t('common.latency_ms', {n: num}) || (num + ' ms');
  },

  appsLatencyParen(n) {
    const num = (typeof n === 'number') ? n.toLocaleString() : n;
    return this.t('common.latency_paren', {n: num}) || ('(' + num + ' ms)');
  },

  // Host-drawer chip-strip tooltip: "<name> — <status> (<rtt>ms)". The
  // name+status base (incl. its separator) lives in the i18n format string
  // so locales control the separator; rtt is appended via the latency key.
  appsChipTitle(app) {
    const name = (app && (app.name || (app.catalog && app.catalog.name))) || '';
    const status = this.appStatusLabel(app);
    let s = this.t('apps.chip_tooltip', {name, status}) || (name + ' — ' + status);
    const rtt = app && app.last_probe && app.last_probe.rtt_ms;
    if (rtt != null) {
      s += ' ' + this.appsLatencyParen(rtt);
    }
    return s;
  },

  // Chip-strip accessible name — name + status only (the latency is noise in
  // a screen-reader announcement).
  appsChipAriaLabel(app) {
    const name = (app && (app.name || (app.catalog && app.catalog.name))) || '';
    const status = this.appStatusLabel(app);
    return this.t('apps.chip_tooltip', {name, status}) || (name + ' — ' + status);
  },

  // Apps instance host-row tooltip: canonical address, plus the operator
  // label when it differs. Separator lives in the i18n format string.
  appsInstanceHostTitle(inst) {
    const base = (inst && (inst.host_address || inst.host_id)) || '';
    const label = (inst && inst.host_label) || '';
    if (label && label !== base) {
      return this.t('apps.host_tooltip', {host: base, label}) || (base + ' — ' + label);
    }
    return base;
  },

  // Tri-state for a per-port pill: 'up' (alive===true), 'down'
  // (alive===false), 'unknown' (alive null/undefined = PENDING — the
  // port is configured on the chip but the sampler hasn't probed it
  // yet). Drives the pill + status-dot colour class.
  appsPortState(pr) {
    if (!pr) {
      return 'unknown';
    }
    if (pr.alive === true) {
      return 'up';
    }
    if (pr.alive === false) {
      return 'down';
    }
    return 'unknown';
  },

  // Clickable-port URL: when a port is flagged `open_url` (per-port
  // checkbox in the catalog template / instance editor), return
  // <scheme>://<host>:<port> so the pill renders as a link. Works on ANY
  // protocol — the operator ticked the box, so they know the port serves
  // a browsable URL even if it's labelled tcp (e.g. an app on a bare-TCP
  // chip that actually speaks HTTP). Scheme follows the protocol: https
  // for `https`, otherwise http. Empty string ⇒ not clickable.
  // `ctx` says which host; `app` is the app entry, needed only where `ctx` is
  // a host row, whose own `url` is not the app's. The port that belongs to the
  // app's address opens that address: behind a reverse proxy it is closed on
  // the host itself (the same split as `resolve_chip_probe_target`).
  appsPortHref(pr, ctx, app = ctx) {
    if (!pr || !pr.open_url || !pr.port) {
      return '';
    }
    const address = String((app && app.url) || '').trim();
    const own = /^http(s?):\/\/(?:\[[^\]]+]|[^/:?#]+)(?::(\d+))?(?:[/?#]|$)/i.exec(address);
    if (own && Number(own[2] || (own[1] ? 443 : 80)) === Number(pr.port)) {
      return address;
    }
    const host = ctx && (ctx.host_address || ctx.address || ctx.host || ctx.host_id || ctx.id);
    if (!host) {
      return '';
    }
    const proto = String(pr.protocol || '').toLowerCase();
    const base = (proto === 'https' ? 'https' : 'http') + '://' + host + ':' + pr.port;
    // Append the per-port HTTP path (e.g. Pi-hole's /admin/) so the link
    // lands on the app's real entry point, not the bare host root. Uses the
    // same `probe_path` the HTTP health probe hits; normalise to a leading
    // slash. A bare '/' adds nothing, so skip it. BUT health-check endpoints
    // (/ping, /api/v1/info, /healthz, …) are NOT user-facing pages — the
    // probe keeps hitting them, but the clickable link drops them so it
    // opens the app's UI root instead of a JSON/health response.
    let path = String(pr.probe_path || '').trim();
    if (path && path !== '/' && !this._isHealthCheckPath(path)) {
      if (path[0] !== '/') {
        path = '/' + path;
      }
      return base + path;
    }
    return base;
  },

  // True when a probe_path is a health/status endpoint (not a navigable
  // page) — so appsPortHref drops it from the clickable URL while the
  // probe still hits it. Matches the common health paths + the `/api/vN/…`
  // info/health family. Trailing slashes are ignored.
  _isHealthCheckPath(path) {
    const p = String(path || '').trim().toLowerCase().replace(/\/+$/, '');
    if (!p) {
      return false;
    }
    const exact = [
      '/ping', '/health', '/healthz', '/healthcheck', '/api/health', '/api/healthz',
      '/status', '/-/healthy', '/-/ready', '/livez', '/readyz', '/health/ready',
      '/health/live', '/health/ready', '/health/started',
      '/metrics', '/-/metrics',
    ];
    if (exact.includes(p)) {
      return true;
    }
    // /api/v1/info (NetData), /api/v2/info, /api/v1/health, etc.
    if (/^\/api\/v\d+\/(?:info|health|status|ready)$/.test(p)) {
      return true;
    }
    // Prometheus / k8s style: /-/health, /-/health/live, /-/health/ready,
    // /-/live, /-/started, /healthz/live, etc.
    return /^\/-\/health(?:\/(?:live|ready|started))?$/.test(p)
      || /^\/-\/(?:live|started)$/.test(p)
      || /^\/healthz?\/(?:live|ready|started)$/.test(p);
  },

  // True when at least one per-app extras partial matches the app —
  // gates the per-app-extras `<template x-for>` so non-matching apps
  // skip the iteration entirely (saves N empty wrapper divs per
  // non-matching app card). Memoized per-flush via WeakMap so the
  // registry walk is one-shot per app per flush regardless of how
  // many bindings consult it.
  anyAppExtrasMatch(app) {
    if (!app) {
      return false;
    }
    if (_anyAppExtrasMatchCache.has(app)) {
      return _anyAppExtrasMatchCache.get(app);
    }
    const ext = (window.OG_APPS_EXTENDERS || []);
    const cat = app.catalog || {};
    const slug = String(cat.slug || '').trim().toLowerCase();
    const name = String(app.name || '').toLowerCase();
    let matched = false;
    for (const e of ext) {
      if (!e || !Array.isArray(e.slugs)) {
        continue;
      }
      // App-level-only apps (e.g. AdGuard: aggregated extras rendered ONCE
      // per card) opt OUT of the per-instance extras loop via
      // `instanceExtras: false`. They render through `anyAppAggExtrasMatch`
      // instead.
      if (e.instanceExtras === false) {
        continue;
      }
      for (const s of e.slugs) {
        const needle = String(s).toLowerCase();
        // Exact slug wins; loose name-substring only as a de-linked-chip
        // fallback (no slug) — see anyAppAggExtrasMatch for the full rationale
        // (a short alias like 'adguard' must not match "AdGuard Home Sync").
        if (slug === needle || (!slug && needle && name.indexOf(needle) !== -1)) {
          matched = true;
          break;
        }
      }
      if (matched) {
        break;
      }
    }
    _anyAppExtrasMatchCache.set(app, matched);
    return matched;
  },

  // App-LEVEL aggregated extras gate. True when ANY registered per-app
  // extender flags `appLevelExtras: true` AND matches this app (slug or
  // name). Drives the single app-level extras slot in `apps-card.html`
  // (rendered ONCE per card with `app` in scope) — distinct from
  // `anyAppExtrasMatch`, which drives the per-INSTANCE extras loop. An
  // app uses exactly one of the two (AdGuard = app-level; Speedtest /
  // APC = per-instance), so the two gates never both fire for one app.
  anyAppAggExtrasMatch(app) {
    if (!app) {
      return false;
    }
    const ext = (window.OG_APPS_EXTENDERS || []);
    const cat = app.catalog || {};
    const slug = String(cat.slug || '').trim().toLowerCase();
    const name = String(app.name || '').toLowerCase();
    for (const e of ext) {
      if (!e || e.appLevelExtras !== true || !Array.isArray(e.slugs)) {
        continue;
      }
      for (const s of e.slugs) {
        const needle = String(s).toLowerCase();
        // Exact catalog-slug match ALWAYS wins. The loose name-substring
        // match is a FALLBACK only for de-linked chips (no catalog slug) —
        // without this guard a short alias like 'adguard' substring-matches
        // a DIFFERENT app whose NAME merely contains it (e.g. "AdGuard Home
        // Sync", slug "adguardhome-sync"), wrongly pulling in the app-level
        // (fleet) card AND suppressing that app's own per-instance skill card
        // (gated on !anyAppAggExtrasMatch) — i.e. "no actions" + an empty box.
        if (slug === needle) {
          return true;
        }
        if (!slug && needle && name.indexOf(needle) !== -1) {
          return true;
        }
      }
    }
    return false;
  },

  // Aggregate app-health summary for a host's pinned apps — drives the
  // Hosts-view row "N apps" badge (count) AND its colour (aggregate
  // health). Returns {total, up, down, unknown, state} where state is
  // '' (no apps) / 'warn' (>=1 app down) / 'ok' (all up; pending/unknown
  // apps don't count as a failure). DELIBERATELY a separate signal from
  // the host's reachability status dot: amber on that dot means
  // 'paused', so app-degraded gets its own badge rather than overloading
  // the load-bearing 6-value status enum. Derived purely from h.apps
  // (already reconciled in place), so the badge updates with the row.
  hostAppsHealth(h) {
    const _key = (h && h.id) || null;
    if (_key !== null) {
      if (_hostAppsHealthFlushCache === null) {
        const _fresh = new Map();
        _setHostAppsHealthFlushCache(_fresh);
        if (!_hostAppsHealthFlushScheduled) {
          _setHostAppsHealthFlushScheduled(true);
          queueMicrotask(_clearHostAppsHealthFlushCache);
        }
        const _res0 = this._hostAppsHealthCompute(h);
        _fresh.set(_key, _res0);
        return _res0;
      }
      const _hit = _hostAppsHealthFlushCache.get(_key);
      if (_hit !== undefined) {
        return _hit;
      }
      const _res = this._hostAppsHealthCompute(h);
      _hostAppsHealthFlushCache.set(_key, _res);
      return _res;
    }
    return this._hostAppsHealthCompute(h);
  },

  // Uncached compute behind the per-flush memo above.
  // Tracks `degraded` as a first-class counter (was silently lumped into
  // `unknown`, which hid the count from the host-row apps pill); state is
  // 'warn' when any apps are down OR degraded so the pill flips amber on
  // partial-outage too. Operators reading the pill see the breakdown via
  // the new degraded/down chips beside the total count.
  _hostAppsHealthCompute(h) {
    const apps = (h && Array.isArray(h.apps)) ? h.apps : [];
    const total = apps.length;
    if (!total) {
      return {total: 0, up: 0, down: 0, degraded: 0, unknown: 0, state: ''};
    }
    let up = 0;
    let down = 0;
    let degraded = 0;
    let unknown = 0;
    for (const a of apps) {
      const s = a && a.status;
      if (s === 'up') {
        up += 1;
      } else if (s === 'down') {
        down += 1;
      } else if (s === 'degraded') {
        degraded += 1;
      } else {
        unknown += 1;
      }
    }
    return {
      total,
      up,
      down,
      degraded,
      unknown,
      state: (down > 0 || degraded > 0) ? 'warn' : 'ok',
    };
  },

  // Per-port pill tooltip: "<status> (<rtt>ms) — <error>" (rtt + error both
  // optional). status + the error separator route through i18n; the error
  // text itself is the un-translated probe diagnostic from the sampler.
  // A pending (configured-but-unprobed) port reads "pending".
  appsPortTitle(pr) {
    if (!pr) {
      return '';
    }
    const state = this.appsPortState(pr);
    let s;
    if (state === 'up') {
      s = this.t('apps.status_up') || 'up';
    } else if (state === 'down') {
      s = this.t('apps.status_down') || 'down';
    } else {
      s = this.t('apps.port_pending') || 'pending';
    }
    if (pr.rtt_ms != null) {
      s += ' ' + this.appsLatencyParen(pr.rtt_ms);
    }
    if (pr.error) {
      s += this.t('apps.error_suffix', {error: pr.error}) || (' — ' + pr.error);
    }
    return s;
  },

  // ----------------------------------------------------------------
  // Apps detail / debug drawer — mirrors the host drawer. Clicking an
  // app card opens drawerApp; each instance has a "Show debug" panel
  // that lazy-fetches /api/services/{host}/{idx}/debug (the resolved
  // probe target, chip + catalog config, latest per-port outcomes) so
  // the operator can see WHY an instance on a host isn't reporting.
  // ----------------------------------------------------------------
  drawerApp: null,
  appDebug: {},      // { "<host_id>:<idx>": { loading, error, data } }
  appDebugOpen: {},  // { "<host_id>:<idx>": bool }

  appInstanceKey(inst) {
    return (inst && (inst.host_id + ':' + inst.service_idx)) || '';
  },

  // ----- Per-app extension hooks -------------------------------
  // Generic dispatchers that walk `window.OG_APPS_EXTENDERS`
  // (registered by each per-app SPA module under
  // `static/js/apps/<slug>.js`) to decide per-app variations
  // (card span, api_key support, extras-panel visibility).
  //
  // Resolve the grid-column span for one app card. Default = 1.
  // Per-app modules can request a wider span via the registered
  // ``cardSpan`` extender (see `static/js/apps/*.js`). The first
  // matching extender that returns >1 wins; absent extenders
  // fall through to default 1.
  appsCardSpan(app) {
    const ext = (window.OG_APPS_EXTENDERS || []);
    for (const e of ext) {
      if (e && typeof e.cardSpan === 'function') {
        const span = e.cardSpan(app);
        if (typeof span === 'number' && span > 1) {
          return span;
        }
      }
    }
    return 1;
  },

  // Whether a given app TEMPLATE supports an extras panel — drives
  // the visibility of the per-template + per-instance "Show extras"
  // checkboxes in the Admin → Apps editors. Registry-driven via
  // `window.OG_APPS_EXTENDERS` — any per-app module registered in
  // `static/js/apps/*.js` is treated as extras-capable. The
  // argument is the editor's current slug (catalog `slug` field)
  // OR the chip's catalog_name / app name; substring match against
  // each extender's `slugs` array.
  appsTemplateSupportsExtras(slugOrName) {
    const s = String(slugOrName || '').toLowerCase();
    if (!s) {
      return false;
    }
    const ext = (window.OG_APPS_EXTENDERS || []);
    for (const e of ext) {
      if (e && Array.isArray(e.slugs)) {
        for (const slug of e.slugs) {
          if (s.indexOf(String(slug).toLowerCase()) !== -1) {
            return true;
          }
        }
      }
    }
    return false;
  },

  // Whether a given app TEMPLATE requires a per-instance api_key.
  // Slug-keyed lookup against the backend's per-app registry —
  // delivered via `/api/me`'s `client_config.apps_module_slugs`
  // list. Per-app modules that DECLARE `requires_api_key()` get
  // a positive hit; others fall through to false. Centralised
  // here so the editor's API-key field + Test-credential button
  // can render uniformly without per-app SPA literals.
  appsTemplateRequiresApiKey(slugOrName) {
    const s = String(slugOrName || '').toLowerCase();
    if (!s) {
      return false;
    }
    const ext = (window.OG_APPS_EXTENDERS || []);
    for (const e of ext) {
      if (e && Array.isArray(e.slugs)) {
        for (const slug of e.slugs) {
          if (s.indexOf(String(slug).toLowerCase()) !== -1 && e.requiresApiKey) {
            return true;
          }
        }
      }
    }
    return false;
  },

  // Resolve the effective "show extras" boolean for one instance,
  // honouring the tri-state per-instance override + the template
  // default. Resolution order:
  //   1. Per-instance `inst.show_extras` (true / false) — explicit
  //      operator opt-in or opt-out for THIS instance regardless of
  //      template. null / undefined means "inherit".
  //   2. App-level `app.catalog.show_extras` (true / false) — the
  //      template's default that every uninherited instance follows.
  //   3. Neither set: a module that reports a lot (cardSpan >= 2) shows it.
  // This is about the detail panel in the app's drawer; the card's figures
  // follow appsShowsFigures().
  appsShowExtras(app, inst) {
    // Explicit per-instance / per-template flag ALWAYS wins.
    if (inst && typeof inst.show_extras === 'boolean') {
      return inst.show_extras;
    }
    const cat = (app && app.catalog) || null;
    if (cat && typeof cat.show_extras === 'boolean') {
      return cat.show_extras;
    }
    return this.appsCardSpan(app) >= 2;
  },
  // Per-app expanded-card data — generic dispatcher backed by
  // GET /api/services/{host_id}/{service_idx}/app-data. The
  // backend selects the per-app module via slug; the SPA caches
  // the response per (host_id, service_idx) for the render
  // flush. Per-app modules (static/js/apps/*.js) read this via
  // `cmp.appsAppData(inst)` + drive their template gates on the
  // returned shape.
  _appsDataCache: null,
  _appsDataPending: null,

  // Instances of this app that can be probed (carry a host_id + service_idx
  // — the per-chip probe endpoint targets exactly those). Used for the
  // "Probe all (N)" button count + gate.
  appsProbeTargetCount(app) {
    if (!app || !Array.isArray(app.instances)) {
      return 0;
    }
    return app.instances.filter((i) => i && i.host_id != null && i.service_idx != null).length;
  },

  // Instances of this app that carry a clickable URL — drives the
  // "Open all (N)" button count + gate.
  appsOpenableCount(app) {
    if (!app || !Array.isArray(app.instances)) {
      return 0;
    }
    return app.instances.filter((i) => i && i.url).length;
  },

  // Is this app's per-app probe-all batch currently running? Drives the
  // button spinner + :disabled. Keyed by group_id.
  appsProbingAll(app) {
    return !!(app && this._appsProbingAll && this._appsProbingAll[app.group_id]);
  },

  // Probe EVERY instance of this app in one click — bounded fan-out over the
  // per-chip probe endpoint, then ONE apps-list reload so each instance's
  // status dot + rtt updates in place (the inline per-host result). A single
  // toast reports the total.
  async probeAllInstances(app) {
    if (!app || !Array.isArray(app.instances) || !app.instances.length) {
      return;
    }
    const gid = app.group_id;
    if (!this._appsProbingAll) {
      this._appsProbingAll = {};
    }
    if (this._appsProbingAll[gid]) {
      return;
    }
    // Snapshot the targets up front — loadAppsList(true) reconciles
    // app.instances in place, so iterating it live could skip/repeat.
    const targets = app.instances
      .filter((i) => i && i.host_id != null && i.service_idx != null)
      .map((i) => ({host_id: i.host_id, service_idx: i.service_idx, chip_ref: i.chip_ref}));
    if (!targets.length) {
      return;
    }
    this._appsProbingAll[gid] = true;
    try {
      const results = await this._fanOutBounded(targets, async (tgt) => {
        const r = await fetch('/api/services/' + encodeURIComponent(tgt.host_id)
          + '/' + encodeURIComponent(tgt.service_idx) + '/probe' + this.chipQuery(tgt), {method: 'POST'});
        if (!r.ok) {
          const j = await r.json().catch(() => ({}));
          return {ok: false, error: j.detail || ('HTTP ' + r.status)};
        }
        const j = await r.json();
        return {ok: true, alive: !!j.alive};
      }, 4);
      const up = results.filter((x) => x && x.ok && x.alive).length;
      const total = targets.length;
      // ONE reload so every instance's dot + rtt reflects the fresh probe
      // (the inline per-host result), matching the in-place reconcile
      // discipline (loadAppsList reconciles instances by host_id+service_idx).
      if (typeof this.loadAppsList === 'function') {
        await this.loadAppsList(true);
      }
      // Also FORCE-refetch the per-app EXPANDED-card data (Proxmox nodes/VMs,
      // Speedtest below-floor, etc.) — the probe above only updates the
      // alive/RTT dot, not the app-data that the drawer renders. force=true
      // bypasses the app-data cache so a config/permission change shows
      // immediately instead of waiting out the TTL.
      if (this.appsExtender(app)) {
        for (const inst of (app.instances || [])) {
          if (inst && inst.host_id != null && inst.service_idx != null) {
            try {
              this.loadAppData(inst, true);
            } catch (_e) { /* best-effort per instance */ }
          }
        }
      }
      if (typeof this.showToast === 'function') {
        this.showToast(
          this.t('apps.probe_all_done', {name: app.name, up: up, total: total})
          || ('Probed ' + total + ' instances — ' + up + ' up'),
          up === total ? 'success' : 'info'
        );
      }
    } finally {
      this._appsProbingAll[gid] = false;
    }
  },

  // Open every instance URL of this app in a new tab. MUST stay synchronous
  // (no await before the window.open loop) so the browser treats each open
  // as user-initiated — an intervening await would break the click-gesture
  // chain and the popup blocker would swallow all but the first.
  openAllInstances(app) {
    if (!app || !Array.isArray(app.instances)) {
      return;
    }
    const urls = [];
    const seen = new Set();
    for (const inst of app.instances) {
      const u = inst && inst.url;
      if (u && !seen.has(u)) {
        seen.add(u);
        urls.push(u);
      }
    }
    if (!urls.length) {
      return;
    }
    for (const u of urls) {
      window.open(u, '_blank', 'noopener');
    }
  },
};

// noinspection NestedFunctionJS,FunctionContainsLoopsJS,FunctionWithMultipleLoopsJS,OverlyComplexFunctionJS,OverlyLongFunctionJS,OverlyLargeFunctionJS,ConstantOnRightSideOfComparisonJS,NestedFunctionCallJS,AnonymousFunctionJS,JSUnresolvedVariable,JSUnresolvedReference
// noinspection DuplicatedCodeFragmentJS,DuplicatedCode,ChainedFunctionCallJS,ChainedMethodCallJS,ConditionalExpressionJS,NestedConditionalExpressionJS
// noinspection RedundantConditionalExpressionJS,MagicNumberJS,JSMagicNumber,FunctionWithMultipleReturnPointsJS,IfStatementWithTooManyBranchesJS
// noinspection NestedTemplateLiteralJS,JSUnusedLocalSymbols,JSUnusedGlobalSymbols,ElementNotExported,EmptyCatchBlockJS,UnusedCatchParameterJS
// noinspection JSVariableNamingConventionJS,LocalVariableNamingConventionJS,FunctionNamingConventionJS,BadName,BadVariableName,FunctionWithMoreThanThreeNegationsJS
/* jshint esversion: 11, module: true, eqeqeq: false, -W116 */

// Per-app SPA module -- Speedtest Tracker.
//
// Encapsulates every Speedtest-Tracker-specific helper so the
// generic `static/js/app-apps.js` stays app-agnostic. Loaded by
// `static/js/apps/_registry.js`, which merges every per-app
// module's `helpers` into the Alpine component AND exposes the
// per-app extender record (slugs / requiresApiKey / cardSpan)
// to the generic helpers (`appsCardSpan`,
// `appsTemplateRequiresApiKey`, ...) via
// `window.OG_APPS_EXTENDERS`.
//
// Module shape
//   export const extender = { slugs, requiresApiKey, cardSpan }
//   export const helpers  = { speedtestX, speedtestY, ... }
//
// File-scope IDE directives above (each evaluated, not blanket
// suppressions):
//   - `/* jshint esversion: 11, module: true */` — PyCharm's
//     JSHint integration doesn't walk the directory tree to
//     find the root `.jshintrc`, so ES6+ syntax (let / const /
//     spread / import / export) needs the explicit per-file
//     directive. Same directive at the top of every per-app
//     module under `static/js/apps/`.
//   - `ConstantOnRHSOfComparisonJS` + `ConstantOnLHSOfComparisonJS`:
//     PyCharm flags `v == null` (RHS) AND `null == v` (LHS) — both
//     directions of every literal comparison. Suppress both at file
//     scope so we keep idiomatic `v == null` (the canonical
//     project-wide null-or-undefined check used in ~260 sites
//     elsewhere; eslint.config.js permits it via `eqeqeq: "smart"`).
//   - `FunctionWithMultipleReturnPointsJS`: guard-clause early-
//     return is the documented project style; restructuring to a
//     single-return accumulator made the file harder to read AND
//     traded one warning class for two new ones (the
//     `ConstantOnLHSOfComparisonJS` Yoda variant).
//   - `FunctionNamingConventionJS`: project convention uses `_`
//     prefix for module-private internals; PyCharm's regex
//     `[a-z][A-Za-z]*` rejects it.
//   - `AnonymousFunctionJS`, `ChainedFunctionCallJS`,
//     `ConditionalExpressionJS`, `NestedFunctionCallJS`: idiomatic
//     modern JS (`.map(...).filter(...)`, ternaries in path
//     builders, `Number(p && p[key])`). The non-idiomatic
//     alternatives are noticeably less readable for no functional
//     gain.
//   - `JSUnusedGlobalSymbols`: `extender` + `helpers` are imported
//     via `import * as <slug>` in `_registry.js`; PyCharm can't
//     trace the dynamic registry pattern.
//   - `DuplicatedCode`: APC's per-app module has a similar shape
//     by design (per-app convention); duplication is the price of
//     full encapsulation.

// Module-scope callbacks consumed by sparkPath's map / filter
// chain -- top-level so PyCharm's nested-function inspection
// stays quiet AND the closure isn't re-allocated per call.
// `_makeCoercer` closes over the metric key (one chart per
// download / upload / ping kind needs its own coercer).
function _makeCoercer(key) {
  return function _coerce(p) {
    return Number(p && p[key]) || 0;
  };
}

function _isFiniteNumber(value) {
  return isFinite(value);
}

// Format download / upload. The backend normalises every Speedtest Tracker
// schema to Mbps (Ookla bytes/s × 8 ÷ 1e6 — both the nested `data.*.bandwidth`
// and the flat download/upload fields are bytes/s), so the value here is
// ALREADY Mbps. Always render Mbps with thousand separators (never Gbps) per
// the operator's request, up to 2 decimals.
function fmtBits(v) {
  if (v == null) {
    return '—';
  }
  const n = Number(v);
  if (!isFinite(n) || n < 0) {
    return '—';
  }
  return n.toLocaleString(undefined, {maximumFractionDigits: 2}) + ' Mbps';
}

// Format ping ms -- operator-readable, 1 decimal under 100ms,
// integer above.
function fmtPing(v) {
  if (v == null) {
    return '—';
  }
  const n = Number(v);
  if (!isFinite(n) || n < 0) {
    return '—';
  }
  if (n < 100) {
    return n.toFixed(1) + ' ms';
  }
  return Math.round(n) + ' ms';
}

// Format a packet-loss percentage -- 1 decimal, '—' for missing / negative.
function fmtPct(v) {
  if (v == null) {
    return '—';
  }
  const n = Number(v);
  if (!isFinite(n) || n < 0) {
    return '—';
  }
  return n.toFixed(1) + '%';
}

// Build the "ISP · Server (Location)" provenance string for the latest
// result. '' when neither ISP nor server is known.
function speedtestProvenance(latest) {
  if (!latest) {
    return '';
  }
  const isp = String(latest.isp || '').trim();
  const srv = String(latest.server || '').trim();
  const loc = String(latest.server_location || '').trim();
  const srvFull = srv + ((srv && loc) ? (' (' + loc + ')') : '');
  return [isp, srvFull].filter(Boolean).join(' · ');
}

// The next round figure for the top of a scale: 53 -> 60, 974 -> 1000.
function _roundTop(v) {
  const base = Math.pow(10, Math.floor(Math.log10(Math.max(1, v))));
  return [1, 1.5, 2, 3, 4, 5, 6, 8, 10].find((m) => v <= m * base) * base;
}

const _toEpoch = (ts) => (typeof ts === 'number' ? ts : Math.floor(new Date(ts || 0).getTime() / 1000)) || 0;

// The points of one chart: every recent test, or the medians of OmniGrid's own
// history. A failed test measured nothing, so it has no figures.
function _chartPoints(d, kind) {
  if (kind === 'long') {
    const tr = d.trend || {};
    return (tr.series || []).map((down, i) => ({
      ts: ((tr.series_from || [])[i] + (tr.series_to || [])[i]) / 2,
      from: (tr.series_from || [])[i], to: (tr.series_to || [])[i],
      down, up: (tr.series_upload || [])[i], ping: (tr.series_ping || [])[i],
    }));
  }
  return (d.series || []).map((p) => {
    const ts = _toEpoch(p.ts);
    return Number(p.download) > 0
      ? {ts, from: ts, to: ts, down: Number(p.download), up: Number(p.upload) || 0, ping: Number(p.ping) || 0}
      : {ts, from: ts, to: ts, failed: true};
  });
}

const _chartMemo = new WeakMap();

// One speed test chart, `kind` 'recent' or 'long': SVG paths over 0..1000 by
// 0..100, their scales, and the points themselves. Speeds share one scale from
// zero; ping has a frame of its own below, not a second scale over the first.
// null when there are fewer than two points.
function speedtestChart(d, kind) {
  if (!d) {
    return null;
  }
  const kept = _chartMemo.get(d) || {};
  if (kind in kept) {
    return kept[kind];
  }
  const points = _chartPoints(d, kind).filter((p) => p.ts > 0);
  let chart = null;
  if (points.length > 1) {
    const first = points[0].ts;
    const span = Math.max(1, points[points.length - 1].ts - first);
    points.forEach((p) => {
      p.x = Math.round((p.ts - first) / span * 10000) / 10;
    });
    const measured = points.filter((p) => !p.failed);
    const top = _roundTop(Math.max(1, ...measured.map((p) => Math.max(p.down, p.up || 0))));
    const pingTop = _roundTop(Math.max(1, ...measured.map((p) => p.ping || 0)));
    // A line stops at a failed test and starts again after it.
    const line = (key, max) => points.map((p, i) => (p.failed ? '' : (i && !points[i - 1].failed ? 'L' : 'M')
      + p.x + ',' + (100 - (p[key] || 0) / max * 100).toFixed(1))).join('');
    chart = {
      kind, points, top, pingTop,
      last: points[points.length - 1],
      down: line('down', top),
      up: line('up', top),
      ping: line('ping', pingTop),
      failed: points.filter((p) => p.failed).map((p) => 'M' + p.x + ',100V88').join(''),
      failedCount: points.length - measured.length,
      from: first, middle: first + span / 2, to: first + span,
      days: kind === 'long' ? (d.trend.bucket_days || 1) : 0,
    };
  }
  _chartMemo.set(d, {...kept, [kind]: chart});
  return chart;
}

// The point nearest to the pointer.
function speedtestPointAt(ev, chart) {
  const box = ev.currentTarget.getBoundingClientRect();
  let at = (ev.clientX - box.left) / Math.max(1, box.width) * 1000;
  if (document.documentElement.dir === 'rtl') {
    at = 1000 - at;
  }
  return chart.points.reduce((best, p) => (Math.abs(p.x - at) < Math.abs(best.x - at) ? p : best));
}

// The failed tests on Speedtest Tracker's own page, where they can be deleted:
// its API has no call for that. Most entries have no address of their own, only
// ports that open in the browser. '' without either.
function speedtestFailedUrl(inst) {
  const url = inst.url || (inst.port_results || []).map((pr) => this.appsPortHref(pr, inst)).find(Boolean);
  const base = String(url || '').trim().replace(/\/(admin.*)?$/, '');
  return /^https?:\/\//i.test(base) ? base + '/admin/results?' + encodeURI('filters[status][values][0]=failed') : '';
}

// True when `app` is a Speedtest Tracker catalog template
// (matched via slug; falls back to a substring check on
// `app.name` so an operator-edited chip that dropped the
// catalog link but kept the brand still resolves).
function isSpeedtestApp(app) {
  if (!app) {
    return false;
  }
  const cat = app.catalog || {};
  const slug = String(cat.slug || '').trim().toLowerCase();
  if (slug === 'speedtest-tracker' || slug === 'speedtest') {
    return true;
  }
  const name = String(app.name || '').toLowerCase();
  return (name.indexOf('speedtest') !== -1);
}

// Extender record -- consumed by the generic helpers in
// `static/js/app-apps.js` via `window.OG_APPS_EXTENDERS`.
export const extender = {
  slugs: ['speedtest-tracker', 'speedtest'],
  requiresApiKey: true,
  // The card's figures; see _glance.js for the shape.
  glance(c, inst, g) {
    const d = c.appsAppData(inst);
    const last = d && d.latest;
    if (!last) {
      return null;
    }
    const t = (k, v) => c.t('apps.speedtest.' + k, v);
    const avg = d.averages || {};
    const n = avg.sample_size || 10;
    const runs = (Array.isArray(d.series) ? d.series : []).map((r) => Number(r && r.download)).filter(isFinite);
    return {
      ...g.figure(c.speedtestMbpsLabel(last.download)),
      label: c.t('apps.glance.download'),
      stats: [
        {label: c.t('apps.glance.upload'), value: c.speedtestMbpsLabel(last.upload)},
        {label: c.t('apps.glance.ping'), value: c.speedtestPingLabel(last.ping)},
        {label: t('avg_download', {n}), value: c.speedtestMbpsLabel(avg.download)},
        {label: t('avg_upload', {n}), value: c.speedtestMbpsLabel(avg.upload)},
      ],
      series: runs,
      caption: t('trend', {n: runs.length}),
    };
  },
  // Speedtest expanded card takes 2 columns so the chart +
  // averages have room without forcing the per-instance host
  // list narrower than its siblings on the same row.
  cardSpan(app) {
    return isSpeedtestApp(app) ? 2 : 1;
  },
};

// Helpers attached to the Alpine `app()` component via the
// merge in `static/js/apps/_registry.js`. Names are prefixed
// `speedtest*` so they don't collide with other per-app
// modules' helpers.
export const helpers = {
  speedtestIsApp: isSpeedtestApp,
  speedtestMbpsLabel: fmtBits,
  speedtestPingLabel: fmtPing,
  speedtestPctLabel: fmtPct,
  speedtestProvenance: speedtestProvenance,
  speedtestChart: speedtestChart,
  speedtestPointAt: speedtestPointAt,
  speedtestFailedUrl: speedtestFailedUrl,
};

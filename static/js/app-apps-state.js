// noinspection JSUnusedLocalSymbols,JSUnusedGlobalSymbols,JSValidateTypes,FunctionNamingConventionJS,JSVariableNamingConventionJS,BadName,BadVariableName
// noinspection ConstantOnRightSideOfComparisonJS,FunctionTooLongJS,OverlyLongMethodJS,OverlyComplexFunctionJS,RedundantConditionalExpressionJS
// noinspection ElementNotExported,UnusedCatchParameterJS,JSUnresolvedReference
/* global setTimeout */
/* jshint esversion: 11, browser: true, strict: implied, curly: false, eqeqeq: false, -W069 */
// Shared module-scope state for the app-apps* family of SPA modules
// (app-apps.js + app-apps-card.js + app-apps-drawer.js + app-apps-data.js
// + app-apps-instances.js). Split out so the per-flush memo caches +
// lazy-render queue + per-tile diagnostic dict have ONE owner across
// every sibling consumer — without this, each split file would have to
// redeclare its own copy, and Alpine reactivity / WeakMap identity
// would diverge between files.
//
// Every export here is a plain JS value (object / WeakMap / fn). Module
// state, not Alpine state — Alpine reactivity NEVER wraps these
// (modules import them by reference, not via the Alpine proxy).
//
// Underscore-prefixed names match the existing project convention for
// module-internal helpers (PyCharm's default name regex is suppressed
// at the top of every app-apps* file via the noinspection block).

// ---- Per-flush memo for hostAppsHealth -----------------------------
// The host row binds it ~3x per apps pill (count badge text + colour
// class + title). Cleared on the next microtask; hosts reconcile IN
// PLACE (stable h ref), so the per-flush clear is what keeps it
// correct when h.apps updates on the next poll.
export let _hostAppsHealthFlushCache = null;
export let _hostAppsHealthFlushScheduled = false;

export function _clearHostAppsHealthFlushCache() {
  _hostAppsHealthFlushCache = null;
  _hostAppsHealthFlushScheduled = false;
}

// Mutators for the `let`-bindings above. ESM `export let` re-exports
// a LIVE binding (importers see the current value), but importers
// CAN'T assign through the import (read-only). Sibling files therefore
// call these setters to mutate the binding.
export function _setHostAppsHealthFlushCache(v) {
  _hostAppsHealthFlushCache = v;
}

export function _setHostAppsHealthFlushScheduled(v) {
  _hostAppsHealthFlushScheduled = v;
}

// ---- Per-flush memo for filteredApps -------------------------------
// The Apps view's `<template x-for>` binds it AND `appsCounts` reads
// it; the helper re-allocates a NEW array + inner Object.assign on
// every read. Without the memo, Alpine re-evaluates it on EVERY
// reactive flush (host polls, ops polls, SSE events, mouse
// interactions), allocating GC pressure + re-running the search /
// filter every time.
export let _filteredAppsCache = null;
export let _filteredAppsCacheKey = null;
export let _filteredAppsFlushScheduled = false;

export function _clearFilteredAppsFlushCache() {
  _filteredAppsCache = null;
  _filteredAppsCacheKey = null;
  _filteredAppsFlushScheduled = false;
}

export function _setFilteredAppsCache(v) {
  _filteredAppsCache = v;
}

export function _setFilteredAppsCacheKey(v) {
  _filteredAppsCacheKey = v;
}

export function _setFilteredAppsFlushScheduled(v) {
  _filteredAppsFlushScheduled = v;
}

// ---- Per-flush memo for the per-app-extras gate --------------------
// Wrapping the per-app extras `<template x-for>` in an outer
// `<template x-if="anyAppExtrasMatch(app)">` lets every non-matching
// app card SKIP the iteration entirely instead of rendering N empty
// wrapper divs. The match-set is small (~2 apps today: APC + Speedtest)
// so the per-flush cost is trivial; the memo just amortises the
// registry walk to once per app per flush.
export const _anyAppExtrasMatchCache = new WeakMap();

// ---- Per-tile lazy-render diagnostic + RAF-staggered queue ---------
// `_appsTileRenderLog` tracks per-tile render durations so the user
// can inspect in devtools which tile took how long to mount. Cleared on
// every fresh `loadAppsList(force=true)`. Keys are app.group_id, values
// are {first_seen_ms, mount_ms}. Read the object directly off the Alpine
// component in devtools to see per-tile timing.
export const _appsTileRenderLog = {};

// ---- Dev-only per-flush getter-call histogram ---------------------
// Cheapest instrumentation for spotting a REGRESSED (un-memoized) getter
// without re-reading every binding: a suspect getter calls
// `this._ogPerfCount('getterName')` at its top; counts accumulate per
// ~1s window and log a sorted histogram so an outsized count stands out
// (a memoized getter reads ~1/flush; an un-memoized x-for source reads
// N×). TRUE no-op in production — gated on the
// `localStorage.og_perf_histogram === '1'` flag, resolved once + cached,
// so a disabled call costs one cached-boolean check. Enable in devtools:
//   localStorage.setItem('og_perf_histogram', '1')   (then reload)
//   localStorage.removeItem('og_perf_histogram')      (to disable)
// Mirrors the `_appsTileRenderLog` devtools-tracing pattern. Nothing is
// instrumented by default — wrap a suspect getter on demand during a pass.
export const _ogPerfHist = Object.create(null);
let _ogPerfHistOn = null;
let _ogPerfHistTimer = null;

function _ogPerfHistEnabled() {
  if (_ogPerfHistOn === null) {
    try {
      _ogPerfHistOn = (typeof localStorage !== 'undefined' &&
        localStorage.getItem('og_perf_histogram') === '1');
    } catch (_e) {
      _ogPerfHistOn = false;
    }
  }
  return _ogPerfHistOn;
}

function _ogPerfRowCmp(a, b) {
  return b.callsPerWindow - a.callsPerWindow;
}

function _ogPerfHistFlush() {
  const rows = [];
  // Object.keys() snapshots the keys, so deleting in the same pass is safe.
  for (const k of Object.keys(_ogPerfHist)) {
    rows.push({getter: k, callsPerWindow: _ogPerfHist[k]});
    delete _ogPerfHist[k];
  }
  rows.sort(_ogPerfRowCmp);
  const con = globalThis.console;
  if (con) {
    (con.table || con.log).call(con, rows);
  }
  _ogPerfHistTimer = null;
}

export function _ogPerfCount(name) {
  if (_ogPerfHistEnabled()) {
    _ogPerfHist[name] = (_ogPerfHist[name] || 0) + 1;
    if (_ogPerfHistTimer === null) {
      _ogPerfHistTimer = setTimeout(_ogPerfHistFlush, 1000);
    }
  }
}

// FIFO queue of group_ids whose body subtree should mount, one per
// setTimeout(0) tick (NOT requestAnimationFrame — rAF defers when
// Alpine's reactive flush blocks paint, which would stall the queue
// after the first tile). `_appsTileQueueProcessing` is the kick guard
// — `true` while the processor chain is in flight, `false` when the
// queue drains.
export const _appsTileQueue = [];
export let _appsTileQueueProcessing = false;

export function _setAppsTileQueueProcessing(v) {
  _appsTileQueueProcessing = v;
}

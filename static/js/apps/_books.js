// noinspection NestedFunctionJS,FunctionContainsLoopsJS,FunctionWithMultipleLoopsJS,OverlyComplexFunctionJS,OverlyLongFunctionJS,OverlyLargeFunctionJS,ConstantOnRightSideOfComparisonJS,NestedFunctionCallJS,AnonymousFunctionJS,JSUnresolvedVariable,JSUnresolvedReference
// noinspection DuplicatedCodeFragmentJS,DuplicatedCode,ChainedFunctionCallJS,ChainedMethodCallJS,ConditionalExpressionJS,NestedConditionalExpressionJS
// noinspection RedundantConditionalExpressionJS,MagicNumberJS,JSMagicNumber,FunctionWithMultipleReturnPointsJS,IfStatementWithTooManyBranchesJS
// noinspection NestedTemplateLiteralJS,JSUnusedLocalSymbols,JSUnusedGlobalSymbols,ElementNotExported,EmptyCatchBlockJS,UnusedCatchParameterJS
// noinspection JSVariableNamingConventionJS,LocalVariableNamingConventionJS,FunctionNamingConventionJS,BadName,BadVariableName,FunctionWithMoreThanThreeNegationsJS
/* jshint esversion: 11, module: true, eqeqeq: false, -W116 */

// The book apps of the Servarr family, Readarr and its fork Chaptarr: the same
// figures, panel (`_books_extras.html`) and editor (`_books_editor.html`).
// `readarr.js` and `chaptarr.js` say only which app they are.

// One instance's data as the generic dispatcher fetched it, or null while
// there is none, so the panel's gate hides cleanly.
function booksData(inst) {
  // `this` is the Alpine component (merged in via `appsHelpers`).
  /* jshint validthis: true */
  if (!inst || !this.appsAppData) {
    return null;
  }
  const d = this.appsAppData(inst);
  if (!d || !d.available) {
    return null;
  }
  return d;
}

// Format an integer count with thousand separators; '—' for missing.
function booksCount(v) {
  if (v == null) {
    return '—';
  }
  const n = Number(v);
  if (!isFinite(n)) {
    return '—';
  }
  return Math.round(n).toLocaleString();
}

// Format a GiB value as a compact "N.N GB" label; '—' for missing / zero.
function booksGb(v) {
  const n = Number(v);
  if (v == null || !isFinite(n) || n <= 0) {
    return '—';
  }
  return n.toLocaleString(undefined, {maximumFractionDigits: 1}) + ' GB';
}

// Library/backlog/disk trend block from the shared lifespan servarr_sampler,
// or null while idle / no samples yet.
function booksTrend(inst) {
  /* jshint validthis: true */
  const d = (this.booksData ? this.booksData(inst) : null);
  return (d && d.trend && typeof d.trend === 'object') ? d.trend : null;
}

// Memo: stable `:d` per numeric series array (avoids re-render flicker on
// every Alpine flush).
const _booksTrendMemo = new WeakMap();

// SVG polyline points for a sparkline over a 0..200 × 0..32 viewBox, auto-scaled
// to the series' own min/max. '' when < 2 points. Memoised on the array ref.
function booksTrendPath(arr) {
  if (!Array.isArray(arr) || arr.length < 2) {
    return '';
  }
  if (_booksTrendMemo.has(arr)) {
    return _booksTrendMemo.get(arr);
  }
  const W = 200, H = 32, n = arr.length;
  let min = Infinity, max = -Infinity;
  for (let i = 0; i < n; i++) {
    const v = Number(arr[i]) || 0;
    if (v < min) {
      min = v;
    }
    if (v > max) {
      max = v;
    }
  }
  const range = (max - min) || 1;
  const stepX = W / Math.max(1, n - 1);
  let d = '';
  for (let i = 0; i < n; i++) {
    const x = (i * stepX).toFixed(1);
    const y = (H - ((Number(arr[i]) || 0) - min) / range * H).toFixed(1);
    d += (i === 0 ? 'M' : 'L') + x + ',' + y + ' ';
  }
  d = d.trim();
  _booksTrendMemo.set(arr, d);
  return d;
}

// What a per-app module exports for one book app. `formats` adds the figures of
// an app that keeps e-books and audiobooks apart.
export function bookExtender(slug, formats) {
  return {
    slugs: [slug],
    requiresApiKey: true,
    // The card's figures; see _glance.js for the shape.
    glance(c, inst, g) {
      const d = c.booksData(inst);
      const extra = formats ? formats.map((f) => ({label: f, value: d && d[f + '_have']}))
        : [{label: 'this_week', value: d && d.releases_this_week}];
      return g.servarrGlance(c, d, slug, {label: 'authors', value: d && d.authors_total}, extra);
    },
    cardSpan() {
      return 2;
    },
  };
}

// True when `app` was made from this app's template, or, without a template,
// carries its name.
export function isBookApp(slug, app) {
  if (!app) {
    return false;
  }
  const own = String((app.catalog && app.catalog.slug) || '').trim().toLowerCase();
  return own ? own === slug : String(app.name || '').toLowerCase().includes(slug);
}

export const bookHelpers = {
  booksData,
  booksCount,
  booksGb,
  booksTrend,
  booksTrendPath,
};

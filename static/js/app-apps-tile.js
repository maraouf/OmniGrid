// noinspection FunctionContainsLoopsJS,OverlyComplexFunctionJS,ConstantOnRightSideOfComparisonJS,NestedFunctionCallJS,AnonymousFunctionJS
// noinspection ChainedFunctionCallJS,ConditionalExpressionJS,NestedConditionalExpressionJS,MagicNumberJS,JSMagicNumber
// noinspection FunctionWithMultipleReturnPointsJS,JSUnusedGlobalSymbols,JSVariableNamingConventionJS,FunctionNamingConventionJS
// noinspection JSUnresolvedReference,JSUnresolvedFunction,JSUnresolvedVariable,JSPotentiallyInvalidUsageOfThis,JSValidateTypes
/* jshint esversion: 11, browser: true, devel: true, strict: implied, curly: false, laxbreak: true, eqeqeq: false, -W069 */
// What an app card shows, worked out once and laid out by CSS for whatever
// space the card has (`_components/apps-card.html`, "App cards" in style.css).
//
// The figures come from the app's own module (`extender.glance`, see
// `apps/_glance.js`). An app without one falls back to what every app has: how
// many hosts run it, how fast it answers, and its last checks.
import * as glanceKit from './apps/_glance.js?v=__APP_VERSION__';

const LINE_W = 100;
const LINE_H = 32;
const MAX_CHECKS = 40;
const FAILING = new Set(['down', 'degraded']);

// Both keyed on the array the server's answer holds, so an unchanged series
// hands back the very same strings and the SVG is left alone.
const _lineMemo = new WeakMap();
const _checksMemo = new WeakMap();
const _extenderMemo = new WeakMap();
const _calendarMemo = new WeakMap();

// A calendar is a square per day, ten units apart, a column per week. It is 53
// weeks wide, which the SVGs' viewBox says too (528 x 68): an attribute with a
// capital letter can't be bound in HTML.
const DAY = 10;
const DAY_GAP = 2;
const WEEKS = 53;

function _short(name) {
  return String(name || '').split('.')[0];
}

export default {
  // The per-app module that knows this app, or null.
  appsExtender(app) {
    if (!app) {
      return null;
    }
    const slug = String((app.catalog && app.catalog.slug) || '').trim().toLowerCase();
    const name = String(app.name || '').toLowerCase();
    const memo = _extenderMemo.get(app);
    if (memo && memo.slug === slug && memo.name === name) {
      return memo.rec;
    }
    // Without a template only the name is left to go by.
    const rec = (window.OG_APPS_EXTENDERS || []).find((e) => (e && e.slugs || []).some((s) => {
      const needle = String(s).toLowerCase();
      return slug ? slug === needle : name.includes(needle);
    })) || null;
    _extenderMemo.set(app, {slug, name, rec});
    return rec;
  },

  // Live figures are shown unless this instance's switch says no. The template's
  // own switch only decides about the detail panel in the drawer.
  appsShowsFigures(inst) {
    return !!inst && inst.show_extras !== false;
  },

  _appsGlanceOf(rec, inst) {
    if (!rec || !rec.glance || !this.appsShowsFigures(inst)) {
      return null;
    }
    try {
      return rec.glance(this, inst, glanceKit);
    } catch (err) {
      // An answer in a shape nobody expected costs the figures, not the card.
      console.warn('[apps] figures failed for', inst.host_id, err);
      return null;
    }
  },

  // The app's figures, or null. With several instances the one that has
  // something to say wins, else the first that answered.
  appsGlance(app) {
    const rec = this.appsExtender(app);
    const insts = (app && app.instances) || [];
    if (!rec || !insts.length) {
      return null;
    }
    if (rec.glanceApp) {
      if (!insts.some((i) => this.appsShowsFigures(i))) {
        return null;
      }
      try {
        return rec.glanceApp(this, app, glanceKit);
      } catch (err) {
        console.warn('[apps] figures failed for', app.name, err);
        return null;
      }
    }
    const weight = (g) => ({danger: 3, warning: 2}[g.tone] || (g.note && g.note.tone ? 1 : 0));
    let best = null;
    for (const inst of insts) {
      const g = this._appsGlanceOf(rec, inst);
      if (g && (!best || weight(g) > weight(best))) {
        best = Object.assign(g, {host: insts.length > 1 ? this.appsHostShort(inst) : ''});
      }
    }
    return best;
  },

  // True while the first answer for an app's figures is still on its way.
  appsFiguresLoading(app) {
    const rec = this.appsExtender(app);
    if (!rec || !(rec.glance || rec.glanceApp)) {
      return false;
    }
    return ((app && app.instances) || []).some((i) => this.appsShowsFigures(i) && this.appsAppDataStatus(i) === 'pending');
  },

  appsHostShort(inst) {
    return (inst && inst.host_label) || _short(inst && (inst.host_address || inst.host_id));
  },

  // "media-01 · 6 ms", or "16 hosts".
  appsTileMeta(app) {
    const insts = (app && app.instances) || [];
    if (insts.length !== 1) {
      return this.t('apps.glance.hosts', {n: insts.length});
    }
    const rtt = insts[0].last_probe && insts[0].last_probe.rtt_ms;
    return this.appsHostShort(insts[0]) + (rtt ? ' · ' + this.appsLatencyMs(rtt) : '');
  },

  // What is wrong, in words: {title, text, since}. null when nothing is.
  appsProblem(app) {
    if (!app || !FAILING.has(app.status)) {
      return null;
    }
    const insts = app.instances || [];
    const down = insts.filter((i) => FAILING.has(i.status));
    const names = down.slice(0, 2).map((i) => this.appsHostShort(i)).join(', ');
    const first = down[0];
    const title = insts.length > 1 && down.length
      ? this.t('apps.glance.down_on', {down: down.length, total: app.instance_count || insts.length})
      : this.t('apps.glance.down');
    const lastUp = [...((first && first.status_history) || [])].reverse().find((h) => h && h.up);
    return {
      title,
      hosts: down.length > 2 ? this.t('apps.glance.names_more', {names, n: down.length - 2}) : names,
      text: first ? this.appsInstanceReason(first) : '',
      since: lastUp ? this.t('apps.glance.last_answer', {when: this.appsRelativeTime(lastUp.ts)}) : '',
    };
  },

  // Everything one card needs. `detail` adds what only a tall card has room for.
  appsTile(app, detail) {
    const insts = (app && app.instances) || [];
    const ready = this.appsCardReady(app && app.group_id);
    const g = ready ? this.appsGlance(app) : null;
    const loading = !g && (!ready || this.appsFiguresLoading(app));
    const one = insts.length === 1 ? insts[0] : null;
    const base = g || this._appsPlainFigures(app, insts, one);
    const line = g ? this.appsLine(g.series) : null;
    const tile = {
      loading,
      problem: this.appsProblem(app),
      value: base.value,
      unit: base.unit || '',
      label: base.label + (g && g.host ? ' · ' + g.host : ''),
      tone: base.tone || '',
      stats: (base.stats || []).slice(0, 4),
      line,
      caption: line ? g.caption : base.caption || '',
      calendar: g ? this.appsCalendar(g.days) : null,
      daysCaption: (g && g.daysCaption) || '',
      checks: line ? null : this.appsChecks(one),
      hosts: line || one ? [] : insts.slice(0, MAX_CHECKS),
      note: (g && g.note) || null,
      bars: [],
      list: null,
      rows: [],
    };
    if (detail && ready) {
      tile.bars = (g && g.bars) || [];
      tile.list = g && g.list && g.list.rows.length ? g.list : null;
      tile.rows = (g && one) ? [] : this._appsHostRows(app, insts);
    }
    tile.side = !!(tile.list || tile.rows.length);
    return tile;
  },

  // The figures every app has, for one without a module of its own.
  _appsPlainFigures(app, insts, one) {
    const ports = (inst) => (inst.port_results || []).map((p) => p.port).join(', ');
    if (!one) {
      const up = (app && app.up_count) || 0;
      const times = insts.map((i) => i.last_probe && i.last_probe.rtt_ms).filter(Boolean);
      const mean = times.length ? Math.round(times.reduce((a, b) => a + b, 0) / times.length) : 0;
      return {
        value: up + '/' + ((app && app.instance_count) || insts.length),
        label: this.t('apps.glance.hosts_up'),
        caption: this.t('apps.glance.each_host'),
        stats: [
          {label: this.t('apps.glance.response'), value: mean ? this.appsLatencyMs(mean) : '—'},
          {label: this.t('apps.glance.ports'), value: insts.length ? ports(insts[0]) || '—' : '—'},
        ],
      };
    }
    const rtt = one.last_probe && one.last_probe.rtt_ms;
    const checks = this.appsChecks(one);
    const stats = [
      {label: this.t('apps.glance.uptime'), value: checks ? checks.pct + '%' : '—'},
      {label: this.t('apps.glance.ports'), value: ports(one) || '—'},
    ];
    if (one.last_probe && one.last_probe.ts) {
      stats.push({label: this.t('apps.glance.checked'), value: this.appsRelativeTime(one.last_probe.ts)});
    }
    if (!rtt) {
      return {value: '', label: this.t(one.probe_enabled === false ? 'apps.glance.not_checked' : 'apps.glance.no_result'), stats};
    }
    return {
      ...glanceKit.figure(this.appsLatencyMs(rtt)),
      label: this.t('apps.glance.response'),
      caption: checks ? this.t('apps.spark_title', {pct: checks.pct, n: checks.n}) : '',
      stats,
    };
  },

  // One row per host for a tall card, failing hosts first.
  _appsHostRows(app, insts) {
    const rec = this.appsExtender(app);
    const rank = {down: 0, degraded: 1, up: 2};
    return insts
      .map((inst) => {
        const g = this._appsGlanceOf(rec, inst);
        const rtt = inst.last_probe && inst.last_probe.rtt_ms;
        return {
          inst,
          key: this.appInstanceKey(inst),
          name: this.appsHostShort(inst),
          value: g ? g.value + (g.unit === '%' ? '%' : g.unit ? ' ' + g.unit : '') : (rtt ? this.appsLatencyMs(rtt) : ''),
        };
      })
      .sort((a, b) => (rank[a.inst.status] ?? 3) - (rank[b.inst.status] ?? 3));
  },

  // {line, area}: SVG paths over 0..100 x 0..32. The floor is zero unless the
  // series stays far above it, where zero would press it into a flat line.
  appsLine(series) {
    if (!Array.isArray(series) || series.length < 2) {
      return null;
    }
    const hit = _lineMemo.get(series);
    if (hit) {
      return hit;
    }
    const v = series.map((x) => Number(x) || 0);
    const max = Math.max(...v);
    const min = Math.min(...v);
    const floor = min > (max - min) * 2 ? min - (max - min) * 0.4 : Math.min(0, min);
    const span = (max - floor) || 1;
    const x = (i) => (i / (v.length - 1) * LINE_W).toFixed(2);
    const y = (n) => (max === floor ? LINE_H - 1 : LINE_H - 1 - (n - floor) / span * (LINE_H - 3)).toFixed(2);
    const line = v.map((n, i) => (i ? 'L' : 'M') + x(i) + ',' + y(n)).join(' ');
    const out = {line, area: line + ' L' + LINE_W + ',' + LINE_H + ' L0,' + LINE_H + ' Z'};
    _lineMemo.set(series, out);
    return out;
  },

  // A year of daily counts as a calendar: {levels, months,
  // weekdays, total, counts}. `levels` holds one path per shade, from no
  // activity to the busiest. The shades split the active days into quarters, so
  // one exceptional day can't press all the others into the same shade.
  appsCalendar(days) {
    const counts = days && days.counts;
    if (!Array.isArray(counts) || !counts.length || counts.length > WEEKS * 7 || !days.from) {
      return null;
    }
    const hit = _calendarMemo.get(counts);
    if (hit) {
      return hit;
    }
    const [y, m, d] = String(days.from).split('-').map(Number);
    const dateAt = (i) => new Date(y, m - 1, d + i, 12);
    const active = counts.filter((n) => n > 0).sort((a, b) => a - b);
    const steps = [0.25, 0.5, 0.75].map((q) => active[Math.floor(active.length * q)]);
    const levels = ['', '', '', '', ''];
    const months = [];
    const side = DAY - DAY_GAP;
    counts.forEach((n, i) => {
      const week = Math.floor(i / 7);
      const level = n > 0 ? 1 + steps.filter((s) => n >= s && s > active[0]).length : 0;
      levels[level] += 'M' + week * DAY + ',' + (i % 7) * DAY + 'h' + side + 'v' + side + 'h-' + side + 'z';
      const date = dateAt(i);
      if (date.getDate() === 1) {
        months.push({week, name: date.toLocaleDateString(window.I18N && window.I18N.locale || undefined, {month: 'short'})});
      }
    });
    const out = {
      levels,
      // A name needs the room of two weeks.
      months: months.filter((x) => WEEKS - x.week > 2).map((x) => ({...x, at: x.week / WEEKS * 100})),
      weekdays: [1, 3, 5].map((i) => dateAt(i).toLocaleDateString(window.I18N && window.I18N.locale || undefined, {weekday: 'short'})),
      total: active.reduce((a, b) => a + b, 0),
      counts,
      dateAt,
    };
    _calendarMemo.set(counts, out);
    return out;
  },

  // The day under the pointer: {x, y, count, ts}, or null beside the days.
  appsCalendarDayAt(event, cal) {
    const box = event.currentTarget.getBoundingClientRect();
    const week = Math.floor((event.clientX - box.left) / box.width * (WEEKS - DAY_GAP / DAY));
    const row = Math.floor((event.clientY - box.top) / box.height * (7 - DAY_GAP / DAY));
    const i = week * 7 + row;
    if (week < 0 || row < 0 || row > 6 || i >= cal.counts.length) {
      return null;
    }
    return {x: week * DAY, y: row * DAY, count: cal.counts[i], ts: cal.dateAt(i).getTime() / 1000};
  },

  // The last checks as upright strokes: {up, down, pct, n}. A failed check is a
  // full-height stroke in its own path, so it can be coloured.
  appsChecks(inst) {
    const hist = inst && inst.status_history;
    if (!Array.isArray(hist) || hist.length < 2) {
      return null;
    }
    const hit = _checksMemo.get(hist);
    if (hit) {
      return hit;
    }
    const last = hist.slice(-MAX_CHECKS);
    const step = LINE_W / last.length;
    let up = '';
    let down = '';
    let ok = 0;
    last.forEach((h, i) => {
      const x = (i * step + step / 2).toFixed(2);
      if (h && h.up) {
        ok += 1;
        up += 'M' + x + ',' + LINE_H + 'V14';
      } else {
        down += 'M' + x + ',' + LINE_H + 'V2';
      }
    });
    const out = {up, down, pct: Math.round(ok / last.length * 100), n: last.length};
    _checksMemo.set(hist, out);
    return out;
  },

  // The app's artwork, or '' when there is none or it did not load.
  appsAppIcon(app) {
    if (!app || (this.appsIconBroken && this.appsIconBroken[app.group_id])) {
      return '';
    }
    return (app.icon && this.iconUrlFor(app.icon)) || this.iconUrlFor(app.name) || '';
  },

  // First letter for an app or link without artwork.
  appsInitial(name) {
    return (String(name || '').trim().charAt(0) || '?').toUpperCase();
  },

  // What needs a look comes first and on its own; the rest keeps its order.
  appsNeedingAttention() {
    return this.filteredApps().filter((a) => FAILING.has(a.status));
  },
  appsTheRest() {
    return this.filteredApps().filter((a) => !FAILING.has(a.status));
  },

  // The status filter's choices with their counts; an empty one is left out
  // unless it is the one in use.
  appsStatusChoices() {
    const c = this.appsCounts();
    return [
      {key: '', n: c.total, label: this.t('apps.filter_all')},
      {key: 'problem', n: c.down + c.degraded, label: this.t('apps.filter_problems')},
      {key: 'up', n: c.up, label: this.t('apps.filter_up')},
      {key: 'degraded', n: c.degraded, label: this.t('apps.filter_degraded')},
      {key: 'down', n: c.down, label: this.t('apps.filter_down')},
      {key: 'unknown', n: c.unknown, label: this.t('apps.filter_unknown')},
    ].filter((x) => !x.key || x.n || x.key === this.appsStatusFilter);
  },

  appsHostCount() {
    const hosts = new Set();
    for (const a of (this.appsList || [])) {
      for (const i of (a.instances || [])) {
        hosts.add(i.host_id);
      }
    }
    return hosts.size;
  },
};

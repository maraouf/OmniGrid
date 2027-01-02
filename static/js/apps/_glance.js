// noinspection JSUnusedGlobalSymbols,JSUnresolvedVariable,JSUnresolvedReference,JSUnresolvedFunction,FunctionWithMultipleReturnPointsJS
// noinspection ConstantOnRightSideOfComparisonJS,ConstantOnRHSOfComparisonJS,ConditionalExpressionJS,NestedFunctionCallJS,AnonymousFunctionJS,MagicNumberJS
/* jshint esversion: 11, module: true */
// What an app card shows at a glance, shared by the per-app modules.
//
// Every module may export `extender.glance(c, inst)` (one instance) or
// `extender.glanceApp(c, app)` (one summary for all instances). `c` is the page's
// component. It returns null while there is nothing to show, else
//
//   {value, unit, label, tone,              the one figure that matters most
//    stats: [{label, value, tone}],         what comes next, best first
//    bars:  [{label, pct, text}],           shares of a whole: disks, CPU, memory
//    list:  {title, rows: [{label, value}]},
//    series: [numbers], caption,            what the line shows, and since when
//    days:  {from, counts}, daysCaption,    one count per day of a year, drawn as a
//                                           calendar instead of the line where it fits
//    note:  {text, tone}}                   one sentence worth reading
//
// The card picks as many of these as its size has room for, so a module never
// asks how large the card is. `tone` is '', 'success', 'warning' or 'danger',
// and is only set when the figure itself is the news.

export function count(v) {
  const n = Number(v);
  return (v == null || !isFinite(n)) ? '—' : Math.round(n).toLocaleString();
}

export function percent(v, digits = 0) {
  const n = Number(v);
  return (v == null || !isFinite(n)) ? '—' : n.toLocaleString(undefined, {maximumFractionDigits: digits}) + '%';
}

export function of(part, whole) {
  return count(part) + '/' + count(whole);
}

// "5.2 MB/s" -> {value: '5.2', unit: 'MB/s'}, so the unit can be set smaller.
export function figure(text) {
  const s = String(text == null ? '—' : text).trim();
  const m = s.match(/^([-+]?[\d.,\u00a0\u202f]+(?:\/[\d.,]+)?)\s*(\D.*)$/);
  return m ? {value: m[1], unit: m[2]} : {value: s, unit: ''};
}

export function above(v, limit, tone) {
  return (Number(v) || 0) > limit ? tone : '';
}

// Movies, series, artists and authors are the same card with other words.
export function servarrGlance(c, d, slug, total, extra) {
  if (!d) {
    return null;
  }
  const t = (k, v) => c.t('apps.' + slug + '.' + k, v);
  const trend = d.trend || {};
  const runway = Number(trend.disk_runway_days) || 0;
  return {
    value: count(total.value),
    label: t(total.label),
    stats: [
      {label: t('missing'), value: count(d.missing), tone: above(d.missing, 0, 'warning')},
      {label: t('downloading'), value: count(d.queue)},
      ...(extra || []).map((x) => ({label: t(x.label), value: count(x.value)})),
      {label: t('library_size'), value: c.appsFmtSize(d.library_size_gb)},
    ],
    bars: (Array.isArray(d.disks) ? d.disks : []).map((m) => ({
      label: m.path,
      pct: c.appsDiskUsedPct(m),
      text: c.appsFmtSize(m.free_gb) + ' ' + c.t('apps.arr.free'),
    })),
    series: trend.series_total,
    caption: t('library_trend', {days: trend.days}),
    note: runway > 0 ? {text: t('disk_runway', {days: runway}), tone: 'warning'} : null,
  };
}

// Emby and Jellyfin answer with the same fields.
export function mediaServerGlance(c, d, slug) {
  if (!d) {
    return null;
  }
  const t = (k, v) => c.t('apps.' + slug + '.' + k, v);
  const trend = d.trend || {};
  const week = Number(d.items_this_week) || 0;
  return {
    value: count(d.sessions_active),
    label: t('now_playing'),
    stats: [
      {label: t('movies'), value: count(d.movies)},
      {label: t('series'), value: count(d.series)},
      {label: t('songs'), value: count(d.songs)},
    ],
    list: {
      title: t('all_libraries'),
      rows: (Array.isArray(d.library_list) ? d.library_list : []).map((l) => ({label: l.name, value: count(l.count)})),
    },
    series: trend.series_streams,
    caption: c.t('apps.glance.streams', {days: trend.days}),
    note: week > 0 ? {text: t('added_this_week', {n: week.toLocaleString()}), tone: ''} : null,
  };
}

// AdGuard Home and Pi-hole: one summary for every resolver.
export function dnsFilterGlance(c, a, slug, percentLabel) {
  if (!a || !a.ready) {
    return null;
  }
  const t = (k, v) => c.t('apps.' + slug + '.' + k, v);
  const off = a.protOffHosts || [];
  return {
    ...figure(percentLabel(a.pct)),
    label: t('blocked_today'),
    stats: [
      {label: t('queries_today'), value: count(a.queries)},
      {label: t('clients'), value: count(a.clients)},
      {label: t('blocklist'), value: count(a.rules)},
    ],
    list: {
      title: t('top_blocked_dist'),
      rows: (a.topBlockedList || []).map((b) => ({label: b.name, value: count(b.count)})),
    },
    series: a.queriesSeries,
    caption: t('queries_today'),
    note: off.length ? {text: t('protection_partial') + ' ' + off.join(', '), tone: 'warning'} : null,
  };
}

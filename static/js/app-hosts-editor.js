// noinspection NestedFunctionJS,FunctionContainsLoopsJS,FunctionWithMultipleLoopsJS,OverlyComplexFunctionJS,OverlyLongFunctionJS,OverlyLargeFunctionJS,ConstantOnRightSideOfComparisonJS,NestedFunctionCallJS,AnonymousFunctionJS,FunctionTooLongJS
// noinspection DuplicatedCodeFragmentJS,DuplicatedCode,ChainedFunctionCallJS,ChainedMethodCallJS,ConditionalExpressionJS,NestedConditionalExpressionJS
// noinspection RedundantConditionalExpressionJS,MagicNumberJS,JSMagicNumber,FunctionWithMultipleReturnPointsJS,IfStatementWithTooManyBranchesJS,JSForIIterationOverNonNumericKeyJS
// noinspection NestedTemplateLiteralJS,JSUnusedLocalSymbols,JSUnusedGlobalSymbols,ElementNotExported,EmptyCatchBlockJS,UnusedCatchParameterJS
// noinspection JSVariableNamingConventionJS,LocalVariableNamingConventionJS,FunctionNamingConventionJS,BadName,BadVariableName,FunctionWithMoreThanThreeNegationsJS
// noinspection NegatedIfStatementJS,OverlyComplexBooleanExpressionJS,ContinueStatementJS,BreakStatementJS,ExceptionCaughtLocallyJS,PointlessBitwiseExpressionJS
// noinspection JSUnresolvedReference,JSUnresolvedFunction,JSUnresolvedVariable,XHTMLIncompatabilitiesJS,JSAccessInconsistentInXHTML,JSAsyncFunctionMissingAwait
// noinspection JSMissingAwait,JSUnfilteredForInLoop,IfStatementWithoutBlockJS,NegatedConditionalExpressionJS,JSNegatedConditionalExpression
// noinspection OverlyLongMethodJS,OverlyLargeMethodJS,OverlyComplexMethodJS,OverlyLongLambdaJS,OverlyLongAnonymousFunctionJS,JSCheckFunctionSignatures
// noinspection JSValidateTypes,JSPotentiallyInvalidUsageOfThis
/* global Alpine, Swal, I18N, t, OG_VERSION, Terminal, FitAddon, WebLinksAddon, qrcode */
/* jshint esversion: 11, browser: true, devel: true, strict: implied, curly: false, bitwise: false, laxbreak: true, eqeqeq: false, forin: false, -W069 */
// SPA Admin → Hosts editor — CRUD on the curated `hosts_config` array
// (Beszel/Pulse/Webmin/SNMP/NodeExporter/Ping aliases + per-host SSH).

export default {
  // Admin → Hosts editor state. ``hostsConfig`` is the curated list
  // pulled from /api/hosts/config (array of host records with
  // per-provider name mappings). ``hostsConfigSaving`` gates the
  // Save button's spinner.
  hostsConfig: [],
  // Stable display-order snapshot for the hostsConfig editor.
  // Rebuilt on load / add / remove / blur of custom_number — NOT on
  // every keystroke. Keeps rows from re-sorting mid-typing. See
  // filteredHostsConfig() + rebuildHostsConfigOrder() for the rule.
  hostsConfigSortedOrder: [],
  hostsConfigLoading: false,
  hostsConfigSaving: false,
  hostsConfigDirty: false,
  // Snapshot of the curated host list at the moment of the most-
  // recent `loadHostsConfig` / successful `saveHostsConfig`. Used
  // by `recomputeHostsConfigDirty()` so the dirty flag tracks the
  // ROUND-TRIP delta against the last-loaded state instead of
  // latching to true on first mutation forever. This is what makes
  // "bulk Apply vendor X to N rows" then "bulk Clear vendor X from
  // N rows" un-dirty the form (operator returned to baseline; the
  // amber Save ring should clear too). Plain JSON string compare
  // — sub-ms on the typical 5-100 host fleet, single-shot per
  // mutation site so the cost is bounded.
  _hostsConfigBaseline: '',
  hostsConfigFilter: '',
  // Client-side pagination for the Admin → Hosts editor. At
  // ~200 hosts the rendered DOM (each row is a multi-input form
  // card) becomes heavy; slicing the rendered list to one page at
  // a time keeps tab switches + filter typing snappy. Full array
  // still lives in `hostsConfig`, so dirty tracking + duplicate-id
  // validator + save-path are untouched. Page index persists across
  // reloads so the operator returns to the same page after
  // tab navigation, full reload, or browser restart. A `$watch` in
  // `init()` writes the value back; a clamp in `loadHostsConfig`
  // catches the case where the stored page is now beyond the data.
  hostsConfigPage: (() => {
    try {
      const raw = localStorage.getItem('hostsConfigPage');
      const n = parseInt(raw, 10);
      if (Number.isFinite(n) && n >= 1) {
        return n;
      }
    } catch {
    }
    return 1;
  })(),
  hostsConfigPerPage: (() => {
    try {
      const raw = localStorage.getItem('hostsConfigPerPage');
      const n = parseInt(raw, 10);
      if (Number.isFinite(n) && [10, 25, 50, 100, 200].includes(n)) {
        return n;
      }
    } catch {
    }
    return 50;
  })(),
  // Datalist-backed autocomplete source for the Hosts editor.
  // Filled by discoverHosts() on demand; stays empty until the
  // operator asks.
  hostsDiscovery: {beszel: [], pulse: [], webmin: [], snmp: []},
  // Per-row test results keyed by row index. Each entry has
  // ``pending: bool`` and the provider payloads {beszel, pulse,
  // node_exporter} each with {ok, skipped, detail}. Cleared when
  // a row's fields change so stale results aren't shown.
  hostsTestResults: {},
  hostsTestingAll: false,
  // sshSettingsSaving — already declared elsewhere as sshSettingsBusy.
  // totpPolicySaving — already declared at line ~2580 with its save fn.
  // assetSaving — already declared at line ~431.
  // Admin → Hosts per-row collapse state. Keyed by host id so
  // expand/collapse survives reorders. Fresh rows auto-expand on
  // addHostRow so the operator sees the fields. Saved into
  // localStorage so a page reload doesn't re-collapse everything.
  hostsConfigExpanded: (() => {
    try {
      const raw = typeof localStorage !== 'undefined'
        ? localStorage.getItem('hostsConfigExpanded') : null;
      const parsed = raw ? JSON.parse(raw) : {};
      return (parsed && typeof parsed === 'object') ? parsed : {};
    } catch {
      return {};
    }
  })(),
  // Bulk vendor applicator state — selected vendor for the
  // "Apply vendor MIB to all visible rows" picker. Empty = "no
  // vendor chosen, both Apply / Clear disabled".
  hostsConfigBulkVendor: '',
  // Bulk SNMP-vendor tools are folded away until asked for — they took a
  // full toolbar line on every visit and are rarely needed.
  hostsConfigBulkOpen: false,
  // Quick-filter chip beside the search: '' (all) | 'disabled' |
  // 'unmapped' (no provider configured) | 'scan_failed'.
  hostsConfigQuick: '',
  // Ids of the hosts whose last port scan failed, from the last load.
  hostsConfigScanFailing: [],

  // --- Admin → Hosts: curated host list editor ---
  async loadHostsConfig() {
    // Guard against clobbering unsaved edits. The operator can hit
    // Reload deliberately (confirms via SweetAlert) or bypass when
    // clean. Native confirm() was the original implementation but
    // it doesn't translate / RTL-flip and can't theme to the dark
    // surface tokens.
    if (this.hostsConfigDirty) {
      const ok = await this.confirmDialog({
        title: this.t('admin_hosts.unsaved_confirm_title'),
        html: this.t('admin_hosts.unsaved_confirm_html'),
        icon: 'warning',
        confirmText: this.t('admin_hosts.unsaved_confirm_button'),
        confirmColor: this._cssVar('--danger'),
      });
      if (!ok) {
        return;
      }
    }
    this.hostsConfigLoading = true;
    // Watchdog cap — mirrors `_runWithBusy`. If `fetch` hangs (server
    // unreachable / dead probe), `await` never returns and finally
    // never runs; the Admin → Hosts reload button would stay stuck
    // disabled across the session. Watchdog clears `hostsConfigLoading`
    // after `_LOAD_BUSY_MAX_MS` so the UI recovers on its own.
    const _wd = setTimeout(() => {
        if (this.hostsConfigLoading) {
          this.hostsConfigLoading = false;
        }
      },
      this._LOAD_BUSY_MAX_MS || 30000);
    try {
      const r = await fetch('/api/hosts/config');
      if (!r.ok) {
        this.showToast(this.t('admin_hosts.load_failed_status', {status: r.status}), 'error');
        return;
      }
      const d = await r.json();
      // Hydrate the PLAIN rows first and hand the finished array to
      // Alpine once. Assigning first and then patching ~10 fields on each
      // of ~200 now-reactive rows fired a change notification per write —
      // a ~400 ms stall on every open of Admin → Hosts.
      const rows = Array.isArray(d.hosts) ? d.hosts : [];
      // Hydrate each row's webmin_url from settings.webmin_aliases —
      // the hosts_config endpoint doesn't carry the URL, the settings
      // table does. Keeps the editor's per-row field in sync with
      // what the probe pipeline actually reads.
      const aliases = (this.settings && this.settings.webmin_aliases) || {};
      for (const row of rows) {
        if (row && row.id && !row.webmin_url) {
          row.webmin_url = aliases[row.id] || '';
          row._webminPending = !this.settingsLoaded;
        }
        this._hydrateHostsConfigRow(row);
        // Stamp a stable per-row uid the first time we see this
        // row. Used as the x-for :key so DOM elements never tear
        // down + re-mount mid-typing (which loses input focus and
        // triggers the "still typing in ID is causing refresh"
        // symptom). Persisted into hostsConfig so subsequent
        // reconciliation passes preserve identity even when the
        // sort order changes. Uses `crypto.randomUUID()` (universally
        // supported in modern browsers) — the value is a UI-only
        // identifier, not a security secret, but the
        // crypto-strength source silences the CodeQL
        // `js/insecure-randomness` flag and removes any chance of
        // collision in fleets with thousands of rows.
        if (!row._uid) {
          row._uid = this._mintRowUid();
        }
        // The id as saved — lets the save tell an id the operator just
        // typed from one that was already stored (see the whitespace rule
        // in saveHostsConfig). Client-only, like every `_` field.
        row._origId = row.id;
      }
      this.hostsConfigScanFailing = Array.isArray(d.port_scan_failing) ? d.port_scan_failing : [];
      this.hostsConfig = rows;
      // Invalidate filtered-list cache — see saveHostsConfig
      // for the full rationale. Cache key doesn't notice an array
      // identity swap, so without this `pagedHostsConfig()` would
      // keep returning pre-load row references on the next render.
      this._filteredHostsConfigCache.key = '';
      this._filteredHostsConfigCache.value = null;
      this.hostsConfigDirty = false;
      // Snapshot baseline AFTER the array + per-row uid stamping is
      // settled so any subsequent mutation diffs cleanly against
      // the load-time shape. Skipped strings if serialise fails
      // (circular reference safety — falls back to latching boolean
      // behaviour for that call).
      this._captureHostsConfigBaseline();
      this.rebuildHostsConfigOrder();
      // Clamp paging to the loaded data — preserves the persisted
      // page when valid, and falls back to the new last page
      // when the data has shrunk. Don't unconditionally reset to 1:
      // the operator expects to return to the same page after reload.
      this.hostsConfigPage = Math.min(
        Math.max(1, this.hostsConfigPage),
        this.hostsConfigTotalPages(),
      );
    } catch (e) {
      this.showToast(this.t('admin_hosts.load_failed', {error: e.message}), 'error');
    } finally {
      this.hostsConfigLoading = false;
      try {
        clearTimeout(_wd);
      } catch (_) {
      }
    }
  },
  // Fill in the sub-objects and text fields the editor's inputs bind to,
  // on a plain row from the API or from an import file.
  _hydrateHostsConfigRow(row) {
    // Ensure every row has an ssh sub-object so Alpine's x-model
    // doesn't reactively create it piecemeal (which would break
    // the dirty tracker).
    if (!row.ssh || typeof row.ssh !== 'object') {
      row.ssh = {};
    }
    // same defensive default for the per-host ping
    // sub-object so Alpine bindings can read row.ping.enabled
    // without an undefined-chain on first render.
    if (!row.ping || typeof row.ping !== 'object') {
      row.ping = {};
    }
    // same defensive default for the per-host SNMP
    // override sub-object. Bare `snmp_name` (string) is separate
    // and lives on the row directly; the `snmp` dict is only used
    // when the operator wants to override the global community /
    // version / port / v3 keys for THIS host.
    if (!row.snmp || typeof row.snmp !== 'object') {
      row.snmp = {};
    }
    if (typeof row.snmp_name !== 'string') {
      row.snmp_name = '';
    }
    // Dedicated probe target — defaults to "" so Alpine's
    // x-model has something concrete to bind to on first render
    // (avoids the "row.address is undefined" reactive flicker
    // when the operator types into the field before the API
    // response shape settles). Same defensive idiom used for
    // every other free-text field on the row.
    if (typeof row.address !== 'string') {
      row.address = '';
    }
    // Hydrate the per-host mount-exclusion textarea from the
    // persisted `snmp.exclude_mounts` array. The editor binds
    // a virtual `exclude_mounts_text` field (one path per
    // line, easier to type than maintaining a list); save-
    // side splits + dedupes back into the array shape the
    // backend stores. Keeps the underlying array around so
    // a load-without-edit save round-trips cleanly.
    if (Array.isArray(row.snmp.exclude_mounts) && !row.snmp.exclude_mounts_text) {
      row.snmp.exclude_mounts_text = row.snmp.exclude_mounts.join('\n');
    }
    if (typeof row.snmp.exclude_mounts_text !== 'string') {
      row.snmp.exclude_mounts_text = '';
    }
    // Hydrate the per-host HTTP-probe URL textarea from the
    // persisted `http_probe.urls` array. Same virtual-string-
    // field pattern as `snmp.exclude_mounts_text` above. The
    // old `:value="urls.join('\n')"` + `@input` round-trip ate
    // every Enter key because `.split('\n').filter(Boolean)`
    // dropped the trailing empty element of `"a\n"` → array
    // `["a"]` → re-render → "a" (no newline) → cursor jump.
    // Storing the raw textarea string here + parsing it on
    // save lets Alpine's `x-model` handle DOM state natively
    // without any per-keystroke round-trip.
    if (!row.http_probe || typeof row.http_probe !== 'object') {
      row.http_probe = {};
    }
    if (Array.isArray(row.http_probe.urls) && !row.http_probe.urls_text) {
      row.http_probe.urls_text = row.http_probe.urls.join('\n');
    }
    if (typeof row.http_probe.urls_text !== 'string') {
      row.http_probe.urls_text = '';
    }
    // accepted_status_codes uses the SAME virtual-string pattern as
    // urls_text: the input binds x-model to a raw `_text` string so
    // typing never round-trips through the int array. The old
    // :value="...Array.isArray(codes)? codes.join(',') : ''" + @input
    // shape stored the typed STRING into accepted_status_codes, the
    // Array.isArray() check then failed, and :value re-rendered ''
    // -> the field cleared on every keystroke. Parsed back to an int
    // array on save.
    if (typeof row.http_probe.accepted_status_codes_text !== 'string') {
      if (Array.isArray(row.http_probe.accepted_status_codes)) {
        row.http_probe.accepted_status_codes_text = row.http_probe.accepted_status_codes.join(',');
      } else if (typeof row.http_probe.accepted_status_codes === 'string') {
        row.http_probe.accepted_status_codes_text = row.http_probe.accepted_status_codes;
      } else {
        row.http_probe.accepted_status_codes_text = '';
      }
    }
    return row;
  },
  // Fill each row's editor-only `webmin_url` from settings.webmin_aliases.
  // Used after the host list and the settings load in parallel: rows
  // hydrated before the settings landed have no URL yet. When the editor
  // was clean, re-capture the baseline so this fill-in isn't reported as
  // an unsaved change.
  _stampWebminUrls() {
    const aliases = (this.settings && this.settings.webmin_aliases) || {};
    let changed = false;
    for (const row of (this.hostsConfig || [])) {
      // Only a row that was filled before the settings arrived. Any other
      // blank address was cleared by the operator.
      if (row && row._webminPending) {
        row._webminPending = false;
        if (row.id && !row.webmin_url && aliases[row.id]) {
          row.webmin_url = aliases[row.id];
          changed = true;
        }
      }
    }
    if (changed && !this.hostsConfigDirty) {
      this._captureHostsConfigBaseline();
    }
  },
  async discoverHosts() {
    // Pull every name each enabled provider knows about so the
    // editor's datalist inputs can offer native autocomplete. We
    // don't auto-add rows — the operator still decides which names
    // to curate. Reports per-provider errors inline.
    this.hostsDiscovering = true;
    try {
      const r = await fetch('/api/hosts/discover');
      if (!r.ok) {
        this.showToast(this.t('admin_hosts.discover.failed_status', {status: r.status}), 'error');
        return;
      }
      const d = await r.json();
      this.hostsDiscovery = {
        beszel: Array.isArray(d.beszel) ? d.beszel : [],
        pulse: Array.isArray(d.pulse) ? d.pulse : [],
        webmin: Array.isArray(d.webmin) ? d.webmin : [],
        // SNMP discovery surfaces the configured aliases'
        // values (TARGETS, not curated row ids). Empty by default.
        snmp: Array.isArray(d.snmp) ? d.snmp : [],
      };
      const errs = d.errors || {};
      const errKeys = Object.keys(errs);
      const bTotal = this.hostsDiscovery.beszel.length;
      const pTotal = this.hostsDiscovery.pulse.length;
      const wTotal = this.hostsDiscovery.webmin.length;
      if (errKeys.length && (bTotal + pTotal + wTotal) === 0) {
        this.showToast(
          this.t('admin_hosts.discover.no_response', {detail: errKeys.map(k => k + '=' + errs[k]).join(' · ')}),
          'error',
        );
      } else {
        const parts = [];
        if (bTotal) {
          parts.push(`${bTotal} Beszel`);
        }
        if (pTotal) {
          parts.push(`${pTotal} Pulse`);
        }
        if (wTotal) {
          parts.push(`${wTotal} Webmin`);
        }
        this.showToast(
          parts.length
            ? this.t('admin_hosts.discover.found', {detail: parts.join(', ')})
            : this.t('admin_hosts.discover.no_results'),
          parts.length ? 'success' : 'error',
        );
      }
    } catch (e) {
      this.showToast(this.t('admin_hosts.discover.failed', {error: e.message}), 'error');
    } finally {
      this.hostsDiscovering = false;
    }
  },
  // Admin-editor view filter. We return a list of ``{row, idx}``
  // tuples so the template can render only matching rows while
  // still having the original index for move/remove/test actions.
  // Memoised filter result. — `pagedHostsConfig` and
  // `hostsConfigTotalPages` both call this getter on every Alpine
  // re-evaluation. With 500 hosts + a typing-driven filter that's
  // 1000+ walks per keystroke. Cache the result keyed on
  // `(filter, hostsConfig.length, hostsConfigSortedOrder.length)`
  // so repeated access in one tick is O(1). The cache busts naturally
  // when ANY of those inputs changes (add / remove / sort-rebuild /
  // typed filter character) so it's always fresh.
  _filteredHostsConfigCache: {key: '', value: null},
  // Does `row` belong under quick-filter chip `kind`?
  hostsConfigQuickMatch(row, kind) {
    if (!row) {
      return false;
    }
    if (kind === 'disabled') {
      return row.enabled === false;
    }
    if (kind === 'unmapped') {
      return typeof this.curatedHostProviderChips === 'function'
        && this.curatedHostProviderChips(row).length === 0;
    }
    if (kind === 'scan_failed') {
      // Turned off but not saved yet still counts, so the rows just
      // changed don't disappear from under the operator.
      return row.enabled !== false && this.hostPortScanFailing(row)
        && (this.hostPortScanOn(row) || !!row._portScanEdited);
    }
    return true;
  },
  // Did this host's last port scan fail?
  hostPortScanFailing(row) {
    return !!(row && row._origId && (this.hostsConfigScanFailing || []).includes(row._origId));
  },
  // Port scan follows the master switch unless the host turned it off.
  hostPortScanOn(row) {
    return !(row && row.port_scan && row.port_scan.enabled === false);
  },
  setHostPortScan(idx, on) {
    const row = this.hostsConfig && this.hostsConfig[idx];
    if (!row || this.isReadonly()) {
      return;
    }
    const cfg = {...(row.port_scan || {})};
    delete cfg.enabled;
    if (!on) {
      cfg.enabled = false;
    }
    row.port_scan = cfg;
    // The save sends this block only for rows changed here.
    row._portScanEdited = true;
    this.markHostRowDirty(idx);
  },
  // Turn port scan on or off for every row passing the search and filter.
  bulkSetPortScan(on) {
    if (this.isReadonly()) {
      return;
    }
    const rows = this.filteredHostsConfig().filter(({row}) => this.hostPortScanOn(row) !== on);
    for (const {idx} of rows) {
      this.setHostPortScan(idx, on);
    }
    const key = !rows.length ? 'port_scan_bulk_noop' : (on ? 'port_scan_bulk_on_done' : 'port_scan_bulk_off_done');
    this.showToast(this.t('admin_hosts.' + key, {count: rows.length}));
  },
  // Row count per quick-filter chip, for the chip labels.
  hostsConfigQuickCount(kind) {
    let n = 0;
    for (const row of (this.hostsConfig || [])) {
      if (this.hostsConfigQuickMatch(row, kind)) {
        n++;
      }
    }
    return n;
  },
  setHostsConfigQuick(kind) {
    this.hostsConfigQuick = (this.hostsConfigQuick === kind) ? '' : kind;
    this.hostsConfigPage = 1;
  },
  // Same Webmin alias map? Order-insensitive; a missing map equals {}.
  _sameWebminAliases(a, b) {
    const norm = (m) => JSON.stringify(Object.keys(m || {}).sort().map(k => [k, m[k]]));
    return norm(a) === norm(b);
  },
  // Ctrl/Cmd+S saves the Hosts editor while it is open, instead of the
  // browser's "Save page as…".
  onHostsEditorKeydown(e) {
    if (!e || !(e.ctrlKey || e.metaKey) || String(e.key).toLowerCase() !== 's') {
      return;
    }
    if (this.view !== 'admin' || this.adminTab !== 'hosts' || this.isReadonly()) {
      return;
    }
    e.preventDefault();
    if (!this.hostsConfigSaving) {
      this.saveHostsConfig();
    }
  },
  filteredHostsConfig() {
    const q = (this.hostsConfigFilter || '').trim().toLowerCase();
    const order = (this.hostsConfigSortedOrder || []);
    const cfg = this.hostsConfig || [];
    // Include the asset-cache row count in the cache key so a late-loading
    // /api/asset-inventory response invalidates a stale `q='foo'` result
    // computed before assets arrived (otherwise typing "dell" would miss
    // every host whose vendor lives in the asset record but not in the
    // curated config).
    const assetCount = (this.assetCache && Array.isArray(this.assetCache.assets))
      ? this.assetCache.assets.length : 0;
    const cacheKey = q + '|' + cfg.length + '|' + order.length + '|' + assetCount
      + '|' + (this.hostsConfigQuick || '');
    const cached = this._filteredHostsConfigCache;
    if (cached.key === cacheKey && cached.value) {
      return cached.value;
    }
    // Display order is a SNAPSHOT rebuilt only by
    // `rebuildHostsConfigOrder()` (called on load / add / remove /
    // blur of custom_number). Sorting reactively on every keystroke
    // was breaking input focus: typing "2" into a custom_number
    // field before finishing "24" would move the row mid-typing,
    // tearing down the DOM node and killing focus. Using a stable
    // snapshot means the sort applies on commit (blur), not on
    // keystroke — the operator can type "24" uninterrupted and the
    // row re-sorts when they tab away.
    const all = [];
    if (order.length === cfg.length && order.every(i => i < cfg.length)) {
      for (const idx of order) {
        all.push({row: cfg[idx], idx});
      }
    } else {
      // Fallback: snapshot is stale (hostsConfig grew/shrank since
      // last rebuild). Show in original order so nothing is lost —
      // next rebuild will re-sort.
      for (let idx = 0; idx < cfg.length; idx++) {
        all.push({row: cfg[idx], idx});
      }
    }
    // Quick-filter chip (Disabled / No providers). A new, unsaved row is
    // always kept — same reason as the search below.
    const quick = this.hostsConfigQuick || '';
    const base = quick
      ? all.filter(({row}) => row._new || this.hostsConfigQuickMatch(row, quick))
      : all;
    let value;
    if (!q) {
      value = base;
    } else {
      // Operator-flagged: search must also match asset-related fields
      // (vendor / model / serial / location / type / hostnames /
      // primary_ip / sku / barcode / comment / status). The asset row
      // is resolved by `custom_number` via assetForHost(); falls back
      // to null cleanly for rows without an asset record so the existing
      // curated-field haystack still works.
      const hasAssetLookup = typeof this.assetForHost === 'function';
      value = base.filter(({row}) => {
        // A row added (or duplicated) since the last save is always
        // shown. A blank new row matches no search, so with a filter
        // typed the "+ Add host" row never appeared, couldn't be filled,
        // and Save then dropped it as empty — "I add it, save, and it's
        // not there".
        if (row._new) {
          return true;
        }
        const parts = [
          row.id, row.label, row.ne_url,
          row.beszel_name, row.pulse_name,
          row.webmin_name, row.webmin_url,
          row.url, row.icon, row.ip,
          row.address, row.custom_number,
        ];
        if (hasAssetLookup) {
          const asset = this.assetForHost(row);
          if (asset) {
            parts.push(
              asset.vendor, asset.model, asset.serial,
              asset.location, asset.location_details,
              asset.type, asset.type_short,
              asset.primary_ip, asset.sku, asset.firmware,
              asset.hardware_version, asset.barcode,
              asset.comment, asset.status_name,
            );
            if (Array.isArray(asset.hostnames)) {
              parts.push(asset.hostnames.join(' '));
            }
            if (Array.isArray(asset.interfaces)) {
              for (const iface of asset.interfaces) {
                parts.push(iface && iface.ip, iface && iface.name, iface && iface.mac);
              }
            }
          }
        }
        const hay = parts.filter(Boolean).join(' ').toLowerCase();
        return hay.includes(q);
      });
    }
    cached.key = cacheKey;
    cached.value = value;
    return value;
  },

  // Page-of-N slice of `filteredHostsConfig()` for rendering.
  // Returns a *windowed* `[{row, idx}, ...]` array — the same shape
  // as `filteredHostsConfig` so the template iterator is unchanged
  // (still has the original `idx` for move/remove/test actions).
  // Page is clamped to the valid range so removing the last row
  // on page N doesn't leave the user staring at an empty list —
  // they auto-fall back to the new last page.
  pagedHostsConfig() {
    const all = this.filteredHostsConfig();
    const per = this.hostsConfigPerPage || 50;
    const total = all.length;
    const totalPages = Math.max(1, Math.ceil(total / per));
    // Clamp lazily — mutating state inside a getter would break
    // Alpine reactivity, so we just compute the safe page. The
    // visible state is normalised separately via `_clampHostsConfigPage`
    // on a $watch tick so `hostsConfigPage` itself eventually
    // catches up to the truth.
    const page = Math.min(Math.max(1, this.hostsConfigPage), totalPages);
    const start = (page - 1) * per;
    return all.slice(start, start + per);
  },
  // normaliser invoked from $watch handlers in `init()`.
  // Reads the same total-pages math `pagedHostsConfig` uses and
  // resets `hostsConfigPage` if it's out of bounds, so the visible
  // state (Page X / Y indicator) matches the rendered slice.
  _clampHostsConfigPage() {
    const per = this.hostsConfigPerPage || 50;
    const total = this.filteredHostsConfig().length;
    const totalPages = Math.max(1, Math.ceil(total / per));
    const safe = Math.min(Math.max(1, this.hostsConfigPage), totalPages);
    if (safe !== this.hostsConfigPage) {
      this.hostsConfigPage = safe;
    }
  },

  // Total page count given the current filter + per-page.
  // Returns at least 1 so the "Page 1 of 1" indicator renders even
  // with an empty list (matches the empty-state cards' tone).
  hostsConfigTotalPages() {
    const total = this.filteredHostsConfig().length;
    const per = this.hostsConfigPerPage || 50;
    return Math.max(1, Math.ceil(total / per));
  },

  // Pagination actions. Goto/clamps internally; a no-op call (e.g.
  // Next on the last page) leaves the page unchanged so the button
  // can be safely visible-but-disabled rather than hidden.
  hostsConfigGoToPage(n) {
    const tp = this.hostsConfigTotalPages();
    this.hostsConfigPage = Math.min(Math.max(1, parseInt(n, 10) || 1), tp);
  },
  hostsConfigPrevPage() {
    this.hostsConfigGoToPage(this.hostsConfigPage - 1);
  },
  hostsConfigNextPage() {
    this.hostsConfigGoToPage(this.hostsConfigPage + 1);
  },
  // Jump to and expand a specific row by id in the
  // Admin → Hosts editor. Used by deep-link affordances like the
  // host drawer's "+ Add URL" link so the operator lands directly
  // on the row they wanted to edit (page-skipping + chevron-
  // expanding handled in one call). No-op if the id isn't found.
  focusHostsConfigRow(id) {
    if (!id) {
      return;
    }
    const cfg = this.hostsConfig || [];
    const cfgIdx = cfg.findIndex(r => r && r.id === id);
    if (cfgIdx < 0) {
      return;
    }
    const row = cfg[cfgIdx];
    // Expand the row so the URL input is visible.
    if (row && row._uid) {
      this.hostsConfigExpanded = {...this.hostsConfigExpanded, [row._uid]: true};
    }
    // Find the row's position in the filtered list and page-jump.
    const filtered = this.filteredHostsConfig();
    const filteredIdx = filtered.findIndex(({idx}) => idx === cfgIdx);
    if (filteredIdx >= 0) {
      const per = this.hostsConfigPerPage || 50;
      this.hostsConfigPage = Math.floor(filteredIdx / per) + 1;
    }
    // Scroll the row's DOM node into view after Alpine renders the
    // page change. Falls back gracefully if the selector misses.
    this.$nextTick(() => {
      const sel = `[data-host-row-id="${row && row.id}"]`;
      const el = document.querySelector(sel);
      if (el && typeof el.scrollIntoView === 'function') {
        el.scrollIntoView({behavior: 'smooth', block: 'center'});
      }
    });
  },
  hostsConfigSetPerPage(n) {
    const v = parseInt(n, 10);
    if (!Number.isFinite(v) || v < 1) {
      return;
    }
    this.hostsConfigPerPage = v;
    try {
      localStorage.setItem('hostsConfigPerPage', String(v));
    } catch {
    }
    // Clamp page to the new layout so a 100→25 switch from page 2
    // doesn't leave us on a stale page index.
    this.hostsConfigPage = Math.min(this.hostsConfigPage, this.hostsConfigTotalPages());
  },

  // Recompute the hostsConfig display-order snapshot. Called on
  // load / add / remove and on blur of the custom_number input
  // (see `@change` handler in the editor). Orders by custom_number
  // ascending; rows without a number sink to the bottom; id is
  // tiebreaker for determinism.
  rebuildHostsConfigOrder() {
    const cfg = this.hostsConfig || [];
    const idxs = cfg.map((_, idx) => idx);
    idxs.sort((a, b) => {
      const ca = parseInt(cfg[a].custom_number, 10);
      const cb = parseInt(cfg[b].custom_number, 10);
      const sa = Number.isFinite(ca) ? ca : Number.MAX_SAFE_INTEGER;
      const sb = Number.isFinite(cb) ? cb : Number.MAX_SAFE_INTEGER;
      if (sa !== sb) {
        return sa - sb;
      }
      return String(cfg[a].id || '').localeCompare(String(cfg[b].id || ''));
    });
    this.hostsConfigSortedOrder = idxs;
    // The filtered-list memo is keyed on lengths, which a re-sort does
    // not change — so after a custom number was edited the old order
    // kept rendering and the row stayed where it was. Drop it.
    this._filteredHostsConfigCache.key = '';
    this._filteredHostsConfigCache.value = null;
  },
  // Bulk "test every host" — fires testHostRow for each enabled
  // row in parallel. Skips rows without any provider mapping
  // (nothing to probe). Progress state (`hostsTestingAll`) drives
  // the toolbar button's spinner.
  // Export the curated Hosts list as a JSON file download. The
  // shape matches exactly what the importer consumes, so
  // round-tripping keeps every field (id / label / provider
  // mappings / url / icon / enabled) intact. Secrets aren't part
  // of this payload — Beszel/Pulse tokens are in Settings, not
  // per-host.
  exportHostsConfig() {
    const body = {
      version: 1,
      exported_at: new Date().toISOString(),
      hosts: JSON.parse(this._hostsConfigSnapshot()),
    };
    const blob = new Blob([JSON.stringify(body, null, 2)],
      {type: 'application/json'});
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    const stamp = new Date().toISOString().replace(/[:.]/g, '-');
    a.href = url;
    a.download = `omnigrid-hosts-${stamp}.json`;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => {
      URL.revokeObjectURL(url);
      a.remove();
    }, 500);
    this.showToast(
      this.t('admin_hosts.exported_n', {count: (this.hostsConfig || []).length}),
      'success'
    );
  },

  // Import a hosts JSON file. Two strategies — ``merge`` keeps
  // existing rows and adds/updates by id; ``replace`` wipes the
  // current list. The operator picks via confirm() so neither
  // flow is a surprise. Files saved by exportHostsConfig round-
  // trip cleanly; hand-edited JSON that matches the same schema
  // also works.
  async importHostsConfig(evt) {
    const file = evt && evt.target && evt.target.files && evt.target.files[0];
    if (!file) {
      return;
    }
    evt.target.value = '';  // reset so the same file can re-trigger
    let payload;
    try {
      const text = await file.text();
      payload = JSON.parse(text);
    } catch (e) {
      this.showToast(this.t('admin_hosts.import_invalid_json', {error: e.message}), 'error');
      return;
    }
    const incoming = Array.isArray(payload.hosts) ? payload.hosts
      : (Array.isArray(payload) ? payload : []);
    if (!incoming.length) {
      this.showToast(this.t('admin_hosts.import.no_hosts_in_file'), 'error');
      return;
    }
    const existing = this.hostsConfig || [];
    let mode = 'merge';
    if (existing.length) {
      // SweetAlert with two buttons — OK = replace, Cancel = merge.
      // Replaces the original native confirm() so the dialog
      // theme-matches the dark surface tokens and i18n's
      //.
      const replace = await this.confirmDialog({
        title: this.t('admin_hosts.import_replace_confirm_title') || this.t('actions.confirm'),
        html: this.t('admin_hosts.import_replace_confirm_html', {existing: existing.length, incoming: incoming.length}),
        icon: 'warning',
        confirmText: this.t('admin_hosts.import_replace_confirm_replace'),
        confirmColor: this._cssVar('--danger'),
      });
      mode = replace ? 'replace' : 'merge';
    }
    const norm = (h) => {
      // HTTP probe sub-dict — preserve through import so a fleet-
      // export → fleet-import round-trip retains the per-host
      // enable + URL override + content_match + status codes +
      // verify_tls. Treat the input forgivingly (accept array or
      // CSV-string for status codes; arrays of strings for URLs).
      let httpProbe;
      if (h.http_probe && typeof h.http_probe === 'object') {
        httpProbe = {};
        if (h.http_probe.enabled === true) {
          httpProbe.enabled = true;
        }
        if (Array.isArray(h.http_probe.urls)) {
          const us = h.http_probe.urls
            .map(u => String(u || '').trim())
            .filter(u => /^https?:\/\//i.test(u));
          if (us.length) {
            httpProbe.urls = Array.from(new Set(us));
          }
        }
        if (typeof h.http_probe.content_match === 'string') {
          const cm = h.http_probe.content_match.trim();
          if (cm) {
            httpProbe.content_match = cm.slice(0, 256);
          }
        }
        // Prefer the editor's virtual `_text` string (current edits) over
        // the stored array, then fall back to a legacy array / string.
        const _ascExp = (typeof h.http_probe.accepted_status_codes_text === 'string')
          ? h.http_probe.accepted_status_codes_text.trim()
          : null;
        if (_ascExp !== null) {
          const cs = _ascExp.split(',')
            .map(c => parseInt(c, 10))
            .filter(c => Number.isFinite(c) && c >= 100 && c <= 599);
          if (cs.length) {
            httpProbe.accepted_status_codes = Array.from(new Set(cs)).sort((a, b) => a - b);
          }
        } else if (Array.isArray(h.http_probe.accepted_status_codes)) {
          const cs = h.http_probe.accepted_status_codes
            .map(c => parseInt(c, 10))
            .filter(c => Number.isFinite(c) && c >= 100 && c <= 599);
          if (cs.length) {
            httpProbe.accepted_status_codes = Array.from(new Set(cs)).sort((a, b) => a - b);
          }
        } else if (typeof h.http_probe.accepted_status_codes === 'string' && h.http_probe.accepted_status_codes.trim()) {
          httpProbe.accepted_status_codes = h.http_probe.accepted_status_codes.trim();
        }
        if (h.http_probe.verify_tls === false) {
          httpProbe.verify_tls = false;
        }
      }
      // Everything the file carries for the host survives, minus the
      // editor's own `_` bookkeeping.
      const out = {};
      for (const k of Object.keys(h)) {
        if (k.charAt(0) !== '_') {
          out[k] = h[k];
        }
      }
      out.id = String(h.id || h.name || '').trim();
      for (const k of ['label', 'ne_url', 'beszel_name', 'pulse_name', 'url', 'icon']) {
        if (k in h || k === 'label') {
          out[k] = String(h[k] || '').trim();
        }
      }
      out.enabled = h.enabled !== false;
      if (httpProbe) {
        out.http_probe = httpProbe;
      }
      return out;
    };
    const cleanIncoming = incoming.filter(h => h && typeof h === 'object')
      .map(norm).filter(h => h.id);
    // A host already in the list keeps its identity, and in a merge also
    // every setting the file says nothing about. `_fromFile` makes the save
    // send the apps the file carries; normally it leaves them alone.
    const merged = new Map();
    for (const row of existing) {
      merged.set(row.id || row._uid, mode === 'replace' ? null : row);
    }
    const known = new Map(existing.map(row => [row.id, row]));
    for (const inc of cleanIncoming) {
      const cur = known.get(inc.id);
      const row = this._hydrateHostsConfigRow(
        (cur && mode !== 'replace') ? {...cur, ...inc} : {...inc});
      row._uid = (cur && cur._uid) || this._mintRowUid();
      if (cur && cur._origId) {
        row._origId = cur._origId;
      }
      row._fromFile = true;
      merged.set(inc.id, row);
    }
    this.hostsConfig = Array.from(merged.values()).filter(Boolean);
    this.rebuildHostsConfigOrder();
    // Invalidate filtered-list cache — array identity swap
    // doesn't move the cache key.
    this._filteredHostsConfigCache.key = '';
    this._filteredHostsConfigCache.value = null;
    this.hostsConfigDirty = true;
    this.showToast(
      this.t('admin_hosts.imported_n', {count: cleanIncoming.length}),
      'success'
    );
  },

  async testAllHostRows() {
    // Eligibility uses the canonical `rowHasProviderMapping(row)`
    // helper so the bulk-test set matches the per-row "Test
    // providers" button's enable rule. Pre-fix the filter only
    // accepted Beszel / Pulse / NE rows — SNMP-only switches /
    // Webmin-only Linux boxes / Ping-only routers were silently
    // excluded from "Test all" even though their per-row Test
    // button worked. Now any of the six provider mappings (Beszel
    // / Pulse / NE / Webmin / Ping / SNMP) qualifies.
    const rows = (this.hostsConfig || [])
      .map((row, idx) => ({row, idx}))
      .filter(({row}) => row.enabled !== false && this.rowHasProviderMapping(row));
    if (!rows.length) {
      this.showToast(this.t('admin_hosts.test.no_eligible'), 'error');
      return;
    }
    this.hostsTestingAll = true;
    // Auto-expand every row about to be tested so the per-row
    // result strip (✓/✗ icons + reason text) is visible without
    // the operator having to manually expand each row after the
    // bulk test fires. Mirrors the per-host Test workflow where
    // the operator is already on the row's expanded body when
    // they click Test. Pre-fix: results landed in
    // `hostsTestResults[idx]` correctly but rows that were
    // collapsed never showed the strip — operator saw only the
    // aggregate "Tested N rows" toast with no per-row detail.
    const next = {...(this.hostsConfigExpanded || {})};
    for (const {row} of rows) {
      if (row && row._uid) {
        next[row._uid] = true;
      }
    }
    this.hostsConfigExpanded = next;
    try {
      await Promise.all(rows.map(({idx}) => this.testHostRow(idx)));
      this.showToast(this.t('admin_hosts.test.tested_n', {count: rows.length}), 'success');
    } finally {
      this.hostsTestingAll = false;
    }
  },
  async testHostRow(idx) {
    const row = this.hostsConfig[idx];
    if (!row) {
      return;
    }
    this.hostsTestResults = {
      ...this.hostsTestResults,
      [idx]: {pending: true},
    };
    try {
      // Forward the row's per-host SNMP overrides so the test
      // probe runs under the SAME config the live probe / sampler
      // would use. Without this an iDRAC row with an explicit
      // walk_concurrency=4 + vendors=["dell"] override still tested
      // at the safety-floor concurrency=1 + walk-all default,
      // surfacing as "Test failed: HTTP 504" because the full
      // 67-OID walk exceeded NPM's proxy_read_timeout. Backend
      // honours these or falls through to globals when blank.
      const snmp = (row.snmp || {});
      const r = await fetch('/api/hosts/test', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          beszel_name: (row.beszel_name || '').trim(),
          pulse_name: (row.pulse_name || '').trim(),
          ne_url: (row.ne_url || '').trim(),
          webmin_url: (row.webmin_url || '').trim(),
          // SNMP + Ping forwarded to /api/hosts/test so the
          // per-row test reflects the SAME providers the live probe
          // chain runs. Without this, SNMP-only rows reported "all
          // skipped" + ping-only rows skipped their reachability check.
          // `snmp_target` carries the resolver-chain result so the
          // backend hits the same target the live sampler /
          // _merge_one_host would (snmp_name → address fallback).
          // `snmp_name` is kept for legacy back-compat on the
          // backend's body parsing.
          snmp_name: (row.snmp_name || '').trim(),
          snmp_target: ((row.snmp_name || '').trim() || (row.address || '').trim()),
          // Send the row's IN-FORM address so the backend's resolver
          // fallback uses what's currently in the editor — operators
          // editing a row may have changed `address` without saving;
          // the test should reflect what's about to be saved, not
          // the stale persisted value.
          address: (row.address || '').trim(),
          // Per-host SNMP overrides (community / version / port /
          // v3 / walk_concurrency / vendors / wall_clock_budget).
          // Each is forwarded only when set so blanks fall through
          // to the global defaults server-side.
          snmp_community: (snmp.community || '').trim(),
          snmp_version: (snmp.version || '').trim(),
          snmp_port: snmp.port || 0,
          snmp_v3_user: (snmp.v3_user || '').trim(),
          snmp_v3_auth_key: (snmp.v3_auth_key || '').trim(),
          snmp_v3_priv_key: (snmp.v3_priv_key || '').trim(),
          snmp_walk_concurrency: snmp.walk_concurrency || 0,
          snmp_wall_clock_budget: snmp.wall_clock_budget || 0,
          snmp_vendors: Array.isArray(snmp.vendors) ? snmp.vendors : [],
          ping_enabled: !!(row.ping && row.ping.enabled),
          // The row's SNMP opt-in, as currently ticked. Without it the
          // backend could only check the SAVED row, so a new (unsaved)
          // host with an address but SNMP unticked ran a full SNMP walk
          // against that address — "Testing…" for up to 50 s.
          snmp_enabled: !!(row.snmp && row.snmp.enabled === true),
          // HTTP probe — same per-row opt-in shape as ping/snmp.
          // Backend resolves the URL list server-side (operator
          // override → top-level url + services[].url fallback)
          // so the SPA only forwards the enable flag + the optional
          // override list when explicitly set.
          http_probe_enabled: !!(row.http_probe && row.http_probe.enabled === true),
          // Resolve URLs from the in-flight textarea content first so
          // the test reflects what the operator typed, NOT the
          // last-saved array. Mirrors the save-time serialization in
          // `saveHostsConfig` (split-on-newline → trim → drop
          // non-http(s) → Set-dedup). When `urls_text` was never
          // rendered (load-then-test without textarea interaction)
          // fall back to the persisted `urls` array so a save-then-
          // test round-trip stays correct.
          http_probe_urls: (function () {
            const hp = row.http_probe || {};
            if (typeof hp.urls_text === 'string') {
              const out = [];
              const seen = new Set();
              for (const raw of hp.urls_text.split(/\r?\n/)) {
                const s = String(raw || '').trim();
                const sl = s.toLowerCase();
                if (s && (sl.startsWith('http://') || sl.startsWith('https://')) && !seen.has(s)) {
                  seen.add(s);
                  out.push(s);
                }
              }
              return out;
            }
            return Array.isArray(hp.urls) ? hp.urls : [];
          })(),
          // Per-row TLS verification override — operator unticks
          // this for self-signed homelab certs. Forwarded so the
          // test path honours the same verify flag the sampler
          // uses. Default true; explicit false opts into
          // self-signed-cert acceptance.
          http_probe_verify_tls: (row.http_probe
            && row.http_probe.verify_tls === false)
            ? false : true,
          host_id: (row.id || '').trim(),
        }),
      });
      if (!r.ok) {
        this.hostsTestResults[idx] = {pending: false, error: `HTTP ${r.status}`};
        return;
      }
      const d = await r.json();
      this.hostsTestResults[idx] = {pending: false, ...d};
    } catch (e) {
      this.hostsTestResults[idx] = {pending: false, error: e.message};
    }
  },

  // The next unused custom number, so a new or copied row slots into the
  // sequence without a clash. It can still be overwritten or cleared.
  _nextHostNumber() {
    const existing = (this.hostsConfig || [])
      .map(r => parseInt(r.custom_number, 10))
      .filter(n => Number.isFinite(n) && n > 0);
    return existing.length ? Math.max(...existing) + 1 : 1;
  },
  addHostRow() {
    const nextNum = this._nextHostNumber();
    const newUid = this._mintRowUid();
    // Open the new row EXPLICITLY. `isHostConfigExpanded` only treats a
    // row as open by default while its id is empty, so without this the
    // first character typed into the id collapsed the form, dropped
    // focus, and lost every keystroke after it — a new host came out
    // with a one-letter id, or looked like it had never been added.
    this.hostsConfigExpanded = {...this.hostsConfigExpanded, [newUid]: true};
    this.hostsConfig.push({
      id: '',
      label: '',
      custom_number: nextNum,
      ne_url: '',
      beszel_name: '',
      pulse_name: '',
      webmin_name: '',
      webmin_url: '',
      // SNMP target alias. Blank = no SNMP for this host.
      snmp_name: '',
      snmp: {},
      url: '',
      icon: '',
      // Free-text IP field — operator-maintained, not derived.
      ip: '',
      // Per-host SSH overrides — empty object = use global defaults.
      ssh: {},
      // Per-host ping opt-in. Default OFF; operator flips to
      // probe this host. Empty object = use global defaults
      // (ping_default_port + ping_use_icmp).
      ping: {},
      // Per-host HTTP-probe sub-dict. Default empty; loadHostsConfig
      // hydration block defensively stamps `urls_text: ''` on every
      // existing row, but fresh rows added here need the object so
      // the textarea's `x-model="row.http_probe.urls_text"` doesn't
      // read from `undefined.urls_text` when the operator ticks the
      // http_probe enable checkbox.
      http_probe: {},
      enabled: true,
      // Stable identity for x-for keying (matches the loadHostsConfig
      // hydration path).
      _uid: newUid,
      // Client-only "not saved yet" marker: keeps the row visible
      // through an active search filter (see filteredHostsConfig).
      // Never sent — the save builds each row field by field — and gone
      // after Save, which replaces the list with the server's rows.
      _new: true,
    });
    this.hostsConfigDirty = true;
    this.rebuildHostsConfigOrder();
    // Jump to whichever page the new row landed on. After the
    // sort, the new row's display position depends on its
    // custom_number; without this jump, an "+ Add" on page 1
    // could push focus to a row only visible on page 4.
    this.$nextTick(() => {
      const newUid = this.hostsConfig[this.hostsConfig.length - 1]._uid;
      const all = this.filteredHostsConfig();
      const pos = all.findIndex(({row}) => row._uid === newUid);
      if (pos >= 0) {
        const per = this.hostsConfigPerPage || 50;
        this.hostsConfigGoToPage(Math.floor(pos / per) + 1);
      }
    });
    // Scroll to the new (last) host card so the operator sees it
    // immediately — useful when the editor list is long enough to
    // require scrolling. A short delay lets Alpine finish rendering
    // the new row before we try to find + scroll to it.
    this.$nextTick(() => {
      setTimeout(() => {
        const cards = document.querySelectorAll('[data-host-card]');
        const last = cards[cards.length - 1];
        if (last && typeof last.scrollIntoView === 'function') {
          last.scrollIntoView({behavior: 'smooth', block: 'center'});
          // Focus the ID input for immediate typing.
          const idInput = last.querySelector('input[placeholder*="host01"], input[placeholder*="example"]');
          if (idInput && typeof idInput.focus === 'function') {
            idInput.focus();
          }
        }
      }, 50);
    });
  },
  removeHostRow(idx) {
    this.hostsConfig.splice(idx, 1);
    this.rebuildHostsConfigOrder();
    // Recompute against the saved baseline rather than latching `true`:
    // removing a row that was only just added (and never saved) leaves
    // nothing to save, and the "Unsaved changes" marker used to stick.
    this.markHostRowDirty(idx);
    // Clamp page after delete — removing the last row on page N
    // would otherwise leave the operator on an empty page.
    this.hostsConfigPage = Math.min(this.hostsConfigPage, this.hostsConfigTotalPages());
  },
  // Manual reorder — simpler than drag-and-drop and works on
  // touch. Wraps around at the ends so the buttons stay useful
  // when a row is already top/bottom (no-op there, so we guard
  // instead of wrapping to avoid surprise). Clears any per-index
  // test result since the row's idx just moved.
  moveHostRow(idx, delta) {
    const dest = idx + delta;
    if (dest < 0 || dest >= this.hostsConfig.length) {
      return;
    }
    const [row] = this.hostsConfig.splice(idx, 1);
    this.hostsConfig.splice(dest, 0, row);
    this.hostsTestResults = {};
    this.hostsConfigDirty = true;
  },
  // Clone an existing host row — preserves every field except the
  // ID (prefixed with "copy-of-" to satisfy the "unique id"
  // constraint server-side) and the enabled flag (off by default
  // so the clone doesn't silently start pulling data before the
  // operator renames it). Inserted right below the source row so
  // the visual relationship is obvious.
  duplicateHostRow(idx) {
    const src = this.hostsConfig[idx];
    if (!src) {
      return;
    }
    const copy = {
      // Its own nested settings too: the editor changes some of them in
      // place, which would otherwise change the original as well.
      ...JSON.parse(JSON.stringify(src)),
      id: (src.id ? 'copy-of-' + src.id : ''),
      label: (src.label ? src.label + ' (copy)' : ''),
      // Two hosts may not share a number, so the source's was refused on Save.
      custom_number: this._nextHostNumber(),
      enabled: false,
      // Own identity: the spread copied the source's `_uid`, and two
      // rows sharing one x-for key render as one. Opened like a new row
      // so renaming the id doesn't collapse it mid-typing.
      _uid: this._mintRowUid(),
      _new: true,
      // Not a stored host itself; the save takes the source's apps and
      // passwords, which the browser never receives.
      _origId: '',
      _copyOf: src._origId || src._copyOf || '',
    };
    this.hostsConfigExpanded = {...this.hostsConfigExpanded, [copy._uid]: true};
    this.hostsConfig.splice(idx + 1, 0, copy);
    this.rebuildHostsConfigOrder();
    this.hostsTestResults = {};
    this.hostsConfigDirty = true;
    this.focusHostsConfigRow(copy.id);
  },
  async saveHostsConfig() {
    // One save at a time, and none without a change: presses made while the
    // page is busy are delivered afterwards, and each stored the list again.
    if (this.hostsConfigSaving) {
      return;
    }
    if (!this.hostsConfigDirty && this._hostsConfigSnapshot() === this._hostsConfigBaseline) {
      this.showToast(this.t('admin_hosts.already_saved'), 'info');
      return;
    }
    // Clear any inline errors from a prior save attempt before
    // re-validating. makes these per-field (red border +
    // error text beneath the bad input) instead of a toast.
    this.clearFieldErrorsByPrefix('host_');

    let hadError = false;
    const ensureExpanded = (id) => {
      // Expand the row carrying this id so the error-decorated
      // field is visible. Looks up the row by id to find its
      // stable `_uid` (the actual key in hostsConfigExpanded
      // since the typing-collapse fix).
      if (!id) {
        return;
      }
      const row = (this.hostsConfig || []).find(r => r && r.id === id);
      const uid = row && row._uid;
      if (uid && !this.hostsConfigExpanded[uid]) {
        this.hostsConfigExpanded = {...this.hostsConfigExpanded, [uid]: true};
      }
    };

    // Pre-save validation: if a Webmin URL is set, the webmin_name
    // must also be set. Otherwise the probe has a target but no key
    // to look the returned host up against — would silently produce
    // empty drawer cards.
    for (let i = 0; i < (this.hostsConfig || []).length; i++) {
      const h = this.hostsConfig[i] || {};
      const wurl = (h.webmin_url || '').trim();
      const wname = (h.webmin_name || '').trim();
      if (wurl && !wname) {
        this.setFieldError('host_' + i + '_webmin_name',
          this.t('toasts_extra.webmin_url_without_name_inline'));
        ensureExpanded(h.id);
        hadError = true;
      }
    }
    // Empty id + other data — surface on the id input itself.
    for (let i = 0; i < (this.hostsConfig || []).length; i++) {
      const h = this.hostsConfig[i] || {};
      if ((h.id || '').trim() !== '') {
        continue;
      }
      const hasOtherData = (
        (h.label || '').trim() ||
        (h.ne_url || '').trim() ||
        (h.beszel_name || '').trim() ||
        (h.pulse_name || '').trim() ||
        (h.webmin_name || '').trim() ||
        (h.webmin_url || '').trim() ||
        (h.url || '').trim() ||
        (h.icon || '').trim() ||
        // An address or SNMP target is real input too — without these a
        // row holding only them was dropped on Save with no message.
        (h.address || '').trim() ||
        (h.snmp_name || '').trim()
      );
      if (hasOtherData) {
        this.setFieldError('host_' + i + '_id',
          this.t('toasts_extra.id_required_inline'));
        hadError = true;
      }
    }
    // A host id is the last-resort ping / SSH hostname and a URL path
    // segment, so a NEW or EDITED id may not contain spaces. Leading /
    // trailing spaces are trimmed on save anyway; this is about spaces
    // INSIDE the id ("Aqara Hub M3 (Ziad Room)"). An id already saved with
    // spaces is left alone — renaming it would detach its history — and
    // gets a "rename this" hint under the field instead.
    // Same rule as the server: allowed if that exact id is already stored.
    const storedIds = new Set((this.hostsConfig || []).map(r => r && r._origId).filter(Boolean));
    for (let i = 0; i < (this.hostsConfig || []).length; i++) {
      const h = this.hostsConfig[i] || {};
      const id = (h.id || '').trim();
      if (id && /\s/.test(id) && !storedIds.has(id)) {
        this.setFieldError('host_' + i + '_id',
          this.t('admin_hosts.row.id_has_spaces', {suggest: this.hostIdSlug(id)}));
        hadError = true;
      }
    }
    // Duplicate custom_number — tag every offending row, not just
    // one. Operator can see the whole collision group at a glance.
    const byCn = new Map();
    (this.hostsConfig || []).forEach((h, i) => {
      const cn = parseInt(h.custom_number, 10);
      if (!Number.isFinite(cn)) {
        return;
      }
      if (!byCn.has(cn)) {
        byCn.set(cn, []);
      }
      byCn.get(cn).push(i);
    });
    for (const [cn, idxs] of byCn.entries()) {
      if (idxs.length < 2) {
        continue;
      }
      for (const i of idxs) {
        this.setFieldError('host_' + i + '_cn',
          this.t('toasts_extra.custom_number_duplicate_inline', {cn}));
        ensureExpanded((this.hostsConfig[i] || {}).id);
      }
      hadError = true;
    }

    if (hadError) {
      this.focusFirstFieldError();
      return;
    }
    // Strip empty rows (no ID) so saving doesn't persist placeholder
    // blanks. The server dedupes by ID in case the same one was
    // typed twice.
    const clean = (this.hostsConfig || []).filter(
      h => (h.id || '').trim() !== '',
    ).map(h => {
      // custom_number: accept integer, numeric string, or blank.
      // Blank / non-numeric → null so the backend stores no value
      // (rows without a number sort last in the "Custom #" view).
      const rawNum = h.custom_number;
      let num = null;
      if (rawNum !== '' && rawNum !== null && rawNum !== undefined) {
        const parsed = parseInt(rawNum, 10);
        if (Number.isFinite(parsed)) {
          num = parsed;
        }
      }
      // Per-host SSH — strip falsy / blank keys so the DB doesn't
      // persist empty strings that would shadow the global default.
      // `fqdn` is the new preferred key; `host` stays for back-compat
      // (the backend's _clean_host_ssh accepts both and the resolver
      // reads `fqdn` first, then `host`).
      const sshIn = h.ssh || {};
      const sshOut = {};
      if ((sshIn.user || '').trim()) {
        sshOut.user = sshIn.user.trim();
      }
      if ((sshIn.fqdn || '').trim()) {
        sshOut.fqdn = sshIn.fqdn.trim();
      }
      if ((sshIn.host || '').trim()) {
        sshOut.host = sshIn.host.trim();
      }
      if (sshIn.port) {
        const p = parseInt(sshIn.port, 10);
        if (Number.isFinite(p) && p >= 1 && p <= 65535) {
          sshOut.port = p;
        }
      }
      // Passwords are write-only — any non-empty string overwrites. Empty
      // keeps the stored one unless the operator pressed Clear, which goes
      // back to the global default password.
      if (typeof sshIn.password === 'string' && sshIn.password !== '') {
        sshOut.password = sshIn.password;
      } else if (sshIn.clear_password) {
        sshOut.clear_password = true;
      }
      // Per-host reboot override (Telegram /restart). Blank = fall back to
      // the global default / `sudo reboot`. `restart_input` may legitimately
      // be whitespace (a bare newline) so only drop a genuinely-empty value.
      if ((sshIn.restart_command || '').trim()) {
        sshOut.restart_command = sshIn.restart_command.trim().slice(0, 512);
      }
      if (typeof sshIn.restart_input === 'string' && sshIn.restart_input !== '') {
        sshOut.restart_input = sshIn.restart_input.slice(0, 256);
      }
      // Per-host SSH is OPT-IN as of only the explicit
      // `enabled: true` flag survives the round-trip. Absence (or
      // `enabled: false`) means SSH is OFF for the host.
      //
      // **DO NOT add a legacy `disabled=true` fallback here** :
      // this `norm()` runs on EVERY save, not just at import time.
      // A defensive `else if (sshIn.disabled !== true) sshOut.enabled
      // = true` would auto-enable every row that lacks an explicit
      // flag — which is the exact symptom of "enabling host A
      // re-enables host C that was previously disabled". The schema
      // migration in `logic/migrations.py:_migration_001` handles
      // legacy `disabled` → `enabled` ONCE on first boot post-fix;
      // re-applying that conversion per-save corrupts subsequent
      // operator edits.
      if (sshIn.enabled === true) {
        sshOut.enabled = true;
      }
      // Per-host ping. Same shape contract as ssh — strip
      // falsy / blank keys so empty strings don't poison the merge.
      const pingIn = h.ping || {};
      const pingOut = {};
      if (pingIn.enabled) {
        pingOut.enabled = true;
      }
      if (pingIn.port) {
        const pp = parseInt(pingIn.port, 10);
        if (Number.isFinite(pp) && pp >= 1 && pp <= 65535) {
          pingOut.port = pp;
        }
      }
      const pt = String(pingIn.transport || '').trim().toLowerCase();
      if (pt === 'tcp' || pt === 'icmp') {
        pingOut.transport = pt;
      }
      // Per-host SNMP override. Same strip-blanks pattern as
      // ssh / ping — every key falls back to the global default when
      // empty, so we only persist explicit overrides.
      const snmpIn = h.snmp || {};
      const snmpOut = {};
      // explicit opt-IN. Persist `enabled: true` only when
      // the operator checked the box; drop the field otherwise so
      // the persisted JSON stays tight. Backend's _clean_host_snmp
      // mirrors this contract (only persists when raw value is
      // explicitly truthy) and _merge_one_host gates the probe on
      // `enabled is True` (no default-true fallback).
      if (snmpIn.enabled === true) {
        snmpOut.enabled = true;
      }
      const sc = String(snmpIn.community || '').trim();
      if (sc) {
        snmpOut.community = sc;
      }
      const sv = String(snmpIn.version || '').trim().toLowerCase();
      if (sv === 'v2c' || sv === 'v3') {
        snmpOut.version = sv;
      }
      if (snmpIn.port) {
        const sp = parseInt(snmpIn.port, 10);
        if (Number.isFinite(sp) && sp >= 1 && sp <= 65535) {
          snmpOut.port = sp;
        }
      }
      for (const k of ['v3_user', 'v3_auth_key', 'v3_priv_key']) {
        const sval = String(snmpIn[k] || '').trim();
        if (sval) {
          snmpOut[k] = sval;
        }
      }
      // Per-host SNMP walk_concurrency override. Server-class BMCs
      // (Dell iDRAC, Cisco IMC, Supermicro IPMI) handle parallel
      // queries fine and need > 1 to fit pysnmp's per-walk overhead
      // inside the probe budget. Blank / missing → fall through to
      // the global tunable default. Range 1..16 mirrors the
      // backend's _clean_host_snmp validator AND the global
      // tuning_snmp_per_host_walk_concurrency bounds.
      if (snmpIn.walk_concurrency) {
        const wc = parseInt(snmpIn.walk_concurrency, 10);
        if (Number.isFinite(wc) && wc >= 1 && wc <= 16) {
          snmpOut.walk_concurrency = wc;
        }
      }
      // Per-host wall_clock_budget override. Same shape as
      // walk_concurrency — overrides
      // tuning_snmp_wall_clock_budget_seconds when supplied.
      // Range 5..600 mirrors the global tunable's bounds.
      if (snmpIn.wall_clock_budget) {
        const wcb = parseInt(snmpIn.wall_clock_budget, 10);
        if (Number.isFinite(wcb) && wcb >= 5 && wcb <= 600) {
          snmpOut.wall_clock_budget = wcb;
        }
      }
      // Per-host vendor MIB selector. Operator-declared list of
      // vendor MIBs to walk for THIS host (subset of the canonical
      // vendor key set sourced from /api/me's
      // client_config.snmp_vendor_keys — single source of truth at
      // logic/snmp.py:_VALID_VENDOR_KEYS). Empty / missing = auto-
      // detect from sysDescr (the common case). Useful for agents
      // with stripped sysDescr or to force a vendor's walks even
      // when auto-detect would skip them.
      if (Array.isArray(snmpIn.vendors)) {
        const validSet = new Set(this.snmpVendorKeys());
        const cleanVendors = Array.from(new Set(
          snmpIn.vendors
            .map(v => String(v || '').trim().toLowerCase())
            .filter(v => validSet.has(v))
        )).sort();
        if (cleanVendors.length) {
          snmpOut.vendors = cleanVendors;
        }
      }
      // Per-host mount-exclusion list. Operator-supplied paths to
      // drop from the SNMP storage extractor output — covers
      // device-specific phantoms (dd-wrt's `/opt` reporting
      // 232 GB on a 16 MB router) on top of the universal
      // pseudo-fs prefixes that the backend filters by default.
      // Editor renders one entry per line in a textarea; we
      // split + trim + dedupe + cap at 32 entries here.
      if (typeof snmpIn.exclude_mounts_text === 'string') {
        const lines = snmpIn.exclude_mounts_text
          .split(/\r?\n|,/)
          .map(s => s.trim())
          .filter(s => s.length > 0);
        const cleanExcl = Array.from(new Set(lines)).slice(0, 32);
        if (cleanExcl.length) {
          snmpOut.exclude_mounts = cleanExcl;
        }
      } else if (Array.isArray(snmpIn.exclude_mounts)) {
        const cleanExcl = Array.from(new Set(
          snmpIn.exclude_mounts
            .map(s => String(s || '').trim())
            .filter(s => s.length > 0)
        )).slice(0, 32);
        if (cleanExcl.length) {
          snmpOut.exclude_mounts = cleanExcl;
        }
      }
      // Per-host HTTP probe override. Same strip-blanks pattern as
      // ssh / ping / snmp — every key falls back to the default when
      // empty, so we only persist explicit overrides. URLs go in as
      // an array of trimmed http(s) URLs; non-http(s) entries are
      // dropped silently (mirrors backend `_clean_host_http_probe`).
      const httpIn = h.http_probe || {};
      const httpOut = {};
      if (httpIn.enabled === true) {
        httpOut.enabled = true;
      }
      // URLs source-of-truth: the textarea-bound `urls_text` string
      // (one URL per line — see the load-time hydration block above
      // for why the editor uses a virtual string field instead of
      // round-tripping the array on every keystroke). Gate on
      // `typeof === 'string'` (NOT `.length > 0`) so that an
      // operator who CLEARS the textarea (intent: "stop probing —
      // I removed every URL") actually drops the persisted URLs
      // on Save. Only fall back to the persisted `urls` array on
      // a load-then-save round-trip where the textarea was never
      // rendered (no string value at all) — that path hits the
      // legacy array shape directly without going through the
      // textarea reactive scope. The hydrate block above stamps
      // `urls_text` from the array on first render, so the typeof
      // gate works on load-then-clear-then-save flows.
      const _httpUrlSource = (typeof httpIn.urls_text === 'string')
        ? httpIn.urls_text.split(/\r?\n/).map(s => s.trim())
        : (Array.isArray(httpIn.urls) ? httpIn.urls : []);
      const cleanUrls = [];
      for (const u of _httpUrlSource) {
        const s = String(u || '').trim();
        const sl = s.toLowerCase();
        if (s && (sl.startsWith('http://') || sl.startsWith('https://'))) {
          cleanUrls.push(s);
        }
      }
      if (cleanUrls.length) {
        // Dedupe inside the SPA so the backend doesn't have to.
        httpOut.urls = Array.from(new Set(cleanUrls));
      }
      const cm = String(httpIn.content_match || '').trim();
      if (cm && cm.length <= 256) {
        httpOut.content_match = cm;
      }
      // accepted_status_codes: the input binds to the virtual `_text`
      // string (x-model), so parse THAT first into a deduped int array.
      // Blank `_text` omits the field entirely (= use the deployment
      // default range). Fall back to a legacy array / string value for
      // rows that predate the `_text` field (e.g. a raw JSON import that
      // skipped editor hydration).
      const _ascText = (typeof httpIn.accepted_status_codes_text === 'string')
        ? httpIn.accepted_status_codes_text.trim()
        : null;
      if (_ascText !== null) {
        const codes = _ascText.split(',')
          .map(c => parseInt(c, 10))
          .filter(c => Number.isFinite(c) && c >= 100 && c <= 599);
        if (codes.length) {
          httpOut.accepted_status_codes = Array.from(new Set(codes)).sort((a, b) => a - b);
        }
      } else if (Array.isArray(httpIn.accepted_status_codes)) {
        const codes = httpIn.accepted_status_codes
          .map(c => parseInt(c, 10))
          .filter(c => Number.isFinite(c) && c >= 100 && c <= 599);
        if (codes.length) {
          httpOut.accepted_status_codes = Array.from(new Set(codes)).sort((a, b) => a - b);
        }
      } else if (typeof httpIn.accepted_status_codes === 'string' && httpIn.accepted_status_codes.trim()) {
        httpOut.accepted_status_codes = httpIn.accepted_status_codes.trim();
      }
      // verify_tls: explicit boolean only when the operator unticked
      // (defaults to true at the backend). Persisting `true`
      // explicitly keeps the JSON tight without sacrificing the
      // round-trip — a missing field reads as default-true downstream.
      if (httpIn.verify_tls === false) {
        httpOut.verify_tls = false;
      }
      // host-level enable gates every per-provider enable.
      // A disabled host cannot have any provider enabled. Strip
      // each per-provider `enabled` flag here so reload comes back
      // consistent (no stale `ssh.enabled: true` on a row whose main
      // checkbox is off). Backend `_clean_host_*` validators mirror
      // this defence-in-depth contract — see _save_hosts_config.
      if (h.enabled === false) {
        delete sshOut.enabled;
        delete pingOut.enabled;
        delete snmpOut.enabled;
        delete httpOut.enabled;
      }
      // The stored host this row came from. The server uses it to keep
      // what isn't edited here (apps, port-scan override, saved
      // passwords), including across a rename.
      const origId = h._origId || h._copyOf || '';
      const own = {};
      if (origId) {
        own.orig_id = origId;
      }
      if (!origId || h._fromFile) {
        for (const k of ['services', 'port_scan', 'ip']) {
          if (h[k]) {
            own[k] = h[k];
          }
        }
      }
      if (h._portScanEdited) {
        own.port_scan = h.port_scan || {};
      }
      return {
        ...own,
        id: (h.id || '').trim(),
        // Empty label is INTENTIONAL — `hostDisplayName(h)` falls
        // back to `assetForHost(h).name`. Don't auto-fill
        // with id here, because that would PIN the id forever and
        // the operator's intent to "use the asset's name" would be
        // silently dropped on every save.
        // Trimmed, and runs of spaces collapsed ("Aqara  Hub" → "Aqara Hub").
        label: (h.label || '').trim().replace(/\s+/g, ' '),
        custom_number: num,
        ne_url: (h.ne_url || '').trim(),
        beszel_name: (h.beszel_name || '').trim(),
        pulse_name: (h.pulse_name || '').trim(),
        webmin_name: (h.webmin_name || '').trim(),
        // SNMP target alias. Empty means "no SNMP for this
        // host". Backend's _clean_host_snmp validates the override
        // dict; bare snmp_name flows through as a string.
        snmp_name: (h.snmp_name || '').trim(),
        snmp: snmpOut,
        url: (h.url || '').trim(),
        icon: (h.icon || '').trim(),
        // Dedicated probe target — hostname OR IP. Used as the
        // default by port-scan / ping / SNMP / SSH when no
        // provider-specific override is set. Independent of any
        // provider so disabling SNMP / ping / SSH never leaves the
        // other probes without a target. Backend caps at 64 chars.
        address: (h.address || '').trim(),
        ssh: sshOut,
        ping: pingOut,
        http_probe: httpOut,
        enabled: h.enabled !== false,
      };
    });
    // Derive webmin_aliases from each row's webmin_url. Single
    // source of truth in the editor — operator types the URL on
    // the row, we sync it into settings.webmin_aliases on save.
    const webminAliases = {};
    for (const h of (this.hostsConfig || [])) {
      const id = (h.id || '').trim();
      const url = (h.webmin_url || '').trim().replace(/\/$/, '');
      if (id && url) {
        webminAliases[id] = url;
      }
    }
    this.hostsConfigSaving = true;
    // What is being sent: anything that differs from this once the answer
    // arrives was typed while the save was running.
    const sent = this._hostsConfigSnapshot();
    const sentIds = new Map((this.hostsConfig || []).map(h => [h._uid, (h.id || '').trim()]));
    try {
      const r = await fetch('/api/hosts/config', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({hosts: clean}),
      });
      if (!r.ok) {
        const j = await r.json().catch(() => ({}));
        throw new Error(this.fmtApiError(j, r.status));
      }
      const d = await r.json();
      const editedMeanwhile = this._hostsConfigSnapshot() !== sent;
      // Capture the previous id→_uid map BEFORE replacing the
      // array. Server-side rows don't carry `_uid` (it's a
      // client-only key), so a naive replace would strip every
      // row's stable identity → `hostsConfigExpanded` keys go
      // stale → chevron clicks early-exit at `!row._uid` →
      // operator can't expand any row. Preserving the existing
      // uids by id keeps the expansion state alive across saves.
      // The same fix protects fresh `+Add` rows (their _uid was
      // minted in `addHostRow`) from being clobbered the moment
      // the operator hits Save.
      const oldUidById = {};
      // The row whose number was changed (or that was added) — the save
      // re-sorts the list and then follows it there, rather than leaving
      // the operator on a page it has just left.
      let followUid = null;
      for (const r of (this.hostsConfig || [])) {
        if (r && r.id && r._uid) {
          oldUidById[r.id] = r._uid;
          if (r._cnDirty || r._new) {
            followUid = r._uid;
          }
        }
      }
      // Hydrate the server's PLAIN rows, then hand the finished array to
      // Alpine once — patching rows after assigning them fired a change
      // notification per field write (same fix as loadHostsConfig).
      const savedRows = d.hosts || [];
      // Re-stamp each row with its webmin_url (the hosts_config
      // endpoint doesn't know about aliases, so the field is
      // load-bearing for the editor UI only) AND its _uid (re-use
      // the previous one when the id matches; mint fresh otherwise).
      for (const row of savedRows) {
        row.webmin_url = webminAliases[row.id] || '';
        this._hydrateHostsConfigRow(row);
        row._uid = oldUidById[row.id] || this._mintRowUid();
        row._origId = row.id;
      }
      if (editedMeanwhile) {
        // Keep the rows as they are on screen; only note which of them
        // are stored now. The list stays marked as unsaved.
        for (const row of (this.hostsConfig || [])) {
          const storedAs = row && sentIds.get(row._uid);
          if (storedAs) {
            row._origId = storedAs;
            row._fromFile = false;
            row._portScanEdited = false;
          }
        }
      } else {
        this.hostsConfig = this._keepUnchangedRows(savedRows);
      }
      // Invalidate the filtered-list cache: the
      // cache key is `filter + length + order.length`, which DOESN'T
      // change when the array elements are replaced via `=`. Without
      // the explicit reset, `pagedHostsConfig()` keeps returning the
      // pre-save `{row, idx}` objects whose `row` references point
      // at the OLD array's elements — bindings like the SSH icon's
      // `row.ssh && row.ssh.enabled` read STALE state until a hard
      // refresh rebuilds the cache. Mutate the cache field in place
      // (don't reassign — Alpine's reactivity tracks the existing
      // proxy slot) so the next `filteredHostsConfig()` call sees
      // the empty key and rebuilds against the fresh array.
      this._filteredHostsConfigCache.key = '';
      this._filteredHostsConfigCache.value = null;
      this.rebuildHostsConfigOrder();
      if (!editedMeanwhile) {
        this._revealHostsConfigRow(followUid);
      }
      // Persist the derived webmin_aliases in settings so the probe
      // pipeline can read it next gather — ONLY when they changed. This
      // POST used to run on every Save: a second full settings write
      // inside the Save spinner, server-side cache resets, and a
      // settings reload in every other open tab, for a map that almost
      // never changes.
      // Without the settings the rows' addresses were never filled in, so
      // what was collected here would erase the stored ones.
      let webminError = '';
      if (!this.settingsLoaded && Object.keys(webminAliases).length) {
        webminError = this.t('admin_hosts.webmin_settings_not_loaded');
      } else if (this.settingsLoaded && !this._sameWebminAliases(webminAliases, this.settings.webmin_aliases)) {
        try {
          const w = await fetch('/api/settings', {
            method: 'POST',
            headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({webmin_aliases: webminAliases}),
          });
          if (!w.ok) {
            throw new Error(await this.fmtResponseError(w));
          }
          this.settings.webmin_aliases = webminAliases;
        } catch (err) {
          webminError = err.message;
        }
      }
      if (webminError) {
        // The hosts are stored, their Webmin addresses are not. Staying
        // unsaved keeps Save available for another try.
        this.hostsConfigDirty = true;
        this.showToast(this.t('admin_hosts.webmin_save_failed', {error: webminError}), 'error');
      } else if (editedMeanwhile) {
        this._hostsConfigBaseline = sent;
        this.hostsConfigDirty = true;
        this.showToast(this.t('admin_hosts.saved_edits_pending', {count: d.count}), 'info');
      } else {
        this.hostsConfigDirty = false;
        // Re-capture baseline AFTER the save's post-processing
        // (per-row uid reseeding + sub-field normalisation) so a
        // subsequent mutation diffs against the just-saved shape —
        // not the previous-pre-save baseline.
        this._captureHostsConfigBaseline();
        this.showToast(this.t('admin_hosts.saved_n', {count: d.count}), 'success');
      }
      // Refresh the Hosts tab data unconditionally — was previously
      // gated on ``this.view === 'hosts'`` so an Admin → Hosts save
      // followed by switching to the Hosts page rendered with a
      // STALE `this.hosts` (e.g. ping_enabled flipped to true in the
      // DB but `hostHasAgent(h)` still saw the pre-save snapshot, so
      // "Hide hosts without agents" hid the row until the next 15s
      // polling tick reconciled). The fetch is cheap; running it
      // regardless of current view keeps the per-host provider /
      // ping_enabled state consistent across the whole SPA. NOT forced:
      // the save route already dropped the backend's provider-state
      // caches (`invalidate_host_provider_cache` +
      // `_invalidate_provider_state_cache` in api_hosts_config_set, and
      // api_set_settings when the aliases changed), so a plain refresh
      // already sees the new config. `force=true` additionally made the
      // server re-probe every provider hub after every single Save.
      this.loadHosts();
    } catch (e) {
      this.showToast(this.t('admin_hosts.save_failed', {error: e.message}), 'error');
    } finally {
      this.hostsConfigSaving = false;
    }
  },
  // The saved rows, with each one that says the same as the row on screen
  // replaced by that row. A new object makes the page redraw everything the
  // row shows, and after a save nearly every row is unchanged.
  _keepUnchangedRows(savedRows) {
    // What a row says, whatever the order of its keys. Nothing entered and
    // "not there" are the same thing.
    const plain = (v) => {
      if (Array.isArray(v)) {
        return v.length ? v.map(plain) : undefined;
      }
      if (v && typeof v === 'object') {
        const pairs = Object.keys(v).filter(k => k.charAt(0) !== '_').sort()
          .map(k => [k, plain(v[k])]).filter(p => p[1] !== undefined);
        return pairs.length ? pairs : undefined;
      }
      return v === null || v === '' ? undefined : v;
    };
    const says = row => JSON.stringify(plain(row));
    const raw = row => ((typeof Alpine !== 'undefined' && typeof Alpine.raw === 'function')
      ? Alpine.raw(row) : row);
    const shown = new Map((this.hostsConfig || []).filter(Boolean).map(row => [row._uid, row]));
    return savedRows.map((saved) => {
      const row = shown.get(saved._uid);
      if (!row || says(raw(row)) !== says(saved)) {
        return saved;
      }
      // Stored now: drop the notes about how the row got here.
      for (const k of Object.keys(raw(row))) {
        if (k.charAt(0) === '_' && !(k in saved)) {
          delete row[k];
        }
      }
      row._origId = saved._origId;
      return raw(row);
    });
  },
  // Count of curated hosts whose CONFIG maps them to a given
  // provider, regardless of whether the latest probe returned data.
  // Used by `hostsProviderState` as the visibility gate so the chip
  // surfaces an outage (red ✗) even when every probe is currently
  // failing — but stays hidden when no curated row has been
  // configured for the provider at all. Mapping predicates mirror
  // `providerStates(h)` exactly so the toolbar chip and the per-row
  // chip share one source of truth for "is this host configured
  // for provider X".
  //
  // Memoize state — bumped by `_bumpHostsConfiguredVersion()`. Cache
  // is a Map keyed by provider name; entries carry the version they
  // were computed against + the list length so a fleet that grows
  // / shrinks invalidates cleanly even without a manual bump.
  _hostsConfiguredVersion: 0,
  _hostsConfiguredCache: null,
  _hostsConfiguredForProvider(name) {
    // Memoized — toolbar chip strip calls this for EVERY provider
    // (~8) on every Alpine reactive tick. Pre-memo each call walked
    // `this.hosts` (200+ on big fleets) with a filter, so a single
    // reactive change to anything triggered ~1600+ array iterations
    // per second. Cache invalidates via `_hostsConfiguredVersion`
    // counter (bumped by `loadHosts` reconcile + `refreshHostRow`
    // updates) — reading the counter at the top registers an Alpine
    // dependency so the function re-fires when the counter changes,
    // and the cache lookup returns the previous value without
    // re-walking `this.hosts`.
    const ver = this._hostsConfiguredVersion | 0;
    const list = this.hosts || [];
    const len = list.length;
    if (!this._hostsConfiguredCache) {
      this._hostsConfiguredCache = new Map();
    }
    const cached = this._hostsConfiguredCache.get(name);
    if (cached && cached.ver === ver && cached.len === len) {
      return cached.value;
    }
    const trim = (v) => (v && String(v).trim()) || '';
    let value = 0;
    if (name === 'beszel') {
      value = list.filter(h => trim(h.beszel_name)).length;
    } else if (name === 'pulse') {
      value = list.filter(h => trim(h.pulse_name)).length;
    } else if (name === 'node_exporter') {
      value = list.filter(h => trim(h.ne_url)).length;
    } else if (name === 'webmin') {
      value = list.filter(h => trim(h.webmin_name)).length;
    } else if (name === 'ping') {
      value = list.filter(h => h.ping_enabled === true).length;
    } else if (name === 'snmp') {
      value = list.filter(h => h.snmp_enabled === true
        && (trim(h.snmp_name) || trim(h.address))).length;
    } else if (name === 'http_probe') {
      // Mirrors `providerStates(h)`'s http_probe gate exactly so the
      // toolbar chip's configured-count matches the per-row chip
      // visibility. `http_probe_has_targets` is the backend-stamped
      // boolean that resolves the same URL chain the sampler uses
      // (http_probe.urls → row.url → row.services[].url).
      value = list.filter(h => h.http_probe_enabled === true
        && h.http_probe_has_targets).length;
    }
    this._hostsConfiguredCache.set(name, {ver, len, value});
    return value;
  },
  /** Bump the `_hostsConfiguredForProvider` cache key. Called from
   *  `loadHosts` after the in-place reconcile lands, from
   *  `refreshHostRow` after a single row updates, and from any
   *  per-host SSE handler that mutates a provider-relevant field.
   *  Cheap (single integer increment) — Alpine's reactivity tracker
   *  registers it as a dep when the cached helper reads it at the
   *  top, so the next read of `_hostsConfiguredForProvider(p)`
   *  recomputes against the fresh data.
   */
  _bumpHostsConfiguredVersion() {
    this._hostsConfiguredVersion = (this._hostsConfiguredVersion | 0) + 1;
  },
  /** Per-row Test button handler — fires POST /api/hosts/{id}/http-probe/test
   * and stamps the result into `httpProbeRowTestResult[host.id]` for
   * inline display. Busy flag prevents double-firing. Failure path
   * surfaces the error via the result cache so the operator sees
   * what went wrong without needing to open the console.
   */
  async testHostHttpProbe(h) {
    if (!h || !h.id || this.httpProbeRowTestBusy[h.id]) {
      return;
    }
    this.httpProbeRowTestBusy[h.id] = true;
    this.httpProbeRowTestResult[h.id] = {pending: true, results: [], error: null};
    try {
      // Build the override body from whatever http_probe config THIS row
      // actually carries. Only fields PRESENT in `hp` are sent — the
      // backend uses the SAVED config for any field we omit. This matters
      // because the host-drawer row (the usual Test caller) exposes only
      // `http_probe_enabled` + `http_probe_urls`, NOT the full config
      // object — so `hp` is empty there and we must send nothing for
      // codes / verify_tls / content_match, letting the backend apply the
      // saved [codes] + verify flag. Sending derived defaults (e.g.
      // `verify_tls: hp.verify_tls !== false` → true when undefined, or
      // `accepted_status_codes: ''` → empty → default range) would CLOBBER
      // the correct saved values and was why a saved `404` / unchecked
      // verify still failed the Test. The admin-editor row (with the
      // `_text` virtual fields) sends its current edits as before.
      const hp = h.http_probe || {};
      const testBody = {};
      const formUrls = (typeof hp.urls_text === 'string')
        ? hp.urls_text.split(/\r?\n/).map((s) => s.trim()).filter(Boolean)
        : (Array.isArray(hp.urls) ? hp.urls : []);
      // ONLY override urls when the row's http_probe.urls field is
      // non-empty. A blank list means the URLs come from the host's
      // url / services[].url fallback chain — sending [] would make the
      // backend report "no URLs" instead of resolving that chain.
      if (formUrls.length) {
        testBody.urls = formUrls;
      }
      if (typeof hp.accepted_status_codes_text === 'string') {
        testBody.accepted_status_codes = hp.accepted_status_codes_text.trim();
      } else if (Array.isArray(hp.accepted_status_codes)) {
        testBody.accepted_status_codes = hp.accepted_status_codes.join(',');
      }
      if (typeof hp.content_match === 'string') {
        testBody.content_match = hp.content_match;
      }
      if (typeof hp.verify_tls === 'boolean') {
        testBody.verify_tls = hp.verify_tls;
      }
      const resp = await fetch('/api/hosts/' + encodeURIComponent(h.id) + '/http-probe/test', {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(testBody),
      });
      const j = await resp.json().catch(() => ({}));
      this.httpProbeRowTestResult[h.id] = {
        pending: false,
        results: Array.isArray(j && j.results) ? j.results : [],
        elapsed_ms: (j && j.elapsed_ms) || 0,
        error: (j && j.error) || (!resp.ok ? ('HTTP ' + resp.status) : null),
      };
    } catch (e) {
      this.httpProbeRowTestResult[h.id] = {
        pending: false,
        results: [],
        error: String(e && e.message || e),
      };
    } finally {
      this.httpProbeRowTestBusy[h.id] = false;
    }
  },
};

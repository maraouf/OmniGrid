// noinspection JSUnusedGlobalSymbols
// SPA phone layout: the one-row header, the bottom tab bar and the folded-away
// list options. Used below 640px, where style.css swaps `.phone-only` in and
// `.desk-only` out. A wider screen never reads the state here.

// Which field each list page filters by. The phone header has one search box
// for all of them, so a page needs no search row of its own.
const SEARCH_FIELD = {stacks: 'search', services: 'search', nodes: 'search', hosts: 'hostsSearch', apps: 'appsSearchQuery'};

export default {
  phoneSearchOpen: false,
  // The controls behind the header row's "options" button (sort, group,
  // expand, export …) of the list on screen.
  phoneToolsOpen: false,
  // Row checkboxes are hidden until asked for; a phone row has no room to
  // spare for a control that is used now and then.
  phoneSelecting: false,

  // Name of the page on screen, shown where a wide screen shows the app name.
  pageTitle() {
    return this.t('nav.' + this.view);
  },

  // The number on a menu entry: pending updates on Stacks (amber), things that
  // are down on the others (red). `null` when there is nothing to report.
  navBadge(view) {
    const count = {
      stacks: () => this.counts.update,
      services: () => this.counts.offline,
      hosts: () => this.hostsDownCount(),
      apps: () => this.appsDownCount(),
    }[view]?.() || 0;
    if (!count) {
      return null;
    }
    const title = {
      stacks: () => this.t('nav.stacks_updates_title', {count}),
      services: () => this.t('nav.offline_title', {count}),
      hosts: () => this.t('nav.hosts_down_title', {count}),
      apps: () => this.appsDownTitle(),
    }[view]();
    return {count, title, cls: view === 'stacks' ? 'nav-update-badge' : 'nav-offline-badge'};
  },

  hasPageSearch() {
    return this.view === 'history' || !!SEARCH_FIELD[this.view];
  },
  get pageSearch() {
    return this.view === 'history' ? this.historyFilters.q : (this[SEARCH_FIELD[this.view]] || '');
  },
  set pageSearch(text) {
    if (this.view === 'history') {
      this.historyApplyFilter(() => {
        this.historyFilters.q = text;
      });
    } else if (SEARCH_FIELD[this.view]) {
      this[SEARCH_FIELD[this.view]] = text;
    }
  },
  openPhoneSearch() {
    this.phoneSearchOpen = true;
    // Shown and focused inside the tap itself: iOS opens the keyboard for
    // nothing later than that.
    const field = this.$refs.phoneSearch;
    field.closest('.phone-search').style.display = '';
    field.focus();
  },
  closePhoneSearch() {
    this.phoneSearchOpen = false;
    this.pageSearch = '';
  },

  togglePhoneSelecting() {
    this.phoneSelecting = !this.phoneSelecting;
    if (!this.phoneSelecting) {
      this.selected = [];
      this.clearHostSelection();
    }
  },

  // One button for "expand all" and "collapse all": collapse while anything on
  // this page is open, else expand.
  fleetExpanded() {
    const isNode = key => String(key).startsWith('node:');
    return this.expanded.some(key => isNode(key) === (this.view === 'nodes'));
  },
  toggleFleetExpanded() {
    const what = this.view === 'nodes' ? 'Nodes' : 'Stacks';
    this[(this.fleetExpanded() ? 'collapseAll' : 'expandAll') + what]();
  },
};

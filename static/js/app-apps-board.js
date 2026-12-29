// noinspection FunctionContainsLoopsJS,OverlyComplexFunctionJS,ConstantOnRightSideOfComparisonJS,NestedFunctionCallJS,AnonymousFunctionJS
// noinspection ChainedFunctionCallJS,ConditionalExpressionJS,MagicNumberJS,JSMagicNumber,FunctionWithMultipleReturnPointsJS
// noinspection JSUnusedGlobalSymbols,JSVariableNamingConventionJS,FunctionNamingConventionJS
// noinspection JSUnresolvedReference,JSUnresolvedFunction,JSUnresolvedVariable,JSPotentiallyInvalidUsageOfThis,JSValidateTypes
/* jshint esversion: 11, browser: true, devel: true, strict: implied, curly: false, laxbreak: true, eqeqeq: false, -W069 */
// Arranging a board: card sizes, the size picker and the drag handles, the
// settings panel, and the panel that adds apps, widgets and links.
//
// A size is a width and a height. `half`, `normal`, `double`, `xlarge`, `short`
// and `tall` are the names saved boards already use, so they are kept as they
// are; `full`, `slim` and `xtall` came later. How many columns each width takes
// is decided by the board's own width (`.apps-section-grid` in style.css), and
// SPANS below repeats that table for the drag handles.
export const CARD_WIDTHS = ['half', 'normal', 'double', 'xlarge', 'full'];
export const CARD_HEIGHTS = ['slim', 'short', 'tall', 'xtall'];

const SPANS = {
  2: [1, 2, 2, 2, 2],
  4: [1, 2, 2, 4, 4],
  6: [1, 2, 3, 3, 6],
  8: [1, 2, 3, 4, 8],
  12: [1, 2, 3, 4, 12],
  16: [1, 2, 3, 4, 16],
};
const ROWS = [1, 2, 4, 6];
const TALL = ROWS[CARD_HEIGHTS.indexOf('tall')];
// How far a card may stretch to close a gap: past that the gap looks better.
const MAX_WIDER = 2;
const MAX_TALLER = 3;

// Where each card of a section goes: `cards` are {w, h} in columns and rows.
// The first free place in reading order, as `grid-auto-flow: row dense` does it,
// then the gaps are closed: a card grows down to the end of its line of cards,
// or sideways up to the next card or the edge of the board. What is left at the
// end of the last line stays empty.
export function arrangeCards(cards, cols) {
  const taken = [];
  const free = (row, col, w, h) => {
    for (let r = row; r < row + h; r++) {
      for (let c = col; c < col + w; c++) {
        if (c >= cols || (taken[r] && taken[r][c])) {
          return false;
        }
      }
    }
    return true;
  };
  const take = (row, col, w, h) => {
    for (let r = row; r < row + h; r++) {
      taken[r] = taken[r] || [];
      for (let c = col; c < col + w; c++) {
        taken[r][c] = true;
      }
    }
  };
  const placed = cards.map(({w, h}) => {
    const wide = Math.min(w, cols);
    let at = 0;
    while (!free(Math.floor(at / cols), at % cols, wide, h)) {
      at++;
    }
    const p = {row: Math.floor(at / cols), col: at % cols, w: wide, h};
    take(p.row, p.col, p.w, p.h);
    return p;
  });

  const bottom = Math.max(0, ...placed.map((p) => p.row + p.h));
  // The first row at or below `row` that no card reaches across.
  const lineEnd = (row) => {
    let r = row;
    while (placed.some((p) => p.row < r && p.row + p.h > r)) {
      r++;
    }
    return r;
  };
  const ends = placed.map((p) => lineEnd(p.row + p.h));
  const growDown = (p, i) => {
    let h = p.h;
    while (p.row + h < ends[i] && free(p.row + h, p.col, p.w, 1)) {
      h++;
    }
    if (h > p.h && h <= cards[i].h * MAX_TALLER) {
      take(p.row, p.col, p.w, h);
      p.h = h;
    }
  };
  const growWide = (p, i) => {
    let w = p.w;
    while (p.col + w < cols && free(p.row, p.col + w, 1, p.h)) {
      w++;
    }
    const lastLine = p.col + w === cols && ends[i] === bottom;
    if (w > p.w && !lastLine && w <= cards[i].w * MAX_WIDER) {
      take(p.row, p.col, w, p.h);
      p.w = w;
    }
  };
  placed.forEach(growDown);
  placed.forEach(growWide);
  placed.forEach(growDown);
  return placed;
}

function _columnsOf(grid) {
  return getComputedStyle(grid).gridTemplateColumns.split(' ').filter(Boolean).length;
}

// The index whose size is nearest to `wanted`. Equal sizes keep `current`.
export function nearestSize(sizes, wanted, current) {
  let best = current;
  sizes.forEach((s, i) => {
    if (Math.abs(s - wanted) < Math.abs(sizes[best] - wanted) - 0.5) {
      best = i;
    }
  });
  return best;
}

export default {
  _appsBoardCols: 0,        // how many columns the board has right now
  _appsShownRows: {},       // {uid: rows} a card takes, once gaps are closed
  appsSettingsUid: '',      // the card whose settings are open
  appsSettingsAtStart: false, // its panel is on the left, the card on the right
  appsSizeHover: null,      // {w, h} under the pointer in the size picker
  appsAddTo: '',            // the section the add panel puts things in
  appsAddTab: 'apps',       // 'apps' | 'widgets' | 'link'
  appsAddQuery: '',

  appsCardWidths: () => CARD_WIDTHS,
  appsCardHeights: () => CARD_HEIGHTS,

  appsCardSize(item) {
    const size = item && item.opts && item.opts.size;
    return CARD_WIDTHS.includes(size) ? size : 'normal';
  },
  appsCardHeight(item) {
    const h = item && item.opts && item.opts.height;
    return CARD_HEIGHTS.includes(h) ? h : 'short';
  },
  appsCardSizeClass(item) {
    return 'apps-card--size-' + this.appsCardSize(item) + ' apps-card--height-' + this.appsCardHeight(item);
  },
  // Only a tall card has room for bars, lists and a row per host.
  appsCardHasDetail(item) {
    return !!item && (this._appsShownRows[item.uid] || ROWS[CARD_HEIGHTS.indexOf(this.appsCardHeight(item))]) >= TALL;
  },

  // The stylesheet decides the columns from the board's width; follow it.
  appsWatchGrid(grid) {
    new ResizeObserver(() => {
      const cols = Number(getComputedStyle(grid).getPropertyValue('--cols'));
      if (cols && cols !== this._appsBoardCols) {
        this._appsBoardCols = cols;
      }
    }).observe(grid);
  },
  // Close the gaps in one section. While editing, every card has the size that
  // was chosen for it, so the handles and the picker show what they change.
  appsPlaceCards(grid, items) {
    const spans = SPANS[this._appsBoardCols];
    const places = !spans || this.appsCustomEditMode ? [] : arrangeCards(items.map((it) => ({
      w: spans[CARD_WIDTHS.indexOf(this.appsCardSize(it))],
      h: ROWS[CARD_HEIGHTS.indexOf(this.appsCardHeight(it))],
    })), this._appsBoardCols);
    const at = new Map(items.map((it, i) => [it.uid, places[i]]));
    this.$nextTick(() => {
      grid.querySelectorAll('.apps-custom-cell').forEach((cell) => {
        const p = at.get(cell.dataset.appsTileUid);
        cell.style.gridArea = p ? `${p.row + 1} / ${p.col + 1} / span ${p.h} / span ${p.w}` : '';
      });
      at.forEach((p, uid) => {
        const rows = p ? p.h : 0;
        if ((this._appsShownRows[uid] || 0) !== rows) {
          this._appsShownRows[uid] = rows;
        }
      });
    });
  },
  appsCardSizeLabel(w, h) {
    return this.t('apps.custom.settings.size_' + w) + ' · ' + this.t('apps.custom.settings.height_' + h);
  },

  // Set width and height of one card. `keep` leaves saving to the caller.
  setAppsCardSize(uid, w, h, keep) {
    const it = this._findAppsItemByUid(uid);
    if (!it) {
      return;
    }
    const opts = Object.assign({}, it.opts);
    opts.size = CARD_WIDTHS.includes(w) ? w : this.appsCardSize(it);
    opts.height = CARD_HEIGHTS.includes(h) ? h : this.appsCardHeight(it);
    if (it.opts && it.opts.size === opts.size && it.opts.height === opts.height) {
      return;
    }
    it.opts = opts;
    if (!keep) {
      this._persistAppsCustomLayout();
    }
  },

  // Is this cell of the size picker inside the size shown (or pointed at)?
  appsSizeCellOn(item, wi, hi) {
    const at = this.appsSizeHover || {w: this.appsCardSize(item), h: this.appsCardHeight(item)};
    return wi <= CARD_WIDTHS.indexOf(at.w) && hi <= CARD_HEIGHTS.indexOf(at.h);
  },
  appsSizeShown(item) {
    const at = this.appsSizeHover || {w: this.appsCardSize(item), h: this.appsCardHeight(item)};
    return this.appsCardSizeLabel(at.w, at.h);
  },

  // Steps of width and height, from arrow keys. True when the size changed.
  appsStepCardSize(uid, dw, dh) {
    const it = this._findAppsItemByUid(uid);
    if (!it) {
      return false;
    }
    const w = CARD_WIDTHS[CARD_WIDTHS.indexOf(this.appsCardSize(it)) + dw];
    const h = CARD_HEIGHTS[CARD_HEIGHTS.indexOf(this.appsCardHeight(it)) + dh];
    if (!w || !h) {
      return false;
    }
    this.setAppsCardSize(uid, w, h);
    return true;
  },
  _appsArrowStep(ev) {
    const sideways = document.documentElement.dir === 'rtl' ? -1 : 1;
    return {
      ArrowRight: [sideways, 0], ArrowLeft: [-sideways, 0], ArrowDown: [0, 1], ArrowUp: [0, -1],
    }[ev.key] || null;
  },
  // Arrow keys in the size picker move the choice and the focus with it.
  appsSizePickerKey(ev, uid) {
    const step = this._appsArrowStep(ev);
    if (!step) {
      return;
    }
    ev.preventDefault();
    this.appsSizeHover = null;
    if (this.appsStepCardSize(uid, step[0], step[1])) {
      const it = this._findAppsItemByUid(uid);
      const at = CARD_HEIGHTS.indexOf(this.appsCardHeight(it)) * CARD_WIDTHS.length + CARD_WIDTHS.indexOf(this.appsCardSize(it));
      ev.currentTarget.querySelectorAll('[role="radio"]')[at].focus();
    }
  },

  // Drag an edge or the corner. The card follows the pointer from size to size,
  // measured on the board itself, and is saved once, on release.
  appsResizeStart(ev, uid, axes) {
    const cell = ev.target.closest('.apps-custom-cell');
    const grid = cell && cell.closest('.apps-section-grid');
    const it = this._findAppsItemByUid(uid);
    if (!grid || !it) {
      return;
    }
    this._appsResizing = true;
    const css = getComputedStyle(grid);
    const gap = parseFloat(css.columnGap) || 0;
    const cols = _columnsOf(grid);
    const colW = (grid.clientWidth - gap * (cols - 1)) / cols;
    const rowH = parseFloat(css.gridAutoRows) || cell.offsetHeight;
    const px = (n, unit) => n * unit + (n - 1) * gap;
    const widths = (SPANS[cols] || SPANS[12]).map((n) => px(n, colW));
    const heights = ROWS.map((n) => px(n, rowH));
    const from = {x: ev.clientX, y: ev.clientY, w: cell.offsetWidth, h: cell.offsetHeight};
    const sideways = css.direction === 'rtl' ? -1 : 1;
    const before = this.appsCardSizeClass(it);
    const move = (e) => {
      const wi = CARD_WIDTHS.indexOf(this.appsCardSize(it));
      const hi = CARD_HEIGHTS.indexOf(this.appsCardHeight(it));
      const w = axes.includes('x') ? nearestSize(widths, from.w + (e.clientX - from.x) * sideways, wi) : wi;
      const h = axes.includes('y') ? nearestSize(heights, from.h + e.clientY - from.y, hi) : hi;
      this.setAppsCardSize(uid, CARD_WIDTHS[w], CARD_HEIGHTS[h], true);
    };
    const end = () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', end);
      window.removeEventListener('pointercancel', end);
      if (this.appsCardSizeClass(it) !== before) {
        this._persistAppsCustomLayout();
      }
      // A late dragstart from the same gesture must still find the flag set.
      setTimeout(() => {
        this._appsResizing = false;
      }, 0);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', end);
    window.addEventListener('pointercancel', end);
  },

  // ----- Settings of one card --------------------------------------------
  openAppsCardSettings(uid) {
    this.appsAddTo = '';
    this.appsSizeHover = null;
    // The card stays in sight: scrolled to, and the panel on its other side.
    const cell = document.querySelector('[data-apps-tile-uid="' + uid + '"]');
    if (cell) {
      const box = cell.getBoundingClientRect();
      const right = box.left + box.width / 2 > window.innerWidth / 2;
      this.appsSettingsAtStart = right !== (document.documentElement.dir === 'rtl');
      cell.scrollIntoView({block: 'nearest'});
    }
    this.appsSettingsUid = uid;
  },
  closeAppsCardSettings() {
    const uid = this.appsSettingsUid;
    this.appsSettingsUid = '';
    this.$nextTick(() => document.querySelector('[data-apps-tile-uid="' + uid + '"]')?.focus());
  },
  // [item], or [] once the card is gone, so the panel closes with it.
  appsSettingsItem() {
    if (!this.appsSettingsUid) {
      return [];
    }
    for (const sec of this.appsCustomSections()) {
      const item = sec.items.find((i) => i.uid === this.appsSettingsUid);
      if (item) {
        return [item];
      }
    }
    return [];
  },
  appsItemName(item) {
    if (!item) {
      return '';
    }
    if (item.kind === 'widget') {
      return this.appsWidgetLabel(item.widget);
    }
    return item.kind === 'app' ? (item.app && item.app.name) || '' : item.name || this.appsBookmarkHost(item.url);
  },

  _appsSectionOf(uid) {
    this._hydrateAppsCustomLayout();
    return this.appsCustomLayout.sections.find((s) => (s.items || []).some((i) => i && i.uid === uid)) || null;
  },
  appsItemSectionId(uid) {
    return (this._appsSectionOf(uid) || {}).id || '';
  },
  moveAppsItemTo(uid, sectionId) {
    const from = this._appsSectionOf(uid);
    const to = this._findAppsSection(sectionId);
    if (!from || !to || from === to) {
      return;
    }
    const [it] = from.items.splice(from.items.findIndex((i) => i.uid === uid), 1);
    to.items.push(it);
    to.collapsed = false;
    this._persistAppsCustomLayout();
  },
  // Take one card off the board. The app itself is untouched.
  removeAppsCard(uid) {
    const sec = this._appsSectionOf(uid);
    if (!sec) {
      return;
    }
    if (this.appsSettingsUid === uid) {
      this.appsSettingsUid = '';
    }
    this.removeAppsItem(sec.id, uid);
  },

  // ----- Adding -----------------------------------------------------------
  openAppsAdd(sectionId) {
    this.appsSettingsUid = '';
    this.appsAddQuery = '';
    this.appsAddTo = sectionId;
  },
  closeAppsAdd() {
    this.appsAddTo = '';
    this.appsBookmarkName = '';
    this.appsBookmarkUrl = '';
    this.appsBookmarkIcon = '';
  },
  appsAddSectionName() {
    const sec = this._findAppsSection(this.appsAddTo);
    return (sec && sec.name) || this.t('apps.custom.new_section_name');
  },
  // Every app, those already on the board last.
  appsAddChoices() {
    const q = this.appsAddQuery.trim().toLowerCase();
    const placed = this._appsPlacedRefs();
    const known = (a) => a.name + ' ' + ((a.catalog && a.catalog.description) || '');
    return (this.appsList || [])
      .filter((a) => !q || known(a).toLowerCase().includes(q))
      .sort((a, b) => Number(placed.has(a.group_id)) - Number(placed.has(b.group_id)));
  },
  _appsPlacedRefs() {
    this._hydrateAppsCustomLayout();
    const refs = this.appsCustomLayout.sections
      .flatMap((s) => s.items || [])
      .filter((i) => i && i.kind === 'app')
      .map((i) => i.ref);
    return new Set(refs);
  },
  appsIsPlaced(groupId) {
    return this._appsPlacedRefs().has(groupId);
  },
  // Go to what was just added and mark it for a moment. It lands at the end of
  // the board or of its section, often out of sight, which looked as if the
  // button had done nothing. `focus` names a field in it to type in at once.
  _appsShowNew(selector, focus) {
    this.$nextTick(() => requestAnimationFrame(() => {
      const el = document.querySelector(selector);
      if (!el) {
        return;
      }
      const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      el.scrollIntoView({behavior: still ? 'auto' : 'smooth', block: focus ? 'center' : 'nearest'});
      el.classList.add('is-new');
      setTimeout(() => el.classList.remove('is-new'), 1600);
      const field = focus && el.querySelector(focus);
      if (field) {
        field.focus({preventScroll: true});
        field.select();
      }
    }));
  },
  addAppsApp(sectionId, groupId) {
    const sec = this._findAppsSection(sectionId);
    if (!sec || !groupId) {
      return;
    }
    const uid = this._newId('it-');
    sec.items.push({uid, kind: 'app', ref: String(groupId), opts: {}});
    sec.collapsed = false;
    this._persistAppsCustomLayout();
    this.showToast(this.t('apps.custom.added'));
    this._appsShowNew('[data-apps-tile-uid="' + uid + '"]');
  },
  // The first thing on an empty board: a section, ready to be filled.
  appsStartBoard() {
    this.appsCustomEditMode = true;
    if (!this.appsCustomSections().length) {
      this.addAppsSection();
    }
    this.openAppsAdd(this.appsCustomLayout.sections[0].id);
  },
  appsBoardIsEmpty() {
    this._hydrateAppsCustomLayout();
    return !this.appsCustomLayout.sections.some((s) => (s.items || []).length);
  },
  finishAppsEditing() {
    this.appsCustomEditMode = false;
    this.appsSettingsUid = '';
    this.closeAppsAdd();
  },
};

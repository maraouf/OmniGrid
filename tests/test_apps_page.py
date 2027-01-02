"""The Apps page: what a card shows, the sizes of a board's cards, and that a
board saved before the redesign still opens as it was arranged."""
from __future__ import annotations

import json
import pathlib
import re

from tests.support import run_page

ROOT = pathlib.Path(__file__).resolve().parent.parent
CSS = re.sub(r"/\*.*?\*/", "", (ROOT / "static/css/style.css").read_text(encoding="utf-8"), flags=re.S)
BOARD_JS = (ROOT / "static/js/app-apps-board.js").read_text(encoding="utf-8")

# A page with one board, and helpers to build apps and read the board back.
PAGE = r"""
const {page, asked} = make({answer: () => ({})});
const inst = (host, status, more = {}) => ({host_id: host + '.example.com', host_label: host, service_idx: 0, status,
  api_key_set: true, probe_enabled: true, url: '', port_results: [], last_probe: {rtt_ms: 6, ts: 1}, status_history: [], ...more});
const app = (name, slug, instances) => ({group_id: name, name, icon: '', catalog: slug ? {slug} : null, instances,
  instance_count: instances.length, up_count: instances.filter(i => i.status === 'up').length,
  status: instances.every(i => i.status === 'up') ? 'up' : instances.some(i => i.status === 'up') ? 'degraded' : 'down'});
const ready = a => { page._appsReadyTiles = {...page._appsReadyTiles, [a.group_id]: true}; return a; };
const answer = (i, data) => { page._appsDataCache = {...page._appsDataCache, [page.appsAppDataKey(i)]: data}; };
const board = sections => { page.appsCustomLayout = page._normAppsLayout({sections});
  page.appsCustomViews = {active_id: 'v', views: [{id: 'v', name: 'Home', can_edit: true, layout: page.appsCustomLayout}]}; };
const order = () => page.appsCustomLayout.sections.map(s => s.items.map(i => i.uid));
const saves = () => asked.filter(r => r.method === 'PUT').length;
"""


def test_a_saved_board_keeps_its_sizes_and_new_ones_are_kept_too(tmp_path) -> None:
    """The names in saved boards are the names in use; what was never saved is medium and short."""
    out = run_page(tmp_path, PAGE + r"""
    const sizes = [];
    for (const size of ['half', 'normal', 'double', 'xlarge', 'full', 'huge', undefined])
      for (const height of ['slim', 'short', 'tall', 'xtall', 'tiny', undefined]) {
        const item = page._normAppsItem({uid: 'a', kind: 'app', ref: 'x', opts: {size, height}});
        sizes.push([size ?? null, height ?? null, page.appsCardSizeClass(item)]);
      }
    done({sizes, legacy: page.appsCardSizeClass(page._normAppsItem('cat:5'))});
    """)
    assert out["legacy"] == "apps-card--size-normal apps-card--height-short"
    for size, height, classes in out["sizes"]:
        size = size if size in {"half", "normal", "double", "xlarge", "full"} else "normal"
        height = height if height in {"slim", "short", "tall", "xtall"} else "short"
        assert classes == f"apps-card--size-{size} apps-card--height-{height}"


def test_the_drag_handles_measure_the_same_grid_as_the_stylesheet() -> None:
    """How many columns a width takes is written once in CSS and once for the handles."""
    widths = re.search(r"CARD_WIDTHS = (?P<list>\[.*?])", BOARD_JS)
    table = re.search(r"const SPANS = \{(?P<rows>.*?)};", BOARD_JS, flags=re.S)
    assert widths and table
    names = json.loads(widths["list"].replace("'", '"'))
    spans = {int(m["cols"]): json.loads(m["spans"])
             for m in re.finditer(r"(?P<cols>\d+): (?P<spans>\[[^]]*])", table["rows"])}

    def rules(css: str) -> dict[str, str]:
        found: dict[str, str] = {}
        for rule in re.finditer(r"(?P<selectors>[^{}]*--size-[^{}]*)\{\s*grid-column: (?P<value>[^;]*);", css):
            for size in re.finditer(r"--size-(?P<size>\w+)", rule["selectors"]):
                found[size["size"]] = rule["value"]
        return found

    start = CSS.index("@container board")
    wide = rules(CSS[CSS.rindex(".apps-section-grid {", 0, start):start])
    seen: dict[int, dict[str, str]] = {8: wide}
    for m in re.finditer(r"@container board \([^)]*\) \{(?P<body>.*?)\n}", CSS, flags=re.S):
        cols = re.search(r"--cols: (?P<n>\d+)", m["body"])
        assert cols
        seen[int(cols["n"])] = {**wide, **rules(m["body"])}
    assert seen.keys() == spans.keys()
    for cols, by_name in seen.items():
        for name, span in zip(names, spans[cols], strict=True):
            value = by_name[name]
            assert (cols if value == "1 / -1" else int(value.split()[1])) == span, (cols, name)


def test_every_width_is_a_whole_number_of_small_cards() -> None:
    """Medium was one and a half Small, so the edges of two rows never lined up."""
    table = re.search(r"const SPANS = \{(?P<rows>.*?)};", BOARD_JS, flags=re.S)
    assert table
    rows = [(int(m["cols"]), json.loads(m["spans"]))
            for m in re.finditer(r"(?P<cols>\d+): (?P<spans>\[[^]]*])", table["rows"])]
    assert rows
    for cols, spans in rows:
        assert spans[0] == 1 and spans[1] == 2 and spans[-1] == cols and cols % 2 == 0, cols


def test_gaps_between_cards_are_closed_except_while_editing(tmp_path) -> None:
    """Four short cards beside a tall one left a hole under them."""
    out = run_page(tmp_path, PAGE + r"""
    page.$nextTick = f => f();
    const place = (cols, sizes, editing = false) => {
      page._appsBoardCols = cols;
      page.appsCustomEditMode = editing;
      const items = sizes.map(([size, height], i) => ({uid: 'c' + i, opts: {size, height}}));
      const cells = items.map(i => ({dataset: {appsTileUid: i.uid}, style: {gridArea: 'old'}}));
      page.appsPlaceCards({querySelectorAll: () => cells}, items);
      return {at: cells.map(c => c.style.gridArea), detail: items.map(i => page.appsCardHasDetail(i))};
    };
    const S = ['half', 'short'], M = ['normal', 'short'], T = ['normal', 'tall'], W = ['double', 'tall'], F = ['full', 'short'];
    done({beside: place(8, [M, M, W]), editing: place(8, [M, M, W], true), stacked: place(4, [T, M, M]),
      sideways: place(8, [W, W, ['half', 'tall'], F]), far: place(8, [M, F]), lastLine: place(8, [M, M, M, M, S, S]),
      phone: place(2, [S, M]), unknown: place(0, [M])});
    """)
    down = "1 / {} / span 4 / span {}"
    assert out["beside"] == {"at": [down.format(1, 2), down.format(3, 2), down.format(5, 3)], "detail": [True] * 3}
    assert out["editing"] == {"at": ["", "", ""], "detail": [False, False, True]}
    assert out["stacked"]["at"] == ["1 / 1 / span 4 / span 2", "1 / 3 / span 2 / span 2", "3 / 3 / span 2 / span 2"]
    assert out["sideways"]["at"][2:] == ["1 / 7 / span 4 / span 2", "5 / 1 / span 2 / span 8"]
    # Too far to stretch, and the end of the last line, both stay empty.
    assert out["far"]["at"][0] == "1 / 1 / span 2 / span 2"
    assert out["lastLine"]["at"][4:] == ["3 / 1 / span 2 / span 1", "3 / 2 / span 2 / span 1"]
    assert out["phone"]["at"][0] == "1 / 1 / span 2 / span 2"
    assert out["unknown"]["at"] == [""]


def test_a_card_dropped_further_down_its_section_moves_there(tmp_path) -> None:
    """Dropping a card on the next one left it where it was, and on itself sent it to the end."""
    out = run_page(tmp_path, PAGE + r"""
    const items = ['a', 'b', 'c', 'd'].map(uid => ({uid, kind: 'bookmark', name: uid, url: 'https://x.example.com'}));
    board([{id: 's1', name: 'One', items}, {id: 's2', name: 'Two', items: []}]);
    const drop = (uid, section, on) => { page._appsDragUid = uid; page.appsTileDrop(section, on); return order()[0].join(''); };
    done({next: drop('a', 's1', 'b'), back: drop('a', 's1', 'b'), last: drop('b', 's1', 'd'),
      itself: drop('a', 's1', 'a'), other: (drop('a', 's2', null), order().map(s => s.join('')))});
    """)
    assert out == {"next": "bacd", "back": "abcd", "last": "acdb", "itself": "acdb", "other": ["cdb", "a"]}


def test_a_section_dropped_on_a_card_moves_before_that_section(tmp_path) -> None:
    out = run_page(tmp_path, PAGE + r"""
    board([{id: 's1', items: [{uid: 'a', kind: 'bookmark', name: 'a'}]}, {id: 's2', items: []}, {id: 's3', items: []}]);
    page._appsDragSectionId = 's3';
    page.appsTileDrop('s1', 'a');
    done({sections: page.appsCustomLayout.sections.map(s => s.id), cards: order()});
    """)
    assert out == {"sections": ["s3", "s1", "s2"], "cards": [[], ["a"], []]}


def test_arrow_keys_size_a_card_and_stop_at_the_last_size(tmp_path) -> None:
    out = run_page(tmp_path, PAGE + r"""
    board([{id: 's1', items: [{uid: 'a', kind: 'app', ref: 'x', opts: {size: 'xlarge', height: 'short'}}, {uid: 'b', kind: 'app', ref: 'y'}]}]);
    page.appsCustomEditMode = true;
    const el = {};
    const press = (key, shiftKey) => page._appsTileMoveKey({key, shiftKey, target: el, currentTarget: el, preventDefault() {}}, 'a');
    const size = () => page.appsCardSizeClass(page._findAppsItemByUid('a'));
    press('ArrowRight', true); const wider = size(), once = saves();
    press('ArrowRight', true); const still = size(), noMore = saves();
    press('ArrowDown', true); const taller = size();
    press('ArrowRight', false);
    done({wider, still, taller, once, noMore, moved: order()[0]});
    """)
    assert out["wider"] == out["still"] == "apps-card--size-full apps-card--height-short"
    assert out["taller"] == "apps-card--size-full apps-card--height-tall"
    assert (out["once"], out["noMore"]) == (1, 1)
    assert out["moved"] == ["b", "a"]


def test_a_brand_name_typed_as_a_links_icon_stays_a_name(tmp_path) -> None:
    """`plex` was stored as `https://plex`, which is no picture."""
    out = run_page(tmp_path, PAGE + r"""
    board([{id: 's1', items: []}]);
    const add = icon => { Object.assign(page, {appsBookmarkUrl: 'x.example.com', appsBookmarkName: 'X', appsBookmarkIcon: icon});
      page.submitAppsBookmark('s1'); return page.appsCustomLayout.sections[0].items.at(-1); };
    done({slug: add('plex').icon, address: add('cdn.example.com/x.svg').icon, url: add('').url});
    """)
    assert out == {"slug": "plex", "address": "https://cdn.example.com/x.svg", "url": "https://x.example.com"}


def test_what_is_wrong_comes_first_and_is_said_in_words(tmp_path) -> None:
    out = run_page(tmp_path, PAGE + r"""
    const failed = {last_probe: {error: 'timed out'}, status_history: [{ts: 5, up: true}, {ts: 9, up: false}]};
    const one = app('One', '', [inst('a', 'up')]);
    const some = app('Some', '', [inst('a', 'up'), inst('b', 'down', failed)]);
    const all = app('All', '', [inst('b', 'down', failed)]);
    page.appsList = [one, some, all];
    const hosts = Object.fromEntries(page.appsHostGroups().map(h => [h.host_label, h.status]));
    done({first: page.appsNeedingAttention().map(a => a.name), rest: page.appsTheRest().map(a => a.name),
      fine: page.appsProblem(one), some: page.appsProblem(some), all: page.appsProblem(all), hosts});
    """)
    assert (out["first"], out["rest"], out["fine"]) == (["Some", "All"], ["One"], None)
    assert out["some"]["hosts"] == "b" and out["some"]["text"] == "timed out"
    assert "last_answer" in out["some"]["since"]
    assert out["some"]["title"] != out["all"]["title"]
    assert out["hosts"] == {"a": "up", "b": "down"}


def test_a_host_with_one_failing_app_is_not_called_down(tmp_path) -> None:
    out = run_page(tmp_path, PAGE + r"""
    page.appsList = [app('One', '', [inst('a', 'up')]), app('Two', '', [inst('a', 'down', {service_idx: 1})])];
    done(page.appsHostGroups().map(h => h.status));
    """)
    assert out == ["degraded"]


def test_every_app_with_a_module_has_figures_and_words_for_them(tmp_path) -> None:
    """An answer with nothing in it still makes a card: a value or a dash, under a real label."""
    out = run_page(tmp_path, PAGE + r"""
    const keys = new Set();
    page.t = (k, v) => { keys.add(k); return k; };
    const rows = {};
    for (const rec of window.OG_APPS_EXTENDERS) {
      const slug = rec.slugs[0];
      const a = ready(app(slug, slug, [inst('h-' + slug, 'up')]));
      answer(a.instances[0], {available: true, ok: true, ups_status: 'Online', latest: {download: 1}});
      const tile = page.appsTile(a, true);
      rows[slug] = {figures: !!page.appsGlance(a), value: tile.value, label: tile.label, stats: tile.stats.length};
    }
    done({rows, keys: [...keys]});
    """)
    assert len(out["rows"]) > 30
    for slug, row in out["rows"].items():
        assert row["figures"] and row["value"] and row["label"] and row["stats"], (slug, row)
    words = json.loads((ROOT / "static/i18n/en.json").read_text(encoding="utf-8"))
    for key in out["keys"]:
        found = words
        for part in key.split("."):
            assert isinstance(found, dict) and part in found, key
            found = found[part]


def test_a_card_without_figures_shows_what_every_app_has(tmp_path) -> None:
    """No module, an answer that failed, one nobody expected, or figures switched off."""
    out = run_page(tmp_path, PAGE + r"""
    const history = [{ts: 1, up: true}, {ts: 2, up: false}, {ts: 3, up: true}, {ts: 4, up: true}];
    const make1 = (name, slug, more) => ready(app(name, slug, [inst('h-' + name, 'up', {status_history: history, ...more})]));
    const plain = make1('Plain', ''), failed = make1('Failed', 'radarr'), odd = make1('Odd', 'radarr'), off = make1('Off', 'radarr', {show_extras: false});
    const good = make1('Good', 'radarr');
    answer(failed.instances[0], {__error: 'HTTP 502'});
    answer(odd.instances[0], {available: true, disks: [null]});
    for (const a of [off, good]) answer(a.instances[0], {available: true, movies_total: 1284, trend: {days: 30, series_total: [1, 2, 3]}});
    console.warn = () => {};
    const seen = a => { const t = page.appsTile(a); return [t.value, !!t.line, t.checks && t.checks.pct]; };
    done({plain: seen(plain), failed: seen(failed), odd: seen(odd), off: seen(off), good: seen(good)});
    """)
    fallback = out["plain"]
    assert fallback[0] and fallback[1:] == [False, 75]
    assert out["failed"] == out["odd"] == out["off"] == fallback
    assert out["good"] == ["1,284", True, None]


def test_with_several_instances_the_one_with_news_is_shown(tmp_path) -> None:
    out = run_page(tmp_path, PAGE + r"""
    const a = ready(app('UPS', 'apc', [inst('one', 'up'), inst('two', 'up')]));
    answer(a.instances[0], {available: true, battery_percent: 100, ups_status: 'Online'});
    answer(a.instances[1], {available: true, battery_percent: 12, ups_status: 'On battery'});
    const t = page.appsTile(a, true);
    done({value: t.value, tone: t.tone, label: t.label, rows: t.rows.map(r => r.name + ' ' + r.value)});
    """)
    assert (out["value"], out["tone"]) == ("12", "danger")
    assert out["label"].endswith("two")
    assert out["rows"] == ["one 100%", "two 12%"]


def test_a_steady_line_is_not_drawn_as_a_storm(tmp_path) -> None:
    """The floor of the plot is zero, unless the figures stay far above it."""
    out = run_page(tmp_path, PAGE + r"""
    const ys = s => page.appsLine(s).line.split(' ').map(p => Number(p.split(',')[1]));
    const same = [3, 3, 3];
    done({low: ys([0, 10]), half: ys([5, 10]), high: ys([1000, 1010]), flat: ys(same),
      kept: page.appsLine(same) === page.appsLine(same), short: page.appsLine([1])});
    """)
    bottom, top = out["low"]
    assert bottom > 30 and top < 3
    assert 14 < out["half"][0] < 18, "half of the peak sits half way up"
    assert out["high"][0] - out["high"][1] > 15, "a series far from zero still shows its change"
    assert len(set(out["flat"])) == 1 and out["kept"] and out["short"] is None


def test_checking_all_instances_says_which_chips_are_meant(tmp_path) -> None:
    """A chip is addressed by its place, so its reference has to go along."""
    out = run_page(tmp_path, PAGE + r"""
    const a = app('One', '', [inst('a', 'up', {chip_ref: 'ref-1'})]);
    await page.probeAllInstances(a);
    done(asked.filter(r => r.method === 'POST').map(r => r.url));
    """)
    assert out == ["/api/services/a.example.com/0/probe?chip=ref-1"]


def test_pointing_at_a_card_moves_nothing_on_it() -> None:
    """The check button took room when the pointer came, so the name beside it jumped."""
    moves = re.compile(r"(?:^|[;\s])(?:display|transform|box-shadow|width|height|margin[\w-]*|padding[\w-]*|position)\s*:")
    seen = 0
    for rule in re.finditer(r"(?P<selectors>[^{}]+)\{(?P<body>[^{}]*)}", CSS):
        for selector in rule["selectors"].split(","):
            if re.search(r"\.(?:apptile|apps-widget)[\w-]*[^,]*:(?:hover|focus-within)", selector):
                seen += 1
                assert not moves.search(rule["body"]), selector.strip()
    assert seen >= 5
    assert "position: absolute" in CSS[CSS.index(".apptile-check {"):][:200]


def test_what_is_added_to_a_board_comes_into_view(tmp_path) -> None:
    """A new section landed below the screen, and the button seemed to do nothing."""
    out = run_page(tmp_path, PAGE + r"""
    board([{id: 's1', items: []}]);
    const went = [];
    const field = {focus: () => went.push('focus'), select: () => went.push('select')};
    globalThis.requestAnimationFrame = f => f();
    globalThis.window.matchMedia = () => ({matches: true});
    document.querySelector = sel => /data-apps-(section-id|tile-uid)=/.test(sel) ? {
      scrollIntoView: o => went.push(sel.replace(/"[^"]*"/, '') + o.block + ' ' + o.behavior),
      classList: {add() {}, remove() {}}, querySelector: () => field} : null;
    const did = f => { went.length = 0; f(); return [...went]; };
    done({section: did(() => page.addAppsSection()), app: did(() => page.addAppsApp('s1', 'x')),
      widget: did(() => page.addAppsWidget('s1', 'clock')),
      link: did(() => { page.appsBookmarkUrl = 'x.example.com'; page.submitAppsBookmark('s1'); })});
    """)
    assert out["section"] == ["[data-apps-section-id=]center auto", "focus", "select"]
    assert out["app"] == out["widget"] == out["link"] == ["[data-apps-tile-uid=]nearest auto"]


def test_icons_are_offered_while_a_name_is_typed(tmp_path) -> None:
    out = run_page(tmp_path, PAGE + r"""
    done({things: page.iconThings(), voip: page.iconMatches('voip'), home: page.iconMatches('home', 50), phone: page.iconMatches('Phone'), pi: page.iconMatches('pi'), url: page.iconMatches('https://x/y.svg'),
      none: page.iconMatches('qqqq'), blank: page.iconMatches(' '), src: page.appsBookmarkIconUrl({icon: 'phone'}),
      auto: page.iconUrlFor('phone')});
    """)
    assert out["phone"][0] == "phone" and out["src"] == "/img/icons/phone.svg"
    assert out["url"] == out["none"] == out["blank"] == [] and not out["auto"]
    assert 1 < len(out["pi"]) <= 12 and out["pi"][0].startswith("pi")
    assert not [n for n in out["pi"] if n.endswith("-dark")]
    assert out["voip"][0] == "phone" and "house" in out["home"]
    assert len(out["things"]) > 50
    for name in out["things"]:
        assert (ROOT / f"static/img/icons/{name}.svg").is_file(), name


def test_the_squares_of_many_hosts_stay_in_their_corner() -> None:
    """26 of them ran over the ports of the card: three rows in the room of two."""
    css = (ROOT / "static/css/style.css").read_text(encoding="utf-8")
    base = css.split(".apptile-hosts {", 1)[1].split("}", 1)[0]
    assert "height: 100%" in base and "align-content: start" in base
    many = re.findall(r"\.apptile-hosts:has\(> \.apptile-host:nth-of-type\((?P<n>\d+)\)\) > \.apptile-host \{\s*width: (?P<px>\d+)px", css)
    assert [(int(n), int(px)) for n, px in many] == [(11, 8), (22, 6)]


def test_one_unreadable_release_does_not_empty_the_list(tmp_path) -> None:
    out = run_page(tmp_path, """
    const {page} = make();
    const soon = (days) => page._ymd(new Date(Date.now() + days * 864e5));
    const show = (items) => { page.arrCalendar = {configured: true, items, fetched_at: Math.random()}; return page.arrCalUpcoming().map((r) => r.title); };
    const good = [{title: 'b', date: soon(3)}, {title: 'a', date: soon(1)}];
    const names = show([...good, {title: 'x', date: soon(2) + 'T00:00:00Z'}, {title: 'y', date: 20270104}, {title: 'z'}, null]);
    Date.prototype.toLocaleDateString = () => { throw new RangeError('no such language'); };
    done({names, plain: show(good)});
    """)
    assert out == {"names": ["a", "b"], "plain": ["a", "b"]}

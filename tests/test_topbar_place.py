"""The top bar's clock says which zone it runs in; the weather and Prayer Times can follow the device."""
from __future__ import annotations

from tests.support import run_page

PAGE = r"""
let position = {lat: 40.71284, lon: -74.00601};
Object.defineProperty(globalThis, 'navigator', {configurable: true, value: {geolocation: {getCurrentPosition: (ok, no) =>
  position.code ? no(position) : ok({coords: {latitude: position.lat, longitude: position.lon}})}}});
let named = '';
const {page, asked} = make({answer: (url) => url.startsWith('/api/weather')
  ? {temp_c: 3, condition: 'Clear', label: new URL(url, 'https://x').searchParams.get('label') || named} : {}});
Object.assign(page, {headerWeatherEnabled: true, userLat: 30.04, userLon: 31.24, userLabel: 'Cairo'});
const places = () => asked.filter(r => r.url.startsWith('/api/weather')).map(r => {
  const q = new URL(r.url, 'https://x').searchParams; return [q.get('lat'), q.get('lon'), q.get('label')]; });
const last = () => places().at(-1);
"""
NEW_YORK = {"TZ": "America/New_York"}


def test_the_clock_names_its_city_and_zone(tmp_path) -> None:
    js = PAGE + """
    const at = iso => { const z = page._deviceZone(new Date(iso)); return [z.city, z.short, z.name]; };
    page.tickHeaderClock();
    done({winter: at('2026-12-29T16:00:00Z'), summer: at('2026-07-01T16:00:00Z'), shown: page.currentClockZone});
    """
    out = run_page(tmp_path, js, NEW_YORK)
    assert out["winter"] == ["New York", "EST", "America/New_York"]
    assert out["summer"][1] == "EDT"
    assert out["shown"].startswith("New York · E")
    assert run_page(tmp_path, js, {"TZ": "Africa/Cairo"})["winter"][:2] == ["Cairo", "GMT+2"]
    assert run_page(tmp_path, js, {"TZ": "UTC"})["shown"] == "UTC"


def test_the_weather_follows_the_device_only_when_asked(tmp_path) -> None:
    out = run_page(tmp_path, PAGE + """
    await page.loadHeaderWeather(); const saved = [last(), page.weather.label];
    page.weatherFollowDevice = true;
    await page.loadHeaderWeather(); const here = [last(), page.weather.label];
    named = 'Manhattan';
    await page.loadHeaderWeather();
    done({saved, here, named: page.weather.label, user: [page.userLat, page.userLabel]});
    """, NEW_YORK)
    assert out["saved"] == [["30.04", "31.24", "Cairo"], "Cairo"]
    # Rounded, and named after the time zone when the service gives no name.
    assert out["here"] == [["40.71", "-74.01", ""], "New York"]
    assert out["named"] == "Manhattan"
    # The saved place stays as it was: reminders and Telegram use it.
    assert out["user"] == [30.04, "Cairo"]


def test_a_browser_that_does_not_say_where_it_is(tmp_path) -> None:
    out = run_page(tmp_path, PAGE + """
    page.weatherFollowDevice = true;
    await page.loadHeaderWeather();
    position = {code: 3}; await page.loadHeaderWeather(); const slow = last();
    const kept = JSON.parse(localStorage.getItem('weatherDevicePlace'));
    localStorage.setItem('weatherDevicePlace', JSON.stringify({...kept, zone: 'Africa/Cairo'}));
    await page.loadHeaderWeather(); const travelled = last();
    localStorage.setItem('weatherDevicePlace', JSON.stringify(kept));
    position = {code: 1}; await page.loadHeaderWeather();
    done({slow, travelled, refused: last(), told: page.deviceLocationRefused, label: page.weather.label});
    """, NEW_YORK)
    assert out["slow"] == ["40.71", "-74.01", ""]
    assert out["travelled"] == out["refused"] == ["30.04", "31.24", "Cairo"]
    assert out["told"] is True and out["label"] == "Cairo"


def test_an_answer_for_the_place_before_is_dropped(tmp_path) -> None:
    out = run_page(tmp_path, PAGE + """
    page.weatherFollowDevice = true;
    const first = page.loadHeaderWeather();
    page.weatherFollowDevice = false;
    await Promise.all([first, page.loadHeaderWeather()]);
    done({places: places(), label: page.weather.label});
    """, NEW_YORK)
    assert out == {"places": [["30.04", "31.24", "Cairo"]], "label": "Cairo"}


PRAYER = PAGE + """
const timings = {fajr: {time: '05:10', ts: Date.now() / 1000 + 9000, prayer: true}};
page.me = {client_config: {prayer_times_enabled: true}, ui_prefs: {}};
const inner = globalThis.fetch;
globalThis.fetch = async (url, init) => { const r = await inner(url, init);
  if (!String(url).startsWith('/api/prayer-times')) return r;
  const q = new URL(url, 'https://x').searchParams;
  return {ok: true, status: 200, json: async () => ({configured: true, timings, location: {label: q.get('label') || ''}})}; };
const prayed = () => asked.filter(r => r.url.startsWith('/api/prayer-times')).map(r => {
  const q = new URL(r.url, 'https://x').searchParams; return [q.get('lat'), q.get('lon'), q.get('label')]; });
"""


def test_prayer_times_follow_the_device_only_when_asked(tmp_path) -> None:
    out = run_page(tmp_path, PRAYER + """
    page.weatherFollowDevice = true;
    await page._ensurePrayerTimes(); const saved = prayed().at(-1);
    page.prayerFollowDevice = true;
    await page._reloadPrayerTimes(); const here = prayed().at(-1);
    position = {code: 1}; await page._ensurePrayerTimes(true);
    done({saved, here, refused: prayed().at(-1), told: page.deviceLocationRefused});
    """, NEW_YORK)
    assert out["saved"] == out["refused"] == ["30.04", "31.24", "Cairo"]
    assert out["here"] == ["40.71", "-74.01", "New York"]
    assert out["told"] is True


def test_saving_the_choice_reloads_the_prayer_times_and_drops_the_old_place(tmp_path) -> None:
    out = run_page(tmp_path, PRAYER + """
    const first = page._ensurePrayerTimes();
    page.prayerFollowDevice = true;
    const dirty = page.headerPrefsDirty();
    page.saveHeaderPrefs();
    await first; await new Promise(r => setTimeout(r, 50));
    const sent = asked.find(r => r.url === '/api/me/ui-prefs').body.prefs.prayerFollowDevice;
    page.prayerFollowDevice = false; page.me.ui_prefs = {prayerFollowDevice: true}; page.applyServerUiPrefs();
    done({dirty, sent, places: prayed(), shown: page.prayer.location.label, busy: page._prayerFetching, again: page.prayerFollowDevice});
    """, NEW_YORK)
    assert out == {"dirty": True, "sent": True, "places": [["40.71", "-74.01", "New York"]],
                   "shown": "New York", "busy": False, "again": True}


def test_the_assistant_does_not_wait_for_a_location_question_left_open(tmp_path) -> None:
    out = run_page(tmp_path, PRAYER + """
    navigator.geolocation.getCurrentPosition = () => {};
    page.prayerFollowDevice = true;
    const wait = globalThis.setTimeout; globalThis.setTimeout = (f, ms) => wait(f, ms / 100);
    await page._prayerTimesSoon();
    done({asked: prayed().length});
    """, NEW_YORK)
    assert out == {"asked": 0}


def test_a_weather_card_never_puts_its_name_on_another_place(tmp_path) -> None:
    out = run_page(tmp_path, PAGE + """
    const card = (weather) => ({uid: 'c', kind: 'widget', widget: 'weather', opts: weather});
    page.weather = {temp_c: 3, label: 'New York'};
    const cairo = card({follow_user: false, weather_label: 'Cairo, Egypt'});
    const before = page.effectiveWeather(cairo);
    asked.length = 0;
    page._ensurePerCardWeather(cairo); await new Promise(r => setTimeout(r, 20));
    const byName = asked.map(r => r.url);
    const filled = {...page.effectiveWeather(cairo)};
    Object.values(page._perCardWeatherCache)[0].data = {error: 'x', place_not_found: true};
    const spot = card({follow_user: false, weather_label: 'Home', weather_lat: 1.5, weather_lng: 2.5});
    asked.length = 0; page._ensurePerCardWeather(spot);
    done({before, byName, filled: filled.temp_c, unknown: page.appsWidgetWeatherEmpty(cairo), spot: asked.map(r => r.url),
      plain: [card({}), card({follow_user: false})].map(c => page.effectiveWeather(c).label)});
    """, NEW_YORK)
    assert out["before"] is None
    assert out["byName"] == ["/api/weather?place=Cairo%2C%20Egypt"]
    assert out["filled"] == 3
    assert out["unknown"].startswith("apps.custom.widget_weather_place_unknown")
    assert out["spot"] == ["/api/weather?lat=1.5&lon=2.5&label=Home"]
    assert out["plain"] == ["New York", "New York"]

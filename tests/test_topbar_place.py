"""The top bar's clock says which zone it runs in, and its weather can follow the device."""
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
    # Prayer Times read the saved place, so it stays as it was.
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
    done({slow, travelled, refused: last(), told: page.weatherLocationRefused, label: page.weather.label});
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

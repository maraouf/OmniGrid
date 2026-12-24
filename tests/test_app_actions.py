"""App actions: the right target, and no success the app didn't give.

Every request goes to a fake app (``httpx.MockTransport``); nothing leaves the
machine. The first half sweeps every skill of every app against an app that
refuses, fails or answers with a sign-in page. The second half checks that an
action only ever touches the one thing it was asked about.
"""
import asyncio
import json
import os
import re

import httpx
import pytest

from logic import db
from logic.apps import _common, registry
from logic.apps._common import AppClient, AppReadError, NotTheAppError, pick_named

CHIP = {"name": "x", "url": "http://app.test:1234", "api_key": "key:secret",
        "username": "user", "password": "pw", "api_secret": "sec", "enabled": True}
HOST = {"id": "h1", "label": "h1", "address": "10.0.0.5", "services": [CHIP]}
SIGN_IN = "<html><title>Sign in</title><form action=/login></form></html>"


@pytest.fixture
def fake_app(monkeypatch, tmp_path):
    """Route every app request to ``fake_app.handler``; records what was sent."""
    class Fake:
        handler = None
        calls: list = []

        def writes(self):
            return [(m, p) for m, p in self.calls if m != "GET"]

    fake = Fake()
    fake.calls = []

    def answer(request):
        fake.calls.append((request.method, request.url.path))
        return fake.handler(request)

    real_init = AppClient.__init__

    def init(self, *a, **k):
        k.pop("verify", None)
        k.pop("transport", None)
        real_init(self, *a, transport=httpx.MockTransport(answer), **k)

    real_sleep = asyncio.sleep
    monkeypatch.setattr(db, "DB_PATH", str(tmp_path / "apps.db"))
    monkeypatch.setattr(AppClient, "__init__", init)
    monkeypatch.setattr(asyncio, "sleep", lambda _t, *a, **k: real_sleep(0))
    monkeypatch.setattr(registry, "instances_for_slug",
                        lambda slug: [("h1", 0, HOST, dict(CHIP))], raising=False)
    return fake


def _forget(mod):
    for name in dir(mod):
        value = getattr(mod, name)
        if isinstance(value, dict) and ("cache" in name.lower() or name.lower().endswith(
                ("_sessions", "_state"))):
            value.clear()


def _run(slug, skill, arg=None):
    mod = registry.module_for_slug(slug)
    _forget(mod)
    kw = {} if arg is None else {"arg": arg}
    return asyncio.run(registry.run_app_skill(slug, skill, HOST, dict(CHIP),
                                              host_id="h1", service_idx=0, **kw))


def _refused(request):
    raise httpx.ConnectError("refused", request=request)


def _to_sign_in(request):
    if request.url.host == "sso.test":
        return httpx.Response(200, html=SIGN_IN)
    return httpx.Response(302, headers={"location": "https://sso.test/login"})


FAILURES = {
    "unreachable": _refused,
    "401": lambda r: httpx.Response(401, json={"error": "refused"}),
    "500": lambda r: httpx.Response(500, json={"error": "broken"}),
    "sign-in page": lambda r: httpx.Response(200, html=SIGN_IN),
    "redirect to sign-in": _to_sign_in,
}


@pytest.mark.parametrize("failure", list(FAILURES))
def test_no_skill_reports_success_when_the_app_failed(fake_app, failure):
    fake_app.handler = FAILURES[failure]
    wrong = []
    seen = set()
    for slug, mod in registry._APPS.items():
        if mod in seen:
            continue
        seen.add(mod)
        for skill in registry.skills_for_slug(slug):
            result = _run(slug, skill["id"], "test" if skill.get("arg") else None)
            assert isinstance(result, dict), skill["id"]
            # "pending" = a background scan was started; its failure is reported by
            # the next call (see test_a_failed_scan_is_reported_once).
            if result.get("ok") and not result.get("pending"):
                wrong.append(f"{skill['id']}: {result.get('detail')}")
    assert not wrong, "\n".join(wrong)


def test_every_app_request_goes_through_the_checked_client():
    """A bare ``httpx.AsyncClient`` skips the check for a write that was turned
    into a read by a redirect, or answered by a sign-in page."""
    folder = os.path.dirname(_common.__file__)
    bare = []
    for name in sorted(os.listdir(folder)):
        if name.endswith(".py"):
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                bare += [name for line in f if re.search(r"httpx\.AsyncClient\(", line)
                         and "class AppClient" not in line]
    assert not bare, bare


def test_a_write_turned_into_a_read_is_an_error(fake_app):
    fake_app.handler = lambda r: (httpx.Response(302, headers={"location": "/"})
                                  if r.method == "POST" else httpx.Response(200, html=SIGN_IN))

    async def go():
        async with AppClient(follow_redirects=True) as cli:
            await cli.post("http://app.test/api/do")

    with pytest.raises(NotTheAppError):
        asyncio.run(go())


@pytest.mark.parametrize("reply, says", [
    (httpx.Response(401), "refused the key"), (httpx.Response(503), "HTTP 503"),
    (httpx.Response(200, html=SIGN_IN), "a web page"), (httpx.Response(200, text="{"), "can't read"),
])
def test_read_json_says_why_there_is_no_data(reply, says):
    with pytest.raises(AppReadError, match=says):
        _common.read_json(reply)


# --- picking the target ----------------------------------------------------
FILMS = [{"title": "It", "year": 2017, "id": 1}, {"title": "Heat", "year": 1995, "id": 2},
         {"title": "Dune", "year": 1984, "id": 3}, {"title": "Dune", "year": 2021, "id": 4},
         {"title": "1917", "year": 2019, "id": 5}, {"title": "Law & Order: SVU", "id": 1917}]


def _film(query, **kw):
    row, err = pick_named(FILMS, query, what="film", names=lambda f: f["title"],
                          ids=lambda f: f["id"], year=lambda f: f.get("year"), **kw)
    assert (row is None) != (err is None)
    return row["id"] if row else err


def test_a_title_inside_the_question_is_not_a_match():
    err = _film("The Italian Job")
    assert err["ok"] is False and err["status"] == 404 and "nothing was changed" in err["detail"]


@pytest.mark.parametrize("query, film", [
    ("it", 1), ("IT (2017)", 1), ("Dune (2021)", 4), ("law and order svu", 1917), ("2", 2)])
def test_the_whole_name_or_the_id_matches(query, film):
    assert _film(query) == film


def test_a_wrong_year_does_not_match():
    assert _film("Heat (2013)")["status"] == 404


def test_two_matches_ask_which_one():
    err = _film("Dune")
    assert err["status"] == 409 and "more than one" in err["detail"]


def test_a_number_is_a_title_first_only_when_asked():
    assert _film("1917", name_before_id=True) == 5
    assert _film("1917") == 1917


def test_part_of_a_name_only_counts_when_loose_and_unique():
    rows = [{"n": "web-front"}, {"n": "web-back"}, {"n": "mailserver"}]
    loose = lambda q: pick_named(rows, q, what="VM", names=lambda r: r["n"], loose=True)  # noqa: E731
    assert loose("mail")[0] == {"n": "mailserver"}
    assert loose("web")[1]["status"] == 409
    assert loose("server")[0] is None  # not the start of a word
    strict = pick_named(rows, "mail", what="VM", names=lambda r: r["n"])[1]
    assert "mailserver" in strict["detail"]


def test_removing_a_film_never_takes_a_similar_one(fake_app):
    library = [{"id": 7, "title": "It", "year": 2017, "tmdbId": 346364}]
    fake_app.handler = lambda r: httpx.Response(200, json=library if r.method == "GET" else {})
    result = _run("radarr", "radarr_remove_movie", "The Italian Job")
    assert not result["ok"] and not fake_app.writes()
    assert _run("radarr", "radarr_remove_movie", "It")["ok"]
    assert [m for m, _ in fake_app.writes()] == ["DELETE"]


def test_stopping_a_vm_needs_its_whole_name(fake_app):
    guests = {"data": [{"type": "qemu", "vmid": 100, "name": "web-test", "node": "pve"},
                       {"type": "qemu", "vmid": 101, "name": "web", "node": "pve"}]}
    fake_app.handler = lambda r: httpx.Response(200, json=guests)
    assert _run("proxmox", "proxmox_stop_guest", "web")["ok"]
    assert "/qemu/101/" in fake_app.writes()[0][1]
    fake_app.calls.clear()
    assert not _run("proxmox", "proxmox_stop_guest", "tes")["ok"] and not fake_app.writes()
    assert _run("proxmox", "proxmox_stop_guest", "100")["ok"]  # the row's own button
    assert "/qemu/100/" in fake_app.writes()[0][1]


def test_a_film_called_1917_is_added_by_its_title(fake_app):
    def answer(request):
        path = request.url.path
        if path.endswith("/movie/lookup"):
            return httpx.Response(200, json=[{"title": "1917", "year": 2019, "tmdbId": 530915}])
        if path.endswith("/lookup/tmdb"):
            return httpx.Response(200, json={"title": "Some other film", "tmdbId": 1917})
        if path.endswith("/rootfolder"):
            return httpx.Response(200, json=[{"path": "/films", "freeSpace": 1}])
        return httpx.Response(200, json=[{"id": 1}] if request.method == "GET" else {"id": 9})

    fake_app.handler = answer
    result = _run("radarr", "radarr_add_movie", "1917")
    assert result["ok"] and "1917" in result["detail"] and "other" not in result["detail"]


def test_approving_everything_reports_a_total_refusal(fake_app):
    def answer(request):
        if request.method == "POST":
            return httpx.Response(500)
        return httpx.Response(200, json={"results": [{"id": 1}, {"id": 2}]})

    fake_app.handler = answer
    assert not _run("seerr", "seerr_approve_all_pending")["ok"]


def test_a_refused_restart_is_not_a_success(fake_app):
    def answer(request):
        if "/service/restart" in request.url.path:
            return httpx.Response(200, json={"result": "failed"})
        return httpx.Response(200, json={"rows": [{"id": "unbound", "name": "unbound",
                                                   "description": "Unbound DNS", "running": 1}]})

    fake_app.handler = answer
    result = _run("opnsense", "opnsense_restart_service", "unbound")
    assert not result["ok"] and "didn't restart" in result["detail"]


def test_a_failed_scan_is_reported_once(fake_app):
    from logic.apps import tdarr
    fake_app.handler = FAILURES["500"]
    _forget(tdarr)

    async def go():
        started = await tdarr.run_skill("tdarr_bloated", HOST, dict(CHIP), host_id="h1")
        for _ in range(20):
            await asyncio.sleep(0)
        return started, await tdarr.run_skill("tdarr_bloated", HOST, dict(CHIP), host_id="h1")

    first, second = asyncio.run(go())
    assert first["pending"]
    assert not second["ok"] and not second.get("pending") and "failed" in second["detail"]


def test_the_web_route_uses_the_guarded_dispatcher():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main_pkg", "apps_routes.py")
    with open(path, encoding="utf-8") as f:
        source = f.read()
    assert "apps_registry.run_app_skill(" in source and "mod.run_skill(" not in source


def test_flaresolverr_unknown_session_count_is_not_zero(fake_app):
    def answer(request):
        if request.method == "POST":
            return httpx.Response(500)
        return httpx.Response(200, content=json.dumps({"msg": "FlareSolverr is ready!"}))

    fake_app.handler = answer
    assert not _run("flaresolverr", "flaresolverr_sessions")["ok"]
    assert "couldn't be read" in _run("flaresolverr", "flaresolverr_status")["detail"]

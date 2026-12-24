"""Tests for a container list that stayed out of date after an action.

A refresh reads the containers first and stores the list seconds later. When a
cleanup, update or restart finished in between, its "refresh needed" mark was
overwritten by that store, so the list from before the action was served as
fresh for the rest of the cache time (15 minutes). And of two refreshes that
overlapped, the one that finished last won, even when it had started first.

``logic.db`` reads ``DB_PATH`` at import time, so this runs in a subprocess.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import subprocess
import sys
import textwrap

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]

_SCRIPT = textwrap.dedent("""
    import asyncio, json, sys
    import main
    from logic import gather, portainer

    main.init_db()
    live = {"old": True}
    hold = []          # one event per refresh that must wait after its reads

    def container(name):
        return {"Id": name * 20, "Names": ["/" + name], "Image": "local/x", "ImageID": "",
                "State": "running", "Status": "Up", "Labels": {}, "Created": 1}

    async def pg(client, path, *a, **k):
        if path.endswith("/containers/json?all=1"):
            rows = [container("kept")] + ([container("gone")] if live["old"] else [])
            if hold:
                await hold.pop(0).wait()
            return rows
        if path.endswith("/nodes"):
            return [{"ID": "n1", "Description": {"Hostname": "node1"}, "Status": {"State": "ready"}}]
        return [] if path.endswith(("/services", "/tasks", "/api/stacks")) else {}

    async def no_digest(*a, **k):
        return gather.registry.DigestLookup(None)

    portainer.pg = pg
    portainer.is_configured = lambda: True
    gather.registry.lookup_remote_digest = no_digest
    cache = gather.get_cache()

    def seen():
        return sorted(i["name"] for i in cache["items"])

    async def run():
        out = {}
        live["old"] = True
        await gather.gather()
        out["quiet"] = [seen(), cache["ts"] > 0]

        gate = asyncio.Event(); hold.append(gate)
        slow = asyncio.create_task(gather.gather())
        await asyncio.sleep(0.05)
        live["old"] = False
        getattr(gather, sys.argv[1])()
        gate.set()
        await slow
        out["changed_meanwhile"] = [seen(), cache["ts"] > 0]
        await gather.gather()
        out["next"] = [seen(), cache["ts"] > 0]

        live["old"] = True
        gate = asyncio.Event(); hold.append(gate)
        first = asyncio.create_task(gather.gather())
        await asyncio.sleep(0.05)
        live["old"] = False
        await gather.gather()
        gate.set()
        await first
        out["older_finishes_last"] = [seen(), cache["ts"] > 0]

        # A page: its forced request joins the refresh that is running, and it
        # asks again, not forced, on every "cache:refreshed" event.
        from logic import events
        from main_pkg import hosts_merge_routes as merge
        told = []
        events.publish = lambda name, *a, **k: told.append(name)
        live["old"] = True
        gate = asyncio.Event(); hold.append(gate)
        await main.api_items(force=True)
        await asyncio.sleep(0.05)
        live["old"] = False
        getattr(gather, sys.argv[1])()
        await main.api_items(force=True)
        gate.set()
        asked = 0
        while True:
            await merge._background_gather_task
            await asyncio.sleep(0)
            if "cache:refreshed" not in told or asked == 5:
                break
            told.clear()
            body = await main.api_items()
            asked += 1
            if not body["cache_refreshing"]:
                break
        out["page"] = [sorted(i["name"] for i in body["items"]), asked]
        return out

    print("RESULT " + json.dumps(asyncio.run(run())))
""")


def _run(tmp_path, how: str) -> dict:
    env = {**os.environ, "DB_PATH": str(tmp_path / "og.db"), "PYTHONIOENCODING": "utf-8",
           "PYTHONPATH": str(ROOT)}
    p = subprocess.run([sys.executable, "-c", _SCRIPT, how], cwd=ROOT, env=env,
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in p.stdout.splitlines() if "RESULT " in ln]
    assert lines, p.stdout[-3000:] + p.stderr[-3000:]
    return json.loads(lines[0].split("RESULT ", 1)[1])


@pytest.mark.parametrize("how", ["invalidate_cache", "mark_cache_stale", "forget_cached_snapshots"])
def test_an_action_that_finishes_during_a_refresh_is_not_lost(tmp_path, how):
    got = _run(tmp_path, how)
    assert got["quiet"] == [["gone", "kept"], True]
    assert got["changed_meanwhile"][1] is False, "a list read before the action was stored as fresh"
    assert got["next"] == [["kept"], True]
    assert got["page"] == [["kept"], 2], "an open page must catch up by itself, and then stop asking"


def test_a_refresh_that_started_earlier_does_not_replace_a_newer_list(tmp_path):
    assert _run(tmp_path, "invalidate_cache")["older_finishes_last"] == [["kept"], True]


def test_nothing_resets_the_timestamp_by_hand():
    """A bare ``_cache["ts"] = 0`` is what a running refresh overwrites."""
    files = [ROOT / "main.py", ROOT / "logic" / "portainer.py", *(ROOT / "main_pkg").glob("*.py")]
    found = [f"{f.name}: {m.group(0)}" for f in files
             for m in re.finditer(r'^\s*_(?:gather_)?cache\["ts"\]\s*=.*$', f.read_text(encoding="utf-8"), re.M)]
    assert not found, "use logic.gather.mark_cache_stale(): " + "; ".join(found)

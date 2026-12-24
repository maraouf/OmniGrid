"""Containers on a directly connected Docker node stay in the list while a
refresh runs.

A refresh stored the Portainer part of the list, then spent seconds reading the
direct nodes over SSH. A page that asked in between got a list without their
containers; with no Portainer set up, an empty one. Two refreshes that
overlapped added the same containers twice.

``logic.db`` reads ``DB_PATH`` at import time, so this runs in a subprocess.
"""
from __future__ import annotations

import json
import os
import pathlib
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
    mode = sys.argv[1]
    cfg = [{"id": "n1", "label": "nas"}]
    nas = {"names": ["nas-a", "nas-b"], "down": False}
    waiting, gates = [], []

    def container(name):
        return {"Id": name * 20, "Names": ["/" + name], "Image": "local/x", "ImageID": "",
                "State": "running", "Status": "Up", "Labels": {}, "Created": 1}

    async def pg(client, path, *a, **k):
        if mode == "unreachable" and live["up"] is False:
            raise OSError("down")
        if path.endswith("/containers/json?all=1"):
            return [container("web")]
        if path.endswith("/nodes"):
            return [{"ID": "s1", "Description": {"Hostname": "swarm1"}, "Status": {"State": "ready"}}]
        return [] if path.endswith(("/services", "/tasks", "/api/stacks")) else {}

    async def one_node(node, ignores):
        names = list(nas["names"])
        if gates:
            waiting.append(1)
            await gates.pop(0).wait()
        if nas["down"]:
            raise OSError("no answer")
        items = [{"id": "ctn:" + n, "name": n, "image": "local/x", "type": "container", "stack": None,
                  "health": "healthy", "current_digest": None, "placements": [], "backend": "docker:n1"} for n in names]
        return items, "nas", {"nas": {"id": "n1", "backend": "docker:n1"}}

    async def no_digest(*a, **k):
        return gather.registry.DigestLookup(None)

    live = {"up": True}
    portainer.pg = pg
    portainer.is_configured = lambda: mode != "only-docker"
    gather.registry.lookup_remote_digest = no_digest
    gather._load_docker_nodes_cfg = lambda: list(cfg)
    gather._gather_one_docker_node = one_node
    cache = gather.get_cache()

    def seen():
        in_stacks = sum(len(s.get("items") or []) for s in cache["stacks"])
        return [sorted(i["name"] for i in cache["items"]), sorted(cache["nodes_info"]), in_stacks]

    async def until(cond):
        while not cond():
            await asyncio.sleep(0.01)

    async def run():
        out = {}
        await gather.gather()
        live["up"] = False
        out["first"] = seen()
        nas["names"] = ["nas-b", "nas-c"]
        gate = asyncio.Event(); gates.append(gate)
        task = asyncio.create_task(gather.gather())
        await until(lambda: waiting)
        out["while_reading"] = seen()
        gate.set(); await task
        out["after"] = seen()

        waiting.clear()
        g1, g2 = asyncio.Event(), asyncio.Event(); gates.extend([g1, g2])
        a = asyncio.create_task(gather.gather()); await until(lambda: len(waiting) == 1)
        b = asyncio.create_task(gather.gather()); await until(lambda: len(waiting) == 2)
        g2.set(); await b; g1.set(); await a
        out["two_at_once"] = seen()

        nas["down"] = True
        await gather.gather()
        out["node_down"] = seen() + [bool(cache["nodes_info"]["nas"].get("_unreachable"))]
        nas["down"] = False
        await gather.gather()
        out["node_back"] = seen() + [bool(cache["nodes_info"]["nas"].get("_unreachable"))]
        cfg.clear()
        await gather.gather()
        out["node_removed"] = seen()
        return out

    print("RESULT " + json.dumps(asyncio.run(run())))
""")


@pytest.mark.parametrize("mode", ["both", "unreachable", "only-docker"])
def test_the_list_is_never_missing_the_direct_nodes(tmp_path, mode):
    env = {**os.environ, "DB_PATH": str(tmp_path / "og.db"), "PYTHONIOENCODING": "utf-8",
           "PYTHONPATH": str(ROOT)}
    p = subprocess.run([sys.executable, "-c", _SCRIPT, mode], cwd=ROOT, env=env,
                       capture_output=True, text=True, encoding="utf-8", timeout=120)
    lines = [ln for ln in p.stdout.splitlines() if "RESULT " in ln]
    assert lines, p.stdout[-3000:] + p.stderr[-3000:]
    got = json.loads(lines[0].split("RESULT ", 1)[1])

    web, swarm = ([], []) if mode == "only-docker" else (["web"], ["swarm1"])

    def full(*nas):
        return [sorted([*nas, *web]), sorted(["nas", *swarm]), len(nas) + len(web)]

    assert got["first"] == full("nas-a", "nas-b")
    assert got["while_reading"] == full("nas-a", "nas-b"), "the old entries stay until the new ones are ready"
    assert got["after"] == full("nas-b", "nas-c")
    assert got["two_at_once"] == full("nas-b", "nas-c"), "listed once each"
    assert got["node_down"] == [web, sorted(["nas", *swarm]), len(web), True]
    assert got["node_back"] == full("nas-b", "nas-c") + [False]
    assert got["node_removed"] == [web, swarm, len(web)]

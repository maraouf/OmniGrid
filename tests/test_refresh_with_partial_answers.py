"""The container list, when Portainer or a node answers only part of the question.

Everything runs against a fake Portainer in its own process; one part of it can
be told to fail, or to answer the way a Docker host without Swarm does.
"""
from __future__ import annotations

import asyncio

import pytest

from logic import gather, registry
from tests.support import run_isolated

FAKE = r'''
import asyncio, json, os, sqlite3, sys, time
sys.path.insert(0, os.getcwd())
import httpx
import main
from logic import gather, portainer, registry, stats
main.init_db()
broken, no_swarm, asked = set(), set(), []

def container(cid, name, node="", **labels):
    c = {"Id": cid * 16, "Names": ["/" + name], "Image": "local/x:1", "ImageID": "img-" + cid,
         "State": "running", "Labels": labels, "Created": 1}
    if node:
        c["Portainer"] = {"Agent": {"NodeName": node}}
    return c

LIVE = {
    "/services": [{"ID": "s1" * 8, "Spec": {"Name": "web", "Mode": {"Replicated": {"Replicas": 1}},
                   "TaskTemplate": {"ContainerSpec": {"Image": "local/web:1@sha256:aa"}, "Networks": [{}]}}}],
    "/tasks": [{"ID": "t1", "ServiceID": "s1" * 8, "NodeID": "n1", "DesiredState": "running",
                "Status": {"State": "running", "Timestamp": "2026-01-01T00:00:00Z"}}],
    "/nodes": [{"ID": "n1", "Spec": {"Role": "manager"}, "Description": {"Hostname": "one"}, "Status": {"State": "ready"}},
               {"ID": "n2", "Spec": {"Role": "worker"}, "Description": {"Hostname": "two"}, "Status": {"State": "ready"}}],
    "/containers/json?all=1": [container("a", "agent", "one"), container("b", "agent", "two")],
    "/api/stacks": [],
}

async def pg(_client, path, agent_target=None):
    part = next((p for p in LIVE if path.endswith(p)), "")
    asked.append((part or path.rsplit("/docker", 1)[-1], agent_target))
    if part in broken:
        raise httpx.ReadTimeout("slow")
    if part in no_swarm:
        req = httpx.Request("GET", "http://p")
        raise httpx.HTTPStatusError("503", request=req, response=httpx.Response(
            503, request=req, json={"message": "This node is not a swarm manager."}))
    return LIVE[part] if part else {}

async def no_digest(*_a, **_k):
    return registry.DigestLookup(None)

portainer.pg, portainer.is_configured = pg, lambda: True
registry.lookup_remote_digest = no_digest
cache = gather.get_cache()
def seen():
    return sorted((i["name"], i.get("node") or "", i["health"]) for i in cache["items"])
def refresh(*parts):
    broken.clear(); broken.update(parts); asked.clear()
    asyncio.run(gather.gather())
    return seen()
'''


def test_one_slow_part_does_not_empty_the_list(tmp_path):
    run_isolated(tmp_path, prelude=FAKE, body=r'''
full = refresh()
assert full == [("agent", "one", "healthy"), ("agent", "two", "healthy"), ("web", "", "healthy")], full
for part in ("/services", "/tasks", "/nodes", "/containers/json?all=1"):
    assert refresh(part) == full, part
    assert set(cache["nodes_info"]) == {"one", "two"}, part
    assert not cache.get("_stale_portainer"), part
assert refresh(*[p for p in LIVE if p != "/api/stacks"]) == full
assert cache["_stale_portainer"] is True
assert refresh() == full and not cache.get("_stale_portainer")
''')


def test_right_after_a_start_an_incomplete_answer_keeps_the_saved_list(tmp_path):
    run_isolated(tmp_path, prelude=FAKE, body=r'''
full = refresh()
gather._last_parts.clear()          # a restart: only the saved list is left
assert refresh("/tasks") == full
assert cache["_stale_portainer"] is True
''')


def test_a_docker_host_without_swarm_still_lists_its_containers(tmp_path):
    run_isolated(tmp_path, prelude=FAKE, body=r'''
no_swarm.update({"/services", "/tasks", "/nodes"})
assert [n for n, *_ in refresh()] == ["agent", "agent"]
assert not cache.get("_stale_portainer")
''')


def test_the_node_portainer_names_is_used_without_asking_around(tmp_path):
    run_isolated(tmp_path, prelude=FAKE, body=r'''
refresh()
assert ("/containers/json?all=1", "one") not in asked, asked
''')


def test_usage_is_measured_when_nobody_is_looking(tmp_path):
    run_isolated(tmp_path, prelude=FAKE, body=r'''
rounds = []
async def measure():
    rounds.append(1)
    if len(rounds) == 3:
        return                        # Portainer didn't answer this time
    stats._stats_cache.update(ts=time.time(), stats={"svc:1": {"has_stats": True, "cpu_percent": len(rounds)}})
stats._gather_stats_impl = measure
async def go():
    out = [[r[2] for r in await stats._measured_rows(300)]]
    for _ in range(3):
        stats._stats_cache["ts"] -= 400     # the next round comes later
        stats._last_written_ts -= 400
        out.append([r[2] for r in await stats._measured_rows(300)])
    await asyncio.gather(stats.gather_stats(), stats.gather_stats())
    return out
assert asyncio.run(go()) == [[1], [2], [], [4]], rounds
assert len(rounds) == 5, "two that ask together share one round"
''')


def service(mode: dict, **extra) -> dict:
    return {"ID": "x", "Spec": {"Mode": mode, "TaskTemplate": {"Placement": extra.pop("placement", {})}}, **extra}


def test_a_finished_job_is_not_a_stopped_service():
    done = {"Status": {"State": "complete"}, "DesiredState": "complete", "JobIteration": {"Index": 7}}
    old = {**done, "JobIteration": {"Index": 6}, "Status": {"State": "failed"}}
    job = service({"ReplicatedJob": {"TotalCompletions": 2}}, JobStatus={"JobIteration": {"Index": 7}})
    assert gather._replica_counts(job, [done, done, old], []) == (2, 2)
    assert gather._replica_counts(job, [old], []) == (0, 2)


def test_a_drained_node_is_not_a_missing_copy():
    nodes = [{"ID": "1", "Spec": {"Availability": "active", "Role": "worker"}, "Status": {"Addr": "10.0.0.1"}},
             {"ID": "2", "Spec": {"Availability": "drain", "Role": "worker"}, "Status": {"Addr": "10.0.0.2"}},
             {"ID": "3", "Spec": {"Availability": "active", "Role": "manager"}, "Status": {"Addr": "10.9.0.3"}}]
    task = {"Status": {"State": "running"}, "DesiredState": "running"}
    everywhere = service({"Global": {}})
    assert gather._replica_counts(everywhere, [task, task], nodes) == (2, 2)
    here = service({"Global": {}}, placement={"Constraints": ["node.ip == 10.0.0.0/24", "node.role != MANAGER"]})
    assert gather._replica_counts(here, [task], nodes) == (1, 1)


def test_two_addresses_are_two_machines():
    rows = [{"id": "192.168.1.9"}, {"id": "docker.example.com"}]
    assert gather._match_hosts_row("192.168.1.5", rows) is None
    assert gather._match_hosts_row("Docker", rows) == rows[1]
    info = {"192.168.1.5": {}}
    gather.apply_host_snapshot_fallback(info, {"192.168.1.9": {"ts": 1, "data": {"host_os": "other"}}})
    assert "host_os" not in info["192.168.1.5"]


@pytest.mark.parametrize("known, status", [(True, "up-to-date"), (False, "update")])
def test_a_registry_that_goes_quiet_halfway_is_not_an_update(monkeypatch, known, status):
    item = {"id": "svc:1", "image": "lib/x:1", "current_digest": "sha256:a", "placements": [{"node": "one"}]}

    async def digest(*_a):
        return registry.DigestLookup("sha256:new", 1.0)

    async def quiet(*_a):
        raise registry.NoAnswer("no answer")

    monkeypatch.setattr(registry, "lookup_remote_digest", digest)
    monkeypatch.setattr(registry, "same_image_for_platforms", quiet)
    monkeypatch.setattr(gather, "_drop_old_checks", lambda: None)
    monkeypatch.setattr(gather, "_last_checks", {"svc:1": {
        "image": "lib/x:1", "current_digest": "sha256:a", "remote_digest": "sha256:a", "status": "up-to-date",
        "digest_checked_ts": 5.0, "digest_differs_other_arch": None}} if known else {})
    asyncio.run(gather._classify_item_status(None, item, {"one": "linux/amd64"}))
    assert item["status"] == status
    assert item["digest_check_error"] == "no answer"


def test_usage_can_be_read_before_anyone_asked_for_a_refresh(tmp_path):
    # The background job had measured, so nothing had to be started for the page:
    # the task it looks at was still empty, and that read as a missing name.
    run_isolated(tmp_path, r'''
from logic import stats
stats._stats_cache.update(ts=time.time(), stats={"svc:1": {"has_stats": True}})
r = c.get("/api/stats")
assert r.status_code == 200, r.text
assert r.json()["stats_refreshing"] is False and r.json()["stats"]
''')

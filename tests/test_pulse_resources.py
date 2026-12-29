"""Pulse v6 sends one `resources` list; read as the old lists it was all zeros.

For at least a week OmniGrid found 20 hosts in every reply and stored nothing,
while Pulse kept its healthy label.
"""
from __future__ import annotations

import asyncio

from logic import host_pulse_sampler, pulse, pulse_resources
from main_pkg import hosts_merge_routes

GIB = 1024 ** 3

# Field names and units as Pulse's own source writes them.
AGENT = {
    "id": "agent-01", "type": "agent", "name": "Web01", "displayName": "Web01", "status": "online",
    "cpu": {"current": 1.2}, "uptime": 86400,
    "memory": {"current": 25.0, "total": 16 * GIB, "used": 4 * GIB, "free": 12 * GIB},
    "disk": {"current": 40.0, "total": 100 * GIB, "used": 40 * GIB, "free": 60 * GIB},
    "network": {"rxBytes": 2048, "txBytes": 1024},
    "identity": {"hostname": "web01.example.com", "ips": ["192.0.2.10"]},
    "agent": {
        "hostname": "web01.example.com", "osName": "debian", "osVersion": "13.8", "platform": "linux",
        "kernelVersion": "6.12.0", "architecture": "amd64", "cpuCount": 8, "loadAverage": [0.5, 0.4, 0.3],
        "disks": [{"mountpoint": "/", "filesystem": "ext4", "total": 100 * GIB, "used": 40 * GIB},
                  {"mountpoint": "/run", "filesystem": "tmpfs", "total": GIB, "used": 0}],
        "networkInterfaces": [{"name": "eth0", "mac": "00:00:5e:00:53:01", "addresses": ["192.0.2.10/24"]}],
    },
}
GUEST = {
    "id": "pve:101", "type": "vm", "name": "db01", "status": "running", "cpu": {"current": 12.5},
    "memory": {"current": 50.0, "total": 8 * GIB, "used": 4 * GIB},
    "proxmox": {"vmid": 101, "nodeName": "pve1", "cpus": 4, "osName": "Ubuntu", "osVersion": "24.04"},
}
CONTAINER = {"id": "ctr-1", "type": "app-container", "name": "web01", "status": "running",
             "cpu": {"current": 77.0}, "memory": {"current": 1.0, "total": GIB, "used": GIB}}
DISK = {"id": "disk-1", "type": "physical_disk", "name": "Virtual disk", "status": "online"}


def _probe(monkeypatch, state):
    async def version(*_):
        return "6.11.0"

    async def fetch(*_):
        return state

    monkeypatch.setattr(pulse, "_fetch_version", version)
    monkeypatch.setattr(pulse, "_fetch_state", fetch)
    return asyncio.run(pulse.probe_pulse("https://pulse.example.com", "tok"))


def test_a_machine_keeps_its_readings(monkeypatch):
    hosts = _probe(monkeypatch, {"resources": [DISK, CONTAINER, GUEST, AGENT]})["hosts"]
    web = pulse.lookup(hosts, "web01.example.com")
    assert web["host_cpu_percent"] == 1.2  # already a percentage: not 120
    assert (web["host_mem_total"], web["host_mem_percent"]) == (16 * GIB, 25.0)
    assert (web["host_disk_used"], web["host_disk_percent"]) == (40 * GIB, 40.0)
    assert web["host_uptime_s"] == 86400
    assert (web["host_cores"], web["host_arch"], web["host_kernel"]) == (8, "x86_64", "6.12.0")
    assert (web["host_os"], web["host_platform"]) == ("debian 13.8", "debian")
    assert [m["n"] for m in web["mounts"]] == ["/"]
    assert web["network_ifaces"][0]["addrs"] == ["192.0.2.10/24"]
    assert (web["pulse_status"], web["pulse_kind"]) == ("up", "")


def test_a_proxmox_guest_is_found_by_name_and_number(monkeypatch):
    hosts = _probe(monkeypatch, {"resources": [GUEST]})["hosts"]
    assert pulse.lookup(hosts, "DB01") is pulse.lookup(hosts, "101")
    guest = hosts["db01"]
    assert (guest["pulse_kind"], guest["pulse_vmid"], guest["pulse_node"]) == ("qemu", 101, "pve1")
    assert "host_disk_total" not in guest, "a figure Pulse did not send must not become 0"


def test_a_container_never_takes_a_machines_name():
    for order in ([CONTAINER, {**AGENT, "name": "web01"}], [{**AGENT, "name": "web01"}, CONTAINER]):
        hosts, machines = pulse_resources.hosts(order)
        assert hosts["web01"]["host_cpu_percent"] == 1.2
        assert machines == ["Web01"]
    assert "Virtual disk" not in pulse_resources.hosts([DISK, AGENT])[0]


def test_a_guest_or_container_never_answers_for_the_server_it_runs_on():
    """Both carry that server's name, as Pulse 6.11 sends them."""
    down = {**AGENT, "status": "offline", "cpu": None, "memory": None, "disk": None, "uptime": None}
    guest = {**GUEST, "identity": {"hostname": "web01.example.com"}}
    container = {**CONTAINER, "name": "proxy", "identity": {"hostname": "web01.example.com"},
                 "docker": {"hostname": "web01.example.com"}}
    hosts, machines = pulse_resources.hosts([container, guest, down])
    assert hosts["web01.example.com"]["pulse_status"] == "down"
    assert "host_cpu_percent" not in hosts["web01.example.com"]
    assert machines == ["db01", "Web01"]
    assert "web01.example.com" not in pulse_resources.hosts([container, guest])[0]


def test_a_reply_without_any_reading_is_an_error_not_a_healthy_source(monkeypatch):
    unknown = [{"id": "a", "type": "agent", "name": "web01", "status": "online", "usage": {"cpuPct": 3}}]
    res = _probe(monkeypatch, {"resources": unknown})
    assert res["hosts"] == {} and "without any readings" in res["error"]
    # The same guard covers the old lists.
    res = _probe(monkeypatch, {"vms": [{"vmid": 1, "name": "a", "type": "qemu", "status": "running"}]})
    assert res["hosts"] == {} and res["error"]


def test_an_empty_pulse_is_not_an_error(monkeypatch):
    assert _probe(monkeypatch, {"resources": []}) == {"hosts": {}, "error": None}


def test_the_old_lists_still_win_when_both_are_sent(monkeypatch):
    old = {"vmid": 101, "name": "db01", "type": "qemu", "status": "running", "cpu": 0.5,
           "maxmem": 8 * GIB, "mem": 2 * GIB}
    hosts = _probe(monkeypatch, {"vms": [old], "resources": [GUEST]})["hosts"]
    assert hosts["db01"]["host_cpu_percent"] == 50.0


def test_the_sampler_stores_the_readings():
    row = host_pulse_sampler._shape_row_for_db("web01", pulse_resources.shape(AGENT), 1000.0)
    assert row == (1000, "web01", 1.2, 16 * GIB, 4 * GIB, 100 * GIB, 40 * GIB, 2048.0, 1024.0)


def test_newer_versions_send_bytes(monkeypatch):
    monkeypatch.setitem(pulse._version_cache, "u", "v6.11.0")
    assert pulse._pulse_uses_bytes("u") is True
    monkeypatch.setitem(pulse._version_cache, "u", "3.9")
    assert pulse._pulse_uses_bytes("u") is False


def _view(monkeypatch, stats, errors=()):
    """One look at a host through the state machine the page uses."""
    recorded, merged, hits = [], {}, []

    async def record(_host, _name, ok, **kw):
        recorded.append((ok, kw.get("error", "")))

    monkeypatch.setattr(hosts_merge_routes, "_record_provider_outcome", record)
    monkeypatch.setattr(hosts_merge_routes, "_is_provider_paused", lambda *_: False)
    asyncio.run(hosts_merge_routes._process_hub_provider(
        name="pulse", h={"id": "web01"}, key="web01", hub_map={"web01": stats}, lookup_fn=pulse.lookup,
        hub_errors={e: "x" for e in errors}, status_field="pulse_status", pause_round_threshold=5,
        merged=merged, providers_hit=hits, active={"pulse"}, counted=set(), has_readings=pulse.has_readings))
    return recorded, hits


def test_a_host_pulse_knows_but_does_not_measure_is_not_shown_as_working(monkeypatch):
    bare = {"id": "a", "type": "agent", "name": "web01", "status": "online"}
    recorded, hits = _view(monkeypatch, pulse_resources.shape(bare))
    assert hits == [] and recorded[0][0] is False and "no readings" in recorded[0][1]
    recorded, hits = _view(monkeypatch, pulse_resources.shape(AGENT))
    assert hits == ["pulse"] and recorded == [(True, "")]


def test_the_name_list_is_printed_once_not_every_round(monkeypatch, capsys):
    pulse._said.clear()
    for _ in range(5):
        hosts = _probe(monkeypatch, {"resources": [AGENT, GUEST]})["hosts"]
        pulse.lookup(hosts, "web01.example.com")
        assert pulse.lookup(hosts, "web02") is None
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("[pulse]")]
    assert len(lines) == 3, lines
    assert "MISS needle='web02'" in lines[-1] and "web01" in lines[-1].lower()

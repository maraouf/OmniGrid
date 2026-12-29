"""Reader for the Pulse v6 reply: one ``resources`` list for everything.

Up to v5 Pulse sent ``nodes`` / ``vms`` / ``containers`` / ``hosts`` /
``dockerHosts``. v6 sends a single list in which a machine, a container, a
storage pool and a physical disk are all entries, told apart by ``type``, and
every figure moved: ``cpu.current`` (0-100), ``memory.used`` / ``.total`` and
``disk.used`` / ``.total`` in bytes, ``network.rxBytes`` / ``.txBytes`` already
per second. Read as the old format, all of it came out as zero.

An entry leaves out what Pulse did not measure, and so do we: a missing figure
is a missing key, never 0.
"""
from __future__ import annotations

import time
from typing import Any, Iterator, Optional

from logic.merge import normalize_arch
from logic.node_exporter import _EXCLUDED_FSTYPES, _EXCLUDED_MOUNT_PREFIXES

# The entries that are machines, best source first: an agent inside the machine
# knows more than the hypervisor's outside view of the same name.
_MACHINE_TYPES = ("agent", "node", "host", "docker-host",
                  "vm", "system-container", "oci-container", "jail")
_SERVER_TYPES = frozenset({"agent", "node", "host", "docker-host"})
_DOWN = frozenset({"offline", "stopped", "down"})
_UP = frozenset({"online", "running", "degraded", "warning"})
_GIB = 1024 ** 3


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if number == number and abs(number) != float("inf") else None


def _facets(entry: dict) -> Iterator[dict]:
    """The parts of an entry that describe the machine itself, best first."""
    for key in ("agent", "docker", "proxmox", "platformData"):
        part = entry.get(key)
        if isinstance(part, dict):
            yield part


def _first(entry: dict, *keys: str) -> Any:
    for part in _facets(entry):
        for key in keys:
            if part.get(key):
                return part[key]
    return None


def _text(entry: dict, *keys: str) -> str:
    value = _first(entry, *keys)
    return value.strip() if isinstance(value, str) else ""


def _used_and_total(metric: dict) -> Optional[tuple[int, int]]:
    total, used, free = (_number(metric.get(k)) for k in ("total", "used", "free"))
    if not total or total < 0:
        return None
    if used is None and free is not None:
        used = total - free
    if used is None:
        return None
    return int(max(0.0, min(used, total))), int(total)


def _mounts(entry: dict) -> list[dict]:
    out = []
    disks = _first(entry, "disks")
    for disk in disks if isinstance(disks, list) else []:
        space = _used_and_total(_dict(disk))
        name = str(_dict(disk).get("mountpoint") or "").strip()
        kind = str(_dict(disk).get("filesystem") or _dict(disk).get("type") or "").lower()
        if not space or not name or kind in _EXCLUDED_FSTYPES or name.startswith(_EXCLUDED_MOUNT_PREFIXES):
            continue
        used, total = space
        out.append({"n": name, "d": total / _GIB, "du": used / _GIB,
                    "dp": 100.0 * used / total, "dr": 0, "dw": 0})
    out.sort(key=lambda m: m["dp"], reverse=True)
    return out


def _proxmox_kind(entry: dict) -> str:
    """What the drawer's Proxmox line calls it; empty for anything Proxmox
    does not run, which hides the line."""
    if not isinstance(entry.get("proxmox"), dict):
        return ""
    return {"vm": "qemu", "system-container": "lxc", "oci-container": "lxc",
            "agent": "node", "node": "node"}.get(str(entry.get("type", "")), "")


def shape(entry: dict) -> dict:
    """One entry as the ``host_*`` fields every provider fills."""
    from logic.pulse import _pulse_net_ifaces

    status = str(entry.get("status") or "").strip().lower()
    os_name, version = _text(entry, "osName", "os"), _text(entry, "osVersion")
    if version and version.lower() not in os_name.lower():
        os_name = f"{os_name} {version}".strip()
    out: dict[str, Any] = {
        "exporter_error": None,
        "pulse_status": "down" if status in _DOWN else "up" if status in _UP else "",
        "pulse_kind": _proxmox_kind(entry),
        "pulse_vmid": int(_number(_first(entry, "vmid")) or 0),
        "pulse_node": _text(entry, "nodeName", "node"),
        "host_os": os_name,
        # `platform` is only "linux"; the distribution is in the OS name.
        "host_platform": os_name.split(" ")[0].lower() or _text(entry, "platform"),
        "host_kernel": _text(entry, "kernelVersion"),
        "host_arch": normalize_arch(arch) if (arch := _text(entry, "architecture")) else "",
        "host_agent": _text(entry, "agentVersion", "dockerVersion"),
        "host_cores": int(_number(_first(entry, "cpuCount", "cpus")) or 0),
        "mounts": _mounts(entry),
        "network_ifaces": _pulse_net_ifaces(
            {"networkInterfaces": _first(entry, "networkInterfaces", "interfaces")}),
    }
    cpu = _number(_dict(entry.get("cpu")).get("current"))
    if cpu is not None:
        out["host_cpu_percent"] = max(0.0, min(cpu, 100.0))
    for name in ("memory", "disk"):
        space = _used_and_total(_dict(entry.get(name)))
        if space:
            used, total = space
            field = "mem" if name == "memory" else "disk"
            out[f"host_{field}_total"], out[f"host_{field}_used"] = total, used
            out["host_mem_avail" if field == "mem" else "host_disk_free"] = total - used
            out[f"host_{field}_percent"] = 100.0 * used / total
    uptime = _number(entry.get("uptime")) or _number(_first(entry, "uptimeSeconds", "uptime"))
    if uptime and uptime > 0:
        out["host_uptime_s"] = int(uptime)
        out["host_boot_ts"] = time.time() - uptime
    load = _first(entry, "loadAverage")
    if isinstance(load, list) and len(load) >= 3 and all(_number(v) is not None for v in load[:3]):
        out["host_load_1m"], out["host_load_5m"], out["host_load_15m"] = (float(v) for v in load[:3])
    # Rates, not counters: they go to the sampler as they are.
    network = entry.get("network")
    if isinstance(network, dict):
        out["pulse_rx_bps"], out["pulse_tx_bps"] = _number(network.get("rxBytes")), _number(network.get("txBytes"))
    return out


def _names(entry: dict) -> list[str]:
    """Every name a host may be mapped to, the readable ones first.

    On a guest or a container, `identity` and `docker` name the server it runs
    ON. Taken as its own, a stopped server showed its container's figures.
    """
    names = [entry.get("displayName"), entry.get("name"), _dict(entry.get("agent")).get("hostname")]
    if entry.get("type") in _SERVER_TYPES:
        names += [_dict(entry.get(part)).get("hostname") for part in ("identity", "docker")]
    names += [_first(entry, "vmid"), entry.get("id")]
    out: list[str] = []
    for name in names:
        text = str(name).strip() if name not in (None, "", 0) else ""
        if text and text not in out:
            out.append(text)
    return out


def hosts(resources: list) -> tuple[dict[str, dict], list[str]]:
    """``(stats by name, the machines' display names)``.

    A container is indexed too, because a host may be mapped to one, but it
    never takes a name from a machine. Disks, pools and images have neither
    CPU nor memory and are left out. When several entries share a name, one
    with readings beats one without, and a running one beats a stopped one.
    """
    from logic.pulse import has_readings

    found = []
    for entry in resources:
        if not isinstance(entry, dict):
            continue
        kind = str(entry.get("type") or "").strip().lower()
        is_machine = kind in _MACHINE_TYPES
        if not is_machine and not (isinstance(entry.get("cpu"), dict) or isinstance(entry.get("memory"), dict)):
            continue
        names = _names(entry)
        if not names:
            continue
        stats = {**shape(entry), "pulse_name": names[0]}
        rank = _MACHINE_TYPES.index(kind) if is_machine else len(_MACHINE_TYPES)
        found.append(((not is_machine, not has_readings(stats), stats["pulse_status"] == "down", rank), names, stats))
    found.sort(key=lambda f: f[0])
    out: dict[str, dict] = {}
    machines: list[str] = []
    for order, names, stats in found:
        if not order[0] and names[0] not in machines:
            machines.append(names[0])
        for name in names:
            out.setdefault(name, stats)
    return out, machines

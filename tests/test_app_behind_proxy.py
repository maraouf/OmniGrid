"""An app's address may be a reverse proxy on another machine; its ports are not there."""
from __future__ import annotations

import inspect

import pytest

from logic import service_sampler as ss
from main_pkg import apps_routes


def _hosts(url: str, ports: list[int], address: str = "docker.example") -> "dict[int, str]":
    chip = {"url": url, "probe": {"enabled": True, "ports": [{"port": p, "protocol": "http"} for p in ports]}}
    target = ss.resolve_chip_probe_target({"id": "docker", "address": address}, 0, chip)
    assert target is not None
    return {sp["port"]: sp["host"] for sp in target["sub_ports"]}


@pytest.mark.parametrize("url, ports, expected", [
    # The proxy answers 443 only; the app's own ports are on its host.
    ("https://app.example", [5050, 5051], {5050: "docker.example", 5051: "docker.example"}),
    # The port of the address itself is checked at the address.
    ("https://app.example", [443, 3000], {443: "app.example", 3000: "docker.example"}),
    ("http://app.example/", [80], {80: "app.example"}),
    ("https://app.example:8443/ui", [8443, 443], {8443: "app.example", 443: "docker.example"}),
    ("", [5050], {5050: "docker.example"}),
])
def test_each_port_is_checked_where_it_is(url, ports, expected) -> None:
    assert _hosts(url, ports) == expected


def test_without_a_host_address_the_url_is_all_there_is() -> None:
    assert _hosts("https://app.example", [5050], address="") == {5050: "app.example"}


def test_no_check_of_a_port_uses_the_target_s_host() -> None:
    """The sampler, "check now" and the debug view each build the address themselves."""
    for mod, wanted in ((ss, 3), (apps_routes, 5)):
        src = inspect.getsource(mod)
        assert "{tgt['host']}:{sp['port']}" not in src and "{parsed_host}:{sp_port}" not in src
        assert src.count("sp['host']") + src.count('sp["host"]') == wanted

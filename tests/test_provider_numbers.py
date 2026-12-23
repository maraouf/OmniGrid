"""Readings that used to be misread, counted twice, or lost altogether."""
import pytest

from logic import beszel, node_exporter, pulse, webmin
from logic.coerce import float_or_none, int_or_none, safe_float, safe_int


def _net(**ifaces):
    text = "".join(f'node_network_{d}_bytes_total{{device="{n}"}} {v}\n'
                   for n, v in ifaces.items() for d in ("receive", "transmit"))
    return node_exporter.parse_network_counters(text)


def test_a_bridge_does_not_count_its_port_again():
    got = _net(eth0=100, br0=100, **{"eth0.10": 40, "bond0": 100})
    assert got["total_rx"] == 100 and len(got["interfaces"]) == 4


def test_a_machine_with_only_a_bridge_still_reports_traffic():
    assert _net(br0=70, eth0=0)["total_rx"] == 70


@pytest.mark.parametrize("text,seconds", [
    ("3 days, 4:05", 3 * 86400 + 4 * 3600 + 5 * 60), ("4:05", 4 * 3600 + 5 * 60),
    ("14 days, 7 hours, 22 min", 14 * 86400 + 7 * 3600 + 22 * 60), ("99", 99), ("", 0)])
def test_webmin_uptime(text, seconds):
    assert webmin._parse_uptime_s(text) == seconds


@pytest.mark.parametrize("text,size", [
    ("1,024 MB", 1024 * 1024 ** 2), ("10,5 GB", int(10.5 * 1024 ** 3)),
    ("1,234.5 KB", int(1234.5 * 1024)), ("1,234,567 B", 1234567), ("7 GB", 7 * 1024 ** 3)])
def test_webmin_sizes(text, size):
    assert webmin._parse_bytes(text) == size


def test_one_nan_does_not_lose_the_reading():
    for num in (beszel._num, pulse._num, webmin._num):
        assert num(float("nan")) == 0.0 == num(float("inf"))
    assert safe_int(float("inf"), 3) == 3 and int_or_none(float("nan")) is None
    assert safe_float("inf", 1.0) == 1.0 and float_or_none("nan") is None
    assert _net(eth0=100, eth1="NaN")["total_rx"] == 100

"""A device that is switched off is not an error in the log.

A scan of one gets a mix of timeouts and "no route to host". The summary line
printed the exception's type name (``oserror_OSError=75``), and Admin → Logs
colours any line with such a word red: 49 red lines a night for phones, plugs
and travel routers that were off or away.
"""
from __future__ import annotations

import asyncio
import errno
import socket

import pytest

from logic import port_scanner
from logic.logs import _severity_for

_IPV4 = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.0.2.10", 0))]


def _scan(monkeypatch, capsys, answers, **kw):
    """Scan one port per answer; an answer is what opening that port raises."""
    by_port = dict(enumerate(answers, start=1))

    async def resolve(*_a, **_kw):
        return _IPV4

    async def connect(_host, port, **_kw):
        raise by_port[port]

    async def run():
        monkeypatch.setattr(asyncio.get_running_loop(), "getaddrinfo", resolve)
        monkeypatch.setattr(port_scanner.asyncio, "open_connection", connect)
        return await port_scanner.scan_host("phone.example.com", list(by_port), timeout_s=0.1, **kw)

    result = asyncio.run(run())
    lines = [ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("[port_scanner]")]
    assert lines
    return result, lines


def test_a_switched_off_device_is_a_normal_line_that_says_so(monkeypatch, capsys):
    no_route = OSError(errno.EHOSTUNREACH, "No route to host")
    result, lines = _scan(monkeypatch, capsys, [no_route, asyncio.TimeoutError(), no_route])
    assert "timeout=1, unreachable=2" in lines[0]
    assert "no answer on any port" in lines[0]
    assert [_severity_for(ln, "stdout") for ln in lines] == ["INFO"]
    assert result["error"] is None
    assert not any(p.get("open") for p in result["ports"])


def test_a_device_that_refuses_is_on_so_the_line_does_not_say_off(monkeypatch, capsys):
    _, lines = _scan(monkeypatch, capsys, [ConnectionRefusedError(), asyncio.TimeoutError()])
    assert "refused=1, timeout=1" in lines[0]
    assert "no answer" not in lines[0]


def test_the_line_for_a_port_of_interest_is_normal_too(monkeypatch, capsys):
    _, lines = _scan(monkeypatch, capsys, [OSError(errno.EHOSTUNREACH, "No route to host")],
                     diagnostic_ports={1, 9})
    assert len(lines) == 3
    assert {_severity_for(ln, "stdout") for ln in lines} == {"INFO"}


@pytest.mark.parametrize("error, reason", [
    (OSError(errno.ENETUNREACH, "x"), "unreachable"),
    (OSError(errno.EADDRNOTAVAIL, "x"), "eaddrnotavail"),
    (OSError("Multiple exceptions: a, b"), "network"),
])
def test_every_network_answer_has_a_plain_name(monkeypatch, capsys, error, reason):
    _, lines = _scan(monkeypatch, capsys, [error])
    assert f"reasons={reason}=1" in lines[0]
    assert _severity_for(lines[0], "stdout") == "INFO"

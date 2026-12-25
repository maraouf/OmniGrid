"""A value an SNMP device doesn't have is missing, not zero.

Uses the reply objects pysnmp itself hands over: their printed form is a
sentence, and a filter that compared it with "noSuchObject" let them through.
"""
from __future__ import annotations

import asyncio

import pytest

from logic import snmp

rfc1902 = pytest.importorskip("pysnmp.proto.rfc1902")
rfc1905 = pytest.importorskip("pysnmp.proto.rfc1905")

IDLE = snmp._OID_UCD_SS_CPU_IDLE
MEM = snmp._OID_UCD_MEM_TOTAL_REAL
ABSENT = [rfc1905.noSuchObject, rfc1905.noSuchInstance, rfc1905.endOfMibView, rfc1902.Null("")]


def get(monkeypatch, replies: dict) -> dict:
    async def answer(*_a, **_k):
        return None, 0, 0, list(replies.items())
    monkeypatch.setattr(snmp, "getCmd", answer)
    return asyncio.run(snmp._snmp_get(None, None, None, list(replies)))


@pytest.mark.parametrize("absent", ABSENT, ids=lambda v: type(v).__name__)
def test_a_device_without_a_cpu_value_shows_no_cpu(monkeypatch, absent):
    got = get(monkeypatch, {IDLE: absent, MEM: rfc1902.Integer32(1024)})
    assert list(got) == [MEM]
    assert "host_cpu_percent" not in snmp.extract_vendor_info({"ucd_mem_cpu": got})


@pytest.mark.parametrize("idle, cpu", [(0, 100.0), (86, 14.0), (100, 0.0)])
def test_a_real_value_still_counts_zero_included(monkeypatch, idle, cpu):
    got = get(monkeypatch, {IDLE: rfc1902.Integer32(idle)})
    assert snmp.extract_vendor_info({"ucd_mem_cpu": got})["host_cpu_percent"] == cpu


def test_an_empty_reply_is_not_a_cpu_reading():
    empty = rfc1902.OctetString("")
    assert "host_cpu_percent" not in snmp.extract_vendor_info({"ucd_mem_cpu": {IDLE: empty}})
    assert "host_cpu_percent" not in snmp.extract_vendor_info({"cisco_cpu": {"1.1": empty}})
    assert snmp.extract_cpu_percent({"1.1": empty}) == {}
    assert snmp.extract_cpu_percent({"1.1": empty, "1.2": rfc1902.Integer32(6)})["host_cpu_per_core"] == [6]


def test_a_walk_skips_what_is_absent(monkeypatch):
    async def rows(*_a, **_k):
        yield None, 0, 0, [("1.3.6.1.1", rfc1902.Integer32(7)), ("1.3.6.1.2", rfc1905.noSuchInstance)]
    monkeypatch.setattr(snmp, "bulkWalkCmd", rows)
    monkeypatch.setattr(snmp, "ObjectType", lambda *_a: None)
    monkeypatch.setattr(snmp, "ObjectIdentity", lambda *_a: None)
    monkeypatch.setattr(snmp, "ContextData", lambda: None)
    assert list(asyncio.run(snmp._snmp_walk(None, None, None, "1.3.6.1"))) == ["1.3.6.1.1"]

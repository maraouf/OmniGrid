"""An empty chart on a host's page says why it is empty."""
from __future__ import annotations

import json
import pathlib
import re

from tests.support import run_isolated, run_page

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_a_time_without_a_reply_is_in_the_ping_history(tmp_path) -> None:
    """It was left out, so a silent host looked like one that was never asked."""
    out = json.loads(run_isolated(tmp_path, """
import asyncio, json, time
from logic import schema
from logic.db import db_conn
import main
from main_pkg.hosts_ssh_routes import api_hosts_ping_history as history
schema.init_db()
now = int(time.time())
with db_conn() as c:
    for m in range(1, 1440, 5):
        for host, alive in (("silent", 0), ("half", m > 720)):
            c.execute("INSERT INTO ping_samples (ts, host_id, alive, rtt_ms, loss_pct) VALUES (?, ?, ?, ?, ?)",
                      (now - m * 60, host, int(alive), 5.0 if alive else None, 0 if alive else 100))
    c.commit()
def shape(host):
    p = asyncio.run(history(host, 24, _admin=None))["points"]
    return [len(p) > 100, round(sum(x["loss_pct"] for x in p) / len(p) / 10) * 10, p[-1]["alive"], p[-1]["rtt_ms"], p[-1]["ts"] > now - 1200]
print("OUT" + json.dumps([shape("silent"), shape("half")]))
""").split("OUT")[1])
    assert out == [[True, 100, False, None, True], [True, 50, False, None, True]]


def test_the_reason_is_the_right_one(tmp_path) -> None:
    out = run_page(tmp_path, """
    const {page} = make({answer: () => ({})});
    const now = Math.floor(Date.now() / 1000), say = (h, kind) => { const e = page.hostChartEmpty(h, kind); return [e.text.split('.').pop(), e.busy]; };
    const up = {id: 'a', status: 'up'}, down = {id: 'a', status: 'down'};
    const none = Array.from({length: 5}, (_, i) => ({t: now - 600 * i, rtt: null, alive: false, loss_pct: 100}));
    const log = [say(up, 'ping')];
    page.hostHistory['ping:a'] = {series: none, loadedAt: 1};
    log.push(say(down, 'ping'), page.hostChart('ping:a', 'rtt'), page.hostPingWindowLoss('ping:a'));
    page.hostHistory['ping:a'] = {series: [], loadedAt: 1};
    log.push(say(down, 'ping'), say(up, 'ping'));
    page.hostHistory.a = {series: [{t: now - 60, cpu: 5}, {t: now, cpu: 6}], loadedAt: 1};
    log.push(say(up, 'host'), Boolean(page.hostChart('a', 'cpu')), page.hostChart('a', 'gpu'));
    page.hostSnmpHistory.a = {points: [{}], loadedAt: 1};
    log.push(say(up, 'snmp'), say(down, 'snmp'));
    page.hostHistory['ping:a'] = {series: [{alive: true, loss_pct: 20}, {alive: false, loss_pct: 100}], loadedAt: 1};
    log.push(page.hostPingWindowLoss('ping:a'));
    done(log);
    """)
    assert out == [["section", True], ["empty_no_reply", False], None, 100, ["empty_silent", False], ["collecting_data", True],
                   ["empty_none", False], True, None, ["collecting_data", True], ["empty_silent", False], 60]


def test_no_chart_claims_to_be_collecting_by_itself() -> None:
    html = re.sub(r"<!--.*?-->", "", (ROOT / "static/index.html").read_text(encoding="utf-8"), flags=re.S)
    blocks = re.findall(r'<div class="collecting-block">.*?</template>', html, flags=re.S)
    assert len(blocks) > 20 and not [b for b in blocks if "loading.collecting_data" in b]


def _end_of_call(text: str, start: int) -> int:
    depth = 0
    for i in range(text.index("(", start), len(text)):
        depth += (text[i] == "(") - (text[i] == ")")
        if not depth:
            return i + 1
    raise AssertionError(text[start:start + 60])


def test_a_chart_without_readings_breaks_nothing() -> None:
    """`hostChart` is null then: each use sits behind a check for that very chart, or allows for null."""
    html = re.sub(r"<!--.*?-->", "", (ROOT / "static/index.html").read_text(encoding="utf-8"), flags=re.S)
    around: list = []
    uses, loose = 0, []
    for token in re.finditer(r'<template\b(?:[^>"]|"[^"]*")*>|</template>|"[^"<]*hostChart\([^"]*"', html):
        text = token[0]
        if text == "</template>":
            around.pop()
            continue
        if text.startswith("<template"):
            around.append(text)
            continue
        for call in re.finditer(r"hostChart\(", text):
            end = _end_of_call(text, call.start())
            key = re.search(r", '(?P<key>\w+)'", text[call.start():end])
            if text[end] != "." or not key:
                continue
            uses += 1
            checks = (rf"hostChart\([^']*'{key['key']}'", rf"hostChartMax\([^\[]*\['{key['key']}'\]\) > 0")
            if not any(re.search(c, tag) for tag in around for c in checks):
                loose.append(text[call.start():end])
    assert uses > 20 and not loose

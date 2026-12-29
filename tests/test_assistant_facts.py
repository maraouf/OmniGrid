"""What the assistant is told about the hosts, and how its lists are shown."""
from __future__ import annotations

import contextlib
import json
import sqlite3

from logic import ai, ai_extras, reachability
from tests.support import run_page

NOW = 1_800_000_000


def test_the_fullest_disk_of_the_fleet_is_never_cut_off(tmp_path) -> None:
    """Thirty hosts were described, by name: a full one late in the list was not there."""
    out = run_page(tmp_path, """
    const {page} = make({answer: () => ({})});
    const up = (id, disk, more = {}) => ({id, status: 'up', disk_percent: disk, mem_percent: 10, cpu_percent: 1, ...more});
    page.hosts = [...Array.from({length: 60}, (_, i) => up('a' + String(i).padStart(2, '0'), 20)),
      up('zfull', 92.87, {uptime_s: 86400}), up('zmem', 5, {mem_percent: 97}),
      {id: 'gone', status: 'down', disk_percent: 99, no_answer_for_s: 172800, no_answer_capped: false,
        _stale_fields: ['host_ping_rtt_ms'], _stale_ts: Date.now() / 1000 - 700,
        provider_pause_state: {http_probe: {paused: true, paused_at: Math.floor(Date.now() / 1000) - 3600}}}];
    const c = page._buildAiPaletteContext();
    done({first: c.hosts.slice(0, 3), highest: c.hosts_highest, count: c.hosts.length, ctx: c});
    """)
    gone, mem, full = out["first"]
    assert (gone["id"], mem["id"], full["id"]) == ("gone", "zmem", "zfull") and out["count"] == 30
    assert full["uptime_s"] == 86400
    assert gone["no_answer_for_s"] == 172800 and abs(gone["paused_for_s"] - 3600) < 5
    assert out["highest"]["disk"][0] == {"id": "zfull", "pct": 92.9}, "a host that is off has no current figure"
    prompt = ai_extras.build_palette_user_prompt("how are we doing today?", json.loads(json.dumps(out["ctx"])))
    assert "disk: zfull 92.9%" in prompt and "memory: zmem 97%" in prompt
    assert "NEVER give it as" in ai.PALETTE_SYSTEM_PROMPT


def test_a_silent_host_knows_when_it_last_answered(monkeypatch) -> None:
    conn = sqlite3.connect(":memory:")
    conn.executescript("""CREATE TABLE ping_samples (ts INTEGER, host_id TEXT, alive INTEGER);
        CREATE TABLE host_http_samples (ts INTEGER, host_id TEXT, url TEXT, status_code INTEGER);""")
    conn.executemany("INSERT INTO ping_samples VALUES (?, ?, ?)", [
        (NOW - 10, "laptop", 0), (NOW - 70, "laptop", 0), (NOW - 130, "laptop", 1),
        (NOW - 10, "never", 0), (NOW - 6000, "never", 0),
        (NOW - 10, "web", 0), (NOW - 10, "fine", 1)])
    conn.execute("INSERT INTO host_http_samples VALUES (?, 'web', 'https://a', 200)", (NOW - 10,))

    @contextlib.contextmanager
    def fake_conn():
        yield conn

    import logic.ping_sampler as ps
    monkeypatch.setattr(reachability, "db_conn", fake_conn)
    monkeypatch.setattr(reachability.tuning, "tuning_int", lambda _k: 7)
    monkeypatch.setattr(reachability.tuning, "resolve_provider_interval", lambda _k: 60)
    monkeypatch.setattr(ps, "sample_interval_seconds", lambda: 60)
    monkeypatch.setattr(reachability, "_cache", {"ts": 0.0, "map": {}, "building": False, "silent": {}})
    reachability._build(NOW)
    said = {h: tuple(reachability.silence(h, NOW).values()) for h in ("laptop", "never", "web", "fine", "other")}
    assert said == {"laptop": (130, False), "never": (6000, True), "web": (0, False),
                    "fine": (0, False), "other": (0, False)}


def test_a_list_inside_a_list_stays_inside_it(tmp_path) -> None:
    out = run_page(tmp_path, """
    const {page} = make({answer: () => ({})});
    const html = t => page._renderAiAnswerMd(t).replaceAll(' class="ai-resp-list"', '');
    done({nested: html('- a\\n  - b\\n    - c\\n- d\\ntext'), mixed: html('1. a\\n   - b\\n2. c'),
      plain: html('* a\\n* b'), change: html('- a\\n1. b'), odd: html('  - a\\n- b')});
    """)
    assert out["nested"] == "<ul><li>a<ul><li>b<ul><li>c</li></ul></li></ul></li><li>d</li></ul>text"
    assert out["mixed"] == "<ol><li>a<ul><li>b</li></ul></li><li>c</li></ol>"
    assert out["plain"] == "<ul><li>a</li><li>b</li></ul>"
    assert out["change"] == "<ul><li>a</li></ul><ol><li>b</li></ol>"
    for text in out.values():
        assert text.count("<li>") == text.count("</li>") and text.count("<ul>") == text.count("</ul>")

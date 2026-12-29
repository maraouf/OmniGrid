"""Three log lines that repeated, or named the wrong place."""
from __future__ import annotations

import asyncio
import ssl
import threading

from logic import beszel, db, host_pulse_sampler, registry, tls
from logic.log_gate import OnChange


def test_a_gate_opens_on_change_and_stays_bounded():
    gate = OnChange(cap=3)
    assert [gate.changed("a", s) for s in (None, None, "x", "x", None)] == [True, False, True, False, True]
    for i in range(10):
        gate.changed(i, 1)
    assert len(gate) == 3


def test_a_host_without_readings_is_reported_once_until_it_recovers(capsys):
    host_pulse_sampler._said.clear()
    empty, full = {"host_cpu_percent": 0}, {"host_cpu_percent": 3.0}
    for stats in (empty, empty, full, empty, empty):
        host_pulse_sampler._shape_row_for_db("h1", stats, 1.0)
    assert capsys.readouterr().out.count("skip-empty h1") == 2


def test_the_extra_disk_line_is_said_once_per_system(monkeypatch, capsys):
    """Which system came first differed from round to round, and one that has
    extra disks re-armed the warning for one that has none: 115 lines a day."""
    beszel._efs_diag_last.clear()
    rows = {"sys-a": {"efs": {"sdb": {"d": 10, "du": 1}}}, "sys-b": {}}
    order = ["sys-a", "sys-b"]

    def answer(value):
        async def fetch(*_args, **_kw):
            return value() if callable(value) else value
        return fetch

    monkeypatch.setattr(beszel, "_get_token", answer("t"))
    monkeypatch.setattr(beszel, "_fetch_systems", answer([]))
    monkeypatch.setattr(beszel, "_fetch_systemd_services", answer([]))
    monkeypatch.setattr(beszel, "_fetch_latest_stats", answer(lambda: {s: rows[s] for s in order}))
    for _ in range(6):
        asyncio.run(beszel.probe_hub("https://hub.example.com", "i", "p", timeout=1))
        order.reverse()
    said = [ln for ln in capsys.readouterr().out.splitlines() if "extra disks" in ln]
    assert len(said) == 2, said
    rows["sys-b"] = {"efs": {"sdc": {"d": 10, "du": 1}}}
    asyncio.run(beszel.probe_hub("https://hub.example.com", "i", "p", timeout=1))
    assert "sys-b" in capsys.readouterr().out, "a changed setting must be said again"


def test_a_slow_statement_in_a_worker_thread_names_our_code():
    seen = []
    # `WriteBatch.apply` is handed straight to the thread: nothing of ours is
    # above db.py on that stack, and the line used to name Python's thread file.
    code = compile("def apply(resolve, seen):\n    seen.append(resolve())\n", "/app/logic/db.py", "exec")
    scope: dict = {}
    exec(code, scope)
    worker = threading.Thread(target=scope["apply"], args=(db._resolve_caller_site, seen))
    worker.start()
    worker.join()
    assert seen[0].startswith("logic/db.py:apply:"), seen


def test_the_owners_registry_is_checked_against_the_system_cas_too(monkeypatch):
    """Its certificate comes from the home network's own CA, which only the
    operating system's list knows; release notes failed on it."""
    asked = []
    real = tls.shared_context

    async def spy(name):
        asked.append(name)
        return await real(name)

    async def no_labels(_client, _image):
        return {}

    monkeypatch.setattr(registry, "shared_context", spy)
    monkeypatch.setattr(registry, "_fetch_image_config_labels", no_labels)
    for verify, kind in ((True, "public+system"), (False, "unverified")):
        asked.clear()
        registry._release_notes_cache.clear()
        monkeypatch.setattr(registry, "verify_tls_for", lambda _reg, v=verify: v)
        asyncio.run(registry.get_release_notes("registry.example.com/team/app:1"))
        assert asked[0] == kind
        assert "http" in asked[1:], "other sites must still be checked the usual way"
    assert asyncio.run(real("public+system")).verify_mode == ssl.CERT_REQUIRED

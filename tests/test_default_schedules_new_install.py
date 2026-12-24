"""A new install must end up with its default schedules.

Both helpers insert a row on their own connection and then store a "done" flag
through ``set_setting``, which opens another one. The first still held the
write lock, so the second waited out ``busy_timeout`` and failed with "database
is locked", and the insert was undone. It failed the same way every time: the
sample prune and the Swarm agent check never appeared, and every refresh and
every boot waited for the lock again.

``logic.db`` reads ``DB_PATH`` at import time, so this runs in a subprocess.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import textwrap

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]

_SCRIPT = textwrap.dedent("""
    import json, threading
    import main
    from logic import gather, portainer, schedules
    from logic.db import db_conn, get_setting

    main.init_db()
    portainer.is_configured = lambda: True

    def rows():
        with db_conn() as c:
            return {r["name"]: r["enabled"] for r in c.execute("SELECT name, enabled FROM schedules")}

    def seed(nodes):
        with db_conn() as c:
            schedules.seed_default_schedules(c, nodes)

    def agent():
        with db_conn() as c:
            return schedules.bootstrap_swarm_agent_health_schedule(c)["status"]

    out = {}
    seed([])                                     # at boot, before any node is known
    out["boot"] = [rows(), get_setting("default_schedules_seeded")]
    out["agent"] = [agent(), get_setting("swarm_autoheal_bootstrap_done")]

    gather.get_cache()["nodes"] = {"id1": "node1"}   # the first refresh found a node
    threads = [threading.Thread(target=seed, args=(["node1"],)) for _ in range(3)]
    [t.start() for t in threads]; [t.join() for t in threads]
    gather._seed_default_schedules_after_first_gather()
    out["refresh"] = [rows(), get_setting("default_schedules_seeded"), gather._default_schedules_seeded]

    with db_conn() as c:
        c.execute("DELETE FROM schedules")
    gather._default_schedules_seeded = False         # the next boot
    seed([]); gather._seed_default_schedules_after_first_gather()
    out["deleted"] = [rows(), agent()]
    print("RESULT " + json.dumps(out))
""")


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    d = tmp_path_factory.mktemp("seed")
    env = {**os.environ, "DB_PATH": str(d / "og.db"), "ENV_FILE_PATH": str(d / "no-such.env"),
           "PYTHONIOENCODING": "utf-8"}
    done = subprocess.run([sys.executable, "-c", _SCRIPT], cwd=ROOT, env=env, capture_output=True,
                          text=True, encoding="utf-8", timeout=180, check=False)
    text = done.stdout + done.stderr
    line = next((ln for ln in text.splitlines() if "RESULT " in ln), None)
    assert line, text[-3000:]
    return json.loads(line.split("RESULT ", 1)[1]), text


def test_every_default_schedule_is_created(result):
    out, text = result
    assert out["boot"] == [{"Refresh fleet cache": 1}, ""]
    assert out["agent"] == ["created", "true"]
    assert out["refresh"] == [
        {"Refresh fleet cache": 1, "Swarm agent health (auto)": 1, "Prune node1": 0}, "true", True]
    assert "database is locked" not in text


def test_a_deleted_default_schedule_stays_deleted(result):
    out, _ = result
    assert out["deleted"] == [{}, "skipped_already_done"]

"""A brand-new install must be able to create its database.

Two faults only a FRESH database showed (an existing one already had the
column and the rows, so the live deployment never noticed):

* ``idx_history_actor_ts`` was created in the CREATE TABLE script, before the
  ``ADD COLUMN actor`` that comes after it, so the whole script failed with
  "no such column: actor" and the app booted into its config-error page.
* The built-in Apps catalog was seeded on a second connection while
  ``init_db``'s own connection still held an open write transaction; the seed
  waited out busy_timeout and skipped with "database is locked", leaving the
  catalog empty.

``logic.db`` reads ``DB_PATH`` at import time, so each run is a subprocess.
"""
from __future__ import annotations

import os
import pathlib
import sqlite3
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]


def _init(db: pathlib.Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["DB_PATH"] = str(db)
    env["ENV_FILE_PATH"] = str(db.parent / "no-such.env")
    return subprocess.run(
        [sys.executable, "-c", "from logic import schema; schema.init_db(); schema.init_db()"],
        cwd=ROOT, env=env, capture_output=True, text=True, timeout=180, check=False,
    )


def test_init_db_builds_a_fresh_database_and_reruns_cleanly(tmp_path):
    db = tmp_path / "fresh.db"
    out = _init(db)
    assert out.returncode == 0, out.stderr[-2000:]
    assert "database is locked" not in out.stdout
    c = sqlite3.connect(db)
    try:
        cols = {r[1] for r in c.execute("PRAGMA table_info(history)")}
        assert "actor" in cols
        idx = c.execute("SELECT 1 FROM sqlite_master WHERE name='idx_history_actor_ts'").fetchone()
        assert idx, "the actor index must still be created, just after the column"
        n = c.execute("SELECT COUNT(*) FROM service_catalog").fetchone()[0]
        assert n > 0, "the built-in Apps catalog was not seeded on a fresh install"
    finally:
        c.close()


def test_every_template_has_its_icon_and_apache_is_one_of_them():
    from logic.service_catalog import _BUILTIN
    missing = [x["slug"] for x in _BUILTIN if not (ROOT / "static" / "img" / "icons" / f"{x['icon']}.svg").exists()]
    assert missing == []
    apache = next(x for x in _BUILTIN if x["slug"] == "apache")
    assert [(p["port"], p["protocol"]) for p in apache["default_ports"]] == [(80, "http"), (443, "https")]

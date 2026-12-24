"""Shared helper: run a check in its own process against a throwaway database.

``logic.db`` reads ``DB_PATH`` at import time, so anything that touches the
database can't share the test runner's process.
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]

# Every isolated script starts with a real, signed-in admin. `J` posts JSON
# with the CSRF header; `sql` runs one statement on a separate connection.
PRELUDE = r'''
import asyncio, json, os, sqlite3, sys, time
sys.path.insert(0, os.getcwd())
from logic import schema
schema.init_db()
from fastapi.testclient import TestClient
import main
PW = "test-password-1"
c = TestClient(main.app)
c.post("/api/local-auth/bootstrap", data={"username": "admin1", "password": PW})
c.post("/api/local-auth/login", data={"username": "admin1", "password": PW})
c.get("/api/me")
H = {"X-CSRF-Token": c.cookies.get("og_csrf") or ""}
def J(method, url, body=None):
    return c.request(method, url, json=body, headers=H)
def sql(q, *a):
    db = sqlite3.connect(os.environ["DB_PATH"], timeout=10)
    try:
        rows = db.execute(q, a).fetchall(); db.commit(); return rows
    finally:
        db.close()
'''


def run_isolated(tmp_path: pathlib.Path, body: str, *, prelude: str = PRELUDE,
                 env: dict | None = None) -> str:
    """Run ``prelude + body`` in a fresh process; fail with its output."""
    script = tmp_path / "check.py"
    script.write_text(prelude + body, encoding="utf-8")
    full_env = {**os.environ, "DB_PATH": str(tmp_path / "t.db"),
                "ENV_FILE_PATH": str(tmp_path / "none.env"),
                "SESSION_SECRET": "test-secret", "PYTHONIOENCODING": "utf-8", **(env or {})}
    r = subprocess.run([sys.executable, str(script)], cwd=ROOT, env=full_env,
                       capture_output=True, encoding="utf-8", errors="replace", timeout=180)
    assert r.returncode == 0, (r.stdout + r.stderr)[-3000:]
    return r.stdout


def run_page(tmp_path: pathlib.Path, js: str, env: dict | None = None):
    """Run ``js`` against the page's real component in Node (see page_env.mjs)
    and return what it hands to ``done(...)``. Skipped where Node isn't there."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    script = tmp_path / "page_check.mjs"
    helper = (ROOT / "tests" / "page_env.mjs").as_uri()
    script.write_text(f"import {{make, done}} from {json.dumps(helper)};\n{js}", encoding="utf-8")
    r = subprocess.run([node, str(script)], cwd=ROOT, env={**os.environ, **(env or {})},
                       capture_output=True, encoding="utf-8", errors="replace", timeout=180)
    line = next((x for x in r.stdout.splitlines() if x.startswith("RESULT ")), None)
    assert line, (r.stdout + r.stderr)[-3000:]
    return json.loads(line[len("RESULT "):])

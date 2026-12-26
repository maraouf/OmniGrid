"""A deploy that can't sign in to the image registry says why, without the token.

Runs the real lines of deploy.yml in bash, with a stand-in for docker.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
BASH = shutil.which("bash")
pytestmark = pytest.mark.skipif(BASH is None, reason="needs bash")
TOKEN = "s3cret*token"


def _steps() -> list[dict]:
    text = (ROOT / ".forgejo/workflows/deploy.yml").read_text(encoding="utf-8")
    return yaml.safe_load(text)["jobs"]["deploy"]["steps"]


def _login(answers: str) -> subprocess.CompletedProcess:
    run = next(s["run"] for s in _steps() if s.get("id") == "deploy")
    start = run.index('echo "[deploy] login to')
    part = run[start:run.index("# Ensure logout runs", start)]
    script = f"""set -eu
REGISTRY_TOKEN='{TOKEN}'; REGISTRY_HOST=registry.example.com; REGISTRY_USER=me
sleep() {{ :; }}
docker() {{ read -r got || true; [ "$got" = "$REGISTRY_TOKEN" ] || echo "wrong token sent"; {answers}; }}
{part}
echo SIGNED-IN
"""
    assert BASH
    return subprocess.run([BASH, "-c", script], capture_output=True, encoding="utf-8", timeout=60)


def test_a_refused_token_is_named_once_and_never_shown() -> None:
    r = _login(f"echo 'Error response: unauthorized for {TOKEN}' >&2; return 1")
    assert r.returncode == 1 and "SIGNED-IN" not in r.stdout
    assert r.stdout.count("attempt") == 1, r.stdout
    assert "unauthorized for ***" in r.stdout
    assert "DEPLOY_ERROR=The registry refused REGISTRY_TOKEN" in r.stdout
    assert TOKEN not in r.stdout + r.stderr


def test_a_network_fault_is_tried_again_and_then_reported() -> None:
    r = _login("echo 'dial tcp: i/o timeout' >&2; return 1")
    assert r.returncode == 1 and r.stdout.count("i/o timeout") == 3
    assert "DEPLOY_ERROR=Could not sign in to the registry registry.example.com" in r.stdout


def test_a_warning_on_success_does_not_stop_the_deploy() -> None:
    r = _login("echo 'WARNING! stored unencrypted' >&2; return 0")
    assert r.returncode == 0 and "SIGNED-IN" in r.stdout, r.stdout + r.stderr
    assert "attempt" not in r.stdout


def test_the_failure_message_carries_the_reason() -> None:
    notify = next(s["run"] for s in _steps() if s["name"].startswith("Notify on failure"))
    assert "^DEPLOY_ERROR=" in notify

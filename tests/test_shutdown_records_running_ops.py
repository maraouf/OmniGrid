"""A restart must not lose the job it cuts off.

An open page holds a live connection that never ends by itself, so the web
server never reached its own shutdown and Docker killed it: an update that was
running left no History entry and its download job stayed behind.
"""
from __future__ import annotations

import json

from tests.support import ROOT, run_isolated


def test_an_op_cut_off_by_a_restart_is_in_history(tmp_path):
    run_isolated(tmp_path, r'''
import httpx, socket, uvicorn
from logic import ops
cleaned = []

async def job(op, *_a):
    try:
        await asyncio.sleep(600)
    finally:
        await asyncio.sleep(0.5)          # removing the download job
        cleaned.append(op.target_name)
        ops.persist_history(op)

async def scenario():
    from main_pkg import ops_routes
    ops_routes._do_restart_service = job
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(main.app, port=port, log_level="error", timeout_graceful_shutdown=1))
    run = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.1)
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", timeout=60) as cl:
        await cl.post("/api/local-auth/login", data={"username": "admin1", "password": PW})
        await cl.get("/api/me")
        async def page():
            try:
                async with cl.stream("GET", "/api/events") as r:
                    async for _ in r.aiter_bytes():
                        pass
            except httpx.HTTPError:
                pass
        open_page = asyncio.create_task(page())
        r = await cl.post("/api/restart/service/from-a-request", headers={"X-CSRF-Token": cl.cookies["og_csrf"]})
        assert r.status_code == 200, r.text
        main.spawn_background_task(job(ops.new_op("restart_service", "scheduled", "scheduled")), label="t")
        await asyncio.sleep(0.5)
        assert len([o for o in ops.ops.values() if o.status == "running"]) == 2
        server.should_exit = True
        began = time.monotonic()
        await asyncio.wait_for(run, 25)
        print("stopped in", round(time.monotonic() - began, 1))
        await open_page

asyncio.run(scenario())
rows = sql("SELECT status, error FROM history WHERE op_type='restart_service'")
assert len(rows) == 2 and len(cleaned) == 2, (rows, cleaned)
assert all(s == "error" and "Interrupted" in e for s, e in rows), rows
''')


def test_the_container_is_given_time_to_do_it():
    lines = (ROOT / "Dockerfile").read_text(encoding="utf-8").splitlines()
    cmd = json.loads(next(x for x in lines if x.startswith("CMD [")).removeprefix("CMD "))
    wait = int(cmd[cmd.index("--timeout-graceful-shutdown") + 1])
    lines = (ROOT / "docker-compose.yml").read_text(encoding="utf-8").splitlines()
    grace = int(next(x for x in lines if "stop_grace_period:" in x).split(":")[1].strip().removesuffix("s"))
    assert wait + 15 + 5 < grace


def test_every_route_runs_its_job_in_a_task_of_its_own():
    for f in (ROOT / "main.py", *(ROOT / "main_pkg").glob("*.py")):
        for call in f.read_text(encoding="utf-8").split("bg.add_task(")[1:]:
            assert call.lstrip().startswith("run_op,"), (f.name, call[:40])

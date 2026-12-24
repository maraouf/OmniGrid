"""An operation says "done" only when the work was done."""
from __future__ import annotations

from tests.support import run_isolated

_OPS = r'''
import asyncio, contextlib
from logic import ops, ops_extras as ox, portainer
class R:
    def __init__(self, code=200, body=None): self.status_code, self._b, self.content, self.text = code, body, b"x", "bad gateway"
    def json(self): return self._b
'''


def test_a_halted_rollout_is_a_failure(tmp_path):
    run_isolated(tmp_path, _OPS + r'''
import datetime
now = datetime.datetime.now(datetime.timezone.utc)
iso = lambda d: d.strftime("%Y-%m-%dT%H:%M:%S.123456789Z")
async def tasks(client, sid): return 1, ""
ox._rollout_task_state = tasks
ox._rollout_wait_window = lambda: (3.0, 0.01)
def run(*states):
    seq = list(states)
    class C:
        async def get(self, url, headers=None):
            st, when = seq.pop(0) if len(seq) > 1 else seq[0]
            return R(body=[{"ID": "s1", "Spec": {"Name": "web", "Labels": {"com.docker.stack.namespace": "st"}},
                            "UpdateStatus": {"State": st, "Message": "task failed", "StartedAt": iso(when)}}])
    op = ops.Operation("update_stack", "1", "st")
    return asyncio.run(ox._await_stack_convergence(C(), {"Name": "st"}, op))
for st in ("paused", "rollback_completed", "rollback_paused"):
    msg = run((st, now))
    assert msg and "web" in msg and "task failed" in msg, (st, msg)
assert "rolled back" in run(("updating", now), ("rollback_started", now), ("rollback_completed", now))
assert run(("completed", now)) is None
assert run(("paused", now - datetime.timedelta(days=2))) is None      # left over from an earlier update
''')


def test_a_prune_that_did_nothing_failed(tmp_path):
    run_isolated(tmp_path, _OPS + r'''
sent = []
async def notify(title, body, *a, **k): sent.append((title, body, k.get("event")))
ox.notify = notify
def prune(codes):
    class C:
        async def post(self, url, headers=None):
            return R(codes.pop(0), {"SpaceReclaimed": 5})
    @contextlib.asynccontextmanager
    async def wc(**k): yield C()
    portainer.write_client = wc
    op = ops.Operation("prune_node", "n1", "n1")
    asyncio.run(ox.do_prune_node(op, "n1"))
    return op
op = prune([502] * 5)
assert op.status == "error" and sent[-1][2] == "prune_failure", (op.status, sent)
op = prune([200, 200, 200, 502, 200])
assert op.status == "success" and "volumes/prune (unused) (HTTP 502)" in sent[-1][1], sent[-1]
''')


def test_a_reboot_counts_only_when_the_command_went_out(tmp_path):
    run_isolated(tmp_path, r'''
import asyncio
from logic import ssh
ssh.resolve_restart = lambda *a: {"command": "sudo reboot"}
def reboot(**r):
    async def rc(*a, **k): return {"ok": False, "exit_code": None, "error": None, **r}
    ssh.run_command = rc
    return asyncio.run(ssh.reboot_host("h", []))
assert not reboot(error="h accepted the SSH login, but the connection closed before a session opened", command_sent=False)["ok"]
assert not reboot(error="ConnectionResetError: connection reset by peer")["ok"]
assert reboot(error="connection lost", command_sent=True)["ok"]
assert reboot(ok=True, exit_code=0)["ok"] and reboot(ok=True, exit_code=255)["ok"] and reboot(ok=True, exit_code=-1)["ok"]
bad = reboot(ok=True, exit_code=1, stdout="sudo: a password is required")
assert not bad["ok"] and "password is required" in bad["error"]
''')


def test_the_overlap_guard_sees_every_run(tmp_path):
    run_isolated(tmp_path, r'''
from logic import schedules as s
from logic.db import db_conn
sql("INSERT INTO schedules(name, kind, interval_seconds, enabled, created_at, updated_at) VALUES ('mine','backup',3600,1,1,1)")
sid = sql("SELECT id FROM schedules WHERE name='mine'")[0][0]
def active():
    with db_conn() as d:
        return s._is_previous_run_active(s._row_to_dict(d.execute("SELECT * FROM schedules WHERE id=?", (sid,)).fetchone()))
def rec(op, dur, st, **k):
    with db_conn() as d: s.record_run(d, sid, op, dur, st, **k)
for n in ("one", "two"):
    rec(n, None, None); assert active(), n
    rec(n, 4, "success", update_run_at=False); assert not active(), n
''')


def test_rechecking_a_running_skill_is_not_a_new_history_row(tmp_path):
    run_isolated(tmp_path, r'''
from types import SimpleNamespace
from logic.apps import registry
from main_pkg import apps_routes as ar
answers = []
async def run_skill(*_a, **_k):
    got = answers.pop(0)
    if got == "slow":
        raise asyncio.TimeoutError
    return got
mod = SimpleNamespace(SKILLS=({"id": "go"},), SLUGS=("demo",), run_skill=run_skill)
registry.run_app_skill = run_skill
ar._resolve_chip_app_module = lambda *_a: ({}, {}, mod)
rows = lambda: sql("SELECT COUNT(*) FROM history WHERE op_type='services_skill'")[0][0]
def go(answer, code=200, **body):
    answers.append(answer)
    assert J("POST", "/api/services/h1/0/skill/go", body).status_code == code
    return rows()
assert go({"ok": True, "pending": True}) == 1              # the run itself
assert go({"ok": True, "pending": True}, poll=True) == 1   # still running
assert go({"ok": True}, poll=True) == 2                    # how it ended
assert go("slow", code=504) == 3                           # it may have run
''')


def test_a_directly_reached_node_is_pruned_on_its_own_connection(tmp_path):
    run_isolated(tmp_path, _OPS + r'''
import json, urllib.parse
import main
from fastapi import BackgroundTasks
from logic import docker_direct, gather
used, sent = [], []
class Cli:
    fail = False
    async def post(self, path, body=None):
        used.append(path)
        if self.fail: raise docker_direct.DockerDirectError("connection lost")
        return 200, {"ContainersDeleted": ["a", "b"], "SpaceReclaimed": 10} if "containers" in path else {}, "{}"
@contextlib.asynccontextmanager
async def connect(node, *, timeout=None):
    assert node["id"] == "x1"
    yield Cli()
def portainer_client(**_k): raise AssertionError("Portainer has no agent there")
async def notify(*a, **k): sent.append((k["event"], k.get("metadata")))
docker_direct.connect, portainer.write_client, ox.notify = connect, portainer_client, notify
gather.load_docker_nodes_cfg = lambda: [{"id": "x1", "label": "nas"}]
gather._cache.update(nodes={"id1": "n1"}, nodes_info={"n1": {"role": "worker", "backend": "portainer"},
                                                      "nas": {"role": "standalone", "backend": "docker:x1"}})
def prune():
    op = ops.Operation("prune_node", "nas", "nas")
    asyncio.run(ox.do_prune_node(op, "nas"))
    return op
assert prune().status == "success" and sent[-1][1]["containers"] == 2, sent
assert [p.split("?")[0] for p in used] == ["/containers/prune", "/images/prune", "/networks/prune", "/volumes/prune", "/build/prune"]
assert json.loads(urllib.parse.parse_qs(used[1].split("?")[1])["filters"][0]) == {"dangling": ["true"]}   # never every unused image
Cli.fail = True
assert prune().status == "error" and sent[-1][0] == "prune_failure", sent
# The button's route used to refuse the node, which is not one of the Swarm's.
from starlette.requests import Request
req = Request({"type": "http", "headers": [], "method": "POST", "path": "/", "query_string": b""})
bg = BackgroundTasks()
asyncio.run(main.api_prune_node("nas", bg, req, None))
assert len(bg.tasks) == 1
try:
    asyncio.run(main.api_prune_node("nosuch", bg, req, None))
    raise SystemExit("an unknown node was accepted")
except main.HTTPException as e:
    assert e.status_code == 400
''')


def test_prune_everywhere_waits_for_a_prune_already_running(tmp_path):
    run_isolated(tmp_path, r'''
from logic import gather, ops, schedules as s
gather._cache["nodes_info"] = {"n1": {"role": "manager"}}
mine = ops.new_op("prune_node", "n1", "n1", actor="admin1")
async def go():
    _id, wait = await s._run_prune_all_nodes({})
    t = asyncio.ensure_future(wait)
    await asyncio.sleep(0.2)
    assert not t.done()
    mine.done("error")
    return await t
assert asyncio.run(go())[1] == "error"
''')

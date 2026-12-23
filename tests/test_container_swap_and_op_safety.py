"""Replacing a container must never leave nothing running, and an operation's
record must say how it ended."""
import asyncio

import pytest

from logic import ops as ops_mod
from logic import ops_extras


class Docker:
    """Just enough of Docker's API for a swap: one container, one name each."""

    def __init__(self, fail: str = ""):
        self.fail = fail
        self.box = {"old0123456789": {"name": "app", "running": True}}

    async def call(self, method, path, body=None):
        verb = path.split("?")[0].rsplit("/", 1)[-1]
        if verb == "json":
            hit = [(i, c) for i, c in self.box.items() if c["name"] == path.split("/")[2]]
            return (200, {"Id": hit[0][0], "State": {"Running": hit[0][1]["running"]}}, "") if hit else (404, None, "")
        if self.fail and self.fail == ("remove" if method == "DELETE" else verb):
            if verb != "start" or "new" in path:
                return 500, None, "refused"
        if method == "DELETE":
            return (204, None, "") if self.box.pop(path.split("?")[0].split("/")[2], None) else (404, None, "")
        if verb == "create":
            name = path.split("name=")[1]
            if any(c["name"] == name for c in self.box.values()):
                return 409, None, "name in use"
            self.box["new0123456789"] = {"name": name, "running": False}
            return 201, {"Id": "new0123456789"}, ""
        if verb == "connect":
            return 200, None, ""
        c = self.box.get(path.split("/")[2])
        if c is None:
            return 404, None, ""
        if verb == "rename":
            c["name"] = path.split("name=")[1]
        else:
            c["running"] = verb == "start"
        return 204, None, ""


@pytest.fixture
def op(monkeypatch):
    monkeypatch.setattr(ops_mod, "ops", {})
    monkeypatch.setattr(ops_mod, "ops_order", [])
    return ops_mod.new_op("update_container", "old0123456789", "app")


def swap(docker, op):
    return asyncio.run(ops_extras._swap_container(
        docker.call, op, container_id="old0123456789", old_name="app", cfg={"Image": "x"},
        host_cfg={}, networking_config={}, extra_networks=[("n2", {})]))


def test_a_swap_ends_with_only_the_new_container(op):
    d = Docker()
    assert swap(d, op) == "new0123456789"
    assert d.box == {"new0123456789": {"name": "app", "running": True}}


@pytest.mark.parametrize("step", ["rename", "stop", "create", "start"])
def test_a_failed_swap_leaves_the_old_container_running(op, step):
    d = Docker(fail=step)
    with pytest.raises(RuntimeError):
        swap(d, op)
    assert d.box["old0123456789"]["running"]
    assert "new0123456789" not in d.box
    if step != "rename":
        assert d.box["old0123456789"]["name"] == "app"


def test_a_create_whose_answer_was_lost_is_cleaned_up(op):
    d = Docker()
    real = d.call

    async def call(method, path, body=None):
        out = await real(method, path, body)
        if "/create" in path:
            raise TimeoutError("proxy gave up")
        return out
    d.call = call
    with pytest.raises(TimeoutError):
        swap(d, op)
    assert d.box == {"old0123456789": {"name": "app", "running": True}}


def test_a_leftover_old_container_does_not_fail_the_update(op):
    d = Docker(fail="remove")
    assert swap(d, op) == "new0123456789"
    assert d.box["new0123456789"]["running"]


def test_one_host_action_at_a_time(op):
    ops_mod.new_op("host_update", "web01", "web01")
    with pytest.raises(ops_mod.OpConflict):
        ops_mod.new_op("host_reboot", "web01", "web01")
    ops_mod.new_op("host_reboot", "web02", "web02")


def test_a_running_op_stays_listed_whatever_its_age(op):
    for i in range(ops_mod.MAX_OPS + 10):
        ops_mod.new_op("restart_container", f"c{i}", f"c{i}").done("success")
    assert op.id in ops_mod.ops_order and op.id in ops_mod.ops
    assert len(ops_mod.ops_order) == ops_mod.MAX_OPS == len(ops_mod.ops)


def test_an_interrupted_op_is_not_saved_as_running(tmp_path):
    from tests.support import run_isolated
    run_isolated(tmp_path, '''
from logic import ops
op = ops.new_op("restart_container", "x", "x")
ops.persist_history(op)
row = sql("SELECT status, error FROM history WHERE op_type='restart_container'")[0]
assert row[0] == "error" and "Interrupted" in row[1], row
''')

"""`fast_json_response` must produce what FastAPI's own encoding would.

`/api/hosts/list` returns its body through it because FastAPI's per-value
`jsonable_encoder` walk was most of the request on the deployed Pi. The
contract: same JSON for plain data, the same fallback for types the stdlib
encoder can't write, and a NaN still refused.
"""
from __future__ import annotations

import datetime
import json
import math
import pathlib

import pytest
from fastapi.encoders import jsonable_encoder

from logic.json_response import fast_json_response

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_plain_data_matches_fastapis_encoding():
    payload = {"hosts": [{"id": "h1", "n": 3, "ok": True, "x": None, "f": 1.5,
                          "label": "Bür\u00f6 \u2014 rack", "tags": ("a", "b"), "nested": {"1": [1, 2]}}]}
    resp = fast_json_response(payload)
    assert resp.media_type == "application/json"
    assert json.loads(resp.body) == jsonable_encoder(payload)
    assert "Bür" in resp.body.decode("utf-8")          # UTF-8, not \u-escaped


def test_types_json_cannot_write_go_through_jsonable_encoder():
    when = datetime.datetime(2026, 12, 19, 12, 0, 0)
    payload = {"s": {3}, "when": when}
    assert json.loads(fast_json_response(payload).body) == jsonable_encoder(payload)


def test_nan_is_still_refused():
    with pytest.raises(ValueError):
        fast_json_response({"v": math.nan})


def test_in_process_callers_use_the_dict_not_the_route():
    # The route returns a Response; resolve_host_status_rows treats a
    # non-dict as {} — the /hosts command would list nothing, silently.
    src = (ROOT / "logic" / "telegram_ai.py").read_text(encoding="utf-8")
    assert "await hosts_list_payload()" in src
    assert "await api_hosts_list()" not in src

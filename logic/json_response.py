"""JSON responses for large payloads, without FastAPI's per-value walk.

A route that returns a dict has it passed through ``jsonable_encoder``,
which visits every value in Python before the JSON is written. For the
Hosts list (~180 hosts, ~85,000 values) that walk was about 70% of the
request — ~0.3 s on a desktop, most of the ~1.8 s the request took on the
Raspberry Pi the app is deployed on. ``json.dumps`` does the same job in C.

The output matches FastAPI's: compact separators, UTF-8, ``allow_nan=False``
(a NaN fails exactly as it would through FastAPI's own JSONResponse), and
anything the stdlib encoder can't handle — a set, a datetime, a pydantic
model — goes through ``jsonable_encoder`` after all, via ``default=``.

Use it for routes whose payload is large; a small dict gains nothing.
"""
from __future__ import annotations

import json
from typing import Any

from fastapi.encoders import jsonable_encoder
from starlette.responses import Response


def fast_json_response(payload: Any, status_code: int = 200) -> Response:
    """``payload`` serialised with the C encoder, as an application/json
    response."""
    body = json.dumps(payload, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":"), default=jsonable_encoder)
    return Response(content=body.encode("utf-8"), status_code=status_code,
                    media_type="application/json")

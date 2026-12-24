"""Where database writes happen: in a worker thread, one after another.

SQLite has ONE writer lock. A write that finds it taken waits, up to
``busy_timeout``, and on the event loop that wait stops every page. So nothing
running on the event loop may write:

  * a route that waits for nothing else is a plain ``def`` (FastAPI runs it in a
    thread), marked ``@in_turn``;
  * everything that is ``async`` for another reason hands the write over with
    ``await run_write(fn, ...)``.

Both take the same turn. On the event loop these functions could never overlap,
and several read a stored list, change it and put it back: two of them at once
in two threads would lose the first one's change.

``tests/test_no_writes_on_the_event_loop.py`` finds a write that breaks this.
"""
from __future__ import annotations

import asyncio
import functools
import threading
from typing import Any, Callable, TypeVar

T = TypeVar("T")

_turn = threading.RLock()


def in_turn(fn: Callable[..., T]) -> Callable[..., T]:
    """Decorator for a plain ``def`` route that writes. Never call the result on
    the event loop: it waits for its turn."""

    @functools.wraps(fn)
    def inner(*args: Any, **kwargs: Any) -> T:
        """Run ``fn`` while no other write runs."""
        with _turn:
            return fn(*args, **kwargs)

    return inner


async def run_write(fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Run ``fn(*args, **kwargs)`` in a worker thread, in turn, and return its
    result. ``fn`` opens its own connection."""
    return await asyncio.to_thread(in_turn(fn), *args, **kwargs)

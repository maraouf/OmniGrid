"""Log a line when what it says changes, not once per round.

A diagnostic that answers "is this host returning what I expect?" is worth one
line when the answer appears and one when it changes. Printed every round, two
of them were 64 % of a 37 MB daily log.
"""
from __future__ import annotations

from collections import OrderedDict
from typing import Hashable


class OnChange:
    """``if gate.changed(key, shape): print(...)``.

    ``shape`` must describe the answer (which fields came back, how a name
    resolved), never a live value: a CPU figure differs every round, so the
    line would print every round again.
    """

    def __init__(self, cap: int = 2048) -> None:
        self._cap = cap
        self._last: OrderedDict[Hashable, Hashable] = OrderedDict()

    def changed(self, key: Hashable, shape: Hashable) -> bool:
        """True the first time ``key`` is seen and whenever its shape differs
        from the last one. The oldest keys are forgotten beyond the cap."""
        same = key in self._last and self._last[key] == shape
        self._last[key] = shape
        self._last.move_to_end(key)
        while len(self._last) > self._cap:
            self._last.popitem(last=False)
        return not same

    def clear(self) -> None:
        self._last.clear()

    def __len__(self) -> int:
        return len(self._last)

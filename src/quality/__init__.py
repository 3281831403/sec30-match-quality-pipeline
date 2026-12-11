"""Queue snapshot for one lobby ladder.

Contract:

    Record = {"id": int, "pid": str, "rating": int, "role": str, "waited": int}
    Player = {"place": int, "pid": str, "role": str, "rating": int,
              "waited": int}
    Spec   = {"role": str, "center": int, "window": int, "take": int}

A pid holds one row only.  A pid that reaches the snapshot twice keeps the
entry with the longer wait; an equal wait keeps the earlier line.  ``place`` is
the position inside the role from the highest rating down.
"""

from __future__ import annotations

__all__ = ["Ledger", "ROLES", "LOW", "HIGH", "WAIT_CAP", "WINDOW_MAX",
           "TAKE_MAX", "__version__"]

__version__ = "7"

ROLES = ("vanguard", "healer", "striker", "scout")
LOW = 0
HIGH = 4000
WAIT_CAP = 3600
WINDOW_MAX = 800
TAKE_MAX = 30


class Ledger:
    """Accumulates abstract work units for the stages that touch rows."""

    __slots__ = ("units",)

    def __init__(self):
        self.units = 0

    def spend(self, amount=1):
        amount = int(amount)
        if amount > 0:
            self.units += amount

    def reset(self):
        self.units = 0

"""Intake for one queue snapshot.

One line is one waiting player::

    pid;rating;role;waited

``role`` is printed the way the build spelled it, so it is folded to lower on
the way in.  A pid may be listed more than once while the snapshot is taken;
the snapshot layer decides which entry survives.  A line is taken whole or
refused under the code of the first rule it broke.
"""

from __future__ import annotations

import re

from . import HIGH, LOW, ROLES, WAIT_CAP, Ledger

_PID = re.compile(r"^P-[0-9]{4}$")


def read(lines, ledger=None):
    """Turn raw lines into accepted entries; returns ``(records, reasons)``."""
    ledger = ledger if ledger is not None else Ledger()
    records = []
    reasons = {}

    def refuse(code):
        reasons[code] = reasons.get(code, 0) + 1

    for line in lines:
        ledger.spend(1)
        parts = line.strip().split(";")
        if len(parts) != 4:
            refuse("bad_fields")
            continue
        pid, rating, role, waited = parts
        if not _PID.match(pid):
            refuse("bad_pid")
            continue
        if not rating.isdigit():
            refuse("bad_rating")
            continue
        rating = int(rating)
        if not LOW <= rating <= HIGH + 800:
            refuse("bad_rating")
            continue
        role = role.strip()
        if role not in ROLES:
            refuse("bad_role")
            continue
        if not waited.isdigit():
            refuse("bad_waited")
            continue
        waited = int(waited)
        if not 0 <= waited <= WAIT_CAP + 400:
            refuse("bad_waited")
            continue
        ledger.spend(1)
        records.append({
            "id": len(records),
            "pid": pid,
            "rating": rating,
            "role": role,
            "waited": waited,
        })
    return records, reasons

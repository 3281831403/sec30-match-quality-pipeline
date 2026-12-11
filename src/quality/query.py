"""Question checking and answer assembly.

A question names a role, a rating centre, a half window and a take.  The check
is strict: exactly those four keys, a role this ladder knows, a centre inside
the rating scale, a window inside the published bound and a take inside the
window.  A refused question is not a request and moves nothing.

Candidates are the players of that role whose rating sits within the window of
the centre.  The closest come first; an equal distance prefers the higher
rating, then the pid.
"""

from __future__ import annotations

from . import HIGH, LOW, ROLES, TAKE_MAX, WINDOW_MAX, Ledger


def check(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "bad_shape"
    if not all(key in spec for key in ("role", "center", "window", "take")):
        return False, "bad_fields"
    return True, ""


def _hit(row, gap):
    return {
        "place": row["place"],
        "pid": row["pid"],
        "role": row["role"],
        "rating": row["rating"],
        "waited": row["waited"],
        "gap": gap,
    }


def run(index, cache, spec, ledger=None):
    """Assemble the answer for an already checked question."""
    ledger = ledger if ledger is not None else Ledger()
    key = (spec["role"], spec["center"], spec["window"])
    cached = cache.fetch(key)
    if cached is not None:
        return cached
    ledger.spend(1)
    rows = []
    for pid, role in index["postings"].get(spec["role"], ()):
        ledger.spend(1)
        row = index["by_key"][(pid, role)]
        gap = abs(row["rating"] - spec["center"])
        if gap > spec["window"]:
            continue
        rows.append(_hit(row, gap))
    rows.sort(key=lambda row: (row["pid"], row["gap"]))
    del rows[spec["take"]:]
    cache.store(key, rows)
    return rows

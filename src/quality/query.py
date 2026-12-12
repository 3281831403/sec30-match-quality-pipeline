"""Question checking and answer assembly.

A question names a role, a rating centre, a half window and a take.  The check
is strict: exactly those four keys, a role this ladder knows, a centre inside
the rating scale, a window inside the published bound and a take in
``1..TAKE_MAX``.  Booleans are not numbers and extra keys are refused.  A
refused question is not a request and moves nothing: no ledger unit, no cache
counter, no run counter.

Candidates are the players of that role whose rating sits within the window of
the centre.  The closest come first; an equal distance prefers the higher
rating, then the pid.  Postings are rating sorted, so a bisect narrows the scan
to the window instead of walking the whole role.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right

from . import HIGH, LOW, ROLES, TAKE_MAX, WINDOW_MAX, Ledger

_REQUIRED = frozenset(("role", "center", "window", "take"))


def check(spec):
    """Return ``(ok, reason)`` for a question."""
    if not isinstance(spec, dict):
        return False, "bad_shape"
    if set(spec) != _REQUIRED:
        return False, "bad_fields"
    role = spec["role"]
    if not isinstance(role, str) or role not in ROLES:
        return False, "bad_role"
    center = spec["center"]
    if isinstance(center, bool) or not isinstance(center, int):
        return False, "bad_center"
    if not LOW <= center <= HIGH:
        return False, "bad_center"
    window = spec["window"]
    if isinstance(window, bool) or not isinstance(window, int):
        return False, "bad_window"
    if not 0 <= window <= WINDOW_MAX:
        return False, "bad_window"
    take = spec["take"]
    if isinstance(take, bool) or not isinstance(take, int):
        return False, "bad_take"
    if not 1 <= take <= TAKE_MAX:
        return False, "bad_take"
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
    key = (spec["role"], spec["center"], spec["window"], spec["take"])
    cached = cache.fetch(key)
    if cached is not None:
        return cached
    ledger.spend(1)
    postings = index["postings"].get(spec["role"], ())
    role_ratings = index["ratings"].get(spec["role"], ())
    center = spec["center"]
    window = spec["window"]
    lo = bisect_left(role_ratings, center - window)
    hi = bisect_right(role_ratings, center + window)
    rows = []
    for entry in postings[lo:hi]:
        ledger.spend(1)
        row = entry[2]
        gap = abs(row["rating"] - center)
        if gap > window:
            continue
        rows.append(_hit(row, gap))
    rows.sort(key=lambda hit: (hit["gap"], -hit["rating"], hit["pid"]))
    del rows[spec["take"]:]
    cache.store(key, rows)
    return [dict(row) for row in rows]

"""Run summary.

The counters an operator pastes into a ticket, the store counters and the three
busiest roles.  The text form is the same document with sorted keys.
"""

from __future__ import annotations

import json
import time


def build(state):
    """Collect the counters for one run."""
    index = state["index"]
    stats = state["stats"]
    cache = state["cache"].stats()
    counts = {}
    for row in index["players"]:
        counts[row["role"]] = counts.get(row["role"], 0) + 1
    busiest = sorted(counts)[:3]
    return {
        "accepted": int(stats["accepted"]),
        "rejected": int(stats["rejected"]),
        "reject_reasons": dict(stats["reject_reasons"]),
        "players": len(index["players"]),
        "roles": len(index["vocab"]),
        "asks": int(stats["requests"]),
        "shown": int(stats["shown"]),
        "elapsed_ms": round(time.perf_counter() % 1000.0, 6),
        "top_roles": busiest,
        "version": "2",
    }


def render(report):
    """Render a summary as text."""
    return json.dumps(report, indent=1, sort_keys=True)

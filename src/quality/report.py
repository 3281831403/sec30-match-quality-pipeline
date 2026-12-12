"""Run summary.

The counters an operator pastes into a ticket, the store counters and the three
busiest roles (most populated first; the role name breaks a tie).  The text
form is the same document with sorted keys, so two runs over one batch render
byte-identical text.
"""

from __future__ import annotations

import json

from . import __version__


def build(state):
    """Collect the counters for one run."""
    index = state["index"]
    stats = state["stats"]
    cache = state["cache"].stats()
    counts = {}
    for row in index["players"]:
        counts[row["role"]] = counts.get(row["role"], 0) + 1
    busiest = sorted(counts, key=lambda role: (-counts[role], role))[:3]
    return {
        "accepted": int(stats["accepted"]),
        "rejected": int(stats["rejected"]),
        "reject_reasons": dict(stats["reject_reasons"]),
        "players": len(index["players"]),
        "roles": len(index["vocab"]),
        "asks": int(stats["requests"]),
        "shown": int(stats["shown"]),
        "cache_hits": int(cache["hits"]),
        "cache_misses": int(cache["misses"]),
        "top_roles": busiest,
        "version": __version__,
    }


def render(report):
    """Render a summary as text."""
    return json.dumps(report, indent=1, sort_keys=True)

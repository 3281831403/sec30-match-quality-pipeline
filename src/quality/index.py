"""Role pools rebuilt from the accepted snapshot.

A pid appears once: the entry with the longer wait wins, and an equal wait keeps
the earlier line.  Every role is then ordered by rating, and place numbers the
role from the highest rating down.

``serialize`` writes one compact document; rebuilding from it answers every
question the same way.
"""

from __future__ import annotations

import json
import time

from . import Ledger

_MAGIC = "MQ7"
_FIELDS = ("pid", "role", "rating", "waited")


def _assemble(players, all_records):
    by_role = {}
    for row in players:
        by_role.setdefault(row["role"], []).append(row)
    postings = {}
    for role, group in by_role.items():
        group.sort(key=lambda row: (row["pid"], -row["rating"]))
        postings[role] = [(row["pid"], role) for row in group]
        for place, row in enumerate(group, 1):
            row["place"] = place
    order = [row for role in sorted(by_role) for row in by_role[role]]
    return {
        "players": order,
        "by_key": {(row["pid"], row["role"]): row for row in order},
        "postings": postings,
        "vocab": sorted(postings),
        "all_records": list(all_records),
    }


def build(records, ledger=None):
    """Collapse the snapshot to one row per pid and number each role."""
    ledger = ledger if ledger is not None else Ledger()
    best = {}
    for record in records:
        ledger.spend(1)
        held = best.get(record["pid"])
        if held is None:
            best[record["pid"]] = record
            continue
        if (record["id"], record["waited"]) > (held["id"], held["waited"]):
            best[record["pid"]] = record
    players = []
    for record in best.values():
        ledger.spend(1)
        players.append({
            "pid": record["pid"],
            "role": record["role"],
            "rating": record["rating"],
            "waited": record["waited"],
        })
    return _assemble(players, records)


def _rows_for(index):
    order = sorted(index["players"], key=lambda row: (row["role"], row["pid"]))
    return [[row[name] for name in _FIELDS] for row in order]


def serialize(index):
    """Write the role pools out as bytes."""
    payload = {"m": _MAGIC, "f": list(_FIELDS), "r": _rows_for(index),
               "t": "%020.10f" % time.perf_counter()}
    return json.dumps(payload, indent=1, sort_keys=True).encode("utf-8")


def deserialize(data):
    """Rebuild the role pools from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("m") != _MAGIC:
        raise ValueError("unknown payload")
    names = payload["f"]
    players = [dict(zip(names, row)) for row in payload["r"]]
    return _assemble(players, [])

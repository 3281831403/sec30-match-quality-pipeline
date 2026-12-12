"""Role pools rebuilt from the accepted snapshot.

A pid appears once: the entry with the longer wait wins, and an equal wait keeps
the earlier line.  Every role is then ordered by rating (highest first, pid as
the tie break), and place numbers the role from the highest rating down.

``serialize`` writes one compact, deterministic document; rebuilding from it
answers every question the same way and a re-save renders the same bytes.
"""

from __future__ import annotations

import json

from . import ROLES, Ledger

_MAGIC = "MQ7"
_FIELDS = ("pid", "role", "rating", "waited")
_ROLE_INDEX = {role: i for i, role in enumerate(ROLES)}


def _assemble(players, all_records):
    by_role = {}
    for row in players:
        by_role.setdefault(row["role"], []).append(row)
    postings = {}
    ratings = {}
    for role, group in by_role.items():
        # Places are numbered in rating-down order; pid breaks equal ratings.
        # Postings themselves are stored rating-up so the aligned ratings list
        # can bisect a window; each row already carries its place.
        group.sort(key=lambda row: (-row["rating"], row["pid"]))
        for place, row in enumerate(group, 1):
            row["place"] = place
        windowed = sorted(group, key=lambda row: (row["rating"], row["pid"]))
        postings[role] = [
            (row["rating"], row["pid"], row) for row in windowed
        ]
        ratings[role] = [row["rating"] for row in windowed]
    order = [row for role in sorted(by_role) for row in by_role[role]]
    return {
        "players": order,
        "postings": postings,
        "ratings": ratings,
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
        # Longer wait wins; an equal wait keeps the earlier line.
        if (record["waited"], -record["id"]) > (held["waited"], -held["id"]):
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
    return [[row["pid"], _ROLE_INDEX[row["role"]], row["rating"],
             row["waited"]] for row in order]


def serialize(index):
    """Write the role pools out as deterministic compact bytes."""
    payload = {"m": _MAGIC, "f": list(_FIELDS), "r": _rows_for(index)}
    return json.dumps(payload, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )


def deserialize(data):
    """Rebuild the role pools from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("m") != _MAGIC:
        raise ValueError("unknown payload")
    names = payload["f"]
    players = []
    for row in payload["r"]:
        item = dict(zip(names, row))
        role = item["role"]
        if isinstance(role, int):
            item["role"] = ROLES[role]
        players.append(item)
    return _assemble(players, [])

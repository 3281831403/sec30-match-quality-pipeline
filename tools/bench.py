"""Print the current value of every counted target next to its threshold.

    python tools/bench.py

The batch is generated here, so the numbers move only when the implementation
moves.  Every line is one target: current value, comparison, threshold,
verdict.  The last line repeats the readings in machine readable form.
"""

from __future__ import annotations

import gc
import json
import random
import re
import sys
import tracemalloc
from pathlib import Path

NAME = "sec30-match-quality-pipeline"
BASE_N = 380
BAD = 24
QUERIES = 30
CAPACITY = 8
LARGE_N = 3800
LARGE_BAD = 240
LARGE_QUERIES = 300
ACC_MIN = 0.95
INTAKE_MAX = 1403
QUERY_MAX = 1540
TIGHT_MAX = 1566
WARM_RATIO = 0.05
BYTES_MAX = 7600
LARGE_UNITS_MAX = 27598
MEM_MAX = 1638126
ACCEPTED = 356
LARGE_ACCEPTED = 3560
CAPACITIES = (0, 2, 4, 6)

ROLES = ("vanguard", "healer", "striker", "scout")
LOW = 0
HIGH = 4000
WAIT_CAP = 3600
WINDOW_MAX = 800
CENTERS = (600, 1100, 1500, 2000)
WINDOWS = (120, 260, 520)
FIELDS = ("place", "pid", "role", "rating", "waited", "gap")

BAD_LINES = [
    "no-semicolons-here",
    "P-0042;1512;healer",
    "P-0042;1512;healer;37;x",
    "P-42;1512;healer;37",
    "P-00421;1512;healer;37",
    "X-0042;1512;healer;37",
    "P-0042;x;healer;37",
    "P-0042;;healer;37",
    "P-0042;-1;healer;37",
    "P-0042;4001;healer;37",
    "P-0042;1512;;37",
    "P-0042;1512;tank;37",
    "P-0042;1512;Healerx;37",
    "P-0042;1512;healer;-1",
    "P-0042;1512;healer;x",
    "P-0042;1512;healer;",
    "P-0042;1512;healer;3601",
    "P-0042;1512;healer;+37",
    "P-0042;1512;healer; 37",
    ";1512;healer;37",
    "P-0042;1512;healer;37;",
    "P-0042;1512;healer;3x",
    "P-0042;1512;healers;37",
    "P-0042;1512;healer;37;extra",
]

MALFORMED = BAD_LINES * 2
CODES = ("bad_fields", "bad_pid", "bad_rating", "bad_role", "bad_waited")

EXPECTED_FIELDS = {
    "accepted", "rejected", "reject_reasons", "players", "roles", "asks",
    "shown", "cache_hits", "cache_misses", "top_roles", "version",
}

_PID = re.compile(r"^P-[0-9]{4}$")


def ref_parse(lines):
    records = []
    for line in lines:
        parts = line.strip().split(";")
        if len(parts) != 4:
            continue
        pid, rating, role, waited = parts
        if not _PID.match(pid):
            continue
        if not rating.isdigit():
            continue
        rating = int(rating)
        if not LOW <= rating <= HIGH:
            continue
        role = role.strip().lower()
        if role not in ROLES:
            continue
        if not waited.isdigit():
            continue
        waited = int(waited)
        if not 0 <= waited <= WAIT_CAP:
            continue
        records.append({"id": len(records), "pid": pid, "rating": rating,
                        "role": role, "waited": waited})
    return records


def ref_rows(records):
    best = {}
    for row in records:
        held = best.get(row["pid"])
        if held is None or (row["waited"], -row["id"]) > (held["waited"], -held["id"]):
            best[row["pid"]] = row
    rows = [{"pid": row["pid"], "role": row["role"], "rating": row["rating"],
             "waited": row["waited"]} for row in best.values()]
    by_role = {}
    for row in rows:
        by_role.setdefault(row["role"], []).append(row)
    for group in by_role.values():
        group.sort(key=lambda row: (-row["rating"], row["pid"]))
        for place, row in enumerate(group, 1):
            row["place"] = place
    return sorted(rows, key=lambda row: (row["role"], row["place"]))


def ref_hits(rows, spec):
    hits = []
    for row in rows:
        if row["role"] != spec["role"]:
            continue
        gap = abs(row["rating"] - spec["center"])
        if gap > spec["window"]:
            continue
        hits.append({"place": row["place"], "pid": row["pid"],
                     "role": row["role"], "rating": row["rating"],
                     "waited": row["waited"], "gap": gap})
    hits.sort(key=lambda hit: (hit["gap"], -hit["rating"], hit["pid"]))
    return hits[: spec["take"]]


def make_lines(seed, n):
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        role = rng.choice(ROLES)
        if rng.random() < 0.12:
            role = role.upper()
        out.append(";".join(("P-%04d" % rng.randrange(0, 400),
                             str(rng.randrange(600, 2600)), role,
                             str(rng.randrange(0, 1200)))))
    return out


def bad_lines():
    return list(BAD_LINES)


def batch_with_rejects(seed, total, broken):
    good = make_lines(seed, total - broken)
    half = len(good) // 2
    noisy = bad_lines() * (broken // len(BAD_LINES))
    return good[:half] + noisy + good[half:]


def spec_at(role, center, window, take):
    return {"role": role, "center": center, "window": window, "take": take}


def specs(seed, n, take=5):
    rng = random.Random(seed)
    return [spec_at(rng.choice(ROLES), rng.choice(CENTERS),
                    rng.choice(WINDOWS), take) for _ in range(n)]


def f1(got, want):
    got_ids = {hit["pid"] for hit in got}
    want_ids = {hit["pid"] for hit in want}
    if not want_ids:
        return 1.0 if not got_ids else 0.0
    if not got_ids:
        return 0.0
    common = len(got_ids & want_ids)
    if not common:
        return 0.0
    precision = common / len(got_ids)
    recall = common / len(want_ids)
    return 2 * precision * recall / (precision + recall)


def ids(hits):
    return [hit["pid"] for hit in hits]


BAD_SPECS = [
    "not a question",
    None,
    17,
    {},
    {"role": ROLES[0], "center": 1500, "window": 200},
    {"role": ROLES[0], "center": 1500, "window": 200, "take": 5, "extra": 1},
    {"role": "", "center": 1500, "window": 200, "take": 5},
    {"role": "tank", "center": 1500, "window": 200, "take": 5},
    {"role": ROLES[0], "center": -1, "window": 200, "take": 5},
    {"role": ROLES[0], "center": 4001, "window": 200, "take": 5},
    {"role": ROLES[0], "center": True, "window": 200, "take": 5},
    {"role": ROLES[0], "center": 1500, "window": -1, "take": 5},
    {"role": ROLES[0], "center": 1500, "window": 801, "take": 5},
    {"role": ROLES[0], "center": 1500, "window": 200, "take": 0},
    {"role": ROLES[0], "center": 1500, "window": 200, "take": 31},
    {"role": ROLES[0], "center": "1500", "window": 200, "take": 5},
    {"role": 3, "center": 1500, "window": 200, "take": 5},
]


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from quality import Ledger, index, pipeline  # noqa: E402


def block_intake():
    lines = batch_with_rejects(21, BASE_N, BAD)
    ledger = Ledger()
    state = pipeline.build(lines, capacity=CAPACITY, budget=ledger)
    report = pipeline.summarize(state)
    return [
        ("intake units", ledger.units, "<=", INTAKE_MAX),
        ("accepted lines", report.get("accepted", -1), "==", ACCEPTED),
        ("payload bytes", len(index.serialize(state["index"])), "<=", BYTES_MAX),
    ]


def block_queries():
    lines = batch_with_rejects(21, BASE_N, BAD)
    rows = ref_rows(ref_parse(lines))
    asked = pipeline.build(lines, capacity=CAPACITY)
    scores = []
    for spec in specs(31, QUERIES):
        scores.append(f1(pipeline.search(asked, spec)["hits"], ref_hits(rows, spec)))
    return [
        ("mean overlap", round(sum(scores) / len(scores), 4), ">=", ACC_MIN),
        ("question units", asked["budget"].units, "<=", QUERY_MAX),
    ]


def block_tight():
    lines = batch_with_rejects(32, BASE_N, BAD)
    tight = pipeline.build(lines, capacity=CAPACITY)
    for spec in specs(33, QUERIES, take=1):
        pipeline.search(tight, spec)
    return [("take1 units", tight["budget"].units, "<=", TIGHT_MAX)]


def block_warm():
    lines = batch_with_rejects(45, BASE_N, BAD)
    rows = ref_rows(ref_parse(lines))
    warm = pipeline.build(lines, capacity=CAPACITY)
    samples = [spec_at(ROLES[i % 4], CENTERS[i % 4], WINDOWS[i % 3], 5) for i in range(8)]
    before = warm["budget"].units
    first = [pipeline.search(warm, spec)["hits"] for spec in samples]
    first_cost = warm["budget"].units - before
    before = warm["budget"].units
    second = [pipeline.search(warm, spec)["hits"] for spec in samples]
    second_cost = warm["budget"].units - before
    wrong = sum(1 for spec, hits in zip(samples, second)
                if ids(hits) != ids(ref_hits(rows, spec)))
    return [
        ("warm ratio", round(0.0 if not first_cost else second_cost / first_cost, 3),
         "<=", WARM_RATIO),
        ("warm mismatch", wrong + (0 if first == second else 1), "==", 0),
    ]


def block_large():
    lines = batch_with_rejects(71, LARGE_N, LARGE_BAD)
    rows = ref_rows(ref_parse(lines))
    large = pipeline.build(lines, capacity=CAPACITY)
    scores = []
    for spec in specs(201, LARGE_QUERIES):
        scores.append(f1(pipeline.search(large, spec)["hits"], ref_hits(rows, spec)))
    return [
        ("tenfold overlap", round(sum(scores) / len(scores), 4), ">=", ACC_MIN),
        ("tenfold units", large["budget"].units, "<=", LARGE_UNITS_MAX),
        ("tenfold lines", len(large["index"]["all_records"]), "==", LARGE_ACCEPTED),
    ]


def block_memory():
    lines = batch_with_rejects(72, LARGE_N, LARGE_BAD)
    gc.collect()
    tracemalloc.start()
    state = pipeline.build(lines, capacity=CAPACITY)
    for spec in specs(202, 100):
        pipeline.search(state, spec)
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    return [("tenfold peak", peak, "<=", MEM_MAX)]


def block_faulty():
    state = pipeline.build(bad_lines())
    report = pipeline.summarize(state)
    return [("faulty refused", report.get("rejected", -1), "==", BAD)]


def block_invalid():
    probe = pipeline.build(make_lines(22, 80), capacity=CAPACITY)
    leaked = 0
    for spec in BAD_SPECS[:12]:
        try:
            if pipeline.search(probe, spec).get("ok"):
                leaked += 1
        except Exception:
            leaked += 1
    return [("invalid accepted", leaked, "==", 0)]


def block_determinism():
    one = pipeline.build(make_lines(23, BASE_N), capacity=CAPACITY)
    two = pipeline.build(make_lines(23, BASE_N), capacity=CAPACITY)
    return [
        ("same payload",
         1 if index.serialize(one["index"]) == index.serialize(two["index"]) else 0,
         "==", 1),
        ("same summary", 1 if pipeline.text(one) == pipeline.text(two) else 0, "==", 1),
        ("summary keys", len(pipeline.summarize(one)), "==", 11),
    ]


BLOCKS = (block_intake, block_queries, block_tight, block_warm, block_faulty,
          block_invalid, block_determinism, block_large, block_memory)


def rows():
    out = []
    for block in BLOCKS:
        try:
            out.extend(block())
        except Exception:
            out.append((block.__name__ + " failed", -1, "==", 0))
    return out


def main():
    print("%-22s %14s   %-12s %s" % ("target", "value", "threshold", "verdict"))
    failures = 0
    measured = rows()
    metrics = {}
    for name, value, op, limit in measured:
        if op == "<=":
            ok = value <= limit
        elif op == ">=":
            ok = value >= limit
        else:
            ok = value == limit
        failures += 0 if ok else 1
        metrics[name] = value
        print("%-22s %14s   %-12s %s" % (name, value, op + " " + str(limit),
                                         "PASS" if ok else "FAIL"))
    print("\n%d/%d targets met" % (len(measured) - failures, len(measured)))
    print("METRICS " + json.dumps(metrics, sort_keys=True))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())

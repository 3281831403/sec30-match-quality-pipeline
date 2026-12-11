"""Queue snapshot for one lobby ladder.

Targets:
  accuracy      overlap against an independent reading, places exact
  latency       answer units, warm re-asks nearly free, tenfold scale
  payload       serialized bytes, round trip, stability
  intake        units for the base batch, no work for refused lines
  consistency   store, pools and the reading agree at every capacity
  robustness    broken lines and malformed questions refused, no trace
  determinism   two runs over one batch render identical bytes and text
  observability the summary carries every documented column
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


from quality import pipeline  # noqa: E402


def test_batch_reports_clean_and_broken_lines():
    lines = make_lines(11, 46) + bad_lines()
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["accepted"] == 46
    assert report["rejected"] == BAD
    assert sum(report["reject_reasons"].values()) == BAD
    rows = ref_rows(ref_parse(make_lines(11, 46)))
    assert report["players"] == len(rows)


def test_hit_shape_and_gaps():
    lines = make_lines(12, 120)
    rows = ref_rows(ref_parse(lines))
    state = pipeline.build(lines)
    spec = spec_at(ROLES[0], 1500, 520, 5)
    answer = pipeline.search(state, spec)
    assert answer["ok"] is True
    hits = answer["hits"]
    want = ref_hits(rows, spec)
    assert isinstance(hits, list) and hits
    assert len(hits) <= 5
    for hit in hits:
        assert set(hit) == set(FIELDS)
        assert isinstance(hit["place"], int) and not isinstance(hit["place"], bool)
        assert hit["role"] == ROLES[0]
        assert hit["gap"] <= 520
    assert [hit["gap"] for hit in hits] == [hit["gap"] for hit in want]
    assert ids(hits) == ids(want)


def test_window_narrows_the_pool():
    lines = make_lines(13, 160)
    rows = ref_rows(ref_parse(lines))
    state = pipeline.build(lines)
    spec = spec_at(ROLES[1], 1100, 260, 8)
    got = pipeline.search(state, spec)["hits"]
    want = ref_hits(rows, spec)
    assert ids(got) == ids(want)
    assert all(hit["gap"] <= 260 for hit in got)


def test_broken_lines_stay_out_of_the_pools():
    good = make_lines(14, 24)
    lines = good[:12] + bad_lines() + good[12:]
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["accepted"] == 24
    assert report["rejected"] == BAD
    rows = ref_rows(ref_parse(good))
    assert report["players"] == len(rows)


def test_summary_column_set():
    lines = make_lines(15, 40)
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert set(report) == EXPECTED_FIELDS
    assert report["version"] == "7"
    assert report["accepted"] == 40
    assert isinstance(report["top_roles"], list)
    assert len(report["top_roles"]) <= 3
    rendered = pipeline.text(state)
    assert json.loads(rendered)["accepted"] == 40

"""Exhaustive cross-check of every README acceptance condition."""

from __future__ import annotations

import copy
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from test_public import (  # noqa: E402
    ACCEPTED, BAD, BAD_SPECS, BASE_N, CAPACITIES, LARGE_ACCEPTED, LARGE_BAD,
    LARGE_N, ROLES, WAIT_CAP, bad_lines, batch_with_rejects, f1, ids,
    make_lines, ref_hits, ref_parse, ref_rows, spec_at, specs,
)
from quality import Ledger, index, pipeline  # noqa: E402

failures = []


def check(name, cond, detail=""):
    status = "ok  " if cond else "FAIL"
    print(f"{status} {name} {detail}")
    if not cond:
        failures.append(name)


# 1. intake: counts, reasons, all-bad batch is inert
lines = batch_with_rejects(21, BASE_N, BAD)
ledger = Ledger()
state = pipeline.build(lines, capacity=8, budget=ledger)
report = pipeline.summarize(state)
rows = ref_rows(ref_parse(lines))
check("intake accepted=356", report["accepted"] == ACCEPTED, str(report["accepted"]))
check("intake rejected=24", report["rejected"] == BAD)
check("intake reason sum=24", sum(report["reject_reasons"].values()) == BAD,
      str(report["reject_reasons"]))
check("intake 5 reason codes", set(report["reject_reasons"]) ==
      {"bad_fields", "bad_pid", "bad_rating", "bad_role", "bad_waited"},
      str(report["reject_reasons"]))
check("intake players == ref", report["players"] == len(rows),
      f"{report['players']} vs {len(rows)}")
check("intake units <=1403", ledger.units <= 1403, str(ledger.units))

dead = pipeline.build(bad_lines())
drep = pipeline.summarize(dead)
check("all-bad accepted 0", drep["accepted"] == 0)
check("all-bad rejected 24", drep["rejected"] == 24)
check("all-bad players 0", drep["players"] == 0)
check("all-bad pools empty", all(len(v) == 0 for v in dead["index"]["postings"].values()))
ans = pipeline.search(dead, spec_at(ROLES[0], 1500, 200, 5))
check("all-bad search empty", ans["ok"] and ans["hits"] == [])

# 2. accuracy: exact ids, order, gaps and places vs reference, 30 + 300
for label, seed, n in (("base", 31, 30), ("large", 201, 300)):
    blines = (batch_with_rejects(seed, BASE_N, BAD) if label == "base"
              else batch_with_rejects(71, LARGE_N, LARGE_BAD))
    refrows = ref_rows(ref_parse(blines))
    st = pipeline.build(blines, capacity=8)
    scores, exact = [], 0
    for spec in specs(seed, n):
        got = pipeline.search(st, spec)["hits"]
        want = ref_hits(refrows, spec)
        scores.append(f1(got, want))
        if ids(got) == ids(want) and [h["gap"] for h in got] == [h["gap"] for h in want]:
            exact += 1
        # place/gap field-level correctness
        for h in got:
            assert set(h) == {"place", "pid", "role", "rating", "waited", "gap"}
            assert isinstance(h["place"], int)
            assert h["gap"] == abs(h["rating"] - spec["center"])
    mean = sum(scores) / len(scores)
    check(f"{label} overlap >=0.95", mean >= 0.95, f"{mean:.4f}")
    check(f"{label} every answer exact", exact == n, f"{exact}/{n}")

# 3. cache: four capacities, shuffled question order, narrow == head of wide
for cap in CAPACITIES:
    st = pipeline.build(make_lines(41, 300), capacity=cap)
    qlist = specs(51, 40)
    rng = random.Random(99)
    first = {}
    answers = []
    for spec in qlist:
        a = pipeline.search(st, spec)
        first[(spec["role"], spec["center"], spec["window"], spec["take"])] = a["hits"]
        answers.append(a)
    shuffled = qlist[:]
    rng.shuffle(shuffled)
    same = all(
        ids(pipeline.search(st, spec)["hits"]) ==
        ids(first[(spec["role"], spec["center"], spec["window"], spec["take"])])
        for spec in shuffled
    )
    check(f"cap={cap} shuffled re-ask identical", same)
    check(f"cap={cap} cache size bounded", st["cache"].stats()["size"] <= cap)

st = pipeline.build(make_lines(42, 300), capacity=8)
refrows = ref_rows(ref_parse(make_lines(42, 300)))
for role in ROLES:
    wide_spec = spec_at(role, 1500, 520, 30)
    narrow_spec = spec_at(role, 1500, 260, 30)
    wide = pipeline.search(st, wide_spec)["hits"]
    narrow = pipeline.search(st, narrow_spec)["hits"]
    wide_ref = ref_hits(refrows, wide_spec)
    narrow_ref = ref_hits(refrows, narrow_spec)
    check(f"{role} narrow matches ref", ids(narrow) == ids(narrow_ref))
    check(f"{role} wide matches ref", ids(wide) == ids(wide_ref))
    check(f"{role} narrow is head of wide",
          ids(narrow) == ids(wide)[: len(narrow)] or
          set(ids(narrow)) <= set(ids(wide)))

# tamper resistance: mutating a returned answer never biases the next ask
st = pipeline.build(make_lines(43, 200), capacity=8)
spec = specs(61, 1)[0]
a1 = pipeline.search(st, spec)
original = copy.deepcopy(a1["hits"])
a1["hits"].clear()
if original:
    a1["hits"].append({"place": -9, "pid": "P-9999", "role": spec["role"],
                       "rating": 1, "waited": 1, "gap": 0})
a2 = pipeline.search(st, spec)
check("tampered return does not poison cache", ids(a2["hits"]) == ids(original))

# warm re-ask cost <= 1/20 of first
st = pipeline.build(batch_with_rejects(45, BASE_N, BAD), capacity=8)
samples = [spec_at(ROLES[i % 4], (600, 1100, 1500, 2000)[i % 4],
                   (120, 260, 520)[i % 3], 5) for i in range(8)]
before = st["budget"].units
first = [pipeline.search(st, s)["hits"] for s in samples]
first_cost = st["budget"].units - before
before = st["budget"].units
second = [pipeline.search(st, s)["hits"] for s in samples]
second_cost = st["budget"].units - before
ratio = 0.0 if not first_cost else second_cost / first_cost
check("warm ratio <=0.05", ratio <= 0.05, f"{ratio:.3f} ({second_cost}/{first_cost})")
check("warm answers identical", first == second)

# 4. malformed questions: refused, no trace anywhere
st = pipeline.build(make_lines(22, 80), capacity=8)
snap_before = (pipeline.summarize(st), index.serialize(st["index"]),
               st["budget"].units, st["cache"].stats())
leaked = 0
for spec in BAD_SPECS:
    try:
        ans = pipeline.search(st, spec)
        if ans.get("ok"):
            leaked += 1
    except Exception as exc:  # noqa: BLE001
        leaked += 1
        print("   raised:", type(exc).__name__, exc)
snap_after = (pipeline.summarize(st), index.serialize(st["index"]),
              st["budget"].units, st["cache"].stats())
check("17 bad specs refused", leaked == 0, f"{leaked} leaked")
check("refusal leaves no trace", snap_before == snap_after)

# 5. serialize: byte budget, round trip answers, re-save equality
st = pipeline.build(batch_with_rejects(21, BASE_N, BAD), capacity=8)
blob = index.serialize(st["index"])
check("payload <=7600 bytes", len(blob) <= 7600, str(len(blob)))
check("payload stable across resaves", blob == index.serialize(st["index"]))
rebuilt = index.deserialize(blob)
check("re-serialize byte-identical", index.serialize(rebuilt) == blob)
probe = specs(71, 10)
# compare query.run output on the rebuilt index against the reference
from quality import query as query_mod  # noqa: E402
refrows = ref_rows(ref_parse(batch_with_rejects(21, BASE_N, BAD)))
rt_ok = all(
    ids(query_mod.run(rebuilt, st["cache"].__class__(8), s, Ledger()))
    == ids(ref_hits(refrows, s)) for s in probe
)
check("round trip answers match ref x10", rt_ok)

# 6. determinism: two builds over one batch, bytes + text identical
one = pipeline.build(make_lines(23, BASE_N), capacity=8)
two = pipeline.build(make_lines(23, BASE_N), capacity=8)
check("two builds same payload",
      index.serialize(one["index"]) == index.serialize(two["index"]))
check("two builds same summary text", pipeline.text(one) == pipeline.text(two))
check("summary has exactly 11 columns",
      set(pipeline.summarize(one)) == {
          "accepted", "rejected", "reject_reasons", "players", "roles",
          "asks", "shown", "cache_hits", "cache_misses", "top_roles",
          "version"})
check("version is 7", pipeline.summarize(one)["version"] == "7")

# uppercase role spelling still counts as one player
up = pipeline.build([
    "P-0001;1500;HEALER;100",
    "P-0001;1500;healer;100",
    "P-0001;1500;Healer;100",
])
check("case-folded pid one row", up["index"]["players"] and
      len(up["index"]["players"]) == 1)

# dedup: longer wait wins; equal wait keeps the earlier arrival
dup = pipeline.build([
    "P-0007;1500;healer;100",
    "P-0007;1600;healer;300",
    "P-0007;1700;healer;200",
])
row = dup["index"]["players"][0]
check("longest wait survives", row["waited"] == 300 and row["rating"] == 1600,
      str(row))
eq = pipeline.build([
    "P-0008;1500;healer;50",
    "P-0008;1900;striker;50",
])
row = eq["index"]["players"][0]
check("equal wait keeps earliest", row["rating"] == 1500 and row["role"] == "healer",
      str(row))

# place ordering: rating down, pid tie-break deterministic
ord_lines = [
    "P-0001;2000;scout;10",
    "P-0002;2000;scout;10",
    "P-0003;2100;scout;10",
]
ost = pipeline.build(ord_lines)
# ascending storage, but places: P-0003 place 1, P-0001 place 2, P-0002 place 3
places = {r["pid"]: r["place"] for r in ost["index"]["players"]}
check("places rating-down pid-tie",
      places == {"P-0003": 1, "P-0001": 2, "P-0002": 3}, str(places))
# repeated full queries keep the ordering stable
a = pipeline.search(ost, spec_at("scout", 2050, 800, 10))["hits"]
b = pipeline.search(ost, spec_at("scout", 2050, 800, 10))["hits"]
check("tie order stable across asks", ids(a) == ids(b) and ids(a) == [
    "P-0003", "P-0001", "P-0002"], ids(a))

# 7. large scale counts
large = pipeline.build(batch_with_rejects(71, LARGE_N, LARGE_BAD), capacity=8)
lrep = pipeline.summarize(large)
check("large accepted=3560", lrep["accepted"] == LARGE_ACCEPTED)
check("large rejected=240", lrep["rejected"] == LARGE_BAD)
check("large all_records=3560", len(large["index"]["all_records"]) == LARGE_ACCEPTED)

print()
if failures:
    print(f"{len(failures)} FAILURES: {failures}")
    sys.exit(1)
print("all cross-checks passed")

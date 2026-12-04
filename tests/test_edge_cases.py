"""Edge-case tests for the planner (plain code, no model calls, no tokens). Facts here are made up, not from any pack.
Run:  python3 tests/test_edge_cases.py"""
import json, os, sys
from unittest.mock import patch
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import reader
from core.planner import merge, plan
from core.reader import output_problems
FAILED = []
TOTAL = 0
B = lambda t, **k: dict(type=t, msg=k.pop("msg", t), date=k.pop("date", "2026-11-14"), _batch=k.pop("_batch", 1), **k)
base = [B("camp", name="Alpha School", capacity="250 people", closed="false"), B("camp", name="Beta Hall", capacity=200),
        B("access", camp="Beta", only_vehicles="pickup"), B("families", count="100"), B("household", persons_per_family=5, women_children_share="70"),
        B("operation", days=4, start="2026-11-20"), B("ration", kg_per_family_day=2), B("price", item="ration_kg", rs="Rs 200"),
        B("price", item="medicine_person", rs=100), B("price", item="bedding_kit", rs="2,000"),
        B("fund", name="Food fund", amount="1,000,000", uses="food"), B("fund", name="Med fund", amount=100000, uses=["Medical"]),
        B("fund", name="Shelter and transport fund", amount=500000, uses=["shelter", "transport"]),
        B("vehicle", name="Trucks", count=2, capacity_kg="1,000 kg", rs_per_trip=10000, generator="no"),
        B("vehicle", name="4x4 pickup", count=1, capacity_kg=500, rs_per_trip=5000),
        B("vehicle", name="Van", count=1, capacity_kg=200, rs_per_trip=7000, generator=True, cold_box="yes"),
        B("cold_chain", items="insulin"), B("volunteers", count=10, max_hours=12),
        B("shifts", open=8, close=20, shift_hours=6, min_per_camp=4),
        B("doctor", name="Dr A", until=14), B("doctor", name="Dr B", **{"from": 12}, until=18)]
def run(name, facts, check):
    global TOTAL
    TOTAL += 1
    p = plan(merge(facts)); ok = check(p); print(("PASS " if ok else "FAIL ") + name)
    if not ok: FAILED.append(name)
    if not ok: print(json.dumps({k: p[k] for k in ("summary", "shelter", "transport", "warnings", "rejected_or_unapplied", "doctor", "shifts")}, indent=0)[:2500])
    return p
def verify(name, ok):
    global TOTAL
    TOTAL += 1
    print(("PASS " if ok else "FAIL ") + name)
    if not ok: FAILED.append(name)
p = run("text numbers/bools/percent parsed", base, lambda p: p["summary"]["camp_capacity"] == 450 and p["summary"]["people"] == 500
        and p["shelter"][0]["women_children"] + p["shelter"][1]["women_children"] == 350)
run("access matched by loose name (only pickup to Beta Hall)", base,
    lambda p: all("pickup" in t["vehicle"] for t in p["transport"] if t["camp"] == "Beta Hall" and t["cargo"] == "rations"))
run("van max 1 trip per day (medicine trips on different days)", base,
    lambda p: len({(t["vehicle"], t["day"]) for t in p["transport"]}) == len(p["transport"]))
run("two doctors both scheduled", base, lambda p: {d["doctor"] for d in p["doctor"]} == {"Dr A", "Dr B"})
run("volunteers reuse: 10 vols, 12 h limit, 6 h shifts covers 2x2x4=16 slots", base,
    lambda p: not any("VOLUNTEER SHORTFALL" in w for w in p["warnings"]) and max(
        sum(v in s["volunteers"].split(", ") for s in p["shifts"]) for v in [f"V{i}" for i in range(1, 11)]) <= 2)
run("update via name variant 'Alpha camp' changes capacity, no new camp",
    base + [B("camp", name="Alpha camp", capacity=100, _batch=2, date=None)],
    lambda p: len(p["shelter"]) == 2 and p["summary"]["camp_capacity"] == 300)
run("new camp with shared word stays separate", base + [B("camp", name="Gamma Hall", capacity=50, _batch=2)],
    lambda p: len(p["shelter"]) == 3)
run("no cold-chain facts -> no special medicine trips", [f for f in base if f["type"] != "cold_chain"],
    lambda p: not any("cold" in t["cargo"] for t in p["transport"]))
run("food money used for tents rejected", base + [B("proposal", summary="buy tents with food money", from_fund="Food fund", pay_for="shelter", _batch=2)],
    lambda p: any("RESTRICTED FUNDS" in r for r in p["rejected_or_unapplied"]))
run("people to closed camp rejected", base + [B("camp", name="Beta Hall", closed=True, _batch=2), B("proposal", summary="send 50 to Beta", camp="Beta Hall", people=50, _batch=3)],
    lambda p: any("CAMP CLOSED" in r for r in p["rejected_or_unapplied"]) and len(p["shelter"]) == 1)
run("plural vehicle name in proposal matched", base + [B("proposal", summary="all in one", vehicle="trucks", kg=5000, _batch=2)],
    lambda p: any("WEIGHT LIMIT" in r for r in p["rejected_or_unapplied"]))
run("camps close before open -> warning, no crash", [f for f in base if f["type"] != "shifts"] + [B("shifts", open=20, close=8, shift_hours=6, min_per_camp=2)],
    lambda p: any("SHIFT HOURS" in w for w in p["warnings"]) and p["shifts"] == [])
run("doctor outside camp hours -> warning", [f for f in base if f["type"] != "doctor"] + [B("doctor", name="Dr C", **{"from": 21}, until=23)],
    lambda p: any("DOCTOR HOURS" in w for w in p["warnings"]))
run("empty facts -> plan with missing warnings, no crash", [], lambda p: p["summary"]["people"] == 0 and any("MISSING" in w for w in p["warnings"]))
run("garbage fields -> no crash", base + [B("vehicle", name=None, capacity_kg="lots"), B("fund", name="X", amount=None, uses=None, releases="soon"), {"type": None}, "junk"],
    lambda p: p["summary"]["people"] == 500)
run("food shortfall -> equal cut, warning", [f for f in base if f.get("name") != "Food fund"] + [B("fund", name="Food fund", amount=50000, uses=["food"])],
    lambda p: any("FOOD SHORTFALL" in w for w in p["warnings"]) and p["summary"]["ration_kg"] == 250)
run("fund top-up adds", base + [B("fund", name="Med fund", add=50000, _batch=2, date=None)],
    lambda p: any(b["fund"] == "Med fund" and b["use"] == "unspent" and b["rs"] == 100000 for b in p["budget"]))

topups = [B("fund", name="Med fund", add=50000, msg=f"Source {i} reports the same top-up") for i in range(1, 4)]
p = run("same fund top-up from three sources is counted once", base + topups,
        lambda p: any(b["fund"] == "Med fund" and b["use"] == "unspent" and b["rs"] == 100000 for b in p["budget"])
        and any("counted once" in d for d in p["decisions"]))
run("separate dated fund top-ups are both counted", base + [
    B("fund", name="Med fund", add=50000, _batch=2, date="2026-11-14"),
    B("fund", name="Med fund", add=50000, _batch=3, date="2026-11-15")],
    lambda p: any(b["fund"] == "Med fund" and b["use"] == "unspent" and b["rs"] == 150000 for b in p["budget"]))
verify("reader flags missing or unassigned facts, accepts complete coverage",
       output_problems({"facts": [{"type": "families", "m": 1}]}, 1)
       and not output_problems({"facts": [{"type": "families", "count": 100, "m": 1}]}, 1)
       and any("message 2" in p for p in output_problems(
           {"facts": [{"type": "families", "count": 100, "m": 1}]}, 2))
       and output_problems({"facts": []}, 1)
       and output_problems({"facts": [{"type": "unknown", "m": 1}]}, 1)
       and output_problems({"facts": [{"type": ["families"], "m": 1}]}, 1)
       and output_problems({"facts": [{"type": "families", "count": "9" * 400, "m": 1}]}, 1)
       and output_problems({"facts": [{"type": "families", "count": "many", "m": 1}]}, 1))
def check_reader_rejects_incomplete_response():
    trace = {"calls": [], "runs": []}
    with patch.object(reader, "call_json", return_value={"facts": []}):
        result = reader.read("Families need support", {}, trace)
    return result is None and trace["failure"].startswith("Incomplete model response:")
verify("reader does not apply empty model output", check_reader_rejects_incomplete_response())
run("missing operation days do not invent a one-day plan", [f for f in base if f["type"] != "operation"],
    lambda p: p["summary"]["days"] == 0 and p["summary"]["ration_kg"] == 0
    and any("no message gives days" in w for w in p["warnings"]))

print(f"{TOTAL - len(FAILED)}/{TOTAL} passed")
sys.exit(1 if FAILED else 0)

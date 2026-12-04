"""Plain code: merge facts, check proposals, do all arithmetic. No model calls."""
import math, itertools, datetime

def num(x, d=0):
    try: return float(x)
    except (TypeError, ValueError): return d

def key(s): return " ".join(str(s or "").split(":")[-1].lower().split())

def merge(facts):
    s = {"camps": {}, "access": {}, "funds": {}, "vehicles": {}, "prices": {}, "families": [], "cfg": {},
         "constraints": [], "ignored": [], "proposals": [], "stale": [], "why": {}}
    def put(k, v, f):
        if v is None: return
        if k in s["cfg"] and s["cfg"][k] != v:
            s["stale"].append(f"{k}: {s['cfg'][k]} replaced by {v} (newer: {f.get('msg')})")
        s["cfg"][k] = v; s["why"][k] = f.get("msg")
    for f in sorted(facts, key=lambda f: (f.get("_batch", 0), f.get("date") or "")):
        t = f["type"]
        if t in ("camp", "vehicle", "fund"):
            if t == "camp" and num(f.get("capacity")) > 0:
                f = dict(f, closed=False)  # a camp given a positive capacity is open (a partly closed camp just has less room)
            d = s[t + "s"].setdefault(key(f.get("name")), {})
            if t == "fund" and num(f.get("add")) and f.get("amount") is None:  # "Rs X more arrived": add to the old total
                f = dict(f, amount=num(d.get("amount")) + num(f["add"]))
                s["stale"].append(f"{f.get('name')} total {num(d.get('amount')):,.0f} replaced by {f['amount']:,.0f} ({f.get('msg')})")
            f = {k: v for k, v in f.items() if k != "add"}
            d.update({k: v for k, v in f.items() if v is not None})
        elif t == "access": s["access"][key(f.get("camp"))] = f
        elif t == "families" and num(f.get("count")) > 0: s["families"].append(f)
        elif t == "price":
            old = s["prices"].get(f.get("item"))
            if old and old["rs"] != f.get("rs"):
                s["stale"].append(f"{f.get('item')} price Rs {old['rs']} is out of date; now Rs {f.get('rs')} ({f.get('msg')})")
            if num(f.get("rs")) > 0: s["prices"][f.get("item")] = f
        elif t == "household":
            for k in ("persons_per_family", "women_children_share"): put(k, f.get(k), f)
        elif t == "operation":
            put("days", f.get("days"), f); put("start", f.get("start"), f)
        elif t == "ration": put("kg_per_family_day", f.get("kg_per_family_day"), f)
        elif t == "volunteers":
            put("volunteers", f.get("count"), f); put("max_hours", f.get("max_hours"), f)
        elif t == "shifts":
            for k in ("open", "close", "shift_hours", "min_per_camp"): put(k, f.get(k), f)
        elif t == "doctor":
            put("doctor", f.get("name"), f); put("doctor_from", f.get("from"), f); put("doctor_until", f.get("until"), f)
        elif t == "count_rule":  # tolerate a misnamed field: take the first value that is a known rule word
            put("count_rule", next((str(v).lower() for v in [f.get("pick")] + list(f.values())
                                    if str(v).lower() in ("higher", "lower", "latest")), None), f)
        elif t == "proposal": s["proposals"].append(f)
        elif t in ("constraint", "cold_chain"): s["constraints"].append(f.get("text") or f"Cold chain: {f.get('items')} ({f.get('msg')})")
        elif t == "irrelevant": s["ignored"].append(f"{f.get('msg')}: {f.get('reason')}")
    return s

def choose_families(s):
    """Conflicting counts: follow the rule a message states; with no rule, the newest count wins."""
    rule = s["cfg"].get("count_rule") or "latest"
    fams = s["families"]
    if not fams: return {"count": 0, "msg": "none"}, rule
    if rule == "higher": return max(fams, key=lambda f: num(f["count"])), rule
    if rule == "lower": return min(fams, key=lambda f: num(f["count"])), rule
    return sorted(fams, key=lambda f: (f.get("_batch", 0), f.get("date") or ""))[-1], rule

def check_proposals(s):
    """A proposal never changes facts. Name the rule it breaks."""
    out, c = [], s["cfg"]
    for p in s["proposals"]:
        bad = []
        if not num(p.get("kg")) and num(p.get("ration_days")):
            fam = num(choose_families(s)[0]["count"])
            p = dict(p, kg=fam * num(c.get("kg_per_family_day")) * num(p["ration_days"]))
        v = s["vehicles"].get(key(p.get("vehicle")))
        if v is None:
            v = next((x for k, x in s["vehicles"].items() if p.get("vehicle") and key(p["vehicle"]) in k), None)
        trips = num(p.get("trips"), 1)
        if v and num(p.get("kg")) > num(v.get("capacity_kg")) * trips > 0:
            bad.append(f"VEHICLE WEIGHT LIMIT: {num(p['kg']):,.0f} kg in {trips:g} trip(s), limit {v.get('capacity_kg')} kg per trip "
                       f"(source: {v.get('msg')})")
        if p.get("from_fund") and p.get("to_fund") and key(p["from_fund"]) != key(p["to_fund"]):
            bad.append("RESTRICTED FUNDS: money must not move between donor funds (each fund pays only its stated uses)")
        camp = s["camps"].get(key(p.get("camp")))
        if camp and num(p.get("people")) > num(camp.get("capacity")):
            bad.append(f"CAMP CAPACITY: {p['people']} people, capacity {camp.get('capacity')} (source: {camp.get('msg')})")
        acc = s["access"].get(key(p.get("camp")))
        if acc and p.get("vehicle") and not any(key(p["vehicle"]) in key(a) or key(a) in key(p["vehicle"]) for a in acc.get("only_vehicles", [])):
            bad.append(f"ROAD ACCESS: {p['vehicle']} cannot reach {p.get('camp')} ({acc.get('msg')})")
        if num(p.get("volunteer_hours")) > num(c.get("max_hours"), 24):
            bad.append(f"VOLUNTEER HOURS: maximum {c.get('max_hours')} per day (source: {s['why'].get('max_hours')})")
        if num(p.get("doctor_until")) > num(c.get("doctor_until"), 24):
            bad.append(f"DOCTOR HOURS: available only until {c.get('doctor_until')}:00 (source: {s['why'].get('doctor_until')})")
        if p.get("cold_items_without_cold_box"):
            src = next((f for f in s["constraints"] if "cold" in str(f).lower()), "cold-chain rule")
            bad.append(f"COLD CHAIN: these items need a powered cold box for the whole trip (source: {src})")
        verdict = "REJECTED - " + "; ".join(bad) if bad else "NOT APPLIED - a proposal, no rule check failed; coordinator to confirm"
        out.append(f"{p.get('summary') or p.get('msg')} [{p.get('msg')}] -> {verdict}")
    return out

def plan(s):
    c, warn, decide = s["cfg"], [], []
    def need(k):
        """No built-in values: a missing fact is reported, never filled in."""
        if c.get(k) is None:
            warn.append(f"MISSING FACT: no message gives {k}; that part of the plan is left empty")
        return num(c.get(k), 0)
    days = int(need("days")) or 1
    ppf = need("persons_per_family"); share = need("women_children_share")
    kgd = need("kg_per_family_day")
    best, rule = choose_families(s)
    fam = int(num(best["count"])); people = math.ceil(fam * ppf)
    counts = sorted({int(num(f["count"])) for f in s["families"]})
    src = s["why"].get("count_rule", "no message gives a rule, so the newest count is used")
    decide.append(f"Families = {fam} (counts seen {counts}; rule: use the {rule} count; rule source: {src}; count source: {best.get('msg')})")
    price = {k: num(v.get("rs")) for k, v in s["prices"].items()}
    for k in ("ration_kg", "bedding_kit", "medicine_person"):
        if k not in price: warn.append(f"MISSING PRICE: {k}; its cost shows as 0")
    decide.append("Shortage priority: medicine for people first, then food, then transport to deliver it, then bedding; "
                  "women and children get shelter places first")

    # shelter
    camps = [dict(x) for x in s["camps"].values() if not x.get("closed") and num(x.get("capacity")) > 0]
    cap = sum(int(num(x["capacity"])) for x in camps)
    placed = min(people, cap); left = placed
    for i, x in enumerate(camps):
        n = left if i == len(camps) - 1 else min(left, int(placed * num(x["capacity"]) / cap))
        n = min(n, int(num(x["capacity"]))); x["people"] = n; left -= n
    # priority: women and children take camp places first; others fill what is left
    wc_placed = min(round(people * share), placed); wc_left = wc_placed
    for i, x in enumerate(camps):
        add = min(left, int(num(x["capacity"])) - x["people"]); x["people"] += add; left -= add
    for i, x in enumerate(camps):
        wc = wc_left if i == len(camps) - 1 else min(wc_left, round(wc_placed * x["people"] / (placed or 1)))
        x["women_children"] = min(wc, x["people"]); wc_left -= x["women_children"]
        x["others"] = x["people"] - x["women_children"]
    if people > cap:
        warn.append(f"SHELTER SHORTFALL: {people - cap} people have no camp place; women and children were placed first "
                    f"({round(people * share) - wc_placed} women/children and {people - cap - (round(people * share) - wc_placed)} others unplaced)")

    # money: each cost is paid only from funds that allow its use
    balance = {k: num(f.get("amount")) for k, f in s["funds"].items()}
    spend = []
    def pay(use, amount):
        got = 0
        for k, f in sorted(s["funds"].items(), key=lambda kv: len(kv[1].get("uses", []))):
            if use in f.get("uses", []):
                x = min(balance[k], amount - got); balance[k] -= x; got += x
                if x: spend.append({"use": use, "fund": f.get("name"), "rs": x})
        return got
    med_cost = people * price.get("medicine_person", 0); med = pay("medical", med_cost)
    ration_kg = fam * kgd * days
    food_cost = ration_kg * price.get("ration_kg", 0); food = pay("food", food_cost)
    if food < food_cost:
        ration_kg = math.floor(food / price["ration_kg"]); warn.append(f"FOOD SHORTFALL: Rs {food_cost - food:,.0f}; only {ration_kg} kg funded")
    if med < med_cost: warn.append(f"MEDICAL SHORTFALL: Rs {med_cost - med:,.0f}")
    for f in s["funds"].values():
        if "food" in f.get("uses", []):
            for r in f.get("releases", []): decide.append(f"Food money Rs {num(r.get('amount')):,.0f} released {r.get('date')} ({f.get('msg')})")
            if f.get("releases") and c.get("start"):
                early = sum(num(r.get("amount")) for r in f["releases"] if str(r.get("date")) <= str(c["start"]))
                if food > early: warn.append(f"CASH TIMING: food costs Rs {food:,.0f} but only Rs {early:,.0f} is released by the start; check delivery dates")

    # transport
    fleet = []
    for v in s["vehicles"].values():
        if v.get("available", True) is not False and num(v.get("capacity_kg")) > 0:
            for i in range(int(num(v.get("count"), 1)) or 1):
                fleet.append(dict(v, id=f"{v.get('name')} #{i+1}"))
    def reach(camp):
        a = s["access"].get(key(camp["name"]))
        if a is None: return fleet
        names = [key(n) for n in a.get("only_vehicles", [])]
        return [v for v in fleet if any(n in key(v["name"]) or key(v["name"]) in n for n in names)]
    trips, used = [], {}
    def free(v, d): return used.get((v["id"], d), 0) < int(num(v.get("max_trips_per_day"), 1))
    def send(camp, kg, cargo, options):
        d = 1
        while kg > 0.5 and d <= days:
            avail = [v for v in options if free(v, d)]
            sets = [x for r in range(1, min(len(avail), 4) + 1) for x in itertools.combinations(avail, r)]
            full = [x for x in sets if sum(num(v["capacity_kg"]) for v in x) >= kg]
            pick = min(full, key=lambda x: sum(num(v.get("rs_per_trip")) for v in x)) if full else tuple(avail)
            for v in pick:
                load = min(kg, num(v["capacity_kg"]))
                if load <= 0: break
                used[(v["id"], d)] = used.get((v["id"], d), 0) + 1; kg -= load
                trips.append({"day": d, "vehicle": v["id"], "camp": camp["name"], "cargo": cargo,
                              "kg": round(load), "rs": num(v.get("rs_per_trip"))})
            d += 1
        if kg > 0.5: warn.append(f"TRANSPORT SHORTFALL: {kg:.0f} kg of {cargo} cannot reach {camp['name']}")
    # medicines first: only a vehicle with generator and cold box
    cold = [v for v in fleet if v.get("generator") and v.get("cold_box")] or [v for v in fleet if v.get("generator")]
    for x in camps:
        ok = [v for v in reach(x) if v in cold]
        if ok:
            v = min(ok, key=lambda v: num(v.get("rs_per_trip")))
            used[(v["id"], 1)] = used.get((v["id"], 1), 0) + (1 if free(v, 1) else 0)
            trips.append({"day": 1, "vehicle": v["id"], "camp": x["name"], "cargo": "medicines (cold box, powered)", "kg": 0, "rs": num(v.get("rs_per_trip"))})
        else:
            hub = next((y["name"] for y in camps if any(v in cold for v in reach(y))), "none")
            acc = (s["access"].get(key(x["name"])) or {}).get("msg", "no access message")
            warn.append(f"MEDICINE ACCESS CONFLICT at {x['name']}: cold-chain medicines need a powered cold-box vehicle, but none can reach it "
                        f"(access: {acc}). Decision: cold-chain medicines stay in the powered vehicle's cold box at {hub}; "
                        f"{x['name']} patients who need them are treated at {hub} during the doctor's hours; other medicine goes by an allowed vehicle")
    total = sum(x["people"] for x in camps) or 1
    for x in sorted(camps, key=lambda x: (len(reach(x)), -x["people"])):
        x["ration_kg"] = round(ration_kg * x["people"] / total, 1)
        send(x, x["ration_kg"], "rations", reach(x))
    tcost = sum(t["rs"] for t in trips); tpaid = pay("transport", tcost)
    if tpaid < tcost: warn.append(f"TRANSPORT FUND SHORTFALL: Rs {tcost - tpaid:,.0f}")
    bkit = price.get("bedding_kit", 0); bpaid = pay("shelter", fam * bkit)
    kits = int(bpaid // bkit) if bkit else fam
    if kits < fam: warn.append(f"BEDDING SHORTFALL: {fam - kits} families get no kit")

    # volunteer shifts and doctor
    op, cl, sh = int(need("open")), int(need("close")), int(need("shift_hours"))
    mn = int(need("min_per_camp")); vols = int(need("volunteers")); mh = need("max_hours") or 24
    if sh > mh: warn.append(f"SHIFT RULE: {sh} h shift exceeds {mh} h limit ({s['why'].get('max_hours')})")
    slots = [(h, min(h + sh, cl)) for h in range(op, cl, sh)] if sh > 0 and cl > op else []
    shifts, n = [], 1
    for a, b in slots:
        for x in camps:
            ids = []
            while len(ids) < mn and n <= vols: ids.append(f"V{n}"); n += 1
            if len(ids) < mn: warn.append(f"VOLUNTEER SHORTFALL: {x['name']} {a}:00 needs {mn}, has {len(ids)}")
            shifts.append({"camp": x["name"], "time": f"{a:02d}:00-{b:02d}:00", "volunteers": ", ".join(ids)})
    doctor = []
    if c.get("doctor_until") is not None and camps:
        start, end = max(num(c.get("doctor_from"), op), op) * 60, min(num(c["doctor_until"]), cl) * 60
        step = (end - start) / len(camps)
        hm = lambda m: f"{int(m//60):02d}:{int(m%60):02d}"
        doctor = [{"camp": x["name"], "doctor": c.get("doctor"), "time": f"{hm(start+i*step)}-{hm(start+(i+1)*step)}"} for i, x in enumerate(camps)]
    else:
        warn.append("No doctor hours found")

    return {"summary": {"families": fam, "people": people, "days": days, "ration_kg": round(ration_kg),
                        "camp_capacity": cap, "bedding_kits": kits, "trips": len(trips), "transport_rs": tcost},
            "shelter": [{k: x.get(k) for k in ("name", "capacity", "people", "women_children", "others")} for x in camps],
            "food": [{"camp": x["name"], "ration_kg": x["ration_kg"]} for x in camps],
            "transport": sorted(trips, key=lambda t: t["day"]),
            "medical": [{"people": people, "medicine_cost_rs": med_cost, "funded_rs": med}] ,
            "budget": spend + [{"use": "unspent", "fund": s["funds"][k].get("name"), "rs": v} for k, v in balance.items()],
            "shifts": shifts, "doctor": doctor,
            "decisions": decide + [f"{k} = {c[k]} (source: {s['why'][k]})" for k in c],
            "warnings": warn, "other_constraints_check_manually": s["constraints"],
            "rejected_or_unapplied": check_proposals(s), "stale": s["stale"], "ignored": s["ignored"]}

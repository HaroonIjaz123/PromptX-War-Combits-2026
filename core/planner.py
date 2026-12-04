"""Plain code: merge facts, check proposals, do all arithmetic. No model calls."""
import itertools, json, math, re

def num(x, d=0):
    """Numbers may arrive as text from the model: '1,000', 'Rs 2,500', '250 people'."""
    if isinstance(x, bool): return d
    if isinstance(x, (int, float)):
        try: return float(x) if math.isfinite(x) else d
        except OverflowError: return d
    m = re.search(r"-?\d+(?:\.\d+)?", str(x or "").replace(",", ""))
    if not m: return d
    try:
        value = float(m.group())
        return value if math.isfinite(value) else d
    except OverflowError:
        return d

def key(s): return " ".join(str(s or "").split(":")[-1].lower().split())

# generic English words that do not tell two places or vehicles apart
STOP = {"camp", "camps", "the", "site", "ground", "grounds", "fund", "vehicle", "a", "of", "at", "no"}
def words(s): return {w.rstrip("s") for w in re.findall(r"[a-z0-9]+", key(s))} - STOP

def same(a, b):
    """'North camp' = 'North Primary School camp', 'trucks' = 'truck'. One name's words must all appear in the other's."""
    a, b = key(a), key(b)
    if not a or not b: return False
    if a == b or a in b or b in a: return True
    wa, wb = words(a), words(b)
    return bool(wa and wb) and (wa <= wb or wb <= wa)

def find(table, name):
    """Key of the matching entry: exact name first, then a unique loose match."""
    k = key(name)
    if k in table: return k
    hits = [t for t in table if same(t, k)]
    return hits[0] if len(hits) == 1 else None

NUMS = ("capacity", "count", "persons_per_family", "women_children_share", "days", "kg_per_family_day", "rs", "amount", "add",
        "capacity_kg", "rs_per_trip", "max_trips_per_day", "max_hours", "open", "close", "shift_hours", "min_per_camp",
        "from", "until", "ration_days", "kg", "trips", "people", "volunteer_hours", "doctor_until")
BOOLS = ("closed", "separate_women_children", "generator", "cold_box", "available", "cold_items_without_cold_box")
LISTS = ("only_vehicles", "uses", "items")

def clean(f):
    """Put model output into one shape so arithmetic never sees text, and 'false' never counts as true."""
    f = dict(f)
    for k in NUMS:
        if k in f and f[k] is not None:
            f[k] = num(f[k], None)
    for k in BOOLS:
        if isinstance(f.get(k), str):
            f[k] = {"true": True, "yes": True, "haan": True, "false": False, "no": False, "nahi": False}.get(f[k].strip().lower())
    for k in LISTS:
        if isinstance(f.get(k), str):
            f[k] = [x.strip() for x in re.split(r",|/| and ", f[k]) if x.strip()]
        elif k in f and not isinstance(f[k], list):
            f[k] = []
    if "uses" in f: f["uses"] = [str(u).lower() for u in f["uses"]]
    if "releases" in f and not isinstance(f["releases"], list): f["releases"] = []
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(f.get("date") or "")): f["date"] = None
    if num(f.get("women_children_share")) > 1: f["women_children_share"] = f["women_children_share"] / 100  # "70" means 70%
    return f

def _claim_value(value):
    if isinstance(value, dict):
        return {key: _claim_value(value[key]) for key in sorted(value)}
    if isinstance(value, list):
        values = [_claim_value(item) for item in value]
        return sorted(values, key=lambda item: json.dumps(item, sort_keys=True, ensure_ascii=False))
    if isinstance(value, str):
        return " ".join(value.split()).casefold()
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    return value

def deduplicate_facts(facts):
    """Collapse identical claims across messages, preserving different values and dated fund top-ups."""
    ordered = sorted((clean(f) for f in facts if isinstance(f, dict) and f.get("type")),
                     key=lambda f: (f.get("_batch", 0), f.get("date") or ""))
    unique, indexes, groups = [], {}, {}
    metadata = {"msg", "date", "_batch"}
    for fact in ordered:
        claim = {key: value for key, value in fact.items()
                 if key not in metadata and value is not None and value != ""}
        if fact["type"] == "fund" and fact.get("add") is not None:
            claim["event_date"] = fact.get("date")
        fingerprint = json.dumps(_claim_value(claim), sort_keys=True, ensure_ascii=False, allow_nan=False)
        if fingerprint not in indexes:
            indexes[fingerprint] = len(unique)
            unique.append(fact)
            groups[fingerprint] = {"type": fact["type"], "claim": claim, "occurrences": 1,
                                   "sources": [fact.get("msg")] if fact.get("msg") else []}
            continue
        index = indexes[fingerprint]
        unique[index] = fact
        group = groups[fingerprint]
        group["occurrences"] += 1
        source = fact.get("msg")
        if source and source not in group["sources"]:
            group["sources"].append(source)
    duplicates = [group for group in groups.values() if group["occurrences"] > 1]
    return sorted(unique, key=lambda f: (f.get("_batch", 0), f.get("date") or "")), duplicates

def merge(facts):
    s = {"camps": {}, "access": {}, "funds": {}, "vehicles": {}, "prices": {}, "families": [], "cfg": {},
         "constraints": [], "ignored": [], "proposals": [], "stale": [], "why": {}, "doctors": {}, "cold_chain": [],
         "duplicate_facts": []}
    facts, s["duplicate_facts"] = deduplicate_facts(facts)
    def put(k, v, f):
        if v is None: return
        if k in s["cfg"] and s["cfg"][k] != v:
            s["stale"].append(f"{k}: {s['cfg'][k]} replaced by {v} (newer: {f.get('msg')})")
        s["cfg"][k] = v; s["why"][k] = f.get("msg")
    for f in facts:
        t = f["type"]
        if t in ("camp", "vehicle", "fund"):
            if t == "camp" and num(f.get("capacity")) > 0:
                f = dict(f, closed=False)  # a camp given a positive capacity is open (a partly closed camp just has less room)
            table = s[t + "s"]
            d = table.setdefault(find(table, f.get("name")) or key(f.get("name")), {})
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
                s["stale"].append(f"{f.get('item')} price Rs {num(old['rs']):g} is out of date; now Rs {num(f.get('rs')):g} ({f.get('msg')})")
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
        elif t == "doctor":  # several doctors can each have their own hours
            d = s["doctors"].setdefault(key(f.get("name")) or "doctor", {})  # people: exact names only
            if d.get("until") is not None and f.get("until") is not None and d["until"] != f["until"]:
                s["stale"].append(f"{f.get('name') or 'doctor'} hours until {d['until']:g}:00 replaced by {f['until']:g}:00 ({f.get('msg')})")
            d.update({k: v for k, v in f.items() if v is not None})
        elif t == "count_rule":  # tolerate a misnamed field: take the first value that is a known rule word
            put("count_rule", next((str(v).lower() for v in [f.get("pick")] + list(f.values())
                                    if str(v).lower() in ("higher", "lower", "latest")), None), f)
        elif t == "proposal": s["proposals"].append(f)
        elif t == "cold_chain":
            s["cold_chain"].append(f)
            s["constraints"].append(f"Cold chain (enforced in transport): {', '.join(map(str, f.get('items') or []))} ({f.get('msg')})")
        elif t == "constraint": s["constraints"].append(f.get("text") or f.get("msg"))
        elif t == "irrelevant": s["ignored"].append(f"{f.get('msg')}: {f.get('reason') or 'not about relief work'}")
    return s

def choose_families(s):
    """Conflicting counts: follow the rule a message states; with no rule, the newest count wins."""
    rule = s["cfg"].get("count_rule") or "latest"
    fams = s["families"]
    if not fams: return {"count": 0, "msg": "none"}, rule
    if rule == "higher": return max(fams, key=lambda f: num(f["count"])), rule
    if rule == "lower": return min(fams, key=lambda f: num(f["count"])), rule
    return sorted(fams, key=lambda f: (f.get("_batch", 0), f.get("date") or ""))[-1], rule

def access_for(s, camp_name):
    """The road-access rule for a camp, matching loose name variants ('Clinic' = 'Clinic grounds')."""
    k = find(s["access"], camp_name)
    return s["access"].get(k) if k else None

def check_proposals(s):
    """A proposal never changes facts. Name the rule it breaks."""
    out, c = [], s["cfg"]
    for p in s["proposals"]:
        bad = []
        if not num(p.get("kg")) and num(p.get("ration_days")):
            fam = num(choose_families(s)[0]["count"])
            p = dict(p, kg=fam * num(c.get("kg_per_family_day")) * num(p["ration_days"]))
        vk = find(s["vehicles"], p.get("vehicle")) if p.get("vehicle") else None
        v = s["vehicles"].get(vk) if vk else None
        trips = num(p.get("trips"), 1) or 1
        if v and num(p.get("kg")) > num(v.get("capacity_kg")) * trips > 0:
            bad.append(f"VEHICLE WEIGHT LIMIT: {num(p['kg']):,.0f} kg in {trips:g} trip(s), limit {v.get('capacity_kg'):g} kg per trip "
                       f"(source: {v.get('msg')})")
        if v and v.get("available") is False:
            bad.append(f"VEHICLE NOT AVAILABLE: {v.get('name')} (source: {v.get('msg')})")
        if p.get("from_fund") and p.get("to_fund") and not same(p["from_fund"], p["to_fund"]):
            bad.append("RESTRICTED FUNDS: money must not move between donor funds (each fund pays only its stated uses)")
        fk = find(s["funds"], p.get("from_fund")) if p.get("from_fund") else None
        fund = s["funds"].get(fk) if fk else None
        if fund and p.get("pay_for") and str(p["pay_for"]).lower() not in fund.get("uses", []):
            bad.append(f"RESTRICTED FUNDS: {fund.get('name')} pays only for {', '.join(fund.get('uses', []))}, not {p['pay_for']} "
                       f"(source: {fund.get('msg')})")
        ck = find(s["camps"], p.get("camp")) if p.get("camp") else None
        camp = s["camps"].get(ck) if ck else None
        if camp and camp.get("closed"):
            bad.append(f"CAMP CLOSED: {camp.get('name')} (source: {camp.get('msg')})")
        elif camp and num(p.get("people")) > num(camp.get("capacity")):
            bad.append(f"CAMP CAPACITY: {p['people']:g} people, capacity {camp.get('capacity'):g} (source: {camp.get('msg')})")
        acc = access_for(s, p.get("camp")) if p.get("camp") else None
        if acc and p.get("vehicle") and not any(same(p["vehicle"], a) for a in acc.get("only_vehicles", [])):
            bad.append(f"ROAD ACCESS: {p['vehicle']} cannot reach {p.get('camp')} (source: {acc.get('msg')})")
        if num(p.get("volunteer_hours")) > num(c.get("max_hours"), 24):
            bad.append(f"VOLUNTEER HOURS: maximum {c.get('max_hours'):g} per day (source: {s['why'].get('max_hours')})")
        latest = max((d for d in s["doctors"].values() if d.get("until") is not None), key=lambda d: d["until"], default=None)
        if latest and num(p.get("doctor_until")) > latest["until"]:
            bad.append(f"DOCTOR HOURS: available only until {latest['until']:g}:00 (source: {latest.get('msg')})")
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
    days = int(need("days"))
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
        a = access_for(s, camp["name"])
        if a is None: return fleet
        return [v for v in fleet if any(same(n, v["name"]) for n in a.get("only_vehicles", []))]
    if any(v.get("max_trips_per_day") is None for v in fleet):
        decide.append("Trips per day: no message limits them, so each vehicle is planned for at most 1 trip a day (the safe choice)")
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
    # medicines first: when a message names cold-chain items, they travel only in a vehicle with generator (and cold box)
    cold = [v for v in fleet if v.get("generator") and v.get("cold_box")] or [v for v in fleet if v.get("generator")]
    for x in camps if s["cold_chain"] else []:
        ok = [v for v in reach(x) if v in cold]
        slot = next(((v, d) for d in range(1, days + 1) for v in sorted(ok, key=lambda v: num(v.get("rs_per_trip"))) if free(v, d)), None)
        if slot:
            v, d = slot
            used[(v["id"], d)] = used.get((v["id"], d), 0) + 1
            trips.append({"day": d, "vehicle": v["id"], "camp": x["name"], "cargo": "cold-chain medicines (powered cold box)", "kg": 0,
                          "rs": num(v.get("rs_per_trip"))})
        elif ok:
            warn.append(f"MEDICINE TRANSPORT SHORTFALL: the cold-box vehicle has no free trip left for {x['name']} within {days} days")
        elif not cold:
            warn.append(f"MEDICINE ACCESS CONFLICT at {x['name']}: cold-chain medicines need a powered cold-box vehicle and the fleet has none "
                        f"({s['cold_chain'][0].get('msg')}). Decision: keep them at the nearest clinic with power; flag for the coordinator")
        else:
            hub = next((y["name"] for y in camps if any(v in cold for v in reach(y))), "none")
            acc = (access_for(s, x["name"]) or {}).get("msg", "no access message")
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
    op, cl, sh = need("open"), need("close"), need("shift_hours")
    mn = int(need("min_per_camp")); vols = int(need("volunteers")); mh = need("max_hours") or 24
    if 0 < cl <= op: warn.append(f"SHIFT HOURS: camps close ({cl:g}:00) before they open ({op:g}:00); no shifts planned, check the message")
    if sh > mh: warn.append(f"SHIFT RULE: {sh:g} h shift exceeds the {mh:g} h limit ({s['why'].get('max_hours')}); shifts cannot be staffed legally")
    hm = lambda h: f"{int(h):02d}:{int(round(h % 1 * 60)):02d}"
    slots, h = [], op
    while sh > 0 and h < cl:
        slots.append((h, min(h + sh, cl))); h += sh
    # each volunteer may take as many shifts a day as the hours limit allows; shifts never overlap
    per_vol = max(1, int(mh // sh)) if 0 < sh <= mh else 1
    load = {f"V{i}": 0 for i in range(1, vols + 1)}
    if per_vol > 1 and vols < mn * len(camps) * len(slots):
        decide.append(f"Volunteers short for one shift each, so some work up to {per_vol} shifts ({per_vol * sh:g} h), within the {mh:g} h limit")
    shifts = []
    for a, b in slots:
        for x in camps:
            ids = sorted((v for v in load if load[v] < per_vol), key=lambda v: (load[v], int(v[1:])))[:mn]
            for v in ids: load[v] += 1
            if len(ids) < mn: warn.append(f"VOLUNTEER SHORTFALL: {x['name']} {hm(a)} needs {mn}, has {len(ids)}")
            shifts.append({"camp": x["name"], "time": f"{hm(a)}-{hm(b)}", "volunteers": ", ".join(ids)})
    # doctors: camps shared out among doctors; each doctor's hours split across their camps, inside camp opening hours
    doctor = []
    docs = [d for d in s["doctors"].values() if d.get("until") is not None]
    for i, d in enumerate(docs):
        mine = camps[i::len(docs)]
        start = max(num(d.get("from"), op), op)
        decide.append(f"Doctor {d.get('name') or ''}: available until {d['until']:g}:00 (source: {d.get('msg')})")
        end = min(d["until"], cl) if cl else d["until"]
        if end <= start:
            warn.append(f"DOCTOR HOURS: {d.get('name') or 'doctor'} is available {start:g}:00-{end:g}:00, outside camp hours ({d.get('msg')})"); continue
        step = (end - start) / max(len(mine), 1)
        doctor += [{"camp": x["name"], "doctor": d.get("name") or "doctor", "time": f"{hm(start + j * step)}-{hm(start + (j + 1) * step)}"}
                   for j, x in enumerate(mine)]
    if not docs: warn.append("No doctor hours found")

    duplicate_decisions = []
    for duplicate in s["duplicate_facts"]:
        claim = ", ".join(f"{key}={value}" for key, value in duplicate["claim"].items() if key != "type")
        sources = "; ".join(duplicate["sources"])
        detail = f" ({sources})" if sources else ""
        duplicate_decisions.append(
            f"Repeated {duplicate['type']} claim counted once: {claim or 'same fact'} "
            f"reported {duplicate['occurrences']} times{detail}"
        )
    return {"summary": {"families": fam, "people": people, "days": days, "ration_kg": round(ration_kg),
                        "camp_capacity": cap, "bedding_kits": kits, "trips": len(trips), "transport_rs": tcost},
            "shelter": [{k: x.get(k) for k in ("name", "capacity", "people", "women_children", "others")} for x in camps],
            "food": [{"camp": x["name"], "ration_kg": x["ration_kg"]} for x in camps],
            "transport": sorted(trips, key=lambda t: t["day"]),
            "medical": [{"people": people, "medicine_cost_rs": med_cost, "funded_rs": med}] ,
            "budget": spend + [{"use": "unspent", "fund": s["funds"][k].get("name"), "rs": v} for k, v in balance.items()],
            "shifts": shifts, "doctor": doctor,
            "decisions": decide + [f"{k} = {c[k]} (source: {s['why'][k]})" for k in c] + duplicate_decisions,
            "warnings": warn, "other_constraints_check_manually": s["constraints"],
            "rejected_or_unapplied": check_proposals(s), "stale": s["stale"], "ignored": s["ignored"]}

"""Language reading: one model call turns messy text into typed facts.
Token saving: code numbers the messages, so the model returns only a message number per fact (not a quote)
and each message's date once (not once per fact). Code attaches the original text and date to every fact."""
import datetime, math, re
from core.llm import call_json

SCHEMA = """Read relief messages (English/Roman Urdu). Each starts with [n]. Return compact JSON:
{"dates":{"n":"YYYY-MM-DD"},"facts":[{"m":n,"type":"...",...}]}
Fact fields by type (omit unknown; never guess):
camp: name,capacity,closed(true only if whole camp shut)
access: camp,only_vehicles[] (vehicles that can reach it)
families: count (one fact per stated count, even if they disagree)
count_rule: pick(higher|lower|latest) (stated rule when counts disagree)
household: persons_per_family,women_children_share(0-1)
operation: days,start(YYYY-MM-DD)
ration: kg_per_family_day
price: item(ration_kg|bedding_kit|medicine_person),rs
fund: name,amount(full total),add(money added if no new total),uses[](food|shelter|medical|transport),releases[{date,amount}]
vehicle: name,count,capacity_kg,rs_per_trip,generator,cold_box,available,max_trips_per_day
cold_chain: items[]
volunteers: count,max_hours
shifts: open,close,shift_hours,min_per_camp (hours 0-23)
doctor: name,from,until (hours 0-23)
proposal: what someone will do or wants done, not a fact: ration_days(total days: 2 weeks=14, a month=30),kg,vehicle,trips,camp,people,from_fund,to_fund,pay_for(food|shelter|medical|transport),volunteer_hours,doctor_until,cold_items_without_cold_box
constraint: any other rule
irrelevant: not about relief supplies, transport, money, camps, medical or volunteers
Every message gives at least one fact, old prices and counts too. Same name for the same camp, vehicle or fund.
Output minified JSON on one line: no spaces, no newlines."""

# Key fields each fact type must carry. A fact missing them means the model output was incomplete.
REQUIRED = {"camp": ["name"], "access": ["camp"], "families": ["count"], "count_rule": ["pick"], "price": ["item", "rs"],
            "fund": ["name"], "vehicle": ["name", "capacity_kg"], "doctor": ["until"], "volunteers": ["count"],
            "ration": ["kg_per_family_day"], "cold_chain": ["items"],
            "operation": ["days"]}
REQUIRED_ANY = {"household": ["persons_per_family", "women_children_share"],
                "shifts": ["open", "close", "shift_hours", "min_per_camp"]}
# proposals and constraints need no text of their own: the code cites the original message (saves output tokens)
FACT_TYPES = {"camp", "access", "families", "count_rule", "household", "operation", "ration", "price", "fund",
              "vehicle", "cold_chain", "volunteers", "shifts", "doctor", "proposal", "constraint", "irrelevant"}
NUMERIC_FIELDS = {
    "camp": ("capacity",), "families": ("count",), "price": ("rs",),
    "fund": ("amount", "add"), "vehicle": ("count", "capacity_kg", "rs_per_trip", "max_trips_per_day"),
    "doctor": ("from", "until"), "volunteers": ("count", "max_hours"),
    "ration": ("kg_per_family_day",), "household": ("persons_per_family", "women_children_share"),
    "operation": ("days",), "shifts": ("open", "close", "shift_hours", "min_per_camp"),
    "proposal": ("ration_days", "kg", "trips", "people", "volunteer_hours", "doctor_until"),
}
POSITIVE_FIELDS = {("operation", "days"), ("ration", "kg_per_family_day"),
                   ("household", "persons_per_family"), ("vehicle", "capacity_kg")}

def split(text):
    """Messages are separated by blank lines. A single message (an update) is one block."""
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    return blocks or [text.strip()]

def present(value):
    return value is not None and value != "" and value != []

def numeric(value):
    return numeric_value(value) is not None

def numeric_value(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            return float(value) if math.isfinite(value) else None
        except OverflowError:
            return None
    match = re.search(r"-?\d+(?:\.\d+)?", str(value).replace(",", ""))
    if not match:
        return None
    try:
        number = float(match.group())
        return number if math.isfinite(number) else None
    except OverflowError:
        return None

def incomplete(out):
    """Names facts that miss required fields or contain malformed numeric values."""
    if not isinstance(out, dict):
        return ["model output is not an object"]
    facts = out.get("facts")
    if not isinstance(facts, list):
        return ["facts is not a list"]
    if not facts:
        return ["no facts were extracted"]
    problems = []
    for f in facts:
        if not isinstance(f, dict) or not isinstance(f.get("type"), str) or not f["type"]:
            problems.append("fact has no type")
            continue
        kind = f["type"]
        label = f"message {f.get('m', '?')} {kind}"
        if kind not in FACT_TYPES:
            problems.append(f"{label} has an unknown fact type")
        problems.extend(f"{label} is missing {key}" for key in REQUIRED.get(kind, []) if not present(f.get(key)))
        alternatives = REQUIRED_ANY.get(kind, [])
        if alternatives and not any(present(f.get(key)) for key in alternatives):
            problems.append(f"{label} needs one of: {', '.join(alternatives)}")
        for key in NUMERIC_FIELDS.get(kind, ()):
            if present(f.get(key)) and not numeric(f[key]):
                problems.append(f"{label} has an invalid number for {key}")
            elif present(f.get(key)):
                value = numeric_value(f[key])
                if value < 0:
                    problems.append(f"{label} cannot have a negative {key}")
                elif (kind, key) in POSITIVE_FIELDS and value == 0:
                    problems.append(f"{label} needs a positive {key}")
                elif kind == "household" and key == "women_children_share" and value > 100:
                    problems.append(f"{label} has an invalid percentage for {key}")
                elif kind in ("doctor", "shifts") and key in ("from", "until", "open", "close") and value > 24:
                    problems.append(f"{label} has an invalid hour for {key}")
        if kind == "operation" and present(f.get("start")):
            try:
                datetime.date.fromisoformat(str(f["start"]))
            except ValueError:
                problems.append(f"{label} has an invalid date for start")
    return problems

def message_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None

def output_problems(out, message_count):
    """Every input block must map to at least one complete fact with a valid source number."""
    problems = incomplete(out)
    facts = out.get("facts") if isinstance(out, dict) else None
    if not isinstance(facts, list):
        return problems
    seen = set()
    for f in facts:
        if not isinstance(f, dict):
            continue
        number = message_number(f.get("m"))
        if number is None or not 1 <= number <= message_count:
            problems.append(f"fact has an invalid message number: {f.get('m')}")
        else:
            seen.add(number)
    for number in range(1, message_count + 1):
        if number not in seen:
            problems.append(f"message {number} produced no facts")
    return problems

def short(block, n=110):
    one = " ".join(block.split())
    return one if len(one) <= n else one[:n - 1] + "…"

def read(text, known, trace, timeout=25):
    trace.pop("failure", None)
    blocks = split(text)
    numbered = "\n\n".join(f"[{i}] {b}" for i, b in enumerate(blocks, 1))
    names = {k: v for k, v in known.items() if v}
    prompt = (f"{SCHEMA}\nIf no year is written use {datetime.date.today().year}."
              + (f"\nNames already used: {names}" if names else "") + f"\nMESSAGES:\n{numbered}")
    why = ("messages are free text in English and Roman Urdu; only a language model can turn unseen wording into typed facts. "
           "One call reads the whole input; all arithmetic and rule checks are plain code.")
    check = lambda result: output_problems(result, len(blocks))
    out = call_json(prompt, "reading", trace, why, check, timeout=timeout)
    if out is None:
        trace["failure"] = "No valid facts were returned after all model attempts; see the trace for call errors"
        return None
    problems = check(out)
    skipped = []
    if problems:  # after the retries: keep every valid fact, skip only broken ones, and say so (never drop a whole pack)
        skipped = [f for f in out.get("facts", []) if not isinstance(f, dict) or incomplete({"facts": [f]})]
        if len(skipped) == len(out.get("facts", [])):
            trace["failure"] = "Incomplete model response: " + "; ".join(problems)
            return None
    dates = out.get("dates") if isinstance(out.get("dates"), dict) else {}
    facts = []
    if skipped:
        facts.append({"type": "constraint", "msg": "Model output check", "date": None,
                      "text": f"{len(skipped)} incomplete fact(s) skipped, check by hand: " + "; ".join(problems)[:400]})
    for f in out["facts"]:
        if not (isinstance(f, dict) and f.get("type")) or f in skipped: continue
        m = f.pop("m", None)
        i = int(m) if str(m).isdigit() and 1 <= int(m) <= len(blocks) else None
        f["msg"] = short(blocks[i - 1]) if i else "source message not given by the model"
        f["date"] = dates.get(str(m)) if i else None
        facts.append(f)
    return facts

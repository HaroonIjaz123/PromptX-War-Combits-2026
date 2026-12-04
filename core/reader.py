"""Language reading: one model call turns messy text into typed facts.
Token saving: code numbers the messages, so the model returns only a message number per fact (not a quote)
and each message's date once (not once per fact). Code attaches the original text and date to every fact."""
import datetime, re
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
            "fund": ["name"], "vehicle": ["name", "capacity_kg"], "doctor": ["until"], "volunteers": ["count"]}

def split(text):
    """Messages are separated by blank lines. A single message (an update) is one block."""
    blocks = [b.strip() for b in re.split(r"\n\s*\n", text) if b.strip()]
    return blocks or [text.strip()]

def incomplete(out):
    """Names facts that miss a key field, so the caller can retry once. Empty list means complete."""
    return [f"{f.get('type')} in message {f.get('m')} (missing {k})" for f in out.get("facts", []) if isinstance(f, dict)
            for k in REQUIRED.get(f.get("type"), []) if f.get(k) in (None, "", [])]

def short(block, n=110):
    one = " ".join(block.split())
    return one if len(one) <= n else one[:n - 1] + "…"

def read(text, known, trace, timeout=25):
    blocks = split(text)
    numbered = "\n\n".join(f"[{i}] {b}" for i, b in enumerate(blocks, 1))
    names = {k: v for k, v in known.items() if v}
    prompt = (f"{SCHEMA}\nIf no year is written use {datetime.date.today().year}."
              + (f"\nNames already used: {names}" if names else "") + f"\nMESSAGES:\n{numbered}")
    why = ("messages are free text in English and Roman Urdu; only a language model can turn unseen wording into typed facts. "
           "One call reads the whole input; all arithmetic and rule checks are plain code.")
    out = call_json(prompt, "reading", trace, why, incomplete, timeout=timeout)
    if out is None:
        return None
    dates = out.get("dates") if isinstance(out.get("dates"), dict) else {}
    facts = []
    for f in out["facts"]:
        if not (isinstance(f, dict) and f.get("type")): continue
        m = f.pop("m", None)
        i = int(m) if str(m).isdigit() and 1 <= int(m) <= len(blocks) else None
        f["msg"] = short(blocks[i - 1]) if i else "source message not given by the model"
        f["date"] = dates.get(str(m)) if i else None
        facts.append(f)
    return facts

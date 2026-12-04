"""Language reading: one model call turns messy text into typed facts."""
from llm import call_json

SCHEMA = """Extract facts from relief-operation messages (English or Roman Urdu). Return JSON {"facts":[...]}.
Every fact has: "type", "msg" (one string "sender: quote of at most 8 words"), "date" (YYYY-MM-DD or null).
Types and fields (omit unknown fields, never guess):
camp: name, capacity, closed(bool), separate_women_children(bool)
access: camp, only_vehicles[](vehicle names that can reach it; [] if none)
families: count
household: persons_per_family, women_children_share(0-1)
operation: days, start(YYYY-MM-DD)
ration: kg_per_family_day
price: item("ration_kg"|"bedding_kit"|"medicine_person"), rs
fund: name, amount, uses[](from "food","shelter","medical","transport"), releases[{date,amount}]
vehicle: name, count, capacity_kg, rs_per_trip, generator(bool), cold_box(bool), available(bool), max_trips_per_day
cold_chain: items
volunteers: count, max_hours
shifts: open(0-23), close(0-23), shift_hours, min_per_camp
doctor: name, from(0-23), until(0-23)
proposal: summary, ration_days(days of rations to carry; a week is 7, a month is 30), kg, vehicle, trips, camp, people, from_fund, to_fund, volunteer_hours, doctor_until, cold_items_without_cold_box(bool)
constraint: area, text   (any rule that fits no type above)
irrelevant: reason
A proposal is someone saying what they will do or want done; it is NOT a changed fact.
Use one consistent name for each camp, vehicle and fund. Every message yields at least one fact, including old or replaced prices and counts.
Never fill a field the message does not state. Output strictly valid compact JSON on as few lines as possible.
Requests unrelated to relief supplies, transport, money, camps, medical care or volunteers are irrelevant, not proposals."""

def read(text, known, trace):
    import datetime
    prompt = f"{SCHEMA}\nIf no year is written use {datetime.date.today().year}.\nNames already used: {known}\nMESSAGES:\n{text}"
    out = call_json(prompt, "reading", trace)
    if out is None:
        return None
    return [f for f in out["facts"] if isinstance(f, dict) and f.get("type")]

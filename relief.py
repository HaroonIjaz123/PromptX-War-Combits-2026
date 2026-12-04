#!/usr/bin/env python3
"""One command for every message:  python3 relief.py messages.txt"""
import json, os, sys
from reader import read
from planner import merge, plan
from report import write_html, text_trace

def main():
    if len(sys.argv) != 2:
        sys.exit("usage: python3 relief.py <message-file>")
    text = open(sys.argv[1], encoding="utf-8-sig").read().strip()
    os.makedirs("out", exist_ok=True)
    state = {"facts": [], "batch": 0, "trace": {"calls": [], "runs": []}}
    if os.path.exists("out/state.json"):
        state = json.load(open("out/state.json", encoding="utf-8"))
    trace, before = state["trace"], len(state["trace"]["calls"])
    known = sorted({f"{f['type']}:{f.get('name') or f.get('camp')}" for f in state["facts"] if f["type"] in ("camp", "vehicle", "fund")})
    facts = read(text, known, trace)
    state["batch"] += 1
    trace["runs"].append([state["batch"], [c["n"] for c in trace["calls"][before:]]])
    if facts is None:
        print("MODEL FAILED: previous plan kept. Run the same command again.")
    else:
        state["facts"] += [dict(f, _batch=state["batch"]) for f in facts]
    try:
        p = plan(merge(state["facts"]))
    except Exception as err:
        state["facts"] = [f for f in state["facts"] if f.get("_batch") != state["batch"]]
        print(f"BAD MODEL OUTPUT ({type(err).__name__}: {err}): this message was not applied.")
        p = plan(merge(state["facts"]))
    json.dump(state, open("out/state.json", "w", encoding="utf-8"), indent=1)
    json.dump(p, open("out/plan.json", "w", encoding="utf-8"), indent=1)
    t = text_trace(trace, p)
    print(t)
    print("=== PLAN\n" + json.dumps(p["summary"]))
    open("out/final.txt", "w", encoding="utf-8").write(t + "\n=== FINAL PLAN\n" + json.dumps(p, indent=1))
    write_html("out/plan.html", p, trace)
    print("Saved: out/plan.html and out/final.txt")

if __name__ == "__main__":
    main()

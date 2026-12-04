#!/usr/bin/env python3
"""One command for every message:  python3 relief.py packs/sample_pack.txt"""
import hashlib, json, os, re, sys, time
BASE = os.path.dirname(os.path.abspath(__file__))
VENV = os.path.join(BASE, "venv", "bin", "python")
# Same one command (python3 relief.py <file>), but use the project's venv when it exists: it has the PostgreSQL driver.
if os.path.exists(VENV) and os.path.realpath(sys.prefix) != os.path.realpath(os.path.join(BASE, "venv")):
    os.execv(VENV, [VENV, os.path.abspath(__file__)] + sys.argv[1:])
from core.reader import read
from core.planner import merge, plan
from core.report import text_trace

# which plan areas a fact type touches (used to report what an update changed)
AREAS = {"camp": ["shelter", "food", "transport", "shifts"], "access": ["transport", "medical"], "families": ["shelter", "food", "medical", "budget"],
         "count_rule": ["shelter", "food"], "household": ["shelter", "medical"], "operation": ["food", "budget"], "ration": ["food", "budget"],
         "price": ["budget", "food", "medical", "shelter"], "fund": ["budget"], "vehicle": ["transport", "budget"],
         "cold_chain": ["medical", "transport"], "volunteers": ["shifts"], "shifts": ["shifts"], "doctor": ["medical", "shifts"],
         "proposal": [], "irrelevant": [], "constraint": ["other"]}

def save(path, text):
    """Write to a temp file, then swap it in, so the interface never reads a half-written file."""
    with open(path + ".tmp", "w", encoding="utf-8") as f: f.write(text)
    os.replace(path + ".tmp", path)

def main():
    t0, status = time.time(), None
    if len(sys.argv) != 2:
        sys.exit("usage: python3 relief.py <message-file>")
    try:
        text = open(sys.argv[1], encoding="utf-8-sig", errors="replace").read().strip()
    except OSError as e:
        sys.exit(f"Cannot read {sys.argv[1]}: {e.strerror}. Nothing changed.")
    if not text:
        sys.exit(f"{sys.argv[1]} is empty. Nothing changed, no model call made.")
    os.chdir(BASE)  # out/ and .env always live next to the code, wherever the command is run from
    os.makedirs("out", exist_ok=True)
    state = {"facts": [], "batch": 0, "trace": {"calls": [], "runs": []}, "done": []}
    if os.path.exists("out/state.json"):
        try:
            state = json.load(open("out/state.json", encoding="utf-8"))
            state.setdefault("done", [])
        except ValueError:
            sys.exit("out/state.json is damaged, so this message was NOT applied and the last saved plan is kept. "
                     "To rebuild: rm -rf out, then run the pack and each message again.")
    digest, added = hashlib.sha256(text.encode()).hexdigest(), False
    if digest in state["done"]:
        print("This exact message was already applied; the plan is unchanged and no model call was made.")
    else:
        trace, before = state["trace"], len(state["trace"]["calls"])
        known = {t: sorted({str(f.get("name")) for f in state["facts"] if f.get("type") == t}) for t in ("camp", "vehicle", "fund")}
        # a full pack may take longer to read than one message; keeps worst case (3 tries) inside the 2 min / 1 min limits
        facts = read(text, known, trace, timeout=35 if state["batch"] == 0 else 18)
        state["batch"] += 1
        affected = sorted({a for f in facts or [] for a in AREAS.get(f.get("type"), ["other"])})
        fname = re.sub(r"^\d{8}-\d{6}_", "", os.path.basename(sys.argv[1]))  # uploads carry a time stamp prefix
        trace["runs"].append([state["batch"], [c["n"] for c in trace["calls"][before:]], affected, fname])
        status = "model failed" if facts is None else "applied"
        if facts is None:
            print("MODEL FAILED: previous plan kept. Run the same command again.")
        else:
            state["facts"] += [dict(f, _batch=state["batch"]) for f in facts]
            state["done"].append(digest); added = True
    try:
        p = plan(merge(state["facts"]))
    except Exception as err:
        if added:  # undo only what this run added
            state["facts"] = [f for f in state["facts"] if f.get("_batch") != state["batch"]]
            state["done"].remove(digest)
        status = "bad model output"
        print(f"BAD MODEL OUTPUT ({type(err).__name__}: {err}): this message was not applied.")
        try:
            p = plan(merge(state["facts"]))
        except Exception as err2:
            save("out/state.json", json.dumps(state, indent=1))
            sys.exit(f"PLANNER ERROR ({type(err2).__name__}: {err2}); the last saved plan in out/ is kept.")
    trace = state["trace"]
    save("out/state.json", json.dumps(state, indent=1))
    save("out/plan.json", json.dumps(p, indent=1))
    t = text_trace(trace, p)
    print(t)
    print("=== PLAN\n" + json.dumps(p["summary"]))
    save("out/final.txt", t + "\n=== FINAL PLAN\n" + json.dumps(p, indent=1))
    if status:  # a new run happened (not a repeated message): also keep it in PostgreSQL
        from services import store
        print(store.save_run(state, p, os.path.basename(sys.argv[1]), text, status, round(time.time() - t0, 2)))
    print("Saved: out/final.txt (plan + trace). Interface: venv/bin/python app.py, then open http://127.0.0.1:5000")

if __name__ == "__main__":
    main()

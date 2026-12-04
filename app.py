"""Web interface (Flask). Read-only: it shows the plan and trace that `python3 relief.py <file>` saved in out/.
Messages are never entered here, so every message still goes through the one command.
Run:  venv/bin/python app.py   then open http://127.0.0.1:5000"""
import json, os, re, time
from flask import Flask, render_template, redirect, url_for, jsonify, abort

app = Flask(__name__)
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out")

AREAS = [("overview", "Overview"), ("shelter", "Shelter"), ("food", "Food"), ("transport", "Transport"),
         ("medical", "Medical"), ("budget", "Budget"), ("shifts", "Shifts"), ("decisions", "Decisions"), ("trace", "Trace")]
# which warnings belong to which area (by the label code writes in front of each warning)
WARN_AREA = [("SHELTER", "shelter"), ("FOOD", "food"), ("CASH", "budget"), ("TRANSPORT FUND", "budget"), ("TRANSPORT", "transport"),
             ("MEDICINE", "medical"), ("MEDICAL", "medical"), ("BEDDING", "shelter"), ("VOLUNTEER", "shifts"), ("SHIFT", "shifts"),
             ("doctor", "shifts"), ("MISSING", "overview")]

def load():
    try:
        plan = json.load(open(os.path.join(OUT, "plan.json"), encoding="utf-8"))
        state = json.load(open(os.path.join(OUT, "state.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return plan, state

def version():
    p = os.path.join(OUT, "plan.json")
    return os.path.getmtime(p) if os.path.exists(p) else 0

def area_of(text):
    return next((a for k, a in WARN_AREA if text.startswith(k) or k in text.split(":")[0]), "overview")

def split_issue(text):
    """'LABEL: detail' -> (Label, detail) so the kind of problem is read first."""
    m = re.match(r"([A-Z][A-Z ]*[A-Z])\b:?\s*(.*)", text, re.S)
    return (m.group(1).capitalize(), m.group(2)) if m else ("Note", text)

def soften(text):
    """'VEHICLE WEIGHT LIMIT: ...' -> 'Vehicle weight limit: ...' (all-caps is harder to read)."""
    return re.sub(r"\b[A-Z][A-Z ]{3,}[A-Z]\b", lambda m: m.group(0).capitalize(), text)

def build(plan, state):
    trace = state["trace"]
    calls = {c["n"]: c for c in trace["calls"]}
    runs = []
    for u, nums, *rest in trace["runs"]:
        cs = [calls[n] for n in nums if n in calls]
        runs.append({"n": u, "kind": "Full run" if u == 1 else "Update", "calls": cs, "affected": rest[0] if rest else [],
                     "tokens": sum(c["tokens"].get("total", 0) for c in cs),
                     "failed": not any(c["tokens"] for c in cs)})
    rejected = []
    for r in plan.get("rejected_or_unapplied", []):
        what, _, verdict = r.partition(" -> ")
        what = re.sub(r"\s*\[.*\]$", "", what)
        rejected.append({"what": what, "verdict": soften(re.sub(r"^(REJECTED|NOT APPLIED) - ", "", verdict)),
                         "rejected": verdict.startswith("REJECTED")})
    issues = [dict(zip(("title", "detail"), split_issue(w)), area=area_of(w)) for w in plan.get("warnings", [])]
    counts = {a: sum(1 for i in issues if i["area"] == a) for a, _ in AREAS}
    counts["overview"] = len(issues) + len(rejected)
    funds = {}
    for b in plan.get("budget", []):
        f = funds.setdefault(b["fund"], {"name": b["fund"], "spent": [], "unspent": 0})
        if b["use"] == "unspent": f["unspent"] = b["rs"]
        else: f["spent"].append(b)
    for f in funds.values():
        f["used"] = sum(x["rs"] for x in f["spent"]); f["total"] = f["used"] + f["unspent"]
    days = {}
    for t in plan.get("transport", []):
        days.setdefault(t["day"], []).append(t)
    slots = sorted({s["time"] for s in plan.get("shifts", [])})
    camps = list(dict.fromkeys(s["camp"] for s in plan.get("shifts", [])))
    grid = {(s["camp"], s["time"]): s["volunteers"] for s in plan.get("shifts", [])}
    return dict(plan=plan, s=plan["summary"], runs=runs, rejected=rejected, issues=issues, counts=counts, funds=list(funds.values()),
                days=sorted(days.items()), slots=slots, camps=camps, grid=grid,
                total_tokens=sum(r["tokens"] for r in runs), model=trace["calls"][-1]["model"] if trace["calls"] else "none",
                updated=time.strftime("%H:%M:%S", time.localtime(version())))

@app.template_filter("rs")
def rs(v):
    try: return f"Rs {float(v):,.0f}"
    except (TypeError, ValueError): return str(v)

@app.template_filter("readable")
def readable(v):
    return str(v).replace("_", " ")

@app.template_filter("n")
def n(v):
    try: return f"{float(v):,.0f}"
    except (TypeError, ValueError): return str(v)

@app.route("/")
def home():
    return redirect(url_for("area", name="overview"))

@app.route("/area/<name>")
def area(name):
    if name not in dict(AREAS): abort(404)
    data = load()
    ctx = build(*data) if data else {}
    return render_template("index.html", areas=AREAS, current=name, has_plan=bool(data), version=version(), **ctx)

@app.route("/api/version")
def api_version():
    return jsonify(version=version())

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000)

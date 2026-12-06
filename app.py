"""Web interface (Flask): shows the plan and trace that `python3 relief.py <file>` saved in out/.
A file uploaded here is saved and run through that same one command, so every message is handled the same way.
Run:  venv/bin/python app.py   then open http://127.0.0.1:5000"""
import json, os, re, shutil, subprocess, sys, threading, time
from flask import Flask, render_template, redirect, url_for, jsonify, abort, request, flash, Response, session
from services import store
from core import report
from core.input import InputError, convert_bytes

app = Flask(__name__, template_folder="web/templates", static_folder="web/static")
app.secret_key = os.urandom(16)                 # only for the one-time result banner
app.config["MAX_CONTENT_LENGTH"] = 1024 * 1024  # message files are small text
BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "out")
RUNNING = threading.Lock()                      # one planner run at a time

AREAS = [("overview", "Overview"), ("shelter", "Shelter"), ("food", "Food"), ("transport", "Transport"),
         ("medical", "Medical"), ("budget", "Budget"), ("shifts", "Shifts"), ("decisions", "Decisions"), ("trace", "Trace"), ("history", "History")]
# which warnings belong to which area (by the label code writes in front of each warning)
WARN_AREA = [("SHELTER", "shelter"), ("FOOD", "food"), ("CASH", "budget"), ("TRANSPORT FUND", "budget"), ("TRANSPORT", "transport"),
             ("MEDICINE", "medical"), ("MEDICAL", "medical"), ("BEDDING", "shelter"), ("VOLUNTEER", "shifts"), ("SHIFT", "shifts"),
             ("doctor", "shifts"), ("MISSING", "overview")]

def load():
    """(plan, state, source). The plan comes from PostgreSQL when it holds the newest run; otherwise from out/ files."""
    try:
        plan = json.load(open(os.path.join(OUT, "plan.json"), encoding="utf-8"))
        state = json.load(open(os.path.join(OUT, "state.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return None
    db_plan, info = store.latest_plan()
    if db_plan is not None and info.get("run") == state.get("batch"):
        return db_plan, state, f"PostgreSQL (pack {info['pack']}, run {info['run']})"
    return plan, state, "files in out/" + (f" (database: {info})" if isinstance(info, str) else " (database behind; newest run not saved)")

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

def build(plan, state, source=''):
    trace = state["trace"]
    calls = {c["n"]: c for c in trace["calls"]}
    runs = []
    for u, nums, *rest in trace["runs"]:
        cs = [calls[n] for n in nums if n in calls]
        runs.append({"n": u, "kind": "Full run" if u == 1 else "Update", "calls": cs, "affected": rest[0] if rest else [],
                     "file": rest[1] if len(rest) > 1 else "not recorded",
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
                per_file=report.per_file(trace), updated=time.strftime("%H:%M:%S", time.localtime(version())), source=source)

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
    current_version = version()
    data = None if session.get("cleared_version") == current_version else load()
    ctx = build(*data) if data else {}
    if name == "history":
        ctx["history"], ctx["history_error"] = store.history()
    return render_template("index.html", areas=AREAS, current=name, has_plan=bool(data), version=current_version, imap=imap_ready(), **ctx)

@app.post("/clear-dashboard")
def clear_dashboard():
    session["cleared_version"] = version()
    flash(("ok", "Dashboard cleared for this browser. Saved plans and history are unchanged."))
    return redirect(url_for("area", name="overview"))

@app.route("/export.pdf")
def export_pdf():
    from services import pdf_export
    data = load()
    if not data:
        flash(("bad", "There is no plan to export yet. Upload a message pack first.")); return redirect(url_for("area", name="overview"))
    ctx = build(*data)
    body = pdf_export.make_pdf(ctx["plan"], ctx["runs"], ctx["source"])
    name = f"relief-plan-{time.strftime('%Y%m%d-%H%M')}.pdf"
    how = "inline" if request.args.get("inline") else "attachment"  # inline: shown in the page's full-plan preview
    return Response(body, mimetype="application/pdf", headers={"Content-Disposition": f'{how}; filename="{name}"'})

def run_pack(text, fname, mode, back, note=""):
    """Save the text to out/uploads/ and run exactly the one command on it. Same path for every source."""
    if not RUNNING.acquire(blocking=False):
        flash(("bad", "The planner is already running. Wait for it to finish, then try again.")); return redirect(back)
    try:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        if mode == "new_pack" and os.path.exists(os.path.join(OUT, "state.json")):
            keep = os.path.join(OUT, "archive", stamp)   # the old plan is kept, never deleted
            os.makedirs(keep, exist_ok=True)
            for name in ("state.json", "plan.json", "final.txt"):
                if os.path.exists(os.path.join(OUT, name)): shutil.move(os.path.join(OUT, name), keep)
        os.makedirs(os.path.join(OUT, "uploads"), exist_ok=True)
        path = os.path.join(OUT, "uploads", f"{stamp}_{re.sub(r'[^A-Za-z0-9._-]', '_', fname)}")
        open(path, "w", encoding="utf-8").write(text)
        t0 = time.time()
        try:  # exactly the one command, on the saved file
            r = subprocess.run([sys.executable, os.path.join(BASE, "relief.py"), path], cwd=BASE,
                               capture_output=True, text=True, timeout=150)
        except subprocess.TimeoutExpired:
            flash(("bad", "The planner took longer than 150 s and was stopped. The last plan is kept.")); return redirect(back)
        secs = time.time() - t0
        out = r.stdout + r.stderr
        tok = re.findall(r"TOTAL TOKENS for run \d+ \(([^;]+); calls (\[[^\]]*\]).*?\): (\d+)", out)
        if r.returncode != 0:
            flash(("bad", (out.strip().splitlines() or ["The planner stopped with an error."])[-1]))
        elif "already applied" in out:
            flash(("info", f"{fname} was already applied. The plan is unchanged and no model call was made."))
        elif "MODEL FAILED" in out:
            detail = next((line.partition(": ")[2] for line in out.splitlines() if line.startswith("MODEL FAILED:")), "")
            flash(("bad", f"{fname} was not applied. {detail or 'The previous plan is kept.'}"))
        else:
            kind, calls, n = tok[-1] if tok else ("run", "[]", "0")
            flash(("ok", f"{note}{fname} applied ({kind}) in {secs:.1f} s · {len(json.loads(calls))} model call(s) · {int(n):,} tokens."))
    finally:
        RUNNING.release()
    return redirect(back)

def email_pack(messages, mode):
    """Emails -> pack text via ingest.py (plain code). Returns (text, note) or (None, reason).
    Remembers emails already applied to this plan (out/email_seen.json), so a re-sent email is not applied twice."""
    import ingest
    seen_file = os.path.join(OUT, "email_seen.json")
    earlier = []
    if mode != "new_pack" and os.path.exists(seen_file):
        try: earlier = json.load(open(seen_file, encoding="utf-8"))
        except ValueError: earlier = []
    text, report = ingest.build(messages, earlier)
    if not text.strip():
        return None, "Nothing new to apply: " + "; ".join(report) + "."
    os.makedirs(OUT, exist_ok=True)
    json.dump(earlier, open(seen_file, "w", encoding="utf-8"))
    return text, "Email: " + "; ".join(report) + ". "

@app.route("/upload", methods=["POST"])
def upload():
    back = request.form.get("back") or url_for("area", name="overview")
    mode = request.form.get("mode")
    f = request.files.get("file")
    if not f or not f.filename:
        flash(("bad", "Choose a message file first (drop it on the box or click Browse).")); return redirect(back)
    raw = f.read()
    if re.search(r"\.(eml|mbox)$", f.filename, re.I):  # emails: turned into a plain-text pack first, then the same command
        import email, email.policy, mailbox, tempfile
        try:
            if f.filename.lower().endswith(".mbox"):
                with tempfile.NamedTemporaryFile(suffix=".mbox") as tmp:
                    tmp.write(raw); tmp.flush()
                    msgs = [email.message_from_bytes(bytes(m), policy=email.policy.default) for m in mailbox.mbox(tmp.name)]
            else:
                msgs = [email.message_from_bytes(raw, policy=email.policy.default)]
            text, note = email_pack(msgs, mode)
        except Exception as e:
            text, note = None, f"Could not read {f.filename} as email ({type(e).__name__})."
        if text is None:
            flash(("bad", note)); return redirect(back)
        return run_pack(text, re.sub(r"\.(eml|mbox)$", ".txt", f.filename, flags=re.I), mode, back, note)
    try:
        text = convert_bytes(f.filename, raw)
    except InputError as e:
        flash(("bad", f"{e} Nothing was changed; no model call was made.")); return redirect(back)
    filename = f.filename
    if os.path.splitext(filename)[1].lower() not in (".txt", ".text"):
        filename = os.path.splitext(filename)[0] + ".txt"
    return run_pack(text, filename, mode, back)

@app.route("/fetch-email", methods=["POST"])
def fetch_email():
    """Read the inbox (IMAP, read-only; settings from .env) and run the result as a pack or a message."""
    import ingest
    back = request.form.get("back") or url_for("area", name="overview")
    try:
        text, note = email_pack(list(ingest.from_imap()), request.form.get("mode"))
    except SystemExit as e:
        text, note = None, str(e)
    except Exception as e:
        text, note = None, f"Could not read the inbox ({type(e).__name__}). Check IMAP settings in .env."
    if text is None:
        flash(("bad", note)); return redirect(back)
    return run_pack(text, f"inbox-{time.strftime('%H%M%S')}.txt", request.form.get("mode"), back, note)

def imap_ready():
    store.load_env()
    return all(os.environ.get(k) for k in ("IMAP_HOST", "IMAP_USER", "IMAP_PASSWORD"))

@app.route("/api/version")
def api_version():
    return jsonify(version=version())

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)))

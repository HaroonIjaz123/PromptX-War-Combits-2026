"""FastAPI server: a REST API over the same planner. Every message still goes through the one command
(python3 relief.py <file>), so the API, the web UI and the terminal all update the same plan.
Run:  uvicorn api.main:app --host 0.0.0.0 --port 8000      Docs: /docs"""
import json, os, re, subprocess, sys, threading, time
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import Response

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
from core import report                      # noqa: E402
from services import store, pdf_export       # noqa: E402

OUT = os.path.join(BASE, "out")
RUNNING = threading.Lock()
app = FastAPI(title="Flood Relief Planner API", version="1.0",
              description="Upload relief messages, read the plan, trace, history and PDF.")

def _load(name):
    try:
        return json.load(open(os.path.join(OUT, name), encoding="utf-8"))
    except (OSError, ValueError):
        raise HTTPException(404, "No plan yet. POST a message pack to /api/messages first.")

def _runs(state):
    calls = {c["n"]: c for c in state["trace"]["calls"]}
    return [{"n": u, "kind": "Full run" if u == 1 else "Update", "file": rest[1] if len(rest) > 1 else "",
             "calls": [calls[n] for n in nums if n in calls],
             "tokens": sum(calls[n]["tokens"].get("total", 0) for n in nums if n in calls)}
            for u, nums, *rest in state["trace"]["runs"]]

@app.get("/api/health")
def health():
    conn, why = store.connect()
    if conn: conn.close()
    return {"status": "ok", "database": "connected" if conn else why}

@app.get("/api/plan")
def plan():
    return _load("plan.json")

@app.get("/api/trace")
def trace():
    state = _load("state.json")
    runs = _runs(state)
    return {"runs": [{k: v for k, v in r.items() if k != "calls"} | {"calls": len(r["calls"])} for r in runs],
            "tokens_per_file": {f: {"tokens": n, "calls": k} for f, (n, k) in report.per_file(state["trace"]).items()},
            "total_tokens": sum(r["tokens"] for r in runs), "calls": state["trace"]["calls"]}

@app.get("/api/history")
def history():
    rows, why = store.history()
    return {"database": why or "connected", "runs": [dict(r, at=str(r["at"])) for r in rows]}

@app.get("/api/plan.pdf")
def plan_pdf():
    plan, state = _load("plan.json"), _load("state.json")
    return Response(pdf_export.make_pdf(plan, _runs(state), "files in out/"), media_type="application/pdf",
                    headers={"Content-Disposition": 'inline; filename="relief-plan.pdf"'})

@app.post("/api/messages")
async def messages(file: UploadFile = File(...), mode: str = Form("message")):
    """mode=message updates the plan; mode=new_pack starts a new plan (the old one is archived, not deleted)."""
    raw = await file.read()
    if len(raw) > 1024 * 1024: raise HTTPException(413, "File is over 1 MB.")
    if not raw.strip(): raise HTTPException(400, "File is empty. Nothing was changed; no model call was made.")
    if not RUNNING.acquire(blocking=False): raise HTTPException(409, "The planner is already running. Try again shortly.")
    try:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        if mode == "new_pack" and os.path.exists(os.path.join(OUT, "state.json")):
            keep = os.path.join(OUT, "archive", stamp); os.makedirs(keep, exist_ok=True)
            for n in ("state.json", "plan.json", "final.txt"):
                if os.path.exists(os.path.join(OUT, n)): os.replace(os.path.join(OUT, n), os.path.join(keep, n))
        os.makedirs(os.path.join(OUT, "uploads"), exist_ok=True)
        path = os.path.join(OUT, "uploads", f"{stamp}_{re.sub(r'[^A-Za-z0-9._-]', '_', file.filename or 'message.txt')}")
        with open(path, "wb") as f: f.write(raw)
        t0 = time.time()
        r = subprocess.run([sys.executable, os.path.join(BASE, "relief.py"), path], cwd=BASE,
                           capture_output=True, text=True, timeout=150)  # exactly the one command
        out = r.stdout + r.stderr
        tok = re.findall(r"TOTAL TOKENS for run \d+ \(([^;]+); calls (\[[^\]]*\]).*?\): (\d+)", out)
        status = ("error" if r.returncode else "already applied" if "already applied" in out
                  else "model failed" if "MODEL FAILED" in out else "applied")
        return {"status": status, "file": file.filename, "seconds": round(time.time() - t0, 2),
                "run": tok[-1][0] if tok else None, "calls": len(json.loads(tok[-1][1])) if tok else 0,
                "tokens": int(tok[-1][2]) if tok and status == "applied" else 0,
                "message": out.strip().splitlines()[-1] if out.strip() else ""}
    finally:
        RUNNING.release()

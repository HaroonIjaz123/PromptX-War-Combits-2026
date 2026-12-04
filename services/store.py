"""PostgreSQL storage: every run, model call, fact and plan is saved, so the plan and its history live in a database.
Optional by design: if DATABASE_URL is not set, psycopg is missing, or the server is down, the planner still runs
from the files in out/ and only prints a warning. The test run can never fail because of the database."""
import json, os

SCHEMA = """
CREATE TABLE IF NOT EXISTS packs (id SERIAL PRIMARY KEY, started_at TIMESTAMPTZ DEFAULT now());
CREATE TABLE IF NOT EXISTS runs (
  id SERIAL PRIMARY KEY, pack_id INT REFERENCES packs(id) ON DELETE CASCADE, run_no INT, kind TEXT,
  file_name TEXT, input_text TEXT, status TEXT, seconds REAL, calls INT, tokens INT, created_at TIMESTAMPTZ DEFAULT now());
CREATE TABLE IF NOT EXISTS model_calls (
  id SERIAL PRIMARY KEY, run_id INT REFERENCES runs(id) ON DELETE CASCADE, n INT, model TEXT, area TEXT, why TEXT,
  input TEXT, output TEXT, input_tokens INT, output_tokens INT, total_tokens INT);
CREATE TABLE IF NOT EXISTS facts (
  id SERIAL PRIMARY KEY, run_id INT REFERENCES runs(id) ON DELETE CASCADE, type TEXT, msg TEXT, msg_date TEXT, data JSONB);
CREATE TABLE IF NOT EXISTS plans (
  id SERIAL PRIMARY KEY, run_id INT REFERENCES runs(id) ON DELETE CASCADE, plan JSONB, created_at TIMESTAMPTZ DEFAULT now());
CREATE INDEX IF NOT EXISTS runs_pack ON runs(pack_id);
"""

def load_env():
    env = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")  # project root
    if os.path.exists(env):
        for line in open(env, encoding="utf-8"):
            k, sep, v = line.strip().partition("=")
            if sep and not k.startswith("#"): os.environ.setdefault(k, v.strip().strip('"'))

def connect():
    """A connection, or None with the reason. Never raises."""
    load_env()
    url = os.environ.get("DATABASE_URL")
    if not url: return None, "DATABASE_URL not set in .env"
    try:
        import psycopg
    except ImportError:
        return None, "psycopg not installed (run with venv/bin/python)"
    try:
        conn = psycopg.connect(url, connect_timeout=3, autocommit=False)
        conn.execute(SCHEMA)
        return conn, None
    except Exception as e:
        return None, f"cannot reach PostgreSQL ({type(e).__name__})"

def save_run(state, plan, file_name, text, status, seconds):
    """Save the newest run (its calls, facts and the plan). Returns a short status line for the terminal."""
    conn, why = connect()
    if conn is None: return f"Database: not saved ({why}); files in out/ are complete."
    try:
        with conn:
            batch = state["batch"]
            run = state["trace"]["runs"][-1] if state["trace"]["runs"] else [batch, [], []]
            pack = conn.execute("SELECT pack_id FROM runs WHERE run_no=%s-1 ORDER BY id DESC LIMIT 1", (batch,)).fetchone()
            if batch <= 1 or pack is None:
                pack = conn.execute("INSERT INTO packs DEFAULT VALUES RETURNING id").fetchone()
            calls = [c for c in state["trace"]["calls"] if c["n"] in run[1]]
            tokens = sum(c["tokens"].get("total", 0) for c in calls)
            rid = conn.execute(
                "INSERT INTO runs (pack_id, run_no, kind, file_name, input_text, status, seconds, calls, tokens) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
                (pack[0], batch, "full run" if batch == 1 else "update", file_name, text, status, seconds, len(calls), tokens)).fetchone()[0]
            for c in calls:
                t = c.get("tokens") or {}
                conn.execute("INSERT INTO model_calls (run_id, n, model, area, why, input, output, input_tokens, output_tokens, total_tokens) "
                             "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
                             (rid, c["n"], c["model"], c["area"], c.get("why"), c["input"], c["output"], t.get("input"), t.get("output"), t.get("total")))
            for f in state["facts"]:
                if f.get("_batch") == batch:
                    conn.execute("INSERT INTO facts (run_id, type, msg, msg_date, data) VALUES (%s,%s,%s,%s,%s)",
                                 (rid, f.get("type"), f.get("msg"), f.get("date"), json.dumps(f)))
            conn.execute("INSERT INTO plans (run_id, plan) VALUES (%s,%s)", (rid, json.dumps(plan)))
        return f"Database: saved run {batch} of pack {pack[0]} to PostgreSQL."
    except Exception as e:
        return f"Database: not saved ({type(e).__name__}: {e}); files in out/ are complete."
    finally:
        conn.close()

def latest_plan():
    """(plan, run row) of the newest saved plan, or (None, reason)."""
    conn, why = connect()
    if conn is None: return None, why
    try:
        row = conn.execute("SELECT p.plan, r.pack_id, r.run_no FROM plans p JOIN runs r ON r.id=p.run_id ORDER BY p.id DESC LIMIT 1").fetchone()
        return (row[0], {"pack": row[1], "run": row[2]}) if row else (None, "no plan saved yet")
    except Exception as e:
        return None, type(e).__name__
    finally:
        conn.close()

def history(limit=50):
    """Newest runs first, for the History view. [] if the database is off."""
    conn, why = connect()
    if conn is None: return [], why
    try:
        rows = conn.execute("SELECT r.pack_id, r.run_no, r.kind, r.file_name, r.status, r.seconds, r.calls, r.tokens, r.created_at, "
                            "(SELECT count(*) FROM facts f WHERE f.run_id=r.id) FROM runs r ORDER BY r.id DESC LIMIT %s", (limit,)).fetchall()
        keys = ("pack", "run", "kind", "file", "status", "seconds", "calls", "tokens", "at", "facts")
        return [dict(zip(keys, r)) for r in rows], None
    except Exception as e:
        return [], type(e).__name__
    finally:
        conn.close()

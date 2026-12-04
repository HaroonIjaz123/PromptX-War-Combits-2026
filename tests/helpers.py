"""Shared test helpers. Tests run in a sandbox copy of the project so the real out/ plan is never touched,
and any PostgreSQL rows a test creates are deleted afterwards."""
import os, shutil, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
PY = os.path.join(ROOT, "venv", "bin", "python")
LINKS = ("core", "services", "web", "relief.py", "app.py", "ingest.py", "venv", ".env")

def sandbox():
    """A temp folder with links to the code, venv and .env, and its own empty out/."""
    d = tempfile.mkdtemp(prefix="relief-test-")
    for name in LINKS:
        if os.path.exists(os.path.join(ROOT, name)):
            os.symlink(os.path.join(ROOT, name), os.path.join(d, name))
    return d

def write(d, name, text):
    p = os.path.join(d, name)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f: f.write(text)
    return p

def relief(d, path, cwd=None, env=None):
    """Run the one command exactly as a user would: python3 relief.py <file>."""
    return subprocess.run(["python3", os.path.join(d, "relief.py"), path], cwd=cwd or d, capture_output=True, text=True,
                          timeout=150, env=dict(os.environ, **(env or {})))

def db_max_pack():
    from services import store
    conn, _ = store.connect()
    if conn is None: return None
    try: return conn.execute("SELECT coalesce(max(id), 0) FROM packs").fetchone()[0]
    finally: conn.close()

def db_cleanup(since):
    """Delete packs (and their runs, calls, facts, plans) created after `since`."""
    if since is None: return
    from services import store
    conn, _ = store.connect()
    if conn is None: return
    with conn: conn.execute("DELETE FROM packs WHERE id > %s", (since,))
    conn.close()

def remove(d):
    shutil.rmtree(d, ignore_errors=True)

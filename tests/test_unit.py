"""Unit tests: every plain-code part, no model calls, no tokens.
Run all tests:  venv/bin/python -m unittest discover -s tests -v"""
import email, email.policy, json, os, subprocess, unittest
from email.message import EmailMessage
from helpers import ROOT, PY, sandbox, write, relief, remove
from core import reader, report, planner
import ingest
from services import store, pdf_export

def mail(frm, date, subject, body, attach=None):
    m = EmailMessage()
    if frm: m["From"] = frm
    if date: m["Date"] = date
    if subject: m["Subject"] = subject
    m.set_content(body)
    if attach: m.add_attachment(b"x", maintype="application", subtype="pdf", filename=attach)
    return email.message_from_bytes(bytes(m), policy=email.policy.default)

class Planner(unittest.TestCase):
    def test_edge_cases(self):
        """Number parsing, name variants, doctors, trip limits, shifts, proposals, shortages, fund top-ups."""
        r = subprocess.run([PY, os.path.join(ROOT, "tests", "edge_cases.py")], capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertRegex(r.stdout, r"(\d+)/\1 passed")  # every edge case passes, however many there are

    def test_no_pack_facts_typed_in_code(self):
        """Disqualification guard: no sample-pack names or numbers in the code."""
        import re  # names are read from the pack file at test time, so this test types in no facts either
        pack = open(os.path.join(ROOT, "packs", "sample_pack.txt"), encoding="utf-8").read()
        words = set(re.findall(r"\b[A-Z][a-z]+ [A-Z][a-z]+\b", pack)) - {"From: District"}
        self.assertGreater(len(words), 3)
        for folder in ("core", "services"):
            for f in os.listdir(os.path.join(ROOT, folder)):
                if f.endswith(".py"):
                    src = open(os.path.join(ROOT, folder, f), encoding="utf-8").read()
                    for w in words: self.assertFalse(w in src, f"pack fact {w!r} found in {folder}/{f}")

class Reader(unittest.TestCase):
    def test_split_messages_on_blank_lines(self):
        self.assertEqual(reader.split("a\nb\n\n\nc"), ["a\nb", "c"])
        self.assertEqual(reader.split("one message only"), ["one message only"])

    def test_incomplete_facts_are_named(self):
        bad = reader.incomplete({"facts": [{"type": "camp", "m": 1}, {"type": "vehicle", "name": "x", "capacity_kg": 1, "m": 2}]})
        self.assertEqual(len(bad), 1); self.assertIn("missing name", bad[0])

    def test_long_message_is_shortened_for_citations(self):
        self.assertTrue(reader.short("x " * 200).endswith("…"))

class Report(unittest.TestCase):
    TRACE = {"calls": [{"n": 1, "model": "m", "area": "reading", "input": "i", "output": "o", "tokens": {"total": 100}},
                       {"n": 2, "model": "m", "area": "reading", "input": "i", "output": "o", "tokens": {"total": 40}}],
             "runs": [[1, [1], ["food"], "pack.txt"], [2, [2], [], "msg.txt"]]}

    def test_tokens_per_file(self):
        self.assertEqual(report.per_file(self.TRACE), {"pack.txt": (100, 1), "msg.txt": (40, 1)})

    def test_text_trace_has_every_required_part(self):
        t = report.text_trace(self.TRACE, {"decisions": ["d"], "stale": [], "rejected_or_unapplied": [], "warnings": [], "ignored": []})
        for part in ("=== CALL 1 | model=m | area=reading", "--- TOKENS (reported by model)", "TOTAL TOKENS for run 1",
                     "TOTAL TOKENS for run 2 (update", "TOKENS PER FILE", "TOTAL TOKENS all calls: 140"):
            self.assertIn(part, t)

class Ingest(unittest.TestCase):
    def test_email_cleaning_dedupe_order_unknown(self):
        msgs = [mail("Supplier <s@x.org>", "Fri, 04 Dec 2026 09:00:00 +0500", "Re: rate", "New rate Rs 1 per kg.\n\nOn Thu someone wrote:\n> old?", "list.pdf"),
                mail("Supplier <s@x.org>", "Fri, 04 Dec 2026 10:00:00 +0500", "rate", "New rate Rs 1 per kg!"),
                mail("Office <o@x.org>", "Wed, 02 Dec 2026 08:00:00 +0500", "Sites", "Site A takes 10 people.\n--\nOffice signature"),
                mail(None, None, None, "No sender here.")]
        text, rep = ingest.build(msgs)
        self.assertTrue(text.startswith("1. From: Office"))               # sorted by date
        self.assertNotIn("old?", text); self.assertNotIn("signature", text)  # quotes and signature removed
        self.assertIn("[attachments, not read: list.pdf]", text)
        self.assertIn("From: unknown, email, unknown", text)              # never guessed
        self.assertEqual(text.count("From:"), 3)                          # duplicate merged
        self.assertTrue(any("merged duplicate" in r for r in rep))
        self.assertEqual(ingest.build(msgs)[0], text)                     # same input, same file

    def test_already_applied_email_is_not_repeated(self):
        m = [mail("A <a@x.org>", "Fri, 04 Dec 2026 09:00:00 +0500", "s", "hello")]
        earlier = []
        self.assertTrue(ingest.build(m, earlier)[0].strip())
        text, rep = ingest.build(m, earlier)
        self.assertFalse(text.strip()); self.assertIn("already applied", rep[-1])

    def test_garbage_is_not_an_email(self):
        text, rep = ingest.build([email.message_from_bytes(b"\x00\x01garbage", policy=email.policy.default)])
        self.assertFalse(text.strip())

class Store(unittest.TestCase):
    def test_database_off_never_raises(self):
        old = os.environ.pop("DATABASE_URL", None)
        try:
            os.environ["DATABASE_URL"] = "postgresql://nobody@127.0.0.1:1/none"
            conn, why = store.connect()
            self.assertIsNone(conn); self.assertIn("cannot reach", why)
            self.assertIn("not saved", store.save_run({"batch": 1, "trace": {"calls": [], "runs": []}, "facts": []}, {}, "f", "t", "applied", 1))
            self.assertEqual(store.history()[0], [])
        finally:
            os.environ.pop("DATABASE_URL", None)
            if old: os.environ["DATABASE_URL"] = old

class Pdf(unittest.TestCase):
    def test_pdf_export_builds(self):
        plan = {"summary": {"families": 1}, "shelter": [{"name": "A", "capacity": 2, "people": 1, "women_children": 1, "others": 0}],
                "warnings": ["W: x"], "rejected_or_unapplied": ["p [m] -> REJECTED - RULE: y"], "decisions": ["d"]}
        b = pdf_export.make_pdf(plan, [{"n": 1, "kind": "Full run", "file": "f.txt", "calls": [], "tokens": 5}], "test")
        self.assertTrue(b.startswith(b"%PDF")); self.assertGreater(len(b), 1000)

class Runner(unittest.TestCase):
    """The one command's safety paths that need no model call. The database is switched off so nothing is saved."""
    NO_DB = {"DATABASE_URL": ""}
    def setUp(self): self.d = sandbox()
    def tearDown(self): remove(self.d)

    def test_missing_file(self):
        r = relief(self.d, "nope.txt", env=self.NO_DB); self.assertNotEqual(r.returncode, 0); self.assertIn("Cannot read", r.stdout + r.stderr)

    def test_empty_file_makes_no_model_call(self):
        r = relief(self.d, write(self.d, "e.txt", "  \n"), env=self.NO_DB)
        self.assertIn("no model call made", r.stdout + r.stderr); self.assertFalse(os.path.exists(os.path.join(self.d, "out", "state.json")))

    def test_damaged_state_keeps_last_plan(self):
        write(self.d, "out/state.json", "{bad"); write(self.d, "out/plan.json", '{"kept": 1}')
        r = relief(self.d, write(self.d, "m.txt", "hello"), env=self.NO_DB)
        self.assertIn("damaged", r.stdout + r.stderr)
        self.assertEqual(json.load(open(os.path.join(self.d, "out", "plan.json"))), {"kept": 1})

    def test_model_failure_keeps_previous_plan(self):
        r = relief(self.d, write(self.d, "m.txt", "hello"), env=dict(self.NO_DB, GEMINI_MODEL="no-such-model", GEMINI_BACKUP="no-such-model-2"))
        self.assertIn("MODEL FAILED", r.stdout)
        trace = json.load(open(os.path.join(self.d, "out", "state.json")))["trace"]
        self.assertEqual(len(trace["calls"]), 3)                       # retry order: first, backup, first again
        self.assertTrue(all(not c["tokens"] for c in trace["calls"]))  # honest: no tokens reported for failed calls

if __name__ == "__main__":
    unittest.main(verbosity=2)

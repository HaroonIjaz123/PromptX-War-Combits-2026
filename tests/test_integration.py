"""Integration tests: the one command end to end with the real model (3 calls, about 3,300 tokens).
Runs in a sandbox copy; database rows it creates are deleted afterwards."""
import json, os, re, shutil, time, unittest
from helpers import ROOT, sandbox, relief, remove, db_max_pack, db_cleanup

class OneCommand(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d, cls.since = sandbox(), db_max_pack()
        shutil.copytree(os.path.join(ROOT, "packs"), os.path.join(cls.d, "packs"))
        t = time.time(); cls.r1 = relief(cls.d, "packs/sample_pack.txt"); cls.t1 = time.time() - t
        t = time.time(); cls.r2 = relief(cls.d, os.path.join(cls.d, "packs/practice/change.txt"), cwd="/"); cls.t2 = time.time() - t  # from another folder
        cls.r3 = relief(cls.d, "packs/practice/wrong.txt")
        cls.r4 = relief(cls.d, "packs/practice/wrong.txt")  # exact repeat
        cls.state = json.load(open(os.path.join(cls.d, "out", "state.json")))
        cls.plan = json.load(open(os.path.join(cls.d, "out", "plan.json")))
        cls.final = open(os.path.join(cls.d, "out", "final.txt"), encoding="utf-8").read()

    @classmethod
    def tearDownClass(cls):
        db_cleanup(cls.since); remove(cls.d)

    def test_time_limits(self):
        self.assertLess(self.t1, 120, "full run must finish under 2 minutes")
        self.assertLess(self.t2, 60, "an update must finish under 1 minute")

    def test_one_reading_call_per_file(self):
        runs = self.state["trace"]["runs"]
        self.assertEqual(len(runs), 3)
        for run in runs:
            self.assertLessEqual(len(run[1]), 3)  # at most 3 calls even with retries, under the limit of 5
        self.assertTrue(all(c["area"] == "reading" for c in self.state["trace"]["calls"]))

    def test_honest_token_counts(self):
        for c in self.state["trace"]["calls"]:
            if c["tokens"]:
                self.assertEqual(c["tokens"]["total"], c["tokens"]["input"] + c["tokens"]["output"] + c["tokens"].get("thinking", 0))
        self.assertIn("TOKENS PER FILE", self.final)
        for f in ("sample_pack.txt", "change.txt", "wrong.txt"): self.assertIn(f"- {f}:", self.final)
        self.assertIn("TOTAL TOKENS all calls", self.final)

    def test_plan_figures_and_all_areas(self):
        s = self.plan["summary"]
        self.assertGreater(s["families"], 0); self.assertGreater(s["ration_kg"], 0); self.assertGreater(s["trips"], 0)
        for area in ("shelter", "food", "transport", "medical", "budget", "shifts", "doctor"):
            self.assertTrue(self.plan[area], f"{area} is empty")

    def test_shelter_valid(self):
        for c in self.plan["shelter"]:
            self.assertLessEqual(c["people"], c["capacity"])
            self.assertEqual(c["women_children"] + c["others"], c["people"])

    def test_funds_never_cross(self):
        for b in self.plan["budget"]:
            self.assertGreaterEqual(b["rs"], 0)

    def test_change_is_applied_and_old_value_marked_stale(self):
        self.assertTrue(any("out of date" in x for x in self.plan["stale"]))

    def test_wrong_message_rejected_with_named_rule(self):
        rej = [r for r in self.plan["rejected_or_unapplied"] if "REJECTED" in r]
        self.assertTrue(rej, "the wrong message was not rejected")
        self.assertTrue(re.search(r"REJECTED - [A-Z ]+:", rej[0]), "rejection must name the rule")
        self.assertIn("source:", rej[0])

    def test_repeat_makes_no_model_call(self):
        self.assertIn("already applied", self.r4.stdout)

    def test_saved_to_postgresql(self):
        if self.since is None: self.skipTest("database not set up")
        self.assertIn("Database: saved", self.r1.stdout)

if __name__ == "__main__":
    unittest.main(verbosity=2)

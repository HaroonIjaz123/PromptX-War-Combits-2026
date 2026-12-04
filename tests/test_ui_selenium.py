"""Selenium UI tests: headless Chrome clicks through every feature of the web page (about 4 model calls).
Runs the app from a sandbox copy on port 5055; the real out/ plan is never touched; database rows are cleaned up."""
import email.policy, os, shutil, subprocess, time, unittest, urllib.request
from email.message import EmailMessage
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from helpers import ROOT, PY, sandbox, write, relief, remove, db_max_pack, db_cleanup

PORT = 5055
URL = f"http://127.0.0.1:{PORT}"
TABS = ["overview", "shelter", "food", "transport", "medical", "budget", "shifts", "decisions", "trace", "history"]

class WebUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d, cls.since = sandbox(), db_max_pack()
        shutil.copytree(os.path.join(ROOT, "packs"), os.path.join(cls.d, "packs"))
        env = dict(os.environ, PORT=str(PORT), IMAP_HOST="")  # no inbox reads during tests
        cls.server = subprocess.Popen([PY, "app.py"], cwd=cls.d, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            try: urllib.request.urlopen(URL + "/api/version", timeout=1); break
            except Exception: time.sleep(0.2)
        o = webdriver.ChromeOptions()
        for a in ("--headless=new", "--no-sandbox", "--window-size=1280,1000"): o.add_argument(a)
        cls.b = webdriver.Chrome(options=o)
        cls.b.implicitly_wait(2)

    @classmethod
    def tearDownClass(cls):
        cls.b.quit(); cls.server.terminate(); cls.server.wait(5)
        db_cleanup(cls.since); remove(cls.d)

    # helpers
    def go(self, tab): self.b.get(f"{URL}/area/{tab}")
    def text(self): return self.b.find_element(By.TAG_NAME, "body").text
    def upload(self, path, mode=None, accept=True):
        self.go("overview")
        if mode: self.b.find_element(By.CSS_SELECTOR, f"input[name=mode][value={mode}]").click()
        self.b.find_element(By.ID, "file").send_keys(path)
        self.b.find_element(By.ID, "run").click()
        if mode == "new_pack":  # the page asks for confirmation before replacing the plan
            try:
                WebDriverWait(self.b, 3).until(EC.alert_is_present())
                a = self.b.switch_to.alert
                a.accept() if accept else a.dismiss()
            except Exception: pass
        def done(b):  # the page reloaded and shows a result banner (ignore the old page while it unloads)
            try: return b.find_elements(By.CSS_SELECTOR, "main .alert[role=status]") and "Running" not in b.find_element(By.ID, "run").text
            except Exception: return False
        if mode == "new_pack" and not accept:
            time.sleep(1); return self.text()  # cancelled: the page stays as it was
        WebDriverWait(self.b, 150).until(done)
        return self.text()

    # tests run in name order
    def test_01_empty_state(self):
        self.go("overview")
        self.assertIn("No plan yet", self.text())
        self.assertTrue(self.b.find_element(By.ID, "file").is_enabled())

    def test_02_upload_refuses_empty_and_non_text(self):
        t = self.upload(write(self.d, "empty.txt", " "))
        self.assertIn("is empty", t)
        t = self.upload(write(self.d, "image.png", "x"))
        self.assertIn("Not applied", t); self.assertIn("Nothing was changed", t)

    def test_03_upload_pack_starts_plan(self):
        t = self.upload(os.path.join(self.d, "packs", "sample_pack.txt"))
        self.assertIn("applied (full run)", t)
        self.assertRegex(t, r"\d+ model call\(s\) · [\d,]+ tokens")
        self.assertIn("need", self.b.find_element(By.CSS_SELECTOR, ".pill").text)  # status pill shows issues

    def test_04_every_tab_loads_with_data(self):
        for tab in TABS:
            self.go(tab)
            body = self.text()
            self.assertNotIn("Internal Server Error", body, tab)
            self.assertNotIn("No plan yet", body, tab)
        self.go("shelter"); self.assertIn("places", self.text())
        self.go("transport"); self.assertIn("Day 1", self.text())
        self.go("budget"); self.assertIn("used of", self.text())
        self.go("shifts"); self.assertGreater(len(self.b.find_elements(By.CSS_SELECTOR, "table tbody tr")), 0)

    def test_05_tab_badges_and_current_tab(self):
        self.go("medical")
        cur = self.b.find_element(By.CSS_SELECTOR, "nav a[aria-current=page]")
        self.assertIn("Medical", cur.text)

    def test_06_upload_change_updates_plan(self):
        t = self.upload(os.path.join(self.d, "packs", "practice", "change.txt"), mode="message")
        self.assertIn("applied (update)", t)
        self.go("overview"); self.assertIn("Replaced", self.text())  # old price shown as out of date

    def test_07_wrong_message_rejected_with_rule(self):
        self.upload(os.path.join(self.d, "packs", "practice", "wrong.txt"), mode="message")
        self.go("overview")
        alert = self.b.find_element(By.CSS_SELECTOR, ".alert.bad").text
        self.assertIn("Rejected message", alert); self.assertIn("Rule broken", alert)

    def test_08_repeat_upload_makes_no_call(self):
        t = self.upload(os.path.join(self.d, "packs", "practice", "wrong.txt"), mode="message")
        self.assertIn("already applied", t)

    def test_09_trace_tokens_per_file_and_calls(self):
        self.go("trace"); t = self.text()
        self.assertIn("Tokens per file", t)
        for f in ("sample_pack.txt", "change.txt", "wrong.txt"): self.assertIn(f, t)
        self.b.find_element(By.CSS_SELECTOR, "details summary").click()
        self.assertIn("Why:", self.text())

    def test_10_history_from_postgresql(self):
        if self.since is None: self.skipTest("database not set up")
        self.go("history")
        self.assertGreaterEqual(len(self.b.find_elements(By.CSS_SELECTOR, "table tbody tr")), 3)

    def test_11_export_pdf(self):
        self.go("overview")
        href = self.b.find_element(By.PARTIAL_LINK_TEXT, "Export PDF").get_attribute("href")
        data = urllib.request.urlopen(href, timeout=30).read()
        self.assertTrue(data.startswith(b"%PDF"))

    def test_12_drag_and_drop_selects_file(self):
        self.go("overview")
        self.b.execute_script("""
            const dt = new DataTransfer(); dt.items.add(new File(["x"], "dropped.txt", {type: "text/plain"}));
            const drop = document.getElementById("drop");
            drop.dispatchEvent(new DragEvent("dragover", {dataTransfer: dt, bubbles: true}));
            drop.dispatchEvent(new DragEvent("drop", {dataTransfer: dt, bubbles: true}));""")
        self.assertIn("dropped.txt", self.b.find_element(By.ID, "picked").text)

    def test_13_email_upload(self):
        m = EmailMessage(); m["From"] = "Test Donor <d@example.org>"; m["Date"] = "Fri, 04 Dec 2026 10:00:00 +0500"
        m["Subject"] = "Relief"; m.set_content("Extra Rs 10,000 for the medical fund, medical use only.")
        p = os.path.join(self.d, "donor.eml"); f = open(p, "wb"); f.write(m.as_bytes(policy=email.policy.default)); f.close()
        t = self.upload(p, mode="message")
        self.assertIn("Email:", t); self.assertIn("applied (update)", t)

    def test_14_toast_after_terminal_run(self):
        self.go("overview")
        relief(self.d, write(self.d, "t.txt", "Camp manager: sab theek hai, koi tabdeeli nahi."))
        WebDriverWait(self.b, 15).until(lambda b: b.find_element(By.ID, "toast").is_displayed())
        self.b.find_element(By.CSS_SELECTOR, "#toast button").click()

    def test_15_dark_mode_toggle(self):
        self.go("overview")
        btn = self.b.find_element(By.ID, "theme-toggle"); before = btn.get_attribute("aria-pressed")
        btn.click()
        self.assertNotEqual(before, btn.get_attribute("aria-pressed"))

    def test_16_new_pack_cancel_then_accept_archives(self):
        self.upload(os.path.join(self.d, "packs", "practice", "change.txt"), mode="new_pack", accept=False)
        self.assertFalse(os.path.exists(os.path.join(self.d, "out", "archive")))  # cancelled: nothing moved
        t = self.upload(os.path.join(self.d, "packs", "sample_pack.txt"), mode="new_pack", accept=True)
        self.assertTrue(os.path.isdir(os.path.join(self.d, "out", "archive")))
        self.assertIn("applied (full run)", t)  # old plan archived, new plan started

    def test_17_phone_layout_no_sideways_scroll(self):
        self.b.set_window_size(390, 844)
        self.go("transport")
        self.assertLessEqual(self.b.execute_script("return document.documentElement.scrollWidth"),
                             self.b.execute_script("return document.documentElement.clientWidth") + 1)
        self.b.set_window_size(1280, 1000)

    def test_18_preview_and_cancel(self):
        self.go("overview")
        self.assertFalse(self.b.find_element(By.ID, "progress").is_displayed())   # no animation until a run starts
        self.b.find_element(By.ID, "file").send_keys(os.path.join(self.d, "packs", "practice", "change.txt"))
        self.b.find_element(By.ID, "preview-btn").click()
        dlg = self.b.find_element(By.ID, "preview")
        WebDriverWait(self.b, 5).until(lambda b: dlg.is_displayed())
        self.assertIn("message block", self.b.find_element(By.ID, "preview-meta").text)
        self.assertIn("Rs 280", self.b.find_element(By.ID, "preview-text").text)
        self.b.find_element(By.ID, "preview-close").click()
        self.b.find_element(By.ID, "cancel-btn").click()
        self.assertEqual(self.b.execute_script("return document.getElementById('file').files.length"), 0)
        self.assertFalse(self.b.find_element(By.ID, "file-actions").is_displayed())

    def test_19_progress_animation_while_running(self):
        """The animation starts on submit. The real send is blocked here so the moving state can be checked."""
        for button, words in (("#run", "Uploading anim.txt"), (None, "Connecting to your inbox")):
            self.go("overview")
            self.b.execute_script("document.getElementById('upload').addEventListener('submit', e => e.preventDefault());"
                                  "HTMLFormElement.prototype.submit = function () {};")  # no network send in this test
            self.b.find_element(By.ID, "file").send_keys(write(self.d, "anim.txt", "x"))
            if button:
                self.b.find_element(By.CSS_SELECTOR, button).click()
            else:  # the inbox button only exists when IMAP is set up; fire the same submit it would
                self.b.execute_script("const b = document.createElement('button'); b.setAttribute('formaction', '/fetch-email');"
                                      "document.getElementById('upload').appendChild(b); document.getElementById('upload').requestSubmit(b);")
            self.assertTrue(self.b.find_element(By.ID, "progress").is_displayed())
            self.assertIn(words, self.b.find_element(By.ID, "busy").text)
            self.assertIn("Running", self.b.find_element(By.ID, "run").text)

    def test_20_full_plan_preview_and_no_manual_rules_section(self):
        self.go("overview")
        self.assertNotIn("Rules to check by hand", self.text())
        self.b.find_element(By.ID, "plan-preview-btn").click()
        self.assertTrue(self.b.find_element(By.ID, "plan-preview").is_displayed())
        src = self.b.find_element(By.ID, "plan-frame").get_attribute("src")
        self.assertIn("inline=1", src)
        r = urllib.request.urlopen(src, timeout=30)
        self.assertTrue(r.read().startswith(b"%PDF")); self.assertIn("inline", r.headers["Content-Disposition"])
        self.b.find_element(By.ID, "plan-preview-close").click()
        self.assertFalse(self.b.find_element(By.ID, "plan-preview").is_displayed())

if __name__ == "__main__":
    unittest.main(verbosity=2)

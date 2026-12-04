"""Plan as a PDF (fpdf2): key numbers, what needs attention, one section per area, decisions with sources, token use."""
import os, time
from fpdf import FPDF, FontFace

FONT_DIR = "/usr/share/fonts/truetype/dejavu"
BLUE, GREY, RED, AMBER = (31, 95, 191), (91, 101, 115), (180, 35, 24), (138, 90, 0)

def rs(v):
    try: return f"Rs {float(v):,.0f}"
    except (TypeError, ValueError): return str(v)

def n(v):
    try: return f"{float(v):,.0f}"
    except (TypeError, ValueError): return str(v)

class Doc(FPDF):
    def setup(self):
        self.uni = os.path.exists(f"{FONT_DIR}/DejaVuSans.ttf")
        if self.uni:
            self.add_font("F", "", f"{FONT_DIR}/DejaVuSans.ttf")
            self.add_font("F", "B", f"{FONT_DIR}/DejaVuSans-Bold.ttf")
        self.set_auto_page_break(True, 14)
        self.set_margins(14, 14, 14)

    def txt(self, s):  # without a unicode font, keep text printable instead of failing
        s = str(s)
        return s if self.uni else s.encode("latin-1", "replace").decode("latin-1")

    def font(self, style="", size=10, color=(23, 32, 43)):
        self.set_font("F" if self.uni else "Helvetica", style, size); self.set_text_color(*color)

    def footer(self):
        self.set_y(-10); self.font("", 8, GREY)
        self.cell(0, 5, self.txt(f"Flood relief plan · page {self.page_no()}"), align="R")

    def h2(self, s):
        self.ln(3); self.font("B", 13, BLUE); self.cell(0, 8, self.txt(s), new_x="LMARGIN", new_y="NEXT")
        self.set_draw_color(221, 226, 232); self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y()); self.ln(2)

    def para(self, s, style="", size=10, color=(23, 32, 43)):
        self.font(style, size, color); self.multi_cell(0, 5, self.txt(s), new_x="LMARGIN", new_y="NEXT")

    def bullet(self, label, s, color):
        self.font("B", 9.5, color); w = self.get_string_width(self.txt(label)) + 2
        self.cell(w, 5, self.txt(label)); self.font("", 9.5); self.multi_cell(0, 5, self.txt(s), new_x="LMARGIN", new_y="NEXT"); self.ln(1)

    def grid(self, head, rows, widths=None):
        if not rows: self.para("None.", color=GREY); return
        widths = widths or [1] * len(head)
        total = self.w - self.l_margin - self.r_margin
        self.font("", 9)
        with self.table(col_widths=[total * w / sum(widths) for w in widths], text_align="LEFT", line_height=5,
                        headings_style=FontFace(emphasis="BOLD", fill_color=(238, 242, 250))) as t:
            t.row([self.txt(h) for h in head])
            for r in rows: t.row([self.txt(c) for c in r])

def make_pdf(plan, runs, source):
    pdf = Doc(); pdf.setup(); pdf.add_page()
    s = plan.get("summary", {})
    logo = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web", "static", "logo.png")
    if os.path.exists(logo): pdf.image(logo, x=pdf.w - pdf.r_margin - 16, y=10, w=16, h=16)
    pdf.font("B", 18); pdf.cell(0, 9, pdf.txt("Flood Relief Plan"), new_x="LMARGIN", new_y="NEXT")
    pdf.para(f"Exported {time.strftime('%d %b %Y, %H:%M')} · source: {source} · {len(runs)} run(s) · "
             f"{sum(r['tokens'] for r in runs):,} tokens in total", size=9, color=GREY)

    pdf.h2("Key numbers")
    pdf.grid(["Families", "People", "Days", "Rations", "Camp places", "Bedding kits", "Trips", "Transport"],
              [[n(s.get("families")), n(s.get("people")), n(s.get("days")), f"{n(s.get('ration_kg'))} kg", n(s.get("camp_capacity")),
                n(s.get("bedding_kits")), n(s.get("trips")), rs(s.get("transport_rs"))]])

    pdf.h2("Needs attention")
    items = 0
    for r in plan.get("rejected_or_unapplied", []):
        what, _, verdict = r.partition(" -> ")
        pdf.bullet("REJECTED: " if verdict.startswith("REJECTED") else "NOT APPLIED: ", f"{what.split(' [')[0]} → {verdict.split(' - ', 1)[-1]}", RED); items += 1
    for w in plan.get("warnings", []): pdf.bullet("! ", w, AMBER); items += 1
    for x in plan.get("stale", []): pdf.bullet("Out of date: ", x, GREY); items += 1
    for x in plan.get("ignored", []): pdf.bullet("Ignored: ", x, GREY); items += 1
    if not items: pdf.para("Nothing. Every message fits the rules.", color=GREY)

    pdf.h2("Shelter")
    pdf.grid(["Camp", "Capacity", "People", "Women & children", "Others"],
              [[c.get("name"), n(c.get("capacity")), n(c.get("people")), n(c.get("women_children")), n(c.get("others"))] for c in plan.get("shelter", [])],
              [3, 1.2, 1.2, 1.8, 1.2])
    pdf.h2("Food")
    pdf.para(f"{n(s.get('ration_kg'))} kg of rations for {n(s.get('families'))} families over {n(s.get('days'))} days.", size=9.5)
    pdf.grid(["Camp", "Rations (kg)"], [[f.get("camp"), n(f.get("ration_kg"))] for f in plan.get("food", [])], [3, 1])
    pdf.h2("Transport")
    pdf.grid(["Day", "Vehicle", "To camp", "Cargo", "Load (kg)", "Cost"],
              [[t.get("day"), t.get("vehicle"), t.get("camp"), t.get("cargo"), n(t.get("kg")), rs(t.get("rs"))] for t in plan.get("transport", [])],
              [0.6, 1.4, 2, 2.4, 1, 1.2])
    pdf.h2("Medical")
    pdf.grid(["People covered", "Medicine cost", "Paid from medical fund"],
              [[n(m.get("people")), rs(m.get("medicine_cost_rs")), rs(m.get("funded_rs"))] for m in plan.get("medical", [])])
    pdf.ln(2)
    pdf.grid(["Camp", "Doctor", "Time"], [[d.get("camp"), d.get("doctor"), d.get("time")] for d in plan.get("doctor", [])], [3, 2, 1.5])
    pdf.h2("Budget")
    pdf.grid(["Fund", "Use", "Amount"], [[b.get("fund"), "left (unspent)" if b.get("use") == "unspent" else b.get("use"), rs(b.get("rs"))]
                                          for b in plan.get("budget", [])], [3, 1.5, 1.5])
    pdf.h2("Volunteer shifts (every day)")
    pdf.grid(["Camp", "Time", "Volunteers"], [[x.get("camp"), x.get("time"), x.get("volunteers")] for x in plan.get("shifts", [])], [2.5, 1.5, 3])
    pdf.h2("Decisions and sources")
    for d in plan.get("decisions", []): pdf.bullet("• ", str(d).replace("_", " "), (23, 32, 43))
    pdf.h2("Model use (from the trace)")
    pdf.grid(["Run", "Kind", "File", "Calls", "Areas that called the model", "Tokens"],
              [[r["n"], r["kind"], r.get("file", ""), len(r["calls"]), ", ".join(sorted({c["area"] for c in r["calls"]})) or "none", n(r["tokens"])] for r in runs],
              [0.5, 1, 1.8, 0.6, 1.8, 0.9])
    return bytes(pdf.output())

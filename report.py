"""Interface: one self-contained plan.html, plus the printed text trace."""
import html
e = lambda v: html.escape(str(v))

def table(rows):
    if not rows: return "<p>None</p>"
    if isinstance(rows[0], str): return "<ul>" + "".join(f"<li>{e(r)}</li>" for r in rows) + "</ul>"
    cols = list(dict.fromkeys(k for r in rows for k in r))
    return "<div class=w><table><tr>" + "".join(f"<th>{e(c)}" for c in cols) + "</tr>" + "".join(
        "<tr>" + "".join(f"<td>{e(r.get(c, ''))}" for c in cols) + "</tr>" for r in rows) + "</table></div>"

def write_html(path, p, trace):
    nav = "".join(f"<a href='#{k}'>{e(k.replace('_', ' '))}</a>" for k in list(p)[1:] + ["trace"])
    cards = "".join(f"<div class=c><small>{e(k.replace('_', ' '))}</small><b>{e(v)}</b></div>" for k, v in p["summary"].items())
    alerts = ("rejected_or_unapplied", "warnings", "stale", "ignored")  # shown first so problems are seen without scrolling
    order = [k for k in alerts if k in p] + [k for k in p if k not in alerts and k != "summary"]
    body = "".join(f"<section id='{k}'><h2>{e(k.replace('_', ' ').title())}</h2>{table(p[k])}</section>" for k in order)
    tok = lambda t: f"in {t.get('input', 0)} · out {t.get('output', 0)} · total {t.get('total', 0)}" if t else "no tokens reported"
    calls = "".join(f"<details><summary>#{c['n']} · {e(c['model'])} · area: {c['area']} · {tok(c['tokens'])}</summary><p><b>Why:</b> {e(c.get('why', ''))}</p>"
                    f"<h4>Input</h4><pre>{e(c['input'])}</pre><h4>Output</h4><pre>{e(c['output'])}</pre></details>" for c in trace["calls"])
    calls += "<ul>" + "".join(f"<li>Run {u} ({'full run' if u == 1 else 'update'}): calls {nums}, total tokens "
                              f"{sum(c['tokens'].get('total', 0) for c in trace['calls'] if c['n'] in nums)}</li>" for u, nums, *_ in trace["runs"]) + "</ul>"
    open(path, "w", encoding="utf-8").write(f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width"><title>Relief Plan</title>
<style>body{{margin:0;padding:24px;background:#0D0A1A;color:#F3F0FF;font:15px system-ui}}a{{color:#A78BFA;margin-right:14px;text-transform:capitalize}}
nav{{position:sticky;top:0;background:#0D0A1A;padding:10px 0}}section,.c{{background:#18132B;border:1px solid #2E2650;border-radius:12px;padding:16px;margin:14px 0}}
.g{{display:flex;flex-wrap:wrap;gap:12px}}.c{{margin:0}}.c b{{display:block;font-size:26px;color:#A78BFA}}.w{{overflow-x:auto}}table{{border-collapse:collapse;width:100%}}
td,th{{border-bottom:1px solid #2E2650;padding:7px;text-align:left}}pre{{white-space:pre-wrap}}#warnings li,#rejected_or_unapplied li{{color:#FBBF24}}</style>
<h1>Flood Relief Plan</h1><nav>{nav}</nav><div class=g>{cards}</div>{body}<section id=trace><h2>Trace</h2>{calls}</section>""")

def text_trace(trace, p):
    out = []
    for c in trace["calls"]:
        out += [f"=== CALL {c['n']} | model={c['model']} | area={c['area']}", f"--- WHY: {c.get('why', '')}",
                "--- INPUT", c["input"], "--- OUTPUT", c["output"],
                f"--- TOKENS (reported by model): {c['tokens'] or 'none reported'}"]
    for k in ("decisions", "stale", "rejected_or_unapplied", "warnings", "ignored"):
        out.append(f"=== {k.upper()}"); out += [f"- {x}" for x in p.get(k, [])]
    for u, nums, *rest in trace["runs"]:
        what = "full run" if u == 1 else "update"
        areas = f" | plan areas affected (re-planned by code): {', '.join(rest[0]) or 'none'}" if rest else ""
        called = sorted({c["area"] for c in trace["calls"] if c["n"] in nums})
        out.append(f"TOTAL TOKENS for run {u} ({what}; calls {nums}; areas that called the model: {', '.join(called) or 'none'}{areas}): "
                   f"{sum(c['tokens'].get('total', 0) for c in trace['calls'] if c['n'] in nums)}")
    out.append(f"TOTAL TOKENS all calls: {sum(c['tokens'].get('total', 0) for c in trace['calls'])}")
    return "\n".join(out)

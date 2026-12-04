"""The printed text trace (the web interface is app.py)."""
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

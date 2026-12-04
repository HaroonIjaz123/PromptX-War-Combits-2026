"""The printed text trace (the web interface is app.py)."""
def per_file(trace):
    """{file name: (tokens, calls)} over every run of that file, in the order files were first run."""
    calls, out = {c["n"]: c for c in trace["calls"]}, {}
    for u, nums, *rest in trace["runs"]:
        name = rest[1] if len(rest) > 1 else f"run {u} (file not recorded)"
        n, k = out.get(name, (0, 0))
        out[name] = (n + sum(calls[x]["tokens"].get("total", 0) for x in nums if x in calls), k + len(nums))
    return out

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
    out.append("=== TOKENS PER FILE (model's own counts)")
    out += [f"- {f}: {n} tokens in {k} call(s)" for f, (n, k) in per_file(trace).items()]
    out.append(f"TOTAL TOKENS all calls: {sum(c['tokens'].get('total', 0) for c in trace['calls'])}")
    return "\n".join(out)

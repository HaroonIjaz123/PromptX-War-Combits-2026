"""The only file that talks to a model. Every call is numbered and traced."""
import json, os, time, urllib.request, urllib.error

def load_env():
    env = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")  # project root
    if os.path.exists(env):
        for line in open(env, encoding="utf-8"):
            k, sep, v = line.strip().partition("=")
            if sep and not k.startswith("#"):
                os.environ.setdefault(k, v.strip().strip('"'))

def call_json(prompt, area, trace, why="", check=None, budget=3, timeout=25):
    """Return parsed JSON, or None if every attempt fails.
    check(out) lists problems; if any, try the backup model once and keep the better answer."""
    best = None
    load_env()
    models = [os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite"),
              os.environ.get("GEMINI_BACKUP", "gemini-3.1-flash-lite")]
    models.append(models[0])  # third and last try: primary again after a pause (busy-server errors are usually brief)
    for i, model in enumerate(models[:budget]):
        if i == 2: time.sleep(3)
        n = len(trace["calls"]) + 1
        rec = {"n": n, "model": model, "area": area, "why": why + ["", " (retry with backup model: previous call failed or was incomplete)", " (last retry with first model after a 3 s pause)"][i],
               "input": prompt, "output": "", "tokens": {}}
        trace["calls"].append(rec)
        body = {"contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0, "responseMimeType": "application/json", "maxOutputTokens": 4096,
                                     "thinkingConfig": {"thinkingLevel": "minimal"}}}  # no hidden thinking tokens; answer length capped
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            json.dumps(body).encode(),
            {"Content-Type": "application/json", "x-goog-api-key": os.environ.get("GEMINI_API_KEY", "")})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                data = json.load(r)
            u = data.get("usageMetadata", {})
            rec["tokens"] = {"input": u.get("promptTokenCount", 0), "output": u.get("candidatesTokenCount", 0),
                             "thinking": u.get("thoughtsTokenCount", 0), "total": u.get("totalTokenCount", 0)}
            rec["output"] = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
            out = json.loads(rec["output"])
            if not (isinstance(out, dict) and isinstance(out.get("facts"), list)):
                rec["output"] += "  [rejected: no facts list]"; continue
            problems = check(out) if check else []
            if best is None or len(problems) < best[0]: best = (len(problems), out)
            if not problems: return out
            rec["output"] += f"  [incomplete: {'; '.join(problems)}]"
        except urllib.error.HTTPError as e:
            rec["output"] += f"[model error HTTP {e.code}]"
        except Exception as e:
            rec["output"] += f"  [model error: {type(e).__name__}]"
    return best[1] if best else None

"""The only file that talks to a model. Every call is numbered and traced."""
import json, os, urllib.request, urllib.error

def load_env():
    if os.path.exists(".env"):
        for line in open(".env", encoding="utf-8"):
            k, sep, v = line.strip().partition("=")
            if sep and not k.startswith("#"):
                os.environ.setdefault(k, v.strip().strip('"'))

def call_json(prompt, area, trace, budget=2):
    """Return parsed JSON, or None if every attempt fails."""
    load_env()
    models = [os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite"),
              os.environ.get("GEMINI_BACKUP", "gemini-3.1-flash-lite")]
    for model in models[:budget]:
        n = len(trace["calls"]) + 1
        rec = {"n": n, "model": model, "area": area, "input": prompt, "output": "", "tokens": {}}
        trace["calls"].append(rec)
        body = {"contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}}
        req = urllib.request.Request(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            json.dumps(body).encode(),
            {"Content-Type": "application/json", "x-goog-api-key": os.environ.get("GEMINI_API_KEY", "")})
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                data = json.load(r)
            u = data.get("usageMetadata", {})
            rec["tokens"] = {"input": u.get("promptTokenCount", 0), "output": u.get("candidatesTokenCount", 0),
                             "thinking": u.get("thoughtsTokenCount", 0), "total": u.get("totalTokenCount", 0)}
            rec["output"] = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
            out = json.loads(rec["output"])
            if isinstance(out, dict) and isinstance(out.get("facts"), list):
                return out
            rec["output"] += "  [rejected: no facts list]"
        except urllib.error.HTTPError as e:
            rec["output"] += f"[model error HTTP {e.code}]"
        except Exception as e:
            rec["output"] += f"  [model error: {type(e).__name__}]"
    return None

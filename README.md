# Flood relief planner

Run: `python3 relief.py messages.txt` (Python 3.9+, no packages). Later messages: same command with the new file.
New session: `rm -rf out`. Needs `.env` with `GEMINI_API_KEY=` (optional `GEMINI_MODEL`, `GEMINI_BACKUP`).

| File | Does | Without it |
|---|---|---|
| reader.py | one model call: messy text to typed facts | cannot read unseen wording |
| llm.py | calls model, records tokens, backup model | no trace; one error ends the run |
| planner.py | merges facts, rejects rule-breaking proposals, all arithmetic | no valid plan |
| report.py | HTML views and text trace | nothing to show |

Choices: one small model, one call per run, to save tokens. No agents beyond the reader.
Known limit: constraints of unknown types are listed for manual checking, not enforced.

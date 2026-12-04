# Flood relief planner

Reads a pack of messy relief messages (English and Roman Urdu) and builds a 5-area-plus-budget relief plan:
shelter, food, transport, medical, budget and volunteer shifts. New messages update the same plan.

## Run (one command for every message)

```bash
rm -rf out                         # once, before a NEW pack only (clears the saved state)
python3 relief.py pack.txt         # first run on the pack
python3 relief.py new_message.txt  # each new message after that: same command, no flags
```

The planner needs Python 3.9+ and no packages. Needs `.env` with `GEMINI_API_KEY=` (optional `GEMINI_MODEL`, `GEMINI_BACKUP`).
Output: printed trace, `out/final.txt` (final plan + full trace, upload this), `out/plan.json`, `out/state.json`.

## Message input formats and edge cases

- `.txt` and `.text` are read as UTF-8. `.md` and `.markdown` have common Markdown formatting removed first.
- `.docx` is converted to text from its paragraphs and tables. Documents with embedded images are refused rather than silently dropping their content.
- The web upload also accepts `.eml` and `.mbox`; email attachments are named but not read. Other formats (including PDF and legacy `.doc`) are rejected with a supported-format message.
- Empty files, invalid UTF-8, malformed DOCX files, and text that becomes empty after conversion are rejected before any model call.
- Every input block must produce at least one fact with required fields and a valid source number. Incomplete model output is retried and then rejected; the existing plan stays unchanged.
- Identical normalized facts from multiple messages are counted once. Conflicting values remain separate for the planner's existing conflict rules. Identical fund top-ups on the same date are deduplicated; top-ups on different dates remain separate. The Decisions view records deduplicated claims and their sources.
- Missing planning values are reported as warnings; missing operation days do not silently become a one-day plan.

## PostgreSQL storage (optional)

Every run is also saved to PostgreSQL (`services/store.py`): tables `packs`, `runs` (file, input text, status, seconds, calls, tokens),
`model_calls` (model, area, why, input, output, token counts), `facts` (JSONB, with source message and date) and `plans` (JSONB).
The web page shows the plan from PostgreSQL when it holds the newest run, plus a **History** tab of all runs.
If the database is not set up or is down, nothing breaks: the run prints a warning and everything works from `out/`.

One-time setup on this laptop (no password: it uses your Linux login):

```bash
sudo -u postgres createuser $USER
sudo -u postgres createdb -O $USER relief
echo 'DATABASE_URL=postgresql:///relief' >> .env
```

`python3 relief.py ...` automatically uses `venv/bin/python` when the venv exists (it has the PostgreSQL driver).

## Email import (`ingest.py`, plain code, no model calls)

Turns emails into a plain-text pack, which the same one command then reads.

```bash
python3 ingest.py mail1.eml inbox.mbox -o packs/email.txt   # from email files
python3 ingest.py -o packs/email.txt                         # from the inbox (IMAP, read-only)
python3 relief.py packs/email.txt
```

- Keeps sender, date, subject and the original text (English or Roman Urdu). Missing sender or date is written as `unknown`.
- Removes quoted replies (`>` lines, "On ... wrote:") and signatures; attachments are named, not read.
- Same sender + same text is kept once ("merged duplicate"), also across uploads to the same plan. Different senders are never merged.
- Sorted by date; the same input always gives the same file. Files that are not email are refused (no model call).
- On the web page: drop a `.eml` or `.mbox` file on the upload box. With `IMAP_HOST`, `IMAP_USER`, `IMAP_PASSWORD`
  (optional `IMAP_FOLDER`, `IMAP_SEARCH`, `IMAP_LIMIT`) in `.env`, a **Fetch from email inbox** button appears.
  The inbox is opened read-only and messages are not marked as read. Gmail needs an app password.

## Export to PDF

The **Export PDF** button (top right of the page) downloads the current plan: key numbers, what needs attention,
every area, decisions with sources and token use per run. It is built by `services/pdf_export.py` (fpdf2).

## Interface (Flask)

```bash
python3 -m venv venv && venv/bin/pip install -r requirements.txt   # once
venv/bin/python app.py                                             # open http://127.0.0.1:5000
```

Upload a `.txt`, `.text`, `.md`, `.markdown`, `.docx`, `.eml` or `.mbox` file by dragging it onto the box or clicking Browse. Documents are converted to plain text before planning. Choose **Next message** (update) or **New pack**
(starts a new plan; the old one is moved to `out/archive/`, never deleted). The page saves the file to `out/uploads/`
and runs exactly `python3 relief.py <file>` on it, so every message still goes through the one command.
It shows the time taken, model calls and tokens for that run. Only one run at a time; uploads up to 1 MB.
Design follows usability heuristics: status always visible (last update, runs, tokens, issue count);
problems first ("Needs attention": rejected messages with the rule broken, warnings, stale, ignored);
one sidebar link per area with issue badges (recognition, not recall); plain words instead of field names;
icon + word + colour for every alert (never colour alone); trace calls collapsed until opened;
a notice (not a forced reload) when a new message is processed; keyboard focus, skip link,
light and dark mode, phone layout.

## Docker (multi-container)

```bash
docker compose up --build
```

| Container | What it runs | Address |
|---|---|---|
| `db` | PostgreSQL 16 (data in the `db-data` volume) | internal, port 5432 |
| `api` | FastAPI server `api/main.py` (`docker/api/Dockerfile`) | http://localhost:8000/docs |
| `ui` | Flask web interface `app.py` (`docker/ui/Dockerfile`) | http://localhost:5000 |

`api` and `ui` share the `plan-data` volume (`out/`) and the same database, so a message sent through either updates the same plan.
Both run the same one command inside (`python3 relief.py <file>`). Secrets come from `.env` (never copied into images).
API: `GET /api/health`, `/api/plan`, `/api/trace`, `/api/history`, `/api/plan.pdf`; `POST /api/messages` (file + `mode=message|new_pack`).

## Folder structure

```
relief.py            the one command:  python3 relief.py <message file>
app.py               web interface:    venv/bin/python app.py  ->  http://127.0.0.1:5000
ingest.py            email helper:     python3 ingest.py mail.eml -o packs/email.txt
core/                llm.py (model calls, tokens), reader.py (the one AI step), planner.py (rules + arithmetic), report.py (trace)
services/            store.py (PostgreSQL), pdf_export.py (Export PDF)
web/                 templates/, static/ (the interface)
packs/               sample_pack.txt, practice/change.txt, practice/wrong.txt (message inputs, never read by code as facts)
tests/               automated tests (see Testing below); edge_cases.py and test_input_formats.py cover input edge cases
docs/                Plan_and_Solution.pdf (team handout)
out/                 generated: plan.json, state.json, final.txt (upload this), uploads/, archive/  (not in git)
```

Sample run:  `python3 relief.py packs/sample_pack.txt`, then `python3 relief.py packs/practice/change.txt`, then `python3 relief.py packs/practice/wrong.txt`.

## Testing

```bash
venv/bin/python -m unittest discover -s tests -v
```

The test suite runs in a sandbox copy (your `out/` plan is never touched; database rows it creates are deleted):
- `test_unit.py` (16, no model calls): planner edge cases, no pack facts in code, reader, trace and tokens per file,
  email import (cleaning, dedupe, order, unknown, garbage), database off, PDF, runner safety (missing/empty file,
  damaged state, model failure keeps the plan).
- `test_integration.py` (10, 3 model calls): the one command end to end: time limits, calls per file, honest tokens,
  plan figures and all areas, shelter, funds, change applied, wrong message rejected with rule, repeat, database.
- `test_ui_selenium.py` (17, headless Chrome): empty state, refused uploads, pack upload, every tab, current tab,
  change, wrong message, repeat, trace tokens per file, history, Export PDF, drag-and-drop, email upload,
  update notice after a terminal run, dark mode, New pack cancel/confirm with archive, phone layout.
- `test_input_formats.py` (9, no model calls): text/Markdown/DOCX conversion, invalid and empty files, and upload handling.

## How it works

`message file → plain-text conversion → reader (1 model call) → typed facts → merge → rule checks + arithmetic → plan → printed trace + Flask interface`

| File | Does | What breaks without it |
|---|---|---|
| `relief.py` | the one command; keeps state between messages in `out/state.json` | no updates: every message would start from nothing |
| `core/input.py` | validates UTF-8 text and converts Markdown/DOCX into plain text before reading | binary or formatted input could be silently misread |
| `core/reader.py` | the only language step: one call turns messy text into typed facts, each with sender, short quote and date | unseen wording and Roman Urdu cannot be read |
| `core/llm.py` | calls Gemini, records model name and the model's own token counts, retries | no trace; one model error would end the run |
| `core/planner.py` | plain code: merge facts, resolve conflicts, check proposals against rules, all arithmetic and the plan | no valid plan, no rule checks |
| `core/report.py` | the printed text trace | no trace in the terminal or in `final.txt` |
| `app.py` + `web/templates/` + `web/static/` | Flask interface: one view per area, alerts, trace panel, upload, history | judges must read raw text |
| `services/store.py` | saves runs, calls, facts and plans in PostgreSQL; reads them back for the page | no history; plan only in files |
| `services/pdf_export.py` | builds the plan PDF | no printable plan to share |
| `ingest.py` | emails (.eml, .mbox, IMAP) to a plain-text pack; dedupe | emails must be copied into a text file by hand |

## Token use (measured, model's own counts)

- Full run on the sample pack: about **2,060 tokens** in 1 call (was 2,770). Each update: about **590 tokens** (was 740).
- How: code numbers the messages, so the model returns a message number per fact instead of a quote, and each
  message's date once instead of per fact. Code attaches the original text and date. Short prompt, minified JSON
  output, thinking set to minimal, answer length capped. An exact repeat of a message makes no call at all.
- Time: about 3-8 s for a full run, 1-3 s per update. Worst case with all retries: under 110 s (full) and 57 s (update).

## Where AI is used, and why only there

- **AI (area tag `reading`)**: one call per input file, whole pack in one call, one call per new message.
  Only language needs a model. A call is retried only on an error or when key fields are missing
  (backup model, then the first model again after 3 s), so at most 3 calls per run.
- **Plain code**: every number (people, kg, trips, rupees, shifts), every rule check, every conflict decision.
- **Model**: `gemini-3.5-flash-lite` (small, fast, cheap, reads Roman Urdu well, returns JSON mode). Backup: `gemini-3.1-flash-lite`.
- **Slip for the volunteer**: every message makes model calls in `reading` only (1 call normally).

## Rules the code applies

- **Newer information**: facts replace older ones by **topic and date**, not by sender (a price, a camp's capacity, a setting).
- **Conflicting counts**: follow the rule a message states (e.g. "use the higher one"), read from the pack. If no message gives one, the newest count wins.
- **Change vs wrong message**: a new fact (capacity drop, new price, closed road) is accepted and the plan is redone.
  A request or claim that would break a rule (vehicle weight, closed road, fund crossing, camp capacity, doctor or volunteer hours, cold chain)
  is **rejected**, the plan is kept, and the trace names the rule and its source message.
- **Shortage priority**: medicine → equal food for every family → transport → bedding. Women and children get shelter places first.
  Money never moves between funds; shortfalls are printed.
- **Can't-reach conflict**: if a camp can only be reached by vehicles without a feature an item needs (e.g. a powered cold box),
  the conflict is flagged with both sources and the service moves to a camp that vehicle reaches.
- **No built-in facts**: nothing from any pack is in the code. A missing fact is reported, never filled in.

## Known limits

- Constraints of a kind the reader has no type for are listed under "other constraints, check manually", not enforced.
- Run `rm -rf out` before a new pack, or the old pack's facts stay in the state.

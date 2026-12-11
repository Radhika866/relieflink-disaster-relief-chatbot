# ReliefLink

A conversational assistant that helps a disaster-relief coordinator track stock, take supply
requests, allocate stock by location priority, refuse duplicate allocations and flag shortages.

BITS Pilani WILP, Conversational AI (S1-26_AIMLCZG521), Assignment 1 Phase I, **Group 62**:
*Disaster-relief supply allocation assistant*. Stack: Python, Streamlit, SQLite.

> All data is synthetic. Every allocation is **simulated**: stock is reserved in the database,
> nothing is dispatched in the real world.

## What it does

| You say | ReliefLink does |
| --- | --- |
| "How many water cans do we have?" | Reads stock from the database |
| "We received 200 blankets" | Adds stock in one transaction and writes an audit row |
| "Riverside camp needs supplies" → "food packets" → "150" | Builds a request over three turns without asking anything twice |
| "Allocate pending requests for water cans" | Reserves stock, most urgent location first |
| "Riverside camp needs food packets" (before giving a quantity) | Reports the existing request by code before asking anything, instead of starting a second one |
| "Riverside camp needs 150 food packets" (again) | Refuses the duplicate and names the existing request |
| "Allocate 200 water cans to Lakeside school" (its own request there asks for 100) | Reserves nothing: says the existing request is for a different amount, and how to proceed |
| "Allocate 500 tents to Hilltop shelter" (120 in stock) | Flags the shortage, reserves nothing, and waits for a decision |

Every reply about a backend action starts with one of four labels, set by the code that ran the
database change and never by the wording:

| Label | Meaning |
| --- | --- |
| `[SUCCESS]` | A real database read or write completed |
| `[SIMULATED]` | Committed in the database, standing in for a real-world dispatch |
| `[FAILED]` | Nothing changed; the reply says why |
| `[PENDING APPROVAL]` | Nothing changed yet; the user must decide |

## Architecture in one paragraph

A message passes through four modules in a fixed order. **Understanding** turns text into an
intent and slots. The **dialogue manager** keeps the conversation state, asks for missing or
unclear details, and chooses a backend action. The **allocation engine** applies the rules inside
a single SQLite transaction and returns a status. The **response builder** fills a template from
that result. A local language model (Ollama) reads each message first; the rule parser runs
alongside it as the backup and as the only source of numbers, and takes over whenever the model is
unreachable or returns something unusable. The model never decides whether an allocation happens. Diagrams, interfaces and design decisions are in
[docs/architecture.md](docs/architecture.md).

```
app.py / cli.py ──> orchestrator ──> nlu ──> dialogue ──> services ──> SQLite
                          ^                                   │
                          └────────── responses <─────────────┘
```

## Prerequisites

- Python 3.10 or later, a final release (tested on 3.13.2, Windows 11). Python 3.10.0
  release candidates (for example 3.10.0rc2) break Streamlit's live connection because of a
  Python bug (bpo-45121): the page loads but the chat never answers.
- No API key or internet connection is needed
- Recommended: a local [Ollama](https://docs.ollama.com/api/chat) server with a model pulled
  (`ollama pull llama3.2`). Without it the assistant still works: every message is understood by
  the rule parser and the turn log records `rule (model unavailable)`. Set `NLU_BACKEND=rule` to
  skip the model entirely.

## Setup

```bash
git clone <repository-url>
cd relieflink
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env               # optional; the defaults work without it
python -m src.db.seed --reset      # creates data/relieflink.db with the demo data
ollama pull llama3.2               # the model that reads each message first (recommended)
```

Keep Ollama running while you use the assistant. If it is not running, the assistant still works:
the rule parser answers every message and the turn log (`logs/turns.jsonl`) records why.

## Run

```bash
streamlit run app.py               # chat page with a live view of stock and requests
python cli.py                      # the same assistant in the terminal
python cli.py --reset              # terminal chat starting from fresh demo data
```

The Streamlit page has four headline numbers at the top, refreshed live. The sidebar is a menu of
pages: **Assistant** (the full-width chat, the active understanding backend (`ollama+rule`), quick-reply buttons for a waiting decision, and a key to
the four status labels) and four live database views — **Stock**, **Requests** (with location
priority), **Demand vs stock** (a chart of open demand against available stock per item, so a
shortage is visible before you ask) and **Audit log**. Every database page re-reads SQLite every
few seconds, so a change made in another tab or from the terminal shows up without a click. The
sidebar's Session controls offer a transcript download, a new conversation and a demo-data reset.

## Expected input and output

Plain English messages, one task at a time. A short session from a fresh database:

```
you> Riverside camp needs supplies
bot> Which item does Riverside camp need? Items: water cans, food packets, blankets, tents, medical kits, hygiene kits.
you> food packets
bot> How many food packets does Riverside camp need? Please give a whole number.
you> 150
bot> [SUCCESS] Request created. R-0007: 150 food packets for Riverside camp (priority 1). Status OPEN.
     No stock is reserved yet. Say 'allocate it' to reserve stock for this request.
you> allocate it
bot> [SIMULATED] 150 food packets reserved for Riverside camp (R-0007). Request is now ALLOCATED. 250 packets still available.
     This is a simulated allocation: stock is reserved in the system, nothing has been dispatched.
```

Full transcripts for all six use cases and four negative scenarios are in
[evidence/transcripts/](evidence/transcripts/). Use cases are specified in
[docs/use_cases.md](docs/use_cases.md).

Demo data (from `src/db/seed.py`): six items (water cans 500, food packets 400, blankets 150,
tents 120, medical kits 60, hygiene kits 80), four locations (Riverside camp priority 1, Hilltop
shelter 2, Lakeside school 2, Market Road centre 3) and six open requests R-0001 to R-0006.

## Tests

```bash
pytest                              # all 162 tests
pytest tests/test_allocation.py -v  # database rules and the allocation engine
pytest tests/test_nlu.py -v         # rules, model-first understanding, fallback to rules
pytest tests/test_dialogue.py -v    # dialogue manager on its own, with a fake backend
pytest tests/test_end_to_end.py -v  # whole pipeline: T1-T10 and robustness
pytest tests/test_ui_helpers.py -v  # badges, dashboard numbers, quick replies
```

Each test builds its own freshly seeded database in a temporary folder, so tests are independent
and never touch the demo data. The test plan, expected and actual results, and the defects found
are in [docs/test_report.md](docs/test_report.md).

## Reproducing the evidence

```bash
python evidence/generate_evidence.py
```

This regenerates every transcript, the full pytest log, the understanding evaluation and an
environment file, all from real runs. Results recorded in this repository:

| Measure | Result | How it was measured |
| --- | --- | --- |
| Automated tests | 162 of 162 passing | `pytest`, log in `evidence/test_results.txt` |
| Intent accuracy | 97.5% (39 of 40) | `evidence/nlu_eval.py` on `evidence/nlu_eval_set.json` |
| Slot precision / recall / F1 | 1.000 / 1.000 / 1.000 | same run |
| Duplicate allocations committed | 0 | asserted in `tests/test_allocation.py` |
| Replies claiming success without a commit | 0 | asserted in `tests/test_end_to_end.py` |
| Median time per message, full pipeline | about 1.5 ms | three repeated runs, rule backend (a local model adds its own response time per message) |

Read these with two cautions. The 40 evaluation sentences were written by the same author as the
rules, so they are a development set and will overstate accuracy on unseen wording. The timings
come from the machine named in `evidence/environment.txt`; rerun the script on BITS Prayogshala
and report those figures.

## Configuration

Copy `.env.example` to `.env`. No setting is a secret.

| Variable | Default | Purpose |
| --- | --- | --- |
| `NLU_BACKEND` | `ollama` | `ollama` or `gemini`: that model reads each message first, rules are the backup; `rule`: rules only, offline |
| `RELIEFLINK_DB` | `data/relieflink.db` | SQLite file |
| `RELIEFLINK_LOG_DIR` | `logs` | Folder for `turns.jsonl`; empty switches logging off |
| `OLLAMA_URL` | `http://localhost:11434` | Ollama server |
| `OLLAMA_MODEL` | `llama3.2` | Model tag, the one you pulled with `ollama pull` |
| `OLLAMA_TIMEOUT_SECONDS` | `10` | Give up and fall back to rules after this long; after a connection failure the model is left alone for 60 s |
| `GEMINI_API_KEY` | empty | Needed for `gemini`. Put it in `.env` only, never in a commit |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Gemini model name |
| `GEMINI_TIMEOUT_SECONDS` | `10` | As for Ollama. With `gemini`, message text is sent to Google |
| `MODEL_CONFIDENCE_THRESHOLD` | `0.6` | A rule match at or above this is "confident": the model's `out_of_scope` cannot override it |

Record the model tag, its quantisation, the Ollama version and the
hardware in the report, and rerun the evaluation with it. If the model is unreachable or returns
invalid output the assistant falls back to the rules and logs the reason.

## Repository layout

```
app.py                  Streamlit interface
.streamlit/config.toml  page theme
cli.py                  terminal chat and transcript replay
src/
  models.py             shared data types: the contracts between modules
  config.py             settings from environment and .env
  orchestrator.py       message-to-reply pipeline, error handling, turn log
  logging_utils.py      JSON-lines turn log
  ui_helpers.py         formatting helpers for the Streamlit page (unit tested)
  nlu/                  model parser (first), rule parser (backup and numbers), hybrid
  dialogue/             state, policies, frame-based dialogue manager
  db/                   schema.sql, queries, seed data
  services/             inventory, requests, allocation engine, executor
  responses/            reply templates and status labels
tests/                  162 pytest tests
evidence/               scripts, generated transcripts, test log, evaluation
docs/                   architecture, use cases, test report, references, AI disclosure
report/                 Group_62_A1_PhaseI_Report.pdf
```

## Limitations

1. **Without a running model, understanding falls back to rules.** The rules miss wording outside
   their patterns; for example "new delivery: 500 food packets" is not recognised as a delivery
   (the assistant then asks what to do with the items). The model in front of the rules is there to
   catch such wording, but the evaluation figures above are for the rules alone. English only.
2. **One item and one location per message.** "We need water and food" gets a question asking
   which to do first.
3. **One warehouse.** Stock is a single pool.
4. **A fully allocated request stays active.** A location cannot raise a second request for the
   same item until the first is cancelled, because delivery and closure arrive in Phase II.
5. **No user accounts or roles.** Anyone using the chat is treated as the coordinator, and the
   coordinator approves their own shortage decisions.
6. **Received stock is written without a confirmation step.** A mistyped quantity must be
   corrected by hand.
7. **Conversation state is per browser session** and is lost on refresh; the database is not.
8. **Quantities must be plain numbers.** "2k" or "a dozen" are not understood.
9. **The Streamlit page layout has no automated test.** Its helpers and the pipeline are tested,
   but the page itself must be checked by running it.
10. **The model backend is tested automatically only with stand-ins** (a fake server and an
    unreachable one), so the tests stay reproducible. Record the real model run (tag, size,
    Ollama version, hardware) in the report.
11. **SQLite allows one writer at a time**, which suits a single-coordinator demo.

## Planned Phase II extension

Demand forecasting from request history, a map of stock and requests by location, priority-based
allocation suggestions that a coordinator approves, and delivery tracking for each allocation.

## Team ownership

| Member | Module | Files |
| --- | --- | --- |
| Member 1: Mondeddu Radhika | Understanding (model first, rules as backup) | `src/nlu/`, `tests/test_nlu.py`, `evidence/nlu_eval.py`, `evidence/nlu_eval_set.json` |
| Member 2: Kuruba Buchannagari Shanmukh Sai | Dialogue manager | `src/dialogue/`, `src/models.py`, `tests/test_dialogue.py` |
| Member 3: Karicharla GNV Swamy Naidu | Database and allocation engine | `src/db/`, `src/services/`, `tests/conftest.py`, `tests/test_allocation.py`, `docs/SYNTHETIC_DATA.md` |
| Member 4: Pratyanshu Sharma | Interface, responses, integration | `app.py`, `cli.py`, `src/orchestrator.py`, `src/responses/`, `src/logging_utils.py`, `src/config.py`, `src/ui_helpers.py`, `tests/test_end_to_end.py`, `tests/test_ui_helpers.py`, `evidence/generate_evidence.py` |

Names, registration numbers and commit evidence are in [CONTRIBUTIONS.md](CONTRIBUTIONS.md).

## AI assistance and references

AI assistance is disclosed in [docs/AI_ASSISTANCE.md](docs/AI_ASSISTANCE.md). Sources are listed
in [docs/REFERENCES.md](docs/REFERENCES.md).

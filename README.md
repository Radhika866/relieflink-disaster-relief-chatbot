<!--
File:   README.md
Owner:  <Coordinator name> (<Reg No>)
-->
# ReliefLink: a conversational disaster-relief supply allocation assistant

**Group 62** · Conversational AI (S1-26_AIMLCZG521) · Assignment 1, Phase I · tag `assignment-1`

ReliefLink is a chat assistant for a relief-warehouse coordinator. In plain English it can:

- answer stock questions
- record incoming supplies
- take supply requests from affected states over several turns
- allocate stock in **priority order**

It enforces the two rules of the Group 62 brief, in Python and again in the database:

1. **No duplicate allocations.** A location can't hold two live requests for the same item, and a request can't be allocated twice.
2. **Shortages are flagged, never resolved silently.** When stock is insufficient, nothing is reserved until the coordinator approves a partial allocation.

Every action reply starts with the real outcome, **SUCCESS**, **SIMULATED**, **FAILED** or **PENDING APPROVAL**, so the bot can't claim something that didn't happen.

> All data is **synthetic**. State names are real; stock levels, priorities and requests are invented.
> Allocations are **simulated**: stock is reserved in the database, nothing is dispatched.

---

## Architecture

```mermaid
flowchart TD
    U[Coordinator] -->|message| UI[Streamlit chat · app.py]
    UI --> O[Orchestrator<br/>preprocess · error handling · turn log]
    O --> N{Understanding}
    N -->|main| G[Gemini parser<br/>structured JSON output]
    N -->|fallback on any error| R[Rule parser<br/>regex + catalogue + typo matching]
    G --> V[Validation against the DB catalogue<br/>hallucination & question guards]
    V --> D[Dialogue manager<br/>state · slot filling · clarification · approvals]
    R --> D
    D -->|action| S[Services<br/>inventory · requests · allocation]
    S -->|one transaction| DB[(SQLite<br/>items · locations · inventory<br/>requests · allocations · audit_log)]
    S -->|ActionResult + status| D
    D -->|outcomes| T[Response builder<br/>status label first · numbers from DB]
    T --> UI
    UI2[Inventory page] -->|read only| DB
```

**Design principle:** Gemini only *understands* messages. Python code and SQLite *decide and record*. Everything Gemini returns is checked before it's used:

- item and location names must exist in the database
- a quantity must actually appear in the user's message
- a question such as "did we receive 200 blankets?" can never trigger a write

If Gemini is unavailable (no key, no network, quota, bad output), the rule parser answers instead and the chat keeps working.

| Step | File | What happens |
|---|---|---|
| Input preprocessing | `src/orchestrator.py` | Strip control characters, collapse spaces, reject empty or >300-character messages |
| Understanding | `src/nlu/llm_parser.py`, `src/nlu/parser.py` | Intent + slots (item, quantity, location, request id), ambiguity, unknown values, typo corrections |
| Dialogue management | `src/dialogue/manager.py`, `state.py` | Merge details across turns, ask for one missing detail at a time, clarify, wait for approval, resolve "it" |
| Application logic | `src/services/*.py` | Validation, duplicate / priority / shortage rules, one all-or-nothing transaction |
| State persistence | `st.session_state`, SQLite | Conversation state per browser session; stock, requests, allocations and audit log in the DB |
| Response generation | `src/responses.py` | Templates filled from the result data; status label first |

---

## Prerequisites

- **Python 3.11 or later** (the pinned pandas and Streamlit need 3.11+; developed and tested on Python 3.14.11, macOS)
- A **Google Gemini API key** for the main understanding engine. You can get a free one at <https://aistudio.google.com/apikey>.
  *Optional:* without a key, the app runs fully offline on the rule parser.
- Internet access for Gemini. Nothing else is needed: SQLite is part of Python.

## Setup and installation

```bash
git clone <repository-url>
cd <repository-folder>

python3 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env               # then put your key in .env
python -m src.db.seed --reset      # create the database with synthetic demo data
```

`.env` settings (see `.env.example`). **Never commit `.env`.**

| Variable | Default | Meaning |
|---|---|---|
| `GEMINI_API_KEY` | none | Your Gemini key. If missing, the rule parser is used |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Gemini model name |
| `NLU_BACKEND` | `gemini` | `gemini` = Gemini with automatic rule fallback; `rules` = offline only |
| `RELIEFLINK_DB` | `data/relieflink.db` | Database file location |

## Run

```bash
python -m streamlit run app.py     # opens http://localhost:8501
```

Use `python -m streamlit`, not plain `streamlit`: it guarantees the Streamlit inside `.venv` runs. A system-wide Streamlit cannot see the project's packages and fails with `No module named 'pydantic'`.

- **Chat page:** talk to ReliefLink. The sidebar shows:
  - the active understanding engine
  - live stock and requests
  - the dialogue state (debug)
  - **New chat**, **Reset data** and **Download transcript** buttons
- **Inventory page** (sidebar link): headline numbers, available stock vs open demand per item, shortage flags, and recent activity from the audit log. It is read-only; all changes go through the chat.

## Expected input and output

| You type | ReliefLink replies |
|---|---|
| `How many water bottles do we have?` | `[SUCCESS] water bottles: 600 bottles available (600 on hand, 0 reserved).` |
| `We received 200 blankets` | `[SUCCESS] Added 200 blankets. Now 400 pieces on hand, 400 available.` |
| `Kerala needs supplies` → `blankets` → `150` | `Which item does Kerala need?` → `How many blankets does Kerala need?` → `[SUCCESS] Request R-6 created: 150 blankets for Kerala (priority 2). Status OPEN.` |
| `allocate it` | `[SIMULATED] Reserved 150 blankets for Kerala (R-6). Now 150 of 150 allocated, status ALLOCATED.` |
| `Allocate pending requests for water bottles` | `[PENDING APPROVAL]` R-1 Assam (priority 1) is served; R-2 Bihar is **short** (needs 300, 200 available) and nothing is reserved for it until you reply `partial` or `no` |
| `Assam needs 100 blankets` (twice) | Second time: `[FAILED] Not created: this would duplicate an existing request. R-6 already covers …` |
| `Assam needs food` | `Did you mean rice bags or baby food?` |
| `Goa needs 20 blankets` | `I don't know the location 'goa'. Known locations: Assam, Bihar, Gujarat, Kerala, Odisha.` |
| `What's the weather today?` | `Sorry, I can only help with relief stock, requests and allocations.` |

Typing `help` in the chat lists everything the bot can do.

## Tests

```bash
pytest                              # all 91 tests, about 1 second
pytest tests/test_allocation.py -v  # one module, verbose
```

Each test runs on its own fresh temporary database, and **no test calls the real Gemini API**. The Gemini path is tested with a simulated client, so the results are the same on every run.

| File | Owner | Tests | Covers |
|---|---|---|---|
| `tests/test_nlu.py` | Member 1 | 34 | Intents and slots, question guard, typos, ambiguity, unknown values; Gemini output validation (invented quantity dropped, items not in the DB rejected, misspellings corrected); fallback when Gemini fails |
| `tests/test_dialogue.py` | Member 2 | 16 | Multi-turn context with no re-asking, "allocate it", clarification, shortage approval, out-of-scope then resume, give-up after 3 failed answers |
| `tests/test_allocation.py` | Member 3 | 26 | Duplicate request and allocation blocked (also at DB level), priority order, shortage reserves nothing, partial approval, rollback, inventory overview |
| `tests/test_end_to_end.py` | Member 4 | 15 | Scenario tests T1–T6 and negative tests T7–T10 through the full pipeline; every action reply starts with its real status |

Each chat turn is also logged to `logs/turns.jsonl`. The log records the intent, slots, understanding source, statuses, replies and latency.

## Project structure

```
app.py                     Streamlit chat page
pages/1_Inventory.py       Read-only inventory page
src/
  models.py                Shared contracts: Status, Intent, NLUResult, ActionResult, Prompt, Reply
  orchestrator.py          One entry point per message; preprocessing, error handling, turn log
  responses.py             Outcome -> reply text (status label first)
  nlu/llm_parser.py        Gemini parser, validation, hybrid fallback, build_parser()
  nlu/parser.py            Rule parser and DB catalogue (fallback)
  dialogue/state.py        DialogueState: frame, pending decision, context memory
  dialogue/manager.py      DialogueManager: what to do with each message
  services/inventory.py    check_stock, receive_stock, stock_overview, recent_activity
  services/requests.py     create_request (duplicate blocking), list_requests
  services/allocation.py   allocate_request, allocate_pending (priority, shortage)
  db/schema.sql            Tables + database-level rules (unique index, CHECKs)
  db/database.py           Connections, all-or-nothing transactions, audit log
  db/seed.py               Synthetic demo data
tests/                     pytest suite (one file per member)
evidence/                  Scripted conversations, generated transcripts, NLU evaluation, test results
docs/                      Use cases (D1), architecture (D2), test report (D4), data, references, AI disclosure
report/                    Group_62_A1_PhaseI_Report.pdf
.github/workflows/         CI: runs pytest on every push (no API key needed)
.streamlit/config.toml     Page theme
CONTRIBUTIONS.md           Contribution matrix (D5)
STREAM_LINK.txt            Microsoft Stream video link
.env.example               Safe configuration template (no secrets)
requirements.txt           Pinned dependencies
```

## Limitations (Phase I)

- **Small evaluation set.** On 40 labelled messages, Gemini first scored 97.5% intent accuracy and slot F1 0.989, against 92.5% for the rule fallback alone (`evidence/nlu_eval_results_*.md`, discussed in `docs/test_report.md`). The set is written by the team; real coordinator messages are messier.
- **Gemini availability.** Google sometimes returns "high demand" (503) or timeout errors. Those messages are answered by the rule fallback, which understands less varied wording.
- **Free-tier quota.** The Gemini free tier limits requests per minute. When the limit is reached, replies come from the rule parser (marked `rules (fallback)` in the debug panel) until the quota resets.
- **Gemini depends on the network.** It needs internet and a valid key, and is subject to free-tier rate limits. When it's unavailable, the rule fallback understands less varied wording.
- **Limited number words.** The rule parser understands digits and simple number words ("fifty", "two hundred"), but not phrases like "three hundred and twenty".
- **Narrow scope.** One warehouse, one coordinator role, English text only, no login or user roles.
- **No cancellation or delivery.** Requests can't be cancelled or edited through the chat yet, and stock is reserved but never dispatched or delivered.
- **Fixed locations and items.** The locations (5 states) and items (6) are fixed by the seed data.
- **Conversation lost on refresh.** The conversation lives in the browser session, so a page refresh starts a new conversation. Database data persists.
- **One writer at a time.** SQLite allows only one writer at once, which is fine for one coordinator but not for many concurrent users.

## Planned Phase II extension

Phase II adds the extensions listed in the brief:

- **Demand forecasting** from request history
- **Map-based supply visibility** per state
- **Priority-based allocation suggestions** explained in natural language
- **Delivery tracking** (dispatched / in transit / delivered)

## Team and ownership

| Member | Registration No. | Module | Files |
|---|---|---|---|
| <Member 1> | <Reg No> | Understanding (NLU) | `src/nlu/`, `tests/test_nlu.py` |
| <Member 2> | <Reg No> | Dialogue manager | `src/models.py`, `src/dialogue/`, `tests/test_dialogue.py` |
| <Member 3> | <Reg No> | Database and allocation engine | `src/db/`, `src/services/`, `tests/test_allocation.py`, `tests/conftest.py` |
| <Member 4> | <Reg No> | Interface, responses and integration | `app.py`, `pages/`, `src/orchestrator.py`, `src/responses.py`, `tests/test_end_to_end.py` |

Coordinator: <name>. Each file's header names its owner. Video: see `STREAM_LINK.txt`.

## AI assistance

AI coding assistance (Claude, via Claude Code) was used while building this project. `docs/AI_ASSISTANCE.md` and the report disclose which parts were generated and how each member reviewed, tested and can explain their own module.

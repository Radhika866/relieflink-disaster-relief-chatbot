# Manual test checklist

Each test below is one requirement from the Phase I brief, run by hand in the app. Expected
replies are taken from `evidence/transcripts/`. A test passes when the reply has the same
**status label** and the same **facts** (numbers, request codes). Wording can differ slightly.

## 0. Setup (once)

Use a final Python release. Python 3.10.0rc2 breaks Streamlit's live connection.

```
py -3.13 -m pip install -r requirements.txt
py -3.13 -m src.db.seed --reset
py -3.13 -m streamlit run app.py
```

Open http://localhost:8501.

**Before every test, click "Reset data" and then "New chat" in the sidebar.** Each test assumes
fresh seed data. Without a reset, request codes and stock figures will not match.

- [ ] App opens with no error in the terminal or the page
- [ ] Sidebar shows the menu, "New chat", "Reset data" and the transcript download

## 1. Use cases (brief: at least five scenarios)

### UC1. Check stock

| # | Type | Expected |
| --- | --- | --- |
| 1 | `How many water cans do we have?` | `[SUCCESS]` 500 cans available (500 on hand, 0 reserved) |
| 2 | `show stock` | `[SUCCESS]` a list of all six items |

- [ ] Pass

### UC2. Receive stock

| # | Type | Expected |
| --- | --- | --- |
| 1 | `We received 200 blankets` | `[SUCCESS]` 200 blankets added, new total 350 |
| 2 | `how many blankets do we have?` | `[SUCCESS]` 350 available |

- [ ] Pass. Also open the stock page in the sidebar: blankets should show 350.

### UC3. Multi-turn request (brief: context kept across turns)

| # | Type | Expected |
| --- | --- | --- |
| 1 | `Riverside camp needs supplies` | Asks **which item**. Does not ask for the location. |
| 2 | `food packets` | Asks **how many**. Does not ask the item or location again. |
| 3 | `150` | `[SUCCESS]` Request created, R-0007, 150 food packets, Riverside camp, priority 1 |
| 4 | `show requests` | R-0007 listed among the most urgent |

- [ ] Pass. The bot never asked twice for something you had already given.

### UC4. Allocate by priority

| # | Type | Expected |
| --- | --- | --- |
| 1 | `show requests` | Six requests, most urgent first |
| 2 | `Allocate pending requests for water cans` | `[SIMULATED]` 2 allocated, 1 short. Riverside camp (priority 1) served first; R-0001 (priority 3) waits with `[PENDING APPROVAL]` |
| 3 | `no` | R-0001 stays open, nothing reserved |
| 4 | `how many water cans do we have?` | `[SUCCESS]` 150 available (500 on hand, 350 reserved) |

- [ ] Pass

### UC5. Duplicate refused

| # | Type | Expected |
| --- | --- | --- |
| 1 | `Riverside camp needs 150 food packets` | `[SUCCESS]` R-0007 created |
| 2 | `Riverside camp needs 150 food packets` | `[FAILED]` would duplicate an existing request |
| 3 | `allocate it` | `[SIMULATED]` 150 reserved, R-0007 ALLOCATED |
| 4 | `allocate it` | `[FAILED]` already fully allocated, nothing changed |

- [ ] Pass

### UC6. Shortage and approval

| # | Type | Expected |
| --- | --- | --- |
| 1 | `Allocate 500 tents to Hilltop shelter` | `[SUCCESS]` R-0007 created, then `[PENDING APPROVAL]` only 120 of 500, nothing reserved |
| 2 | `yes` | Asks: partial or waitlist |
| 3 | `partial` | `[SIMULATED]` 120 reserved, 380 still needed, PARTIAL |
| 4 | `status of R-0007` | `[SUCCESS]` PARTIAL, 120 of 500 |
| 5 | `we received 400 tents` | `[SUCCESS]` 400 added |
| 6 | `allocate R-0007` | `[SIMULATED]` 380 reserved, ALLOCATED |

- [ ] Pass. Nothing was reserved before you said yes.

## 2. Negative and edge tests (brief: at least two)

### NEG1. Invalid input

| # | Type | Expected |
| --- | --- | --- |
| 1 | `Allocate minus 50 tents` | Quantity cannot be negative, nothing changed, asks again |
| 2 | `cancel` | Stopped, nothing changed |
| 3 | `allocate many tents` | Needs an exact number, nothing changed |
| 4 | `cancel` | Stopped |
| 5 | (send an empty or spaces-only message) | "I did not receive any text" |
| 6 | `we received 2.5 tents` | Must be a whole number, nothing changed |
| 7 | `cancel` | Stopped |
| 8 | `how many tents do we have?` | `[SUCCESS]` still 120: nothing changed |

- [ ] Pass. The app did not crash.

### NEG2. Unknown, ambiguous and out-of-scope input

| # | Type | Expected |
| --- | --- | --- |
| 1 | `Send 20 unicorn kits to Atlantis` | Item not found; suggests medical or hygiene kits |
| 2 | `hygiene kits` | Asks which location (Atlantis is not known) |
| 3 | `Hilltop shelter` | `[SUCCESS]` R-0007 created, 20 hygiene kits |
| 4 | `what's the weather today?` | Politely says it can only help with relief stock |
| 5 | `we need kits at lakeside` | Asks: medical kits or hygiene kits? |
| 6 | `medical kits` | Says R-0005 already exists; does not create a second one |
| 7 | `status of R-0005` | `[SUCCESS]` OPEN, 0 of 30 |
| 8 | `Did we receive 200 blankets?` | `[SUCCESS]` shows stock 150. **It must not add 200 blankets.** |

- [ ] Pass

### NEG3. Failed operation (rolled back)

This needs a forced database fault, so it cannot be triggered from the chat. Check it with:

```
py -3.13 -m pytest tests/test_allocation.py -v -k "rollback or fail"
```

Then read `evidence/transcripts/neg3_failed_operation.md`: the reply is `[FAILED]`, stock is
unchanged afterwards, and the same allocation succeeds once the fault is removed.

- [ ] Pass

### NEG4. Model unavailable

Stop Ollama (the model backend is the default), then start the app:

```
py -3.13 -m streamlit run app.py
```

| # | Type | Expected |
| --- | --- | --- |
| 1 | `150 food packets riverside` | Asks what you want to do. No crash, no error page. |
| 2 | `raise a request` | `[SUCCESS]` R-0007 created |
| 3 | `allocate it` | `[SIMULATED]` 150 reserved |

- [ ] Pass. Afterwards start Ollama again and restart the app.

## 3. Cross-cutting checks from the brief

- [ ] Every reply about a database action starts with `[SUCCESS]`, `[SIMULATED]`, `[FAILED]` or
      `[PENDING APPROVAL]`. Nothing says "done" when it was not done.
- [ ] Stock and request pages in the sidebar update to match the chat (they refresh every few
      seconds).
- [ ] "Reset data" restores the seed figures (water cans 500, tents 120).
- [ ] The transcript download produces a file with the conversation.
- [ ] Terminal version works: `py -3.13 cli.py --reset`, then type UC1 and `quit`.
- [ ] Logs appear in `logs/turns.jsonl` after a chat.

## 4. Automated checks

```
py -3.13 -m pytest -v
py -3.13 evidence/nlu_eval.py
py -3.13 evidence/generate_evidence.py
```

- [ ] All tests pass (162 at the time of writing)
- [ ] NLU evaluation prints intent accuracy and slot F1
- [ ] Regenerated transcripts match the committed ones, except timestamps and latency

## 5. Record the result

| Tester | Date | Machine (Prayogshala or local) | Python | Commit | Result |
| --- | --- | --- | --- | --- | --- |
| | | | | | |

Take screenshots on BITS Prayogshala of: app start-up, one passing use case, one negative test
and the pytest run. The brief requires Prayogshala screenshots in the report.

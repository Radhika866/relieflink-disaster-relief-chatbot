# Synthetic data report

ReliefLink uses no real data. Every record below is invented for demonstration and testing. The
assistant never contacts a real relief organisation, and every allocation is a database
reservation, not a real-world dispatch.

## 1. What is synthetic

| Data                            | Where it lives                                         | Size                         | Purpose                                    |
| ------------------------------- | ------------------------------------------------------ | ---------------------------- | ------------------------------------------ |
| Relief items and starting stock | `src/db/seed.py` (`ITEMS`)                             | 6 items                      | Inventory for stock queries and allocation |
| Priority locations              | `src/db/seed.py` (`LOCATIONS`)                         | 4 locations, priority 1 to 3 | Priority-ordered allocation                |
| Open supply requests            | `src/db/seed.py` (`REQUESTS`)                          | 6 requests, all `OPEN`       | Starting queue for the allocation demo     |
| NLU evaluation set              | `evidence/nlu_eval_set.json`                           | 40 labelled utterances       | Measuring intent and slot accuracy         |
| Test inputs and transcripts     | `tests/`, `evidence/scripts/`, `evidence/transcripts/` | Scripted dialogues           | Reproducible acceptance evidence           |

## 2. Seed database (version `2026-12-phase1-v1`)

**Items and starting stock**

| Item         | Unit    | On hand |
| ------------ | ------- | ------- |
| water cans   | cans    | 500     |
| food packets | packets | 400     |
| blankets     | pieces  | 150     |
| tents        | pieces  | 120     |
| medical kits | kits    | 60      |
| hygiene kits | kits    | 80      |

**Locations** (priority 1 is the most urgent)

| Location           | Priority |
| ------------------ | -------- |
| Riverside camp     | 1        |
| Hilltop shelter    | 2        |
| Lakeside school    | 2        |
| Market Road centre | 3        |

**Starting requests**

| Location           | Item         | Quantity | Created (synthetic) |
| ------------------ | ------------ | -------- | ------------------- |
| Market Road centre | water cans   | 200      | 2026-12-01 08:00    |
| Riverside camp     | water cans   | 250      | 2026-12-01 09:30    |
| Lakeside school    | water cans   | 100      | 2026-12-01 10:15    |
| Hilltop shelter    | blankets     | 100      | 2026-12-01 11:00    |
| Lakeside school    | medical kits | 30       | 2026-12-01 11:45    |
| Market Road centre | hygiene kits | 40       | 2026-12-01 12:30    |

## 3. Design choices

- **Deliberate over-request.** Water cans are requested 550 times over against 500 in stock, so
  priority ordering and the shortage rule appear in the first demo run.
- **Deliberate small stock for tents.** 120 tents in stock makes the "allocate 500 tents" shortage
  scenario reproducible.
- **Fixed timestamps.** Request times are written into the seed, not taken from the clock, so
  "most urgent first, then oldest" ordering gives the same result on every machine.
- **Aliases.** Each item and location carries the words people use for it (for example "rations"
  for food packets). This is what the understanding module matches against.

## 4. Reproducibility

```
python -m src.db.seed --reset
```

This empties the database and rebuilds it from the seed, so every evaluator starts from the same
state. The seed version is written to the audit table and appears in
`evidence/nlu_eval_results.md`.

## 5. Privacy and safety

- No personal data, no real place names, no credentials and no real stock figures.
- Location names are generic labels, not real camps or institutions.
- `.env.example` holds placeholders only; no real `.env` is committed.

## 6. Limitations

- The data set is small by design (6 items, 4 locations). It demonstrates the rules but says
  nothing about performance at real relief-operation scale.
- The 40-utterance NLU set was written by the team, so it measures the cases the team thought of.
  Accuracy on real coordinators' wording is unknown. This is stated in the report limitations.
- Quantities and priorities are plausible but not drawn from any real incident.

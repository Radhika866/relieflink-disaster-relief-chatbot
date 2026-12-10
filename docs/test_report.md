# Initial tests and limitations (D4)

All results below come from real runs. Regenerate them with
`python evidence/generate_evidence.py`; the full pytest log is `evidence/test_results.txt` and
the machine details are in `evidence/environment.txt`.

**Summary: 162 automated tests, 162 passing.** Add the Prayogshala run and screenshots to the
report before submitting.

## Scenario and negative tests

| ID | Type | Input | Expected | Actual | Result | Evidence |
| --- | --- | --- | --- | --- | --- | --- |
| T1 | Scenario, UC1 | "How many water cans do we have?" | SUCCESS; 500 available; no change | `[SUCCESS] water cans: 500 cans available (500 on hand, 0 reserved).` | Pass | `uc1_check_stock.md`, `test_t01_check_stock` |
| T2 | Scenario, UC2 | "We received 200 blankets" | SUCCESS; stock 150 to 350; audit row | `[SUCCESS] 200 blankets added. New total 350 on hand, 350 available.` | Pass | `uc2_receive_stock.md`, `test_t02_receive_stock` |
| T3 | Scenario, multi-turn, UC3 | "Riverside camp needs supplies" / "food packets" / "150" | One request; location never asked again | Asked for item, then quantity; `[SUCCESS] Request created. R-0007: 150 food packets for Riverside camp` | Pass | `uc3_multi_turn_request.md`, `test_t03_...` |
| T4 | Scenario, UC4 | "Allocate pending requests for water cans" | Priority 1 served first; allocations SIMULATED | R-0002, R-0003 `[SIMULATED]`; R-0001 `[PENDING APPROVAL]` shortage 150 of 200 | Pass | `uc4_priority_allocation.md`, `test_t04_...` |
| T5 | Scenario, UC5 | Same request twice | FAILED duplicate; row counts unchanged | `[FAILED] Not created: this would duplicate an existing request. R-0007 already covers ...` | Pass | `uc5_duplicate_blocked.md`, `test_t05_...` |
| T5b | Scenario, UC5 variant | "Riverside camp needs food packets" (item and location only, no quantity yet, and a request already exists) | The existing request is reported by code before any quantity question, nothing created | "Riverside camp already has an active request for food packets: R-0007 ..., so I have not started a second one." | Pass | `test_existing_request_is_reported_before_asking_the_quantity`, `test_existing_request_reported_early_then_allocate_it` |
| T5c | Scenario, UC5 variant | "Allocate 200 water cans to Lakeside school" (its own request there is for 100) | Nothing reserved; the mismatch is explained, not silently resolved to the existing amount | "You asked for 200 water cans, but Lakeside school already has R-0003 for 100 ... I have not reserved anything." | Pass | `test_direct_allocation_with_a_different_quantity_changes_nothing`, `test_allocation_never_reserves_a_quantity_the_user_did_not_say` |
| T6 | Scenario, UC6 | "Allocate 500 tents to Hilltop shelter" | PENDING APPROVAL; nothing reserved until answered | `[PENDING APPROVAL] SHORTAGE: only 120 of 500 tents available ... Nothing has been reserved.` then "partial" gives `[SIMULATED]` 120 reserved | Pass | `uc6_shortage_approval.md`, `test_t06_...` |
| T7 | Negative: invalid input | "Allocate minus 50 tents", "allocate many tents", "we received 2.5 tents", empty message | Rejected with a reason; no change; no crash | "A quantity cannot be negative. Nothing was changed." and equivalents; tents unchanged at 120 | Pass | `neg1_invalid_input.md`, `test_t07_...` |
| T8 | Negative: incomplete or unknown information | "Send 20 unicorn kits to Atlantis" | Explains both problems, offers close matches, keeps the quantity | "I could not find 'unicorn kits' ... Did you mean medical kits or hygiene kits?" and "I do not have a location called 'atlantis' ..."; request completed after two corrections with quantity 20 retained | Pass | `neg2_unknown_ambiguous_recovery.md`, `test_t08_...` |
| T9 | Negative: failed operation | Database write forced to fail during "allocate R-0004" | FAILED; rollback; stock and status unchanged; chat continues | `[FAILED] The operation could not be completed ... It was rolled back, so nothing was changed.`; blankets still 0 reserved; retry after the fault gives `[SIMULATED]` | Pass | `neg3_failed_operation.md`, `test_t09_...` |
| T10 | Negative: unavailable tool | `NLU_BACKEND=ollama` (the default), no server running | The model is tried first, then the rules answer; logged; later turns skip the model for 60 s | Request created; turn log shows `rule (model unavailable)` with "Connection refused", then "model skipped: unreachable on a recent turn" | Pass | `neg4_model_unavailable.md`, `test_t10_...` |

## Conversational quality

| Behaviour | Test | Result |
| --- | --- | --- |
| Ambiguous request ("kits") gets exactly one clarifying question | `test_ambiguous_item_triggers_one_clarifying_question` | Pass |
| Context from an earlier turn is reused without repeating it | `test_t03_...`, `test_t08_...`, `test_pronoun_refers_to_the_request_just_created` | Pass |
| Previously supplied information is not asked for again | `test_request_is_built_over_three_turns_without_repeating_a_question` | Pass |
| Cannot fulfil: out-of-scope question declined, nothing changed | `test_out_of_scope_question_is_declined` | Pass |
| Unusable answers are re-asked, then the task is dropped after three tries | `test_unusable_answers_re_ask_then_give_up_instead_of_looping` | Pass |
| A question about the past never changes data | `test_questions_about_the_past_never_change_data` | Pass |
| A typo is corrected and the correction is shown | `test_typo_is_understood_and_disclosed` | Pass |

## Status labelling

`test_every_action_reply_starts_with_its_real_status` runs a 13-message script that produces all
four statuses and asserts that every action reply begins with the label of the result the service
returned, and that no question or clarification carries a label.

| Status | Example from the transcripts |
| --- | --- |
| SUCCESS | `[SUCCESS] 200 blankets added. New total 350 on hand, 350 available.` |
| SIMULATED | `[SIMULATED] 150 food packets reserved for Riverside camp (R-0007). ... nothing has been dispatched.` |
| FAILED | `[FAILED] R-0007 is already fully allocated (150 food packets). A second allocation was refused ...` |
| PENDING APPROVAL | `[PENDING APPROVAL] SHORTAGE: only 120 of 500 tents available for Hilltop shelter (R-0007). Nothing has been reserved.` |

## Tests by module

| File | Tests | Covers |
| --- | --- | --- |
| `tests/test_allocation.py` | 35 | Seed data, stock, requests, duplicate rules, allocation, shortage, partial, wait-list, priority, cancel, rollback, database constraints, reset-in-place while another connection is open |
| `tests/test_nlu.py` | 60 | Intents, slots, number words, bad quantities, request ids, ambiguity, unknown entities, typos, model validation and fallback |
| `tests/test_dialogue.py` | 26 | Slot filling, context, clarification, giving up, approvals, direct allocation, reporting an existing request early, refusing a mismatched quantity, using a fake backend |
| `tests/test_end_to_end.py` | 27 | T1 to T10, T5b/T5c above, conversational quality, robustness, logging |
| `tests/test_ui_helpers.py` | 10 | Status badges, dashboard numbers, table rows, quick replies, transcript download, stock levels, demand vs supply |

## Understanding evaluation

From `evidence/nlu_eval_results.md`: 40 utterances, intent accuracy 97.5% (39 of 40), slot
precision 1.000, recall 1.000, F1 1.000. The one miss: "new delivery: 500 food packets" was read
as a bare mention of an item and quantity instead of a delivery, so the assistant would ask what
to do with them. It has been left unfixed so the reported figure is not tuned to the set.

## Defects found by testing and fixed

| # | Defect | Found by | Fix |
| --- | --- | --- | --- |
| 1 | A sentence containing "allocated" (for example "which requests are allocated?") started a real allocation run | `test_hostile_text_is_treated_as_text` | Only imperative verb forms start an allocation; state words route to the request list |
| 2 | A question about the past ("Did we receive 200 blankets?") was recorded as a delivery | Review after defect 1 | Messages that open with a question word are mapped to the read-only equivalent; `test_questions_about_the_past_never_change_data` |
| 3 | The answer "all pending" to "What should I allocate?" was not understood | Scripted conversation | Scope words alone now count as an answer |
| 4 | Two questions in a row for the same detail after an ambiguous item | Scripted conversation | The follow-up question is skipped when the clarification already asks for that detail |
| 5 | With the model backend on, every bare answer such as "150" was sent to the model | NEG4 transcript | Answers to the assistant's own question stay with the rules |
| 6 | A direct allocation naming a different quantity than an existing request (for example "allocate 200 water cans to Lakeside school" when R-0003 there asks for 100) silently reserved the existing 100 instead of the 200 asked for | Manual verification against the live Streamlit page | Checks for a quantity mismatch before reserving anything and explains it instead; `test_direct_allocation_with_a_different_quantity_changes_nothing`, `test_allocation_never_reserves_a_quantity_the_user_did_not_say` |
| 7 | "Reset data" crashed (`PermissionError`, then "no such table") because Windows will not delete a database file that is still open in another connection, such as the running Streamlit server | Manual testing while the app was running | Reset now drops every table and reseeds inside the same connection instead of deleting the file, with a fallback to the old delete-and-recreate path only if the file is not a valid database; `test_reset_works_while_another_connection_is_open`, `test_reset_replaces_a_file_that_is_not_a_database` |

## Known defects and limitations

| # | Limitation | Effect | Planned handling |
| --- | --- | --- | --- |
| 1 | Without a running model, the rule backup misses unusual wording | The assistant asks a clarifying question or declines | Run Ollama (the default backend); larger pattern set |
| 2 | One item and one location per message | Extra turns for multi-item requests | Phase II |
| 3 | A fully allocated request stays active, so the location cannot raise another for the same item | Must cancel first | Delivery tracking and closure in Phase II |
| 4 | Received stock is written without confirmation | A mistyped quantity needs manual correction | Confirmation above a threshold |
| 5 | No roles: the coordinator approves their own decisions | No separation of duties | Role-based approval in Phase II |
| 6 | Conversation state is lost on page refresh | The user restarts the task; data is safe | Persist state per session |
| 7 | Evaluation set written by the rules' author | Accuracy is overstated for unseen wording | Add utterances written by other members |
| 8 | Streamlit page not covered by automated tests | Layout regressions go unnoticed | Manual check; screenshots in the report |
| 9 | Model backend exercised only with a fake and an unreachable server | Behaviour with a real model is unmeasured | Run and record on Prayogshala if a model is allowed |
| 10 | "2k", "a dozen" and decimals are not accepted as quantities | The assistant asks for a whole number | Extend the number parser |

"""Module 2 tests: dialogue state, slot filling, clarification and approvals.

The dialogue manager is tested on its own with a fake executor, so these
tests need no database and prove the module works independently.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

import pytest

from src.dialogue.manager import DialogueManager
from src.dialogue.policies import MAX_REPROMPTS
from src.dialogue.state import DialogueState
from src.models import ActionResult, Catalog, CatalogItem, CatalogLocation, NLUResult, Prompt, Status

CATALOG = Catalog(
    items=[CatalogItem(2, "food packets", "packets"), CatalogItem(4, "tents", "pieces"),
           CatalogItem(5, "medical kits", "kits"), CatalogItem(6, "hygiene kits", "kits")],
    locations=[CatalogLocation(1, "Riverside camp", 1), CatalogLocation(2, "Hilltop shelter", 2)],
)

def request(request_id=7, status="OPEN", quantity=150, allocated=0) -> Dict[str, Any]:
    return {"request_id": request_id, "code": "R-{:04d}".format(request_id), "location_id": 1,
            "location": "Riverside camp", "priority": 1, "item_id": 2, "item": "food packets",
            "unit": "packets", "quantity": quantity, "status": status, "allocated": allocated,
            "remaining": quantity - allocated, "created_at": "t"}

class FakeExecutor:
    """Records every call and returns scripted results."""

    def __init__(self) -> None:
        self.calls: List[Tuple[str, Dict[str, Any]]] = []
        self.results: Dict[str, ActionResult] = {}

    def execute(self, action: str, **params: Any) -> ActionResult:
        self.calls.append((action, params))
        if action in self.results:
            return self.results[action]
        if action == "find_active_request":
            return ActionResult(Status.SUCCESS, action, "request_lookup", {"request": None})
        return ActionResult(Status.SUCCESS, action, "ok", {"request": request()})

    def names(self) -> List[str]:
        return [name for name, _ in self.calls]

@pytest.fixture
def executor() -> FakeExecutor:
    return FakeExecutor()

@pytest.fixture
def manager(executor) -> DialogueManager:
    return DialogueManager(executor, CATALOG)

def nlu(intent: str, **slots: Any) -> NLUResult:
    return NLUResult(intent=intent, slots=slots, confidence=0.9)

def keys(outcomes) -> List[str]:
    return [outcome.message_key for outcome in outcomes]

def test_request_is_built_over_three_turns_without_repeating_a_question(manager, executor):
    state = DialogueState()

    first = manager.handle(nlu("create_request", location_id=1), state)
    assert keys(first) == ["ask_slot"] and first[0].data["slot"] == "item_id"
    assert first[0].data["location"] == "Riverside camp"

    second = manager.handle(nlu("inform", item_id=2), state)
    assert second[0].data["slot"] == "quantity"
    assert second[0].data["location"] == "Riverside camp"

    third = manager.handle(nlu("inform", quantity=150), state)
    assert executor.calls == [("find_active_request", {"location_id": 1, "item_id": 2}),
                              ("create_request",
                               {"location_id": 1, "item_id": 2, "quantity": 150})]
    assert isinstance(third[0], ActionResult)
    assert state.active_intent is None and state.slots == {}
    assert state.last_request_id == 7

def test_existing_request_is_reported_before_asking_the_quantity(manager, executor):
    executor.results["find_active_request"] = ActionResult(
        Status.SUCCESS, "find_active_request", "request_lookup", {"request": request(2)})
    state = DialogueState()
    manager.handle(nlu("create_request", location_id=1), state)
    second = manager.handle(nlu("inform", item_id=2), state)
    assert keys(second) == ["request_already_exists"]
    assert "create_request" not in executor.names()
    assert state.active_intent is None and state.last_request_id == 2

def test_everything_in_one_message_asks_nothing(manager, executor):
    manager.handle(nlu("create_request", location_id=1, item_id=2, quantity=150), DialogueState())
    assert executor.names() == ["create_request"]

def test_no_backend_action_runs_while_details_are_missing(manager, executor):
    state = DialogueState()
    manager.handle(nlu("receive_stock"), state)
    manager.handle(nlu("inform", item_id=4), state)
    assert executor.calls == []
    manager.handle(nlu("inform", quantity=30), state)
    assert executor.calls == [("receive_stock", {"item_id": 4, "quantity": 30})]

def test_pronoun_resolves_to_the_last_request(manager, executor):
    state = DialogueState(last_request_id=7)
    manager.handle(nlu("allocate", request_ref=True), state)
    assert executor.calls[-1] == ("allocate_request", {"request_id": 7, "allow_partial": False})

def test_changing_task_drops_the_old_frame(manager, executor):
    state = DialogueState()
    manager.handle(nlu("create_request", location_id=1), state)
    manager.handle(nlu("check_stock", item_id=4), state)
    assert executor.calls == [("check_stock", {"item_id": 4})]
    assert state.slots == {}

def test_orphan_detail_is_remembered_until_the_user_says_what_to_do(manager, executor):
    state = DialogueState()
    assert keys(manager.handle(nlu("inform", item_id=4), state)) == ["ask_intent"]
    manager.handle(nlu("check_stock"), state)
    assert executor.calls == [("check_stock", {"item_id": 4})]

def test_ambiguous_item_gets_one_clarifying_question_and_keeps_other_details(manager, executor):
    state = DialogueState()
    out = manager.handle(
        nlu("create_request", location_id=1, quantity=20,
            item_candidates=["medical kits", "hygiene kits"]), state)
    assert keys(out) == ["input_problems"]
    assert out[0].data["problems"][0]["kind"] == "item_ambiguous"
    assert executor.calls == []
    manager.handle(nlu("inform", item_id=6), state)
    assert executor.calls == [("create_request",
                               {"location_id": 1, "item_id": 6, "quantity": 20})]

def test_unknown_item_and_location_are_both_reported(manager, executor):
    out = manager.handle(
        nlu("create_request", quantity=20, item_raw="unicorn kits", location_raw="atlantis",
            item_candidates=["medical kits", "hygiene kits"]), DialogueState())
    kinds = [problem["kind"] for problem in out[0].data["problems"]]
    assert kinds == ["item_ambiguous", "location_unknown"]
    assert executor.calls == []

def test_invalid_quantity_is_refused_and_the_question_repeated(manager, executor):
    state = DialogueState()
    manager.handle(nlu("receive_stock", item_id=4), state)
    out = manager.handle(nlu("inform", quantity_error="negative"), state)
    assert keys(out) == ["input_problems", "ask_slot"]
    assert state.slots["item_id"] == 4 and executor.calls == []

def test_vague_quantity_stops_an_allocation(manager, executor):
    out = manager.handle(nlu("allocate", item_id=4, quantity_error="vague"), DialogueState())
    assert out[0].data["problems"][0]["reason"] == "vague"
    assert executor.calls == []

def test_problems_irrelevant_to_the_task_are_ignored(manager, executor):
    manager.handle(nlu("check_stock", item_id=4, location_raw="the big shed"), DialogueState())
    assert executor.names() == ["check_stock"]

def test_bare_allocate_asks_what_to_allocate(manager, executor):
    state = DialogueState()
    assert keys(manager.handle(nlu("allocate"), state)) == ["ask_allocate_target"]
    manager.handle(nlu("inform", scope_all=True), state)
    assert executor.calls == [("allocate_pending", {"item_id": None})]

def test_out_of_scope_with_no_task_is_refused_politely(manager, executor):
    assert keys(manager.handle(nlu("out_of_scope"), DialogueState())) == ["out_of_scope"]
    assert executor.calls == []

def test_unusable_answers_re_ask_then_give_up_instead_of_looping(manager):
    state = DialogueState()
    manager.handle(nlu("create_request", location_id=1), state)
    for _ in range(MAX_REPROMPTS - 1):
        assert keys(manager.handle(nlu("out_of_scope"), state)) == ["not_understood", "ask_slot"]
    assert keys(manager.handle(nlu("out_of_scope"), state)) == ["gave_up"]
    assert state.active_intent is None

def test_cancel_word_stops_the_task_in_progress(manager, executor):
    state = DialogueState()
    manager.handle(nlu("create_request", location_id=1), state)
    assert keys(manager.handle(nlu("cancel_request"), state)) == ["task_cancelled"]
    assert state.active_intent is None and executor.calls == []

def test_small_talk_does_not_lose_the_task(manager):
    state = DialogueState()
    manager.handle(nlu("create_request", location_id=1), state)
    out = manager.handle(nlu("help"), state)
    assert keys(out) == ["help", "ask_slot"]
    assert state.active_intent == "create_request" and state.slots["location_id"] == 1

def test_yes_with_nothing_pending_does_nothing(manager, executor):
    assert keys(manager.handle(nlu("confirm"), DialogueState())) == ["nothing_pending"]
    assert executor.calls == []

def shortage_result() -> ActionResult:
    return ActionResult(Status.PENDING_APPROVAL, "allocate_request", "shortage",
                        {"request": request(8, quantity=500), "available": 120,
                         "remaining": 500, "can_partial": True})

def test_shortage_waits_for_a_decision_and_partial_needs_approval(manager, executor):
    state = DialogueState()
    executor.results["allocate_request"] = shortage_result()
    manager.handle(nlu("allocate", request_id=8), state)
    assert state.pending["type"] == "shortage" and state.pending["available"] == 120

    assert keys(manager.handle(nlu("confirm"), state)) == ["shortage_choose"]
    assert state.pending is not None

    manager.handle(nlu("inform", wants_partial=True), state)
    assert executor.calls[-1] == ("allocate_request", {"request_id": 8, "allow_partial": True})

def test_shortage_can_be_waitlisted_or_left_open(manager, executor):
    executor.results["allocate_request"] = shortage_result()

    state = DialogueState()
    manager.handle(nlu("allocate", request_id=8), state)
    manager.handle(nlu("inform", wants_waitlist=True), state)
    assert executor.calls[-1] == ("waitlist_request", {"request_id": 8})
    assert state.pending is None

    state = DialogueState()
    manager.handle(nlu("allocate", request_id=8), state)
    calls_before = len(executor.calls)
    assert keys(manager.handle(nlu("deny"), state)) == ["shortage_left_open"]
    assert len(executor.calls) == calls_before and state.pending is None

def test_moving_on_drops_a_pending_decision_and_says_so(manager, executor):
    state = DialogueState()
    executor.results["allocate_request"] = shortage_result()
    manager.handle(nlu("allocate", request_id=8), state)
    out = manager.handle(nlu("check_stock", item_id=4), state)
    assert keys(out)[0] == "pending_dropped" and state.pending is None
    assert executor.calls[-1][0] == "check_stock"

def test_cancel_asks_before_changing_anything(manager, executor):
    state = DialogueState()
    executor.results["get_request"] = ActionResult(
        Status.SUCCESS, "get_request", "request_detail",
        {"request": request(7, "ALLOCATED", allocated=150)})
    out = manager.handle(nlu("cancel_request", request_id=7), state)
    assert out[0].status is Status.PENDING_APPROVAL
    assert "cancel_request" not in executor.names()

    assert keys(manager.handle(nlu("deny"), state)) == ["cancel_aborted"]
    assert "cancel_request" not in executor.names()

    manager.handle(nlu("cancel_request", request_id=7), state)
    manager.handle(nlu("confirm"), state)
    assert executor.calls[-1] == ("cancel_request", {"request_id": 7})

def test_direct_allocation_reuses_an_existing_request_instead_of_duplicating(manager, executor):
    executor.results["find_active_request"] = ActionResult(
        Status.SUCCESS, "find_active_request", "request_lookup", {"request": request(7)})
    out = manager.handle(nlu("allocate", location_id=1, item_id=2, quantity=150), DialogueState())
    assert isinstance(out[0], Prompt) and out[0].message_key == "using_existing_request"
    assert "create_request" not in executor.names()
    assert executor.calls[-1] == ("allocate_request", {"request_id": 7, "allow_partial": False})

def test_direct_allocation_with_a_different_quantity_changes_nothing(manager, executor):
    executor.results["find_active_request"] = ActionResult(
        Status.SUCCESS, "find_active_request", "request_lookup", {"request": request(7, quantity=100)})
    state = DialogueState()
    out = manager.handle(nlu("allocate", location_id=1, item_id=2, quantity=200), state)
    assert len(out) == 1 and isinstance(out[0], Prompt)
    assert out[0].message_key == "existing_request_differs"
    assert executor.names() == ["find_active_request"]
    assert state.last_request_id == 7

def test_direct_allocation_creates_then_allocates_when_no_request_exists(manager, executor):
    executor.results["find_active_request"] = ActionResult(
        Status.SUCCESS, "find_active_request", "request_lookup", {"request": None})
    manager.handle(nlu("allocate", location_id=2, item_id=4, quantity=50), DialogueState())
    assert executor.names() == ["find_active_request", "create_request", "allocate_request"]

def test_failed_creation_is_not_followed_by_an_allocation(manager, executor):
    executor.results["find_active_request"] = ActionResult(
        Status.SUCCESS, "find_active_request", "request_lookup", {"request": None})
    executor.results["create_request"] = ActionResult(
        Status.FAILED, "create_request", "backend_error", {"error": "x"})
    out = manager.handle(nlu("allocate", location_id=2, item_id=4, quantity=50), DialogueState())
    assert [o.status for o in out] == [Status.FAILED]
    assert "allocate_request" not in executor.names()

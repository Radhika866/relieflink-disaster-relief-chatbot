"""Frame-based dialogue manager.

Given what the user just said (an ``NLUResult``) and what the assistant
already knows (a ``DialogueState``), decide the next step:

* ask for one missing detail,
* ask a clarifying question about something ambiguous or unknown,
* ask for approval (a shortage decision, or cancelling a request), or
* run a backend action through the executor.

The manager contains no SQL and produces no user-facing wording. It returns
``Outcome`` objects; the response builder turns them into text. That split is
what guarantees the assistant can only claim what the backend reported.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

try:
    from typing import Protocol
except ImportError:
    Protocol = object

from src.dialogue.policies import MAX_REPROMPTS, RELEVANT, first_missing
from src.dialogue.state import DialogueState
from src.models import ActionResult, Catalog, NLUResult, Outcome, Prompt, Status

ALL_KINDS = ["item", "location", "quantity"]

class Executor(Protocol):
    def execute(self, action: str, **params: Any) -> ActionResult:
        ...

class DialogueManager:
    def __init__(self, executor: Executor, catalog: Catalog) -> None:
        self.executor = executor
        self.catalog = catalog

    def handle(self, nlu: NLUResult, state: DialogueState) -> List[Outcome]:
        intent, slots = nlu.intent, nlu.slots
        out: List[Outcome] = []

        spelling = [note for note in nlu.notes if note.startswith("read '")]
        if spelling:
            out.append(Prompt("spelling_note", {"notes": spelling}))

        if intent in ("greet", "help", "thanks"):
            out.append(Prompt(intent, self._catalog_data()))
            reminder = self._reminder(state)
            if reminder is not None:
                out.append(reminder)
            return out

        if state.pending is not None:
            handled = self._handle_pending(nlu, state)
            if handled is not None:
                return out + handled
            out.append(Prompt("pending_dropped", dict(state.pending)))
            state.pending = None

        bare_cancel = (
            intent == "cancel_request"
            and "request_id" not in slots
            and not slots.get("request_ref")
        )
        if intent in ("confirm", "deny") or (
            bare_cancel and state.active_intent not in (None, "cancel_request")
        ):
            if state.active_intent is None:
                return out + [Prompt("nothing_pending", self._catalog_data())]
            if intent == "confirm":
                return out + [self._ask(state)]
            task = state.active_intent
            state.reset_frame()
            return out + [Prompt("task_cancelled", {"task": task})]

        if intent == "out_of_scope":
            if state.active_intent is None:
                state.reset_frame()
                return out + [Prompt("out_of_scope", self._catalog_data())]
            state.reprompts += 1
            if state.reprompts >= MAX_REPROMPTS:
                return out + [self._give_up(state)]
            return out + [Prompt("not_understood", {}), self._ask(state)]

        if intent == "inform":
            working = state.active_intent
        else:
            if state.active_intent not in (None, intent):
                state.reset_frame()
            working = intent
            state.active_intent = intent

        relevant = RELEVANT.get(working, ALL_KINDS) if working else ALL_KINDS
        problems = self._merge(slots, state, relevant, working)
        self._resolve_references(slots, state, working)

        if working is None:
            if problems:
                return out + [Prompt("input_problems", {"problems": problems})]
            known = self._known(state)
            if not any(value is not None for value in known.values()):
                answer_words = slots.get("wants_partial") or slots.get("wants_waitlist")
                key = "nothing_pending" if answer_words else "out_of_scope"
                state.reset_frame()
                return out + [Prompt(key, self._catalog_data())]
            return out + [Prompt("ask_intent", known)]

        if problems:
            state.reprompts += 1
            if state.reprompts >= MAX_REPROMPTS:
                return out + [Prompt("input_problems", {"problems": problems}),
                              self._give_up(state)]
            out.append(Prompt("input_problems", {"problems": problems}))
            follow_up = self._follow_up(working, state)

            asked = {problem["kind"].split("_")[0] for problem in problems}
            slot_kind = (state.awaiting or "").replace("_id", "")
            if follow_up is not None and slot_kind not in asked - {"quantity"}:
                out.append(follow_up)
            return out

        state.reprompts = 0
        return out + self._advance(working, state)

    def _merge(self, slots: Dict[str, Any], state: DialogueState, relevant: List[str],
               working: Optional[str]) -> List[Dict[str, Any]]:
        """Copy usable details into the frame; return problems to ask about."""
        problems: List[Dict[str, Any]] = []

        if "item_id" in slots:
            state.slots["item_id"] = slots["item_id"]
        elif "item" in relevant:
            if slots.get("item_candidates"):
                problems.append({
                    "kind": "item_ambiguous",
                    "candidates": slots["item_candidates"],
                    "raw": slots.get("item_raw"),
                    "multiple": bool(slots.get("item_multiple")),
                })
            elif slots.get("item_raw"):
                problems.append({"kind": "item_unknown", "raw": slots["item_raw"],
                                 "options": self.catalog.item_names()})

        if "location_id" in slots:
            state.slots["location_id"] = slots["location_id"]
        elif "location" in relevant:
            if slots.get("location_candidates"):
                problems.append({"kind": "location_ambiguous",
                                 "candidates": slots["location_candidates"]})
            elif slots.get("location_raw"):
                problems.append({"kind": "location_unknown", "raw": slots["location_raw"],
                                 "options": self.catalog.location_names()})

        if "quantity" in slots:
            state.slots["quantity"] = slots["quantity"]
        elif slots.get("quantity_error") and "quantity" in relevant:
            reason = slots["quantity_error"]

            if reason != "vague" or working == "allocate":
                problems.append({"kind": "quantity_invalid", "reason": reason})

        if "request_id" in slots:
            state.slots["request_id"] = slots["request_id"]
        elif state.awaiting == "request_id" and "quantity" in slots:

            state.slots["request_id"] = state.slots.pop("quantity")
        if slots.get("scope_all"):
            state.slots["scope_all"] = True
        return problems

    def _resolve_references(self, slots: Dict[str, Any], state: DialogueState,
                            working: Optional[str]) -> None:
        """Turn "it" / "that one" / "them" into the thing last talked about."""
        if (slots.get("request_ref") and state.slots.get("request_id") is None
                and state.last_request_id is not None):
            state.slots["request_id"] = state.last_request_id
        if (slots.get("item_ref") and state.slots.get("item_id") is None
                and state.last_item_id is not None
                and working in ("receive_stock", "check_stock", "create_request")):
            state.slots["item_id"] = state.last_item_id

    def _advance(self, working: str, state: DialogueState) -> List[Outcome]:
        frame = state.slots

        if working == "check_stock":
            return [self._run(state, "check_stock", item_id=frame.get("item_id"))]

        if working in ("receive_stock", "create_request"):
            if working == "create_request":
                existing = self._existing_request(state)
                if existing is not None:
                    return existing
            if first_missing(working, frame) is not None:
                return [self._ask(state)]
            if working == "receive_stock":
                return [self._run(state, "receive_stock", item_id=frame["item_id"],
                                  quantity=frame["quantity"])]
            return [self._run(state, "create_request", location_id=frame["location_id"],
                              item_id=frame["item_id"], quantity=frame["quantity"])]

        if working == "list_requests":
            if frame.get("request_id") is not None:
                return [self._run(state, "get_request", request_id=frame["request_id"])]
            return [self._run(state, "list_requests", item_id=frame.get("item_id"))]

        if working == "cancel_request":
            return self._advance_cancel(state)

        if working == "allocate":
            return self._advance_allocate(state)

        state.reset_frame()
        return [Prompt("out_of_scope", self._catalog_data())]

    def _existing_request(self, state: DialogueState) -> Optional[List[Outcome]]:
        """Before asking "how many?", say so if the request already exists.

        Only a read: nothing is attempted, so the reply carries no status label.
        If the lookup fails the normal flow continues, and ``create_request``
        still applies the duplicate rule when the quantity arrives.
        """
        frame = state.slots
        if (frame.get("quantity") is not None or frame.get("location_id") is None
                or frame.get("item_id") is None):
            return None
        lookup = self.executor.execute(
            "find_active_request", location_id=frame["location_id"], item_id=frame["item_id"])
        if lookup.status is not Status.SUCCESS or lookup.data.get("request") is None:
            return None
        state.reset_frame()
        self._note_context(lookup, state)
        return [Prompt("request_already_exists", {"existing": lookup.data["request"]})]

    def _advance_cancel(self, state: DialogueState) -> List[Outcome]:
        request_id = state.slots.get("request_id")
        if request_id is None:
            state.awaiting = "request_id"
            return [self._ask(state)]
        lookup = self.executor.execute("get_request", request_id=request_id)
        state.reset_frame()
        if lookup.status is not Status.SUCCESS:
            return [lookup]
        request = lookup.data["request"]
        if request["status"] == "CANCELLED":
            return [self.executor.execute("cancel_request", request_id=request_id)]

        state.pending = {"type": "cancel", "request_id": request_id, "code": request["code"]}
        state.last_request_id = request_id
        return [ActionResult(Status.PENDING_APPROVAL, "cancel_request",
                             "cancel_needs_confirmation", {"request": request})]

    def _advance_allocate(self, state: DialogueState) -> List[Outcome]:
        frame = state.slots

        if frame.get("request_id") is not None:
            return [self._allocate(state, frame["request_id"])]

        if frame.get("location_id") is not None:
            if frame.get("item_id") is None:
                state.awaiting = "item_id"
                return [self._ask(state)]
            lookup = self.executor.execute(
                "find_active_request", location_id=frame["location_id"], item_id=frame["item_id"])
            if lookup.status is not Status.SUCCESS:
                state.reset_frame()
                return [lookup]
            existing = lookup.data.get("request")
            asked = frame.get("quantity")
            if existing is not None and asked is not None and asked != existing["quantity"]:

                state.reset_frame()
                self._note_context(lookup, state)
                return [Prompt("existing_request_differs",
                               {"existing": existing, "asked_quantity": asked})]
            if existing is not None:
                note = Prompt("using_existing_request",
                              {"request": existing, "asked_quantity": frame.get("quantity")})
                return [note, self._allocate(state, existing["request_id"])]
            if frame.get("quantity") is None:
                state.awaiting = "quantity"
                return [self._ask(state)]
            created = self._run(state, "create_request", location_id=frame["location_id"],
                                item_id=frame["item_id"], quantity=frame["quantity"])
            if created.status is not Status.SUCCESS:
                return [created]
            return [created, self._allocate(state, created.data["request"]["request_id"])]

        if frame.get("quantity") is not None and frame.get("item_id") is not None:
            state.awaiting = "location_id"
            return [self._ask(state)]

        if frame.get("item_id") is not None or frame.get("scope_all"):
            result = self._run(state, "allocate_pending", item_id=frame.get("item_id"))
            short = [line for line in result.data.get("lines", [])
                     if line["outcome"] == "shortage"]
            if len(short) == 1:
                line = short[0]
                state.pending = {
                    "type": "shortage", "request_id": line["request"]["request_id"],
                    "code": line["request"]["code"], "available": line["available"],
                    "remaining": line["remaining"], "can_partial": line["available"] > 0,
                }
                state.last_request_id = line["request"]["request_id"]
                result.data["decision_for"] = line["request"]["code"]
                result.data["decision_can_partial"] = line["available"] > 0
            return [result]

        state.awaiting = "allocate_target"
        return [Prompt("ask_allocate_target", self._catalog_data())]

    def _allocate(self, state: DialogueState, request_id: int,
                  allow_partial: bool = False) -> ActionResult:
        result = self._run(state, "allocate_request", request_id=request_id,
                           allow_partial=allow_partial)
        if result.status is Status.PENDING_APPROVAL and result.message_key == "shortage":
            request = result.data["request"]
            state.pending = {
                "type": "shortage", "request_id": request["request_id"],
                "code": request["code"], "available": result.data["available"],
                "remaining": result.data["remaining"],
                "can_partial": result.data["can_partial"],
            }
        return result

    def _run(self, state: DialogueState, action: str, **params: Any) -> ActionResult:
        """Run a backend action, close the frame and remember the context."""
        result = self.executor.execute(action, **params)
        state.reset_frame()
        self._note_context(result, state)
        return result

    @staticmethod
    def _note_context(result: ActionResult, state: DialogueState) -> None:
        data = result.data
        request = data.get("request") or data.get("existing")
        if isinstance(request, dict) and "request_id" in request:
            state.last_request_id = request["request_id"]
            state.last_item_id = request.get("item_id", state.last_item_id)
            state.last_location_id = request.get("location_id", state.last_location_id)
        stock = data.get("stock")
        if isinstance(stock, dict) and "item_id" in stock:
            state.last_item_id = stock["item_id"]
        if data.get("single") and data.get("rows"):
            state.last_item_id = data["rows"][0]["item_id"]

    def _handle_pending(self, nlu: NLUResult, state: DialogueState) -> Optional[List[Outcome]]:
        """Interpret the message as an answer to the waiting question.

        Returns None when the user has clearly moved on to something else.
        """
        pending = state.pending or {}
        intent, slots = nlu.intent, nlu.slots
        request_id = pending["request_id"]
        new_target = any(key in slots for key in ("request_id", "location_id", "item_id")) \
            or bool(slots.get("scope_all"))
        bare_cancel = intent == "cancel_request" and not new_target \
            and not slots.get("request_ref")

        if pending["type"] == "shortage":
            wants_partial = slots.get("wants_partial") or (intent == "allocate" and not new_target)
            if wants_partial and not (slots.get("wants_waitlist") and not slots.get("wants_partial")):
                state.pending = None
                return [self._allocate(state, request_id, allow_partial=True)]
            if slots.get("wants_waitlist") and not new_target:
                state.pending = None
                return [self._run(state, "waitlist_request", request_id=request_id)]
            if intent == "deny" or bare_cancel:
                state.pending = None
                return [Prompt("shortage_left_open", pending)]
            if intent == "confirm":
                if pending.get("can_partial"):
                    return [Prompt("shortage_choose", pending)]
                state.pending = None
                return [self._run(state, "waitlist_request", request_id=request_id)]
            return None

        if pending["type"] == "cancel":
            if intent == "confirm":
                state.pending = None
                return [self._run(state, "cancel_request", request_id=request_id)]
            if intent == "deny":
                state.pending = None
                return [Prompt("cancel_aborted", pending)]
            if bare_cancel:
                return [Prompt("confirm_yes_no", pending)]
            return None

        state.pending = None
        return None

    def _ask(self, state: DialogueState) -> Prompt:
        """Build the question for the next missing detail of the current task."""
        intent = state.active_intent or ""
        slot = first_missing(intent, state.slots) or state.awaiting
        if slot == "allocate_target":
            return Prompt("ask_allocate_target", self._catalog_data())
        state.awaiting = slot
        data = self._known(state)
        data.update({"slot": slot, "intent": intent})
        data.update(self._catalog_data())
        if state.last_request_id is not None:
            data["last_request_id"] = state.last_request_id
        return Prompt("ask_slot", data)

    def _follow_up(self, working: str, state: DialogueState) -> Optional[Prompt]:
        """After reporting a problem, re-ask whatever the task still needs."""
        if first_missing(working, state.slots) is not None:
            return self._ask(state)
        if working == "allocate":
            frame = state.slots
            if frame.get("request_id") is None:
                if frame.get("location_id") is None and (
                        frame.get("quantity") is not None or frame.get("item_id") is None):
                    state.awaiting = "location_id"
                elif frame.get("item_id") is None:
                    state.awaiting = "item_id"
                elif frame.get("quantity") is None:
                    state.awaiting = "quantity"
                else:
                    return None
                return self._ask(state)
        return None

    def _reminder(self, state: DialogueState) -> Optional[Prompt]:
        if state.pending is not None:
            return Prompt("pending_reminder", dict(state.pending))
        if state.active_intent is not None and state.awaiting is not None:
            return self._ask(state)
        return None

    def _give_up(self, state: DialogueState) -> Prompt:
        task = state.active_intent
        state.reset_frame()
        return Prompt("gave_up", {"task": task})

    def _known(self, state: DialogueState) -> Dict[str, Any]:
        item = self.catalog.item(state.slots.get("item_id"))
        location = self.catalog.location(state.slots.get("location_id"))
        return {
            "item": item.name if item else None,
            "unit": item.unit if item else None,
            "location": location.name if location else None,
            "quantity": state.slots.get("quantity"),
        }

    def _catalog_data(self) -> Dict[str, Any]:
        return {"items": self.catalog.item_names(), "locations": self.catalog.location_names()}

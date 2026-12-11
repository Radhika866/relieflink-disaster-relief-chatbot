"""Module 1 tests: intent detection, slot extraction and the model fallback."""
from __future__ import annotations

import json
import urllib.error

import pytest
from conftest import BLANKETS, FOOD, HILLTOP, LAKESIDE, MEDICAL, RIVERSIDE, TENTS, WATER

from src.nlu.base import NLUBackendError
from src.nlu.llm_parser import GeminiParser, HybridParser, OllamaParser
from src.nlu.rule_parser import RuleParser


@pytest.fixture
def parser(catalog) -> RuleParser:
    return RuleParser(catalog)


# -------------------------------------------------------------- intents --
@pytest.mark.parametrize("text, intent", [
    ("How many water cans do we have?", "check_stock"),
    ("any tents left?", "check_stock"),
    ("show stock", "check_stock"),
    ("We received 200 blankets", "receive_stock"),
    ("add 40 tents to the warehouse", "receive_stock"),
    ("Riverside camp needs supplies", "create_request"),
    ("Hilltop is running low on blankets, they want 80", "create_request"),
    ("we got a request from Lakeside for 30 medical kits", "create_request"),
    ("Allocate pending requests for water cans", "allocate"),
    ("please dispatch R-0004", "allocate"),
    ("show pending requests", "list_requests"),
    ("status of request #3", "list_requests"),
    ("cancel R-0007", "cancel_request"),
    ("yes", "confirm"),
    ("go ahead", "confirm"),
    ("no thanks", "deny"),
    ("what can you do", "help"),
    ("hello", "greet"),
    ("food packets", "inform"),
    ("150", "inform"),
    ("what's the weather today?", "out_of_scope"),
    ("tell me a joke", "out_of_scope"),
    ("", "out_of_scope"),
])
def test_intent(parser, text, intent):
    assert parser.parse(text).intent == intent


# ---------------------------------------------------------------- slots --
def test_full_request_sentence_fills_three_slots(parser):
    slots = parser.parse("Riverside camp needs 150 food packets").slots
    assert (slots["location_id"], slots["item_id"], slots["quantity"]) == (RIVERSIDE, FOOD, 150)


def test_aliases_and_short_names(parser):
    slots = parser.parse("send 30 first aid kits to hilltop").slots
    assert (slots["item_id"], slots["location_id"], slots["quantity"]) == (MEDICAL, HILLTOP, 30)
    assert parser.parse("how much drinking water is left").slots["item_id"] == WATER


@pytest.mark.parametrize("text, quantity", [
    ("we received two hundred blankets", 200),
    ("Hilltop needs a hundred and twenty blankets", 120),
    ("add fifty tents", 50),
    ("received 1,500 food packets", 1500),
    ("one thousand five hundred water cans arrived", 1500),
])
def test_quantities_in_words_and_digits(parser, text, quantity):
    assert parser.parse(text).slots["quantity"] == quantity


@pytest.mark.parametrize("text, reason", [
    ("Allocate minus 50 tents", "negative"),
    ("add -20 blankets", "negative"),
    ("we received 0 tents", "zero"),
    ("add 2.5 tents", "not_whole"),
    ("received 5000000 blankets", "too_large"),
    ("allocate many tents", "vague"),
])
def test_bad_quantities_are_reported_not_guessed(parser, text, reason):
    slots = parser.parse(text).slots
    assert "quantity" not in slots
    assert slots["quantity_error"] == reason


def test_how_many_is_a_question_not_a_vague_quantity(parser):
    assert "quantity_error" not in parser.parse("How many water cans do we have?").slots


@pytest.mark.parametrize("text, request_id", [
    ("cancel R-0007", 7), ("allocate r12", 12), ("status of request #3", 3),
    ("cancel request number 5", 5), ("allocate request 4", 4),
])
def test_request_references(parser, text, request_id):
    assert parser.parse(text).slots["request_id"] == request_id


def test_request_followed_by_a_quantity_is_not_a_request_id(parser):
    slots = parser.parse("request 150 food packets for Riverside").slots
    assert "request_id" not in slots and slots["quantity"] == 150


def test_pronouns_are_flagged_for_the_dialogue_manager(parser):
    assert parser.parse("allocate it").slots.get("request_ref") is True
    assert parser.parse("cancel that one").slots.get("request_ref") is True


# ----------------------------------------------- ambiguity and unknowns --
def test_ambiguous_item_returns_candidates_instead_of_guessing(parser):
    slots = parser.parse("we need kits at lakeside").slots
    assert "item_id" not in slots
    assert slots["item_candidates"] == ["medical kits", "hygiene kits"]
    assert slots["location_id"] == LAKESIDE


def test_unknown_item_and_location_keep_the_users_words(parser):
    slots = parser.parse("Send 20 unicorn kits to Atlantis").slots
    assert "item_id" not in slots and "location_id" not in slots
    assert slots["item_raw"] == "unicorn kits"
    assert slots["location_raw"] == "atlantis"
    assert slots["quantity"] == 20


def test_two_items_in_one_message_are_reported(parser):
    slots = parser.parse("we need water and food at Riverside").slots
    assert slots["item_candidates"] == ["water cans", "food packets"]


def test_typos_are_corrected_and_disclosed(parser):
    result = parser.parse("two hundred blankts arrived")
    assert result.slots["item_id"] == BLANKETS
    assert result.slots["item_fuzzy"] == "blankts"
    assert result.notes == ["read 'blankts' as 'blankets'"]
    assert result.confidence < 0.9  # less sure than an exact match

    result = parser.parse("riversde camp is asking for fifty tents")
    assert result.slots["location_id"] == RIVERSIDE and result.slots["item_id"] == TENTS


def test_ordinary_words_are_not_mistaken_for_items(parser):
    for text in ("thanks a lot for your help", "the weather is terrible", "please hurry"):
        slots = parser.parse(text).slots
        assert "item_id" not in slots and "location_id" not in slots, text


def test_parser_is_deterministic(parser):
    text = "Riverside camp needs 150 food packets"
    first = parser.parse(text)
    assert all(parser.parse(text) == first for _ in range(5))


# ------------------------------------------ model first, rules as backup --
def fake_transport(content):
    def transport(url, payload, timeout):
        return {"message": {"content": content}}
    return transport


def failing_transport(url, payload, timeout):
    raise urllib.error.URLError("connection refused")


def model(catalog, transport) -> OllamaParser:
    return OllamaParser(catalog, "http://localhost:11434", "test-model", 1.0, transport)


def test_model_output_is_validated_against_the_catalogue(catalog):
    reply = json.dumps({"intent": "check_stock", "item": "tents", "location": "Narnia"})
    result = model(catalog, fake_transport(reply)).parse("got any of those canvas shelters?")
    assert result.intent == "check_stock"
    assert result.slots["item_id"] == TENTS
    assert "location_id" not in result.slots  # invented location discarded


@pytest.mark.parametrize("content", [
    "not json at all",
    json.dumps(["a", "list"]),
    json.dumps({"intent": "delete_everything"}),
    json.dumps({"item": "tents"}),
])
def test_unusable_model_output_raises_a_backend_error(catalog, content):
    with pytest.raises(NLUBackendError):
        model(catalog, fake_transport(content)).parse("whatever")


def recording_transport(content, calls):
    def transport(url, payload, timeout):
        calls.append(payload["messages"][-1]["content"])
        return {"message": {"content": content}}
    return transport


def test_hybrid_asks_the_model_first_even_when_rules_are_confident(catalog):
    calls = []
    reply = json.dumps({"intent": "receive_stock", "item": "blankets", "location": None})
    hybrid = HybridParser(RuleParser(catalog), model(catalog, recording_transport(reply, calls)))
    result = hybrid.parse("We received 200 blankets")
    assert calls == ["We received 200 blankets"]            # the model was asked first
    assert result.backend == "ollama" and result.intent == "receive_stock"
    assert result.slots["quantity"] == 200                   # numbers still come from the rules


def test_hybrid_takes_the_model_intent_but_keeps_rule_numbers(catalog):
    reply = json.dumps({"intent": "create_request", "item": None, "location": "Hilltop shelter"})
    hybrid = HybridParser(RuleParser(catalog), model(catalog, fake_transport(reply)), 0.6)
    result = hybrid.parse("40 tents")  # rules alone would only say "inform"
    assert result.backend == "ollama" and result.intent == "create_request"
    assert result.slots["quantity"] == 40          # from the rule parser
    assert result.slots["item_id"] == TENTS        # from the rule parser
    assert result.slots["location_id"] == HILLTOP  # decided by the model, validated


def test_model_cannot_resolve_an_ambiguity_the_user_must_be_asked_about(catalog):
    reply = json.dumps({"intent": "create_request", "item": "medical kits", "location": None})
    hybrid = HybridParser(RuleParser(catalog), model(catalog, fake_transport(reply)), 0.6)
    result = hybrid.parse("we need kits at lakeside")
    assert result.intent == "create_request"
    assert "item_id" not in result.slots and "item_candidates" in result.slots


def test_model_out_of_scope_does_not_override_a_confident_rule_command(catalog):
    reply = json.dumps({"intent": "out_of_scope", "item": None, "location": None})
    hybrid = HybridParser(RuleParser(catalog), model(catalog, fake_transport(reply)), 0.6)
    result = hybrid.parse("We received 200 blankets")
    assert result.intent == "receive_stock" and result.backend == "rule"
    assert "kept the rule intent" in result.notes[-1]


def test_hybrid_falls_back_to_rules_when_the_model_is_unreachable(catalog):
    hybrid = HybridParser(RuleParser(catalog), model(catalog, failing_transport), 0.6)
    result = hybrid.parse("food packets")
    assert result.intent == "inform" and result.slots["item_id"] == FOOD
    assert result.backend == "rule (model unavailable)"
    assert "model unreachable" in result.notes[0]


def test_unreachable_model_is_left_alone_for_a_while_then_retried(catalog):
    calls, now = [], [100.0]

    def down(url, payload, timeout):
        calls.append(1)
        raise urllib.error.URLError("connection refused")

    hybrid = HybridParser(RuleParser(catalog), model(catalog, down), 0.6,
                          retry_after=60, clock=lambda: now[0])
    hybrid.parse("how many tents")
    second = hybrid.parse("how many blankets")
    assert len(calls) == 1                                    # not asked again yet
    assert second.backend == "rule (model unavailable)" and "skipped" in second.notes[-1]
    now[0] += 61
    hybrid.parse("how many blankets")
    assert len(calls) == 2                                    # retried after the pause


def test_bad_model_output_falls_back_without_pausing_the_model(catalog):
    calls = []
    hybrid = HybridParser(RuleParser(catalog),
                          model(catalog, recording_transport("not json", calls)), 0.6)
    assert hybrid.parse("how many tents").backend == "rule (model unavailable)"
    hybrid.parse("how many blankets")
    assert len(calls) == 2


def test_hybrid_does_not_ask_the_model_about_an_answer_to_its_own_question(catalog):
    from src.dialogue.state import DialogueState

    hybrid = HybridParser(RuleParser(catalog), model(catalog, failing_transport), 0.6)
    result = hybrid.parse("150", DialogueState(active_intent="create_request"))
    assert result.backend == "rule" and result.slots["quantity"] == 150
    result = hybrid.parse("yes", DialogueState(pending={"type": "shortage"}))
    assert result.backend == "rule" and result.intent == "confirm"


def test_model_parser_refuses_to_run_without_a_model_name(catalog):
    with pytest.raises(NLUBackendError):
        OllamaParser(catalog, "http://localhost:11434", "", 1.0, fake_transport("{}")).parse("x")


# -------------------------------------------- Gemini, chosen with a flag --
def gemini(catalog, transport, key="test-key"):
    return GeminiParser(catalog, key, "test-model", 1.0, transport)


def test_gemini_reads_the_message_and_rules_supply_the_numbers(catalog):
    calls = []

    def transport(url, payload, timeout):
        calls.append((url, payload))
        content = json.dumps({"intent": "create_request", "item": None, "location": "Hilltop shelter"})
        return {"candidates": [{"content": {"parts": [{"text": content}]}}]}

    hybrid = HybridParser(RuleParser(catalog), gemini(catalog, transport))
    result = hybrid.parse("40 tents")
    assert hybrid.backend == "gemini+rule" and result.backend == "gemini"
    assert result.intent == "create_request" and result.slots["quantity"] == 40
    assert result.slots["location_id"] == HILLTOP
    url, payload = calls[0]
    assert url.endswith("/models/test-model:generateContent") and "test-key" not in url
    assert payload["contents"][0]["parts"][0]["text"] == "40 tents"


def test_gemini_key_is_sent_as_a_header(catalog, monkeypatch):
    seen = []

    def fake_http(url, payload, timeout, headers=None):
        seen.append((url, headers))
        return {"candidates": [{"content": {"parts": [{"text": '{"intent": "help"}'}]}}]}

    monkeypatch.setattr("src.nlu.llm_parser.http_transport", fake_http)
    assert gemini(catalog, None).parse("help").intent == "help"
    assert seen[0][1] == {"x-goog-api-key": "test-key"} and "test-key" not in seen[0][0]


def test_gemini_without_a_key_falls_back_to_rules_without_calling_out(catalog):
    def must_not_run(url, payload, timeout):
        raise AssertionError("no request should be sent without a key")

    hybrid = HybridParser(RuleParser(catalog), gemini(catalog, must_not_run, key=""))
    result = hybrid.parse("how many tents")
    assert result.backend == "rule (model unavailable)" and result.slots["item_id"] == TENTS
    assert "GEMINI_API_KEY is not set" in result.notes


def test_gemini_rejected_by_the_server_falls_back_to_rules(catalog):
    def quota(url, payload, timeout):
        raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, None)

    result = HybridParser(RuleParser(catalog), gemini(catalog, quota)).parse("how many tents")
    assert result.backend == "rule (model unavailable)" and "429" in result.notes[-1]


@pytest.mark.parametrize("reply", [{}, {"candidates": []}, {"candidates": [{"finishReason": "SAFETY"}]}])
def test_gemini_reply_without_text_is_a_backend_error(catalog, reply):
    with pytest.raises(NLUBackendError):
        gemini(catalog, lambda url, payload, timeout: reply).parse("x")


@pytest.mark.parametrize("flag, expected", [
    ("gemini", "gemini+rule"), ("ollama", "ollama+rule"), ("rule", "rule"),
])
def test_the_flag_chooses_the_backend(catalog, monkeypatch, tmp_path, flag, expected):
    from src.config import load_settings
    from src.nlu.base import build_parser

    monkeypatch.setenv("NLU_BACKEND", flag)
    monkeypatch.setenv("GEMINI_API_KEY", "secret-key")
    settings = load_settings(tmp_path / "missing.env")
    assert build_parser(settings, catalog).backend == expected
    assert "secret-key" not in repr(settings)

"""Language-model understanding first, with the rule parser as the backup.

Design rules
    * The model reads every new message first and decides the intent. The rule
      parser also runs on every message (it is instant) so that a backup answer
      is always ready.
    * The model may decide an intent, an item name and a location name. It is
      never trusted with numbers: quantities and request ids always come from
      the deterministic rule parser.
    * Whatever the model returns is validated against the catalogue. Unknown
      intents, items or locations are discarded.
    * A short answer to the assistant's own question ("150", "yes", "no") is
      read by the rules: the dialogue manager already knows what it asked.
    * If the model is unreachable, slow, or returns invalid JSON, the system
      falls back to the rule result and records why. The user still gets an
      answer; this is the "unavailable tool" recovery path. After a connection
      failure the model is left alone for ``retry_after`` seconds, so a dead
      server does not slow down every turn.

The model never decides whether an allocation happens. That is the job of
``src/services/allocation.py``.

Backends, chosen with ``NLU_BACKEND``:
    * ``ollama``: a local model served by Ollama (``POST /api/chat``).
    * ``gemini``: Google's hosted Gemini API (``generateContent``). Needs an API
      key, and sends the message text to Google.
Both share the same prompt, validation and fallback, and are called with the
standard library so no extra package is needed.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, Optional

from src.models import Catalog, NLUResult
from src.nlu.base import NLUBackendError
from src.nlu.rule_parser import RuleParser

MODEL_INTENTS = (
    "check_stock", "receive_stock", "create_request", "allocate", "list_requests",
    "cancel_request", "help", "greet", "thanks", "out_of_scope",
)

# Turns that answer the assistant's own question: always read by the rules.
ANSWER_INTENTS = ("inform", "confirm", "deny")

Transport = Callable[[str, Dict[str, Any], float], Dict[str, Any]]


def http_transport(url: str, payload: Dict[str, Any], timeout: float,
                   headers: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """POST JSON and return the decoded JSON reply."""
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", **(headers or {})},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


class ModelParser:
    """What every model backend shares: the prompt, the validation and the errors.

    A subclass only says how to ask its own API (``_ask``).
    """

    backend = ""

    def __init__(self, catalog: Catalog, timeout: float) -> None:
        self.catalog = catalog
        self.timeout = timeout
        self._matcher = RuleParser(catalog)  # reused to validate entity names

    def build_prompt(self) -> str:
        return (
            "You label one message sent to a disaster-relief supply assistant.\n"
            "Reply with JSON only, using exactly these keys: intent, item, location.\n"
            "intent must be one of: {intents}.\n"
            "item must be one of: {items}, or null.\n"
            "location must be one of: {locations}, or null.\n"
            "Use out_of_scope for anything that is not about relief stock, supply "
            "requests or allocations. Do not invent items or locations; if the "
            "message is unclear about the item or location, use null."
        ).format(
            intents=", ".join(MODEL_INTENTS),
            items=", ".join(self.catalog.item_names()),
            locations=", ".join(self.catalog.location_names()),
        )

    def _ask(self, text: str) -> str:
        """Send one message to the model and return its raw JSON text."""
        raise NotImplementedError

    def parse(self, text: str, state: Any = None) -> NLUResult:
        try:
            parsed = json.loads(self._ask(text))
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            raise NLUBackendError("model unreachable: {}".format(exc)) from exc
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise NLUBackendError("model returned unusable output: {}".format(exc)) from exc
        if not isinstance(parsed, dict):
            raise NLUBackendError("model returned JSON that is not an object")

        intent = parsed.get("intent")
        if intent not in MODEL_INTENTS:
            raise NLUBackendError("model returned an unknown intent: {!r}".format(intent))

        slots: Dict[str, Any] = {}
        for kind in ("item", "location"):
            value = parsed.get(kind)
            if isinstance(value, str) and value.strip():
                # Only accept names the catalogue really contains.
                found = self._matcher.parse(value).slots
                if kind + "_id" in found:
                    slots[kind + "_id"] = found[kind + "_id"]
                    slots[kind + "_name"] = found[kind + "_name"]
        return NLUResult(intent=intent, slots=slots, confidence=0.75, backend=self.backend)


class OllamaParser(ModelParser):
    backend = "ollama"

    def __init__(self, catalog: Catalog, url: str, model: str, timeout: float = 20.0,
                 transport: Optional[Transport] = None) -> None:
        super().__init__(catalog, timeout)
        self.url = url.rstrip("/") + "/api/chat"
        self.model = model
        self.transport = transport or http_transport

    def _ask(self, text: str) -> str:
        if not self.model:
            raise NLUBackendError("OLLAMA_MODEL is not set")
        payload = {
            "model": self.model,
            "stream": False,
            "format": "json",
            "options": {"temperature": 0},
            "messages": [
                {"role": "system", "content": self.build_prompt()},
                {"role": "user", "content": text},
            ],
        }
        return self.transport(self.url, payload, self.timeout)["message"]["content"]


class GeminiParser(ModelParser):
    backend = "gemini"
    API = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"

    def __init__(self, catalog: Catalog, api_key: str, model: str, timeout: float = 10.0,
                 transport: Optional[Transport] = None) -> None:
        super().__init__(catalog, timeout)
        self.model = model
        self._api_key = api_key
        self.transport = transport or self._post

    def _post(self, url: str, payload: Dict[str, Any], timeout: float) -> Dict[str, Any]:
        # The key goes in a header, not the URL, so it cannot end up in an error or a log.
        return http_transport(url, payload, timeout, {"x-goog-api-key": self._api_key})

    def _ask(self, text: str) -> str:
        if not self._api_key:
            raise NLUBackendError("GEMINI_API_KEY is not set")
        if not self.model:
            raise NLUBackendError("GEMINI_MODEL is not set")
        payload = {
            "systemInstruction": {"parts": [{"text": self.build_prompt()}]},
            "contents": [{"role": "user", "parts": [{"text": text}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"},
        }
        reply = self.transport(self.API.format(self.model), payload, self.timeout)
        return reply["candidates"][0]["content"]["parts"][0]["text"]


class HybridParser:
    """The model first; the rule parser as the backup and the source of numbers."""

    def __init__(self, rules: RuleParser, model: Optional[ModelParser],
                 threshold: float = 0.6, retry_after: float = 60.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.rules = rules
        self.model = model
        self.threshold = threshold      # a rule match at or above this is "confident"
        self.retry_after = retry_after  # seconds to leave an unreachable model alone
        self.clock = clock
        self._model_down_until = 0.0
        self.backend = model.backend + "+rule" if model is not None else "rule"

    def parse(self, text: str, state: Any = None) -> NLUResult:
        backup = self.rules.parse(text, state)
        if self.model is None:
            return backup
        waiting = getattr(state, "active_intent", None) or getattr(state, "pending", None)
        if backup.intent in ANSWER_INTENTS and waiting:
            # A short answer ("150", "yes") to a question the assistant just asked:
            # the rules read it exactly, and the manager knows what was asked.
            return backup
        if self.clock() < self._model_down_until:
            return self._fallback(backup, "model skipped: unreachable on a recent turn")
        try:
            suggestion = self.model.parse(text, state)
        except NLUBackendError as exc:
            if str(exc).startswith("model unreachable"):
                self._model_down_until = self.clock() + self.retry_after
            return self._fallback(backup, str(exc))
        return self._merge(suggestion, backup)

    @staticmethod
    def _fallback(backup: NLUResult, reason: str) -> NLUResult:
        backup.backend = "rule (model unavailable)"
        backup.notes.append(reason)
        return backup

    def _merge(self, suggestion: NLUResult, backup: NLUResult) -> NLUResult:
        intent = suggestion.intent
        notes = list(backup.notes)
        if intent == "out_of_scope" and backup.intent != "out_of_scope":
            if backup.intent == "inform" or backup.confidence >= self.threshold:
                # "150" is not out of scope, and neither is a clear command the
                # rules recognised with confidence: the rules keep this one.
                notes.append("model said out_of_scope; kept the rule intent")
                backup.notes = notes
                backup.backend = "rule"
                return backup

        # Numbers, request ids and anything the rules matched exactly stay
        # rule-derived. The model fills the entities the rules could not find,
        # but never overrides an ambiguity the user must be asked about.
        merged = dict(backup.slots)
        for kind in ("item", "location"):
            if kind + "_id" not in suggestion.slots:
                continue
            if any(key in merged for key in (kind + "_id", kind + "_candidates", kind + "_multiple")):
                continue
            merged[kind + "_id"] = suggestion.slots[kind + "_id"]
            merged[kind + "_name"] = suggestion.slots[kind + "_name"]
            merged.pop(kind + "_raw", None)
            merged.pop(kind + "_fuzzy", None)
            merged.pop(kind + "_ref", None)
        return NLUResult(intent=intent, slots=merged, confidence=suggestion.confidence,
                         backend=suggestion.backend, notes=notes)

"""The understanding interface and the factory that picks a backend.

Interface number one of the design::

    parse(text, state) -> NLUResult(intent, slots, confidence)

Every backend implements it, so the dialogue manager never knows (or cares)
whether rules or a model produced the result.
"""
from __future__ import annotations

from typing import Any

try:  # Protocol is in typing from Python 3.8
    from typing import Protocol
except ImportError:  # pragma: no cover
    Protocol = object  # type: ignore

from src.config import Settings
from src.models import Catalog, NLUResult


class Parser(Protocol):
    backend: str

    def parse(self, text: str, state: Any = None) -> NLUResult:
        ...


class NLUBackendError(RuntimeError):
    """Raised when a model backend is unreachable or returns unusable output."""


def build_parser(settings: Settings, catalog: Catalog) -> Parser:
    """Return the parser selected by ``NLU_BACKEND``.

    ``ollama`` (the default) or ``gemini``: that model reads each message first,
    the rules are the backup. ``rule``: rules only, fully offline.
    """
    from src.nlu.rule_parser import RuleParser

    rules = RuleParser(catalog)
    if settings.nlu_backend not in ("ollama", "gemini"):
        return rules

    from src.nlu.llm_parser import GeminiParser, HybridParser, ModelParser, OllamaParser

    model: ModelParser
    if settings.nlu_backend == "gemini":
        model = GeminiParser(
            catalog,
            api_key=settings.gemini_api_key,
            model=settings.gemini_model,
            timeout=settings.gemini_timeout,
        )
    else:
        model = OllamaParser(
            catalog,
            url=settings.ollama_url,
            model=settings.ollama_model,
            timeout=settings.ollama_timeout,
        )
    return HybridParser(rules, model, threshold=settings.model_threshold)

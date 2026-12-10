"""Shared data types.

These classes are the contracts between the four modules:

* understanding  -> dialogue manager : ``NLUResult``
* dialogue manager -> services       : ``Executor.execute`` returning ``ActionResult``
* services / dialogue -> responses   : ``ActionResult`` and ``Prompt``
* responses -> interface             : ``Reply``

Keeping them in one small file lets four people work in parallel without
touching each other's code.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple, Union

class Status(str, Enum):
    """The four outcomes a backend action is allowed to report.

    SUCCESS           a real database change (or read) completed
    SIMULATED         committed in the database, but it stands in for a
                      real-world action that Phase I does not perform
                      (dispatching supplies)
    FAILED            nothing changed; the reply explains why
    PENDING_APPROVAL  nothing changed yet; the user must decide
    """

    SUCCESS = "SUCCESS"
    SIMULATED = "SIMULATED"
    FAILED = "FAILED"
    PENDING_APPROVAL = "PENDING_APPROVAL"

def format_request_code(request_id: int) -> str:
    """Return the display form of a request id, for example ``R-0007``."""
    return "R-{:04d}".format(int(request_id))

@dataclass(frozen=True)
class CatalogItem:
    item_id: int
    name: str
    unit: str
    aliases: Tuple[str, ...] = ()

@dataclass(frozen=True)
class CatalogLocation:
    location_id: int
    name: str
    priority: int
    aliases: Tuple[str, ...] = ()

@dataclass
class Catalog:
    items: List[CatalogItem] = field(default_factory=list)
    locations: List[CatalogLocation] = field(default_factory=list)

    def item(self, item_id: Optional[int]) -> Optional[CatalogItem]:
        for entry in self.items:
            if entry.item_id == item_id:
                return entry
        return None

    def location(self, location_id: Optional[int]) -> Optional[CatalogLocation]:
        for entry in self.locations:
            if entry.location_id == location_id:
                return entry
        return None

    def item_names(self) -> List[str]:
        return [entry.name for entry in self.items]

    def location_names(self) -> List[str]:
        return [entry.name for entry in self.locations]

@dataclass
class NLUResult:
    """What the understanding module extracted from one user message.

    ``slots`` may contain:

    item_id, item_name          a catalogue item that was recognised
    item_candidates             names, when the wording fits several items
    item_raw                    the user's words, when no item was recognised
    item_fuzzy                  the misspelt words that were corrected
    location_id, location_name  a catalogue location
    location_candidates, location_raw, location_fuzzy   as for items
    quantity                    a whole number above zero
    quantity_error              "negative", "zero", "too_large", "not_whole"
                                or "vague" when no usable number was given
    request_id                  an explicit request reference such as R-0007
    request_ref                 True for "it", "that one", "the request"
    item_ref                    True for "them", "those"
    scope_all                   True for "all", "pending", "open"
    wants_partial, wants_waitlist   answers to a shortage question
    """

    intent: str
    slots: Dict[str, Any] = field(default_factory=dict)
    confidence: float = 0.0
    backend: str = "rule"
    notes: List[str] = field(default_factory=list)

@dataclass
class ActionResult:
    """The result of one backend action. ``status`` is never guessed: it is
    set by the service that ran (or refused to run) the database change."""

    status: Status
    action: str
    message_key: str
    data: Dict[str, Any] = field(default_factory=dict)

@dataclass
class Prompt:
    """A dialogue turn that performs no backend action: a question, a
    clarification, help text or a refusal."""

    message_key: str
    data: Dict[str, Any] = field(default_factory=dict)

Outcome = Union[ActionResult, Prompt]

@dataclass
class Reply:
    """Text shown to the user. ``status`` is None for prompts."""

    text: str
    status: Optional[Status] = None
    kind: str = "prompt"
    message_key: str = ""

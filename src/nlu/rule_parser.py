"""Rule-based understanding: intent detection and slot extraction.

No model, no network, no randomness: the same sentence always gives the same
result, which makes the behaviour testable and reproducible.

Pipeline for one message
    1. pull out request references (R-0007, "request #7")
    2. find quantities (digits or number words) and reject bad ones
    3. match locations, then items, against catalogue aliases
    4. correct small typos with difflib (edit-similarity)
    5. notice wording that fits several items ("kits") or none ("unicorn kits")
    6. choose the intent from keyword patterns

The parser never guesses silently: an ambiguous or unknown entity is reported
in the slots so the dialogue manager can ask a clarifying question.
"""
from __future__ import annotations

import difflib
import re
from typing import Any, Dict, List, Optional, Tuple

from src.models import Catalog, NLUResult

MAX_QUANTITY = 100_000
FUZZY_CUTOFF = 0.84

INTENTS = (
    "check_stock", "receive_stock", "create_request", "allocate", "list_requests",
    "cancel_request", "confirm", "deny", "help", "greet", "thanks", "inform", "out_of_scope",
)

# ---------------------------------------------------------------- numbers --
_UNITS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19,
}
_TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
    "eighty": 80, "ninety": 90,
}
_SCALES = {"hundred": 100, "thousand": 1000}
_NUMBER_WORDS = set(_UNITS) | set(_TENS) | set(_SCALES)
_VAGUE = re.compile(
    r"(?<!how )\b(many|lots|a lot|plenty|some|several|few|couple|enough|tons|loads|bunch|as much as)\b"
)

# ------------------------------------------------------------- vocabulary --
_GENERIC_NOUNS = {
    "supplies", "supply", "items", "item", "stuff", "things", "thing", "aid", "relief",
    "goods", "materials", "resources", "help", "support", "units", "unit", "pieces", "piece",
    "stock", "inventory", "warehouse", "store", "request", "requests", "allocation",
    "allocations", "status", "priority", "shortage", "delivery", "donation", "list", "queue",
}
_STOPWORDS = {
    "a", "an", "the", "of", "to", "for", "at", "in", "on", "from", "by", "with", "and", "or",
    "but", "is", "are", "was", "were", "be", "been", "am", "do", "does", "did", "have", "has",
    "had", "we", "i", "you", "they", "he", "she", "it", "them", "those", "these", "this",
    "that", "there", "here", "our", "us", "my", "me", "your", "their", "its", "can", "could",
    "would", "should", "will", "shall", "may", "might", "must", "please", "kindly", "pls",
    "now", "today", "tomorrow", "right", "away", "asap", "urgent", "urgently", "immediately",
    "more", "any", "all", "every", "each", "some", "no", "not", "yes", "ok", "okay", "also",
    "just", "still", "again", "another", "new", "extra", "additional", "total", "about",
    "around", "approximately", "roughly", "exactly", "only", "least", "most", "up", "out",
    "off", "into", "over", "under", "per", "as", "so", "if", "then", "than", "too", "very",
    "what", "which", "who", "when", "where", "why", "how", "many", "much", "moment", "currently",
    "current", "got", "get", "give", "tell", "know", "want", "like", "hand", "left", "one",
    "ones", "same", "last", "first", "next", "s", "t", "re", "ve", "ll", "d", "m", "people",
    "families", "family", "victims", "residents", "team", "teams", "staff", "soon", "quickly",
    "thanks", "thank", "hi", "hello", "hey", "morning", "afternoon", "evening", "good",
    "pending", "open", "outstanding", "waiting", "available", "remaining", "show", "list",
    "view", "display", "see", "check", "look", "find", "there's", "what's", "let", "make",
    "sure", "need", "needs", "needed", "require", "requires", "required", "send", "sent",
    "received", "receive", "arrived", "add", "added", "allocate", "allocated", "allocating",
    "assign", "assigned", "dispatch", "cancel", "cancelled", "raise", "log", "record", "put",
    "wants", "asking", "asked", "short", "running", "low", "ran", "came", "worth", "number",
    "id", "no.", "partial", "partially", "waitlist", "wait", "hold", "later", "whatever",
    "everything", "anything", "something", "nothing", "long", "going", "being", "having",
}

# ---------------------------------------------------------------- intents --
_GREET = re.compile(r"^(hi|hello|hey|namaste|good (morning|afternoon|evening))\b")
_THANKS = re.compile(r"^(thanks|thank you|thankyou|thx|cheers)\b")
_HELP = re.compile(
    r"^(help|menu|options|commands)\b|\bwhat can you do\b|\bwhat do you do\b"
    r"|\bhow (do|can) i use\b|\bhow does this work\b|\b(can|could) you help\b|\bhelp me\b"
    r"|\bi need help\b"
)
_CONFIRM = re.compile(
    r"^(yes|y|yeah|yep|yup|sure|ok|okay|go ahead|confirm|confirmed|do it|please do|proceed|"
    r"correct|right|that's right|approve|approved)\b"
)
_DENY = re.compile(
    r"^(no|n|nope|nah|don't|do not|dont|stop|never mind|nevermind|leave it|skip|abort|"
    r"not now|reject)\b"
)

# Checked in order; the first match wins.
_INTENT_PATTERNS: List[Tuple[str, "re.Pattern[str]"]] = [
    ("create_request", re.compile(r"\b(received|got|have) (a |an |another |one more |new )?request\b")),
    ("cancel_request", re.compile(r"\b(cancel\w*|withdraw\w*|scrap|call off)\b")),
    ("list_requests", re.compile(
        r"^(please )?(list|show|view|display|see)\b.*\b(requests?|queue|wait ?list\w*|pending|"
        r"backlog|allocat\w+)\b|\bstatus of\b|\bwhat happened (to|with)\b")),
    # Imperative forms only: "allocated" / "assigned" describe a state and
    # must never trigger a write (see the status pattern just below).
    ("allocate", re.compile(
        r"\b(allocate|allocating|assign|assigning|dispatch|dispatching|fulfil|fulfill|"
        r"fulfilling|reserve|reserving)\b")),
    ("list_requests", re.compile(r"\b(allocated|allocations?|assigned|dispatched|reserved)\b")),
    ("list_requests", re.compile(
        r"\b(pending|open|outstanding|waiting|active) requests\b|\brequests? (are|is) "
        r"(pending|open|waiting)\b|\bwhat(?:'s| is) (pending|waiting)\b|\b(list|show) requests\b")),
    ("receive_stock", re.compile(
        r"\b(received|receive|receiving|restock\w*|arrived|came in|got in|delivery of|"
        r"donat\w+|new stock|incoming|unloaded|dropped off)\b"
        r"|\badd(ed|ing)?\b(?!.*\brequest)")),
    ("check_stock", re.compile(
        r"\b(how many|how much|stock|inventory|do we have|have we got|we have|available|"
        r"availability|left|remaining|on hand|in store)\b")),
    ("create_request", re.compile(
        r"\b(needs?|needed|requires?|requests?|requesting|requested|asking for|asks for|"
        r"wants?|send|short of|running (low|out)|ran out|raise|log|out of)\b")),
]

# A question about what happened must never change data. "Did we receive 200
# blankets?" is answered with a read, not treated as a delivery. Polite
# commands ("can you allocate R-0004?") do not start with these words.
_QUESTION_START = re.compile(
    r"^(did|have|has|had|is|are|was|were|do|does|what|which|who|when|where|why|how)\b")
_READ_ONLY_EQUIVALENT = {
    "receive_stock": "check_stock",
    "allocate": "list_requests",
    "cancel_request": "list_requests",
    "create_request": "list_requests",
}

_SCOPE_ALL = re.compile(r"\b(all|every|everything|pending|open|outstanding|waiting|queue|backlog)\b")
_REQUEST_REF = re.compile(
    r"\b(it|that|that one|this one|(that|this|the|same|last) request|the last one)\b"
)
_ITEM_REF = re.compile(r"\b(them|those|these|it|same item|more of)\b")
_WANTS_PARTIAL = re.compile(
    r"\b(partial\w*|part of it|whatever (is|you have)|what(?:'s| is) available|"
    r"available (ones|stock|quantity|amount)|as (many|much) as (you can|possible|available))\b"
)
_WANTS_WAITLIST = re.compile(r"\b(wait ?list\w*|wait|hold|queue it|later|park)\b")

_REQUEST_ID_PATTERNS = [
    re.compile(r"\br[\s-]?0*(\d{1,6})\b"),
    re.compile(r"\brequest\s*(?:id|number|no\.?|#)\s*[:#-]?\s*0*(\d{1,6})\b"),
    re.compile(r"#\s*0*(\d{1,6})\b"),
    re.compile(r"\brequest\s+0*(\d{1,6})\s*(?=[.?!]*$)"),
]
_NEGATIVE = re.compile(r"(?:(?<![\w])-\s*|\bminus\s+|\bnegative\s+)\d")
_NUMBER = re.compile(r"(?<![\w.,])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?![\w])")


def _singular(word: str) -> str:
    return word[:-1] if word.endswith("s") and len(word) > 3 else word


class RuleParser:
    """Deterministic parser built from the catalogue's names and aliases."""

    backend = "rule"

    def __init__(self, catalog: Catalog) -> None:
        self.catalog = catalog
        self._item_phrases: Dict[str, int] = {}
        self._location_phrases: Dict[str, int] = {}
        self._ambiguous_heads: Dict[str, List[int]] = {}

        heads: Dict[str, set] = {}
        for item in catalog.items:
            for phrase in (item.name.lower(),) + item.aliases:
                self._item_phrases[phrase] = item.item_id
            head = item.name.lower().split()[-1]
            for form in {head, _singular(head)}:
                heads.setdefault(form, set()).add(item.item_id)
        for form, ids in heads.items():
            if len(ids) > 1:
                self._ambiguous_heads[form] = sorted(ids)
            elif form not in _STOPWORDS and form not in self._item_phrases:
                self._item_phrases[form] = next(iter(ids))  # "cans" -> water cans

        for location in catalog.locations:
            for phrase in (location.name.lower(),) + location.aliases:
                self._location_phrases[phrase] = location.location_id

    # ------------------------------------------------------------ public --
    def parse(self, text: str, state: Any = None) -> NLUResult:
        """Return the intent, slots and a confidence score for ``text``.

        ``state`` is accepted to satisfy the parser interface but is not
        used: resolving context is the dialogue manager's job.
        """
        slots: Dict[str, Any] = {}
        notes: List[str] = []
        raw = (text or "").lower().replace("’", "'").replace("‘", "'")
        raw = re.sub(r"\s+", " ", raw).strip()

        working = self._extract_request_id(raw, slots)
        negative = bool(_NEGATIVE.search(working))
        norm = re.sub(r"'s\b", "", working)
        norm = re.sub(r"[^a-z0-9.,' ]", " ", norm)
        norm = re.sub(r"\s+", " ", norm).strip()

        masked = self._extract_quantity(norm, negative, slots)
        masked = self._extract_entity(masked, self._location_phrases, "location", slots)
        masked = self._extract_entity(masked, self._item_phrases, "item", slots)
        fuzzy_used = self._fuzzy_entities(masked, slots, notes)
        self._ambiguous_items(masked, slots)

        if _SCOPE_ALL.search(norm):
            slots["scope_all"] = True
        if _WANTS_PARTIAL.search(norm):
            slots["wants_partial"] = True
        if _WANTS_WAITLIST.search(norm):
            slots["wants_waitlist"] = True

        intent, confidence = self._intent(norm, slots)
        if (intent in ("allocate", "cancel_request", "list_requests") and "request_id" not in slots
                and _REQUEST_REF.search(norm)):
            slots["request_ref"] = True
        if (intent in ("receive_stock", "check_stock", "create_request") and "item_id" not in slots
                and _ITEM_REF.search(norm)):
            slots["item_ref"] = True
        if intent in ("create_request", "allocate", "inform", "out_of_scope"):
            self._unknown_entities(masked, slots)
            if intent == "out_of_scope" and (slots.get("item_raw") or slots.get("location_raw")):
                # the words look like an item or place we simply do not stock/serve
                slots.pop("item_raw", None)
                slots.pop("location_raw", None)
        if fuzzy_used:
            confidence = round(confidence * 0.9, 2)
        return NLUResult(intent=intent, slots=slots, confidence=confidence,
                         backend=self.backend, notes=notes)

    # ----------------------------------------------------------- helpers --
    @staticmethod
    def _extract_request_id(raw: str, slots: Dict[str, Any]) -> str:
        for pattern in _REQUEST_ID_PATTERNS:
            match = pattern.search(raw)
            if match:
                slots["request_id"] = int(match.group(1))
                return raw[: match.start()] + " " + raw[match.end():]
        return raw

    @staticmethod
    def _words_to_number(tokens: List[str]) -> Optional[int]:
        total, current, seen = 0, 0, False
        for token in tokens:
            if token in _UNITS:
                current += _UNITS[token]
            elif token in _TENS:
                current += _TENS[token]
            elif token == "hundred":
                current = max(current, 1) * 100
            elif token == "thousand":
                total += max(current, 1) * 1000
                current = 0
            else:
                continue
            seen = True
        return total + current if seen else None

    def _extract_quantity(self, norm: str, negative: bool, slots: Dict[str, Any]) -> str:
        """Find one quantity; return the text with the number blanked out."""
        match = _NUMBER.search(norm)
        if match:
            masked = norm[: match.start()] + " # " + norm[match.end():]
            if negative:
                slots["quantity_error"] = "negative"
            elif match.group(2):
                slots["quantity_error"] = "not_whole"
            else:
                self._store_quantity(int(match.group(1).replace(",", "")), slots)
            return masked

        tokens = norm.split()
        best: List[int] = []
        run: List[int] = []
        for index, token in enumerate(tokens + [""]):
            word = token.strip(".,")
            previous = tokens[index - 1] if index else ""
            is_number = word in _NUMBER_WORDS
            if word == "one" and previous in ("that", "this", "which", "no", "the", "last", "any"):
                is_number = False
            if word == "a" and index + 1 < len(tokens) and tokens[index + 1] in _SCALES:
                is_number = True
            if is_number or (word == "and" and run):
                run.append(index)
            else:
                if len(run) > len(best):
                    best = run
                run = []
        best = [i for i in best if tokens[i].strip(".,") != "and" or i != best[-1]]
        if best:
            value = self._words_to_number([tokens[i].strip(".,") for i in best])
            if value is not None:
                if negative or (best[0] and tokens[best[0] - 1] in ("minus", "negative")):
                    slots["quantity_error"] = "negative"
                else:
                    self._store_quantity(value, slots)
                for i in best:
                    tokens[i] = "#"
                return " ".join(tokens)
        if _VAGUE.search(norm):
            slots["quantity_error"] = "vague"
        return norm

    @staticmethod
    def _store_quantity(value: int, slots: Dict[str, Any]) -> None:
        if value == 0:
            slots["quantity_error"] = "zero"
        elif value > MAX_QUANTITY:
            slots["quantity_error"] = "too_large"
        else:
            slots["quantity"] = value

    def _extract_entity(self, text: str, phrases: Dict[str, int], kind: str,
                        slots: Dict[str, Any]) -> str:
        """Match catalogue phrases, longest first; blank out what matched."""
        found: List[Tuple[int, int, int]] = []  # start, end, id
        for phrase in sorted(phrases, key=len, reverse=True):
            for match in re.finditer(r"\b" + re.escape(phrase) + r"\b", text):
                if all(match.end() <= s or match.start() >= e for s, e, _ in found):
                    found.append((match.start(), match.end(), phrases[phrase]))
        if not found:
            return text
        found.sort()
        ids: List[int] = []
        for _, _, entity_id in found:
            if entity_id not in ids:
                ids.append(entity_id)
        if len(ids) == 1:
            self._set_entity(kind, ids[0], slots)
        else:
            slots[kind + "_candidates"] = [self._name(kind, i) for i in ids]
            slots[kind + "_multiple"] = True
        chars = list(text)
        for start, end, _ in found:
            chars[start:end] = "~" * (end - start)
        return "".join(chars)

    def _name(self, kind: str, entity_id: int) -> str:
        if kind == "item":
            return self.catalog.item(entity_id).name
        return self.catalog.location(entity_id).name

    def _set_entity(self, kind: str, entity_id: int, slots: Dict[str, Any]) -> None:
        slots[kind + "_id"] = entity_id
        slots[kind + "_name"] = self._name(kind, entity_id)

    @staticmethod
    def _content_tokens(masked: str) -> List[str]:
        """Words that are not numbers, matched entities, stopwords or generic nouns."""
        tokens = re.findall(r"[a-z]+", masked.replace("~", " "))
        return [t for t in tokens if t not in _STOPWORDS and t not in _NUMBER_WORDS]

    def _fuzzy_entities(self, masked: str, slots: Dict[str, Any], notes: List[str]) -> bool:
        """Correct small spelling mistakes ("blankts", "riversde camp")."""
        tokens = [t for t in self._content_tokens(masked) if t not in _GENERIC_NOUNS]
        candidates = [t for t in tokens if len(t) >= 5]
        candidates += [" ".join(pair) for pair in zip(tokens, tokens[1:], strict=False)]  # adjacent pairs
        used = False
        for kind, phrases in (("location", self._location_phrases), ("item", self._item_phrases)):
            if kind + "_id" in slots or kind + "_candidates" in slots:
                continue
            best: Optional[Tuple[float, str, str]] = None
            for candidate in candidates:
                for phrase in phrases:
                    if abs(len(phrase) - len(candidate)) > 3:
                        continue
                    ratio = difflib.SequenceMatcher(None, candidate, phrase).ratio()
                    if ratio >= FUZZY_CUTOFF and (best is None or ratio > best[0]):
                        best = (ratio, candidate, phrase)
            if best is not None:
                self._set_entity(kind, phrases[best[2]], slots)
                slots[kind + "_fuzzy"] = best[1]
                notes.append("read '{}' as '{}'".format(best[1], self._name(kind, phrases[best[2]])))
                used = True
        return used

    def _ambiguous_items(self, masked: str, slots: Dict[str, Any]) -> None:
        """"kits" fits both medical kits and hygiene kits: report, do not guess."""
        if "item_id" in slots or "item_candidates" in slots:
            return
        for token in re.findall(r"[a-z]+", masked.replace("~", " ")):
            if token in self._ambiguous_heads:
                slots["item_candidates"] = [
                    self.catalog.item(i).name for i in self._ambiguous_heads[token]
                ]
                return

    def _unknown_entities(self, masked: str, slots: Dict[str, Any]) -> None:
        """Keep the user's own words for an item or place we could not match."""
        skip = _STOPWORDS | _GENERIC_NOUNS | _NUMBER_WORDS

        def clean(words: str) -> str:
            kept: List[str] = []
            for word in words.split():
                if word in skip or not word.isalpha():
                    if kept:
                        break
                    continue
                kept.append(word)
            return " ".join(kept[:3])

        if "location_id" not in slots and "location_candidates" not in slots:
            found = ""
            subject = re.match(
                r"^((?:[a-z]+ ){1,4}?)(?:needs?|requires?|wants?|is asking|has requested|"
                r"is requesting|is short|is running|has run|ran out)\b", masked)
            if subject:
                found = clean(subject.group(1))
            if not found:
                for match in re.finditer(r"\b(?:to|for|at)\s+((?:[a-z]+\s?){1,4})", masked):
                    found = clean(match.group(1))
                    if found:
                        break
            if found:
                slots["location_raw"] = found

        if "item_id" not in slots:
            match = re.search(r"#\s+((?:[a-z]+\s?){1,4})", masked)
            found = clean(match.group(1)) if match else ""
            if found and found != slots.get("location_raw"):
                slots["item_raw"] = found

    def _intent(self, norm: str, slots: Dict[str, Any]) -> Tuple[str, float]:
        word_count = len(norm.split())
        has_entity = any(
            key in slots for key in
            ("item_id", "item_candidates", "location_id", "location_candidates",
             "quantity", "quantity_error", "request_id")
        )
        if not norm:
            return "out_of_scope", 0.0
        if _HELP.search(norm) and not has_entity:
            return "help", 0.95
        if word_count <= 5 and not has_entity:
            if _CONFIRM.search(norm):
                return "confirm", 0.95
            if _DENY.search(norm):
                return "deny", 0.95
        if _GREET.search(norm) and word_count <= 4 and not has_entity:
            return "greet", 0.95
        if _THANKS.search(norm) and word_count <= 5 and not has_entity:
            return "thanks", 0.95
        for intent, pattern in _INTENT_PATTERNS:
            if pattern.search(norm):
                if _QUESTION_START.search(norm) and intent in _READ_ONLY_EQUIVALENT:
                    return _READ_ONLY_EQUIVALENT[intent], 0.7
                return intent, 0.9
        if (has_entity or slots.get("wants_partial") or slots.get("wants_waitlist")
                or slots.get("scope_all")):
            return "inform", 0.5
        return "out_of_scope", 0.2

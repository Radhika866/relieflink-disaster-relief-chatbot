"""The user-to-response pipeline.

    message -> preprocess -> understand -> manage dialogue -> run actions
            -> build replies -> log

``Orchestrator.handle_message`` is the one function the interface calls. It
never raises: any unexpected error becomes an honest FAILED reply and the
chat carries on.
"""
from __future__ import annotations

import logging
import re
import time
import traceback
from typing import List, Optional, Tuple

from src.config import Settings, load_settings
from src.db import repository as repo
from src.db.seed import ensure_database
from src.dialogue.manager import DialogueManager
from src.dialogue.state import DialogueState
from src.logging_utils import TurnLogger
from src.models import ActionResult, Prompt, Reply, Status
from src.nlu.base import Parser, build_parser
from src.responses.templates import render
from src.services.executor import ActionExecutor

logger = logging.getLogger("relieflink")

MAX_MESSAGE_LENGTH = 300
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def preprocess(text: object) -> Tuple[str, Optional[str]]:
    """Clean a raw message. Returns (clean_text, problem_key or None)."""
    if not isinstance(text, str):
        return "", "empty_input"
    clean = _CONTROL_CHARS.sub(" ", text)
    clean = re.sub(r"\s+", " ", clean).strip()
    if not clean:
        return "", "empty_input"
    if len(clean) > MAX_MESSAGE_LENGTH:
        return clean[:MAX_MESSAGE_LENGTH], "too_long"
    return clean, None


class Orchestrator:
    def __init__(self, settings: Optional[Settings] = None, parser: Optional[Parser] = None,
                 executor: Optional[ActionExecutor] = None) -> None:
        self.settings = settings or load_settings()
        ensure_database(self.settings.db_path)
        conn = repo.connect(self.settings.db_path)
        try:
            self.catalog = repo.load_catalog(conn)
        finally:
            conn.close()
        self.parser = parser or build_parser(self.settings, self.catalog)
        self.executor = executor or ActionExecutor(self.settings.db_path)
        self.manager = DialogueManager(self.executor, self.catalog)
        self.turn_log = TurnLogger(self.settings.log_dir)

    @staticmethod
    def new_state() -> DialogueState:
        return DialogueState()

    def handle_message(self, text: object, state: DialogueState) -> List[Reply]:
        started = time.perf_counter()
        record = {"user": text if isinstance(text, str) else repr(text)}
        try:
            replies = self._handle(text, state, record)
        except Exception as exc:  # last line of defence: never crash the chat
            logger.error("unhandled error: %s\n%s", exc, traceback.format_exc())
            state.reset_frame()
            state.pending = None
            record["error"] = "{}: {}".format(type(exc).__name__, exc)
            replies = [render(ActionResult(Status.FAILED, "handle_message", "internal_error", {}))]
        record["latency_ms"] = round((time.perf_counter() - started) * 1000, 2)
        record["replies"] = [
            {"status": reply.status.value if reply.status else None, "key": reply.message_key}
            for reply in replies
        ]
        record["state_after"] = state.snapshot()
        self.turn_log.write(record)
        if isinstance(text, str):
            state.remember("user", text)
        for reply in replies:
            state.remember("assistant", reply.text)
        return replies

    def _handle(self, text: object, state: DialogueState, record: dict) -> List[Reply]:
        clean, problem = preprocess(text)
        if problem is not None:
            return [render(Prompt(problem, {"limit": MAX_MESSAGE_LENGTH}))]

        nlu = self.parser.parse(clean, state)
        record.update({
            "intent": nlu.intent, "confidence": nlu.confidence, "backend": nlu.backend,
            "slots": nlu.slots, "notes": nlu.notes,
        })
        outcomes = self.manager.handle(nlu, state)
        return [render(outcome) for outcome in outcomes]

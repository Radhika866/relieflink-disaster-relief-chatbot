"""Turn logging: one JSON line per user message.

The log is the evidence trail for the report: it records what was understood,
which backend produced it, what the backend actions returned and how long the
turn took. It never stores secrets, because the system has none to store.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

logger = logging.getLogger("relieflink")


class TurnLogger:
    def __init__(self, log_dir: Optional[str]) -> None:
        self.path: Optional[Path] = None
        if log_dir:
            try:
                Path(log_dir).mkdir(parents=True, exist_ok=True)
                self.path = Path(log_dir) / "turns.jsonl"
            except OSError as exc:  # a read-only disk must not stop the chat
                logger.warning("turn logging disabled: %s", exc)

    def write(self, record: Dict[str, Any]) -> None:
        if self.path is None:
            return
        record = dict(record)
        record["timestamp"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        try:
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, default=str, sort_keys=True) + "\n")
        except OSError as exc:
            logger.warning("could not write turn log: %s", exc)

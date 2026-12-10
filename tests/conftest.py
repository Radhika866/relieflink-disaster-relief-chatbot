"""Shared fixtures. Every test gets its own freshly seeded database file, so
tests never affect each other or the demo database."""
from __future__ import annotations

from typing import List

import pytest

from src.config import Settings
from src.db import repository as repo
from src.db.seed import reset_database
from src.models import Reply
from src.orchestrator import Orchestrator

# ids created by src/db/seed.py, in insertion order
WATER, FOOD, BLANKETS, TENTS, MEDICAL, HYGIENE = 1, 2, 3, 4, 5, 6
RIVERSIDE, HILLTOP, LAKESIDE, MARKET = 1, 2, 3, 4


def make_settings(db_path: str, backend: str = "rule", log_dir: str = "") -> Settings:
    return Settings(
        db_path=db_path, nlu_backend=backend, ollama_url="http://127.0.0.1:9",
        ollama_model="test-model", ollama_timeout=1.0, model_threshold=0.6, log_dir=log_dir,
    )


@pytest.fixture
def db_path(tmp_path) -> str:
    path = str(tmp_path / "relieflink_test.db")
    reset_database(path)
    return path


@pytest.fixture
def conn(db_path):
    connection = repo.connect(db_path)
    yield connection
    connection.close()


@pytest.fixture
def catalog(conn):
    return repo.load_catalog(conn)


@pytest.fixture
def bot(db_path) -> Orchestrator:
    return Orchestrator(make_settings(db_path))


class Chat:
    """A tiny helper that plays the user in end-to-end tests."""

    def __init__(self, orchestrator: Orchestrator) -> None:
        self.bot = orchestrator
        self.state = orchestrator.new_state()

    def say(self, text) -> List[Reply]:
        return self.bot.handle_message(text, self.state)

    def text(self, text) -> str:
        return "\n".join(reply.text for reply in self.say(text))


@pytest.fixture
def chat(bot) -> Chat:
    return Chat(bot)


def stock_of(conn, item_id: int) -> dict:
    return repo.get_stock(conn, item_id)


def count(conn, table: str) -> int:
    return conn.execute("SELECT COUNT(*) FROM {}".format(table)).fetchone()[0]

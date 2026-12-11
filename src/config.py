"""Settings, read from environment variables and an optional ``.env`` file.

The ``.env`` reader is a few lines of our own code so the project needs no
extra dependency for configuration. Real environment variables win over the
file, and the file is never committed (see ``.gitignore``).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def read_env_file(path: Path) -> Dict[str, str]:
    """Parse simple ``KEY=value`` lines; ignore blanks and ``#`` comments."""
    values: Dict[str, str] = {}
    if not path.exists():
        return values
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


@dataclass(frozen=True)
class Settings:
    db_path: str
    nlu_backend: str          # "ollama" or "gemini" (model first, rules as backup), or "rule"
    ollama_url: str
    ollama_model: str
    ollama_timeout: float
    model_threshold: float    # a rule match at or above this is "confident"
    log_dir: str              # empty string switches turn logging off
    gemini_api_key: str = field(default="", repr=False)  # secret: never printed or logged
    gemini_model: str = "gemini-3.5-flash-lite"
    gemini_timeout: float = 10.0


def load_settings(env_file: Optional[Path] = None) -> Settings:
    file_values = read_env_file(env_file or PROJECT_ROOT / ".env")

    def get(key: str, default: str) -> str:
        return os.environ.get(key, file_values.get(key, default))

    backend = get("NLU_BACKEND", "ollama").strip().lower()
    if backend not in ("rule", "ollama", "gemini"):
        backend = "ollama"

    db_path = get("RELIEFLINK_DB", "data/relieflink.db")
    if db_path != ":memory:" and not os.path.isabs(db_path):
        db_path = str(PROJECT_ROOT / db_path)

    log_dir = get("RELIEFLINK_LOG_DIR", "logs")
    if log_dir and not os.path.isabs(log_dir):
        log_dir = str(PROJECT_ROOT / log_dir)

    return Settings(
        db_path=db_path,
        nlu_backend=backend,
        ollama_url=get("OLLAMA_URL", "http://localhost:11434"),
        ollama_model=get("OLLAMA_MODEL", "llama3.2"),
        ollama_timeout=float(get("OLLAMA_TIMEOUT_SECONDS", "10")),
        model_threshold=float(get("MODEL_CONFIDENCE_THRESHOLD", "0.6")),
        log_dir=log_dir,
        gemini_api_key=get("GEMINI_API_KEY", "").strip(),
        gemini_model=get("GEMINI_MODEL", "gemini-3.5-flash-lite").strip(),
        gemini_timeout=float(get("GEMINI_TIMEOUT_SECONDS", "10")),
    )

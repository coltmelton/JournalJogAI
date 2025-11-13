from __future__ import annotations

import os
from dataclasses import dataclass
from typing import List

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    llama_api_base: str
    llama_model: str
    llama_timeout: float
    port: int
    cors_origins: List[str]
    stt_model_size: str
    stt_model_dir: str
    stt_enabled: bool
    database_url: str
    secret_key: str


def _parse_origins(value: str | None) -> List[str]:
    if not value or value.strip() == "":
        return ["*"]
    if value.strip() == "*":
        return ["*"]
    parts = [origin.strip() for origin in value.split(",")]
    return [origin for origin in parts if origin]


def get_settings() -> Settings:
    load_dotenv(".env")

    api_base = os.getenv("LLAMA_API_BASE", "http://localhost:11434").rstrip("/")
    model = os.getenv("LLAMA_MODEL", "llama3.2")
    timeout = float(os.getenv("LLAMA_TIMEOUT", "60"))
    port = int(os.getenv("PORT", "5000"))
    cors_origins = _parse_origins(os.getenv("CORS_ORIGINS", "*"))
    stt_model_size = os.getenv("STT_MODEL_SIZE", "small").strip()
    stt_model_dir = os.getenv("STT_MODEL_DIR", ".models/whisper").strip()
    stt_enabled = os.getenv("ENABLE_STT", "true").lower() not in {"0", "false", "no"}
    database_url = os.getenv("DATABASE_URL", "sqlite:///journaljogai.db")
    secret_key = os.getenv("FLASK_SECRET_KEY", "dev-secret-key")

    return Settings(
        llama_api_base=api_base,
        llama_model=model,
        llama_timeout=timeout,
        port=port,
        cors_origins=cors_origins,
        stt_model_size=stt_model_size,
        stt_model_dir=stt_model_dir,
        stt_enabled=stt_enabled,
        database_url=database_url,
        secret_key=secret_key,
    )

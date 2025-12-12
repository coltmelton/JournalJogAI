from __future__ import annotations

import os
from dataclasses import dataclass
from typing import List

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    llm_provider: str
    llama_api_base: str
    llama_model: str
    llama_timeout: float
    openai_api_key: str | None
    openai_base_url: str
    openai_model: str
    openai_org: str | None
    openai_project: str | None
    port: int
    cors_origins: List[str]
    stt_provider: str
    stt_model_size: str
    stt_model_dir: str
    stt_openai_model: str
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

    llm_provider = os.getenv("LLM_PROVIDER", "openai").strip().lower()
    api_base = os.getenv("LLAMA_API_BASE", "http://localhost:11434").rstrip("/")
    model = os.getenv("LLAMA_MODEL", "llama3.2")
    timeout = float(os.getenv("LLAMA_TIMEOUT", "60"))
    openai_api_key = os.getenv("OPENAI_API_KEY")
    openai_base_url = os.getenv("OPENAI_API_BASE", "https://api.openai.com/v1").rstrip("/")
    openai_model = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    openai_org = os.getenv("OPENAI_ORG")
    openai_project = os.getenv("OPENAI_PROJECT")
    port = int(os.getenv("PORT", "5000"))
    cors_origins = _parse_origins(os.getenv("CORS_ORIGINS", "*"))
    stt_provider = os.getenv("STT_PROVIDER", "openai").strip().lower()
    stt_model_size = os.getenv("STT_MODEL_SIZE", "small").strip()
    stt_model_dir = os.getenv("STT_MODEL_DIR", ".models/whisper").strip()
    stt_openai_model = os.getenv("OPENAI_WHISPER_MODEL", "whisper-1").strip()
    stt_enabled = os.getenv("ENABLE_STT", "true").lower() not in {"0", "false", "no"}
    database_url = os.getenv("DATABASE_URL", "sqlite:///journaljogai.db")
    secret_key = os.getenv("FLASK_SECRET_KEY", "dev-secret-key")

    return Settings(
        llm_provider=llm_provider,
        llama_api_base=api_base,
        llama_model=model,
        llama_timeout=timeout,
        openai_api_key=openai_api_key,
        openai_base_url=openai_base_url,
        openai_model=openai_model,
        openai_org=openai_org,
        openai_project=openai_project,
        port=port,
        cors_origins=cors_origins,
        stt_provider=stt_provider,
        stt_model_size=stt_model_size,
        stt_model_dir=stt_model_dir,
        stt_openai_model=stt_openai_model,
        stt_enabled=stt_enabled,
        database_url=database_url,
        secret_key=secret_key,
    )

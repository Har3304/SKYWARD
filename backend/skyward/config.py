"""Settings from environment (server-side only). No secret has a default value."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _f(name: str, default: float) -> float:
    return float(os.environ.get(name, default))


@dataclass
class Settings:
    database_url: str = field(default_factory=lambda: os.environ.get("SKYWARD_DATABASE_URL", "sqlite:///./skyward.db"))
    static_dir: str = field(default_factory=lambda: os.environ.get(
        "SKYWARD_STATIC_DIR", str(Path(__file__).resolve().parents[2] / "frontend" / "dist")))
    max_upload_bytes: int = field(default_factory=lambda: int(os.environ.get("SKYWARD_MAX_UPLOAD_BYTES", 2_000_000)))
    max_rows: int = field(default_factory=lambda: int(os.environ.get("SKYWARD_MAX_ROWS", 50_000)))
    approval_ttl_hours: int = field(default_factory=lambda: int(os.environ.get("SKYWARD_APPROVAL_TTL_HOURS", 72)))
    # LLM (all optional; absent => assisted mode reports "provider not configured")
    llm_provider: str = field(default_factory=lambda: os.environ.get("SKYWARD_LLM_PROVIDER", "none"))  # none|huggingface|groq|ollama
    llm_model: str = field(default_factory=lambda: os.environ.get("SKYWARD_LLM_MODEL", ""))
    llm_base_url: str = field(default_factory=lambda: os.environ.get("SKYWARD_LLM_BASE_URL", ""))
    llm_api_key: str = field(default_factory=lambda: os.environ.get("SKYWARD_LLM_API_KEY", ""), repr=False)
    llm_timeout_s: float = field(default_factory=lambda: _f("SKYWARD_LLM_TIMEOUT_S", 20))
    llm_max_retries: int = field(default_factory=lambda: int(os.environ.get("SKYWARD_LLM_MAX_RETRIES", 2)))
    llm_cooldown_s: float = field(default_factory=lambda: _f("SKYWARD_LLM_COOLDOWN_S", 30))
    llm_max_steps: int = field(default_factory=lambda: int(os.environ.get("SKYWARD_LLM_MAX_STEPS", 6)))
    llm_max_tokens_per_run: int = field(default_factory=lambda: int(os.environ.get("SKYWARD_LLM_MAX_TOKENS_PER_RUN", 8000)))
    llm_max_cost_usd_per_run: float = field(default_factory=lambda: _f("SKYWARD_LLM_MAX_COST_USD_PER_RUN", 0.05))
    # USD per 1M tokens; empty => price unknown => cost reported as unknown (never 0)
    llm_price_in: str = field(default_factory=lambda: os.environ.get("SKYWARD_LLM_PRICE_IN_PER_MTOK", ""))
    llm_price_out: str = field(default_factory=lambda: os.environ.get("SKYWARD_LLM_PRICE_OUT_PER_MTOK", ""))
    step_delay_s: float = field(default_factory=lambda: _f("SKYWARD_STEP_DELAY_S", 0))  # test hook only; 0 in normal use


settings = Settings()

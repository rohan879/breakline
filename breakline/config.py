"""Application settings loaded from the environment and .env."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
        populate_by_name=True,
    )

    fireworks_api_key: str | None = Field(
        default=None, validation_alias="FIREWORKS_API_KEY"
    )
    proposer_model: str = Field(
        default="accounts/fireworks/routers/deepseek-v4p1-flash-1214-ultrafast",
        validation_alias="BREAKLINE_PROPOSER_MODEL",
    )
    proposer_fallbacks: str = Field(
        default=(
            "accounts/fireworks/routers/deepseek-v4p1-flash-1017-ultrafast,"
            "accounts/fireworks/models/deepseek-v4p1-flash-1214"
        ),
        validation_alias="BREAKLINE_PROPOSER_FALLBACKS",
    )
    standard_model: str = Field(
        default="accounts/fireworks/models/deepseek-v4p1-flash-1214",
        validation_alias="BREAKLINE_STANDARD_MODEL",
    )
    anthropic_api_key: str | None = Field(
        default=None, validation_alias="ANTHROPIC_API_KEY"
    )
    nexus_api_key: str | None = Field(default=None, validation_alias="NEXUS_API_KEY")
    enable_nexus_memo: bool = Field(
        default=False, validation_alias="BREAKLINE_ENABLE_NEXUS_MEMO"
    )
    max_session_usd: float = Field(
        default=1.50, validation_alias="BREAKLINE_MAX_SESSION_USD"
    )
    daily_usd: float = Field(default=15.0, validation_alias="BREAKLINE_DAILY_USD")
    sim_workers: int = Field(
        default_factory=lambda: min(16, os.cpu_count() or 1),
        validation_alias="BREAKLINE_SIM_WORKERS",
    )
    data_dir: Path = Field(default=Path("var"), validation_alias="BREAKLINE_DATA_DIR")

    @property
    def proposer_fallback_models(self) -> list[str]:
        """Return the comma-separated fallback list as a clean list."""
        return [
            model.strip()
            for model in self.proposer_fallbacks.split(",")
            if model.strip()
        ]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings object."""
    return Settings()

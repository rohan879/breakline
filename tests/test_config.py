"""Tests for environment-backed settings."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from breakline.config import Settings

ENV_KEYS = (
    "FIREWORKS_API_KEY",
    "BREAKLINE_PROPOSER_MODEL",
    "BREAKLINE_PROPOSER_FALLBACKS",
    "BREAKLINE_STANDARD_MODEL",
    "ANTHROPIC_API_KEY",
    "NEXUS_API_KEY",
    "BREAKLINE_MAX_SESSION_USD",
    "BREAKLINE_DAILY_USD",
    "BREAKLINE_SIM_WORKERS",
    "BREAKLINE_DATA_DIR",
)


def clear_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_env(monkeypatch)
    settings = Settings(_env_file=None)

    assert settings.fireworks_api_key is None
    assert (
        settings.proposer_model
        == "accounts/fireworks/routers/deepseek-v4p1-flash-1214-ultrafast"
    )
    assert settings.proposer_fallbacks == (
        "accounts/fireworks/routers/deepseek-v4p1-flash-1017-ultrafast,"
        "accounts/fireworks/models/deepseek-v4p1-flash-1214"
    )
    assert (
        settings.standard_model == "accounts/fireworks/models/deepseek-v4p1-flash-1214"
    )
    assert settings.anthropic_api_key is None
    assert settings.nexus_api_key is None
    assert settings.max_session_usd == 1.50
    assert settings.daily_usd == 15.0
    assert settings.sim_workers == min(16, os.cpu_count() or 1)
    assert settings.data_dir == Path("var")
    assert settings.proposer_fallback_models == [
        "accounts/fireworks/routers/deepseek-v4p1-flash-1017-ultrafast",
        "accounts/fireworks/models/deepseek-v4p1-flash-1214",
    ]


def test_environment_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    clear_env(monkeypatch)
    monkeypatch.setenv("FIREWORKS_API_KEY", "test-fireworks")
    monkeypatch.setenv("BREAKLINE_PROPOSER_MODEL", "model-x")
    monkeypatch.setenv("BREAKLINE_PROPOSER_FALLBACKS", "fallback-a, fallback-b")
    monkeypatch.setenv("BREAKLINE_STANDARD_MODEL", "standard-x")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-anthropic")
    monkeypatch.setenv("NEXUS_API_KEY", "test-nexus")
    monkeypatch.setenv("BREAKLINE_MAX_SESSION_USD", "2.5")
    monkeypatch.setenv("BREAKLINE_DAILY_USD", "30")
    monkeypatch.setenv("BREAKLINE_SIM_WORKERS", "3")
    monkeypatch.setenv("BREAKLINE_DATA_DIR", "tmp/data")

    settings = Settings(_env_file=None)

    assert settings.fireworks_api_key == "test-fireworks"
    assert settings.proposer_model == "model-x"
    assert settings.proposer_fallbacks == "fallback-a, fallback-b"
    assert settings.standard_model == "standard-x"
    assert settings.anthropic_api_key == "test-anthropic"
    assert settings.nexus_api_key == "test-nexus"
    assert settings.max_session_usd == 2.5
    assert settings.daily_usd == 30.0
    assert settings.sim_workers == 3
    assert settings.data_dir == Path("tmp/data")
    assert settings.proposer_fallback_models == ["fallback-a", "fallback-b"]


def test_reads_dotenv_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clear_env(monkeypatch)
    env_file = tmp_path / ".env"
    env_file.write_text(
        "FIREWORKS_API_KEY=dotenv-key\n"
        "BREAKLINE_MAX_SESSION_USD=\n"
        "BREAKLINE_DAILY_USD=7\n"
        "BREAKLINE_SIM_WORKERS=2\n",
        encoding="utf-8",
    )

    settings = Settings(_env_file=env_file)

    assert settings.fireworks_api_key == "dotenv-key"
    assert settings.max_session_usd == 1.50
    assert settings.daily_usd == 7.0
    assert settings.sim_workers == 2


def test_environment_beats_dotenv(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clear_env(monkeypatch)
    env_file = tmp_path / ".env"
    env_file.write_text("BREAKLINE_DAILY_USD=7\n", encoding="utf-8")
    monkeypatch.setenv("BREAKLINE_DAILY_USD", "9")

    assert Settings(_env_file=env_file).daily_usd == 9.0

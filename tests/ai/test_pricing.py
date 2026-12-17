"""Unit tests for the model price table and cost maths (AI §2)."""

from __future__ import annotations

import pytest

from breakline.ai import pricing

ULTRAFAST_1214 = "accounts/fireworks/routers/deepseek-v4p1-flash-1214-ultrafast"
ULTRAFAST_1017 = "accounts/fireworks/routers/deepseek-v4p1-flash-1017-ultrafast"
STANDARD_1214 = "accounts/fireworks/models/deepseek-v4p1-flash-1214"
CLAUDE_OPUS = "claude-opus-5-5"


def test_spec_price_table() -> None:
    # Prices fixed by AI §1 and §2 (USD per 1M tokens: input, cached input, output).
    assert pricing.PRICES[ULTRAFAST_1214] == (0.375, 0.0075, 1.50)
    assert pricing.PRICES[ULTRAFAST_1017] == (1.20, 0.024, 4.80)
    assert pricing.PRICES[STANDARD_1214] == (0.15, 0.003, 0.60)
    assert pricing.PRICES[CLAUDE_OPUS] == (4.0, 0.20, 20.0)


def test_cost_maths_matches_the_formula() -> None:
    # uncached input x input + cached input x cached + output x output
    assert pricing.call_cost_usd(
        "fireworks",
        ULTRAFAST_1214,
        tokens_in=1_000_000,
        tokens_cached=0,
        tokens_out=0,
    ) == pytest.approx(0.375)
    assert pricing.call_cost_usd(
        "fireworks",
        ULTRAFAST_1214,
        tokens_in=1_000_000,
        tokens_cached=1_000_000,
        tokens_out=0,
    ) == pytest.approx(0.0075)
    assert pricing.call_cost_usd(
        "fireworks",
        ULTRAFAST_1214,
        tokens_in=1_000_000,
        tokens_cached=400_000,
        tokens_out=500_000,
    ) == pytest.approx(0.978)
    assert pricing.call_cost_usd(
        "anthropic",
        CLAUDE_OPUS,
        tokens_in=1_000_000,
        tokens_cached=0,
        tokens_out=1_000_000,
    ) == pytest.approx(24.0)
    assert pricing.call_cost_usd(
        "anthropic",
        CLAUDE_OPUS,
        tokens_in=1_000_000,
        tokens_cached=1_000_000,
        tokens_out=0,
    ) == pytest.approx(0.20)


def test_router_is_priced_by_requested_model_not_served_base_model() -> None:
    # The ultra-fast router reports the base model id as served; billing follows the router.
    cost = pricing.call_cost_usd(
        "fireworks",
        ULTRAFAST_1214,
        tokens_in=1_000_000,
        tokens_cached=0,
        tokens_out=1_000_000,
        served_model=STANDARD_1214,
    )
    assert cost == pytest.approx(1.875)


def test_unknown_model_falls_back_to_served_model_or_raises() -> None:
    cost = pricing.call_cost_usd(
        "fireworks",
        "custom/alias",
        tokens_in=1_000_000,
        tokens_cached=0,
        tokens_out=0,
        served_model=STANDARD_1214,
    )
    assert cost == pytest.approx(0.15)

    with pytest.raises(pricing.UnknownModelError):
        pricing.call_cost_usd(
            "fireworks",
            "custom/alias",
            tokens_in=1_000_000,
            tokens_cached=0,
            tokens_out=0,
        )


def test_nexus_is_always_zero() -> None:
    assert (
        pricing.call_cost_usd(
            "nexus", "auto", tokens_in=2_000_000, tokens_cached=0, tokens_out=1_000_000
        )
        == 0.0
    )
    assert (
        pricing.estimate_cost_usd(
            "nexus", "auto", prompt_tokens=10_000, max_tokens=5_000
        )
        == 0.0
    )


def test_estimate_uses_input_and_max_output_price() -> None:
    # 1,000 prompt tokens at $0.375/M + 3,000 max output tokens at $1.50/M
    assert pricing.estimate_cost_usd(
        "fireworks", ULTRAFAST_1214, prompt_tokens=1_000, max_tokens=3_000
    ) == pytest.approx(0.004875)

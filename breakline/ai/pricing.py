"""Model price table and cost maths (AI §2)."""

from __future__ import annotations

# USD per 1M tokens: (input, cached input, output).
PRICES: dict[str, tuple[float, float, float]] = {
    "accounts/fireworks/routers/deepseek-v4p1-flash-1214-ultrafast": (
        0.375,
        0.0075,
        1.50,
    ),
    "accounts/fireworks/routers/deepseek-v4p1-flash-1017-ultrafast": (
        1.20,
        0.024,
        4.80,
    ),
    "accounts/fireworks/models/deepseek-v4p1-flash-1214": (0.15, 0.003, 0.60),
    "claude-opus-5-5": (4.0, 0.20, 20.0),
}


class UnknownModelError(ValueError):
    """No price is configured for the requested model."""


def price_for(
    model_requested: str, model_served: str | None = None
) -> tuple[float, float, float]:
    """Return (input, cached input, output) USD per 1M tokens.

    The requested model wins because a router can report its base model as the
    served model while billing at the router's price. The served model is only a
    fallback for aliases.
    """
    if model_requested in PRICES:
        return PRICES[model_requested]
    if model_served and model_served in PRICES:
        return PRICES[model_served]
    raise UnknownModelError(f"No price configured for model {model_requested!r}")


def call_cost_usd(
    provider: str,
    model: str,
    *,
    tokens_in: int,
    tokens_cached: int = 0,
    tokens_out: int = 0,
    served_model: str | None = None,
) -> float:
    """Cost of one call: uncached input + cached input + output, in USD.

    ``tokens_in`` includes the cached portion. Nexus calls are included usage
    and are logged at $0.
    """
    if provider == "nexus":
        return 0.0
    input_price, cached_price, output_price = price_for(model, served_model)
    cached = min(max(tokens_cached, 0), max(tokens_in, 0))
    uncached = max(tokens_in - cached, 0)
    return (
        uncached * input_price + cached * cached_price + tokens_out * output_price
    ) / 1_000_000


def estimate_cost_usd(
    provider: str, model: str, *, prompt_tokens: int, max_tokens: int
) -> float:
    """Upper-bound estimate from the prompt length and the output cap."""
    if provider == "nexus":
        return 0.0
    input_price, _, output_price = price_for(model)
    return (prompt_tokens * input_price + max_tokens * output_price) / 1_000_000

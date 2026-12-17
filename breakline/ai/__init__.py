"""AI client layer: JSON completions, model pricing and the budget guard (AI §2)."""

from breakline.ai.budget import BudgetExceeded, BudgetGuard, guard_for
from breakline.ai.clients import ConfigError, LlmResult, complete_json
from breakline.ai.pricing import PRICES, UnknownModelError, call_cost_usd

__all__ = [
    "PRICES",
    "BudgetExceeded",
    "BudgetGuard",
    "ConfigError",
    "LlmResult",
    "UnknownModelError",
    "call_cost_usd",
    "complete_json",
    "guard_for",
]

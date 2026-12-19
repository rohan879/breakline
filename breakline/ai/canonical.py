"""Canonical value helpers shared by AI deduplication and feedback history."""

from __future__ import annotations


def canonicalise_signed_zero(value):
    """Return ``value`` with every ``-0.0`` replaced by ``0.0`` recursively."""
    if isinstance(value, float):
        return 0.0 if value == 0.0 else value
    if isinstance(value, tuple):
        return tuple(canonicalise_signed_zero(item) for item in value)
    if isinstance(value, list):
        return [canonicalise_signed_zero(item) for item in value]
    if isinstance(value, dict):
        return {key: canonicalise_signed_zero(item) for key, item in value.items()}
    return value
